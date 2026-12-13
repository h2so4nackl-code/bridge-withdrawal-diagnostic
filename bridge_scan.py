"""Plan a bounded, timestamp-based Arbitrum Sepolia log search."""
from tracker import EVM_DEPLOY, hx, quantity, require, rpc

MAX_WINDOW = 20_000
CLOCK_MARGIN = 15 * 60


def block_at(url, tag, fixture, call=rpc):
    label = hex(tag) if type(tag) is int else tag
    row = call(url, "eth_getBlockByNumber", [label, False], fixture)
    require(isinstance(row, dict), "RPC block needed for automatic search is unavailable")
    num = quantity(row["number"], "block height")
    ts = quantity(row["timestamp"], "block timestamp")
    require(EVM_DEPLOY <= num < 2**64 and 0 < ts < 2**64, "invalid destination block metadata")
    require(type(tag) is not int or num == tag, "RPC returned a different block height")
    return num, ts, hx(row["hash"], 64, "block hash", True)


def plan(url, source_ts, limit, fixture, call=rpc):
    require(type(source_ts) is int and source_ts > 0, "source event timestamp is unavailable")
    require(type(limit) is int and 1 <= limit <= MAX_WINDOW, "invalid automatic scan limit")
    head, head_ts, head_hash = block_at(url, "latest", fixture, call)
    require(source_ts <= head_ts + CLOCK_MARGIN, "source event timestamp is ahead of the destination RPC clock")
    lower = max(0, source_ts - CLOCK_MARGIN)
    first, first_ts, _ = block_at(url, EVM_DEPLOY, fixture, call)
    require(first_ts <= head_ts, "destination block timestamps are inconsistent")
    if lower <= first_ts:
        start = first
    else:
        lo, hi, lo_time, hi_time = first, head, first_ts, head_ts
        for _ in range(32):
            if hi - lo <= 1:
                break
            mid = (lo + hi) // 2
            _, ts, _ = block_at(url, mid, fixture, call)
            require(lo_time <= ts <= hi_time, "destination block timestamps are inconsistent")
            if ts < lower:
                lo, lo_time = mid, ts
            else:
                hi, hi_time = mid, ts
        require(hi == lo + 1 and lo_time < lower <= hi_time, "could not locate time anchor within lookup budget")
        start = hi
    end = min(start + limit - 1, head)
    return {
        "source_event_timestamp": source_ts, "source_clock_margin_seconds": CLOCK_MARGIN,
        "destination_head": head, "destination_head_hash": head_hash,
        "planned_range": [start, end], "reaches_observed_head": end == head,
        "next_unchecked_block": end + 1 if end < head else None,
    }


def assert_head_unchanged(url, coverage, fixture, call=rpc):
    _, _, observed = block_at(url, coverage["destination_head"], fixture, call)
    require(observed == coverage["destination_head_hash"], "destination search head changed during lookup")
