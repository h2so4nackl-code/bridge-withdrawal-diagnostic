#!/usr/bin/env python3
"""Read only: obtain and validate state evidence for the pinned payout block."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import tempfile
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener
import sys

from bridge_evm_inclusion import HEADER, LIMIT, header_values, load, rlp
from bridge_keccak import keccak256
from bridge_transport import curl_json
from bridge_zk_offline import ADDRESSES, PINNED_BLOCK, pinned_code
from bridge_zk_state import PAYOUT_HEIGHT, SCHEMA, verify_state
from tracker import CHAIN, EVM_BRIDGE, Unavailable, pair, quantity, require

PUBLIC={
    "arbitrum":"https://sepolia-rollup.arbitrum.io/rpc",
    "publicnode":"https://arbitrum-sepolia-rpc.publicnode.com",
    "drpc":"https://arbitrum-sepolia.drpc.org",
    "tenderly":"https://arbitrum-sepolia.gateway.tenderly.co",
}
TAG=hex(PAYOUT_HEIGHT)
METHODS={"eth_chainId","eth_getBlockByNumber","eth_getProof","eth_getCode","eth_getTransactionReceipt"}
CASES=ADDRESSES|{"bridge":EVM_BRIDGE}


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self,*_args,**_kwargs):
        return None


def endpoint(value):
    try:
        p=urlsplit(value)
        accepted=(p.scheme=="https" and p.hostname is not None and not p.fragment
                  and p.username is None and p.password is None and len(value)<=4096
                  and not any(c.isspace() or ord(c)<32 for c in value) and p.port in (None,443))
    except (ValueError,TypeError):
        accepted=False
    require(accepted,"archive RPC must be HTTPS without user-info, fragment or custom port")
    return value


def error_kind(error):
    if not isinstance(error,dict):
        return "rpc_error"
    msg=error.get("message","")
    msg=msg.lower() if isinstance(msg,str) else ""
    if error.get("code")==-32601:
        return "method_unavailable"
    if any(x in msg for x in ("unknown state","missing trie","historical state","proof window","state unavailable")):
        return "historical_trie_unavailable"
    if any(x in msg for x in ("api key","api token","personal token","unauthorized","authenticate","whitelist")):
        return "authentication_required"
    return "rpc_error"


def reader(url,public=False):
    address=endpoint(url)
    opener=build_opener(NoRedirect())
    def read(method,params):
        require(method in METHODS,"only read-only archive RPC methods are allowed")
        payload={"jsonrpc":"2.0","id":1,"method":method,"params":params}
        if public:
            reply=curl_json(address,payload,set(PUBLIC.values()))
        else:
            request=Request(address,data=json.dumps(payload).encode(),
                            headers={"Content-Type":"application/json","Accept":"application/json"},method="POST")
            try:
                with opener.open(request,timeout=10) as response:
                    raw=response.read(LIMIT+1)
            except HTTPError as e:
                if e.code in (401,403):
                    raise Unavailable("authentication_or_transport_refused") from None
                if e.code==429:
                    raise Unavailable("provider_rate_limited") from None
                raise Unavailable("rpc_http_error") from None
            except (URLError,TimeoutError,OSError,ValueError):
                raise Unavailable("rpc_transport_unavailable") from None
            require(len(raw)<=LIMIT,"RPC response exceeds size limit")
            try:
                reply=json.loads(raw,object_pairs_hook=pair)
            except (ValueError,RecursionError):
                raise Unavailable("rpc_invalid_json") from None
        require(isinstance(reply,dict) and reply.get("jsonrpc")=="2.0" and type(reply.get("id")) is int
                and reply["id"]==1,"invalid RPC envelope")
        if reply.get("error"):
            raise Unavailable(error_kind(reply["error"]))
        if "result" not in reply or (reply["result"] is None and method!="eth_getTransactionReceipt"):
            raise Unavailable("rpc_result_unavailable")
        return reply["result"]
    return read


def canonical_header(block):
    fields=header_values(block)
    require(quantity(block["number"],"archive block height")==PAYOUT_HEIGHT
            and block["hash"]==PINNED_BLOCK and "0x"+keccak256(rlp(fields)).hex()==PINNED_BLOCK,
            "archive returned a different block than the pinned payout block")
    return fields


def capture(runtime,read,verify=verify_state):
    pinned_code(runtime)
    require(quantity(read("eth_chainId",[]),"RPC chain ID")==CHAIN,"archive RPC is not Arbitrum Sepolia")
    b=read("eth_getBlockByNumber",[TAG,False])
    expected=canonical_header(b)
    accounts={}
    for role,addr in CASES.items():
        p=read("eth_getProof",[addr,[],TAG])
        require(isinstance(p,dict) and p.get("accountProof"),"archive returned no account proof")
        accounts[role]=p
    code=read("eth_getCode",[EVM_BRIDGE,TAG])
    require(canonical_header(read("eth_getBlockByNumber",[TAG,False]))==expected,
            "archive header changed during capture")
    # Keep only verified public fields rather than arbitrary provider metadata.
    keys={"address","accountProof","balance","codeHash","nonce","storageHash","storageProof"}
    accounts={role:{k:v[k] for k in keys} for role,v in accounts.items()}
    hk={k for k,_ in HEADER}|{"hash"}
    evidence={"schema":SCHEMA,"block":{k:b[k] for k in hk},"accounts":accounts,"bridge_code":code}
    verdict=verify(runtime,evidence,PINNED_BLOCK)
    require(verdict["payout_block_state_authenticated"],"captured evidence did not authenticate the payout block")
    return evidence,verdict


def save_new(path,evidence):
    data=(json.dumps(evidence,indent=2,sort_keys=True,allow_nan=False)+"\n").encode()
    require(len(data)<=LIMIT,"evidence exceeds size limit")
    # Atomic publication without replacing prior files or existing symlinks.
    with tempfile.NamedTemporaryFile(dir=path.parent,prefix=".bridge-state-",delete=False) as f:
        temp=Path(f.name)
        try:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        except BaseException:
            f.close()
            temp.unlink(missing_ok=True)
            raise
    try:
        os.link(temp,path)
    finally:
        temp.unlink(missing_ok=True)
    return hashlib.sha256(data).hexdigest()


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("runtime",type=Path)
    parser.add_argument("output",type=Path)
    parser.add_argument("--provider",choices=[*PUBLIC,"custom"],default="arbitrum",
                        help="custom reads BRIDGE_ARCHIVE_RPC_URL without printing it")
    a=parser.parse_args()
    try:
        require(not (a.output.exists() or a.output.is_symlink()),"output already exists")
        url=PUBLIC[a.provider] if a.provider!="custom" else os.environ.get("BRIDGE_ARCHIVE_RPC_URL","")
        evidence,verdict=capture(load(a.runtime),reader(url,public=a.provider!="custom"))
        sha=save_new(a.output,evidence)
        print(json.dumps({"status":"historical_state_captured_and_verified","provider":a.provider,
                          "evidence_sha256":sha,"state":verdict},indent=2,sort_keys=True))
    except Unavailable as e:
        print(json.dumps({"status":"historical_state_not_captured","provider":a.provider,"reason":str(e)}))
        return 2
    except (OSError,ValueError,TypeError,KeyError,AttributeError,RecursionError) as e:
        # Never echo structured endpoint fields or exception context that can reveal credentials.
        reason=str(e) if type(e).__name__=="Invalid" else "invalid_input_or_unwritable_output"
        print(json.dumps({"status":"historical_state_not_captured","provider":a.provider,"reason":reason}))
        return 2
    return 0


if __name__=="__main__":
    sys.exit(main())
