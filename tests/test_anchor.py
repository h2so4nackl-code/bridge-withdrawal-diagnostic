import json
from pathlib import Path
import unittest
from unittest.mock import patch

from bridge_anchor import TOPIC, check, choose, log_entry, provider_anchor, source_root, word
from tracker import CHAIN, EVM_BRIDGE, Invalid

ROOT=Path(__file__).resolve().parents[1]
CASE=json.loads((ROOT/"examples/full-nackl-case.json").read_text())
ORIGIN=json.loads((ROOT/"examples/nackl-source-origin.json").read_text())
TX=json.loads((ROOT/"examples/nackl-public-transaction.json").read_text())
PI=json.loads((ROOT/"examples/nackl-public-input-check.json").read_text())["public_inputs"]
WANT=int(PI["final_root"])
LAYER=int(PI["anchor_layer"])
HEIGHT=336938079
PRE=336931270
P_HASH=TX["blockHash"]
A_HASH="0x"+"7"*64
A_TX="0x"+"8"*64


def event(block=PRE,index=2,root=WANT,source_height=2048000):
    return {"address":EVM_BRIDGE,"topics":[TOPIC,word(LAYER)],"removed":False,"blockNumber":hex(block),
            "blockHash":A_HASH,"transactionHash":A_TX,"logIndex":hex(index),
            "data":word(root)+word(source_height)[2:]}


def ctx():
    return {"payout_height":HEIGHT,"payout_block_hash":P_HASH,"payout_index":1,"layer":LAYER,
            "root":WANT,"thread":"0"*68,"source_height":2047709}


class Anchors(unittest.TestCase):
    def test_exact_published_selector_and_little_endian_root(self):
        self.assertEqual(TOPIC,"0xa107038a79964f3eb528acbade584d60e11790b79033d6ca561747c916e2522d")
        e=log_entry(event(),LAYER)
        def gql(url,query,approved):
            return {"data":{"blockchain":{"blockByHeight":{"id":"a"*64,"block_id":"a"*64,"thread_id":"0"*68,
              "height":2048000,"history_proofs":[{"layer":LAYER,"root_hash":WANT.to_bytes(32,"little").hex()}]}}}}
        self.assertTrue(source_root(e,ctx(),send=gql)["matches_destination_anchor"])

    def test_missing_or_unexpected_emitter(self):
        with self.assertRaisesRegex(Invalid,"unexpected"):
            log_entry(event() | {"address":"0x"+"a"*40},LAYER)

    def test_same_block_anchor_after_payout_is_not_eligible(self):
        e=log_entry(event(block=HEIGHT,index=2),LAYER)
        self.assertEqual(choose([e],WANT,(HEIGHT,1)),(None,[]))

    def test_same_block_anchor_before_payout_is_eligible(self):
        e=log_entry(event(block=HEIGHT,index=1),LAYER)
        self.assertEqual(choose([e],WANT,(HEIGHT,2)),(e,[]))

    def test_newer_appends_are_counted_only_before_payout(self):
        a,b,c=(log_entry(v,LAYER) for v in (event(),event(block=PRE+1,root=1),event(block=HEIGHT,index=2,root=2)))
        self.assertEqual(choose([c,a,b],WANT,(HEIGHT,1)),(a,[b]))

    def test_duplicate_positions_rejected(self):
        a=log_entry(event(),LAYER)
        with self.assertRaisesRegex(Invalid,"duplicate"):
            choose([a,a],WANT,(HEIGHT,1))

    def test_provider_receipt_and_finality_checks(self):
        raw=event()
        def reader(url,m,p,dry):
            if m=="eth_chainId":return hex(CHAIN)
            if m=="eth_getLogs":
                return [raw] if int(p[0]["fromBlock"],16)<=PRE<=int(p[0]["toBlock"],16) else []
            if m=="eth_getTransactionReceipt":
                return {"status":"0x1","transactionHash":A_TX,"blockHash":A_HASH,"blockNumber":hex(PRE),"logs":[raw]}
            if p[0]=="finalized":
                return {"number":hex(HEIGHT)}
            h=int(p[0],16)
            return {"number":p[0],"hash":P_HASH if h==HEIGHT else A_HASH}
        v=provider_anchor("fixture",PRE-1,ctx(),read=reader)
        self.assertEqual(v["status"],"anchor_registered_before_payout")
        self.assertEqual(v["anchor"]["tx"],A_TX)
        self.assertTrue(v["within_128_slot_window_inferred_from_logs"])

    def test_unavailable_second_provider_stays_inconclusive(self):
        def fake_link(case, origin, program, abi, public_inputs):
            public_inputs.update({k:int(v) for k,v in PI.items()} | {"receipt_block_hash":P_HASH,"receipt_block_height":HEIGHT})
            return {"destination_transaction":TX["hash"]}
        def provider(url,start,ctx):
            if "publicnode" in url:
                return {"status":"anchor_registered_before_payout","anchor":log_entry(event(),LAYER)}
            raise Invalid("unavailable")
        with patch("bridge_anchor.verify",side_effect=fake_link):
            r=check(CASE, ORIGIN, TX, None, None, PRE-100, read_provider=provider)
        self.assertEqual(r["status"],"provider_evidence_inconclusive")
        self.assertFalse(r["independent_offline_zk_verification"])
