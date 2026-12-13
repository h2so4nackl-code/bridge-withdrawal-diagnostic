import unittest

from bridge_credit import ASSETS, TRANSFER, check_credit
from bridge_support import markdown

TX, BLOCK, REC = "0x" + "1"*64, "0x" + "2"*64, "0x" + "3"*40


def payout(token=1):
    return {"token_id": token, "tx": TX, "block_hash": BLOCK, "height": 42, "recipient": REC,
            "amount_raw": "10000000", "log_index": 5}


def addr_topic(a):
    return "0x" + a[2:].rjust(64, "0")


def credit(token=1, **overrides):
    a = ASSETS[token]
    return {"address": a["address"], "transactionHash": TX, "blockHash": BLOCK,
            "blockNumber": "0x2a", "logIndex": "0x4", "removed": False,
            "topics": [TRANSFER, addr_topic(a["from"]), addr_topic(REC)],
            "data": "0x" + format(10000000, "064x")} | overrides


class Credit(unittest.TestCase):
    def test_exact_nackl_mint_and_usdc_custody_transfer(self):
        for token in (1, 3):
            with self.subTest(token=token):
                result = check_credit([credit(token)], payout(token))
                self.assertEqual(result["status"], "observed_in_receipt")
                self.assertEqual(result["transfer"]["sender"], ASSETS[token]["from"])
                self.assertEqual(result["transfer"]["amount_raw"], "10000000")

    def test_receipt_without_token_transfer_is_not_credit(self):
        self.assertEqual(check_credit([], payout())["status"], "not_observed")

    def test_wrong_emitter_cannot_confirm_credit(self):
        self.assertEqual(check_credit([credit(address=ASSETS[3]["address"])], payout())["status"], "not_observed")

    def test_wrong_sender_cannot_confirm_credit(self):
        log = credit()
        log["topics"][1] = addr_topic(ASSETS[3]["from"])
        self.assertEqual(check_credit([log], payout())["status"], "not_observed")

    def test_wrong_recipient_cannot_confirm_credit(self):
        log = credit()
        log["topics"][2] = addr_topic("0x"+"7"*40)
        self.assertEqual(check_credit([log], payout())["status"], "not_observed")

    def test_amount_mismatch_is_not_credit(self):
        self.assertEqual(check_credit([credit(data="0x"+"0"*63+"1")], payout())["status"], "different_amount")

    def test_other_transaction_or_removed_log_is_inconclusive(self):
        for row in (credit(transactionHash="0x"+"8"*64), credit(removed=True)):
            self.assertEqual(check_credit([row], payout())["status"], "inconclusive_inconsistent_logs")

    def test_order_must_precede_bridge_event(self):
        self.assertEqual(check_credit([credit(logIndex="0x6")], payout())["status"], "inconclusive_inconsistent_logs")

    def test_two_matching_transfers_are_ambiguous(self):
        self.assertEqual(check_credit([credit(logIndex="0x3"), credit()], payout())["status"], "ambiguous")

    def test_matching_transfer_and_another_credit_are_ambiguous(self):
        rows = [credit(logIndex="0x3"), credit(data="0x"+"0"*63+"1")]
        self.assertEqual(check_credit(rows, payout())["status"], "ambiguous")


class Packet(unittest.TestCase):
    def test_bridge_finality_does_not_hide_missing_token_evidence(self):
        base = {"status": "matching_payout_finalized", "payout": payout() | {"finalized": True},
                "token_credit": check_credit([], payout())}
        result = markdown(base)
        self.assertIn("Bridge payout event finalized; token credit not established", result)
        self.assertIn("did not establish the ERC-20 credit", result)
        self.assertIn("Do not retry", result)

    def test_token_transfer_in_unfinalized_receipt_is_flagged(self):
        report = {"status": "matching_payout_not_yet_finalized", "payout": payout() | {"finalized": False},
                  "token_credit": check_credit([credit()], payout())}
        result = markdown(report)
        self.assertIn("Transfer log 4", result)
        self.assertIn("This receipt was not reported finalized", result)
