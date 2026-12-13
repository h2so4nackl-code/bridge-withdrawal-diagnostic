#!/usr/bin/env python3
"""Check the local testnet diagnostic setup without accessing the network."""
import argparse
from importlib.metadata import PackageNotFoundError, version
import json
from pathlib import Path
import shutil
import sys

from bridge_destination_zk import verify
from bridge_evm_inclusion import load
from bridge_zk_offline import pinned_code
from tracker import Unavailable

EXAMPLES=Path(__file__).resolve().parent/"examples"
EXPECTED={"py-evm":"0.12.1b1","py-ecc":"8.0.0"}


def check(self_test=False):
    versions={}
    for name in EXPECTED:
        try:
            versions[name]=version(name)
        except PackageNotFoundError:
            versions[name]=None
    code=None
    problems=[]
    python_ok=sys.version_info[:2]>=(3,10)
    if not python_ok:
        problems.append("Use Python 3.10 or later; the beta setup is tested on 3.12.")
    if versions!=EXPECTED:
        problems.append("Install the pinned packages from requirements-zk.txt in a virtual environment.")
    try:
        runtime=load(EXAMPLES/"nackl-zk-runtime.json")
        pinned_code(runtime)
        code=True
    except (OSError,ValueError,TypeError,KeyError,AttributeError,RecursionError):
        code=False
        problems.append("Pinned verifier files are missing or changed; extract a fresh copy of the ZIP.")
    has_curl=shutil.which("curl.exe" if sys.platform=="win32" else "curl") is not None
    outcome="not_requested"
    can_run=python_ok and versions==EXPECTED and code
    if self_test:
        outcome="not_run"
        if can_run:
            try:
                v=verify(load(EXAMPLES/"usdc-destination-zk.json"),runtime)
                outcome="passed" if v["original_pairing"] and v["token_credit"]["asset"]=="USDC" else "failed"
            except (OSError,ValueError,TypeError,KeyError,AttributeError,RecursionError,Unavailable):
                outcome="failed"
            if outcome=="failed":
                problems.append("The bundled USDC proof failed to replay locally.")
    if not has_curl:
        problems.append("curl is needed for live hash lookups, but not for offline replay.")
    return {"offline_zk_prerequisites_met":bool(can_run),"curl_available":has_curl,
            "python":sys.version.split()[0],"packages":versions,"pinned_runtime_ok":code,
            "offline_self_test":outcome,"next_steps":problems,
            "network_checked":False,"transaction_submitted":False}


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--self-test",action="store_true",help="run the bundled USDC proof through the local EVM")
    a=parser.parse_args()
    r=check(a.self_test)
    print(json.dumps(r,indent=2,sort_keys=True))
    return 0 if r["offline_zk_prerequisites_met"] and (not a.self_test or r["offline_self_test"]=="passed") else 2


if __name__=="__main__":
    sys.exit(main())
