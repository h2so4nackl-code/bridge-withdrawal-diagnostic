from copy import deepcopy
import unittest
from unittest.mock import patch

from bridge_corroborate import PROVIDERS, SCHEMA, compare, replay_comparison
from test_audit import capture_doc
from tracker import Invalid


def sample():
    return capture_doc()["diagnosis"]


def comparison_document():
    a=capture_doc()
    sources=[]
    for provider,endpoint in PROVIDERS.items():
        sources.append({"provider":provider,"endpoint":endpoint,"rpc_observations":deepcopy(a["rpc_observations"]),
                        "completed_at_utc":a["observed_at_utc"],"diagnosis":deepcopy(a["diagnosis"])})
    return {"schema":SCHEMA,"tx":a["tx"],"sources":sources,
            "comparison":compare(sources[0]["diagnosis"],sources[1]["diagnosis"])}


class Compare(unittest.TestCase):
    def test_equal_finalized_credit(self):
        self.assertEqual(compare(sample(),sample())["status"],"both_confirm_finalized_credit")

    def test_both_finalize_even_if_finalized_head_heights_differ(self):
        a,b=sample(),sample()
        b["receipt_block"]["finalized_height_at_check"]+=1
        b["receipt_block"]["finalized_block_hash_at_check"]="0x"+"8"*64
        self.assertEqual(compare(a,b)["status"],"both_confirm_finalized_credit")

    def test_same_finalized_height_different_hash_is_a_disagreement(self):
        a,b=sample(),sample()
        b["receipt_block"]["finalized_block_hash_at_check"]="0x"+"8"*64
        self.assertEqual(compare(a,b)["status"],"providers_disagree")

    def test_unequal_credit_is_not_corroborated(self):
        a,b=sample(),sample()
        b["payouts"][0]["token_credit"]={"status":"not_observed"}
        self.assertEqual(compare(a,b)["status"],"providers_disagree")

    def test_both_miss_credit_no_credit_confirmation(self):
        a,b=sample(),sample()
        for d in (a,b):
            d["payouts"][0]["token_credit"]={"status":"not_observed"}
        self.assertEqual(compare(a,b)["status"],"both_finalize_bridge_event_credit_unconfirmed")

    def test_one_missing_receipt_is_not_both_missing(self):
        self.assertEqual(compare(sample(),{"status":"receipt_not_observed"})["status"],"providers_disagree")
        both=compare({"status":"receipt_not_observed"},{"status":"receipt_not_observed"})
        self.assertEqual(both["status"],"both_receipts_not_observed")

    def test_one_unavailable_is_not_conflict_or_agreement(self):
        self.assertEqual(compare(sample(),{"status":"inconclusive"})["status"],"only_one_usable_observation")

    def test_finality_lag_between_providers(self):
        a,b=sample(),sample()
        b["receipt_block"].update(finalized=False,finalized_height_at_check=1,finalized_block_hash_at_check="0x"+"5"*64)
        b["status"]="destination_events_not_yet_finalized"
        self.assertEqual(compare(a,b)["status"],"same_receipt_finality_not_confirmed_by_both")

    def test_canonicality_disagreement(self):
        a,b=sample(),sample()
        b["receipt_block"]["canonical"]=False
        b["status"]="payout_not_canonical_at_rpc"
        self.assertEqual(compare(a,b)["status"],"providers_disagree")

    def test_replay_does_not_make_rpc_calls(self):
        x=comparison_document()
        with patch("bridge_destination.rpc") as live:
            out=replay_comparison(x)
        live.assert_not_called()
        self.assertEqual(out["status"],"both_confirm_finalized_credit")
        self.assertFalse(out["independent_chain_proof_verified"])

    def test_provider_relabel_rejected(self):
        x=comparison_document()
        x["sources"][1]["endpoint"]=x["sources"][0]["endpoint"]
        with self.assertRaisesRegex(Invalid,"provider or endpoint mismatch"):
            replay_comparison(x)

    def test_edited_offline_verdict_rejected(self):
        x=comparison_document()
        x["comparison"]["status"]="both_report_no_bridge_event"
        with self.assertRaisesRegex(Invalid,"comparison differs"):
            replay_comparison(x)
