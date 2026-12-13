from copy import deepcopy
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path
import unittest

from bridge_diagnose_zk import diagnose, fetch_all, live_rpc
from bridge_evm_inclusion import load
from tracker import Invalid, Unavailable

ROOT=Path(__file__).resolve().parents[1]
C=load(ROOT/"examples/usdc-destination-zk.json")
RT=load(ROOT/"examples/nackl-zk-runtime.json")
TX=C["transaction"]["hash"]
B=C["block_evidence"]["block"]
T=C["transaction"]
RECS=C["block_evidence"]["receipts"]

def rpc(name,m,p):
    if m=="eth_chainId": return "0x66eee"
    if m=="eth_getTransactionByHash": return T
    if m=="eth_getBlockByNumber":
        return {"number":hex(int(B["number"],16)+20)} if p[0]=="finalized" else B
    if m=="eth_getBlockReceipts": return RECS
    if m=="eth_getRawTransactionByHash":
        return C["block_evidence"]["raw_transactions"][B["transactions"].index(p[0])]
    raise AssertionError(m)

def available():
    try: return version("py-evm")=="0.12.1b1"
    except PackageNotFoundError: return False

class HashZK(unittest.TestCase):
    def test_collection_exact_and_receipt_metadata_reconstructed(self):
        e,final=fetch_all(TX,rpc)
        self.assertEqual(e["transaction"],T)
        self.assertEqual(e["block_evidence"]["receipts"],RECS)
        self.assertEqual(e["block_evidence"]["raw_transactions"],C["block_evidence"]["raw_transactions"])
        self.assertEqual(set(final),{"arbitrum","publicnode"})

    def test_raw_lookup_fallback_between_providers(self):
        def read(n,m,p):
            if n=="publicnode" and m=="eth_getRawTransactionByHash":
                raise Unavailable("test provider missing raw input")
            return rpc(n,m,p)
        e,_=fetch_all(TX,read)
        self.assertEqual(e["block_evidence"]["raw_transactions"],C["block_evidence"]["raw_transactions"])

    def test_missing_transaction_is_not_verified(self):
        def read(n,m,p): return None if m=="eth_getTransactionByHash" else rpc(n,m,p)
        with self.assertRaisesRegex(Unavailable,"not mined"):
            fetch_all(TX,read)

    def test_provider_transaction_disagreement(self):
        def read(n,m,p):
            return T|{"input":T["input"]+"00"} if m=="eth_getTransactionByHash" and n=="arbitrum" else rpc(n,m,p)
        with self.assertRaisesRegex(Invalid,"disagree on the transaction"):
            fetch_all(TX,read)

    def test_provider_receipt_disagreement(self):
        r=deepcopy(RECS)
        r[1]["cumulativeGasUsed"]="0x1"
        def read(n,m,p):
            return r if m=="eth_getBlockReceipts" and n=="arbitrum" else rpc(n,m,p)
        with self.assertRaisesRegex(Invalid,"disagree on committed receipt"):
            fetch_all(TX,read)

    def test_recent_finality_and_unavailable_finality_are_distinct(self):
        def fake(e,r): return {"payout":{"height":int(B["number"],16)}}
        _,ok=diagnose(TX,RT,rpc,fake)
        self.assertEqual(ok["destination_finality"]["status"],"reported_finalized_by_both_rpcs")
        def read(n,m,p):
            if n=="publicnode" and m=="eth_getBlockByNumber" and p[0]=="finalized":return None
            return rpc(n,m,p)
        _,pending=diagnose(TX,RT,read,fake)
        self.assertEqual(pending["destination_finality"]["status"],"not_corroborated")

    def test_send_methods_are_rejected(self):
        with self.assertRaisesRegex(Invalid,"only documented public read"):
            live_rpc("arbitrum","eth_sendRawTransaction",[])

    @unittest.skipUnless(available(),"optional EVM not installed")
    def test_complete_real_evidence_fixture_through_pairing(self):
        _,v=diagnose(TX,RT,rpc)
        self.assertTrue(v["original_pairing"])
        self.assertEqual(v["token_credit"]["asset"],"USDC")
        self.assertFalse(v["independent_historical_state_authentication"])
