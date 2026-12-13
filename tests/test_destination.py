from http.server import ThreadingHTTPServer
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import unittest

from bridge_credit import ASSETS, TRANSFER
from bridge_support import verify_bundle, markdown
from test_tracker import CHAIN, EVM_BLOCK, Handler, N, PAYOUT, RECIPIENT, receipt

SCRIPT = Path(__file__).resolve().parents[1] / "bridge_destination.py"


def transfer(idx=0, amount=123):
    a = ASSETS[3]
    return {"address": a["address"], "removed": False, "transactionHash": PAYOUT, "blockNumber": hex(N),
            "blockHash": EVM_BLOCK, "logIndex": hex(idx),
            "topics": [TRANSFER, "0x"+a["from"][2:].rjust(64,"0"), "0x"+RECIPIENT[2:].rjust(64,"0")],
            "data": "0x"+format(amount,"064x")}


class QuickDestination(unittest.TestCase):
    def setUp(self):
        node = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.node = node
        node.calls, node.receipt = [], receipt()
        node.chain, node.canonical, node.final_height = CHAIN, EVM_BLOCK, N
        self.payout = node.receipt["logs"][0]
        self.payout["logIndex"] = "0x1"
        node.receipt["logs"].insert(0, transfer())
        self.url = f"http://127.0.0.1:{node.server_port}"
        self.addCleanup(node.server_close)
        threading.Thread(target=node.serve_forever, kwargs={"poll_interval": .03}, daemon=True).start()
        self.addCleanup(node.shutdown)

    def cli(self, *args, status=0):
        proc = subprocess.run([sys.executable, str(SCRIPT), PAYOUT, "--fixture", "--rpc", self.url+"/rpc", *args],
                              capture_output=True, text=True, timeout=8)
        self.assertEqual(proc.returncode, status, proc.stderr+proc.stdout)
        return json.loads(proc.stdout)

    def test_hash_to_receipt_without_touching_shellnet(self):
        x = self.cli()
        self.assertEqual(x["status"], "destination_events_finalized")
        self.assertEqual(x["shellnet_evidence"], "not_checked")
        self.assertFalse(x["independent_source_to_destination_proof"])
        self.assertEqual([r["method"] for r in self.node.calls],
                         ["eth_chainId","eth_getTransactionReceipt","eth_getBlockByNumber","eth_getBlockByNumber"])
        self.assertEqual(x["payouts"][0]["token_credit"]["transfer"]["log_index"], 0)

    def test_mixed_distinct_payouts_are_reported_per_event(self):
        second = dict(self.payout)
        second.update(logIndex="0x3", topics=list(second["topics"]), data="0x"+f"{555:064x}"+second["data"][66:])
        second["topics"][1] = "0x" + "a"*64
        second["topics"][2] = "0x" + "0"*24 + "b"*40
        row = transfer(idx=2, amount=555)
        row["topics"][2] = second["topics"][2]
        self.node.receipt["logs"].extend([row,second])
        x = self.cli()
        self.assertEqual([p["token_credit"]["transfer"]["log_index"] for p in x["payouts"]], [0,2])

    def test_repeat_fields_do_not_reuse_one_credit_for_two_events(self):
        second = dict(self.payout)
        second["logIndex"] = "0x2"
        second["topics"] = list(second["topics"])
        second["topics"][1] = "0x"+"a"*64
        self.node.receipt["logs"].append(second)
        x = self.cli()
        self.assertEqual([p["token_credit"]["status"] for p in x["payouts"]], ["ambiguous_repeated_payout_fields"]*2)
        self.assertTrue(all("transfer" not in p["token_credit"] for p in x["payouts"]))

    def test_duplicate_bridge_identity_is_inconclusive(self):
        self.node.receipt["logs"].append(dict(self.payout))
        self.assertIn("duplicate Bridge event identity", self.cli(status=2)["reason"])

    def test_reverted_and_missing_receipts_are_distinct(self):
        self.node.receipt["status"] = "0x0"
        self.assertEqual(self.cli()["status"], "supplied_destination_tx_reverted")
        self.node.receipt = None
        self.assertEqual(self.cli()["status"], "receipt_not_observed")

    def test_erc20_without_matching_bridge_event_is_not_a_bridge_payment(self):
        self.node.receipt["logs"] = [transfer()]
        x = self.cli()
        self.assertEqual(x["status"], "no_bridge_payout_in_receipt")
        self.assertNotIn("payouts",x)

    def test_wrong_rpc_chain_refuses_receipt_request(self):
        self.node.chain = 42161
        self.assertEqual(self.cli(status=2)["status"], "inconclusive")
        self.assertEqual([r["method"] for r in self.node.calls],["eth_chainId"])

    def test_canonicality_and_finality_separate(self):
        self.node.final_height = N-1
        self.assertEqual(self.cli()["status"], "destination_events_not_yet_finalized")
        self.node.unavailable = {("eth_getBlockByNumber",("finalized",False))}
        self.assertEqual(self.cli()["status"], "destination_events_finality_unknown")
        self.node.canonical = "0x"+"a"*64
        self.assertEqual(self.cli()["status"], "payout_not_canonical_at_rpc")

    def test_support_packet_does_not_claim_source_or_use_fixture_link(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp)/"case"
            self.cli("--support-bundle",str(path))
            self.assertEqual(verify_bundle(path)["status"],"integrity_ok")
            summary = (path/"support.md").read_text()
            self.assertIn("Shellnet source was not checked",summary)
            self.assertIn("SIMULATION ONLY",summary)
            self.assertNotIn("sepolia.arbiscan.io",summary)

    def test_no_bridge_result_never_claims_finalized_event(self):
        self.node.receipt["logs"] = []
        self.assertIn("No pinned Bridge payout event",markdown(self.cli()))
