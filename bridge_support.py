#!/usr/bin/env python3
"""Build and verify a local Bridge support packet. No network access."""
import argparse
import hashlib
import json
from pathlib import Path
import re
import sys

VERSION = "1.2.0"
READABLE_VERSIONS = {VERSION, "0.7.0", "0.6.0", "0.5.0", "0.4.0", "0.3.0", "0.2.0"}
RELEASE_FILES = ("support.md", "evidence.json")
MANIFEST = "sha256.json"
MAX_BYTES = 64 * 1024
REPORT_STATES = {
    "matching_payout_finalized": ("Matching payout finalized", "No retry. Share this packet if support still needs evidence."),
    "matching_payout_not_yet_finalized": ("Matching payout visible, not finalized", "Recheck the same receipt and its finalized block. Do not submit a second withdrawal."),
    "matching_payout_visible_finality_unknown": ("Matching payout visible, finality unknown", "Recheck the RPC finalized tag for the same receipt. Do not resubmit."),
    "no_new_destination_blocks_since_checkpoint": ("No new destination blocks since the saved check", "Recheck the same case after the destination head advances. No new withdrawal is needed."),
    "matching_payout_not_observed_scan_capped": ("No match before the automatic search cap", "Continue in read-only mode from the next unchecked block. The capped search does not show the withdrawal failed."),
    "matching_payout_not_observed_in_range": ("No matching payout in the checked range", "Verify the search window or inspect the original withdrawal with support. An empty window is not a failed transfer."),
    "receipt_not_observed": ("Destination receipt not observed", "Recheck the same transaction or search a bounded destination block window."),
    "matching_event_not_in_receipt": ("Receipt has no matching payout event", "Recheck the destination transaction ID, amount, token and recipient."),
    "payout_not_canonical_at_rpc": ("Payout block not canonical at the RPC", "Recheck the same transaction; do not treat this block as settled."),
    "supplied_destination_tx_reverted": ("Supplied destination transaction reverted", "Ask support to inspect the failed receipt and original Shellnet event. Do not infer the original withdrawal failed."),
    "source_details_ready_destination_not_checked": ("Source details ready; payout not checked", "Check the destination receipt or a bounded block window before confirming payment."),
    "source_withdrawal_not_established": ("Source withdrawal not established", "Check the original Shellnet transaction and its Bridge message before looking for a payout."),
    "inconclusive": ("Inconclusive", "Recheck the listed stage or share the public transaction identifiers with support. Do not resubmit based on this report."),
}


def json_bytes(value):
    return (json.dumps(value, indent=2, sort_keys=True, allow_nan=False) + "\n").encode()


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def read_small(path):
    if path.is_symlink() or not path.is_file():
        raise ValueError(f"{path.name} must be a regular file, not a link")
    with path.open("rb") as file:
        raw = file.read(MAX_BYTES + 1)
    if len(raw) > MAX_BYTES:
        raise ValueError(f"{path.name} exceeds the verification limit")
    return raw


def unique_pairs(items):
    result = {}
    for key, value in items:
        if key in result:
            raise ValueError("duplicate manifest key")
        result[key] = value
    return result


def code(value):
    return f"`{value}`" if isinstance(value, str) and re.fullmatch(r"[a-zA-Z0-9_:. +\-]{1,90}", value) else "not recorded"


def number(value):
    return str(value) if type(value) is int and 0 <= value < 2**64 else "not recorded"


def public_report(report):
    """Exclude free-form errors; filenames and secrets shouldn't enter a packet."""
    safe = {key: value for key, value in report.items() if key not in {"reason", "finality_note"}}
    for key in ("reason", "finality_note"):
        if key in report:
            msg = str(report[key])
            safe[key] = msg if re.fullmatch(r"HTTP [1-5][0-9]{2}", msg) else "Details omitted. See local CLI output."
    return safe


DESTINATION_STATES = REPORT_STATES | {
    "no_bridge_payout_in_receipt": ("No pinned Bridge payout event in this receipt", "Verify the transaction hash or inspect the original Shellnet withdrawal separately."),
    "destination_events_finalized": ("Destination Bridge event(s) finalized", "Review the separate credit result for each event."),
    "destination_events_not_yet_finalized": ("Destination Bridge event(s) not yet finalized", "Recheck the same destination transaction. Do not retry the transfer."),
    "destination_events_finality_unknown": ("Destination finality unknown", "Recheck the same receipt and finalized height. Do not resubmit."),
}


