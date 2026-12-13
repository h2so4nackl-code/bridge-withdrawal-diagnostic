#!/usr/bin/env python3
"""Read-only support report for Shellnet → Arbitrum Sepolia bridge v0.10.0."""
import argparse
from datetime import datetime, timezone
import json
from pathlib import Path
import re
import sys

from bridge_support import write_bundle
from bridge_decode import decode_boc
from bridge_credit import check_credit
from bridge_case import compare_selected_payout
from bridge_transport import shellnet_query
from bridge_scan import MAX_WINDOW, plan, assert_head_unchanged
from bridge_resume import CheckpointChanged, assert_checkpoint, load_checkpoint, resume_plan

from tracker import (CHAIN, EVM_BRIDGE, EVM_DEPLOY, RPC, SHELL, TOPIC,
                     Invalid, Unavailable, check_chain, decode, hx, quantity,
                     require, rpc, shellnet, validated_url)

FIELDS = ("source_tx", "bridge_tx", "withdrawal_message", "block_hash", "boc_sha256")


def read_object(path, limit):
    with path.open("rb") as f:
        raw = f.read(limit + 1)
    require(len(raw) <= limit, "evidence file too large")
    obj = decode(raw)
    require(isinstance(obj, dict), "expected an evidence object")
    return obj


def expected(o, source):
    require(set(o) == set(FIELDS) | {"token_id", "amount_raw", "recipient", "chain_id", "dst_bridge"},
            "unexpected source-event evidence fields")
    for field in FIELDS:
        require(hx(o[field], 64, field) == source[field], f"source evidence {field} mismatch")
    require(type(o["chain_id"]) is int and o["chain_id"] == CHAIN
            and hx(o["dst_bridge"], 40, "bridge", True) == EVM_BRIDGE, "unsupported destination deployment")
    require(type(o["token_id"]) is int and o["token_id"] in (1, 3), "unsupported token")
    raw = o["amount_raw"]
    require(isinstance(raw, str) and re.fullmatch(r"[1-9][0-9]{0,38}", raw)
            and int(raw) < 2**128, "invalid source amount")
    return {"recipient": hx(o["recipient"], 40, "recipient", True), "token_id": o["token_id"], "amount_raw": raw}


def topics_for(wanted):
    return [TOPIC, None, "0x" + wanted["recipient"][2:].rjust(64, "0"),
            "0x" + format(wanted["token_id"], "064x")]


def event(log):
    require(log.get("removed") is False, "payout log removed or missing removed flag")
    topics = log["topics"]
    require(isinstance(topics, list) and len(topics) == 4, "malformed payout topics")
    signature, nullifier, recipient, token = [hx(t, 64, "event topic", True) for t in topics]
    require(signature == TOPIC, "unexpected event signature")
    body = hx(log["data"], 128, "event data")
    require(recipient[2:26] == "0"*24 and body[64:88] == "0"*24, "invalid address padding")
    return {
        "tx": hx(log["transactionHash"], 64, "event transaction", True),
        "block_hash": hx(log["blockHash"], 64, "event block", True),
        "height": quantity(log["blockNumber"], "event height"),
        "log_index": quantity(log["logIndex"], "event log index"),
        "recipient": "0x" + recipient[-40:],
        "token_id": int(token, 16),
        "amount_raw": str(int(body[:64], 16)),
        "nullifier_observed_on_destination": nullifier,
        "submitter": "0x" + body[-40:],
    }


def is_bridge_event(row):
    t = row.get("topics")
    return (str(row.get("address", "")).lower() == EVM_BRIDGE and isinstance(t, list)
            and bool(t) and str(t[0]).lower() == TOPIC)


def matches(row, wanted):
    return all(row[k] == v for k, v in wanted.items())


