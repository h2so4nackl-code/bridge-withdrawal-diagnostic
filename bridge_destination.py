#!/usr/bin/env python3
"""Check a single Arbitrum Sepolia transaction by hash. No Shellnet inputs."""
import argparse
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
import json
import sys

from bridge_credit import check_credit
from bridge_diagnose import event, is_bridge_event
from bridge_support import write_bundle
from tracker import CHAIN, EVM_DEPLOY, RPC, Invalid, Unavailable, hx, quantity, require, rpc, validated_url


def signature(p):
    return p["recipient"], p["token_id"], p["amount_raw"]


def inspect(url, tx, fixture, report, *, chain_checked=False, reader=None):
    read = reader if reader is not None else rpc
    if not chain_checked:
        require(quantity(read(url, "eth_chainId", [], fixture), "EVM chain ID") == CHAIN,
                "RPC does not report Arbitrum Sepolia")
    r = read(url, "eth_getTransactionReceipt", [tx], fixture)
    if r is None:
        return "receipt_not_observed"
    require(hx(r["transactionHash"], 64, "receipt transaction hash", True) == tx, "receipt hash mismatch")
    state = quantity(r["status"], "receipt status")
    require(state in (0,1), "unknown receipt status")
    if state == 0:
        return "supplied_destination_tx_reverted"
    height = quantity(r["blockNumber"], "receipt height")
    block_hash = hx(r["blockHash"], 64, "receipt block hash", True)
    require(height >= EVM_DEPLOY, "receipt predates this Bridge deployment")
    logs = r["logs"]
    require(isinstance(logs, list) and len(logs) <= 512 and all(isinstance(row, dict) for row in logs),
            "invalid receipt log list")
    candidates = []
    indices, nullifiers = set(), set()
    for row in logs:
        if not is_bridge_event(row):
            continue
        entry = event(row)
        require((entry["tx"], entry["height"], entry["block_hash"]) == (tx, height, block_hash)
                and 0 < int(entry["amount_raw"]) < 2**64, "inconsistent Bridge event")
        idx, nullifier = entry["log_index"], entry["nullifier_observed_on_destination"]
        require(idx not in indices and nullifier not in nullifiers, "duplicate Bridge event identity")
        indices.add(idx)
        nullifiers.add(nullifier)
        candidates.append(entry)
        require(len(candidates) <= 48, "too many Bridge events in a single receipt")
    if not candidates:
        return "no_bridge_payout_in_receipt"
    duplicates = Counter(signature(p) for p in candidates)
    for p in candidates:
        credit = check_credit(logs, p)
        if duplicates[signature(p)] > 1:
            credit.pop("transfer", None)
            credit["status"] = "ambiguous_repeated_payout_fields"
        p["token_credit"] = credit
    report["payouts"] = sorted(candidates, key=lambda x:x["log_index"])
    report["receipt_block"] = {"height": height, "hash": block_hash, "canonical": False, "finalized": None}
    canonical = read(url, "eth_getBlockByNumber", [hex(height), False], fixture)
    if canonical is None or hx(canonical["hash"], 64, "canonical block hash", True) != block_hash:
        return "payout_not_canonical_at_rpc"
    require(quantity(canonical["number"], "canonical block number") == height, "canonical height mismatch")
    report["receipt_block"]["canonical"] = True
    try:
        final = read(url, "eth_getBlockByNumber", ["finalized", False], fixture)
        require(final is not None, "finalized tag unavailable")
        finalized_height = quantity(final["number"], "finalized block height")
        final_hash = hx(final["hash"], 64, "finalized block hash", True)
        require(finalized_height != height or final_hash == block_hash, "finalized block disagrees")
        report["receipt_block"].update(finalized=finalized_height >= height, finalized_height_at_check=finalized_height,
                                       finalized_block_hash_at_check=final_hash)
    except (Invalid, Unavailable, KeyError, TypeError, AttributeError) as error:
        report["finality_note"] = str(error)
        return "destination_events_finality_unknown"
    return "destination_events_finalized" if finalized_height >= height else "destination_events_not_yet_finalized"


def main(argv=None):
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("tx", help="Arbitrum Sepolia transaction hash")
    cli.add_argument("--support-bundle", type=Path)
    cli.add_argument("--rpc", default=RPC)
    cli.add_argument("--fixture", action="store_true", help="loopback fixture only")
    a = cli.parse_args(argv)
    report = {"scope": "testnet read-only", "report_kind": "destination_only",
              "shellnet_evidence": "not_checked", "independent_source_to_destination_proof": False,
              "destination_evidence": "synthetic_loopback" if a.fixture else "rpc", "fixture_mode": a.fixture}
    try:
        tx = hx(a.tx, 64, "destination transaction hash", True)
        report["destination_tx"] = tx
        validated_url(a.rpc, RPC, a.fixture)
        report["status"] = inspect(a.rpc, tx, a.fixture, report)
    except (OSError, ValueError, Unavailable, KeyError, TypeError, AttributeError) as error:
        report.update(status="inconclusive", reason=str(error))
    report["checked_at_utc"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
    print(json.dumps(report, indent=2, sort_keys=True))
    if a.support_bundle:
        try:
            write_bundle(a.support_bundle, report)
        except OSError as error:
            print(f"Support bundle not written: {error}", file=sys.stderr)
            return 3
    return 2 if report["status"] == "inconclusive" else 0


if __name__ == "__main__":
    sys.exit(main())
