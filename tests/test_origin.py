import base64
from copy import deepcopy
import hashlib
import json
from pathlib import Path
import unittest

from bridge_cell import crc32c, representation_hash
from bridge_origin import locate, origin_from_case, ROOT_ROUTE, route_bytes
from tracker import Invalid

ROOT=Path(__file__).resolve().parents[1]
CASE=json.loads((ROOT/"examples/full-nackl-case.json").read_text())
EXACT="08f2dc99e0d7f3bc6ee19851a8d48513a0262320f09b9689761bd6054d439a76"


class CellHash(unittest.TestCase):
    def test_exact_on_chain_event_representation_hash(self):
        raw=base64.b64decode(CASE["shellnet_observations"][3]["result"]["boc"],validate=True)
        self.assertEqual(representation_hash(raw),EXACT)
        self.assertNotEqual(hashlib.sha256(raw).hexdigest(),EXACT)

    def test_known_empty_cell_and_crc32c(self):
        raw=bytes.fromhex("b5ee9c72010101010002000000")
        expected=hashlib.sha256(b"\0\0").hexdigest()
        self.assertEqual(representation_hash(raw),expected)
        self.assertEqual(crc32c(b"123456789"),0xe3069283)
        crc=raw[:4]+bytes([raw[4]|0x40])+raw[5:]
        good=crc+crc32c(crc).to_bytes(4,"little")
        self.assertEqual(representation_hash(good),expected)
        with self.assertRaisesRegex(Invalid,"CRC32C"):
            representation_hash(good[:-1]+bytes([good[-1]^1]))

    def test_incomplete_or_exotic_cell_refused(self):
        raw=bytes.fromhex("b5ee9c72010101010002000000")
        with self.assertRaises(Invalid):
            representation_hash(raw[:-1])
        with self.assertRaisesRegex(Invalid,"ordinary"):
            representation_hash(raw[:-2]+bytes([8,0]))

    def test_altered_message_boc_no_longer_matches_case_identity(self):
        d=deepcopy(CASE)
        event=d["shellnet_observations"][3]["result"]
        raw=bytearray(base64.b64decode(event["boc"]))
        raw[16]^=1
        event["boc"]=base64.b64encode(raw).decode()
        with self.assertRaisesRegex(Invalid,"root does not match"):
            origin_from_case(d)


class Position(unittest.TestCase):
    def setUp(self):
        self.p=origin_from_case(CASE)
        h=self.p["block_hash"]
        self.b={"id":h,"block_id":h,"height":2047709,"thread_id":"0"*68,
                "tracked_ext_out_messages_root":"a"*64,
                "tracked_ext_out_message_hashes":[{"routing":"".join(ROOT_ROUTE),"message_hashes":[EXACT]}]}

    def test_position_follows_official_route_order_not_response_order(self):
        self.b["tracked_ext_out_message_hashes"].append({"routing":"0"*128,"message_hashes":["b"*64,"c"*64]})
        o=locate(self.p,self.b)
        self.assertEqual(o["block"]["reported_events_position"],2)
        self.assertFalse(o["block_inclusion_proof_verified"])

    def test_duplicate_target_refused(self):
        self.b["tracked_ext_out_message_hashes"][0]["message_hashes"].append(EXACT)
        with self.assertRaisesRegex(Invalid,"ambiguous"):
            locate(self.p,self.b)

    def test_matching_hash_under_other_route_refused(self):
        self.b["tracked_ext_out_message_hashes"][0]["routing"]="0"*128
        with self.assertRaisesRegex(Invalid,"another route"):
            locate(self.p,self.b)

    def test_wrong_block_refused(self):
        self.b["block_id"]="e"*64
        with self.assertRaisesRegex(Invalid,"does not match"):
            locate(self.p,self.b)

    def test_equivalent_route_encodings_match(self):
        self.assertEqual(route_bytes("".join(ROOT_ROUTE)),route_bytes("::".join(ROOT_ROUTE)))
        self.assertEqual(route_bytes("::"+"b"*64),("b"*64,"b"*64))
