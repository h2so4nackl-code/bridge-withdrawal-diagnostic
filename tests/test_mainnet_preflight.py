from copy import deepcopy
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from bridge_mainnet import compare, load, PIN_NAMES, ROUTE_STATUS

ENTRY = Path(__file__).resolve().parents[1] / "bridge.py"


class MainnetPreflightTest(unittest.TestCase):
    def setUp(self):
        contracts = {name: {"address": f"0x{i:040x}", "runtime_code_keccak256": f"0x{i+7:064x}"}
                     for i, name in enumerate(PIN_NAMES, 1)}
        self.c = dict(schema="bridge-mainnet-candidate-v1", source_network="acki-nacki-mainnet",
                      destination_chain_id=8453, deployment_height=100,
                      deployment_source="https://github.com/gosh-sh/bridge/releases/tag/synthetic",
                      contracts=contracts)
        self.o = dict(schema="bridge-mainnet-observation-v1", chain_id=8453, block_number=100,
                      block_hash=f"0x{99:064x}", contracts=deepcopy(contracts))

    def cli(self, *args):
        return subprocess.run([sys.executable, str(ENTRY), "mainnet-preflight", *args],
                              capture_output=True, text=True, timeout=5)

    def test_default_is_disabled_without_io(self):
        r = self.cli()
        self.assertEqual(r.returncode, 0)
        data = json.loads(r.stdout)
        self.assertEqual(data["route_status"], ROUTE_STATUS)
        self.assertFalse(data["network_accessed"])
        self.assertFalse(data["transaction_submitted"])
        self.assertEqual(data["preflight"], "not_requested")

    def test_successful_offline_comparison_is_not_authentication(self):
        with tempfile.TemporaryDirectory() as d:
            c, o = Path(d)/"c.json", Path(d)/"o.json"
            c.write_text(json.dumps(self.c))
            o.write_text(json.dumps(self.o))
            r = self.cli("--candidate", str(c), "--observation", str(o))
        self.assertEqual(r.returncode, 0)
        data = json.loads(r.stdout)
        self.assertEqual(data["matched_roles"], list(PIN_NAMES))
        self.assertEqual(data["preflight"], "offline_inputs_match")
        self.assertEqual(data["route_status"], ROUTE_STATUS)
        self.assertFalse(data["deployment_authenticated"])
        self.assertFalse(data["network_accessed"])
        for layer in ("destination_payout", "zk_proof", "source_origin", "historical_state"):
            self.assertEqual(data[layer], "not_checked")

    def test_missing_candidate_or_observation_returns_nonzero(self):
        r = self.cli("--candidate", "unused.json")
        self.assertEqual(r.returncode, 2)
        self.assertEqual(json.loads(r.stdout)["preflight"], "rejected")

    def test_missing_files_return_nonzero(self):
        r = self.cli("--candidate", "absent1.json", "--observation", "absent2.json")
        self.assertEqual(r.returncode, 2)

    def test_absent_verifier_pin_rejected(self):
        del self.c["contracts"]["withdrawal_verifier"]
        with self.assertRaisesRegex(ValueError, "missing or unexpected"):
            compare(self.c, self.o)

    def test_other_network_rejected(self):
        self.o["chain_id"] = 42161
        with self.assertRaisesRegex(ValueError, "wrong destination"):
            compare(self.c, self.o)

    def test_matching_testnet_profiles_rejected(self):
        for chain in (421614, 11155111, 31337):
            with self.subTest(chain=chain), self.assertRaisesRegex(ValueError, "known test chain"):
                self.c["destination_chain_id"] = self.o["chain_id"] = chain
                compare(self.c, self.o)

    def test_wrong_source_rejected(self):
        self.c["source_network"] = "shellnet"
        with self.assertRaisesRegex(ValueError, "wrong source"):
            compare(self.c, self.o)

    def test_bad_source_urls_rejected(self):
        for url in ("http://ackinacki.com/news/a", "https://ackinacki.com.example.net/news/a",
                    "https://github.com/other/bridge/releases", "https://ackinacki.com/foo\nbar"):
            with self.subTest(url=url), self.assertRaisesRegex(ValueError, "deployment source"):
                self.c["deployment_source"] = url
                compare(self.c, self.o)

    def test_altered_addresses_and_runtime_pins_rejected_for_all_roles(self):
        for role in PIN_NAMES:
            for field, size, error in (("address", 40, "address mismatch"),
                                       ("runtime_code_keccak256", 64, "runtime hash mismatch")):
                with self.subTest(role=role, field=field), self.assertRaisesRegex(ValueError, error):
                    o = deepcopy(self.o)
                    o["contracts"][role][field] = f"0x{121:0{size}x}"
                    compare(self.c, o)

    def test_zero_and_reused_addresses_rejected(self):
        for address, error in (("0x"+"0"*40, "nonzero"), (self.c["contracts"]["nackl"]["address"], "distinct")):
            with self.subTest(address=address), self.assertRaisesRegex(ValueError, error):
                c = deepcopy(self.c)
                c["contracts"]["bridge"]["address"] = address
                compare(c, self.o)

    def test_predates_deployment(self):
        self.o["block_number"] = 99
        with self.assertRaisesRegex(ValueError, "predates"):
            compare(self.c, self.o)

    def test_wrong_types_and_zero_hash_rejected(self):
        self.o["block_number"] = True
        with self.assertRaisesRegex(ValueError, "invalid integer"):
            compare(self.c, self.o)
        self.o["block_number"] = 101
        self.o["block_hash"] = "0x" + "0"*64
        with self.assertRaisesRegex(ValueError, "observed block hash"):
            compare(self.c, self.o)

    def test_activation_override_rejected(self):
        self.c["enabled"] = True
        with self.assertRaisesRegex(ValueError, "unexpected fields"):
            compare(self.c, self.o)
        self.assertEqual(self.cli("--enable").returncode, 2)

    def test_invalid_duplicate_and_oversized_json_rejected(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d)/"profile.json"
            for value, error in (('{"chain_id":1,"chain_id":2}', "duplicate JSON key"),
                                 (" "*65537, "64 KiB"), ("{", "Expecting")):
                with self.subTest(error=error), self.assertRaisesRegex(ValueError, error):
                    p.write_text(value)
                    load(p)


if __name__ == "__main__":
    unittest.main()
