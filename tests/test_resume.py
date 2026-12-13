from contextlib import redirect_stdout
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import bridge_diagnose
from bridge_resume import assert_checkpoint, load_checkpoint, resume_plan
from bridge_support import write_bundle
from tracker import EVM_DEPLOY as LOW, Invalid

END = LOW+111
HASH = "0x" + "1"*64
TS = 1797014029
ROOT = Path(__file__).resolve().parents[1]
SNAPSHOT = ROOT / "examples" / "shellnet-nackl-snapshot.json"
SRC = "3c7514b73110af1e6b7af758978c7d1cfc71f9b0c19de927cc76428d0a26485b"
WANTED = {"recipient": "0x"+"1"*40, "token_id": 1, "amount_raw": "10000000"}
MARK = {"last_scanned_block": END, "block_hash": HASH, "source_event_timestamp": TS}


class Checkpoint(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name) / "prior"
        self.source = {"source_tx": SRC, "boc_sha256": "a"*64}
        self.report = {"status": "matching_payout_not_observed_scan_capped", "scope": "testnet read-only",
                       "shellnet_evidence": "snapshot", "destination_evidence": "rpc", "fixture_mode": False,
                       "source": self.source, "expected_payout_fields": WANTED, "resume_checkpoint": MARK,
                       "checked_range": [LOW, END]}

    def test_correct_checkpoint(self):
        write_bundle(self.folder, self.report)
        self.assertEqual(load_checkpoint(self.folder, self.source, WANTED, TS, False), MARK)

    def test_different_source_rejected(self):
        write_bundle(self.folder, self.report)
        with self.assertRaisesRegex(Invalid, "different source"):
            load_checkpoint(self.folder, self.source | {"boc_sha256": "b"*64}, WANTED, TS, False)

    def test_different_amount_rejected(self):
        write_bundle(self.folder, self.report)
        with self.assertRaisesRegex(Invalid, "different source"):
            load_checkpoint(self.folder, self.source, WANTED | {"amount_raw": "1"}, TS, False)

    def test_fixture_cannot_be_resumed_as_live(self):
        write_bundle(self.folder, self.report | {"destination_evidence": "synthetic_loopback", "fixture_mode": True})
        with self.assertRaisesRegex(Invalid, "evidence mode"):
            load_checkpoint(self.folder, self.source, WANTED, TS, False)

    def test_tampering_is_refused(self):
        write_bundle(self.folder, self.report)
        (self.folder/"evidence.json").write_text("{}")
        with self.assertRaisesRegex(ValueError, "SHA-256 mismatch"):
            load_checkpoint(self.folder, self.source, WANTED, TS, False)

    def test_old_non_resumable_packet(self):
        self.report.pop("resume_checkpoint")
        write_bundle(self.folder, self.report)
        with self.assertRaisesRegex(Invalid, "no resumable"):
            load_checkpoint(self.folder, self.source, WANTED, TS, False)

    def test_bad_checkpoint_height_rejected(self):
        write_bundle(self.folder, self.report | {"checked_range": [LOW, END+1]})
        with self.assertRaisesRegex(Invalid, "does not match checked range"):
            load_checkpoint(self.folder, self.source, WANTED, TS, False)

    def test_successful_case_is_not_restarted(self):
        write_bundle(self.folder, self.report | {"status": "matching_payout_finalized"})
        with self.assertRaisesRegex(Invalid, "did not find"):
            load_checkpoint(self.folder, self.source, WANTED, TS, False)

    def test_advances_without_overlap(self):
        def read(url, tag, fixture):
            return (END+300, TS+400, "0x"+"2"*64) if tag == "latest" else (END, TS, HASH)
        result = resume_plan(None, MARK, 100, False, read)
        self.assertEqual(result["planned_range"], [END+1, END+100])
        self.assertEqual(result["next_unchecked_block"], END+101)

    def test_no_new_blocks(self):
        def read(url, tag, fixture):
            return END, TS, HASH
        result = resume_plan(None, MARK, 100, False, read)
        self.assertIsNone(result["planned_range"])
        self.assertTrue(result["reaches_observed_head"])

    def test_reorg_is_refused(self):
        def read(url, tag, fixture):
            return END, TS, "0x"+"2"*64
        with self.assertRaisesRegex(Invalid, "block hash changed"):
            assert_checkpoint(None, MARK, False, read)
        with self.assertRaisesRegex(Invalid, "block hash changed"):
            resume_plan(None, MARK, 100, False, read)


class CLI(unittest.TestCase):
    def test_resumed_search_checks_prior_block_again_and_finds_payment(self):
        out = io.StringIO()
        def decoder(a,b,c,metadata):
            metadata["timestamp"] = TS
            return WANTED
        coverage = {"planned_range": [END+1, END+40], "reaches_observed_head": True}
        calls = []
        def check(*args):
            calls.append("anchor")
        def payout(*args):
            calls.append("receipt")
            return "matching_payout_finalized"
        with patch("bridge_diagnose.decode_boc", side_effect=decoder), patch("bridge_diagnose.check_chain"), patch("bridge_diagnose.load_checkpoint", return_value=MARK), patch("bridge_diagnose.resume_plan", return_value=coverage), patch("bridge_diagnose.lookup", return_value={"tx":"0x"+"8"*64}) as lookup, patch("bridge_diagnose.assert_head_unchanged"), patch("bridge_diagnose.assert_checkpoint", side_effect=check), patch("bridge_diagnose.get_payout", side_effect=payout), redirect_stdout(out):
            rc = bridge_diagnose.main(["--source-tx", SRC, "--tvm-cli", "tvm-cli", "--bridge-abi", "bridge.abi.json",
                                       "--resume-bundle", "previous", "--shellnet-snapshot", str(SNAPSHOT)])
        x = json.loads(out.getvalue())
        self.assertEqual(rc, 0)
        self.assertEqual(calls, ["anchor","receipt"])
        self.assertEqual(lookup.call_args.args[1], [END+1, END+40])
        self.assertEqual(x["resume"]["state"], "previous_anchor_revalidated")
        self.assertNotIn("resume_checkpoint", x)

    def test_reorg_during_resume_reports_restart_not_failure(self):
        from bridge_resume import CheckpointChanged
        from bridge_support import markdown
        out = io.StringIO()
        def decoder(a,b,c,metadata):
            metadata["timestamp"] = TS
            return WANTED
        coverage = {"planned_range": [END+1, END+40], "reaches_observed_head": True}
        with patch("bridge_diagnose.decode_boc", side_effect=decoder), patch("bridge_diagnose.check_chain"), patch("bridge_diagnose.load_checkpoint", return_value=MARK), patch("bridge_diagnose.resume_plan", return_value=coverage), patch("bridge_diagnose.lookup", return_value=None), patch("bridge_diagnose.assert_head_unchanged"), patch("bridge_diagnose.assert_checkpoint", side_effect=CheckpointChanged("block changed")), redirect_stdout(out):
            rc = bridge_diagnose.main(["--source-tx", SRC, "--tvm-cli", "tvm-cli", "--bridge-abi", "bridge.abi.json",
                                       "--resume-bundle", "previous", "--shellnet-snapshot", str(SNAPSHOT)])
        x = json.loads(out.getvalue())
        self.assertEqual(rc, 2)
        self.assertEqual(x["resume"]["state"], "block_changed_restart_automatic_scan")
        self.assertIn("Start a fresh read-only automatic scan", markdown(x))
        self.assertNotIn("checked_range", x)
