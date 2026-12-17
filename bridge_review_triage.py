"""Turn saved withdrawal review packages into an offline operator work queue."""
import argparse
import json
from pathlib import Path
import sys

from bridge_review_batch import MAX_ITEMS, SCOPES, batch

PLAYBOOK = {
    "file_missing": ("file", "Locate or copy the saved review package."),
    "file_unreadable": ("file", "Check that the saved package is a readable regular file."),
    "input_limit_exceeded": ("file", "Check package size or split this run into smaller batches."),
    "malformed_package": ("package", "Regenerate JSON from the original saved evidence."),
    "replay_failed": ("package", "Review the package locally using the pinned verifier and dependencies."),
    "state": ("evidence", "Request saved verifier-state evidence for the exact payout block; a later snapshot does not match."),
    "origin": ("evidence", "Request the saved Shellnet case and origin observation; this does not independently link the chains."),
}
ORDER = tuple(PLAYBOOK)


def make_queue(result):
    groups = {key: [] for key in ORDER}
    repeats = []
    clear = []
    for row in result["items"]:
        index = row["item"]
        if "repeated_from" in row:
            repeats.append({"item": index, "first_item": row["repeated_from"]})
            continue
        if row["status"] == "invalid":
            groups[row["reason"]].append(index)
        elif row["status"] == "incomplete":
            for key in row["missing_required_scope"]:
                groups[key].append(index)
        else:
            clear.append(index)
    return {
        "schema": "bridge-withdrawal-operator-queue-v1",
        "summary": result["summary"],
        "required_optional_scopes": result["required_optional_scopes"],
        "work": [{"code": key, "stage": PLAYBOOK[key][0], "next_step": PLAYBOOK[key][1],
                  "items": groups[key]} for key in ORDER if groups[key]],
        "no_followup_for_selected_scope": clear,
        "repeated_inputs": repeats,
        "independent_source_to_destination_proof": False,
        "independent_chain_consensus_verification": False,
        "transaction_submitted": False,
    }


def main():
    parser = argparse.ArgumentParser(prog=sys.argv[0] + " triage", description=__doc__)
    parser.add_argument("packages", nargs="+", type=Path)
    scope = parser.add_mutually_exclusive_group()
    scope.add_argument("--require", action="append", choices=sorted(SCOPES), default=[],
                       help="select which optional scope to require; by default require both")
    scope.add_argument("--destination-only", action="store_true")
    parser.add_argument("--output", type=Path, help="write JSON to a new file without overwriting")
    args = parser.parse_args()
    if len(args.packages) > MAX_ITEMS:
        parser.error(f"at most {MAX_ITEMS} packages are allowed")
    required = [] if args.destination_only else args.require or list(SCOPES)
    result = make_queue(batch(args.packages, required))
    payload = json.dumps(result, indent=2, sort_keys=True) + "\n"
    try:
        if args.output is not None:
            with args.output.open("xb") as f:
                f.write(payload.encode("utf-8"))
    except OSError:
        print(json.dumps({"status": "not_written", "reason": "output_unavailable"}, sort_keys=True))
        return 2
    print(payload, end="")
    return 2 if result["summary"]["invalid"] else 3 if result["summary"]["incomplete"] else 0
