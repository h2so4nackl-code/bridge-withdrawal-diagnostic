import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from bridge_support import verify_bundle, write_bundle

TOOL = Path(__file__).resolve().parents[1] / "bridge_support.py"
TX = "0x" + "1"*64


class Bundle(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.bundle = Path(t.name) / "case"
        self.report = {"status": "matching_payout_finalized", "destination_evidence": "rpc",
                       "shellnet_evidence": "snapshot", "checked_at_utc": "2026-12-11T20:01:00+00:00",
                       "payout": {"tx": TX, "canonical": True, "height": 15, "log_index": 1,
                                  "finalized_height_at_check": 16}}

    def test_verified_files_dont_claim_authentication(self):
        write_bundle(self.bundle, self.report)
        p = subprocess.run([sys.executable, str(TOOL), "verify", str(self.bundle)], capture_output=True, text=True)
        self.assertEqual(p.returncode, 0)
        self.assertFalse(json.loads(p.stdout)["authenticity_verified"])
        self.assertIn(f"https://sepolia.arbiscan.io/tx/{TX}", (self.bundle / "support.md").read_text())

    def test_changed_evidence_is_detected(self):
        write_bundle(self.bundle, self.report)
        (self.bundle / "evidence.json").write_text("{}")
        with self.assertRaisesRegex(ValueError, "SHA-256 mismatch"):
            verify_bundle(self.bundle)

    def test_extra_file_is_detected(self):
        write_bundle(self.bundle, self.report)
        (self.bundle / "extra.txt").write_text("extra")
        with self.assertRaisesRegex(ValueError, "unexpected or missing"):
            verify_bundle(self.bundle)

    def test_duplicate_manifest_key_is_rejected(self):
        write_bundle(self.bundle, self.report)
        canary = self.bundle / "sha256.json"
        canary.write_text(canary.read_text().replace('"algorithm":', '"algorithm": "SHA-256", "algorithm":'))
        with self.assertRaisesRegex(ValueError, "duplicate manifest key"):
            verify_bundle(self.bundle)

    def test_do_not_mount_manifest_paths(self):
        write_bundle(self.bundle, self.report)
        path = self.bundle / "sha256.json"
        manifest = json.loads(path.read_text())
        manifest["files"]["../../secret"] = manifest["files"].pop("support.md")
        path.write_text(json.dumps(manifest))
        with self.assertRaisesRegex(ValueError, "malformed manifest"):
            verify_bundle(self.bundle)
