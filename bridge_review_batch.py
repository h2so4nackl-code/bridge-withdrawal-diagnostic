"""Replay a bounded list of existing Withdrawal Review packages offline."""
import argparse
import json
import os
from pathlib import Path
import stat

from bridge_review import LIMIT, digest, invalid_constant, pairs, replay
from tracker import Unavailable

BATCH_LIMIT = 64 * 1024 * 1024
MAX_ITEMS = 16
SCOPES = {"state": "historical_verifier_state", "origin": "shellnet_origin"}


def load(path, budget):
    # Nonblocking open avoids waiting on a pipe when someone supplies the
    # wrong sort of path. Only ordinary local files are eligible.
    with os.fdopen(os.open(path, os.O_RDONLY | getattr(os, "O_NONBLOCK", 0)), "rb") as f:
        info = os.fstat(f.fileno())
        if not stat.S_ISREG(info.st_mode):
            raise OSError("not a regular package file")
        if info.st_size > min(LIMIT, budget):
            raise ValueError("review input limit exceeded")
        raw = f.read(min(LIMIT, budget) + 1)
    if len(raw) > min(LIMIT, budget):
        raise ValueError("review input limit exceeded")
    return raw


def classify(result, scopes):
    present = {role: result[key]["status"] != "not_supplied" for role, key in SCOPES.items()}
    missing = [role for role in sorted(scopes) if not present[role]]
    return {"status": "incomplete" if missing else "valid", "missing_required_scope": missing,
            "payout": result["destination"]["payout"]["tx"],
            "scope": {"destination": result["destination"]["status"],
                      **{role: result[key]["status"] for role, key in SCOPES.items()}}}


def batch(paths, scopes=()):
    if not 1 <= len(paths) <= MAX_ITEMS or not set(scopes) <= SCOPES.keys():
        raise ValueError("invalid batch size or scope")
    rows = []
    seen = {}
    counts = dict(valid=0, incomplete=0, invalid=0)
    budget = BATCH_LIMIT
    for index, path in enumerate(paths, 1):
        row = {"item": index}
        stage = "read"
        try:
            raw = load(path, budget)
            budget -= len(raw)
            stage = "decode"
            package = json.loads(raw.decode("utf-8"), object_pairs_hook=pairs, parse_constant=invalid_constant)
            sha = digest(package)
            stage = "replay"
            if sha in seen:
                prior, outcome = seen[sha]
                row["repeated_from"] = prior
            else:
                try:
                    outcome = classify(replay(package), scopes)
                except (OSError, ValueError, TypeError, KeyError, AttributeError, RecursionError, Unavailable):
                    outcome = {"status": "invalid", "reason": "replay_failed"}
                seen[sha] = index, outcome
            row.update(outcome)
        except FileNotFoundError:
            row.update(status="invalid", reason="file_missing")
        except OSError:
            row.update(status="invalid", reason="file_unreadable")
        except (ValueError, TypeError, KeyError, AttributeError, RecursionError):
            row.update(status="invalid", reason={"read": "input_limit_exceeded",
                                                  "decode": "malformed_package",
                                                  "replay": "replay_failed"}[stage])
        rows.append(row)
        counts[row["status"]] += 1
    return {"schema": "bridge-withdrawal-review-batch-v1", "summary": counts, "items": rows,
            "required_optional_scopes": sorted(set(scopes)),
            "independent_source_to_destination_proof": False,
            "independent_chain_consensus_verification": False,
            "transaction_submitted": False}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("packages", nargs="+", type=Path)
    parser.add_argument("--require", action="append", choices=sorted(SCOPES), default=[],
                        help="report missing optional state or origin as incomplete")
    parser.add_argument("--format", choices=("json", "html"), default="json")
    parser.add_argument("--output", type=Path, help="write selected format to a new file, never overwrite")
    args = parser.parse_args()
    if len(args.packages) > MAX_ITEMS:
        parser.error(f"at most {MAX_ITEMS} packages are allowed")
    result = batch(args.packages, args.require)
    if args.format == "html":
        from bridge_review_html import render
        output = render(result)
    else:
        output = json.dumps(result, indent=2, sort_keys=True) + "\n"
    try:
        if args.output is not None:
            with args.output.open("xb") as f:
                f.write(output.encode("utf-8"))
    except OSError:
        print(json.dumps({"status": "not_written", "reason": "output_unavailable"}, sort_keys=True))
        return 2
    print(output, end="")
    return 2 if result["summary"]["invalid"] else 3 if result["summary"]["incomplete"] else 0
