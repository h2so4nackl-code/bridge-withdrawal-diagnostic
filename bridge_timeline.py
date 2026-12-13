#!/usr/bin/env python3
"""Verify source history, anchor registration and payout together, offline."""
import argparse
import hashlib
import json
from pathlib import Path
import sys

from bridge_anchor import TOPIC, log_entry
from bridge_bundle import replay
from bridge_evm_inclusion import check, load, verify_block
from tracker import EVM_BRIDGE, Unavailable, quantity, require

SCHEMA="bridge-verified-timeline-v1"
CAPSULE="bridge-timeline-capsule-v1"


def check_timeline(bundle,anchor_evidence,payout_evidence,anchor_checkpoint=None,payout_checkpoint=None):
    require((anchor_checkpoint is None)==(payout_checkpoint is None),
            "provide both independently trusted block hashes, or neither")
    base=replay(bundle)
    expected=bundle["anchor_observation"]["providers"]["publicnode"]["anchor"]
    h,receipts,raw,ix=verify_block(anchor_evidence,expected["block"],expected["block_hash"],expected["tx"],
                                  anchor_checkpoint)
    require(raw is not None,"anchor raw transactions required")
    r=receipts[ix]
    require(quantity(r["status"],"anchor status")==1,"anchor transaction failed")
    matching=[]
    for log in r["logs"]:
        if log["address"].lower()==EVM_BRIDGE and log["topics"][:1]==[TOPIC]:
            if quantity(log["logIndex"],"anchor log index")==expected["index"]:
                matching.append(log_entry(log,expected["layer"]))
    require(matching==[expected],"committed anchor event differs from Shellnet history")
    require(int.from_bytes(bytes.fromhex(base["path"]["layer2"]["root_le"]),"little")==int(expected["root"]),
            "reconstructed Shellnet history root differs from committed event")

    payout=check(bundle,payout_evidence,payout_checkpoint,verdict=base)
    require(payout["transaction_hash_committed"] and payout["payout_calldata_committed"],
            "payout raw transactions required")
    payout_event=bundle["case"]["conclusion"]["payout"]
    require((expected["block"],expected["index"])<(payout["block_height"],payout_event["log_index"]),
            "anchor is not before payout in block/log order")
    ta=quantity(h["timestamp"],"anchor block time")
    tp=quantity(payout_evidence["block"]["timestamp"],"payout block time")
    require(0<ta<=tp,"anchor timestamp is after payout")
    return {"schema":SCHEMA,"status":"anchor_and_payout_commitments_verified",
            "source":{"block_hash":base["source_block"],"height":base["source_height"],
                      "history_layer":expected["layer"],"history_root_le":base["path"]["layer2"]["root_le"]},
            "anchor":{"block_height":expected["block"],"block_hash":expected["block_hash"],"timestamp":ta,
                      "tx_hash":expected["tx"],"log_index":expected["index"],"receipt_index":ix},
            "payout":payout | {"timestamp":tp,"log_index":payout_event["log_index"],
                               "token_id":base["token_id"],"amount_raw":base["amount_raw"],
                               "recipient":base["recipient"]},
            "seconds_from_anchor_to_payout":tp-ta,
            "both_caller_checkpoints_matched":anchor_checkpoint is not None,
            "chain_consensus_verified":False,"continuous_header_chain_verified":False,
            "full_zk_verified":False}


def digest(verdict):
    wire=json.dumps(verdict,sort_keys=True,separators=(",",":"),ensure_ascii=True,allow_nan=False)
    return hashlib.sha256(wire.encode("ascii")).hexdigest()


def unpack(capsule):
    require(isinstance(capsule,dict) and set(capsule)=={"schema","source_case","anchor_block","payout_block"}
            and capsule["schema"]==CAPSULE,"unsupported timeline capsule")
    return capsule["source_case"],capsule["anchor_block"],capsule["payout_block"]


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("bundle",type=Path,help="timeline capsule or original compact source case")
    parser.add_argument("anchor_evidence",type=Path,nargs="?")
    parser.add_argument("payout_evidence",type=Path,nargs="?")
    parser.add_argument("--anchor-block-hash",help="anchor hash from a trusted independent source")
    parser.add_argument("--payout-block-hash",help="payout hash from a trusted independent source")
    a=parser.parse_args()
    try:
        require((a.anchor_evidence is None)==(a.payout_evidence is None),
                "provide a capsule or both separate block evidence files")
        data=load(a.bundle)
        if a.anchor_evidence is None:
            inputs=unpack(data)
        else:
            inputs=data,load(a.anchor_evidence),load(a.payout_evidence)
        v=check_timeline(*inputs,a.anchor_block_hash,a.payout_block_hash)
        print(json.dumps(v | {"verdict_sha256":digest(v)},indent=2,sort_keys=True))
    except (OSError,ValueError,TypeError,KeyError,AttributeError,RecursionError,Unavailable) as err:
        print(json.dumps({"status":"not_verified","reason":str(err)}))
        return 2
    return 0


if __name__=="__main__":
    sys.exit(main())
