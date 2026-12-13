#!/usr/bin/env python3
"""Verify the Circuit 4 nullifier against captured public Bridge evidence."""
import argparse
import json
from pathlib import Path
import sys

from bridge_casebook import replay
from bridge_origin import SCHEMA, load, locate, origin_from_case, tracked_entries
from bridge_poseidon import FR, dense_root, hash_bytes, hash_fields
from tracker import AN_BRIDGE, CHAIN, EVM_BRIDGE, Unavailable, hx, require


def derive_nullifier(block_hash, token_id, amount, recipient, sender, pos):
    require(type(token_id) is int and token_id in (1,3),"unsupported Circuit 4 token ID")
    require(type(amount) is int and 0<amount<2**64,"invalid Circuit 4 amount")
    require(type(pos) is int and 0<=pos<256,"event position outside Circuit 4 bounds")
    block=bytes.fromhex(hx(block_hash,64,"block ID"))
    sender_raw=bytes.fromhex(hx(sender,64,"sender account"))
    recip=bytes.fromhex(hx(recipient,40,"recipient"))
    out=hash_fields([int.from_bytes(block,"little")%FR, token_id, amount,
                     int.from_bytes(recip[:10],"big"), int.from_bytes(recip[10:],"big"),
                     int.from_bytes(sender_raw,"little")%FR, pos])
    return f"0x{out:064x}"


def rebuild_event_root(block):
    ordered=tracked_entries(block)
    require(1<=len(ordered)<=256,"unsupported Circuit 4 event-tree size")
    return dense_root([
        hash_bytes(bytes.fromhex(route[0])+bytes.fromhex(route[1])+bytes.fromhex(event_hash))
        for route,event_hash in ordered
    ]).hex()


def verify(case, origin, program, abi, public_inputs=None):
    src=origin_from_case(case)
    require(isinstance(origin,dict) and set(origin)=={"schema","block_observation","verdict"} and origin["schema"]==SCHEMA,
            "invalid origin evidence envelope")
    tree=locate(src,origin["block_observation"])
    require(json.dumps(tree,sort_keys=True)==json.dumps(origin["verdict"],sort_keys=True),
            "stored origin verdict differs from recomputation")
    root=rebuild_event_root(origin["block_observation"])
    require(root==tree["block"]["reported_event_root"],"recomputed Poseidon event root disagrees with reported root")
    meta={}
    decoded_case=replay(case,program,abi,decoded_meta=meta)
    p=decoded_case["payout"]
    expected=decoded_case["expected"]
    pos=tree["block"]["reported_events_position"]
    result=derive_nullifier(src["block_hash"],expected["token_id"],int(expected["amount_raw"]),
                            expected["recipient"],meta["sender_account"],pos)
    require(result==p["nullifier_observed_on_destination"],"source-derived nullifier differs from the destination event")
    if public_inputs is not None:
        recipient=bytes.fromhex(hx(expected["recipient"],40,"recipient"))
        public_inputs.update(token_id=expected["token_id"],amount=int(expected["amount_raw"]),
            recipient_hi=int.from_bytes(recipient[:10],"big"),recipient_lo=int.from_bytes(recipient[10:],"big"),
            chain_id=CHAIN,sender=int.from_bytes(bytes.fromhex(meta["sender_account"]),"little")%FR,
            dapp=0,account=int.from_bytes(bytes.fromhex(AN_BRIDGE[2:]),"little")%FR,
            nullifier=int(result,16),destination_bridge=int(EVM_BRIDGE,16),
            receipt_block_hash=p["block_hash"],receipt_block_height=p["height"])
    return {"status":"source_derived_nullifier_matches_finalized_destination",
            "source_message":src["withdrawal_message"],"source_block":src["block_hash"],
            "destination_transaction":p["tx"],"event_position":pos,"recomputed_event_tree_root":root,
            "recomputed_nullifier":result,"matches_reported_event_tree_root":True,
            "full_proof_verified_independently":False,"rpc_authenticity_verified":False,
            "scope":"testnet case only; not a consensus or ZK proof verifier"}


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("case",type=Path)
    parser.add_argument("origin",type=Path)
    parser.add_argument("--tvm-cli",required=True,type=Path)
    parser.add_argument("--bridge-abi",required=True,type=Path)
    a=parser.parse_args()
    try:
        result=verify(load(a.case),load(a.origin),a.tvm_cli,a.bridge_abi)
        print(json.dumps(result,indent=2,sort_keys=True))
    except (OSError,ValueError,TypeError,KeyError,AttributeError,Unavailable) as err:
        print(json.dumps({"status":"not_verified","reason":str(err)}))
        return 2
    return 0


if __name__=="__main__":
    sys.exit(main())
