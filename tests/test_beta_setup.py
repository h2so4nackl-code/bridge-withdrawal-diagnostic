from importlib.metadata import PackageNotFoundError, version
from pathlib import Path
import unittest
from unittest.mock import patch

from bridge_diagnose_zk import summary
from bridge_doctor import check
from bridge_evm_inclusion import load

ROOT=Path(__file__).resolve().parents[1]
DEPS=ROOT/"requirements-zk.txt"

def available():
    try: return version("py-evm")=="0.12.1b1" and version("py-ecc")=="8.0.0"
    except PackageNotFoundError: return False

class BetaSetup(unittest.TestCase):
    def test_requirements_match_doctor_versions(self):
        text=DEPS.read_text(encoding="utf-8")
        self.assertIn("py-evm==0.12.1b1",text)
        self.assertIn("py-ecc==8.0.0",text)

    def test_missing_dependency_is_offline_and_actionable(self):
        with patch("bridge_doctor.version",side_effect=PackageNotFoundError):
            r=check(self_test=True)
        self.assertFalse(r["offline_zk_prerequisites_met"])
        self.assertEqual(r["offline_self_test"],"not_run")
        self.assertFalse(r["network_checked"])
        self.assertIn("requirements-zk.txt",r["next_steps"][0])

    @unittest.skipUnless(available(),"optional EVM not installed")
    def test_bundled_proof_self_test_without_network(self):
        with patch("socket.socket.connect",side_effect=AssertionError("network")):
            r=check(self_test=True)
        self.assertTrue(r["offline_zk_prerequisites_met"])
        self.assertTrue(r["pinned_runtime_ok"])
        self.assertEqual(r["offline_self_test"],"passed")
        self.assertFalse(r["transaction_submitted"])

    def test_summary_does_not_inflate_rpc_finality(self):
        e=load(ROOT/"examples/usdc-destination-zk.json")
        text=summary({"status":"destination_proof_and_credit_verified",
             "payout":{"height":336920537,"tx":e["transaction"]["hash"],"amount_raw":"500"},
             "token_credit":{"asset":"USDC"},
             "destination_finality":{"status":"reported_finalized_by_both_rpcs"}})
        self.assertIn("500 base units",text)
        self.assertIn("reported finalized by both Sepolia RPCs",text)
        self.assertIn("historical contract state were not independently checked",text)
        self.assertNotIn("state proof verified",text)

    def test_summary_not_verified_does_not_show_success(self):
        text=summary({"status":"not_verified","reason":"payout transaction not found"})
        self.assertIn("Reason: payout transaction not found",text)
        self.assertNotIn("ZK proof: accepted",text)
