#!/usr/bin/env python3
"""Capture public RPC observations and recompute the receipt diagnosis offline."""
import argparse
from datetime import datetime, timezone
import json
from pathlib import Path
import sys

from bridge_destination import inspect
from tracker import RPC, Invalid, Unavailable, decode, hx, require, rpc, validated_url

SCHEMA = "bridge-destination-evidence-v1"
LIMIT = 2*1024*1024
METHODS = {"eth_chainId","eth_getTransactionReceipt","eth_getBlockByNumber"}


def projected(method, result):
    if not isinstance(result,dict):
        return result
    if method=="eth_getBlockByNumber":
        return {key:result[key] for key in ("hash","number") if key in result}
    if method=="eth_getTransactionReceipt":
        return {key:result[key] for key in ("transactionHash","blockHash","blockNumber","status","logs") if key in result}
    return result


class CaptureReader:
    def __init__(self, transport=None):
        self.steps = []
        self.transport = transport if transport is not None else rpc

    def __call__(self, url, method, params, fixture):
        require(method in METHODS and len(self.steps)<4, "capture exceeded read-only RPC budget")
        row={"method":method,"params":params}
        self.steps.append(row)
        try:
            row["result"]=projected(method,self.transport(url,method,params,fixture))
        except (Unavailable, ValueError) as err:
            row["unavailable"]=True
            raise Unavailable("recorded RPC unavailable") from err
        return row["result"]


class ReplayReader:
    def __init__(self, steps):
        require(isinstance(steps,list) and 1<=len(steps)<=4,"invalid RPC transcript length")
        self.steps=steps
        self.i=0
        self.error=None

    def reject(self, reason):
        self.error=reason
        raise Invalid(reason)

    def __call__(self, url, method, params, fixture):
        if method not in METHODS or self.i>=len(self.steps):
            self.reject("missing or unsupported RPC observation")
        row=self.steps[self.i]
        self.i+=1
        if not isinstance(row,dict) or row.get("method")!=method or row.get("params")!=params:
            self.reject("RPC observation order, method or arguments differ")
        if set(row)=={"method","params","unavailable"} and row["unavailable"] is True:
            raise Unavailable("recorded RPC unavailable")
        if set(row)!={"method","params","result"}:
            self.reject("malformed RPC observation")
        return row["result"]

    def finish(self):
        require(self.error is None, self.error or "invalid observation")
        require(self.i==len(self.steps),"unexpected extra RPC observations")


def evaluate(tx, reader, fixture):
    report={}
    try:
        report["status"]=inspect(RPC,tx,fixture,report,reader=reader)
    except (ValueError,Unavailable,KeyError,TypeError,AttributeError) as err:
        report.update(status="inconclusive",reason="incomplete or inconsistent RPC observations")
    return report


def capture(tx, fixture=False):
    tx=hx(tx,64,"destination transaction",True)
    validate_capture_mode = fixture is False
    require(validate_capture_mode,"audit capture uses the pinned public testnet RPC only")
    validated_url(RPC,RPC,False)
    reader=CaptureReader()
    derived=evaluate(tx,reader,False)
    return {"schema":SCHEMA,"scope":"Arbitrum Sepolia Bridge v0.10.0, destination only",
            "source_checked":False,"tx":tx,"observed_at_utc":datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "rpc_observations":reader.steps,"diagnosis":derived}


def replay(doc):
    require(isinstance(doc,dict) and set(doc)=={"schema","scope","source_checked","tx","observed_at_utc",
                                                "rpc_observations","diagnosis"} and doc["schema"]==SCHEMA
            and doc["scope"]=="Arbitrum Sepolia Bridge v0.10.0, destination only"
            and doc["source_checked"] is False,"invalid destination audit document")
    tx=hx(doc["tx"],64,"audit transaction",True)
    reader=ReplayReader(doc["rpc_observations"])
    derived=evaluate(tx,reader,False)
    reader.finish()
    require(isinstance(doc["diagnosis"],dict)
            and json.dumps(derived,sort_keys=True)==json.dumps(doc["diagnosis"],sort_keys=True),
            "stored diagnosis differs from offline recomputation")
    return {"status":"reproduced","tx":tx,"destination_status":derived["status"],
            "shellnet_checked":False,"rpc_authenticity_verified":False,"independent_chain_proof_verified":False}


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    cmds=parser.add_subparsers(dest="command",required=True)
    c=cmds.add_parser("capture")
    c.add_argument("tx")
    c.add_argument("output",type=Path)
    r=cmds.add_parser("replay")
    r.add_argument("input",type=Path)
    a=parser.parse_args()
    try:
        if a.command=="capture":
            require(not (a.output.exists() or a.output.is_symlink()),"audit file already exists")
            obj=capture(a.tx)
            raw=(json.dumps(obj,indent=2,sort_keys=True,allow_nan=False)+"\n").encode()
            require(len(raw)<=LIMIT,"audit capture exceeds size limit")
            checked=replay(obj)
            with a.output.open("xb") as f:
                f.write(raw)
            print(json.dumps(checked))
            return 2 if checked["destination_status"]=="inconclusive" else 0
        with a.input.open("rb") as f:
            raw=f.read(LIMIT+1)
        require(len(raw)<=LIMIT,"audit input exceeds size limit")
        print(json.dumps(replay(decode(raw))))
    except (OSError,ValueError,TypeError,KeyError) as err:
        print(json.dumps({"status":"not_verified","reason":str(err)}))
        return 2
    return 0


if __name__=="__main__":
    sys.exit(main())
