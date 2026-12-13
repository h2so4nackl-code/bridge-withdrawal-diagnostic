import hashlib
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from bridge_decode import DECODER_COMMIT, decode_boc, withdrawal_fields
from tracker import AN_BRIDGE, CHAIN, EVM_BRIDGE, SENTINEL, Invalid
from bridge_support import markdown
import bridge_diagnose
from contextlib import redirect_stdout
import io
import json

ROOT = Path(__file__).resolve().parents[1]
SNAPSHOT = ROOT / "examples" / "shellnet-nackl-snapshot.json"
SRC = "3c7514b73110af1e6b7af758978c7d1cfc71f9b0c19de927cc76428d0a26485b"
ADDR = "c042b3a06645177276002057bc98cdc461b0cff0"
BOC = b"\xb5\xee\x9c\x72fixture"


def decoded():
    return {"Type": "external outbound message", "Header": {"source": AN_BRIDGE, "destination": SENTINEL},
            "BodyCall": {"WithdrawalInitiated": {"dstChainId": hex(CHAIN), "recipient": ADDR,
                         "amount": "10000000", "tokenId": "1", "dstBridge": str(int(EVM_BRIDGE, 16)),
                         "sender": "0:" + "1"*64}}}


class Decoder(unittest.TestCase):
    def test_exact_fields(self):
        self.assertEqual(withdrawal_fields(decoded()), {"recipient": "0x"+ADDR, "amount_raw": "10000000", "token_id": 1})

    def test_unsupported_event_envelopes(self):
        for key, value in [("Type", "external inbound message"),
                           ("Header", {"source": AN_BRIDGE, "destination": "wrong"}),
                           ("BodyCall", {"OtherEvent": {}})]:
            with self.subTest(key=key):
                doc = decoded()
                doc[key] = value
                with self.assertRaises(Invalid):
                    withdrawal_fields(doc)

    def test_reject_wrong_chain_bridge_token_or_recipient(self):
        for key, value in [("dstChainId", "42161"), ("dstBridge", "1"), ("recipient", "00"+ADDR),
                           ("amount", "0"), ("amount", str(2**128)), ("tokenId", "7"), ("sender", "bad")]:
            with self.subTest(key=key):
                doc = decoded()
                doc["BodyCall"]["WithdrawalInitiated"][key] = value
                with self.assertRaises(Invalid):
                    withdrawal_fields(doc)

    def test_uint_accepts_hex_without_rounding(self):
        doc = decoded()
        doc["BodyCall"]["WithdrawalInitiated"]["amount"] = hex(2**100 + 1)
        self.assertEqual(withdrawal_fields(doc)["amount_raw"], str(2**100 + 1))

    def test_wrong_abi_rejected_before_decoder_execution(self):
        with tempfile.TemporaryDirectory() as work:
            abi = Path(work) / "wrong.abi.json"
            abi.write_text("{}")
            with patch("bridge_decode.run_local") as run:
                with self.assertRaisesRegex(Invalid, "ABI SHA-256"):
                    decode_boc(BOC, Path(__file__), abi)
                run.assert_not_called()

    def test_config_version_and_captured_boc(self):
        with tempfile.TemporaryDirectory() as work:
            abi = Path(work) / "abi.json"
            abi.write_bytes(b"fixture ABI")
            calls = []
            def fake(program, args, folder, env):
                calls.append(args[0])
                self.assertEqual(folder, env["HOME"])
                if args == ["version"]:
                    return f"tvm-cli 3.1.0\nCOMMIT_ID: {DECODER_COMMIT}\n".encode()
                self.assertEqual(args[2:5], ["--json", "decode", "msg"])
                self.assertEqual(Path(args[5]).read_bytes(), BOC)
                self.assertEqual(Path(args[7]).read_bytes(), abi.read_bytes())
                return json.dumps(decoded()).encode()
            with patch("bridge_decode.ABI_SHA256", hashlib.sha256(abi.read_bytes()).hexdigest()), patch("bridge_decode.run_local", fake):
                self.assertEqual(decode_boc(BOC, Path(__file__), abi)["recipient"], "0x"+ADDR)
            self.assertEqual(calls, ["version", "--config"])

    def test_unqualified_build_never_decodes(self):
        with tempfile.TemporaryDirectory() as work:
            abi = Path(work) / "abi.json"
            abi.write_bytes(b"fixture ABI")
            with patch("bridge_decode.ABI_SHA256", hashlib.sha256(abi.read_bytes()).hexdigest()), patch("bridge_decode.run_local", return_value=b"tvm-cli 9.0.0") as run:
                with self.assertRaisesRegex(Invalid, "unqualified TVM CLI"):
                    decode_boc(BOC, Path(__file__), abi)
                self.assertEqual(run.call_count, 1)


class SourceMode(unittest.TestCase):
    def test_source_only_never_calls_destination_rpc(self):
        out = io.StringIO()
        with patch("bridge_diagnose.decode_boc", return_value=withdrawal_fields(decoded())) as decoder, patch("bridge_diagnose.rpc") as rpc, patch("bridge_diagnose.check_chain") as check, redirect_stdout(out):
            rc = bridge_diagnose.main(["--source-tx", SRC, "--tvm-cli", "tvm-cli", "--bridge-abi", "bridge.abi.json",
                                       "--source-only", "--shellnet-snapshot", str(SNAPSHOT)])
        self.assertEqual(rc, 0)
        data = json.loads(out.getvalue())
        self.assertEqual(data["source_fields_origin"], "decoded_indexed_boc_with_pinned_abi")
        self.assertEqual(data["status"], "source_details_ready_destination_not_checked")
        self.assertFalse(data["independent_source_to_destination_proof"])
        self.assertIn("Destination not checked", markdown(data))
        raw = decoder.call_args.args[0]
        self.assertEqual(hashlib.sha256(raw).hexdigest(), data["source"]["boc_sha256"])
        rpc.assert_not_called()
        check.assert_not_called()
