#!/usr/bin/env python3
"""Replay Sepolia payout receipt inclusion against a reconstructed Nitro header."""
import argparse
import json
from pathlib import Path
import re
import sys

from bridge_bundle import replay
from bridge_keccak import keccak256
from tracker import Unavailable, pair, quantity, require

SCHEMA = "bridge-sepolia-inclusion-v1"
LIMIT = 1024 * 1024
MAX_TXS = 256
HEADER = (
    ("parentHash", 32), ("sha3Uncles", 32), ("miner", 20), ("stateRoot", 32),
    ("transactionsRoot", 32), ("receiptsRoot", 32), ("logsBloom", 256),
    ("difficulty", None), ("number", None), ("gasLimit", None), ("gasUsed", None),
    ("timestamp", None), ("extraData", -32), ("mixHash", 32), ("nonce", 8),
    ("baseFeePerGas", None),
)
LATER_FIELDS = {"withdrawalsRoot", "blobGasUsed", "excessBlobGas", "parentBeaconBlockRoot",
                "requestsHash", "requestsRoot"}


def rawhex(v, label, size=-65536):
    require(isinstance(v, str) and len(v) <= 2 + 2 * abs(size)
            and re.fullmatch(r"0x(?:[\da-fA-F]{2})*", v, flags=re.ASCII),
            f"invalid {label} bytes")
    raw = bytes.fromhex(v[2:])
    require(size < 0 or len(raw) == size, f"invalid {label} width")
    return raw


