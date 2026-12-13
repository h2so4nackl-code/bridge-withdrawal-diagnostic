#!/usr/bin/env python3
"""Read only: preserve the deployed Bridge state while a Sepolia block is recent."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import sys
import time

from bridge_evm_inclusion import HEADER, header_values, load, rlp
from bridge_keccak import keccak256
from bridge_state_capture import CASES, PUBLIC, reader, save_new
from bridge_zk_state import SCHEMA, verify_state
from tracker import CHAIN, EVM_BRIDGE, TOPIC, Unavailable, hx, quantity, require

# Conservative safety margin, not a provider guarantee.
MAX_AGE=96
PROOF_FIELDS={"address","accountProof","balance","codeHash","nonce","storageHash","storageProof"}


def project_header(b):
    wire=header_values(b)
    h="0x"+keccak256(rlp(wire)).hex()
    require(h==b["hash"],"Sepolia header does not match reconstructed hash")
    return {k:b[k] for k in {n for n,_ in HEADER}|{"hash"}}


def read_target(read,tx,wait,clock=time.monotonic,pause=time.sleep):
    deadline=clock()+wait
    while True:
        r=read("eth_getTransactionReceipt",[tx])
        if r is not None:
            break
        remaining=deadline-clock()
        if remaining<=0:
            raise Unavailable("payout receipt not seen before deadline")
        pause(min(remaining,2))
    require(r["transactionHash"]==tx and quantity(r["status"],"payout receipt status")==1,
            "receipt does not match a successful payout")
    h=quantity(r["blockNumber"],"payout height")
    block=hx(r["blockHash"],64,"payout block hash",True)
    logs=r["logs"]
    require(isinstance(logs,list) and len(logs)<=256,"malformed receipt logs")
    candidates=[l for l in logs if l.get("address","").lower()==EVM_BRIDGE and l.get("topics",[])[:1]==[TOPIC]]
    require(len(candidates)==1,"receipt does not identify one pinned Bridge payout event")
    l=candidates[0]
    require(l.get("removed") is False and l["transactionHash"]==tx and l["blockHash"]==block
            and quantity(l["blockNumber"],"payout log block number")==h,
            "reported payout event disagrees with receipt identity")
    return h,block


def collect(runtime,primary,second,tx=None,wait=0,verify=verify_state):
    require(type(wait) is int and 0<=wait<=120,"wait must be 0 to 120 seconds")
    require(tx is not None or not wait,"waiting requires an explicit payout transaction")
    require(quantity(primary("eth_chainId",[]),"primary chain ID")==CHAIN
            and quantity(second("eth_chainId",[]),"second chain ID")==CHAIN,"RPC is not Arbitrum Sepolia")
    target=read_target(primary,tx,wait) if tx else None
    latest=primary("eth_getBlockByNumber",["latest",False])
    tip=quantity(latest["number"],"latest block number")
    if target is not None:
        height,expected=target
        require(0<=tip-height<=MAX_AGE,"payout is outside the configured live window; use archive capture")
        tag=hex(height)
        b=project_header(primary("eth_getBlockByNumber",[tag,False]))
        require(b["hash"]==expected,"payout block changed; refusing to substitute another block")
    else:
        height=tip
        b=project_header(latest)
        expected=b["hash"]
        tag=hex(height)
    require(quantity(b["number"],"selected block number")==height,"different block height returned")

    def get_proof(item):
        role,addr=item
        p=primary("eth_getProof",[addr,[],tag])
        return role,{k:p[k] for k in PROOF_FIELDS}
    with ThreadPoolExecutor(max_workers=5) as pool:
        code=pool.submit(primary,"eth_getCode",[EVM_BRIDGE,tag])
        accounts=dict(pool.map(get_proof,CASES.items()))
        raw=code.result()

    # Each proof is checked under exactly one root; no per-account latest fallback.
    attested=project_header(primary("eth_getBlockByNumber",[tag,False]))
    require(attested==b,"primary block changed during state capture")
    # Independent provider confirmation; give a lagging provider a bounded retry.
    for i in range(3):
        try:
            corroboration=project_header(second("eth_getBlockByNumber",[tag,False]))
        except Unavailable:
            if i==2:
                raise
            time.sleep(1)
        else:
            require(corroboration==b,"providers disagree on the selected block")
            break
    if tx:
        require(read_target(primary,tx,0)==target and read_target(second,tx,0)==target,
                "providers did not corroborate the same payout receipt block")
    evidence={"schema":SCHEMA,"block":b,"accounts":accounts,"bridge_code":raw}
    result=verify(runtime,evidence,expected)
    return evidence,result


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("runtime",type=Path)
    parser.add_argument("output",type=Path)
    parser.add_argument("--provider",choices=PUBLIC,default="arbitrum")
    parser.add_argument("--second-provider",choices=PUBLIC,default="publicnode")
    group=parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--head",action="store_true",help="state snapshot only, no association with a payout")
    group.add_argument("--payout-tx",help="identify the exact block of a newly observed Sepolia Bridge payout")
    parser.add_argument("--wait-seconds",type=int,default=0,help="poll for the given payout, 0 to 120 seconds")
    a=parser.parse_args()
    try:
        require(a.provider!=a.second_provider,"choose two different public endpoints")
        require(not (a.output.exists() or a.output.is_symlink()),"output already exists")
        tx=hx(a.payout_tx,64,"Sepolia payout transaction",True) if a.payout_tx else None
        e,r=collect(load(a.runtime),reader(PUBLIC[a.provider],public=True),
                    reader(PUBLIC[a.second_provider],public=True),tx,a.wait_seconds)
        sha=save_new(a.output,e)
        print(json.dumps({"status":"recent_state_captured_and_verified","evidence_sha256":sha,
                          "mode":"payout_receipt_observation" if tx else "head_snapshot",
                          "payout_receipt_observed":tx,"sources":[a.provider,a.second_provider],
                          "state":r,"independent_payout_finality_verified":False,
                          "transaction_submitted":False},indent=2,sort_keys=True))
    except (OSError,ValueError,TypeError,KeyError,AttributeError,RecursionError,Unavailable) as err:
        print(json.dumps({"status":"recent_state_not_captured","reason":str(err)}))
        return 2
    return 0


if __name__=="__main__":
    sys.exit(main())
