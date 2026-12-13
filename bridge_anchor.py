#!/usr/bin/env python3
"""Find the pre-payout Circuit 4 layer anchor on the pinned Sepolia bridge."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import sys

from bridge_corroborate import PROVIDERS
from bridge_keccak import keccak256
from bridge_link import verify
from bridge_origin import load, locate, origin_from_case
from bridge_poseidon import FR
from bridge_transport import curl_json
from bridge_zk import check_transaction
from tracker import CHAIN, EVM_BRIDGE, EVM_DEPLOY, SHELL, Unavailable, hx, quantity, require

TOPIC="0x"+keccak256(b"LayerAnchorAppended(uint8,uint256,uint64)").hex()
MAX_BLOCKS=20000
WINDOW=128


def word(n):
    return "0x"+f"{n:064x}"


def log_entry(l,layer):
    require(isinstance(l,dict) and str(l.get("address","")).lower()==EVM_BRIDGE
            and l.get("removed") is False,"unexpected or removed anchor log")
    topics=l.get("topics")
    require(isinstance(topics,list) and len(topics)==2 and topics[0].lower()==TOPIC
            and hx(topics[1],64,"anchor layer topic",True)==word(layer),"wrong layer or event signature")
    body=hx(l["data"],128,"anchor log data")
    root,source_height=int(body[:64],16),int(body[64:],16)
    require(0<root<FR and 0<source_height<2**32,"invalid anchor fields")
    return {"block":quantity(l["blockNumber"],"anchor block"),
            "block_hash":hx(l["blockHash"],64,"anchor block hash",True),
            "tx":hx(l["transactionHash"],64,"anchor transaction",True),
            "index":quantity(l["logIndex"],"anchor log index"),"layer":layer,
            "root":str(root),"source_height":source_height}


def choose(entries, wanted, payout):
    key=lambda e:(e["block"],e["index"])
    ordered=sorted(entries,key=key)
    require(len({key(e) for e in ordered})==len(ordered),"duplicate anchor log positions")
    before=[e for e in ordered if key(e)<payout]
    require(all(a["source_height"]<=b["source_height"] for a,b in zip(before,before[1:])),
            "layer anchor heights decreased")
    for idx in reversed(range(len(before))):
        if before[idx]["root"]==str(wanted):
            return before[idx],before[idx+1:]
    return None,[]


def read_anchor_rpc(url, method, params, fixture):
    require(not fixture and method in {"eth_chainId","eth_getLogs","eth_getBlockByNumber","eth_getTransactionReceipt"},
            "unsupported anchor RPC operation")
    r=curl_json(url,{"jsonrpc":"2.0","id":1,"method":method,"params":params},PROVIDERS.values())
    require(isinstance(r,dict) and r.get("jsonrpc")=="2.0" and type(r.get("id")) is int
            and r["id"]==1 and not r.get("error") and "result" in r,"anchor RPC refused read")
    return r["result"]


def provider_anchor(url,start,ctx,read=read_anchor_rpc):
    height, payout_idx, layer, root = (ctx[k] for k in ("payout_height","payout_index","layer","root"))
    require(quantity(read(url,"eth_chainId",[],False),"chain ID")==CHAIN,"RPC is not Arbitrum Sepolia")
    def block_at(n):
        b=read(url,"eth_getBlockByNumber",[hex(n),False],False)
        require(b is not None and quantity(b["number"],"block height")==n,"historical block unavailable")
        return hx(b["hash"],64,"historical block hash",True)
    require(block_at(height)==ctx["payout_block_hash"],"payout block changed")
    logs=[]
    for lo in range(start,height+1,5000):
        hi=min(lo+4999,height)
        rows=read(url,"eth_getLogs",[{"address":EVM_BRIDGE,"topics":[TOPIC,word(layer)],
             "fromBlock":hex(lo),"toBlock":hex(hi)}],False)
        require(isinstance(rows,list) and len(rows)<=1024,"invalid anchor log response")
        for raw in rows:
            ent=log_entry(raw,layer)
            require(lo<=ent["block"]<=hi,"anchor log outside requested range")
            logs.append(ent)
        require(len(logs)<=1024,"too many anchor updates in this window")
    target,newer=choose(logs,root,(height,payout_idx))
    require(block_at(height)==ctx["payout_block_hash"],"payout block changed during anchor check")
    if target is None:
        return {"status":"anchor_not_observed_in_range"}
    require(block_at(target["block"])==target["block_hash"],"registered anchor block not canonical")
    receipt=read(url,"eth_getTransactionReceipt",[target["tx"]],False)
    require(receipt is not None and quantity(receipt["status"],"anchor receipt status")==1
            and hx(receipt["transactionHash"],64,"anchor receipt transaction",True)==target["tx"]
            and hx(receipt["blockHash"],64,"anchor receipt block",True)==target["block_hash"]
            and quantity(receipt["blockNumber"],"anchor receipt height")==target["block"],"anchor receipt mismatch")
    relevant=[log_entry(l,layer) for l in receipt["logs"] if str(l.get("address","")).lower()==EVM_BRIDGE
              and [str(s).lower() for s in l.get("topics",[])]==[TOPIC,word(layer)]]
    require(relevant.count(target)==1,"anchor event missing or duplicated in its receipt")
    final=read(url,"eth_getBlockByNumber",["finalized",False],False)
    require(final is not None and quantity(final["number"],"finalized height")>=height,
            "provider did not corroborate payout finality")
    return {"status":"anchor_registered_before_payout","anchor":target,"later_appends_before_payout":newer,
            "within_128_slot_window_inferred_from_logs":len(newer)<WINDOW}


def source_root(target,ctx,send=curl_json):
    thread=ctx["thread"]
    require(len(thread) in (64,68) and hx(thread,len(thread),"source thread")==thread,"invalid source thread")
    height,layer=target["source_height"],target["layer"]
    require(ctx["source_height"]<=height<2**31,"anchor height predates source event or is unsupported")
    q=(f'{{blockchain{{blockByHeight(thread_id:"{thread}",height:{height})'
       '{id block_id thread_id height history_proofs{layer root_hash}}}}')
    x=send(SHELL,{"query":q},{SHELL})
    require(isinstance(x,dict) and not x.get("errors"),"Shellnet anchor read failed")
    b=x["data"]["blockchain"]["blockByHeight"]
    require(isinstance(b,dict) and b["height"]==height and b["thread_id"].lower()==thread,
            "Shellnet anchor block identity disagrees")
    h=hx(b["id"],64,"Shellnet anchor block")
    require(hx(b["block_id"],64,"Shellnet anchor block")==h,"Shellnet anchor block hashes differ")
    roots=[x for x in b["history_proofs"] if x.get("layer")==layer]
    require(len(roots)==1,"Shellnet layer root absent or ambiguous")
    root=hx(roots[0]["root_hash"],64,"Shellnet layer root")
    return {"source_anchor_block":h,"source_height":height,"root_little_endian":root,
            "matches_destination_anchor":int.from_bytes(bytes.fromhex(root),"little")==int(target["root"])}


def check(case, origin, tx, program, abi, start, read_provider=provider_anchor, read_source=source_root):
    expected={}
    verdict=verify(case,origin,program,abi,public_inputs=expected)
    fields,_,_=check_transaction(tx,verdict["destination_transaction"],expected)
    trace=locate(origin_from_case(case),origin["block_observation"])
    height=expected["receipt_block_height"]
    start=max(EVM_DEPLOY,height-MAX_BLOCKS+1) if start is None else start
    require(type(start) is int and EVM_DEPLOY<=start<=height and height-start<MAX_BLOCKS,
            "scan must contain between 1 and 20,000 blocks ending at payout")
    index=case["conclusion"]["payout"]["log_index"]
    ctx={"payout_height":height,"payout_index":index,"payout_block_hash":expected["receipt_block_hash"],
         "layer":fields["anchor_layer"],"root":fields["final_root"],"thread":trace["block"]["thread_id"],
         "source_height":trace["block"]["height"]}
    def one(name,url):
        try:
            return name,read_provider(url,start,ctx)
        except (OSError,ValueError,TypeError,KeyError,AttributeError,Unavailable) as err:
            return name,{"status":"inconclusive","reason":str(err)}
    with ThreadPoolExecutor(max_workers=2) as pool:
        providers=dict(pool.map(lambda p:one(*p),PROVIDERS.items()))
    a,b=providers.values()
    data={"status":"anchor_not_established","searched_sepolia_blocks":[start,height],"providers":providers,
          "payout":verdict["destination_transaction"],"expected_anchor_layer":ctx["layer"],
          "expected_anchor_root":str(ctx["root"]),"independent_shellnet_consensus_verification":False,
          "independent_offline_zk_verification":False}
    if "inconclusive" in (a["status"],b["status"]):
        data["status"]="provider_evidence_inconclusive"
    elif a!=b:
        data["status"]="providers_disagree"
    elif a["status"]=="anchor_registered_before_payout":
        try:
            source=read_source(a["anchor"],ctx)
            data["shellnet_anchor"]=source
            data["status"]=("anchor_matches_on_both_networks" if source["matches_destination_anchor"]
                            else "shellnet_anchor_disagrees")
        except (OSError,ValueError,TypeError,KeyError,AttributeError,Unavailable) as err:
            data["status"]="destination_anchor_seen_shellnet_inconclusive"
            data["shellnet_note"]=str(err)
    else:
        data["status"]="anchor_not_observed_in_range"
    return data


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("case",type=Path)
    parser.add_argument("origin",type=Path)
    parser.add_argument("transaction_json",type=Path)
    parser.add_argument("--tvm-cli",required=True,type=Path)
    parser.add_argument("--bridge-abi",required=True,type=Path)
    parser.add_argument("--start-block",type=int)
    a=parser.parse_args()
    try:
        r=check(load(a.case),load(a.origin),load(a.transaction_json),a.tvm_cli,a.bridge_abi,a.start_block)
        print(json.dumps(r,indent=2,sort_keys=True))
    except (OSError,ValueError,TypeError,KeyError,AttributeError,Unavailable) as err:
        print(json.dumps({"status":"not_verified","reason":str(err)}))
        return 2
    return 0 if r["status"]=="anchor_matches_on_both_networks" else 2


if __name__=="__main__":
    sys.exit(main())
