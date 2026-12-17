#!/usr/bin/env python3
"""Create or replay one bounded, checksum-pinned offline review package."""
import argparse
import hashlib
import json
from pathlib import Path
import sys

import bridge_destination_zk as destination
import bridge_origin as origin
import bridge_zk_state as historical
from tracker import Unavailable, require

SCHEMA = "bridge-withdrawal-review-v1"
LIMIT = 16 * 1024 * 1024
REQUIRED = {"destination", "runtime"}
OPTIONAL = {"state", "origin_case", "origin_observation"}


def pairs(rows):
    out = {}
    for key, value in rows:
        require(key not in out, "duplicate JSON key")
        out[key] = value
    return out


def invalid_constant(_):
    raise ValueError("nonfinite JSON value")


def read(path):
    with path.open("rb") as stream:
        raw = stream.read(LIMIT + 1)
    require(len(raw) <= LIMIT, "review input exceeds 16 MiB")
    return json.loads(raw.decode("utf-8"), object_pairs_hook=pairs, parse_constant=invalid_constant)


def canonical(obj):
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=True,
                      allow_nan=False).encode("ascii")


def digest(obj):
    return hashlib.sha256(canonical(obj)).hexdigest()


def validate_roles(roles):
    require(isinstance(roles, dict) and REQUIRED <= roles.keys()
            and roles.keys() <= REQUIRED | OPTIONAL, "invalid review evidence roles")
    require(("origin_case" in roles) == ("origin_observation" in roles),
            "Shellnet origin requires both case and observation")


def build(roles):
    validate_roles(roles)
    return {"schema": SCHEMA, "evidence": roles, "sha256": {k: digest(v) for k, v in roles.items()}}


def replay(package, expected_block=None, expected_package=None):
    require(isinstance(package, dict) and set(package) == {"schema", "evidence", "sha256"}
            and package["schema"] == SCHEMA, "invalid review envelope")
    roles = package["evidence"]
    require(build(roles) == package, "review evidence checksum mismatch")
    package_digest = digest(package)
    if expected_package is not None:
        require(expected_package.lower() == package_digest, "review package differs from supplied SHA-256")

    payout = destination.verify(roles["destination"], roles["runtime"], expected_block)
    state = {"status": "not_supplied", "same_payout_block": None}
    if "state" in roles:
        # The destination header already passed offline reconstruction. This is
        # a consistency check, not an independently authenticated chain tip.
        result = historical.verify_state(roles["runtime"], roles["state"], payout["payout"]["block_hash"])
        state = {"status": "wiring_verified_against_payout_header", "same_payout_block": True,
                 "block_hash": result["block_hash"], "block_height": result["block_height"]}

    source = {"status": "not_supplied"}
    if "origin_case" in roles:
        case = roles["origin_case"]
        observed = roles["origin_observation"]
        require(isinstance(observed, dict) and set(observed) == {"schema", "block_observation", "verdict"}
                and observed["schema"] == origin.SCHEMA, "invalid Shellnet observation envelope")
        saved_payout = case["conclusion"]["payout"]
        require(saved_payout["tx"] == payout["payout"]["tx"]
                and saved_payout["block_hash"] == payout["payout"]["block_hash"]
                and saved_payout["nullifier_observed_on_destination"] == payout["nullifier"],
                "Shellnet case records a different destination payout")
        result = origin.locate(origin.origin_from_case(case), observed["block_observation"])
        require(canonical(result) == canonical(observed["verdict"]), "Shellnet observation differs from replay")
        source = {"status": result["status"], "recorded_destination_reference_matches": True,
                  "source_message": result["source"]["withdrawal_message"]}

    return {"status": "supplied_checks_replayed", "canonical_package_sha256": package_digest,
            "supplied_package_digest_matched": expected_package is not None,
            "destination": payout, "historical_verifier_state": state, "shellnet_origin": source,
            "independent_source_to_destination_proof": False,
            "independent_chain_consensus_verification": False,
            "transaction_submitted": False}


def main():
    if len(sys.argv) > 1 and sys.argv[1] == "triage":
        from bridge_review_triage import main as triage_main
        sys.argv.pop(1)
        return triage_main()
    if len(sys.argv) > 1 and sys.argv[1] == "demo":
        from bridge_review_demo import main as demo_main
        sys.argv.pop(1)
        return demo_main()
    if len(sys.argv) > 1 and sys.argv[1] == "batch":
        from bridge_review_batch import main as batch_main
        sys.argv.pop(1)
        return batch_main()
    if len(sys.argv) > 1 and sys.argv[1] in {"report", "compare"}:
        from bridge_review_output import main as output_main
        return output_main()
    parser = argparse.ArgumentParser(description=__doc__, epilog="Also available: report, compare, batch, demo, and triage (use each with --help).")
    subs = parser.add_subparsers(dest="action", required=True)
    pack = subs.add_parser("pack", help="replay evidence and write a new package")
    pack.add_argument("destination", type=Path)
    pack.add_argument("runtime", type=Path)
    pack.add_argument("output", type=Path)
    for name in sorted(OPTIONAL):
        pack.add_argument("--" + name.replace("_", "-"), type=Path)
    verify = subs.add_parser("verify", help="independently replay a saved package")
    verify.add_argument("package", type=Path)
    verify.add_argument("--expected-package-sha256")
    for p in (pack, verify):
        p.add_argument("--expected-block-hash")
    a = parser.parse_args()
    try:
        if a.action == "pack":
            roles = {k: read(getattr(a, k)) for k in REQUIRED | OPTIONAL if getattr(a, k)}
            package = build(roles)
            raw = canonical(package) + b"\n"
            require(len(raw) <= LIMIT, "review output exceeds 16 MiB")
            result = replay(package, a.expected_block_hash)
            with a.output.open("xb") as stream:
                stream.write(raw)
        else:
            result = replay(read(a.package), a.expected_block_hash, a.expected_package_sha256)
        print(json.dumps(result, indent=2, sort_keys=True))
    except (OSError, ValueError, TypeError, KeyError, AttributeError, RecursionError, Unavailable) as error:
        print(json.dumps({"status": "not_verified", "reason": str(error)}))
        return 2
    return 0
