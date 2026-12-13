from copy import deepcopy
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path
import unittest

from bridge_destination_zk import check_logs, verify
from bridge_evm_inclusion import load
from bridge_zk import parse_withdraw
from tracker import Invalid

ROOT=Path(__file__).resolve().parents[1]
C=load(ROOT/"examples/usdc-destination-zk.json")
RT=load(ROOT/"examples/nackl-zk-runtime.json")
PUB=parse_withdraw(C["transaction"]["input"])[0]
TX=C["transaction"]["hash"]
HEIGHT=int(C["transaction"]["blockNumber"],16)
BLOCK=C["transaction"]["blockHash"]
REC=C["block_evidence"]["receipts"][1]

def available():
    try: return version("py-evm")=="0.12.1b1"
    except PackageNotFoundError: return False

class DestinationZK(unittest.TestCase):
    def no_execute(self,*_args):
        self.fail("unvalidated destination evidence reached the local EVM")

    @unittest.skipUnless(available(),"optional EVM not installed")
    def test_verify_real_usdc_pairing_and_transfer(self):
        v=verify(C,RT,BLOCK)
        self.assertTrue(v["original_pairing"])
        self.assertEqual(v["payout"]["amount_raw"],"500")
        self.assertEqual(v["token_credit"]["asset"],"USDC")
        self.assertEqual(v["token_credit"]["expected_kind"],"bridge_custody")
        self.assertFalse(v["source_event_independently_reconstructed"])
        self.assertFalse(v["independent_historical_state_authentication"])

    @unittest.skipUnless(available(),"optional EVM not installed")
    def test_reuse_same_checker_for_nackl(self):
        d=deepcopy(C)
        d["transaction"]=load(ROOT/"examples/nackl-public-transaction.json")
        d["block_evidence"]=load(ROOT/"examples/nackl-sepolia-inclusion.json")
        v=verify(d,RT)
        self.assertEqual(v["token_credit"]["expected_kind"],"mint")
        self.assertEqual(v["payout"]["amount_raw"],"10000000")

    def test_receipt_only_is_rejected(self):
        d=deepcopy(C)
        d["block_evidence"]["raw_transactions"]=None
        with self.assertRaisesRegex(Invalid,"raw transactions"):
            verify(d,RT,execute=self.no_execute)

    def test_modified_payout_call_data_is_rejected(self):
        d=deepcopy(C)
        t=d["transaction"]
        t["input"]=t["input"][:-2]+("ab" if t["input"][-2:]!="ab" else "cd")
        with self.assertRaisesRegex(Invalid,"committed transaction"):
            verify(d,RT,execute=self.no_execute)

    def test_wrong_checkpoint_is_rejected(self):
        with self.assertRaisesRegex(Invalid,"checkpoint"):
            verify(C,RT,"0x"+"33"*32,execute=self.no_execute)

    def test_exact_credit_and_bridge_log_agree(self):
        with self.assertRaisesRegex(Invalid,"Bridge event amount"):
            check_logs(PUB|{"amount":501},REC,TX,HEIGHT,BLOCK)
        d=deepcopy(REC)
        del d["logs"][0]
        with self.assertRaisesRegex(Invalid,"exact ERC-20 credit"):
            check_logs(PUB,d,TX,HEIGHT,BLOCK)

    def test_wrong_public_chain_does_not_match(self):
        with self.assertRaisesRegex(Invalid,"different Bridge or chain"):
            check_logs(PUB|{"chain_id":1},REC,TX,HEIGHT,BLOCK)
