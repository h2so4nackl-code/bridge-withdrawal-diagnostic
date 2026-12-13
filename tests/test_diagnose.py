import json
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import unittest
from http.server import ThreadingHTTPServer

from test_tracker import CHAIN, EVM_BLOCK, Handler, N, PAYOUT, receipt

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "examples" / "shellnet-nackl-snapshot.json"
DECODED = ROOT / "examples" / "decoded-nackl-event.json"


class Diagnose(unittest.TestCase):
    def setUp(self):
        node = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.node = node
        node.calls, node.fail = [], False
        node.chain, node.canonical, node.final_height = CHAIN, EVM_BLOCK, N
        node.shell = json.loads(SRC.read_text())["observed"]
        self.wanted = json.loads(DECODED.read_text())
        node.receipt = receipt()
        self.log = node.receipt["logs"][0]
        self.log["logIndex"] = "0x1"
        self.log["topics"][2:] = ["0x" + self.wanted["recipient"][2:].rjust(64, "0"), "0x" + f"{1:064x}"]
        self.log["data"] = "0x" + f"{10000000:064x}" + "0"*24 + "b"*40
        node.lookup = [dict(self.log)]
        self.url = f"http://127.0.0.1:{node.server_port}"
        self.addCleanup(node.server_close)
        threading.Thread(target=node.serve_forever, kwargs={"poll_interval": .03}, daemon=True).start()
        self.addCleanup(node.shutdown)

    def cli(self, *args, status=0, decoded=DECODED, snapshot=True):
        base = [sys.executable, str(ROOT / "bridge_diagnose.py"), "--fixture", "--rpc", self.url + "/rpc",
                "--shellnet", self.url + "/graphql", "--event-evidence", str(decoded)]
        if snapshot:
            base += ["--shellnet-snapshot", str(SRC)]
        p = subprocess.run(base + list(args or ["--payout-tx", PAYOUT]), capture_output=True, text=True, timeout=8)
        self.assertEqual(p.returncode, status, p.stderr + p.stdout)
        return json.loads(p.stdout)

    def test_cli_writes_shareable_bundle_without_replacing_existing(self):
        from bridge_support import verify_bundle
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "support"
            args = ("--payout-tx", PAYOUT, "--support-bundle", str(path))
            result = self.cli(*args)
            self.assertEqual(result["status"], "matching_payout_finalized")
            self.assertEqual(verify_bundle(path)["status"], "integrity_ok")
            summary = (path / "support.md").read_text()
            self.assertIn("SIMULATION ONLY", summary)
            self.assertIn("Checked at (UTC)", summary)
            self.assertNotIn("https://sepolia.arbiscan.io", summary)
            manifest = (path / "sha256.json").read_bytes()
            self.cli(*args, status=3)
            self.assertEqual((path / "sha256.json").read_bytes(), manifest)

    def test_cli_can_export_unavailable_result_without_private_path(self):
        from bridge_support import verify_bundle
        with tempfile.TemporaryDirectory() as temp:
            bundle = Path(temp) / "support"
            missing = Path(temp) / "private-file-name.json"
            result = self.cli("--payout-tx", PAYOUT, "--support-bundle", str(bundle), status=2, decoded=missing)
            self.assertEqual(result["status"], "inconclusive")
            self.assertEqual(verify_bundle(bundle)["status"], "integrity_ok")
            self.assertNotIn(missing.name, (bundle / "evidence.json").read_text())
            self.assertNotIn(missing.name, (bundle / "support.md").read_text())

    def test_empty_window_packet_does_not_claim_failure(self):
        self.node.lookup = []
        with tempfile.TemporaryDirectory() as temp:
            bundle = Path(temp) / "support"
            self.cli("--payout-range", str(N-99), str(N), "--support-bundle", str(bundle))
            text = (bundle / "support.md").read_text()
            self.assertIn("No matching payout in the checked range", text)
            self.assertIn("An empty window is not a failed transfer", text)

    def test_exact_payout_finalized_but_not_cryptographic_link(self):
        x = self.cli()
        self.assertEqual(x["status"], "matching_payout_finalized")
        self.assertEqual(x["shellnet_stage"], "withdrawal_candidate_observed")
        self.assertEqual(x["payout"]["amount_raw"], "10000000")
        self.assertTrue(x["payout"]["canonical"])
        self.assertTrue(x["payout"]["finalized"])
        self.assertFalse(x["independent_source_to_destination_proof"])
        self.assertEqual(x["shellnet_evidence"], "snapshot")
        self.assertEqual(x["destination_evidence"], "synthetic_loopback")
        self.assertFalse(any("query" in c for c in self.node.calls))

    def test_cli_separates_bridge_event_and_token_credit(self):
        from bridge_credit import ASSETS, TRANSFER, ZERO
        x = self.cli()
        self.assertEqual(x["status"], "matching_payout_finalized")
        self.assertEqual(x["token_credit"]["status"], "not_observed")
        self.log["logIndex"] = "0x2"
        self.node.receipt["logs"].insert(0, {
            **self.log, "address": ASSETS[1]["address"], "logIndex": "0x1",
            "topics": [TRANSFER, "0x" + ZERO[2:].rjust(64, "0"), self.log["topics"][2]],
            "data": self.log["data"][:66],
        })
        result = self.cli()
        self.assertEqual(result["token_credit"]["status"], "observed_in_receipt")
        self.assertEqual(result["token_credit"]["transfer"]["log_index"], 1)
        self.assertTrue(result["payout"]["finalized"])

    def test_live_style_graphql_reads_the_four_source_records(self):
        x = self.cli(snapshot=False)
        self.assertEqual(x["status"], "matching_payout_finalized")
        self.assertEqual(len([c for c in self.node.calls if "query" in c]), 4)

    def test_amount_mismatch_does_not_confirm(self):
        self.log["data"] = "0x" + f"{10000001:064x}" + self.log["data"][66:]
        self.assertEqual(self.cli()["status"], "matching_event_not_in_receipt")

    def test_other_token_does_not_confirm(self):
        self.log["topics"][3] = "0x" + f"{3:064x}"
        self.assertEqual(self.cli()["status"], "matching_event_not_in_receipt")

    def test_reorg_does_not_confirm(self):
        self.node.canonical = "0x" + "a"*64
        x = self.cli()
        self.assertEqual(x["status"], "payout_not_canonical_at_rpc")
        self.assertFalse(x["payout"]["canonical"])

    def test_finality_lag(self):
        self.node.final_height = N - 1
        self.assertEqual(self.cli()["status"], "matching_payout_not_yet_finalized")

    def test_finality_unavailable(self):
        self.node.unavailable = {("eth_getBlockByNumber", ("finalized", False))}
        self.assertEqual(self.cli()["status"], "matching_payout_visible_finality_unknown")

    def test_pending_or_removed_receipt_not_final(self):
        self.node.receipt = None
        self.assertEqual(self.cli()["status"], "receipt_not_observed")

    def test_range_walk_and_empty_result(self):
        args = ("--payout-range", str(N-99), str(N))
        self.assertEqual(self.cli(*args)["status"], "matching_payout_finalized")
        f = next(c["params"][0] for c in self.node.calls if c.get("method") == "eth_getLogs")
        self.assertEqual(f["topics"], [self.log["topics"][0], None, *self.log["topics"][2:]])
        self.node.lookup = []
        self.assertEqual(self.cli(*args)["status"], "matching_payout_not_observed_in_range")

    def test_bad_lookup_receipt_agreement(self):
        self.node.lookup[0]["logIndex"] = "0x2"
        x = self.cli("--payout-range", str(N-99), str(N), status=2)
        self.assertIn("receipt log disagree", x["reason"])

    def test_ambiguous_lookup_refused(self):
        self.node.lookup.append(dict(self.log))
        x = self.cli("--payout-range", str(N-99), str(N), status=2)
        self.assertIn("multiple payouts", x["reason"])

    def test_bad_chain_is_refused_before_any_other_rpc(self):
        self.node.chain = 42161
        self.assertEqual(self.cli(status=2)["status"], "inconclusive")
        self.assertEqual([x.get("method") for x in self.node.calls], ["eth_chainId"])

    def test_bad_source_hash_refused_before_rpc(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "external.json"
            path.write_text(json.dumps(self.wanted | {"boc_sha256": "a"*64}))
            self.assertIn("boc_sha256 mismatch", self.cli(status=2, decoded=path)["reason"])
        self.assertEqual(self.node.calls, [])

    def test_rpc_outage_is_not_no_payout(self):
        self.node.unavailable = {("eth_getTransactionReceipt", ())}
        x = self.cli(status=2)
        self.assertEqual(x["shellnet_stage"], "withdrawal_candidate_observed")
        self.assertIn("HTTP 503", x["reason"])


if __name__ == "__main__":
    unittest.main()
