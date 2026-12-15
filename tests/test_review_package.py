import copy
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import bridge_review as review


class ReviewPackage(unittest.TestCase):
    def setUp(self):
        self.roles = {"destination": {"fixture": 1}, "runtime": {"fixture": 2}}
        self.payout = {"payout": {"tx": "tx", "block_hash": "block"}, "nullifier": "n"}

    def test_roundtrip_reports_missing_separate_evidence(self):
        with patch.object(review.destination, "verify", return_value=self.payout) as verifier:
            package = review.build(self.roles)
            verdict = review.replay(package, "independent-pin", review.digest(package))
        verifier.assert_called_once_with(self.roles["destination"], self.roles["runtime"], "independent-pin")
        self.assertTrue(verdict["supplied_package_digest_matched"])
        self.assertEqual(verdict["historical_verifier_state"]["status"], "not_supplied")
        self.assertEqual(verdict["shellnet_origin"]["status"], "not_supplied")
        self.assertFalse(verdict["independent_source_to_destination_proof"])

    def test_manifest_and_external_digest_checks_precede_replay(self):
        package = review.build(self.roles)
        altered = copy.deepcopy(package)
        altered["evidence"]["destination"]["fixture"] = 10
        with patch.object(review.destination, "verify") as verifier:
            with self.assertRaisesRegex(ValueError, "checksum"):
                review.replay(altered)
            with self.assertRaisesRegex(ValueError, "differs from supplied SHA-256"):
                review.replay(review.build(altered["evidence"]), expected_package=review.digest(package))
            verifier.assert_not_called()

    def test_exact_payout_header_is_used_to_verify_state(self):
        self.roles["state"] = {"fixture": 3}
        state = {"block_hash": "block", "block_height": 5}
        with patch.object(review.destination, "verify", return_value=self.payout):
            with patch.object(review.historical, "verify_state", return_value=state) as verifier:
                verdict = review.replay(review.build(self.roles))
                verifier.assert_called_once_with(self.roles["runtime"], self.roles["state"], "block")
        self.assertTrue(verdict["historical_verifier_state"]["same_payout_block"])
        self.assertFalse(verdict["independent_chain_consensus_verification"])

    def test_origin_half_or_foreign_payout_rejected(self):
        self.roles["origin_case"] = {"conclusion": {"payout": {"tx": "other"}}}
        with self.assertRaisesRegex(ValueError, "requires both"):
            review.build(self.roles)
        self.roles["origin_observation"] = {"schema": review.origin.SCHEMA, "block_observation": {}, "verdict": {}}
        with patch.object(review.destination, "verify", return_value=self.payout):
            with self.assertRaisesRegex(ValueError, "different destination"):
                review.replay(review.build(self.roles))

    def test_origin_replay_is_reported_as_observation_not_proof(self):
        case = {"conclusion": {"payout": {"tx": "tx", "block_hash": "block",
                                        "nullifier_observed_on_destination": "n"}}}
        recorded = {"status": "message_hash_and_reported_position_reproduced",
                    "source": {"withdrawal_message": "message-id"}}
        self.roles["origin_case"] = case
        self.roles["origin_observation"] = {"schema": review.origin.SCHEMA,
                                            "block_observation": {}, "verdict": recorded}
        with patch.object(review.destination, "verify", return_value=self.payout):
            with patch.object(review.origin, "origin_from_case", return_value={"source_id": "id"}):
                with patch.object(review.origin, "locate", return_value=recorded):
                    conclusion = review.replay(review.build(self.roles))
        self.assertEqual(conclusion["shellnet_origin"]["source_message"], "message-id")
        self.assertFalse(conclusion["independent_source_to_destination_proof"])

    def test_noncanonical_input_and_cli_bad_package(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "duplicate.json"
            path.write_text('{"x": 1, "x": 2}', encoding="utf-8")
            self.assertRaisesRegex(ValueError, "duplicate JSON key", review.read, path)
            out = subprocess.run([sys.executable, "bridge.py", "review", "verify", str(path)],
                                 capture_output=True, text=True)
        self.assertEqual(out.returncode, 2)
        self.assertIn("duplicate JSON key", out.stdout)
