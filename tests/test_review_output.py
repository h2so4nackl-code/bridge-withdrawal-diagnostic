import copy
import unittest

from bridge_review_output import compare, render


def sample():
    return {
        "canonical_package_sha256": "pinned-digest",
        "destination": {
            "payout": dict(tx="tx", block_hash="block", height=12, recipient="recipient",
                           token_id=1, amount_raw="500", log_index=1),
            "nullifier": "null", "proof_sha256": "proof",
            "status": "destination_proof_and_credit_verified",
        },
        "historical_verifier_state": {"status": "not_supplied"},
        "shellnet_origin": {"status": "not_supplied"},
    }


class ReviewOutput(unittest.TestCase):
    def test_report_determinism_and_scope(self):
        result = sample()
        first = render(result)
        self.assertEqual(first, render(copy.deepcopy(result)))
        self.assertIn("base units): 500", first)
        self.assertIn("Shellnet origin: not_supplied", first)
        self.assertIn("no independent chain consensus or Shellnet-to-Sepolia proof", first)

    def test_same_payout_can_gain_then_lose_scope(self):
        a = sample()
        b = copy.deepcopy(a)
        b["historical_verifier_state"] = {"status": "wiring_verified_against_payout_header"}
        b["shellnet_origin"] = {"status": "message_hash_and_reported_position_reproduced", "source_message": "a"}
        self.assertEqual(compare(a, b)["evidence_changes"]["shellnet_origin"], "added")
        self.assertEqual(compare(a, b)["status"], "no_regression_observed")
        self.assertEqual(compare(b, a)["evidence_changes"]["historical_verifier_state"], "missing")
        self.assertEqual(compare(b, a)["status"], "needs_review")

    def test_changed_evidence_is_not_silently_accepted(self):
        a = sample()
        b = copy.deepcopy(a)
        b["destination"]["proof_sha256"] = "new-proof"
        self.assertEqual(compare(a, b)["evidence_changes"]["destination"], "changed")
        self.assertFalse(compare(a, b)["independent_source_to_destination_proof"])
        b["destination"]["payout"]["amount_raw"] = "501"
        self.assertRaisesRegex(ValueError, "different payouts", compare, a, b)
