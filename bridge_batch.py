#!/usr/bin/env python3
"""Check up to 20 Arbitrum Sepolia transaction hashes and export a support table."""
import argparse
from collections import Counter
import csv
from datetime import datetime, timezone
import io
import json
from pathlib import Path
import re
import sys

from bridge_destination import inspect
from bridge_report import render
from tracker import RPC, Unavailable, check_chain, hx, require, validated_url

MAX_HASHES, MAX_BYTES = 20, 16384
FIELDS = ("tx_hash", "classification", "destination_status", "bridge_events", "matched_credit_logs",
          "block", "finalized_height", "checked_at_utc", "shellnet_checked", "issue_code")
ERRORS = (OSError, ValueError, Unavailable, KeyError, TypeError, AttributeError)


def input_hashes(path):
    with path.open("rb") as f:
        raw = f.read(MAX_BYTES + 1)
    require(len(raw) <= MAX_BYTES, "input exceeds 16 KiB")
    entries, seen, duplicates = [], set(), 0
    for i, line in enumerate(raw.decode("utf-8-sig").splitlines(), 1):
        row = line.strip()
        if not row or row.startswith("#"):
            continue
        tx = hx(row, 64, f"transaction hash on line {i}", True)
        if tx in seen:
            duplicates += 1
        else:
            entries.append(tx)
            seen.add(tx)
            require(len(entries) <= MAX_HASHES, "at most 20 unique transaction hashes per batch")
    require(entries, "no transaction hashes supplied")
    return entries, duplicates


def now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def issue(message):
    m = re.fullmatch(r"HTTP ([1-5][0-9]{2})", str(message))
    if m:
        return "http_" + m[1]
    return {"connection unavailable": "connection_unavailable",
            "RPC does not report Arbitrum Sepolia": "unexpected_chain"}.get(str(message), "response_inconclusive")


def classify(row):
    state = row["status"]
    if state == "destination_events_finalized":
        payouts = row.get("payouts", ())
        if payouts and all(x["token_credit"]["status"] == "observed_in_receipt" for x in payouts):
            return "finalized_with_token_credit"
        return "finalized_with_unconfirmed_credit"
    return state


def run_batch(url, fixture, entries, duplicates):
    data = {"scope": "Arbitrum Sepolia Bridge v0.10.0, destination only",
            "shellnet_checked": False, "fixture_mode": fixture,
            "started_at_utc": now(), "duplicate_inputs_skipped": duplicates, "rows": []}
    stop = None
    try:
        check_chain(url, fixture)
    except ERRORS as err:
        stop = "chain_not_verified"
        data["chain_issue_code"] = issue(err)
    for tx in entries:
        row = {"destination_tx": tx}
        if stop:
            row["status"] = "not_checked_" + stop
            if stop == "rate_limit":
                row["issue_code"] = "http_429"
        else:
            try:
                row["status"] = inspect(url, tx, fixture, row, chain_checked=True)
            except ERRORS as err:
                row.update(status="inconclusive", issue_code=issue(err))
            if "finality_note" in row:
                row["issue_code"] = issue(row.pop("finality_note"))
            if row.get("issue_code") == "http_429":
                stop = "rate_limit"
            row["checked_at_utc"] = now()
        row["classification"] = classify(row)
        data["rows"].append(row)
    data["finished_at_utc"] = now()
    data["counts"] = dict(Counter(r["classification"] for r in data["rows"]))
    data["result"] = ("partial" if any(r["status"] in {"inconclusive", "destination_events_finality_unknown"}
                         or r["status"].startswith("not_checked_") for r in data["rows"]) else "completed")
    return data


def make_csv(report):
    out = io.StringIO(newline="")
    writer = csv.DictWriter(out, fieldnames=FIELDS)
    writer.writeheader()
    for r in report["rows"]:
        b = r.get("receipt_block", {})
        payouts = r.get("payouts", ())
        writer.writerow({"tx_hash": r["destination_tx"], "classification": r["classification"],
                         "destination_status": r["status"], "bridge_events": len(payouts),
                         "matched_credit_logs": sum(x["token_credit"]["status"] == "observed_in_receipt" for x in payouts),
                         "block": b.get("height"), "finalized_height": b.get("finalized_height_at_check"),
                         "checked_at_utc": r.get("checked_at_utc"), "shellnet_checked": "no",
                         "issue_code": r.get("issue_code",report.get("chain_issue_code",""))})
    return out.getvalue()


def recheck_list(report):
    states = {"inconclusive", "destination_events_finality_unknown", "destination_events_not_yet_finalized",
              "payout_not_canonical_at_rpc", "receipt_not_observed", "not_checked_rate_limit",
              "not_checked_chain_not_verified"}
    return "".join(r["destination_tx"] + "\n" for r in report["rows"] if r["status"] in states)


def summary(report):
    lines = ["# Bridge destination batch", "",
             "SIMULATION ONLY." if report["fixture_mode"] else "Arbitrum Sepolia Bridge v0.10.0. Testnet only.",
             "Shellnet source was not checked.", "",
             f"- Distinct transactions: {len(report['rows'])}",
             f"- Duplicate inputs skipped: {report['duplicate_inputs_skipped']}",
             f"- Batch result: {report['result']}", f"- Hashes to recheck: {len(recheck_list(report).splitlines())}", ""]
    lines += [f"- {k}: {v}" for k,v in sorted(report["counts"].items())]
    lines += ["", "Open results.csv for the table or evidence.json for individual events. recheck.txt lists hashes for another read-only check.", "",
              "Missing receipts are not declared failed withdrawals. If the RPC rate-limited the batch, retry "
              "only the unverified hashes later, not the withdrawal itself.", ""]
    return "\n".join(lines)


def write_outputs(path, data):
    payload = {"results.csv": make_csv(data), "summary.md": summary(data), "recheck.txt": recheck_list(data),
               "report.html": render(data),
               "evidence.json": json.dumps(data, indent=2, sort_keys=True) + "\n"}
    path.mkdir(exist_ok=False)
    created = []
    try:
        for name, value in payload.items():
            f = path / name
            with f.open("x", encoding="utf-8", newline="") as out:
                created.append(f)
                out.write(value)
    except OSError:
        for f in reversed(created):
            f.unlink(missing_ok=True)
        try:
            path.rmdir()
        except OSError:
            pass
        raise


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("hashes", type=Path, help="UTF-8 file: one transaction hash per line")
    cli.add_argument("--output-folder", type=Path)
    cli.add_argument("--rpc", default=RPC)
    cli.add_argument("--fixture", action="store_true", help="loopback fixture only")
    a = cli.parse_args()
    try:
        entries, duplicates = input_hashes(a.hashes)
        validated_url(a.rpc, RPC, a.fixture)
    except (OSError, ValueError) as err:
        print(json.dumps({"result":"invalid_input","reason":str(err)}))
        return 2
    if a.output_folder and (a.output_folder.exists() or a.output_folder.is_symlink()):
        print(json.dumps({"result":"output_exists"}))
        return 3
    data = run_batch(a.rpc, a.fixture, entries, duplicates)
    print(json.dumps(data, indent=2, sort_keys=True))
    if a.output_folder:
        try:
            write_outputs(a.output_folder, data)
        except OSError as err:
            print(f"Output not written: {err}", file=sys.stderr)
            return 3
    return 2 if data["result"] == "partial" else 0


if __name__ == "__main__":
    sys.exit(main())
