#!/usr/bin/env python3
"""Compare public Arbitrum Sepolia RPC observations from two providers."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
import json
from pathlib import Path
import sys

from bridge_audit import CaptureReader, ReplayReader, evaluate
from tracker import RPC, decode, hx, require
from bridge_transport import curl_json

SCHEMA = "bridge-destination-comparison-v1"
LIMIT = 4*1024*1024
PROVIDERS = {"publicnode": RPC, "arbitrum": "https://sepolia-rollup.arbitrum.io/rpc"}
ABSENT = {"receipt_not_observed", "no_bridge_payout_in_receipt", "supplied_destination_tx_reverted"}


def compare(left, right):
    rows = (left,right)
    states = [x["status"] for x in rows]
    if "inconclusive" in states:
        status = "both_providers_inconclusive" if states.count("inconclusive") == 2 else "only_one_usable_observation"
    elif states[0] == states[1] and states[0] in ABSENT:
        status = {"receipt_not_observed":"both_receipts_not_observed",
                  "no_bridge_payout_in_receipt":"both_report_no_bridge_event",
                  "supplied_destination_tx_reverted":"both_report_destination_tx_reverted"}[states[0]]
    elif any(x in ABSENT for x in states):
        status = "providers_disagree"
    else:
        blocks = [x.get("receipt_block",{}) for x in rows]
        same_receipt = (blocks[0].get("hash"),blocks[0].get("height"),left.get("payouts")) == (
            blocks[1].get("hash"),blocks[1].get("height"),right.get("payouts"))
        same_finalized_height = (blocks[0].get("finalized_height_at_check") is not None
                                 and blocks[0].get("finalized_height_at_check")==blocks[1].get("finalized_height_at_check"))
        final_hash_conflict = same_finalized_height and (
            blocks[0].get("finalized_block_hash_at_check")!=blocks[1].get("finalized_block_hash_at_check"))
        if not same_receipt or final_hash_conflict or blocks[0].get("canonical") != blocks[1].get("canonical"):
            status = "providers_disagree"
        elif not all(b.get("canonical") is True for b in blocks):
            status = "both_report_noncanonical_receipt"
        elif not all(b.get("finalized") is True for b in blocks):
            status = "same_receipt_finality_not_confirmed_by_both"
        elif not left.get("payouts") or not all(p.get("token_credit",{}).get("status")=="observed_in_receipt"
                                               for p in left["payouts"]):
            status = "both_finalize_bridge_event_credit_unconfirmed"
        else:
            status = "both_confirm_finalized_credit"
    return {"status":status,"provider_statuses":dict(zip(PROVIDERS,states)),
            "shellnet_checked":False,"independent_chain_proof_verified":False}


def curl_transport(url, method, params, fixture):
    require(url in PROVIDERS.values() and not fixture, "only configured public Sepolia RPC endpoints are allowed")
    require(method in {"eth_chainId","eth_getTransactionReceipt","eth_getBlockByNumber"},
            "unsupported RPC method")
    request={"jsonrpc":"2.0","id":1,"method":method,"params":params}
    result=curl_json(url,request,PROVIDERS.values())
    require(isinstance(result,dict) and result.get("jsonrpc")=="2.0" and type(result.get("id")) is int
            and result["id"]==1 and not result.get("error") and "result" in result,
            "RPC refused request or returned an unsupported shape")
    return result["result"]


def timed_check(tx, provider, transport=None):
    recorder=CaptureReader(transport=transport)
    endpoint=PROVIDERS[provider]
    def reader(_url,method,params,fixture):
        return recorder(endpoint,method,params,fixture)
    diagnosis=evaluate(tx,reader,False)
    return {"provider":provider,"endpoint":endpoint,"rpc_observations":recorder.steps,"diagnosis":diagnosis,
            "completed_at_utc":datetime.now(timezone.utc).isoformat(timespec="seconds")}


def capture_comparison(tx, transport=None):
    tx=hx(tx,64,"destination transaction",True)
    with ThreadPoolExecutor(max_workers=2) as pool:
        fs=[pool.submit(timed_check,tx,p,transport) for p in PROVIDERS]
        checks=[f.result() for f in fs]
    conclusion=compare(*(r["diagnosis"] for r in checks))
    return {"schema":SCHEMA,"tx":tx,"sources":checks,"comparison":conclusion}


def same_payload(a,b):
    return json.dumps(a,sort_keys=True)==json.dumps(b,sort_keys=True)


def replay_comparison(doc):
    require(isinstance(doc,dict) and set(doc)=={"schema","tx","sources","comparison"} and doc["schema"]==SCHEMA,
            "invalid comparison document")
    tx=hx(doc["tx"],64,"audit transaction",True)
    rows=doc["sources"]
    require(isinstance(rows,list) and len(rows)==len(PROVIDERS),"expected exactly two observations")
    checks=[]
    for row,(provider,endpoint) in zip(rows,PROVIDERS.items()):
        require(isinstance(row,dict) and set(row)=={"provider","endpoint","rpc_observations","diagnosis","completed_at_utc"}
                and row["provider"]==provider and row["endpoint"]==endpoint,"provider or endpoint mismatch")
        reader=ReplayReader(row["rpc_observations"])
        derived=evaluate(tx,reader,False)
        reader.finish()
        require(same_payload(derived,row["diagnosis"]),"stored provider diagnosis differs")
        checks.append(derived)
    comparison=compare(*checks)
    require(same_payload(comparison,doc["comparison"]),"stored comparison differs from recomputation")
    return comparison


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    sub=parser.add_subparsers(dest="action",required=True)
    capture=sub.add_parser("check")
    capture.add_argument("tx")
    capture.add_argument("--output",type=Path)
    capture.add_argument("--http-client",choices=("python","curl"),default="python")
    replay=sub.add_parser("replay")
    replay.add_argument("input",type=Path)
    a=parser.parse_args()
    try:
        if a.action=="check":
            if a.output:
                require(not (a.output.exists() or a.output.is_symlink()),"comparison file already exists")
            obj=capture_comparison(a.tx, curl_transport if a.http_client=="curl" else None)
            summary=replay_comparison(obj)
            if a.output:
                encoded=(json.dumps(obj,indent=2,sort_keys=True,allow_nan=False)+"\n").encode()
                require(len(encoded)<=LIMIT,"comparison exceeds size limit")
                with a.output.open("xb") as f:
                    f.write(encoded)
        else:
            with a.input.open("rb") as f:
                raw=f.read(LIMIT+1)
            require(len(raw)<=LIMIT,"comparison exceeds size limit")
            summary=replay_comparison(decode(raw))
        print(json.dumps(summary,indent=2,sort_keys=True))
    except (OSError,ValueError,TypeError,KeyError) as err:
        print(json.dumps({"status":"not_verified","reason":str(err)}))
        return 2
    return 0 if summary["status"]=="both_confirm_finalized_credit" else 2


if __name__=="__main__":
    sys.exit(main())
