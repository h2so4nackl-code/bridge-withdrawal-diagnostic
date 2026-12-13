#!/usr/bin/env python3
"""Read-only Sepolia Bridge destination diagnostics from a payout transaction hash."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import sys

from bridge_destination_zk import SCHEMA, verify
from bridge_evm_inclusion import SCHEMA as BLOCK_SCHEMA, encode_receipt, load
from bridge_state_capture import error_kind, save_new
from bridge_state_live import project_header
from bridge_transport import curl_json
from bridge_zk import WITHDRAW
from tracker import CHAIN, EVM_BRIDGE, Unavailable, hx, quantity, require

RPCS={
    "arbitrum":"https://sepolia-rollup.arbitrum.io/rpc",
    "publicnode":"https://arbitrum-sepolia-rpc.publicnode.com",
}
ALLOWED={"eth_chainId","eth_getTransactionByHash","eth_getBlockByNumber",
         "eth_getBlockReceipts","eth_getRawTransactionByHash"}
MAX_BLOCK_TXS=32
DEFAULT=Path(__file__).resolve().parent/"examples"/"nackl-zk-runtime.json"


def live_rpc(name,method,params):
    require(name in RPCS and method in ALLOWED,"only documented public read methods are allowed")
    r=curl_json(RPCS[name],{"jsonrpc":"2.0","id":1,"method":method,"params":params},set(RPCS.values()))
    require(isinstance(r,dict) and r.get("jsonrpc")=="2.0" and type(r.get("id")) is int
            and r["id"]==1,"invalid provider envelope")
    if "error" in r:
        raise Unavailable(name+": "+error_kind(r["error"]))
    require("result" in r,"missing RPC result")
    return r["result"]


def fetch_context(name,tx,read):
    def get(m,p):
        return read(name,m,p)
    require(quantity(get("eth_chainId",[]),"RPC chain ID")==CHAIN,
            name+": provider is not Arbitrum Sepolia")
    t=get("eth_getTransactionByHash",[tx])
    if t is None:
        return None
    require(hx(t["hash"],64,"RPC transaction hash",True)==tx,"provider returned a different transaction")
    if t.get("blockHash") is None:
        return None
    require(t["to"]==EVM_BRIDGE and isinstance(t.get("input"),str) and t["input"][:10].lower()==WITHDRAW,
            "transaction is not a withdrawByProof call to the supported Bridge")
    height=quantity(t["blockNumber"],"payout height")
    tag=hex(height)
    block=get("eth_getBlockByNumber",[tag,False])
    if block is None:
        raise Unavailable(name+": payout block header missing")
    header=project_header(block)
    require(t["blockHash"]==header["hash"] and quantity(header["number"],"payout block height")==height,
            "payout transaction does not match the provider block")
    listed=block["transactions"]
    require(isinstance(listed,list) and 1<=len(listed)<=MAX_BLOCK_TXS,
            "block is outside the live evidence limit of 32 transactions")
    require(tx in listed,"payout transaction is absent from listed block")
    rows=get("eth_getBlockReceipts",[tag])
    require(isinstance(rows,list) and len(rows)==len(listed),"complete historical block receipts are required")
    require(quantity(rows[listed.index(tx)]["status"],"payout receipt status")==1,
            "Bridge withdrawal transaction reverted")
    finalized=None
    try:
        f=get("eth_getBlockByNumber",["finalized",False])
        if f is not None:
            finalized=quantity(f["number"],"RPC finalized height")
    except (Unavailable,ValueError,TypeError,KeyError):
        pass
    return {"transaction":{k:t[k] for k in ("blockHash","blockNumber","hash","input","to","value")},
            "header":header|{"transactions":listed},"receipts":rows,"finalized":finalized}


def fetch_all(tx,read=live_rpc):
    with ThreadPoolExecutor(max_workers=2) as pool:
        a,p=pool.map(lambda n:fetch_context(n,tx,read),RPCS)
    if a is None or p is None:
        raise Unavailable("payout transaction is not mined or not visible to both RPCs")
    require(a["transaction"]==p["transaction"] and a["header"]==p["header"],
            "RPC providers disagree on the transaction or payout block")
    require([encode_receipt(r) for r in a["receipts"]]==[encode_receipt(r) for r in p["receipts"]],
            "RPC providers disagree on committed receipt data")

    def get_raw(h):
        h=hx(h,64,"block transaction hash",True)
        for provider in ("publicnode","arbitrum"):
            try:
                raw=read(provider,"eth_getRawTransactionByHash",[h])
            except Unavailable:
                continue
            if raw is not None:
                return raw
        raise Unavailable("signed raw block transactions unavailable; cannot bind payout calldata")

    with ThreadPoolExecutor(max_workers=4) as pool:
        raw=list(pool.map(get_raw,p["header"]["transactions"]))
    case={"schema":SCHEMA,"transaction":p["transaction"],"block_evidence":{
        "schema":BLOCK_SCHEMA,"block":p["header"],"receipts":p["receipts"],"raw_transactions":raw}}
    return case,{"arbitrum":a["finalized"],"publicnode":p["finalized"]}


def diagnose(tx,runtime,read=live_rpc,verify_case=verify):
    tx=hx(tx,64,"Sepolia payout transaction",True)
    case,final=fetch_all(tx,read)
    result=verify_case(case,runtime)
    height=result["payout"]["height"]
    yes=all(type(v) is int and v>=height for v in final.values())
    result["destination_finality"]={"status":"reported_finalized_by_both_rpcs" if yes else "not_corroborated",
                                    "provider_reported_heights":final}
    return case,result


def summary(result):
    if result["status"]!="destination_proof_and_credit_verified":
        return "Payout not verified\nReason: "+result.get("reason","no verified result")
    p=result["payout"]
    asset=result["token_credit"]["asset"]
    final=result["destination_finality"]["status"]
    final_text=("reported finalized by both Sepolia RPCs" if final=="reported_finalized_by_both_rpcs"
                else "not corroborated by both RPCs")
    return "\n".join(("Sepolia payout: verified",
        f"Asset: {asset} | Amount: {p['amount_raw']} base units",
        f"Block: {p['height']} | Transaction: {p['tx']}",
        "ZK proof: accepted by the pinned verifier in a local EVM",
        "Finality: "+final_text,
        "Scope: destination only; Shellnet origin and historical contract state were not independently checked.",
        "This check sent no transaction."))


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("tx",help="Arbitrum Sepolia payout transaction hash")
    parser.add_argument("--evidence",type=Path,help="save public evidence for offline replay (new file only)")
    parser.add_argument("--summary",action="store_true",help="show a short human-readable verdict instead of JSON")
    a=parser.parse_args()
    try:
        require(a.evidence is None or not(a.evidence.exists() or a.evidence.is_symlink()),"output already exists")
        case,v=diagnose(a.tx,load(DEFAULT))
        if a.evidence is not None:
            v["evidence_sha256"]=save_new(a.evidence,case)
        print(summary(v) if a.summary else json.dumps(v,indent=2,sort_keys=True))
    except (OSError,ValueError,TypeError,KeyError,AttributeError,RecursionError,Unavailable) as err:
        fail={"status":"not_verified","reason":str(err),"transaction_submitted":False}
        print(summary(fail) if a.summary else json.dumps(fail))
        return 2
    return 0


if __name__=="__main__":
    sys.exit(main())
