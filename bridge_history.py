#!/usr/bin/env python3
"""Rebuild the direct Shellnet block → L1 → L2 path for a Bridge v0.10.0 case."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import sys

from bridge_link import verify
from bridge_origin import load, locate, origin_from_case
from bridge_poseidon import hash_bytes
from bridge_transport import curl_json
from bridge_zk import check_transaction
from tracker import SHELL, Unavailable, hx, require

SCHEMA="bridge-direct-layer2-history-v1"
W=128
BATCH=12


def layout(event_height):
    require(type(event_height) is int and 0<event_height<2**31-W**2,"unsupported source height")
    first=(event_height//W+1)*W
    second=((first+W**2-1)//(W**2))*(W**2)
    l1={"height":first,"data":list(range(first-W,first)),
        "prior_same":first-W,"prior_higher":((first-1)//W**2)*W**2}
    l2={"height":second,"data":list(range(second-W*(W-1),second+1,W)),
        "prior_same":second-W**2,"prior_higher":((second-1)//W**3)*W**3}
    require(first in l2["data"],"event L1 boundary not in direct L2 window")
    return l1,l2


def requested(l1,l2):
    needed=(set(l1["data"])|set(l2["data"])|{l1["height"],l2["height"],l1["prior_same"],l1["prior_higher"],
                                              l2["prior_same"],l2["prior_higher"]})-{0}
    require(len(needed)<=260,"history fetch exceeds allowed bound")
    return sorted(needed)


def fetch_metadata(heights,thread):
    require(len(thread) in (64,68) and hx(thread,len(thread),"thread identifier")==thread,"invalid source thread")
    require(len(heights)<=260,"history fetch exceeds allowed bound")
    def fetch(batch):
        q="{blockchain{"+''.join(
            f'h{n}:blockByHeight(thread_id:"{thread}",height:{n})'
            '{id block_id thread_id height envelope_hash tracked_ext_out_messages_root history_proofs{layer root_hash}}'
            for n in batch)+"}}"
        response=curl_json(SHELL,{"query":q},{SHELL})
        require(isinstance(response,dict) and not response.get("errors"),"history GraphQL query failed")
        result=response["data"]["blockchain"]
        require(set(result)=={f"h{x}" for x in batch},"history query returned unexpected block aliases")
        return {key[1:]:value for key,value in result.items()}
    tasks=[heights[i:i+BATCH] for i in range(0,len(heights),BATCH)]
    output={}
    with ThreadPoolExecutor(max_workers=4) as pool:
        for records in pool.map(fetch,tasks):
            output.update(records)
    return output


def metadata(records,heights,thread):
    require(isinstance(records,dict) and set(records)=={str(h) for h in heights},
            "Shellnet block metadata is missing, extra or duplicated")
    out={}
    for h in heights:
        raw=records[str(h)]
        require(isinstance(raw,dict) and type(raw.get("height")) is int and raw["height"]==h
                and str(raw.get("thread_id","")).lower()==thread,"Shellnet height or thread mismatch")
        b=hx(raw["block_id"],64,"block ID")
        require(hx(raw["id"],64,"block ID")==b,"ambiguous Shellnet block identity")
        history=raw.get("history_proofs")
        require(isinstance(history,list) and len(history)<=10,"invalid history roots")
        roots={}
        for row in history:
            k=row["layer"]
            require(type(k) is int and 1<=k<=10 and k not in roots,"duplicate or invalid history layer")
            roots[k]=bytes.fromhex(hx(row["root_hash"],64,"history root"))
        out[h]={"block_id":b,"env":hx(raw["envelope_hash"],64,"block envelope hash"),
                "event_root":hx(raw["tracked_ext_out_messages_root"],64,"block tracked events root"),"roots":roots}
    return out


def root_of(m,height,layer):
    if height==0:
        return bytes(32)
    result=m[height]["roots"].get(layer)
    require(result is not None and result!=bytes(32),"required prior or data history root missing")
    return result


def leaf(block):
    return hash_bytes(bytes.fromhex(block["block_id"]+block["env"]+block["event_root"]))


def opening(leaves,index):
    require(1<=len(leaves)<=256 and 0<=index<len(leaves),"invalid history tree size or path index")
    width=1<<(len(leaves)-1).bit_length()
    level=list(leaves)+[bytes(32)]*(width-len(leaves))
    pos=index
    siblings=[]
    while len(level)>1:
        siblings.append(level[pos^1])
        level=[hash_bytes(level[i]+level[i+1]) for i in range(0,len(level),2)]
        pos//=2
    return level[0],siblings


def fold_opening(node,pos,siblings):
    for b in siblings:
        node=hash_bytes(b+node if pos&1 else node+b)
        pos//=2
    require(pos==0,"history path index exceeded its depth")
    return node


def compute(records,event_height,source_id,event_root,thread, anchor_height,anchor_id,anchor_root):
    l1,l2=layout(event_height)
    require(anchor_height==l2["height"],"unsupported anchor: expected the direct next Layer 2 boundary")
    m=metadata(records,requested(l1,l2),thread)
    require(m[event_height]["block_id"]==source_id and m[event_height]["event_root"]==event_root,
            "source block or tracked root changed")
    require(m[anchor_height]["block_id"]==anchor_id,"Shellnet anchor block changed")
    lower=[root_of(m,l1["prior_higher"],2),root_of(m,l1["prior_same"],1)]+[leaf(m[h]) for h in l1["data"]]
    i=2+l1["data"].index(event_height)
    l1_root,l1_path=opening(lower,i)
    require(l1_root==root_of(m,l1["height"],1) and fold_opening(leaf(m[event_height]),i,l1_path)==l1_root,
            "rebuilt Layer 1 root disagrees with source history")
    upper=[root_of(m,l2["prior_higher"],3),root_of(m,l2["prior_same"],2)]+[root_of(m,h,1) for h in l2["data"]]
    j=2+l2["data"].index(l1["height"])
    l2_root,l2_path=opening(upper,j)
    require(l2_root==root_of(m,anchor_height,2) and l2_root==anchor_root
            and fold_opening(l1_root,j,l2_path)==l2_root,
            "rebuilt Layer 2 root disagrees with the published anchor")
    return {"status":"source_history_path_reproduced_to_registered_anchor",
      "source_block":source_id,"source_height":event_height,"source_block_leaf_le":leaf(m[event_height]).hex(),
      "layer1":{"height":l1["height"],"index":i,"root_le":l1_root.hex(),"siblings_le":[x.hex() for x in l1_path]},
      "layer2":{"height":anchor_height,"index":j,"root_le":l2_root.hex(),"siblings_le":[x.hex() for x in l2_path]},
      "shellnet_metadata_records":len(m),"independent_shellnet_consensus_verification":False,
      "independent_offline_zk_verification":False}


def context(case,origin,transaction,anchor,program,abi):
    params={}
    verdict=verify(case,origin,program,abi,public_inputs=params)
    fields,_,_=check_transaction(transaction,verdict["destination_transaction"],params)
    source=locate(origin_from_case(case),origin["block_observation"])
    require(fields["anchor_layer"]==2 and anchor.get("status")=="anchor_matches_on_both_networks"
            and anchor["payout"]==verdict["destination_transaction"]
            and anchor.get("expected_anchor_layer")==2
            and anchor.get("expected_anchor_root")==str(fields["final_root"]),"anchor report and public proof inputs disagree")
    pro=anchor["providers"]
    require(pro["publicnode"]==pro["arbitrum"] and pro["publicnode"]["status"]=="anchor_registered_before_payout",
            "expected one corroborated pre-payout anchor registration")
    recorded=pro["publicnode"]["anchor"]
    s=anchor["shellnet_anchor"]
    require(s["matches_destination_anchor"] is True and recorded["layer"]==2
            and recorded["root"]==str(fields["final_root"])
            and recorded["source_height"]==s["source_height"],"anchor observation mismatch")
    root=bytes.fromhex(hx(s["root_little_endian"],64,"Shellnet L2 root"))
    require(int.from_bytes(root,"little")==fields["final_root"],"Shellnet root differs from proof anchor")
    return {"event_height":source["block"]["height"],"source_id":source["source"]["block_hash"],
            "event_root":verdict["recomputed_event_tree_root"],"thread":source["block"]["thread_id"],
            "anchor_height":s["source_height"],"anchor_id":hx(s["source_anchor_block"],64,"anchor block ID"),
            "anchor_root":root}


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("case",type=Path)
    parser.add_argument("origin",type=Path)
    parser.add_argument("transaction",type=Path)
    parser.add_argument("anchor",type=Path)
    parser.add_argument("observations",type=Path)
    parser.add_argument("--capture",action="store_true",help="fetch exact public Shellnet records; otherwise replay offline")
    parser.add_argument("--tvm-cli",required=True,type=Path)
    parser.add_argument("--bridge-abi",required=True,type=Path)
    a=parser.parse_args()
    try:
        if a.capture:
            require(not (a.observations.exists() or a.observations.is_symlink()),"history evidence file already exists")
        ctx=context(*(load(x) for x in (a.case,a.origin,a.transaction,a.anchor)),a.tvm_cli,a.bridge_abi)
        if a.capture:
            plans=layout(ctx["event_height"])
            require(plans[1]["height"]==ctx["anchor_height"],"case is outside the direct Layer 2 profile")
            records=fetch_metadata(requested(*plans),ctx["thread"])
            result=compute(records,**ctx)
            with a.observations.open("x",encoding="utf-8") as f:
                f.write(json.dumps({"schema":SCHEMA,"block_records":records,"summary":result},indent=2,sort_keys=True)+"\n")
        else:
            d=load(a.observations)
            require(isinstance(d,dict) and set(d)=={"schema","block_records","summary"} and d["schema"]==SCHEMA,
                    "invalid history evidence")
            result=compute(d["block_records"],**ctx)
            require(json.dumps(result,sort_keys=True)==json.dumps(d["summary"],sort_keys=True),
                    "saved history summary differs from offline recomputation")
        print(json.dumps(result,indent=2,sort_keys=True))
    except (OSError,ValueError,TypeError,KeyError,AttributeError,Unavailable) as err:
        print(json.dumps({"status":"not_verified","reason":str(err)}))
        return 2
    return 0


if __name__=="__main__":
    sys.exit(main())
