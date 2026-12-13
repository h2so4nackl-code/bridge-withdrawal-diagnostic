from copy import deepcopy
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path
import unittest

from bridge_evm_inclusion import load
from bridge_state_live import CASES, collect, read_target
from tracker import EVM_BRIDGE, TOPIC, Invalid, Unavailable

ROOT=Path(__file__).resolve().parents[1]
RT=load(ROOT/"examples/nackl-zk-runtime.json")
SNAP=load(ROOT/"examples/nackl-zk-live-capture.json")
B=SNAP["block"]
TX="0x"+"ab"*32
HEIGHT=int(B["number"],16)

def receipt():
    identity={"transactionHash":TX,"blockHash":B["hash"],"blockNumber":B["number"]}
    return identity|{"status":"0x1","logs":[identity|{"address":EVM_BRIDGE,"topics":[TOPIC],"removed":False}]}

def rpc(m,p):
    if m=="eth_chainId": return "0x66eee"
    if m=="eth_getBlockByNumber":
        assert p[0] in ("latest",B["number"])
        return B
    if m=="eth_getTransactionReceipt":
        assert p==[TX]
        return receipt()
    if m=="eth_getCode":
        assert p[1]==B["number"]
        return SNAP["bridge_code"]
    if m=="eth_getProof":
        assert p[1:]==[[],B["number"]]
        return SNAP["accounts"][next(k for k,v in CASES.items() if v==p[0])]
    raise AssertionError(m)

def available():
    try: return version("py-evm")=="0.12.1b1"
    except PackageNotFoundError: return False

class LiveCapture(unittest.TestCase):
    def test_receipt_polling_read_only(self):
        r=iter([None,None,receipt()])
        tick=[0]
        def pause(s): tick[0]+=s
        self.assertEqual(read_target(lambda m,p:next(r),TX,8,clock=lambda:tick[0],pause=pause),
                         (HEIGHT,B["hash"]))
        self.assertEqual(tick[0],4)

    def test_no_receipt_bounded(self):
        with self.assertRaisesRegex(Unavailable,"deadline"):
            read_target(lambda m,p:None,TX,0)

    def test_only_bridge_payout_receipts(self):
        bad=receipt()
        bad["logs"][0]["address"]="0x"+"01"*20
        with self.assertRaisesRegex(Invalid,"Bridge payout event"):
            read_target(lambda m,p:bad,TX,0)

    def test_old_payout_is_not_replaced_with_head(self):
        def read(m,p):
            if m=="eth_getTransactionReceipt":
                r=receipt()
                r["blockNumber"]=r["logs"][0]["blockNumber"]=hex(HEIGHT-100)
                return r
            return rpc(m,p)
        with self.assertRaisesRegex(Invalid,"outside the configured live window"):
            collect(RT,read,rpc,TX)

    def test_different_receipt_height_or_hash_does_not_save_state(self):
        def second(m,p):
            if m=="eth_getTransactionReceipt":
                r=receipt()
                r["blockHash"]=r["logs"][0]["blockHash"]="0x"+"02"*32
                return r
            return rpc(m,p)
        with self.assertRaisesRegex(Invalid,"same payout receipt block"):
            collect(RT,rpc,second,TX)

    def test_header_check_rejects_modified_second_provider(self):
        def second(m,p):
            if m=="eth_getBlockByNumber":
                b=deepcopy(B); b["stateRoot"]="0x"+"02"*32; return b
            return rpc(m,p)
        with self.assertRaisesRegex(Invalid,"reconstructed hash"):
            collect(RT,rpc,second)

    @unittest.skipUnless(available(),"optional EVM not installed")
    def test_replays_real_head_account_proofs(self):
        e,v=collect(RT,rpc,rpc)
        self.assertEqual(e,SNAP)
        self.assertFalse(v["payout_block_state_authenticated"])
        self.assertEqual(v["block_height"],HEIGHT)

    @unittest.skipUnless(available(),"optional EVM not installed")
    def test_payout_mode_state_pipeline_with_simulated_receipts(self):
        e,v=collect(RT,rpc,rpc,TX)
        self.assertEqual(e,SNAP)
        self.assertFalse(v["independent_chain_consensus_verification"])
