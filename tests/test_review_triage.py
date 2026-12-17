import json
import subprocess
import sys
import tempfile
import unittest

from bridge_review_triage import make_queue


class ReviewTriage(unittest.TestCase):
    def test_orders_repairs_keeps_scopes_and_deduplicates(self):
        result = {
            "summary": {"invalid": 2, "incomplete": 3, "valid": 1},
            "required_optional_scopes": ["origin", "state"],
            "items": [
                {"item": 1, "status": "incomplete", "missing_required_scope": ["origin", "state"],
                 "payout": "not-to-share"},
                {"item": 2, "status": "invalid", "reason": "file_missing"},
                {"item": 3, "status": "incomplete", "repeated_from": 1},
                {"item": 4, "status": "valid"},
                {"item": 5, "status": "invalid", "reason": "malformed_package"},
                {"item": 6, "status": "incomplete", "missing_required_scope": ["state"]},
            ],
        }
        queue = make_queue(result)
        self.assertEqual([(x["code"], x["items"]) for x in queue["work"]],
                         [("file_missing", [2]), ("malformed_package", [5]),
                          ("state", [1, 6]), ("origin", [1])])
        self.assertEqual(queue["repeated_inputs"], [{"item": 3, "first_item": 1}])
        self.assertEqual(queue["no_followup_for_selected_scope"], [4])
        self.assertNotIn("not-to-share", repr(queue))
        self.assertFalse(queue["independent_source_to_destination_proof"])

    def test_cli_no_paths_and_default_scope(self):
        with tempfile.TemporaryDirectory() as directory:
            result = subprocess.run([sys.executable, "-B", "bridge.py", "review", "triage",
                                     directory + "/missing-private-name.json"],
                                    capture_output=True, text=True)
        self.assertEqual(result.returncode, 2)
        queue = json.loads(result.stdout)
        self.assertEqual(queue["required_optional_scopes"], ["origin", "state"])
        self.assertEqual(queue["work"][0]["code"], "file_missing")
        self.assertNotIn("private-name", result.stdout)