def lookup(url, window, wanted, fixture, anchor=None):
    start, end = window
    require(EVM_DEPLOY <= start <= end and end - start < 20000 and end < 2**64,
            "supply a 1–20,000 block window after deployment")
    end_block = rpc(url, "eth_getBlockByNumber", [hex(end), False], fixture)
    require(end_block is not None and quantity(end_block["number"], "range end height") == end,
            "range end unavailable; choose an existing block")
    hx(end_block["hash"], 64, "range end block hash", True)
    candidates = []
    for lo in range(start, end + 1, 5000):
        hi = min(end, lo + 4999)
        rows = rpc(url, "eth_getLogs", [{"address": EVM_BRIDGE, "topics": topics_for(wanted),
                   "fromBlock": hex(lo), "toBlock": hex(hi)}], fixture)
        require(isinstance(rows, list) and len(rows) <= 512, "invalid lookup response or too many events")
        for log in rows:
            require(is_bridge_event(log), "lookup returned a different emitter or event")
            data = event(log)
            require(lo <= data["height"] <= hi and data["recipient"] == wanted["recipient"]
                    and data["token_id"] == wanted["token_id"], "lookup returned an out-of-scope event")
            if matches(data, wanted):
                candidates.append(data)
                require(len(candidates) <= 1, "multiple payouts match the supplied event fields")
    end_again = rpc(url, "eth_getBlockByNumber", [hex(end), False], fixture)
    require(end_again is not None and quantity(end_again["number"], "range end height") == end
            and hx(end_again["hash"], 64, "range end block hash", True)
            == hx(end_block["hash"], 64, "range end block hash", True), "range end changed during lookup")
    if anchor is not None:
        anchor["hash"] = hx(end_again["hash"], 64, "range end block hash", True)
    return candidates[0] if candidates else None


def get_payout(url, tx, candidate, wanted, fixture, report):
    r = rpc(url, "eth_getTransactionReceipt", [tx], fixture)
    if r is None:
        return "receipt_not_observed"
    require(hx(r["transactionHash"], 64, "receipt transaction", True) == tx, "receipt transaction mismatch")
    status = quantity(r["status"], "receipt status")
    require(status in (0, 1), "unknown receipt status")
    if status == 0:
        require(candidate is None, "lookup and receipt disagree")
        return "supplied_destination_tx_reverted"
    height = quantity(r["blockNumber"], "receipt height")
    block_hash = hx(r["blockHash"], 64, "receipt block", True)
    require(height >= EVM_DEPLOY, "receipt predates this deployment")
    require(isinstance(r["logs"], list) and len(r["logs"]) <= 512, "invalid receipt log list")
    events = []
    for row in r["logs"]:
        if is_bridge_event(row):
            data = event(row)
            require((data["tx"], data["height"], data["block_hash"]) == (tx, height, block_hash),
                    "receipt and payout log disagree")
            if matches(data, wanted):
                events.append(data)
    require(len(events) <= 1, "multiple matching events in receipt")
    if not events:
        require(candidate is None, "lookup and receipt disagree")
        return "matching_event_not_in_receipt"
    payout = events[0]
    require(candidate is None or payout == candidate, "lookup and receipt log disagree")
    report["payout"] = payout | {"canonical": False, "finalized": None}
    report["token_credit"] = check_credit(r["logs"], payout)
    canonical = rpc(url, "eth_getBlockByNumber", [hex(height), False], fixture)
    if canonical is None or hx(canonical["hash"], 64, "canonical block", True) != block_hash:
        return "payout_not_canonical_at_rpc"
    require(quantity(canonical["number"], "canonical block height") == height, "canonical height mismatch")
    report["payout"]["canonical"] = True
    try:
        final = rpc(url, "eth_getBlockByNumber", ["finalized", False], fixture)
        require(final is not None, "finalized tag unavailable")
        final_height = quantity(final["number"], "finalized height")
        final_hash = hx(final["hash"], 64, "finalized block hash", True)
        require(final_height != height or final_hash == block_hash, "finalized block disagrees")
        report["payout"]["finalized_height_at_check"] = final_height
        report["payout"]["finalized_block_hash_at_check"] = final_hash
    except (Unavailable, Invalid, KeyError, TypeError, AttributeError) as error:
        report["finality_note"] = str(error)
        return "matching_payout_visible_finality_unknown"
    report["payout"]["finalized"] = final_height >= height
    return "matching_payout_finalized" if final_height >= height else "matching_payout_not_yet_finalized"


