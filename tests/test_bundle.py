from copy import deepcopy
import json
from pathlib import Path
import unittest
from unittest.mock import patch

from bridge_bundle import check_anchor_order, compact_path, replay, sibling_bytes
from test_history import context
from tracker import Invalid

ROOT=Path(__file__).resolve().parents[1]
D=json.loads((ROOT/"examples/nackl-compact-evidence.json").read_text())


class Compact(unittest.TestCase):
    def test_exact_example_reconstructs_both_levels_and_no_raw_history(self):
        r=compact_path(D["history_path"],context())
        self.assertEqual((r["layer1"]["index"],r["layer2"]["index"]),(95,127))
        self.assertNotIn("block_records",D)
        self.assertEqual(r["layer2"]["root_le"],context()["anchor_root"].hex())

    def test_altered_first_level_sibling_is_detected(self):
        d=deepcopy(D["history_path"])
        d["layer1_siblings_le"][2]="51"*32
        with self.assertRaisesRegex(Invalid,"does not reach"):
            compact_path(d,context())

    def test_altered_second_level_sibling_is_detected(self):
        d=deepcopy(D["history_path"])
        d["layer2_siblings_le"][4]="42"*32
        with self.assertRaisesRegex(Invalid,"does not reach"):
            compact_path(d,context())

    def test_altered_envelope_is_detected(self):
        d=deepcopy(D["history_path"])
        d["source_envelope_hash"]="42"*32
        with self.assertRaisesRegex(Invalid,"does not reach"):
            compact_path(d,context())

    def test_short_extra_and_malformed_siblings_fail(self):
        for v in ([],["1"*64]*9,["g"*64]*8):
            with self.assertRaises(Invalid):
                sibling_bytes(v)

    def test_attacker_cannot_choose_leaf_indices(self):
        d=deepcopy(D["history_path"])
        d["forced_position"]=0
        with self.assertRaisesRegex(Invalid,"malformed"):
            compact_path(d,context())

    def test_anchor_must_precede_payout(self):
        a=deepcopy(D["anchor_observation"])
        a["providers"]["publicnode"]["anchor"]["block"]=D["case"]["conclusion"]["payout"]["height"]+1
        with self.assertRaisesRegex(Invalid,"not before"):
            check_anchor_order(D["case"],a)

    def test_replay_does_not_claim_full_zk_or_consensus(self):
        with patch("bridge_bundle.context",return_value=context()):
            r=replay(D,None,None)
        self.assertEqual(r["status"],"compact_bridge_evidence_reproduced")
        self.assertEqual(r["merkle_sibling_count"],16)
        self.assertFalse(r["independent_offline_zk_verification"])
        self.assertFalse(r["independent_chain_consensus_verification"])