def destination_markdown(report):
    title, next_step = DESTINATION_STATES[report["status"]]
    if report["fixture_mode"]:
        title = "SIMULATION ONLY: " + title
    lines = ["# Acki Nacki Bridge — destination receipt", "", f"**{title}**", "",
             "Arbitrum Sepolia (421614), Bridge v0.10.0. Testnet only.",
             "**Shellnet source was not checked.**", "",
             f"- Checked at (UTC): {code(report.get('checked_at_utc'))}."]
    tx = report.get("destination_tx")
    if not report["fixture_mode"] and isinstance(tx,str) and re.fullmatch(r"0x[0-9a-f]{64}",tx):
        lines += [f"- Transaction: [View on Arbiscan](https://sepolia.arbiscan.io/tx/{tx}) ({code(tx)})."]
    else:
        lines += [f"- Transaction: {code(tx)}."]
    block = report.get("receipt_block")
    if block:
        lines += [f"- Block: {number(block.get('height'))}; finalized height: {number(block.get('finalized_height_at_check'))}."]
        for row in report.get("payouts", []):
            credit = row["token_credit"]
            lines += ["", f"## Bridge event log {number(row.get('log_index'))}", "",
                      f"- Recipient: {code(row.get('recipient'))}.",
                      f"- Amount: {code(row.get('amount_raw'))} base units, token ID {number(row.get('token_id'))}.",
                      f"- Token credit: {code(credit['status'])}."]
            if "transfer" in credit:
                lines += [f"- Matching ERC-20 transfer log: {number(credit['transfer'].get('log_index'))}."]
        if any(row["token_credit"]["status"] != "observed_in_receipt" for row in report.get("payouts", [])):
            next_step += " A missing or ambiguous token log is not grounds to submit another withdrawal."
    for name in ("reason", "finality_note"):
        if name in report:
            lines.append(f"- Note: {code(report[name])}.")
    lines += ["", "## Next step", "", next_step, "",
              "Destination evidence only. This does not link the receipt to a Shellnet transaction, "
              "prove the source withdrawal, or establish the recipient's current balance.", ""]
    return "\n".join(lines)


def markdown(report):
    if report.get("report_kind") == "destination_only":
        return destination_markdown(report)
    status = report["status"]
    title, next_step = REPORT_STATES[status]
    if (status == "matching_payout_finalized" and report.get("token_credit")
            and report["token_credit"].get("status") != "observed_in_receipt"):
        title = "Bridge payout event finalized; token credit not established"

    source = report.get("source", {})
    wanted = report.get("expected_payout_fields", {})
    payout = report.get("payout", {})
    source_mode = {"snapshot": "Archived Shellnet records (not live)",
                   "rpc": "Shellnet RPC"}.get(report.get("shellnet_evidence"), "Unknown")
    dest_mode = {"rpc": "Arbitrum Sepolia RPC", "synthetic_loopback": "Simulated RPC; not chain evidence", "not_checked": "Destination not checked"}.get(
        report.get("destination_evidence"), "Unknown")
    if report.get("destination_evidence") == "synthetic_loopback" or report.get("fixture_mode") is True:
        title = "SIMULATION ONLY: " + title
    lines = ["# Acki Nacki Bridge withdrawal", "", f"**{title}**", "",
             f"Checked at (UTC): {code(report.get('checked_at_utc'))}",
             "Route: Shellnet → Arbitrum Sepolia, Bridge v0.10.0. Testnet only.", "",
             "## Shellnet", "", f"- Evidence: {source_mode}.",
             f"- Last observed stage: {code(report.get('shellnet_stage'))}.",
             f"- Source-field method: {code(report.get('source_fields_origin'))}."]
    for name, key in (("Origin transaction", "source_tx"), ("Bridge transaction", "bridge_tx"),
                      ("Withdrawal event message", "withdrawal_message"), ("Event block hash", "block_hash")):
        lines.append(f"- {name}: {code(source.get(key))}.")
    lines += ["", "## Arbitrum Sepolia", "", f"- Evidence: {dest_mode}."]
    if wanted:
        asset = {1: "NACKL", 3: "USDC"}.get(wanted.get("token_id"), "Unknown token")
        lines += [f"- Expected: {code(wanted.get('amount_raw'))} base units of {asset}.",
                  f"- Expected recipient: {code(wanted.get('recipient'))}."]
    if report.get("checked_range"):
        lo, hi = report["checked_range"]
        lines.append(f"- Search window: blocks {number(lo)} through {number(hi)}, inclusive.")
    coverage = report.get("automatic_search")
    if coverage:
        lines.append(f"- Destination head at start: {number(coverage.get('destination_head'))}.")
        if report.get("checked_range") and coverage.get("next_unchecked_block") is not None:
            lines.append(f"- Search did not reach that head. Next unchecked block: {number(coverage['next_unchecked_block'])}.")
        if not report.get("checked_range"):
            lines.append("- Automatic range was planned but verification did not complete.")
    resume = report.get("resume")
    if resume:
        lines.append(f"- Previous scan ended at block {number(resume.get('previous_end'))}.")
        lines.append(f"- Checkpoint: {code(resume.get('state'))}.")
        if resume.get("state") == "block_changed_restart_automatic_scan":
            next_step = "The saved block changed. Start a fresh read-only automatic scan. Do not send another withdrawal."
    if report.get("resume_checkpoint"):
        lines.append("- This packet can be used to continue a read-only scan.")
    if payout:
        tx = payout.get("tx")
        label = code(tx)
        if report.get("destination_evidence") == "rpc" and isinstance(tx, str) and re.fullmatch(r"0x[0-9a-f]{64}", tx):
            label = f"[View destination transaction](https://sepolia.arbiscan.io/tx/{tx}) ({code(tx)})"
        lines += [f"- Destination transaction: {label}.",
                  f"- Log index: {number(payout.get('log_index'))}; payout block: {number(payout.get('height'))}.",
                  f"- Payout block hash: {code(payout.get('block_hash'))}.",
                  f"- RPC says canonical: {'yes' if payout.get('canonical') is True else 'not established'}.",
                  f"- RPC finalized height: {number(payout.get('finalized_height_at_check'))}."]
    if "destination_corroboration" in report:
        corr=report["destination_corroboration"]
        lines += ["", "## Two-provider check", "",
                  f"- Destination result: {code(corr.get('status'))}.",
                  f"- Full observation: {code(report.get('end_to_end_observation'))}."]
        for provider in ("publicnode","arbitrum"):
            state=corr.get("provider_statuses",{}).get(provider)
            if state:
                lines += [f"- {provider}: {code(state)}."]
    credit = report.get("token_credit")
    if credit:
        lines += ["", "## Token credit in the same receipt", "",
                  f"- Asset: {code(credit.get('asset'))}; token contract: {code(credit.get('token_contract'))}.",
                  f"- ERC-20 evidence: {code(credit.get('status'))}."]
        transfer = credit.get("transfer")
        if transfer:
            lines += [f"- Transfer log {number(transfer.get('log_index'))}: {code(transfer.get('amount_raw'))} base units.",
                      f"- From {code(transfer.get('sender'))} to {code(transfer.get('recipient'))}."]
            if payout.get("finalized") is not True:
                lines.append("- This receipt was not reported finalized.")
        elif payout.get("finalized") is True:
            next_step = ("The Bridge event is finalized, but this report did not establish the ERC-20 credit. "
                         "Ask support to inspect the receipt. Do not retry the withdrawal.")
    lines.append("")
    for name in ("reason", "finality_note"):
        if name in report:
            lines.append(f"- Note: {code(report[name])}.")
    lines += ["", "## Next step", "", next_step,
              "", "## What this does not prove", "",
              "Destination amount, token and recipient can match the source event fields. "
              "This packet does not independently derive a nullifier or prove the Shellnet-to-Arbitrum link. "
              "The SHA-256 manifest checks file consistency, not authenticity or chain state. "
              "Share only if you intend to disclose the public transaction IDs and recipient.", ""]
    return "\n".join(lines)


