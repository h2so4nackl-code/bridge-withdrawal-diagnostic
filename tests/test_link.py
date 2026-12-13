from copy import deepcopy
import json
from pathlib import Path
import unittest
from unittest.mock import patch

from bridge_link import derive_nullifier, rebuild_event_root, verify
from bridge_origin import locate, origin_from_case
from bridge_poseidon import FR, dense_root, hash_bytes, hash_fields
from tracker import Invalid

ROOT=Path(__file__).resolve().parents[1]
CASE=json.loads((ROOT/"examples/full-nackl-case.json").read_text())
ORIGIN=json.loads((ROOT/"examples/nackl-source-origin.json").read_text())
SENDER="9ad57d04d2192125d0976cc942be04a15e9b14f89bb3e3b5ce380ff88da51668"
EXPECTED="0x02a62115ff267b10e7ae7331a7ac313e51d5b457b19cad7efd9a649bffeccaac"


class Poseidon(unittest.TestCase):
    def test_upstream_node_known_answer(self):
        self.assertEqual(hash_bytes(bytes([255])*32).hex(),
                         "1190b5cbc3283be62660ed9f1a1551b6034104c664a55cc99cc5d17d0063da12")

    def test_dense_tree_padding_order(self):
        a,b,c=(bytes([x])*32 for x in (1,2,3))
        self.assertEqual(dense_root([a,b,c]),hash_bytes(hash_bytes(a+b)+hash_bytes(c+bytes(32))))
        self.assertNotEqual(dense_root([a,b,c]),dense_root([b,a,c]))

    def test_bounds_fail_closed(self):
        with self.assertRaises(Invalid):
            hash_fields([FR])
        with self.assertRaises(Invalid):
            dense_root([b"_"*32]*257)

    def test_nackl_source_event_root_and_nullifier(self):
        self.assertEqual(rebuild_event_root(ORIGIN["block_observation"]),
                         "6f7e1caec33d7a39ce0c8ff96ff65d0c9342dc2740bd68aecb651939ff6b6a2a")
        v=CASE["conclusion"]
        p=v["expected"]
        params=[v["source"]["block_hash"],p["token_id"],int(p["amount_raw"]),p["recipient"],SENDER,0]
        self.assertEqual(derive_nullifier(*params),EXPECTED)
        for i,val in [(2,10000001),(4,"a"*64),(5,1)]:
            copy=list(params)
            copy[i]=val
            self.assertNotEqual(derive_nullifier(*copy),EXPECTED)


class Link(unittest.TestCase):
    def stub(self, case, program, abi, decoded_meta):
        decoded_meta["sender_account"]=SENDER
        return case["conclusion"]

    def test_complete_recalculation_with_fixture_decoder(self):
        with patch("bridge_link.replay",side_effect=self.stub):
            r=verify(CASE,ORIGIN,None,None)
        self.assertEqual(r["recomputed_nullifier"],EXPECTED)
        self.assertTrue(r["matches_reported_event_tree_root"])
        self.assertFalse(r["full_proof_verified_independently"])
        self.assertFalse(r["rpc_authenticity_verified"])

    def test_matching_edit_to_report_and_root_still_fails_hash_check(self):
        orig=deepcopy(ORIGIN)
        orig["block_observation"]["tracked_ext_out_messages_root"]="00"*32
        orig["verdict"]=locate(origin_from_case(CASE),orig["block_observation"])
        with self.assertRaisesRegex(Invalid,"recomputed Poseidon"):
            verify(CASE,orig,None,None)

    def test_receipt_nullifier_mutation_does_not_turn_into_confirmation(self):
        case=deepcopy(CASE)
        case["conclusion"]["payout"]["nullifier_observed_on_destination"]="0x"+"7"*64
        with patch("bridge_link.replay",side_effect=self.stub), self.assertRaisesRegex(Invalid,"derived nullifier differs"):
            verify(case,ORIGIN,None,None)
