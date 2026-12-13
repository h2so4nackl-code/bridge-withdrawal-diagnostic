#!/usr/bin/env python3
"""Verify a pinned Circuit 4 proof and its committed Sepolia payout; no source reconstruction."""
import argparse
import hashlib
import json
from pathlib import Path
import sys

from bridge_credit import ASSETS, check_credit, topic_address
from bridge_evm_inclusion import bind_payout_input, load, verify_block
from bridge_zk import parse_withdraw
from bridge_zk_offline import UPSTREAM, VK, execute_pairing
from tracker import CHAIN, EVM_BRIDGE, EVM_DEPLOY, TOPIC, Unavailable, hx, quantity, require

SCHEMA="bridge-destination-zk-case-v1"


def check_logs(pub,receipt,tx,height,block):
    require(pub["chain_id"]==CHAIN and pub["destination_bridge"]==int(EVM_BRIDGE,16),
            "proof is for a different Bridge or chain")
    require(pub["token_id"] in ASSETS and 0<pub["amount"]<2**128 and 0<pub["nullifier"]
            and max(pub["recipient_hi"],pub["recipient_lo"])<2**80,"invalid withdrawal public values")
    nullifier=f"0x{pub['nullifier']:064x}"
    recipient=f"0x{pub['recipient_hi']*2**80+pub['recipient_lo']:040x}"
    require(quantity(receipt["status"],"payout receipt status")==1,"payout transaction did not succeed")
    logs=receipt["logs"]
    event=[l for l in logs if l["address"]==EVM_BRIDGE and l["topics"][:1]==[TOPIC]]
    require(len(event)==1,"payout receipt lacks an unambiguous Bridge event")
    l=event[0]
    topics=l["topics"]
    require(len(topics)==4 and hx(topics[1],64,"nullifier",True)==nullifier
            and topic_address(topics[2],"payout recipient")==recipient
            and int(hx(topics[3],64,"payout token ID"),16)==pub["token_id"],
            "Bridge event differs from public proof inputs")
    d=hx(l["data"],128,"Bridge event body")
    require(int(d[:64],16)==pub["amount"] and d[64:88]=="0"*24,
            "Bridge event amount or submitter address encoding differs")
    payout={"tx":tx,"height":height,"block_hash":block,"recipient":recipient,
            "token_id":pub["token_id"],"amount_raw":str(pub["amount"]),
            "log_index":quantity(l["logIndex"],"Bridge log position")}
    credit=check_credit(logs,payout)
    require(credit["status"]=="observed_in_receipt","exact ERC-20 credit not observed in the committed receipt")
    return payout,credit,nullifier


def verify(evidence,runtime,expected=None,execute=execute_pairing):
    require(isinstance(evidence,dict) and set(evidence)=={"schema","transaction","block_evidence"}
            and evidence["schema"]==SCHEMA,"invalid destination ZK evidence")
    t=evidence["transaction"]
    require(isinstance(t,dict) and set(t)=={"blockHash","blockNumber","hash","input","to","value"},
            "unexpected payout transaction fields")
    height=quantity(t["blockNumber"],"payout block height")
    require(height>=EVM_DEPLOY and t["to"]==EVM_BRIDGE and quantity(t["value"],"call value")==0,
            "transaction is outside the pinned testnet Bridge profile")
    block=hx(t["blockHash"],64,"payout block hash",True)
    tx=hx(t["hash"],64,"payout transaction hash",True)
    h,rows,raw,index=verify_block(evidence["block_evidence"],height,block,tx,expected)
    require(raw is not None,"raw transactions are required to bind payout calldata")
    bind_payout_input(raw[index],t)
    pub,proof,verify_call=parse_withdraw(t["input"])
    payout,credit,nullifier=check_logs(pub,rows[index],tx,height,block)
    gas=execute(runtime,proof,verify_call,height,quantity(h["timestamp"],"payout timestamp"))
    return {"status":"destination_proof_and_credit_verified","payout":payout,"token_credit":credit,
            "nullifier":nullifier,"receipt_index":index,"proof_sha256":hashlib.sha256(proof).hexdigest(),
            "upstream_commit":UPSTREAM,"vk_digest":VK,"original_pairing":True,"positive_execution_gas":gas,
            "caller_block_hash_matched":expected is not None,"source_event_independently_reconstructed":False,
            "independent_historical_state_authentication":False,"independent_chain_consensus_verification":False,
            "transaction_submitted":False}


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("case",type=Path)
    parser.add_argument("verifier_runtime",type=Path)
    parser.add_argument("--expected-block-hash")
    a=parser.parse_args()
    try:
        v=verify(load(a.case),load(a.verifier_runtime),a.expected_block_hash)
        print(json.dumps(v,indent=2,sort_keys=True))
    except (OSError,ValueError,TypeError,KeyError,AttributeError,RecursionError,Unavailable) as err:
        print(json.dumps({"status":"not_verified","reason":str(err)}))
        return 2
    return 0


if __name__=="__main__":
    sys.exit(main())
