#!/usr/bin/env python3
"""Build a single Bridge evidence file with compact history Merkle openings."""
import argparse
import json
from pathlib import Path
import sys

from bridge_history import SCHEMA as HISTORY_SCHEMA, compute, context, fold_opening, layout, leaf
from bridge_origin import load
from tracker import Unavailable, hx, require

SCHEMA="bridge-compact-reviewed-case-v1"
LIMIT=1024*1024
PATH_FIELDS={"source_envelope_hash","layer1_siblings_le","layer2_siblings_le"}


def same(a,b):
    return json.dumps(a,sort_keys=True)==json.dumps(b,sort_keys=True)


def check_anchor_order(case,anchor):
    payout=case["conclusion"]["payout"]
    a=anchor["providers"]["publicnode"]["anchor"]
    keys=("block","index")
    require(all(type(a.get(k)) is int and a[k]>=0 for k in keys)
            and all(type(payout.get(k)) is int and payout[k]>=0 for k in ("height","log_index"))
            and (a["block"],a["index"])<(payout["height"],payout["log_index"]),
            "recorded anchor entry was not before payout")
    hx(a["tx"],64,"anchor transaction")
    hx(a["block_hash"],64,"anchor block hash")


def sibling_bytes(values):
    require(isinstance(values,list) and len(values)==8,"direct two-layer path requires eight siblings per tree")
    return [bytes.fromhex(hx(x,64,"history sibling")) for x in values]


def compact_path(path, ctx):
    require(isinstance(path,dict) and set(path)==PATH_FIELDS,"malformed compact history path")
    plan1,plan2=layout(ctx["event_height"])
    require(ctx["anchor_height"]==plan2["height"],"unsupported anchor boundary")
    i=2+plan1["data"].index(ctx["event_height"])
    j=2+plan2["data"].index(plan1["height"])
    message_block=leaf({"block_id":ctx["source_id"],"env":hx(path["source_envelope_hash"],64,"source envelope hash"),
                        "event_root":ctx["event_root"]})
    r1=fold_opening(message_block,i,sibling_bytes(path["layer1_siblings_le"]))
    r2=fold_opening(r1,j,sibling_bytes(path["layer2_siblings_le"]))
    require(r2==ctx["anchor_root"],"compact Merkle path does not reach the proof's registered root")
    return {"layer1":{"height":plan1["height"],"index":i,"root_le":r1.hex()},
            "layer2":{"height":plan2["height"],"index":j,"root_le":r2.hex()},
            "source_block_leaf_le":message_block.hex()}


def build(case,origin,transaction,anchor,history,program=None,abi=None):
    check_anchor_order(case,anchor)
    ctx=context(case,origin,transaction,anchor,program,abi)
    require(isinstance(history,dict) and set(history)=={"schema","block_records","summary"}
            and history["schema"]==HISTORY_SCHEMA,"invalid full history evidence")
    full=compute(history["block_records"],**ctx)
    require(same(full,history["summary"]),"saved full history summary differs from offline recomputation")
    path={"source_envelope_hash":history["block_records"][str(ctx["event_height"])]["envelope_hash"],
          "layer1_siblings_le":full["layer1"]["siblings_le"],"layer2_siblings_le":full["layer2"]["siblings_le"]}
    brief=compact_path(path,ctx)
    require(brief["layer1"]["root_le"]==full["layer1"]["root_le"],"compact and full history differ")
    return {"schema":SCHEMA,"case":case,"origin":origin,"transaction":transaction,
            "anchor_observation":anchor,"history_path":path}


def replay(bundle,program=None,abi=None):
    require(isinstance(bundle,dict) and set(bundle)=={"schema","case","origin","transaction","anchor_observation","history_path"}
            and bundle["schema"]==SCHEMA,"unsupported compact evidence format")
    case,origin,tx,anchor=(bundle[k] for k in ("case","origin","transaction","anchor_observation"))
    check_anchor_order(case,anchor)
    ctx=context(case,origin,tx,anchor,program,abi)
    result=compact_path(bundle["history_path"],ctx)
    return {"status":"compact_bridge_evidence_reproduced","source_height":ctx["event_height"],"source_block":ctx["source_id"],
            "destination_payout":case["conclusion"]["payout"]["tx"],"destination_anchor":anchor["providers"]["publicnode"]["anchor"]["tx"],
            "recipient":case["conclusion"]["expected"]["recipient"],"amount_raw":case["conclusion"]["expected"]["amount_raw"],
            "token_id":case["conclusion"]["expected"]["token_id"],"path":result,
            "merkle_sibling_count":16,"independent_offline_zk_verification":False,
            "independent_chain_consensus_verification":False,"rpc_authenticity_verified":False}


def verify_decoders(bundle,program=None,abi=None):
    verdict=replay(bundle)
    if program is not None:
        require(same(verdict,replay(bundle,program,abi)),
                "native replay and official TVM CLI replay disagree")
    return verdict | {"source_decoder":"native_python_v0_10_0","tvm_cli_cross_check":program is not None}


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    sub=parser.add_subparsers(dest="action",required=True)
    pack=sub.add_parser("build")
    for x in ("case","origin","transaction","anchor","history","output"):
        pack.add_argument(x,type=Path)
    unpack=sub.add_parser("verify")
    unpack.add_argument("bundle",type=Path)
    for p in (pack,unpack):
        p.add_argument("--tvm-cli",type=Path,help="optional extra cross-check with the pinned TVM CLI")
        p.add_argument("--bridge-abi",type=Path,help="pinned Bridge ABI for the extra cross-check")
    a=parser.parse_args()
    try:
        require((a.tvm_cli is None)==(a.bridge_abi is None),"provide TVM CLI and Bridge ABI together")
        if a.action=="build":
            require(not (a.output.exists() or a.output.is_symlink()),"compact evidence file already exists")
            obj=build(*(load(getattr(a,k)) for k in ("case","origin","transaction","anchor","history")))
            verdict=verify_decoders(obj,a.tvm_cli,a.bridge_abi)
            raw=(json.dumps(obj,indent=2,sort_keys=True,allow_nan=False)+"\n").encode()
            require(len(raw)<=LIMIT,"compact evidence exceeds size limit")
            with a.output.open("xb") as f:
                f.write(raw)
        else:
            with a.bundle.open("rb") as f:
                raw=f.read(LIMIT+1)
            require(len(raw)<=LIMIT,"compact evidence exceeds size limit")
            verdict=verify_decoders(json.loads(raw,object_pairs_hook=reject_duplicates),a.tvm_cli,a.bridge_abi)
        print(json.dumps(verdict,indent=2,sort_keys=True))
    except (OSError,ValueError,TypeError,KeyError,AttributeError,Unavailable) as err:
        print(json.dumps({"status":"not_verified","reason":str(err)}))
        return 2
    return 0


def reject_duplicates(items):
    obj={}
    for k,v in items:
        require(k not in obj,"duplicate compact evidence key")
        obj[k]=v
    return obj


if __name__=="__main__":
    sys.exit(main())