def nbytes(number):
    return number.to_bytes((number.bit_length()+7)//8, "big")


def prefix(n, short):
    width = nbytes(n)
    return bytes([short+n]) if n <= 55 else bytes([short+55+len(width)]) + width


def rlp(value):
    if isinstance(value, bytes):
        return value if len(value)==1 and value[0]<128 else prefix(len(value),128)+value
    payload = b"".join(rlp(v) for v in value)
    return prefix(len(payload),192)+payload


def nibbles(buf):
    return tuple(n for byte in buf for n in (byte>>4,byte & 15))


def packed(path, leaf):
    odd=len(path)%2
    ns=((2*int(leaf)+odd,) if odd else (2*int(leaf),0))+path
    return bytes((a<<4)|b for a,b in zip(ns[::2],ns[1::2]))


def child(node):
    wire=rlp(node)
    return node if len(wire)<32 else keccak256(wire)


def trie(rows):
    if len(rows)==1:
        path,value=rows[0]
        return [packed(path,True),value]
    first,last=rows[0][0],rows[-1][0]
    shared=next((i for i,(a,b) in enumerate(zip(first,last)) if a!=b),min(len(first),len(last)))
    if shared:
        return [packed(first[:shared],False),child(trie([(p[shared:],v) for p,v in rows]))]
    branches=[b""]*17
    groups={}
    for path,value in rows:
        if path:
            groups.setdefault(path[0],[]).append((path[1:],value))
        else:
            branches[16]=value
    for i,group in groups.items():
        branches[i]=child(trie(group))
    return branches


def root(values):
    require(0<len(values)<=MAX_TXS,"unsupported transaction count")
    rows=sorted((nibbles(rlp(nbytes(i))),v) for i,v in enumerate(values))
    return keccak256(rlp(trie(rows)))


def header_values(header):
    require(isinstance(header,dict) and LATER_FIELDS.isdisjoint(header),
            "unsupported Sepolia Nitro header layout")
    return [nbytes(quantity(header[k],k)) if size is None else rawhex(header[k],k,size)
            for k,size in HEADER]


def encode_log(log):
    topics=log["topics"]
    require(isinstance(topics,list) and len(topics)<=4,"invalid receipt log topics")
    return [rawhex(log["address"],"log address",20),
            [rawhex(x,"log topic",32) for x in topics],rawhex(log["data"],"log data")]


def encode_receipt(receipt):
    status=quantity(receipt["status"],"receipt status")
    require(status in (0,1),"invalid receipt status")
    tag=quantity(receipt["type"],"receipt type")
    require(tag in (0,1,2,3,4,0x64,0x65,0x66,0x68,0x69,0x6a,0x6b),
            "unsupported receipt type")
    logs=receipt["logs"]
    require(isinstance(logs,list) and len(logs)<=256,"unsupported receipt log count")
    payload=rlp([nbytes(status),nbytes(quantity(receipt["cumulativeGasUsed"],"cumulative gas")),
                 rawhex(receipt["logsBloom"],"receipt bloom",256),[encode_log(x) for x in logs]])
    return (bytes([tag]) if tag else b"")+payload


def item_bounds(data, pos, end):
    require(pos<end,"truncated transaction RLP")
    tag=data[pos]
    if tag<128:
        return pos,pos+1,False
    base=192 if tag>=192 else 128
    start=pos+1
    length=tag-base
    if length>55:
        width=length-55
        require(start+width<=end and data[start]!=0,"invalid transaction RLP length")
        length=int.from_bytes(data[start:start+width],"big")
        start+=width
        require(length>55,"noncanonical transaction RLP length")
    stop=start+length
    require(stop<=end,"oversized transaction RLP item")
    require(base==192 or length!=1 or data[start]>=128,"noncanonical transaction RLP byte")
    return start,stop,base==192


def bind_payout_input(raw, saved):
    require(raw[:1]==b"\x02","unsupported signed payout transaction envelope")
    start,end,is_list=item_bounds(raw,1,len(raw))
    require(is_list and end==len(raw),"invalid payout transaction RLP envelope")
    parts=[]
    while start<end:
        a,b,is_list=item_bounds(raw,start,end)
        parts.append((raw[a:b],is_list))
        require(len(parts)<=12,"too many signed transaction fields")
        start=b
    require(len(parts)==12 and [i for i,p in enumerate(parts) if p[1]]==[8],
            "unsupported signed EIP-1559 payout layout")
    require(parts[0][0]==nbytes(421614) and parts[5][0]==rawhex(saved["to"],"Bridge recipient",20)
            and parts[6][0]==nbytes(quantity(saved["value"],"payout call value"))
            and parts[7][0]==rawhex(saved["input"],"payout calldata"),
            "archived Bridge calldata differs from committed transaction")


def verify_block(evidence,height,block,tx,checkpoint=None):
    """Rebuild the specified block commitments without consulting a node."""
    require(isinstance(evidence,dict) and set(evidence)=={"schema","block","receipts","raw_transactions"}
            and evidence["schema"]==SCHEMA,"invalid receipt inclusion evidence")
    h,rows,raw=evidence["block"],evidence["receipts"],evidence["raw_transactions"]
    fields=header_values(h)
    computed="0x"+keccak256(rlp(fields)).hex()
    require(computed==block==h["hash"] and quantity(h["number"],"block height")==height,
            "reconstructed header does not match the recorded payout block")
    if checkpoint is not None:
        require(rawhex(checkpoint,"trusted block hash",32)==bytes.fromhex(computed[2:]),
                "reconstructed block differs from the caller's checkpoint")
    hashes=h["transactions"]
    require(isinstance(hashes,list) and isinstance(rows,list) and 0<len(hashes)==len(rows)<=MAX_TXS
            and len(set(hashes))==len(hashes) and tx in hashes,"block transaction listing and receipts disagree")
    values=[]
    log_index=0
    index=hashes.index(tx)
    for i,(r,t) in enumerate(zip(rows,hashes)):
        rawhex(t,"listed transaction hash",32)
        require(r["transactionHash"]==t and r["blockHash"]==computed
                and quantity(r["blockNumber"],"receipt height")==height
                and quantity(r["transactionIndex"],"receipt position")==i,"receipt is not in block order")
        values.append(encode_receipt(r))
        for log in r["logs"]:
            require(quantity(log["logIndex"],"log position")==log_index
                    and log["transactionHash"]==t and log["blockHash"]==computed
                    and quantity(log["transactionIndex"],"log transaction position")==i
                    and quantity(log["blockNumber"],"log height")==height
                    and log.get("removed") is False,"receipt log metadata disagrees with derived position")
            log_index+=1
    require(root(values)==fields[5],"reconstructed receipts trie root mismatch")

    tx_values=None
    if raw is not None:
        require(isinstance(raw,list) and len(raw)==len(hashes),"missing raw transactions")
        tx_values=[rawhex(v,"raw transaction") for v in raw]
        require(all(v and "0x"+keccak256(v).hex()==t for v,t in zip(tx_values,hashes))
                and root(tx_values)==fields[4],"block transaction trie mismatch")
    return h,rows,tx_values,index


def check(bundle,evidence,checkpoint=None,verdict=None):
    """Check committed payout logs; do not infer canonical-chain trust."""
    if verdict is None:
        verdict=replay(bundle)
    payout=bundle["case"]["conclusion"]["payout"]
    height,block,tx=payout["height"],payout["block_hash"],payout["tx"]
    h,rows,tx_values,index=verify_block(evidence,height,block,tx,checkpoint)
    for source in bundle["case"]["destination_observations"]["sources"]:
        archived=[r["result"] for r in source["rpc_observations"] if r["method"]=="eth_getTransactionReceipt"]
        require(len(archived)==1,"missing archived payout receipt")
        ref=archived[0]
        saved=rows[index]
        require(all(ref[k]==saved[k] for k in ("transactionHash","blockHash","blockNumber","status"))
                and [encode_log(x) for x in ref["logs"]]==[encode_log(x) for x in saved["logs"]]
                and [x["logIndex"] for x in ref["logs"]]==[x["logIndex"] for x in saved["logs"]],
                "proven receipt differs from the archived payout receipt")

    if tx_values is not None:
        bind_payout_input(tx_values[index],bundle["transaction"])
    raw=tx_values
    computed=h["hash"]
    return {"status":"payout_receipt_root_verified","block_hash":computed,"block_height":height,
            "receipt_index":index,"receipt_count":len(rows),"receipts_root":h["receiptsRoot"],
            "payout_tx":verdict["destination_payout"],"transaction_hash_committed":raw is not None,
            "payout_calldata_committed":raw is not None,"caller_checkpoint_matched":checkpoint is not None,
            "independent_chain_consensus_verification":False,
            "independent_offline_zk_verification":False}


def load(path):
    with path.open("rb") as f:
        data=f.read(LIMIT+1)
    require(len(data)<=LIMIT,"inclusion input exceeds size limit")
    return json.loads(data,object_pairs_hook=pair)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("bundle",type=Path)
    parser.add_argument("evidence",type=Path)
    parser.add_argument("--expected-block-hash",help="caller-supplied known Sepolia header hash")
    a=parser.parse_args()
    try:
        result=check(load(a.bundle),load(a.evidence),a.expected_block_hash)
    except (OSError,ValueError,TypeError,KeyError,AttributeError,RecursionError,Unavailable) as err:
        print(json.dumps({"status":"not_verified","reason":str(err)}))
        return 2
    print(json.dumps(result,indent=2,sort_keys=True))
    return 0


if __name__=="__main__":
    sys.exit(main())
