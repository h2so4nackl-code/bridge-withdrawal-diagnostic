import base64
from copy import deepcopy
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from bridge_bundle import verify_decoders
from bridge_casebook import source_values
from bridge_native import decode_native
from tracker import Invalid

ROOT = Path(__file__).resolve().parents[1]
CASE = ROOT / "examples" / "nackl-compact-evidence.json"
BUNDLE = json.loads(CASE.read_text(encoding="utf-8"))
RAW = base64.b64decode(BUNDLE["case"]["shellnet_observations"][-1]["result"]["boc"])
FIELDS = BUNDLE["case"]["conclusion"]["expected"]


class NativeDecode(unittest.TestCase):
    def altered(self, i, mask=1):
        out = bytearray(RAW)
        out[i] ^= mask
        return bytes(out)

    def test_exact_recorded_fields_and_bit_aligned_metadata(self):
        meta = {}
        self.assertEqual(decode_native(RAW, meta), FIELDS)
        self.assertEqual(meta, {"timestamp": 1797014029, "sender_account":
            "9ad57d04d2192125d0976cc942be04a15e9b14f89bb3e3b5ce380ff88da51668"})

    def test_bad_envelope_type_source_and_destination(self):
        for index, mask in ((13, 0x80), (15, 1), (78, 4), (92, 0x20)):
            with self.subTest(index=index), self.assertRaises(Invalid):
                decode_native(self.altered(index, mask))

    def test_bad_selector_chain_or_destination_bridge(self):
        selector = RAW.index(bytes.fromhex("728804fc"))
        for index in (selector, selector + 35, selector + 56):
            with self.subTest(index=index), self.assertRaises(Invalid):
                decode_native(self.altered(index))

    def test_unsupported_token(self):
        index = RAW.index(bytes.fromhex("728804fc")) + 55
        with self.assertRaisesRegex(Invalid, "unsupported withdrawal token"):
            decode_native(self.altered(index))

    def test_trailing_truncated_or_unsupported_boc(self):
        for raw in (RAW + b"\0", RAW[:-1], self.altered(4, 0x80)):
            with self.subTest(size=len(raw)), self.assertRaises(Invalid):
                decode_native(raw)

    def test_reversed_reference_order(self):
        selector = RAW.index(bytes.fromhex("728804fc"))
        raw = bytearray(RAW)
        a = selector + 76
        raw[a], raw[a + 1] = raw[a + 1], raw[a]
        with self.assertRaisesRegex(Invalid, "in ABI order"):
            decode_native(bytes(raw))

    def test_corrupted_top_up(self):
        with self.assertRaisesRegex(Invalid, "top-up"):
            decode_native(self.altered(-23, 0x10))

    def test_source_stage_rejects_split_tool_arguments(self):
        def fake_shellnet(_url, _tx, _source_only, _evidence, **kw):
            kw["message_bytes"]["boc"] = RAW
            return "withdrawal_candidate_observed"
        with patch("bridge_casebook.shellnet", fake_shellnet):
            with self.assertRaisesRegex(Invalid, "together"):
                source_values("x", None, ROOT, None)

    def test_end_to_end_without_subprocess_or_rpc(self):
        with patch("bridge_decode.run_local", side_effect=AssertionError("external command")), \
             patch("socket.socket.connect", side_effect=AssertionError("network call")):
            verdict = verify_decoders(BUNDLE)
        self.assertEqual(verdict["source_decoder"], "native_python_v0_10_0")
        self.assertFalse(verdict["tvm_cli_cross_check"])
        self.assertFalse(verdict["rpc_authenticity_verified"])

    def test_cli_rejects_changed_path(self):
        bad = deepcopy(BUNDLE)
        bad["history_path"]["layer1_siblings_le"][2] = "42" * 32
        with tempfile.TemporaryDirectory() as work:
            path = Path(work) / "changed.json"
            path.write_text(json.dumps(bad), encoding="utf-8")
            p = subprocess.run([sys.executable, str(ROOT/"bridge.py"), "bundle", "verify", str(path)],
                               capture_output=True, text=True, timeout=15)
        self.assertEqual(p.returncode, 2, p.stdout + p.stderr)
        self.assertEqual(json.loads(p.stdout)["status"], "not_verified")