def write_bundle(path, report):
    safe = public_report(report)
    payload = {"support.md": markdown(safe).encode(), "evidence.json": json_bytes(safe)}
    payload[MANIFEST] = json_bytes({"version": VERSION, "algorithm": "SHA-256",
                                    "files": {name: digest(raw) for name, raw in payload.items()}})
    path.mkdir(exist_ok=False)
    created = []
    try:
        for name, raw in payload.items():
            f = path / name
            with f.open("xb") as file:
                created.append(f)
                file.write(raw)
    except OSError:
        for f in reversed(created):
            f.unlink(missing_ok=True)
        try:
            path.rmdir()
        except OSError:
            pass
        raise


def verified_files(path):
    if not path.is_dir() or path.is_symlink():
        raise ValueError("bundle must be a directory, not a link")
    manifest = json.loads(read_small(path / MANIFEST), object_pairs_hook=unique_pairs)
    if (not isinstance(manifest, dict) or set(manifest) != {"version", "algorithm", "files"}
            or not isinstance(manifest["version"], str) or manifest["version"] not in READABLE_VERSIONS or manifest["algorithm"] != "SHA-256"
            or not isinstance(manifest["files"], dict) or set(manifest["files"]) != set(RELEASE_FILES)):
        raise ValueError("unsupported or malformed manifest")
    if {item.name for item in path.iterdir()} != set(RELEASE_FILES) | {MANIFEST}:
        raise ValueError("unexpected or missing files")
    files = {name: read_small(path / name) for name in RELEASE_FILES}
    for name, raw in files.items():
        if digest(raw) != manifest["files"][name]:
            raise ValueError(f"SHA-256 mismatch: {name}")
    return files


def verify_bundle(path):
    verified_files(path)
    return {"status": "integrity_ok", "files": list(RELEASE_FILES), "authenticity_verified": False}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=["verify"])
    parser.add_argument("directory", type=Path)
    a = parser.parse_args()
    try:
        print(json.dumps(verify_bundle(a.directory), sort_keys=True))
    except (ValueError, OSError) as exc:
        print(json.dumps({"status": "integrity_failed", "reason": str(exc)}))
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
