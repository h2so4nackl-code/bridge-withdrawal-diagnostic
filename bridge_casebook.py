#!/usr/bin/env python3
"""Capture then replay a Shellnet source and two Sepolia destination observations."""
import argparse
from datetime import datetime, timezone
import json
from pathlib import Path
import sys

from bridge_case import CORE, summary_for_expected_payout
from bridge_corroborate import capture_comparison, curl_transport, replay_comparison, same_payload
from bridge_decode import decode_boc
from bridge_native import decode_native
from bridge_transport import shellnet_query
from tracker import SHELL, Unavailable, decode, hx, require, shellnet

SCHEMA="bridge-two-network-case-v1"
LIMIT=5*1024*1024


class SourceCapture:
    def __init__(self):
        self.steps=[]

    def __call__(self,url,field,key,selection,fixture):
        require(url==SHELL and not fixture and len(self.steps)<4,"unsupported source observation")
        result=shellnet_query(url,field,key,selection,fixture)
        self.steps.append({"field":field,"hash":key,"selection":selection,"result":result})
        return result


class SourceReplay:
    def __init__(self,steps):
        require(isinstance(steps,list) and len(steps)==4,"expected four Shellnet observations")
        self.steps=steps
        self.i=0

    def __call__(self,url,field,key,selection,fixture):
        require(url==SHELL and not fixture and self.i<len(self.steps),"unexpected Shellnet lookup")
        row=self.steps[self.i]
        self.i+=1
        require(isinstance(row,dict) and set(row)=={"field","hash","selection","result"}
                and (row["field"],row["hash"],row["selection"])==(field,key,selection),
                "Shellnet query scope, identity or order differs")
        return row["result"]

    def finish(self):
        require(self.i==len(self.steps),"unused Shellnet observations")


def source_values(tx, query, program, abi, decoded_meta=None):
    evidence={}
    captured={}
    stage=shellnet(SHELL,tx,False,evidence,query=query,message_bytes=captured)
    require(stage=="withdrawal_candidate_observed",f"Shellnet source case incomplete: {stage}")
    metadata=decoded_meta if decoded_meta is not None else {}
    require((program is None)==(abi is None),"provide TVM CLI and Bridge ABI together")
    if program is None:
        expected=decode_native(captured["boc"],metadata)
    else:
        expected=decode_boc(captured["boc"],program,abi,metadata)
    return evidence | {"decoded_event_timestamp":metadata["timestamp"]},expected


def conclusion(source, expected, destination):
    comparison=replay_comparison(destination)
    require(comparison["status"]=="both_confirm_finalized_credit","destination not corroborated by both RPCs")
    first=destination["sources"][0]["diagnosis"]["payouts"]
    candidates=[evt for evt in first if all(evt[k]==v for k,v in expected.items())]
    require(len(candidates)==1,"source fields do not select exactly one destination event")
    event=candidates[0]
    corr=summary_for_expected_payout(destination,event)
    require(corr["matches_diagnostic_payout"],"the same destination event was not corroborated")
    return {"status":"source_and_destination_observations_reproduced",
            "source":source,"expected":expected,"payout":{k:event[k] for k in CORE},
            "destination_corroboration":corr,"rpc_authenticity_verified":False,
            "independent_source_to_destination_proof":False}


def capture(source_tx, payout_tx, program, abi):
    source_tx=hx(source_tx,64,"Shellnet origin transaction",False)
    payout_tx=hx(payout_tx,64,"Sepolia payout transaction",True)
    recorder=SourceCapture()
    source,expected=source_values(source_tx,recorder,program,abi)
    dest=capture_comparison(payout_tx,curl_transport)
    return {"schema":SCHEMA,"scope":"Shellnet to Arbitrum Sepolia, Bridge v0.10.0",
            "shellnet_tx":source_tx,"recorded_at_utc":datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "shellnet_observations":recorder.steps,"destination_observations":dest,
            "conclusion":conclusion(source,expected,dest)}


def replay(doc, program, abi, decoded_meta=None):
    require(isinstance(doc,dict) and set(doc)=={"schema","scope","shellnet_tx","recorded_at_utc",
        "shellnet_observations","destination_observations","conclusion"}
            and doc["schema"]==SCHEMA and doc["scope"]=="Shellnet to Arbitrum Sepolia, Bridge v0.10.0",
            "invalid full-bridge evidence case")
    tx=hx(doc["shellnet_tx"],64,"Shellnet origin transaction",False)
    archived=SourceReplay(doc["shellnet_observations"])
    source,expected=source_values(tx,archived,program,abi,decoded_meta=decoded_meta)
    archived.finish()
    derived=conclusion(source,expected,doc["destination_observations"])
    require(same_payload(derived,doc["conclusion"]),"complete case conclusion differs from offline recomputation")
    return derived


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    sub=parser.add_subparsers(dest="action",required=True)
    live=sub.add_parser("capture")
    live.add_argument("source_tx")
    live.add_argument("payout_tx")
    live.add_argument("output",type=Path)
    offline=sub.add_parser("replay")
    offline.add_argument("input",type=Path)
    for cmd in (live,offline):
        cmd.add_argument("--tvm-cli",required=True,type=Path)
        cmd.add_argument("--bridge-abi",required=True,type=Path)
    a=parser.parse_args()
    try:
        if a.action=="capture":
            require(not (a.output.exists() or a.output.is_symlink()),"case file already exists")
            doc=capture(a.source_tx,a.payout_tx,a.tvm_cli,a.bridge_abi)
            verdict=replay(doc,a.tvm_cli,a.bridge_abi)
            data=(json.dumps(doc,indent=2,sort_keys=True,allow_nan=False)+"\n").encode()
            require(len(data)<=LIMIT,"case exceeds size limit")
            with a.output.open("xb") as f:
                f.write(data)
        else:
            with a.input.open("rb") as f:
                raw=f.read(LIMIT+1)
            require(len(raw)<=LIMIT,"case exceeds size limit")
            verdict=replay(decode(raw),a.tvm_cli,a.bridge_abi)
        print(json.dumps(verdict,indent=2,sort_keys=True))
    except (OSError,ValueError,TypeError,KeyError,AttributeError,Unavailable) as err:
        print(json.dumps({"status":"not_verified","reason":str(err)}))
        return 2
    return 0


if __name__=="__main__":
    sys.exit(main())
