#!/usr/bin/env python3
"""Verify a batch of public archival RPC responses without using the provider."""
import argparse
import json
from pathlib import Path
import sys

from bridge_evm_inclusion import HEADER, load
from bridge_state_capture import canonical_header, error_kind, save_new
from bridge_zk_offline import ADDRESSES, PINNED_BLOCK, pinned_code, verify as verify_zk
from bridge_zk_state import SCHEMA, verify_state
from tracker import CHAIN, EVM_BRIDGE, Unavailable, hx, quantity, require

BY_ID={3:("bridge",EVM_BRIDGE),4:("adapter",ADDRESSES["adapter"]),
       5:("wrapper",ADDRESSES["wrapper"]),6:("yul",ADDRESSES["yul"])}
IDS=set(range(1,8))
ACCT={"address","accountProof","balance","codeHash","nonce","storageHash","storageProof"}
HEADER_FIELDS={name for name,_ in HEADER}|{"hash"}


def responses(blobs):
    require(1<=len(blobs)<=7,"supply a batch file or up to seven response files")
    seen={}
    for blob in blobs:
        batch=blob if isinstance(blob,list) else [blob]
        require(1<=len(batch)<=7,"invalid RPC batch size")
        for r in batch:
            require(isinstance(r,dict) and r.get("jsonrpc")=="2.0"
                    and type(r.get("id")) is int and r["id"] in IDS,"invalid RPC response identity")
            i=r["id"]
            require(i not in seen,"duplicate RPC response ID")
            seen[i]=r
    require(set(seen)==IDS,"missing RPC responses: "+",".join(map(str,sorted(IDS-set(seen)))))
    for i,r in sorted(seen.items()):
        if "error" in r:
            require("result" not in r and isinstance(r["error"],dict),"malformed RPC error response")
            raise Unavailable("RPC response "+str(i)+": "+error_kind(r["error"]))
        require("result" in r and r["result"] is not None,"empty RPC result")
    return {i:r["result"] for i,r in seen.items()}


def assemble(blobs,historical=True):
    r=responses(blobs)
    require(quantity(r[1],"chain ID")==CHAIN,"RPC responses are not for Arbitrum Sepolia")
    b=r[2]
    require(isinstance(b,dict),"missing state proof header")
    if historical:
        canonical_header(b)
    accounts={}
    for i,(role,want) in BY_ID.items():
        p=r[i]
        require(isinstance(p,dict) and hx(p["address"],40,"account proof address",True)==want,
                "account proof response "+str(i)+" has the wrong address")
        accounts[role]={k:p[k] for k in ACCT}
    return {"schema":SCHEMA,"block":{k:b[k] for k in HEADER_FIELDS},"accounts":accounts,"bridge_code":r[7]}


def import_verified(runtime,blobs,capsule=None,snapshot_hash=None):
    require(capsule is None or snapshot_hash is None,"cannot attach a snapshot as payout-block state")
    pinned_code(runtime)
    historical=snapshot_hash is None
    evidence=assemble(blobs,historical=historical)
    check=verify_state(runtime,evidence,expected=PINNED_BLOCK if historical else snapshot_hash)
    guarantee=check["payout_block_state_authenticated"]
    require(guarantee==historical,"state evidence is not for the requested block profile")
    report={"status":"historical_rpc_state_verified" if historical else "snapshot_import_verified",
            "state":check,"input_rpc_authenticated":False,"transaction_submitted":False}
    if capsule is not None:
        proof=verify_zk(capsule,runtime)
        require(proof["block_hash"]==check["block_hash"]==PINNED_BLOCK,
                "ZK payout and runtime state block differ")
        report["zk"]=proof|{"independent_historical_state_authentication":True}
    return evidence,report


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("runtime",type=Path)
    parser.add_argument("output",type=Path)
    parser.add_argument("responses",type=Path,nargs="+",help="unmodified JSON-RPC responses with IDs 1–7")
    parser.add_argument("--timeline",type=Path,help="also replay the original ZK proof, for the payout block only")
    parser.add_argument("--snapshot-test-block-hash",help="explicit test mode: never counts as payout-block evidence")
    a=parser.parse_args()
    try:
        require(not (a.output.exists() or a.output.is_symlink()),"output already exists")
        require(1<=len(a.responses)<=7,"supply a batch file or up to seven response files")
        r=load(a.runtime)
        evidence,report=import_verified(r,[load(p) for p in a.responses],
                                         load(a.timeline) if a.timeline else None,a.snapshot_test_block_hash)
        report["evidence_sha256"]=save_new(a.output,evidence)
        print(json.dumps(report,indent=2,sort_keys=True))
    except (OSError,ValueError,TypeError,KeyError,AttributeError,RecursionError,Unavailable) as err:
        print(json.dumps({"status":"rpc_state_not_imported","reason":str(err)}))
        return 2
    return 0


if __name__=="__main__":
    sys.exit(main())
