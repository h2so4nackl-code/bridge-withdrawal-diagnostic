import json
from pathlib import Path
import unittest
from unittest.mock import patch

from bridge_keccak import keccak256
from bridge_zk import GET_VERIFIER, VERIFY, WITHDRAW, check_transaction, parse_withdraw, provider_check, verify_historical
from tracker import CHAIN, EVM_BRIDGE, Invalid

ROOT=Path(__file__).resolve().parents[1]
TX=json.loads((ROOT/"examples/nackl-public-transaction.json").read_text())
REAL=json.loads((ROOT/"examples/nackl-public-input-check.json").read_text())


def expected():
    return {k:int(v) for k,v in REAL["public_inputs"].items()} | {
        "receipt_block_hash":TX["blockHash"],"receipt_block_height":int(TX["blockNumber"],16)}


def edit_word(raw,offset,n):
    i=10+offset*64
    return raw[:i]+f"{n:064x}"+raw[i+64:]


class Inputs(unittest.TestCase):
    def test_selectors_and_keccak_known_answer(self):
        self.assertEqual(keccak256(b"").hex(),"c5d2460186f7233c927e7db2dcc703c0e500b653ca82273b7bfad8045d85a470")
        self.assertEqual((WITHDRAW,VERIFY,GET_VERIFIER),("0xc7d38069","0xbcd3e6c9","0x1792b9fe"))

    def test_calldata_guard_refuses_other_selectors_offset_and_padding(self):
        for raw in ("0x00000000"+TX["input"][10:],
                    edit_word(TX["input"],0,12*32),
                    TX["input"]+"00"):
            with self.assertRaises(Invalid):
                parse_withdraw(raw)

    def test_altered_public_input_disagrees_with_embedded_proof_inputs(self):
        with self.assertRaisesRegex(Invalid,"re-exposed"):
            parse_withdraw(edit_word(TX["input"],2,999))

    def test_wrong_source_field_rejected_before_historical_call(self):
        with self.assertRaisesRegex(Invalid,"sender differs"):
            check_transaction(TX,TX["hash"],expected() | {"sender":123})

    def test_wrong_block_identity_rejected(self):
        with self.assertRaisesRegex(Invalid,"identity"):
            check_transaction(TX | {"blockHash":"0x"+"7"*64},TX["hash"],expected())


class Historical(unittest.TestCase):
    def test_read_only_historical_sequence_uses_verifier_and_pins_block(self):
        calls=[]
        verifier="0x"+"b"*40
        tag=TX["blockNumber"]
        def reader(url,m,p):
            calls.append((m,p))
            if m=="eth_chainId": return hex(CHAIN)
            if m=="eth_getBlockByNumber": return {"number":tag,"hash":TX["blockHash"]}
            if m=="eth_getTransactionByHash": return TX
            if m=="eth_getCode": return "0x6100"
            if m=="eth_call":
                self.assertEqual(p[1],tag)
                if p[0]["to"]==EVM_BRIDGE:
                    self.assertEqual(p[0]["data"],GET_VERIFIER)
                    return "0x"+verifier[2:].rjust(64,"0")
                self.assertEqual(p[0]["to"],verifier)
                self.assertEqual(p[0]["data"],VERIFY+TX["input"][10:])
                return "0x"+'0'*63+'1'
            self.fail(f"unexpected method: {m}")
        r=provider_check("fixture",TX["hash"],expected(),read=reader)
        self.assertTrue(r["accepted"])
        self.assertEqual([x[0] for x in calls].count("eth_getBlockByNumber"),2)

    def test_unavailable_provider_is_not_confirmation(self):
        def link(case,origin,program,abi,public_inputs):
            public_inputs.update(expected())
            return {"destination_transaction":TX["hash"]}
        def provider(url,tx,expect):
            if "publicnode" in url:
                raise Invalid("RPC blocked")
            return {"accepted":True}
        with patch("bridge_zk.verify",side_effect=link):
            r=verify_historical(None,None,None,None,call=provider)
        self.assertEqual(r["status"],"historical_verification_inconclusive")
        self.assertFalse(r["transaction_submitted"])

    def test_provider_disagreement_cannot_be_called_accepted(self):
        def link(case,origin,program,abi,public_inputs):
            public_inputs.update(expected())
            return {"destination_transaction":TX["hash"]}
        def provider(url,tx,expect):
            return {"accepted":"publicnode" in url}
        with patch("bridge_zk.verify",side_effect=link):
            r=verify_historical(None,None,None,None,call=provider)
        self.assertEqual(r["status"],"historical_providers_disagree")
