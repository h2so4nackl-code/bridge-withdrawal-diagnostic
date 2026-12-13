"""Replay observed Shellnet rows with purely synthetic EVM responses."""

import base64
import hashlib
from http.server import ThreadingHTTPServer
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import unittest

from test_tracker import CHAIN, EVM_BRIDGE, EVM_BLOCK, Handler, N, NULLIFIER, PAYOUT, SCRIPT, receipt


class NacklCanary(unittest.TestCase):
    def setUp(self):
        data = json.loads(
            (Path(__file__).parent / "fixtures" / "shellnet_nackl_canary.json").read_text()
        )
        self.source = data["source_tx"]
        shell = data["observed"]
        event = shell[data["event"]]
        self.block_hash = event["block_id"]
        self.boc_hash = hashlib.sha256(base64.b64decode(event["boc"], validate=True)).hexdigest()
        self.expected = data["expected"]
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.binding_path = Path(t.name) / "synthetic-binding.json"
        # This nullifier and all EVM receipts in these tests are synthetic;
        # the replay does not claim the testnet withdrawal was paid out.
        binding = dict(
            schema=1, chain_id=CHAIN, dst_bridge=EVM_BRIDGE, source_tx=self.source,
            bridge_tx=data["bridge_tx"], withdrawal_message=data["event"],
            block_hash=self.block_hash, boc_sha256=self.boc_hash, nullifier=NULLIFIER, **self.expected
        )
        raw = json.dumps(binding).encode()
        self.binding_path.write_bytes(raw)
        self.binding_args = [
            "--binding", str(self.binding_path), "--binding-sha256", hashlib.sha256(raw).hexdigest(),
        ]
        server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.node = server
        self.url = f"http://127.0.0.1:{server.server_port}"
        self.addCleanup(server.server_close)
        server.shell, server.fail, server.calls = shell, False, []
        server.chain, server.canonical, server.final_height = CHAIN, EVM_BLOCK, N
        server.receipt = receipt()
        self.log = server.receipt["logs"][0]
        self.log["topics"][2:] = ["0x" + self.expected["recipient"][2:].rjust(64, "0"), "0x" + f"{1:064x}"]
        self.log["data"] = "0x" + f"{int(self.expected['amount_raw']):064x}" + "0" * 24 + "b" * 40
        server.lookup = []
        worker = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": .03}, daemon=True)
        worker.start()
        self.addCleanup(server.shutdown)

    def cli(self, *args, status=0):
        proc = subprocess.run(
            [sys.executable, str(SCRIPT), self.source, "--fixture",
             "--shellnet", self.url + "/graphql", "--rpc", self.url + "/rpc", *args],
            text=True, capture_output=True, timeout=10,
        )
        self.assertEqual(proc.returncode, status, proc.stderr + proc.stdout)
        return json.loads(proc.stdout)

    def test_observed_shellnet_candidate_is_not_a_payout(self):
        result = self.cli()
        self.assertEqual(result["last_shellnet_stage"], "withdrawal_candidate_observed")
        self.assertEqual(result["payout_check"], "not_performed")
        self.assertEqual(result["evidence"]["block_hash"], self.block_hash)
        self.assertEqual(result["evidence"]["boc_sha256"], self.boc_hash)
        self.assertNotIn("payout", result["evidence"])
        self.assertEqual(len(self.node.calls), 4)
        self.assertTrue(all("query" in call for call in self.node.calls))

    def test_empty_payout_window_is_not_a_failure(self):
        result = self.cli(*self.binding_args, "--payout-range", str(N - 1), str(N))
        self.assertEqual(result["last_shellnet_stage"], "withdrawal_candidate_observed")
        self.assertEqual(result["payout_check"], "payout_not_observed_in_supplied_range")
        self.assertNotIn("payout", result["evidence"])

    def test_synthetic_matching_receipt_remains_conditional(self):
        result = self.cli(*self.binding_args, "--payout-tx", PAYOUT)
        self.assertEqual(result["payout_check"], "payout_matches_supplied_binding")
        self.assertFalse(result["evidence"]["payout"]["binding_verified_by_tracker"])
        self.assertEqual(result["evidence"]["payout"]["finality"], "reported_finalized_by_rpc")

    def test_correct_recipient_with_wrong_amount_is_rejected(self):
        self.log["data"] = "0x" + f"{int(self.expected['amount_raw']) + 1:064x}" + self.log["data"][66:]
        result = self.cli(*self.binding_args, "--payout-tx", PAYOUT, status=2)
        self.assertEqual(result["payout_check"], "inconclusive")
        self.assertIn("payout fields", result["reason"])
        self.assertNotIn("payout", result["evidence"])

    def test_correct_amount_with_wrong_recipient_is_rejected(self):
        self.log["topics"][2] = "0x" + "0" * 24 + "a" * 40
        result = self.cli(*self.binding_args, "--payout-tx", PAYOUT, status=2)
        self.assertEqual(result["payout_check"], "inconclusive")
        self.assertIn("payout fields", result["reason"])
        self.assertNotIn("payout", result["evidence"])

    def test_correct_recipient_and_amount_with_wrong_token_is_rejected(self):
        self.log["topics"][3] = "0x" + f"{3:064x}"
        result = self.cli(*self.binding_args, "--payout-tx", PAYOUT, status=2)
        self.assertEqual(result["last_shellnet_stage"], "withdrawal_candidate_observed")
        self.assertEqual(result["payout_check"], "inconclusive")
        self.assertIn("payout fields", result["reason"])
        self.assertNotIn("payout", result["evidence"])

    def test_rpc_outage_is_not_no_payout(self):
        self.node.unavailable = {("eth_getTransactionReceipt", ())}
        result = self.cli(*self.binding_args, "--payout-tx", PAYOUT, status=2)
        self.assertEqual(result["last_shellnet_stage"], "withdrawal_candidate_observed")
        self.assertEqual(result["payout_check"], "inconclusive")
        self.assertIn("HTTP 503", result["reason"])
        self.assertNotIn("payout", result["evidence"])

    def test_finality_lag_then_finalized(self):
        self.node.final_height = N - 1
        pending = self.cli(*self.binding_args, "--payout-tx", PAYOUT)
        self.assertEqual(pending["payout_check"], "payout_matches_supplied_binding")
        self.assertEqual(pending["evidence"]["payout"]["finality"], "unverified")
        self.node.final_height = N
        done = self.cli(*self.binding_args, "--payout-tx", PAYOUT)
        self.assertEqual(done["evidence"]["payout"]["finality"], "reported_finalized_by_rpc")
        self.assertFalse(done["evidence"]["payout"]["binding_verified_by_tracker"])

    def test_finality_endpoint_failure_does_not_confirm_finality(self):
        self.node.unavailable = {("eth_getBlockByNumber", ("finalized", False))}
        result = self.cli(*self.binding_args, "--payout-tx", PAYOUT)
        self.assertEqual(result["payout_check"], "payout_matches_supplied_binding")
        self.assertEqual(result["evidence"]["payout"]["finality"], "unverified")

    def test_duplicate_matching_logs_are_inconclusive(self):
        self.node.receipt["logs"].append(dict(self.log))
        result = self.cli(*self.binding_args, "--payout-tx", PAYOUT, status=2)
        self.assertEqual(result["payout_check"], "inconclusive")
        self.assertIn("ambiguous matching", result["reason"])
        self.assertNotIn("payout", result["evidence"])
