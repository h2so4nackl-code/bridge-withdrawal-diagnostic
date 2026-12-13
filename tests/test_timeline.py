from copy import deepcopy
import json
from pathlib import Path
import subprocess
import sys
import unittest
from unittest.mock import patch

from bridge_evm_inclusion import load
from bridge_timeline import check_timeline, digest, unpack
from tracker import Invalid

ROOT=Path(__file__).resolve().parents[1]
CAPSULE=ROOT/"examples/nackl-timeline.json"
B,A,P=unpack(load(CAPSULE))

class Timeline(unittest.TestCase):
    def test_exact_recorded_case_fully_offline(self):
        with patch("socket.socket.connect",side_effect=AssertionError("network")), \
             patch("bridge_decode.run_local",side_effect=AssertionError("external CLI")):
            v=check_timeline(B,A,P)
        self.assertEqual(v["seconds_from_anchor_to_payout"],2160)
        self.assertEqual(v["anchor"]["block_height"],336931270)
        self.assertEqual(v["payout"]["amount_raw"],"10000000")
        self.assertFalse(v["chain_consensus_verified"])
        self.assertFalse(v["continuous_header_chain_verified"])
        self.assertFalse(v["full_zk_verified"])
        self.assertEqual(digest(v),"accbe599c75ee244c03983fbb2dc25e4173b5918b986edc7dd4ee04dc9aa9e98")
        self.assertEqual(digest(v),digest(dict(reversed(list(v.items())))))

    def test_anchor_log_tampering(self):
        a=deepcopy(A)
        a["receipts"][1]["logs"][1]["data"]="0x"+"01"*64
        with self.assertRaisesRegex(Invalid,"receipts trie"):
            check_timeline(B,a,P)

    def test_swapped_blocks_rejected(self):
        with self.assertRaisesRegex(Invalid,"reconstructed header"):
            check_timeline(B,P,A)

    def test_missing_raw_anchor(self):
        with self.assertRaisesRegex(Invalid,"anchor raw"):
            check_timeline(B,A | {"raw_transactions":None},P)

    def test_missing_raw_payout(self):
        with self.assertRaisesRegex(Invalid,"payout raw"):
            check_timeline(B,A,P | {"raw_transactions":None})

    def test_checkpoint_pair(self):
        with self.assertRaisesRegex(Invalid,"both independently trusted"):
            check_timeline(B,A,P,A["block"]["hash"])
        with self.assertRaisesRegex(Invalid,"checkpoint"):
            check_timeline(B,A,P,A["block"]["hash"],"0x"+"01"*32)
        v=check_timeline(B,A,P,A["block"]["hash"],P["block"]["hash"])
        self.assertTrue(v["both_caller_checkpoints_matched"])
        self.assertFalse(v["chain_consensus_verified"])

    def test_cli_two_formats_match_byte_for_byte(self):
        prefix=[sys.executable,str(ROOT/"bridge.py"),"timeline"]
        caps=subprocess.check_output([*prefix,str(CAPSULE)],timeout=15)
        legacy=subprocess.check_output([*prefix,*[str(ROOT/"examples"/x) for x in
          ("nackl-compact-evidence.json","nackl-sepolia-anchor-inclusion.json","nackl-sepolia-inclusion.json")]],timeout=15)
        self.assertEqual(caps,legacy)
        self.assertEqual(json.loads(caps)["status"],"anchor_and_payout_commitments_verified")

    def test_unknown_capsule_field_rejected(self):
        with self.assertRaisesRegex(Invalid,"unsupported timeline capsule"):
            unpack(load(CAPSULE) | {"extra": True})
