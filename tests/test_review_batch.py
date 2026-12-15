import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

import bridge_review_batch as reviewing


def outcome(state="not_supplied", origin="not_supplied"):
    return {"destination": {"payout": {"tx": "payout"}, "status": "destination_proof_and_credit_verified"},
            "historical_verifier_state": {"status": state}, "shellnet_origin": {"status": origin}}


class ReviewBatch(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)

    def write(self, name, contents):
        path = self.root / name
        path.write_text(contents, encoding="utf-8")
        return path

    def test_batch_continues_and_deduplicates_content(self):
        first = self.write("private-name.json", '{"id": 1}')
        second = self.write("renamed.json", '{ "id" : 1 }')
        third = self.write("full.json", '{"id": 2}')
        with patch.object(reviewing, "replay", side_effect=[outcome(), outcome("state", "origin")]) as run:
            results = reviewing.batch([first, self.root / "missing", third, second], ["state"])
        self.assertEqual(run.call_count, 2)
        self.assertEqual(results["summary"], {"valid": 1, "incomplete": 2, "invalid": 1})
        self.assertEqual(results["items"][3]["repeated_from"], 1)
        self.assertEqual(results["items"][0]["missing_required_scope"], ["state"])
        self.assertNotIn("private-name", repr(results))

    def test_failure_messages_do_not_leak_input(self):
        bad = self.write("test.json", '{"x": "a secret"}')
        broken = self.write("broken.json", '{"a": 1, "a": 2}')
        with patch.object(reviewing, "replay", side_effect=ValueError("a secret")):
            results = reviewing.batch([bad, broken, bad])
        self.assertEqual([x["reason"] for x in results["items"]],
                         ["replay_failed", "malformed_package", "replay_failed"])
        self.assertNotIn("a secret", repr(results))

    def test_input_budget_and_nonregular_rejected(self):
        path = self.write("small.json", '{"a": 1}')
        with patch.object(reviewing, "BATCH_LIMIT", 7):
            results = reviewing.batch([path, self.root])
        self.assertEqual(results["items"][0]["reason"], "input_limit_exceeded")
        self.assertEqual(results["items"][1]["reason"], "file_unreadable")
        with self.assertRaises(ValueError):
            reviewing.batch([path] * 17)

    def test_cli_writes_same_json_and_never_overwrites(self):
        out = self.root / "out.json"
        args = [sys.executable, "-B", "bridge.py", "review", "batch",
                str(self.root / "missing"), "--output", str(out)]
        run = subprocess.run(args, capture_output=True, text=True)
        self.assertEqual(run.returncode, 2)
        self.assertEqual(out.read_text(), run.stdout)
        self.assertEqual(json.loads(run.stdout)["items"][0]["reason"], "file_missing")
        again = subprocess.run(args, capture_output=True, text=True)
        self.assertEqual(json.loads(again.stdout)["status"], "not_written")
        self.assertEqual(out.read_text(), run.stdout)
