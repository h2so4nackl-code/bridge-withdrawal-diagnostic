from copy import deepcopy
from importlib.metadata import PackageNotFoundError, version
import json
from pathlib import Path
import subprocess
import sys
import unittest

from bridge_evm_inclusion import load, rawhex
from bridge_zk import parse_withdraw
from bridge_zk_offline import NEGATIVE_WORD, negative_control, pinned_code
from tracker import Invalid

ROOT=Path(__file__).resolve().parents[1]
RT=ROOT/"examples/nackl-zk-runtime.json"
TL=ROOT/"examples/nackl-timeline.json"

def runtime_available():
    try:
        return version("py-evm")=="0.12.1b1" and version("py-ecc")=="8.0.0"
    except PackageNotFoundError:
        return False

class ZKOffline(unittest.TestCase):
    def test_exact_pinned_runtime(self):
        self.assertEqual(len(pinned_code(load(RT))["yul"]),21443)

    def test_modified_verifier_byte_rejected_before_execution(self):
        bad=deepcopy(load(RT))
        code=bad["code"]["yul"]
        bad["code"]["yul"]=code[:22]+("00" if code[22:24]!="00" else "01")+code[24:]
        with self.assertRaisesRegex(Invalid,"pinned digest"):
            pinned_code(bad)

    def test_modified_address_or_vk_rejected(self):
        for key,val in (("adapter","0x"+"33"*20),("vk_digest","0x"+"99"*32)):
            bad=deepcopy(load(RT))
            if key=="adapter": bad["addresses"][key]=val
            else: bad[key]=val
            with self.assertRaisesRegex(Invalid,"runtime profile"):
                pinned_code(bad)

    def test_negative_control_does_not_change_public_inputs(self):
        t=load(TL)["source_case"]["transaction"]
        _,proof,data=parse_withdraw(t["input"])
        original=rawhex(data,"verification call")
        changed=negative_control(original,proof)
        offset=4+13*32+32+32*NEGATIVE_WORD
        self.assertEqual(original[:offset],changed[:offset])
        self.assertNotEqual(original[offset:offset+32],changed[offset:offset+32])
        self.assertEqual(original[offset+32:],changed[offset+32:])

    @unittest.skipUnless(runtime_available(),"optional pinned EVM not installed")
    def test_cli_executes_real_pairing_for_original_and_changed_proof(self):
        stdout=subprocess.check_output([sys.executable,str(ROOT/"bridge.py"),"prove-zk",str(TL),str(RT)],timeout=30)
        verdict=json.loads(stdout)
        self.assertEqual(verdict["status"],"full_circuit_4_proof_verified_offline")
        self.assertTrue(verdict["original_pairing"])
        self.assertFalse(verdict["changed_proof_pairing"])
        self.assertFalse(verdict["independent_historical_state_authentication"])
        self.assertFalse(verdict["independent_chain_consensus_verification"])
        self.assertFalse(verdict["transaction_submitted"])
        self.assertEqual(verdict["proof_sha256"],"71302f52ff5dba402a2934fbec01f397fdceac14f8de8b23e926806fea82cfa3")