def main(argv=None):
    cli = argparse.ArgumentParser(description=__doc__)
    inputs = cli.add_mutually_exclusive_group(required=True)
    inputs.add_argument("--event-evidence", type=Path, help="externally decoded Shellnet event JSON")
    inputs.add_argument("--source-tx", help="Shellnet origin transaction ID: decode the event automatically")
    cli.add_argument("--tvm-cli", type=Path, help="path to trusted official TVM CLI 3.1.0 executable")
    cli.add_argument("--bridge-abi", type=Path, help="path to pinned eccBridge ABI from v0.10.0")
    cli.add_argument("--shellnet-snapshot", type=Path, help="archived source rows; not a live source check")
    cli.add_argument("--support-bundle", type=Path, help="write a new support folder, without overwriting")
    cli.add_argument("--shellnet", default=SHELL)
    cli.add_argument("--shellnet-http-client", choices=("python","curl"), default="python")
    cli.add_argument("--corroborate", action="store_true", help="compare selected destination event on two public RPCs")
    cli.add_argument("--corroboration-client", choices=("python","curl"), default="python")
    cli.add_argument("--rpc", default=RPC)
    cli.add_argument("--fixture", action="store_true", help="loopback test endpoints only")
    group = cli.add_mutually_exclusive_group(required=True)
    group.add_argument("--source-only", action="store_true", help="inspect and decode the source without destination RPC")
    group.add_argument("--auto-payout", action="store_true", help="find payout using the decoded Shellnet event time")
    group.add_argument("--resume-bundle", type=Path, help="continue from a trusted v0.5 support packet")
    cli.add_argument("--scan-limit", type=int, help="cap automatic or resumed search (default 20000)")
    group.add_argument("--payout-tx")
    group.add_argument("--payout-range", type=int, nargs=2, metavar=("START", "END"))
    a = cli.parse_args(argv)
    if a.source_tx and not (a.tvm_cli and a.bridge_abi):
        cli.error("--source-tx requires --tvm-cli and --bridge-abi")
    automatic = a.auto_payout or a.resume_bundle is not None
    if automatic and not a.source_tx:
        cli.error("--auto-payout and --resume-bundle require --source-tx")
    if a.scan_limit is not None and (not automatic or not 1 <= a.scan_limit <= MAX_WINDOW):
        cli.error("--scan-limit requires automatic or resumed mode and a value between 1 and 20000")
    if a.event_evidence and (a.tvm_cli or a.bridge_abi):
        cli.error("decoder options require --source-tx")
    if a.shellnet_http_client == "curl" and (a.shellnet_snapshot or a.fixture):
        cli.error("Shellnet curl mode requires live Shellnet")
    if a.corroborate and (a.source_only or a.fixture):
        cli.error("corroboration requires a live destination check")
    if a.corroboration_client != "python" and not a.corroborate:
        cli.error("--corroboration-client requires --corroborate")
    report = {"scope": "testnet read-only", "fixture_mode": a.fixture, "shellnet_evidence": "snapshot" if a.shellnet_snapshot else "rpc",
              "destination_evidence": "not_checked" if a.source_only else ("synthetic_loopback" if a.fixture else "rpc"),
              "source_fields_origin": "not_yet_decoded" if a.source_tx else "externally_decoded_not_validated_by_tool",
              "independent_source_to_destination_proof": False, "source": {}}
    try:
        if not a.source_only:
            validated_url(a.rpc, RPC, a.fixture)
        supplied = read_object(a.event_evidence, 8192) if a.event_evidence else None
        source_tx = hx(supplied["source_tx"] if supplied is not None else a.source_tx, 64, "source transaction")
        capture = {} if a.source_tx else None
        if a.shellnet_snapshot:
            snapshot = read_object(a.shellnet_snapshot, 512*1024)
            require(hx(snapshot["source_tx"], 64, "snapshot source") == source_tx, "snapshot source mismatch")
            observed = snapshot["observed"]
            require(isinstance(observed, dict) and len(observed) == 4, "invalid source snapshot")
            query = lambda url, field, key, selection, fixture: observed.get(key)
            stage = shellnet(None, source_tx, a.fixture, report["source"], query=query, message_bytes=capture)
        else:
            validated_url(a.shellnet, SHELL, a.fixture)
            if a.shellnet_http_client == "curl":
                stage = shellnet(a.shellnet, source_tx, a.fixture, report["source"], query=shellnet_query,
                                 message_bytes=capture)
            else:
                stage = shellnet(a.shellnet, source_tx, a.fixture, report["source"], message_bytes=capture)
        report["shellnet_stage"] = stage
        if stage != "withdrawal_candidate_observed":
            report["status"] = "source_withdrawal_not_established"
        else:
            metadata = {} if automatic else None
            if capture is not None:
                wanted = decode_boc(capture["boc"], a.tvm_cli, a.bridge_abi, metadata=metadata)
                report["source_fields_origin"] = "decoded_indexed_boc_with_pinned_abi"
            else:
                wanted = expected(supplied, report["source"])
            report["expected_payout_fields"] = wanted
            if not a.source_only:
                check_chain(a.rpc, a.fixture)
            if a.source_only:
                report["status"] = "source_details_ready_destination_not_checked"
            elif automatic:
                limit = a.scan_limit or MAX_WINDOW
                ts = metadata["timestamp"]
                prev = None
                if a.resume_bundle:
                    report["resume"] = {"state": "not_revalidated"}
                    prev = load_checkpoint(a.resume_bundle, report["source"], wanted, ts, a.fixture)
                    report["resume"]["previous_end"] = prev["last_scanned_block"]
                    coverage = resume_plan(a.rpc, prev, limit, a.fixture)
                    report["resume"]["state"] = "previous_anchor_checked"
                else:
                    coverage = plan(a.rpc, ts, limit, a.fixture)
                report["automatic_search"] = coverage
                if coverage["planned_range"] is None:
                    assert_checkpoint(a.rpc, prev, a.fixture)
                    report["resume_checkpoint"] = prev
                    report["resume"]["state"] = "same_head_no_new_blocks"
                    report["status"] = "no_new_destination_blocks_since_checkpoint"
                else:
                    anchor = {}
                    candidate = lookup(a.rpc, coverage["planned_range"], wanted, a.fixture, anchor=anchor)
                    assert_head_unchanged(a.rpc, coverage, a.fixture)
                    if prev:
                        assert_checkpoint(a.rpc, prev, a.fixture)
                        report["resume"]["state"] = "previous_anchor_revalidated"
                    report["checked_range"] = coverage["planned_range"]
                    if candidate:
                        report["status"] = get_payout(a.rpc, candidate["tx"], candidate, wanted, a.fixture, report)
                    else:
                        report["resume_checkpoint"] = {
                            "last_scanned_block": coverage["planned_range"][1],
                            "block_hash": anchor["hash"], "source_event_timestamp": ts,
                        }
                        report["status"] = ("matching_payout_not_observed_in_range" if coverage["reaches_observed_head"]
                                            else "matching_payout_not_observed_scan_capped")
            elif a.payout_range:
                report["checked_range"] = a.payout_range
                candidate = lookup(a.rpc, a.payout_range, wanted, a.fixture)
                report["status"] = (get_payout(a.rpc, candidate["tx"], candidate, wanted, a.fixture, report)
                                    if candidate else "matching_payout_not_observed_in_range")
            else:
                report["status"] = get_payout(a.rpc, hx(a.payout_tx, 64, "payout transaction", True),
                                             None, wanted, a.fixture, report)
    except CheckpointChanged as error:
        report["resume"]["state"] = "block_changed_restart_automatic_scan"
        report.update(status="inconclusive", reason=str(error))
    except (OSError, ValueError, Unavailable, KeyError, TypeError, AttributeError) as error:
        report.update(status="inconclusive", reason=str(error))
    if a.corroborate:
        report["end_to_end_observation"] = "not_corroborated"
        payout = report.get("payout")
        if payout and payout.get("canonical") is True:
            try:
                corroboration=compare_selected_payout(payout,a.corroboration_client)
                report["destination_corroboration"]=corroboration
                if corroboration["matches_diagnostic_payout"]:
                    if report["shellnet_evidence"] == "rpc" and report["source_fields_origin"] == "decoded_indexed_boc_with_pinned_abi":
                        report["end_to_end_observation"] = "live_decoded_source_and_two_matching_destination_rpcs"
                    else:
                        report["end_to_end_observation"] = "two_destination_rpcs_match_source_not_live_decoded"
            except (OSError, ValueError, Unavailable, KeyError, TypeError, AttributeError):
                report["destination_corroboration"]={"status":"inconclusive","matches_diagnostic_payout":False}
        else:
            report["destination_corroboration"]={"status":"no_canonical_payout_to_compare","matches_diagnostic_payout":False}
    report["checked_at_utc"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
    if a.support_bundle:
        try:
            write_bundle(a.support_bundle, report)
        except OSError as error:
            print(json.dumps(report, indent=2, sort_keys=True))
            print(f"Support bundle not written: {error}", file=sys.stderr)
            return 3
    print(json.dumps(report, indent=2, sort_keys=True))
    failed_corroboration = a.corroborate and not report["destination_corroboration"]["matches_diagnostic_payout"]
    return 2 if report["status"] == "inconclusive" or failed_corroboration else 0


if __name__ == "__main__":
    sys.exit(main())
