"""Bind a provider comparison to the exact destination event in a diagnostic."""
CORE = ("tx","block_hash","height","log_index","recipient","token_id","amount_raw",
        "nullifier_observed_on_destination")


def summary_for_expected_payout(raw, primary):
    conclusion=raw["comparison"]
    result={"status":conclusion["status"],"provider_statuses":conclusion["provider_statuses"],
            "matches_diagnostic_payout":False}
    if conclusion["status"]!="both_confirm_finalized_credit":
        return result
    expected=tuple(primary.get(k) for k in CORE)
    for source in raw["sources"]:
        matches=[evt for evt in source["diagnosis"].get("payouts",[])
                 if tuple(evt.get(k) for k in CORE)==expected
                 and evt.get("token_credit",{}).get("status")=="observed_in_receipt"]
        if len(matches)!=1:
            result["status"]="providers_agree_on_different_event"
            return result
    result["matches_diagnostic_payout"]=True
    return result


def compare_selected_payout(primary, client):
    # Lazy import keeps the source and destination entry points independent.
    from bridge_corroborate import capture_comparison, curl_transport, replay_comparison
    raw=capture_comparison(primary["tx"],curl_transport if client=="curl" else None)
    replay_comparison(raw)
    return summary_for_expected_payout(raw,primary)
