#!/usr/bin/env python3
"""Read-only replay of a published Circuit 4 proof against its historical verifier."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
from pathlib import Path
import re
import sys

from bridge_corroborate import PROVIDERS
from bridge_keccak import selector
from bridge_link import verify
from bridge_origin import load
from bridge_poseidon import FR
from bridge_transport import curl_json
from tracker import CHAIN, EVM_BRIDGE, Unavailable, hx, quantity, require

TUPLE="("+",".join(["uint256"]*12)+")"
WITHDRAW=selector("withdrawByProof(bytes,"+TUPLE+")")
VERIFY=selector("verifyWithdrawal(bytes,"+TUPLE+")")
GET_VERIFIER=selector("bridgeWithdrawalVerifier()")
INPUT_FIELDS=("token_id","amount","recipient_hi","recipient_lo","chain_id","sender","dapp",
              "account","nullifier","final_root","anchor_layer","destination_bridge")
READ_METHODS={"eth_chainId","eth_getTransactionByHash","eth_getBlockByNumber","eth_getCode","eth_call"}


def parse_withdraw(data):
    require(isinstance(data,str) and 10+28*64<=len(data)<=128*1024 and len(data)%2==0
            and re.fullmatch(r"0x[0-9a-fA-F]+",data) and data[:10].lower()==WITHDRAW,
            "unsupported or oversized withdrawByProof input")
    raw=bytes.fromhex(data[10:])
    words=[int.from_bytes(raw[i:i+32],"big") for i in range(0,13*32,32)]
    offset=words[0]
    require(offset==13*32,"noncanonical proof offset")
    length=int.from_bytes(raw[offset:offset+32],"big")
    stop=offset+32+length
    require(25*32<=length<=48*1024 and (stop+31)//32*32==len(raw) and not any(raw[stop:]),
            "malformed proof length or padding")
    proof=raw[offset+32:stop]
    instances=[int.from_bytes(proof[i:i+32],"big") for i in range(0,25*32,32)]
    require(all(x<FR for x in instances),"noncanonical proof field")
    public=dict(zip(INPUT_FIELDS,words[1:]))
    require(instances[12:24]==words[1:],"proof's re-exposed inputs disagree with the ABI tuple")
    require(public["final_root"]>0 and 1<=public["anchor_layer"]<=10,"invalid Circuit 4 anchor")
    return public, proof, VERIFY+data[10:].lower()


def require_source_fields(received, expected):
    for k in INPUT_FIELDS:
        if k not in ("final_root","anchor_layer"):
            require(received[k]==expected[k],f"public proof field {k} differs from source reconstruction")


def read_rpc(url, method, params):
    require(method in READ_METHODS and url in PROVIDERS.values(),"unsupported verification RPC query")
    if method=="eth_call":
        request=params[0]
        data=request.get("data","")
        require(data==GET_VERIFIER and request.get("to")==EVM_BRIDGE
                or data.startswith(VERIFY),
                "only the verifier getter and read-only verification are allowed")
    r=curl_json(url,{"jsonrpc":"2.0","id":1,"method":method,"params":params},PROVIDERS.values())
    require(isinstance(r,dict) and r.get("jsonrpc")=="2.0" and type(r.get("id")) is int
            and r["id"]==1 and not r.get("error") and "result" in r,"verification RPC refused request")
    return r["result"]


def check_transaction(t,tx,expect):
    height,block=expect["receipt_block_height"],expect["receipt_block_hash"]
    require(isinstance(t,dict) and hx(t["hash"],64,"transaction hash",True)==tx
            and hx(t["to"],40,"bridge contract",True)==EVM_BRIDGE
            and hx(t["blockHash"],64,"transaction block",True)==block
            and quantity(t["blockNumber"],"transaction height")==height
            and quantity(t["value"],"transaction value")==0,"transaction identity or Bridge destination differs")
    inputs,proof,verify_data=parse_withdraw(t["input"])
    require_source_fields(inputs,expect)
    return inputs,proof,verify_data


def check_saved_input(case,origin,program,abi,transaction):
    expected={}
    verdict=verify(case,origin,program,abi,public_inputs=expected)
    tx=verdict["destination_transaction"]
    inputs,proof,_=check_transaction(transaction,tx,expected)
    return {"status":"public_inputs_match_source_reconstruction",
            "transaction":tx,"destination_block_hash":expected["receipt_block_hash"],
            "public_inputs":{k:str(v) for k,v in inputs.items()},
            "embedded_public_inputs_match_call":True,
            "proof_sha256":hashlib.sha256(proof).hexdigest(),
            "independent_offline_zk_verification":False,
            "historical_verifier_checked":False,"transaction_submitted":False}


def provider_check(url,tx,expect,read=read_rpc):
    require(quantity(read(url,"eth_chainId",[]),"chain ID")==CHAIN,"RPC is not Arbitrum Sepolia")
    height,block=expect["receipt_block_height"],expect["receipt_block_hash"]
    tag=hex(height)
    def anchor():
        got=read(url,"eth_getBlockByNumber",[tag,False])
        require(got is not None and quantity(got["number"],"block height")==height
                and hx(got["hash"],64,"block hash",True)==block,"historical block differs from the finalized case")
    anchor()
    t=read(url,"eth_getTransactionByHash",[tx])
    inputs,proof,verify_data=check_transaction(t,tx,expect)
    vword=hx(read(url,"eth_call",[{"to":EVM_BRIDGE,"data":GET_VERIFIER},tag]),64,"bridge verifier address")
    require(vword.startswith("0"*24) and int(vword,16)>0,"historical verifier address missing")
    addr="0x"+vword[-40:]
    code=read(url,"eth_getCode",[addr,tag])
    require(isinstance(code,str) and 4<=len(code)<=96*1024 and len(code)%2==0
            and re.fullmatch(r"0x[0-9a-fA-F]+",code),"historical verifier bytecode missing")
    ok=hx(read(url,"eth_call",[{"to":addr,"data":verify_data},tag]),64,"verification result")
    require(int(ok,16) in (0,1),"noncanonical verifier result")
    anchor()
    return {"accepted":int(ok,16)==1,"verifier":addr,"bytecode_sha256":hashlib.sha256(bytes.fromhex(code[2:])).hexdigest(),
            "proof_sha256":hashlib.sha256(proof).hexdigest(),
            "public_inputs":{k:str(v) for k,v in inputs.items()},"verifier_replayed_at_block":height}


def verify_historical(case,origin,program,abi,call=provider_check):
    expected={}
    verdict=verify(case,origin,program,abi,public_inputs=expected)
    tx=verdict["destination_transaction"]
    observations={}
    def one(name,url):
        try:
            return name, call(url,tx,expected)
        except (OSError,ValueError,TypeError,KeyError,AttributeError,Unavailable) as err:
            return name, {"inconclusive":str(err)}
    with ThreadPoolExecutor(max_workers=2) as pool:
        for name,result in pool.map(lambda v:one(*v),PROVIDERS.items()):
            observations[name]=result
    a,b=observations.values()
    if "inconclusive" in a or "inconclusive" in b:
        status="historical_verification_inconclusive"
    elif a!=b:
        status="historical_providers_disagree"
    elif a["accepted"]:
        status="both_rpcs_report_historical_verifier_accepted"
    else:
        status="both_rpcs_report_historical_verifier_rejected"
    return {"status":status,"transaction":tx,"destination_block_hash":expected["receipt_block_hash"],
            "observations":observations,"independent_offline_zk_verification":False,
            "independent_shellnet_consensus_verification":False,"transaction_submitted":False}


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("case",type=Path)
    parser.add_argument("origin",type=Path)
    parser.add_argument("--tvm-cli",required=True,type=Path)
    parser.add_argument("--bridge-abi",required=True,type=Path)
    parser.add_argument("--transaction-json",type=Path,help="check public inputs from a saved public transaction record offline")
    a=parser.parse_args()
    try:
        case,origin=load(a.case),load(a.origin)
        if a.transaction_json:
            r=check_saved_input(case,origin,a.tvm_cli,a.bridge_abi,load(a.transaction_json))
        else:
            r=verify_historical(case,origin,a.tvm_cli,a.bridge_abi)
        print(json.dumps(r,indent=2,sort_keys=True))
    except (OSError,ValueError,TypeError,KeyError,AttributeError,Unavailable) as err:
        print(json.dumps({"status":"not_verified","reason":str(err)}))
        return 2
    return 0 if r["status"] in {"both_rpcs_report_historical_verifier_accepted","public_inputs_match_source_reconstruction"} else 2


if __name__=="__main__":
    sys.exit(main())
