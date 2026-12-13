import unittest
from unittest.mock import patch

from bridge_audit import SCHEMA, ReplayReader, evaluate, projected, replay
from test_destination import transfer
from test_tracker import CHAIN, EVM_BLOCK, N, PAYOUT, receipt
from tracker import Invalid


def observation(method, args, data):
    return {"method":method,"params":args,"result":data}


def capture_doc():
    r=receipt()
    r["logs"][0]["logIndex"]="0x1"
    r["logs"].insert(0,transfer())
    block={"hash":EVM_BLOCK,"number":hex(N)}
    steps=[observation("eth_chainId",[],hex(CHAIN)),
           observation("eth_getTransactionReceipt",[PAYOUT],r),
           observation("eth_getBlockByNumber",[hex(N),False],block),
           observation("eth_getBlockByNumber",["finalized",False],dict(block))]
    rr=ReplayReader(steps)
    x=evaluate(PAYOUT,rr,False)
    rr.finish()
    return {"schema":SCHEMA,"scope":"Arbitrum Sepolia Bridge v0.10.0, destination only","tx":PAYOUT,
            "source_checked":False,"observed_at_utc":"2026-12-11T00:00:00+00:00",
            "rpc_observations":steps,"diagnosis":x}


class Audit(unittest.TestCase):
    def test_exact_credit_and_finality_replay_never_accesses_network(self):
        x=capture_doc()
        self.assertEqual(x["diagnosis"]["payouts"][0]["token_credit"]["status"],"observed_in_receipt")
        with patch("bridge_destination.rpc") as live:
            out=replay(x)
        live.assert_not_called()
        self.assertEqual(out["status"],"reproduced")
        self.assertFalse(out["rpc_authenticity_verified"])
        self.assertFalse(out["shellnet_checked"])

    def test_modified_summary_rejected_even_without_checksum(self):
        x=capture_doc()
        x["diagnosis"]["receipt_block"]["finalized"]=False
        with self.assertRaisesRegex(Invalid,"offline recomputation"):
            replay(x)

    def test_modified_transfer_amount_rejected(self):
        x=capture_doc()
        x["rpc_observations"][1]["result"]["logs"][0]["data"]="0x"+"0"*63+"1"
        with self.assertRaisesRegex(Invalid,"offline recomputation"):
            replay(x)

    def test_reordered_or_missing_transcript_is_refused(self):
        x=capture_doc()
        x["rpc_observations"].reverse()
        with self.assertRaisesRegex(Invalid,"order"):
            replay(x)
        x=capture_doc()
        x["rpc_observations"].pop()
        with self.assertRaisesRegex(Invalid,"missing"):
            replay(x)

    def test_changed_rpc_scope_refused(self):
        x=capture_doc()
        x["rpc_observations"][3]["params"]=["latest",False]
        with self.assertRaisesRegex(Invalid,"arguments"):
            replay(x)

    def test_recorded_finality_outage_replays_as_unknown(self):
        x=capture_doc()
        last=x["rpc_observations"][3]
        last.pop("result")
        last["unavailable"]=True
        rr=ReplayReader(x["rpc_observations"])
        x["diagnosis"]=evaluate(PAYOUT,rr,False)
        self.assertEqual(replay(x)["destination_status"],"destination_events_finality_unknown")

    def test_wrong_chain_no_extra_calls(self):
        x=capture_doc()
        x["rpc_observations"][0]["result"]="0x1"
        with self.assertRaisesRegex(Invalid,"extra"):
            replay(x)

    def test_zero_receipt_does_not_make_case_failed(self):
        x=capture_doc()
        x["rpc_observations"][1]["result"]=None
        x["rpc_observations"]=x["rpc_observations"][:2]
        x["diagnosis"]={"status":"receipt_not_observed"}
        self.assertEqual(replay(x)["destination_status"],"receipt_not_observed")

    def test_projection_omits_unneeded_block_data(self):
        self.assertEqual(projected("eth_getBlockByNumber",{"hash":"0x1","number":"0x2","transactions":[1]}),
                         {"hash":"0x1","number":"0x2"})


if __name__=="__main__":
    unittest.main()
