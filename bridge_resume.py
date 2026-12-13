"""Continue a bounded Bridge log scan from a matching canonical checkpoint."""
from bridge_scan import MAX_WINDOW, block_at
from bridge_support import verified_files
from tracker import EVM_DEPLOY, Invalid, decode, hx, require

RESUMABLE = {"matching_payout_not_observed_in_range", "matching_payout_not_observed_scan_capped",
             "no_new_destination_blocks_since_checkpoint"}


class CheckpointChanged(Invalid):
    pass


def load_checkpoint(path, source, wanted, source_ts, fixture):
    prior = decode(verified_files(path)["evidence.json"])
    require(isinstance(prior, dict) and isinstance(prior.get("status"), str) and prior["status"] in RESUMABLE,
            "only a completed search that did not find payment can be resumed")
    require(prior.get("scope") == "testnet read-only" and prior.get("fixture_mode") is fixture
            and prior.get("destination_evidence") == ("synthetic_loopback" if fixture else "rpc"),
            "checkpoint evidence mode differs")
    require(prior.get("source") == source and prior.get("expected_payout_fields") == wanted,
            "checkpoint belongs to a different source event")
    marker = prior.get("resume_checkpoint")
    require(isinstance(marker, dict) and set(marker) == {"last_scanned_block", "block_hash", "source_event_timestamp"},
            "packet has no resumable v0.5 checkpoint; restart automatic scanning")
    end = marker["last_scanned_block"]
    require(type(end) is int and EVM_DEPLOY <= end < 2**64 - 1
            and type(marker["source_event_timestamp"]) is int and marker["source_event_timestamp"] == source_ts,
            "invalid checkpoint height or source timestamp")
    if prior["status"] != "no_new_destination_blocks_since_checkpoint":
        checked = prior.get("checked_range")
        require(isinstance(checked, list) and len(checked) == 2 and type(checked[0]) is int
                and type(checked[1]) is int and EVM_DEPLOY <= checked[0] <= checked[1] == end
                and end - checked[0] < MAX_WINDOW, "checkpoint does not match checked range")
    return {"last_scanned_block": end, "block_hash": hx(marker["block_hash"], 64, "checkpoint hash", True),
            "source_event_timestamp": source_ts}


def assert_checkpoint(url, checkpoint, fixture, read=block_at):
    _, _, observed = read(url, checkpoint["last_scanned_block"], fixture)
    if observed != checkpoint["block_hash"]:
        raise CheckpointChanged("checkpoint block hash changed; restart automatic scanning")


def resume_plan(url, checkpoint, limit, fixture, read=block_at):
    require(type(limit) is int and 1 <= limit <= MAX_WINDOW, "invalid resume scan limit")
    assert_checkpoint(url, checkpoint, fixture, read=read)
    head, _, head_hash = read(url, "latest", fixture)
    end_before = checkpoint["last_scanned_block"]
    require(head >= end_before, "destination RPC head is behind checkpoint")
    if head == end_before:
        if head_hash != checkpoint["block_hash"]:
            raise CheckpointChanged("checkpoint block hash changed; restart automatic scanning")
        return {"source_event_timestamp": checkpoint["source_event_timestamp"], "destination_head": head,
                "destination_head_hash": head_hash, "planned_range": None,
                "reaches_observed_head": True, "next_unchecked_block": None}
    end = min(end_before + limit, head)
    return {"source_event_timestamp": checkpoint["source_event_timestamp"], "destination_head": head,
            "destination_head_hash": head_hash, "planned_range": [end_before + 1, end],
            "reaches_observed_head": end == head, "next_unchecked_block": end+1 if end < head else None}
