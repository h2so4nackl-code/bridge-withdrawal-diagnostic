#!/usr/bin/env python3
"""Replay the released Circuit 4 SHPLONK verifier in an isolated local EVM."""
import argparse
import hashlib
from importlib.metadata import PackageNotFoundError, version
import json
from pathlib import Path
import sys

from bridge_evm_inclusion import load, rawhex
from bridge_keccak import selector
from bridge_poseidon import FR
from bridge_timeline import check_timeline, unpack
from bridge_zk import parse_withdraw
from tracker import CHAIN, Unavailable, require

SCHEMA="bridge-c4-historical-runtime-v1"
UPSTREAM="9a6a82202e3a2bbd2e9c8eb483ffb613c5ef3212"
PINNED_BLOCK="0x03981ef37128c9ca5a10c45b195e5cd0c97684d15e48294a85eb4ad3f61d9d7e"
ADDRESSES={
    "adapter":"0x6b970144718aa48ed4d84a8c1a722ef5d8eb4fce",
    "wrapper":"0xd0b28734a2063eda3e793d571dfeb60096a7edb2",
    "yul":"0xad99400492258e2344c8d17f0065165452300ed4",
}
DIGESTS={
    "adapter":"1ce01065bccecee879bd67faba1c8af78b9053d255d517565f5ec794bc6e9647",
    "wrapper":"d416a0d99e34e76a126763c8f7d477464383a201b126bc0e3e8e33da58c899bc",
    "yul":"9b22c307e71096b363d5d9243221320667e9f7b97ec8bb9fd051ecfd8ed5ad29",
}
VK="0x270ab8cffad039f940180424f011e766bf24d3d2afa4a5068892caa9ef10d6ac"
TRUE=bytes(31)+b"\x01"
FALSE=bytes(32)
PAIRING=bytes(19)+b"\x08"
NEGATIVE_WORD=111


def pinned_code(doc):
    require(isinstance(doc,dict) and set(doc)=={"schema","block_hash","addresses","code","vk_digest"}
            and doc["schema"]==SCHEMA and doc["block_hash"]==PINNED_BLOCK
            and doc["addresses"]==ADDRESSES and doc["vk_digest"]==VK,"unsupported verifier runtime profile")
    require(isinstance(doc["code"],dict) and set(doc["code"])==set(ADDRESSES),"unexpected verifier code set")
    code={k:rawhex(v,k+" runtime",-24576) for k,v in doc["code"].items()}
    require(all(hashlib.sha256(v).hexdigest()==DIGESTS[k] for k,v in code.items()),
            "verifier runtime differs from its pinned digest")
    return code


def negative_control(data, proof):
    word=proof[NEGATIVE_WORD*32:(NEGATIVE_WORD+1)*32]
    require(len(word)==32 and int.from_bytes(word,"big")<FR,"unsupported regression control proof layout")
    start=4+13*32+32+NEGATIVE_WORD*32
    require(data[start:start+32]==word,"negative control must change only a proof scalar")
    return data[:start]+((int.from_bytes(word,"big")+1)%FR).to_bytes(32,"big")+data[start+32:]


