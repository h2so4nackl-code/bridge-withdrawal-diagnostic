import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from bridge_review_html import render


class ReviewHTML(unittest.TestCase):
    def test_deterministic_escaped_and_separate_columns(self):
        value = '<script>alert("bad")</script>'
        result = {"summary": {"valid": 1, "invalid": 0, "incomplete": 0},
                  "required_optional_scopes": ["origin"], "items": [
                      {"item": 1, "status": "valid", "payout": value, "repeated_from": 2,
                       "scope": {"destination": "proof", "state": "not_supplied", "origin": "reported"},
                       "raw_evidence": "secret", "path": "/private/test/file"},
                  ]}
        report = render(result)
        self.assertEqual(report, render(result))
        self.assertNotIn("<script>", report)
        self.assertIn("&lt;script&gt;alert(&quot;bad&quot;)&lt;/script&gt;", report)
        for text in ("Sepolia ZK and credit", "Historical verifier state", "Shellnet origin observation",
                     "not_supplied", "Repeat of item 2", "No transaction submitted"):
            self.assertIn(text, report)
        self.assertNotIn("secret", report)
        self.assertNotIn("/private/test/file", report)

    def test_cli_batch_html_has_no_absolute_path_and_preserves_signal(self):
        env = os.environ | {"PYTHONIOENCODING": "utf-8"}
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp)
            out = path / "report.html"
            run = subprocess.run([sys.executable, "-B", "bridge.py", "review", "batch",
                                  str(path / "missing.json"), "--format", "html", "--output", str(out)],
                                 capture_output=True, text=True, env=env)
            self.assertEqual(run.returncode, 2)
            self.assertEqual(out.read_text(encoding="utf-8"), run.stdout)
            self.assertIn("file_missing", run.stdout)
            self.assertNotIn(temp, run.stdout)
