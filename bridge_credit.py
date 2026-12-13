"""Cross-check the ERC-20 payout within a receipt for the pinned deployment."""
from tracker import EVM_BRIDGE, Invalid, hx, quantity, require

TRANSFER = "0xddf252ad1be2c89b69c2b068fc378daa952ba7f163c4a11628f55a4df523b3ef"
ZERO = "0x" + "0"*40
# Official bridge v0.10.0 Arbitrum Sepolia deployment.
ASSETS = {
    1: {"symbol": "NACKL", "address": "0x7d99f653f7fbe63d685ab4dfdc935efa2da8a318", "from": ZERO,
        "source": "mint"},
    3: {"symbol": "USDC", "address": "0x75faf114eafb1bdbe2f0316df893fd58ce46aa4d", "from": EVM_BRIDGE,
        "source": "bridge_custody"},
}


def topic_address(topic, label):
    word = hx(topic, 64, label)
    require(word[:24] == "0"*24, f"invalid {label} padding")
    return "0x" + word[24:]


def check_credit(logs, payout):
    """Check receipt logs only; never infer a current balance or source proof."""
    asset = ASSETS.get(payout["token_id"])
    if asset is None:
        return {"status": "unsupported_token"}
    report = {"status": "not_observed", "asset": asset["symbol"], "token_contract": asset["address"],
              "expected_sender": asset["from"], "expected_kind": asset["source"]}
    matches = []
    other_amounts = 0
    misplaced = 0
    malformed = 0
    for log in logs:
        if not isinstance(log, dict) or str(log.get("address", "")).lower() != asset["address"]:
            continue
        topics = log.get("topics")
        if not isinstance(topics, list) or not topics or str(topics[0]).lower() != TRANSFER:
            continue
        try:
            require(len(topics) == 3 and log.get("removed") is False, "invalid token transfer event")
            sender = topic_address(topics[1], "transfer sender")
            recipient = topic_address(topics[2], "transfer recipient")
            if sender != asset["from"] or recipient != payout["recipient"]:
                continue
            require(hx(log["transactionHash"], 64, "transfer transaction", True) == payout["tx"]
                    and hx(log["blockHash"], 64, "transfer block", True) == payout["block_hash"]
                    and quantity(log["blockNumber"], "transfer block number") == payout["height"],
                    "token transfer ancestry disagrees with bridge event")
            idx = quantity(log["logIndex"], "token transfer log index")
            amount = int(hx(log["data"], 64, "transfer amount"), 16)
        except (Invalid, ValueError, KeyError, TypeError, AttributeError):
            malformed += 1
            continue
        if idx >= payout["log_index"]:
            misplaced += 1
        elif str(amount) != payout["amount_raw"]:
            other_amounts += 1
        else:
            matches.append({"sender": sender, "recipient": recipient, "amount_raw": str(amount), "log_index": idx})
    if malformed or misplaced:
        report.update(status="inconclusive_inconsistent_logs", malformed_logs=malformed, out_of_order_logs=misplaced)
    elif len(matches) > 1:
        report.update(status="ambiguous", matching_count=len(matches))
    elif len(matches) == 1 and other_amounts:
        report.update(status="ambiguous", matching_count=1, different_amount_count=other_amounts)
    elif len(matches) == 1:
        report.update(status="observed_in_receipt", transfer=matches[0])
    elif other_amounts:
        report.update(status="different_amount", different_amount_count=other_amounts)
    return report
