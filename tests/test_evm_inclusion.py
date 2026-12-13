from copy import deepcopy
import json
from pathlib import Path
import unittest

from bridge_evm_inclusion import bind_payout_input, check, load, packed, rawhex, rlp, root
from tracker import Invalid

ROOT = Path(__file__).resolve().parents[1]
BUNDLE = load(ROOT/"examples/nackl-compact-evidence.json")
EVIDENCE = load(ROOT/"examples/nackl-sepolia-inclusion.json")


class Inclusion(unittest.TestCase):
    def assert_rejected(self, change, reason):
        evidence=deepcopy(EVIDENCE)
        change(evidence)
        with self.assertRaisesRegex(Invalid, reason):
            check(BUNDLE,evidence)

    def test_exact_recorded_sepolia_header_transaction_and_receipt(self):
        r=check(BUNDLE,EVIDENCE,EVIDENCE["block"]["hash"])
        self.assertEqual((r["block_height"],r["receipt_count"],r["receipt_index"]),(336938079,2,1))
        self.assertTrue(r["transaction_hash_committed"])
        self.assertTrue(r["payout_calldata_committed"])
        self.assertTrue(r["caller_checkpoint_matched"])
        self.assertFalse(r["independent_chain_consensus_verification"])
        self.assertFalse(r["independent_offline_zk_verification"])

    def test_missing_transactions_does_not_claim_binding(self):
        r=check(BUNDLE,EVIDENCE | {"raw_transactions": None})
        self.assertFalse(r["transaction_hash_committed"])
        self.assertFalse(r["payout_calldata_committed"])
        self.assertFalse(r["caller_checkpoint_matched"])

    def test_modified_header(self):
        self.assert_rejected(lambda x:x["block"].update(receiptsRoot="0x"+"10"*32),"reconstructed header")

    def test_wrong_trusted_checkpoint(self):
        with self.assertRaisesRegex(Invalid,"caller's checkpoint"):
            check(BUNDLE,EVIDENCE,"0x"+"11"*32)

    def test_type_byte_is_committed(self):
        self.assert_rejected(lambda x:x["receipts"][0].update(type="0x2"),"receipts trie")

    def test_payout_amount_byte_is_committed(self):
        self.assert_rejected(lambda x:x["receipts"][1]["logs"][0].update(data="0x"+"11"*32),"receipts trie")

    def test_log_position_is_derived_not_trusted(self):
        self.assert_rejected(lambda x:x["receipts"][1]["logs"][1].update(logIndex="0x3"),"derived position")

    def test_order_and_completeness(self):
        self.assert_rejected(lambda x:x["receipts"].reverse(),"not in block order")
        self.assert_rejected(lambda x:x["receipts"].pop(),"listing and receipts disagree")

    def test_raw_transaction_cannot_be_substituted(self):
        self.assert_rejected(lambda x:x["raw_transactions"].reverse(),"transaction trie mismatch")

    def test_transaction_calldata_read_directly(self):
        tx=rawhex(EVIDENCE["raw_transactions"][1],"raw")
        with self.assertRaisesRegex(Invalid,"calldata"):
            bind_payout_input(tx,BUNDLE["transaction"] | {"to":"0x"+"11"*20})
        with self.assertRaisesRegex(Invalid,"RLP"):
            bind_payout_input(tx[:-1],BUNDLE["transaction"])

    def test_unsupported_header_fails_closed(self):
        self.assert_rejected(lambda x:x["block"].update(excessBlobGas="0x0"),"unsupported Sepolia Nitro")

    def test_ethereum_encoding_vectors(self):
        self.assertEqual(rlp([b"cat",b"dog"]).hex(),"c88363617483646f67")
        self.assertEqual(rlp(b"\0").hex(),"00")
        self.assertEqual(rlp(b"").hex(),"80")
        self.assertEqual(packed((1,2,3,4,5),False).hex(),"112345")
        self.assertEqual(packed((0,15,1,12,11,8),True).hex(),"200f1cb8")
        self.assertNotEqual(root([b"x",b"y"]),root([b"y",b"x"]))
