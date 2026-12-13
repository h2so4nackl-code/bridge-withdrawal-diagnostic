from contextlib import redirect_stdout
import io
import json
from pathlib import Path
import unittest
from unittest.mock import patch

import bridge_diagnose
from bridge_scan import CLOCK_MARGIN, block_at, plan, assert_head_unchanged
from bridge_support import markdown
from tracker import EVM_DEPLOY as LOW, Invalid

HIGH = LOW + 32_000
T0 = 1_790_000_000
ROOT = Path(__file__).resolve().parents[1]
SNAPSHOT = ROOT / "examples" / "shellnet-nackl-snapshot.json"
SRC = "3c7514b73110af1e6b7af758978c7d1cfc71f9b0c19de927cc76428d0a26485b"


class Planning(unittest.TestCase):
    def setUp(self):
        self.calls = []
        self.end_hash = "0x" + "1"*64
        self.bias = {}

    def fake(self, url, method, params, fixture):
        self.assertEqual(method, "eth_getBlockByNumber")
        self.assertIs(params[1], False)
        param = params[0]
        n = HIGH if param == "latest" else int(param, 16)
        self.calls.append(n)
        self.assertLessEqual(LOW, n)
        self.assertLessEqual(n, HIGH)
        return {"number": hex(n), "timestamp": hex(T0 + (n-LOW)//4 + self.bias.get(n, 0)),
                "hash": self.end_hash if n == HIGH else "0x" + "2"*64}

    def plan_at(self, n, limit=20000):
        return plan(None, T0 + (n-LOW)//4 + CLOCK_MARGIN, limit, True, self.fake)

    def test_equal_block_timestamps_return_first_not_last(self):
        x = self.plan_at(LOW + 103)
        self.assertEqual(x["planned_range"], [LOW + 100, LOW + 20099])
        self.assertFalse(x["reaches_observed_head"])
        self.assertEqual(x["next_unchecked_block"], LOW+20100)
        self.assertLess(len(self.calls), 32)

    def test_head_limits_the_range(self):
        x = self.plan_at(HIGH - 100)
        self.assertEqual(x["planned_range"], [HIGH - 100, HIGH])
        self.assertTrue(x["reaches_observed_head"])
        self.assertIsNone(x["next_unchecked_block"])

    def test_deployment_limits_the_start(self):
        x = plan(None, T0, 1, True, self.fake)
        self.assertEqual(x["planned_range"], [LOW, LOW])
        self.assertEqual(x["next_unchecked_block"], LOW+1)

    def test_future_source_is_not_empty_range(self):
        with self.assertRaisesRegex(Invalid, "ahead"):
            self.plan_at(HIGH + 4)

    def test_inconsistent_time_response_is_refused(self):
        self.bias[(LOW+HIGH)//2] = 100000
        with self.assertRaisesRegex(Invalid, "inconsistent"):
            self.plan_at(LOW + 100)

    def test_changed_observed_head_is_refused(self):
        x = self.plan_at(HIGH - 100)
        assert_head_unchanged(None, x, True, self.fake)
        self.end_hash = "0x" + "3"*64
        with self.assertRaisesRegex(Invalid, "head changed"):
            assert_head_unchanged(None, x, True, self.fake)

    def test_wrong_rpc_height_is_refused(self):
        def wrong(*a):
            return self.fake(None, "eth_getBlockByNumber", [hex(LOW), False], True)
        with self.assertRaisesRegex(Invalid, "different block height"):
            block_at(None, LOW+1, True, wrong)


class EntryPoint(unittest.TestCase):
    def case(self, reached, fail=False, candidate=None):
        def decoder(raw, executable, abi, metadata=None):
            metadata["timestamp"] = T0 + 500
            return {"recipient": "0x"+"1"*40, "token_id": 1, "amount_raw": "10000000"}
        cov = {"source_event_timestamp": T0 + 500, "planned_range": [LOW, LOW+10], "destination_head": LOW+10 if reached else HIGH,
               "reaches_observed_head": reached, "next_unchecked_block": None if reached else LOW+11}
        def fake_lookup(*args, anchor=None):
            anchor["hash"] = "0x" + "4"*64
            return candidate
        out = io.StringIO()
        with patch("bridge_diagnose.decode_boc", side_effect=decoder), patch("bridge_diagnose.check_chain"), patch("bridge_diagnose.plan", return_value=cov), patch("bridge_diagnose.lookup", side_effect=fake_lookup) as lookup, patch("bridge_diagnose.get_payout", return_value="matching_payout_finalized") as pay, patch("bridge_diagnose.assert_head_unchanged", side_effect=Invalid("head changed") if fail else None), redirect_stdout(out):
            rc = bridge_diagnose.main(["--source-tx", SRC, "--tvm-cli", "tvm-cli", "--bridge-abi", "bridge.abi.json",
                                       "--auto-payout", "--shellnet-snapshot", str(SNAPSHOT)])
        lookup.assert_called_once()
        self.assertEqual(rc, 2 if fail else 0)
        if candidate and not fail:
            pay.assert_called_once()
        return json.loads(out.getvalue())

    def test_complete_empty_is_not_failure(self):
        r = self.case(True)
        self.assertEqual(r["status"], "matching_payout_not_observed_in_range")
        self.assertIn("An empty window is not a failed transfer", markdown(r))

    def test_capped_scan_has_next_unchecked_block(self):
        r = self.case(False)
        self.assertEqual(r["status"], "matching_payout_not_observed_scan_capped")
        self.assertIn(f"Next unchecked block: {LOW+11}", markdown(r))

    def test_found_payout_can_be_final_even_when_the_range_is_capped(self):
        r = self.case(False, candidate={"tx": "0x"+"1"*64})
        self.assertEqual(r["status"], "matching_payout_finalized")

    def test_unstable_head_is_not_an_empty_checked_range(self):
        r = self.case(False, fail=True)
        self.assertEqual(r["status"], "inconclusive")
        self.assertNotIn("checked_range", r)
        self.assertNotIn("Next unchecked block:", markdown(r))
