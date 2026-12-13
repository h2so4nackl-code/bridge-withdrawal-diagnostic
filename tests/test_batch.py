import csv
from http.server import ThreadingHTTPServer
import io
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch

from bridge_batch import classify, input_hashes, make_csv, run_batch
from test_destination import transfer
from test_tracker import CHAIN, EVM_BLOCK, Handler, N, PAYOUT, receipt
from tracker import Unavailable, Invalid

TOOL = Path(__file__).resolve().parents[1] / "bridge_batch.py"
OTHER = "0x" + "a"*64


class Input(unittest.TestCase):
    def setUp(self):
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.path = Path(work.name) / "hashes.txt"

    def test_utf8_bom_comments_normalization_and_dedup(self):
        self.path.write_text(f"# comment\n\n{PAYOUT}\n{PAYOUT[2:].upper()}\n {OTHER} \n", encoding="utf-8-sig")
        self.assertEqual(input_hashes(self.path), ([PAYOUT, OTHER],1))

    def test_reject_bad_hash_and_bound_large_input(self):
        self.path.write_text(f"{PAYOUT}\n=spreadsheetFormula\n")
        with self.assertRaisesRegex(Invalid, "line 2"):
            input_hashes(self.path)
        self.path.write_text("\n".join(f"{n:064x}" for n in range(21)))
        with self.assertRaisesRegex(Invalid, "20 unique"):
            input_hashes(self.path)

    def test_huge_comments_are_rejected(self):
        self.path.write_text("#" + "x"*16384)
        with self.assertRaisesRegex(Invalid, "16 KiB"):
            input_hashes(self.path)


class Behavior(unittest.TestCase):
    def test_credit_missing_is_not_finalized_with_credit(self):
        x = {"status":"destination_events_finalized", "payouts":[{"token_credit":{"status":"not_observed"}}]}
        self.assertEqual(classify(x), "finalized_with_unconfirmed_credit")

    def test_rate_limit_stops_remaining_requests(self):
        with patch("bridge_batch.check_chain"), patch("bridge_batch.inspect", side_effect=Unavailable("HTTP 429")) as inspect:
            d = run_batch(None, True, [PAYOUT, OTHER], 0)
        self.assertEqual(inspect.call_count, 1)
        self.assertEqual(d["result"], "partial")
        self.assertEqual(d["rows"][1]["status"], "not_checked_rate_limit")
        self.assertNotIn("checked_at_utc", d["rows"][1])

    def test_rate_limit_during_finality_also_stops(self):
        def scan(url, tx, fixture, row, chain_checked):
            row["finality_note"] = "HTTP 429"
            return "destination_events_finality_unknown"
        with patch("bridge_batch.check_chain"), patch("bridge_batch.inspect", side_effect=scan):
            d = run_batch(None, True, [PAYOUT, OTHER], 0)
        self.assertEqual(d["rows"][1]["status"], "not_checked_rate_limit")

    def test_isolated_rpc_error_allows_next_transaction(self):
        with patch("bridge_batch.check_chain"), patch("bridge_batch.inspect", side_effect=[Unavailable("HTTP 503"),"receipt_not_observed"]):
            d = run_batch(None, True, [PAYOUT, OTHER], 0)
        self.assertEqual(d["counts"], {"inconclusive":1,"receipt_not_observed":1})
        r = list(csv.DictReader(io.StringIO(make_csv(d))))
        self.assertEqual([x["issue_code"] for x in r], ["http_503",""])
        self.assertEqual(r[1]["shellnet_checked"], "no")

    def test_unexpected_chain_skips_all_receipt_reads(self):
        with patch("bridge_batch.check_chain", side_effect=Invalid("RPC does not report Arbitrum Sepolia")), patch("bridge_batch.inspect") as inspect:
            d = run_batch(None, True, [PAYOUT, OTHER], 0)
        inspect.assert_not_called()
        self.assertEqual(d["counts"], {"not_checked_chain_not_verified":2})


class ReceiptHandler(Handler):
    def do_POST(self):
        # Extend the loopback server with a receipt lookup different for each requested transaction.
        obj=json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        s=self.server
        s.calls.append(obj)
        method=obj["method"]
        if method=="eth_chainId":
            result=hex(CHAIN)
        elif method=="eth_getTransactionReceipt":
            result=s.receipt if obj["params"]==[PAYOUT] else None
        elif method=="eth_getBlockByNumber":
            result={"number":hex(N),"hash":EVM_BLOCK}
        else:
            self.send(418)
            return
        self.send(200,{"jsonrpc":"2.0","id":1,"result":result})


class Integration(unittest.TestCase):
    def test_complete_table_and_no_overwrite(self):
        node=ThreadingHTTPServer(("127.0.0.1",0),ReceiptHandler)
        node.calls, node.receipt=[],receipt()
        node.receipt["logs"][0]["logIndex"]="0x1"
        node.receipt["logs"].insert(0,transfer())
        self.addCleanup(node.server_close)
        threading.Thread(target=node.serve_forever, kwargs={"poll_interval":.03}, daemon=True).start()
        self.addCleanup(node.shutdown)
        with tempfile.TemporaryDirectory() as work:
            folder=Path(work)/"case"
            inp=Path(work)/"hashes.txt"
            inp.write_text(f"{PAYOUT}\n{PAYOUT}\n{OTHER}\n")
            args=[sys.executable,str(TOOL),str(inp),"--output-folder",str(folder),"--fixture","--rpc",
                  f"http://127.0.0.1:{node.server_port}/rpc"]
            p=subprocess.run(args,text=True,capture_output=True,timeout=8)
            self.assertEqual(p.returncode,0,p.stderr+p.stdout)
            self.assertEqual(json.loads(p.stdout)["counts"],{"finalized_with_token_credit":1,"receipt_not_observed":1})
            self.assertEqual([c["method"] for c in node.calls].count("eth_chainId"),1)
            rows=list(csv.DictReader(io.StringIO((folder/"results.csv").read_text())))
            self.assertEqual([r["tx_hash"] for r in rows],[PAYOUT,OTHER])
            self.assertEqual((folder/"recheck.txt").read_text().splitlines(),[OTHER])
            self.assertIn("SIMULATION ONLY",(folder/"summary.md").read_text())
            evidence=(folder/"evidence.json").read_bytes()
            p=subprocess.run(args,text=True,capture_output=True,timeout=8)
            self.assertEqual(p.returncode,3)
            self.assertEqual(evidence,(folder/"evidence.json").read_bytes())
            self.assertEqual([c["method"] for c in node.calls].count("eth_chainId"),1)
            inp.write_text("invalid")
            p=subprocess.run(args,text=True,capture_output=True,timeout=8)
            self.assertEqual(p.returncode,2)
            self.assertEqual([c["method"] for c in node.calls].count("eth_chainId"),1)