def execute_pairing(runtime,proof,verify_call,height,timestamp,check_negative=False):
    """Run only the pinned verifier path with the original proof bytes."""
    code=pinned_code(runtime)
    require("0x"+proof[24*32:25*32].hex()==VK,"proof VK digest differs from the release pin")
    try:
        require(version("py-evm")=="0.12.1b1" and version("py-ecc")=="8.0.0",
                "use the pinned offline EVM dependencies")
        from eth.db.atomic import AtomicDB
        from eth.vm.chain_context import ChainContext
        from eth.vm.forks.cancun import CancunVM
        from eth.vm.forks.cancun.blocks import CancunBlockHeader
        from eth.vm.message import Message
        from eth.vm.transaction_context import BaseTransactionContext
    except (ImportError,PackageNotFoundError) as err:
        raise Unavailable("offline EVM dependencies are missing; see requirements-zk.txt") from err

    z=bytes(20)
    addresses={k:rawhex(v,k,20) for k,v in ADDRESSES.items()}
    def call(role,data):
        state=CancunVM.build_state(AtomicDB(),CancunBlockHeader(difficulty=0,
            block_number=height,gas_limit=3_000_000,
            timestamp=timestamp),ChainContext(CHAIN))
        for name,value in code.items():
            state.set_code(addresses[name],value)
        to=addresses[role]
        msg=Message(gas=3_000_000,to=to,sender=z,value=0,data=data,code=code[role],
                    should_transfer_value=False,is_static=True)
        return state.computation_class.apply_message(state,msg,BaseTransactionContext(gas_price=0,origin=z))

    for role, getter, expected in (("adapter","vkDigest()",rawhex(VK,"VK digest",32)),
            ("adapter","shplonkVerifier()",bytes(12)+addresses["wrapper"]),
            ("wrapper","yulVerifier()",bytes(12)+addresses["yul"])):
        c=call(role,rawhex(selector(getter),"selector",4))
        require(not c.is_error and c.output==expected,"pinned verifier contract wiring differs")
    def tree(computation):
        yield computation
        for c in computation.children:
            yield from tree(c)
    def pairing_result(computation):
        return [c.output for c in tree(computation)
                if c.msg.code_address==PAIRING and not c.is_error]

    data=rawhex(verify_call,"verification calldata")
    positive=call("adapter",data)
    require(not positive.is_error and positive.output==TRUE and pairing_result(positive)==[TRUE],
            "official verifier did not accept the proof through the BN254 pairing")
    if check_negative:
        negative=call("adapter",negative_control(data,proof))
        require(not negative.is_error and negative.output==FALSE and pairing_result(negative)==[FALSE],
                "changed proof scalar did not produce the expected negative pairing control")
    return positive.get_gas_used()


def verify(capsule, runtime):
    bundle,anchor,payout=unpack(capsule)
    timeline=check_timeline(bundle,anchor,payout)
    require(timeline["payout"]["block_hash"]==PINNED_BLOCK,"wrong payout block for this verifier profile")
    public,proof,verify_call=parse_withdraw(bundle["transaction"]["input"])
    gas=execute_pairing(runtime,proof,verify_call,timeline["payout"]["block_height"],
                        timeline["payout"]["timestamp"],check_negative=True)
    return {"status":"full_circuit_4_proof_verified_offline",
            "transaction":timeline["payout"]["payout_tx"],"block_hash":PINNED_BLOCK,
            "upstream_commit":UPSTREAM,"pin_source":"historical_rpc_code_and_upstream_yul_artifact",
            "proof_sha256":hashlib.sha256(proof).hexdigest(),"vk_digest":VK,
            "public_inputs":{k:str(v) for k,v in public.items()},
            "original_pairing":True,"changed_proof_pairing":False,
            "positive_execution_gas":gas,"runtime_sha256":DIGESTS,
            "independent_historical_state_authentication":False,
            "independent_chain_consensus_verification":False,
            "transaction_submitted":False}


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("timeline",type=Path)
    parser.add_argument("verifier_runtime",type=Path)
    parser.add_argument("--state-evidence",type=Path,help="optional EIP-1186 evidence for the payout block")
    args=parser.parse_args()
    try:
        runtime=load(args.verifier_runtime)
        result=verify(load(args.timeline),runtime)
        if args.state_evidence is not None:
            from bridge_zk_state import verify_state
            state=verify_state(runtime,load(args.state_evidence),PINNED_BLOCK)
            require(state["payout_block_state_authenticated"],"state proof is not for the payout block")
            result["independent_historical_state_authentication"]=True
            result["authenticated_state"]=state
        print(json.dumps(result,indent=2,sort_keys=True))
    except (OSError,ValueError,TypeError,KeyError,AttributeError,RecursionError,Unavailable) as err:
        print(json.dumps({"status":"not_verified","reason":str(err)}))
        return 2
    return 0


if __name__=="__main__":
    sys.exit(main())
