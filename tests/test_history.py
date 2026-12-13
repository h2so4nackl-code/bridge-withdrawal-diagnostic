from copy import deepcopy
import json
from pathlib import Path
import unittest

from bridge_history import compute, layout, requested, opening, fold_opening
from tracker import Invalid

ROOT=Path(__file__).resolve().parents[1]
H=json.loads((ROOT/"examples/nackl-history-path.json").read_text())
A=json.loads((ROOT/"examples/nackl-anchor-live.json").read_text())
O=json.loads((ROOT/"examples/nackl-source-origin.json").read_text())


def context():
    src=O["verdict"]
    anc=A["shellnet_anchor"]
    return dict(event_height=src["block"]["height"],source_id=src["source"]["block_hash"],
                event_root=src["block"]["reported_event_root"],thread=src["block"]["thread_id"],
                anchor_height=anc["source_height"],anchor_id=anc["source_anchor_block"],
                anchor_root=bytes.fromhex(anc["root_little_endian"]))


class History(unittest.TestCase):
    def test_exact_published_case_reconstructs_both_paths(self):
        r=compute(H["block_records"],**context())
        self.assertEqual(r,H["summary"])
        self.assertEqual((r["layer1"]["index"],r["layer2"]["index"]),(95,127))
        self.assertEqual(len(r["layer1"]["siblings_le"]),8)
        self.assertEqual(len(r["layer2"]["siblings_le"]),8)
        self.assertFalse(r["independent_offline_zk_verification"])

    def test_offsets_and_expected_record_set(self):
        l1,l2=layout(2047709)
        self.assertEqual((l1["height"],l2["height"]),(2047744,2048000))
        self.assertEqual(len(requested(l1,l2)),256)
        self.assertEqual(layout(128)[0]["height"],256)

    def test_altered_envelope_breaks_first_layer(self):
        records=deepcopy(H["block_records"])
        records["2047709"]["envelope_hash"]="42"*32
        with self.assertRaisesRegex(Invalid,"Layer 1 root"):
            compute(records,**context())

    def test_altered_intermediate_history_root_breaks_second_layer(self):
        records=deepcopy(H["block_records"])
        [x]=records["2048000"]["history_proofs"][:1]
        self.assertEqual(x["layer"],1)
        x["root_hash"]="43"*32
        with self.assertRaisesRegex(Invalid,"Layer 2 root"):
            compute(records,**context())

    def test_missing_block_and_wrong_thread_rejected(self):
        records=deepcopy(H["block_records"])
        records.pop("2047709")
        with self.assertRaisesRegex(Invalid,"metadata is missing"):
            compute(records,**context())
        records=deepcopy(H["block_records"])
        records["2047709"]["thread_id"]="1"*68
        with self.assertRaisesRegex(Invalid,"thread mismatch"):
            compute(records,**context())

    def test_different_anchor_boundary_is_not_silently_substituted(self):
        with self.assertRaisesRegex(Invalid,"direct next Layer 2"):
            compute(H["block_records"],**(context()|{"anchor_height":2064384}))

    def test_ordered_merkle_opening(self):
        leaves=[bytes([i])*32 for i in range(1,6)]
        root,sibs=opening(leaves,3)
        self.assertEqual(fold_opening(leaves[3],3,sibs),root)
        self.assertNotEqual(fold_opening(leaves[3],2,sibs),root)
