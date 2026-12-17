"""Report and compare replayed Withdrawal Review packages, offline."""
import argparse
import json
from pathlib import Path

from bridge_review import read, replay
from tracker import Unavailable, require


def render(result):
    dest = result["destination"]
    payout = dest["payout"]
    state = result["historical_verifier_state"]
    origin = result["shellnet_origin"]
    return "\n".join((
        "Bridge Withdrawal Review v5.0.0 [Arbitrum Sepolia testnet]",
        f"Package SHA-256: {result['canonical_package_sha256']}",
        f"Payout: {payout['tx']} at block {payout['height']} ({payout['block_hash']})",
        f"Recipient: {payout['recipient']}",
        f"Token ID: {payout['token_id']} | Amount (base units): {payout['amount_raw']}",
        f"Destination: {dest['status']}",
        f"Historical verifier state: {state['status']}",
        f"Shellnet origin: {origin['status']}",
        "Scope: offline replay; no independent chain consensus or Shellnet-to-Sepolia proof.",
        "No transaction submitted.",
    )) + "\n"


def compare(before, after):
    fields = ("tx", "block_hash", "height", "recipient", "token_id", "amount_raw", "log_index")
    a, b = before["destination"], after["destination"]
    require(all(a["payout"][k] == b["payout"][k] for k in fields)
            and a["nullifier"] == b["nullifier"], "reviews refer to different payouts")
    rows = {}
    for key in ("historical_verifier_state", "shellnet_origin"):
        x, y = before[key], after[key]
        if x == y:
            rows[key] = "unchanged"
        elif x["status"] == "not_supplied":
            rows[key] = "added"
        elif y["status"] == "not_supplied":
            rows[key] = "missing"
        else:
            rows[key] = "changed"
    rows["destination"] = ("unchanged" if a["proof_sha256"] == b["proof_sha256"]
                           else "changed")
    regression = any(v in {"missing", "changed"} for v in rows.values())
    return {"status": "needs_review" if regression else "no_regression_observed",
            "payout": a["payout"]["tx"], "evidence_changes": rows,
            "before_package_sha256": before["canonical_package_sha256"],
            "after_package_sha256": after["canonical_package_sha256"],
            "independent_source_to_destination_proof": False,
            "independent_chain_consensus_verification": False,
            "transaction_submitted": False}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    subs = parser.add_subparsers(dest="action", required=True)
    rep = subs.add_parser("report", help="replay and print a standalone plain-text report")
    rep.add_argument("package", type=Path)
    rep.add_argument("--expected-package-sha256")
    rep.add_argument("--output", type=Path)
    comp = subs.add_parser("compare", help="replay and compare two reviews of the same payout")
    comp.add_argument("before", type=Path)
    comp.add_argument("after", type=Path)
    for p in (rep, comp):
        p.add_argument("--expected-block-hash")
    args = parser.parse_args()
    side = "report"
    try:
        if args.action == "report":
            result = render(replay(read(args.package), args.expected_block_hash, args.expected_package_sha256))
            if args.output:
                with args.output.open("xb") as f:
                    f.write(result.encode("utf-8"))
            print(result, end="")
            return 0
        side = "before"
        before = replay(read(args.before), args.expected_block_hash)
        side = "after"
        after = replay(read(args.after), args.expected_block_hash)
        side = "comparison"
        result = compare(before, after)
        print(json.dumps(result, indent=2, sort_keys=True))
        return 3 if result["status"] == "needs_review" else 0
    except (OSError, ValueError, TypeError, KeyError, AttributeError, RecursionError, Unavailable) as error:
        print(json.dumps({"status": "not_verified", "stage": side, "reason": str(error)}))
        return 2
