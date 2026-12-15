"""Replay the bundled public Sepolia USDC payout and show a standalone HTML report."""
import argparse
import json
from pathlib import Path

from bridge_review import build, read, replay
from bridge_review_batch import classify
from bridge_review_html import render
from tracker import Unavailable


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, help="write the HTML to a new file without overwriting")
    args = parser.parse_args()
    fixtures = Path(__file__).resolve().parent / "examples"
    try:
        verdict = replay(build({
            "destination": read(fixtures / "usdc-destination-zk.json"),
            "runtime": read(fixtures / "nackl-zk-runtime.json"),
        }))
        row = classify(verdict, ())
        result = render({"summary": {"valid": 1, "incomplete": 0, "invalid": 0},
                         "required_optional_scopes": [], "items": [{"item": 1, **row}]})
        if args.output is not None:
            with args.output.open("xb") as f:
                f.write(result.encode("utf-8"))
        print(result, end="")
    except (OSError, ValueError, TypeError, KeyError, AttributeError, RecursionError, Unavailable):
        print(json.dumps({"status": "not_verified", "reason": "demo_replay_or_output_failed"}))
        return 2
    return 0
