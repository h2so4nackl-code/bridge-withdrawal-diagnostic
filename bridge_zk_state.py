#!/usr/bin/env python3
"""Authenticate the verifier's deployed code against a supplied Sepolia header."""
import argparse
import json
from pathlib import Path
import sys

from bridge_evm_inclusion import header_values, load, rawhex, rlp as encode_rlp
from bridge_keccak import keccak256, selector
from bridge_zk import GET_VERIFIER
from bridge_zk_offline import ADDRESSES, PINNED_BLOCK, VK, pinned_code
from tracker import CHAIN, EVM_BRIDGE, Unavailable, quantity, require

SCHEMA="bridge-verifier-state-proof-v1"
PAYOUT_HEIGHT=336938079


def prove_account(root,address,code,proof):
    try:
        import rlp
        from trie import HexaryTrie
        from trie.exceptions import BadTrieProof
    except ImportError as err:
        raise Unavailable("offline state-proof dependencies are missing; see requirements-zk.txt") from err
    require(isinstance(proof,dict) and rawhex(proof["address"],"proof address",20)==address
            and proof["storageProof"]==[],"unexpected account-proof identity or storage input")
    raw=proof["accountProof"]
    require(isinstance(raw,list) and 1<=len(raw)<=64,"unsupported account proof size")
    encoded=[rawhex(n,"MPT proof node",-2048) for n in raw]
    require(len(set(encoded))==len(encoded),"duplicate account proof nodes")
    try:
        nodes=[rlp.decode(n,strict=True) for n in encoded]
        require(all(isinstance(n,list) and len(n) in (2,17) and rlp.encode(n)==b
                    for n,b in zip(nodes,encoded)),"malformed MPT proof node")
        data=HexaryTrie.get_from_proof(root,keccak256(address),nodes)
        require(data,"account not present under supplied state root")
        account=rlp.decode(data,strict=True)
    except (BadTrieProof,rlp.exceptions.DecodingError,ValueError,TypeError) as err:
        raise ValueError("account proof does not validate under the supplied state root") from err
    require(isinstance(account,list) and len(account)==4 and all(isinstance(x,bytes) for x in account),
            "invalid committed account layout")
    nonce,balance,storage,code_hash=account
    require(len(nonce)<=32 and len(balance)<=32 and not nonce.startswith(b"\0")
            and not balance.startswith(b"\0"),"noncanonical committed account integer")
    require(int.from_bytes(nonce,"big")==quantity(proof["nonce"],"account nonce")
            and int.from_bytes(balance,"big")==quantity(proof["balance"],"account balance")
            and rawhex(proof["storageHash"],"account storage root",32)==storage
            and rawhex(proof["codeHash"],"account code hash",32)==code_hash,
            "RPC account fields disagree with committed account")
    require(keccak256(code)==code_hash,"runtime bytecode differs from committed code hash")
    return "0x"+code_hash.hex()


def verify_wiring(codes, height, timestamp):
    try:
        from eth.db.atomic import AtomicDB
        from eth.vm.chain_context import ChainContext
        from eth.vm.forks.cancun import CancunVM
        from eth.vm.forks.cancun.blocks import CancunBlockHeader
        from eth.vm.message import Message
        from eth.vm.transaction_context import BaseTransactionContext
    except ImportError as err:
        raise Unavailable("offline EVM dependencies are missing; see requirements-zk.txt") from err
    addresses={k:rawhex(v,k+" address",20) for k,v in (ADDRESSES|{"bridge":EVM_BRIDGE}).items()}
    caller=bytes(20)
    state=CancunVM.build_state(AtomicDB(),CancunBlockHeader(difficulty=0,block_number=height,
                gas_limit=150_000,timestamp=timestamp),ChainContext(CHAIN))
    for role,code in codes.items():
        state.set_code(addresses[role],code)
    calls=(("bridge",GET_VERIFIER,bytes(12)+addresses["adapter"]),
           ("adapter",selector("shplonkVerifier()"),bytes(12)+addresses["wrapper"]),
           ("adapter",selector("vkDigest()"),rawhex(VK,"VK digest",32)),
           ("wrapper",selector("yulVerifier()"),bytes(12)+addresses["yul"]))
    for role,getter,want in calls:
        msg=Message(gas=150_000,to=addresses[role],sender=caller,value=0,data=rawhex(getter,"getter",4),
                    code=codes[role],should_transfer_value=False,is_static=True)
        out=state.computation_class.apply_message(state,msg,BaseTransactionContext(gas_price=0,origin=caller))
        require(not out.is_error and not out.children and out.output==want,
                "authenticated verifier wiring differs from the pinned release")


def verify_state(runtime,evidence,expected=None):
    require(isinstance(evidence,dict) and set(evidence)=={"schema","block","accounts","bridge_code"}
            and evidence["schema"]==SCHEMA,"invalid verifier state evidence")
    header=evidence["block"]
    vals=header_values(header)
    bh=keccak256(encode_rlp(vals))
    require(rawhex(header["hash"],"header hash",32)==bh,"state proof header hash mismatch")
    height=quantity(header["number"],"state evidence height")
    historical=bh==rawhex(PINNED_BLOCK,"payout block hash",32) and height==PAYOUT_HEIGHT
    if not historical:
        require(expected is not None,"supply an independently obtained block hash for a non-payout snapshot")
    if expected is not None:
        require(rawhex(expected,"expected block hash",32)==bh,"state proof is for a different block")
    code=pinned_code(runtime)|{"bridge":rawhex(evidence["bridge_code"],"Bridge runtime",-24576)}
    addrs=ADDRESSES|{"bridge":EVM_BRIDGE}
    require(isinstance(evidence["accounts"],dict) and set(evidence["accounts"])==set(addrs),
            "all four account proofs are required")
    root=vals[3]
    hashes={role:prove_account(root,rawhex(addr,role,20),code[role],evidence["accounts"][role])
            for role,addr in addrs.items()}
    verify_wiring(code,height,quantity(header["timestamp"],"block timestamp"))
    return {"status":"payout_block_verifier_wiring_authenticated" if historical else "snapshot_verifier_wiring_authenticated",
            "block_hash":"0x"+bh.hex(),"block_height":height,"state_root":"0x"+root.hex(),
            "account_code_hashes":hashes,"bridge_adapter":ADDRESSES["adapter"],"vk_digest":VK,
            "payout_block_state_authenticated":historical,"caller_block_hash_matched":expected is not None,
            "independent_chain_consensus_verification":False}


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("runtime",type=Path)
    parser.add_argument("state_evidence",type=Path)
    parser.add_argument("--expected-block-hash")
    a=parser.parse_args()
    try:
        result=verify_state(load(a.runtime),load(a.state_evidence),a.expected_block_hash)
        print(json.dumps(result,indent=2,sort_keys=True))
    except (OSError,ValueError,TypeError,KeyError,AttributeError,RecursionError,Unavailable) as err:
        print(json.dumps({"status":"not_verified","reason":str(err)}))
        return 2
    return 0


if __name__=="__main__":
    sys.exit(main())
