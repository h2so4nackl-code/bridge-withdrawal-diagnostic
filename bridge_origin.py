#!/usr/bin/env python3
"""Verify the TVM message fingerprint and reconstruct its reported block position."""
import argparse
import json
from pathlib import Path
import sys

from bridge_casebook import SCHEMA as CASE_SCHEMA, SourceReplay
from bridge_cell import representation_hash
from bridge_transport import curl_json
from tracker import AN_BRIDGE, SHELL, Unavailable, decode, hx, require, shellnet

SCHEMA="bridge-source-message-position-v1"
LIMIT=5*1024*1024
ROOT_ROUTE=("0"*64,AN_BRIDGE[2:])


def origin_from_case(case):
    require(isinstance(case,dict) and case.get("schema")==CASE_SCHEMA
            and case.get("scope")=="Shellnet to Arbitrum Sepolia, Bridge v0.10.0","unsupported Bridge case")
    tx=hx(case["shellnet_tx"],64,"Shellnet origin transaction")
    proof={}
    capture={}
    replay=SourceReplay(case["shellnet_observations"])
    stage=shellnet(SHELL,tx,False,proof,query=replay,message_bytes=capture)
    replay.finish()
    require(stage=="withdrawal_candidate_observed","missing Shellnet source event")
    root=representation_hash(capture["boc"])
    require(root==proof["withdrawal_message"],"computed BOC root does not match the archived source message ID")
    return proof | {"message_boc_root_hash":root}


def fetch_block(block_hash):
    h=hx(block_hash,64,"source block hash")
    query=('{blockchain{block(hash:"'+h+'"){id block_id thread_id height '
           'tracked_ext_out_messages_root tracked_ext_out_message_hashes{routing message_hashes}}}}')
    result=curl_json(SHELL,{"query":query},{SHELL})
    require(isinstance(result,dict) and not result.get("errors"),"Shellnet block query failed")
    return result["data"]["blockchain"]["block"]


def route_bytes(value):
    require(isinstance(value,str),"invalid tracked message route")
    if "::" in value:
        app, account=value.split("::",1)
        acct=hx(account,64,"route account")
        return (hx(app,64,"route dapp") if app else acct,acct)
    require(len(value)==128,"invalid tracked message route width")
    return (hx(value[:64],64,"route dapp"),hx(value[64:],64,"route account"))


def tracked_entries(block):
    rows=block["tracked_ext_out_message_hashes"]
    require(isinstance(rows,list) and 1<=len(rows)<=4096,"invalid tracked message routes")
    routes={}
    total=0
    for row in rows:
        key=route_bytes(row["routing"])
        require(key not in routes,"duplicate normalized message route")
        hashes=row["message_hashes"]
        require(isinstance(hashes,list) and len(hashes)<=16384,"invalid tracked message list")
        total+=len(hashes)
        require(total<=16384,"tracked message count exceeds bound")
        routes[key]=[hx(x,64,"tracked message hash") for x in hashes]
    return [(route,msg) for route in sorted(routes) for msg in routes[route]]


def locate(proof, block):
    require(isinstance(block,dict),"source block not observed")
    require(hx(block["id"],64,"source block ID")==proof["block_hash"]
            and hx(block["block_id"],64,"source block hash")==proof["block_hash"],"listed block does not match source")
    require(isinstance(block["thread_id"],str) and len(block["thread_id"]) in (64,68),"invalid block thread ID")
    thread=hx(block["thread_id"],len(block["thread_id"]),"block thread ID")
    height=block["height"]
    require(type(height) is int and 0<height<2**32,"invalid block height")
    root=hx(block["tracked_ext_out_messages_root"],64,"reported event root")
    rows=block["tracked_ext_out_message_hashes"]
    require(isinstance(rows,list) and 1<=len(rows)<=4096,"invalid tracked message routes")
    entries=tracked_entries(block)
    total=len(entries)
    match=[]
    for pos,(key,value) in enumerate(entries):
        if value==proof["message_boc_root_hash"]:
            match.append((key,pos))
    require(len(match)==1 and match[0][0]==ROOT_ROUTE,"source message absent, ambiguous, or tracked under another route")
    return {"status":"message_hash_and_reported_position_reproduced",
            "source":proof,"block":{"height":height,"thread_id":thread,"reported_event_root":root,
                "tracked_message_count":total,"reported_events_position":match[0][1]},
            "block_inclusion_proof_verified":False,"independent_source_to_destination_proof":False}


def load(path):
    with path.open("rb") as f:
        raw=f.read(LIMIT+1)
    require(len(raw)<=LIMIT,"evidence exceeds size limit")
    return decode(raw)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    sub=parser.add_subparsers(dest="action",required=True)
    for action in ("capture","replay"):
        p=sub.add_parser(action)
        p.add_argument("case",type=Path)
        p.add_argument("origin_evidence",type=Path)
    a=parser.parse_args()
    try:
        if a.action=="capture":
            require(not (a.origin_evidence.exists() or a.origin_evidence.is_symlink()),"origin evidence file already exists")
        proof=origin_from_case(load(a.case))
        if a.action=="capture":
            block=fetch_block(proof["block_hash"])
            verdict=locate(proof,block)
            doc={"schema":SCHEMA,"block_observation":block,"verdict":verdict}
            with a.origin_evidence.open("x",encoding="utf-8") as out:
                out.write(json.dumps(doc,indent=2,sort_keys=True)+"\n")
        else:
            doc=load(a.origin_evidence)
            require(isinstance(doc,dict) and set(doc)=={"schema","block_observation","verdict"}
                    and doc["schema"]==SCHEMA,"invalid origin evidence envelope")
            verdict=locate(proof,doc["block_observation"])
            require(json.dumps(verdict,sort_keys=True)==json.dumps(doc["verdict"],sort_keys=True),
                    "saved origin verdict differs from recomputation")
        print(json.dumps(verdict,indent=2,sort_keys=True))
    except (OSError,ValueError,TypeError,KeyError,AttributeError,Unavailable) as err:
        print(json.dumps({"status":"not_verified","reason":str(err)}))
        return 2
    return 0


if __name__=="__main__":
    sys.exit(main())
