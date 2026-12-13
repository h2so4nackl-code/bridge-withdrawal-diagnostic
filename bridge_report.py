#!/usr/bin/env python3
"""Render Bridge batch evidence as a local, self-contained HTML report."""
import argparse
import base64
from collections import Counter
import hashlib
from html import escape
from pathlib import Path
import re
import sys

from tracker import decode, require

TITLE = "Bridge withdrawal desk"
GROUPS = {"confirmed": "Credited", "pending": "Waiting for finality", "review": "Needs review",
          "missing": "Not observed", "other": "Other result"}
LABELS = {
    "finalized_with_token_credit": ("confirmed", "Finalized · token credit observed"),
    "finalized_with_unconfirmed_credit": ("review", "Finalized Bridge event · credit unconfirmed"),
    "destination_events_not_yet_finalized": ("pending", "Visible · not finalized yet"),
    "destination_events_finality_unknown": ("review", "Visible · finality unknown"),
    "receipt_not_observed": ("missing", "Receipt not observed"),
    "inconclusive": ("review", "RPC or evidence inconclusive"),
    "payout_not_canonical_at_rpc": ("review", "Block not canonical at RPC"),
    "not_checked_rate_limit": ("review", "Not checked · rate limit"),
    "not_checked_chain_not_verified": ("review", "Not checked · network not verified"),
    "supplied_destination_tx_reverted": ("other", "Supplied destination transaction reverted"),
    "no_bridge_payout_in_receipt": ("other", "No Bridge payout event in receipt"),
}
TX = re.compile(r"0x[0-9a-f]{64}")
CSS = """
:root{color-scheme:light;--ink:#172a2c;--muted:#516365;--line:#c9dbd9;--teal:#086253;--bg:#edf6f3}
*{box-sizing:border-box}body{margin:0;color:var(--ink);background:var(--bg);font:16px/1.53 system-ui,sans-serif}
main{width:min(100%,68rem);margin:auto;padding:clamp(1rem,4vw,3rem)}
.hero{border-bottom:1px solid var(--line);padding-bottom:1.6rem;margin-bottom:1.25rem}
.kicker{font-size:.77rem;letter-spacing:.14em;text-transform:uppercase;font-weight:800;color:var(--teal)}
h1{font-size:clamp(2rem,7vw,3.8rem);line-height:1.04;letter-spacing:-.06em;margin:.4rem 0 .65rem}
p{margin:.5rem 0}.muted{color:var(--muted)}.scope{font-weight:700}
.tiles{display:grid;grid-template-columns:repeat(auto-fit,minmax(9rem,1fr));gap:.6rem;margin:1.25rem 0}
.tile,details,.filters{background:#fff;border:1px solid var(--line);border-radius:.7rem}.tile{padding:.75rem}
.tile b{display:block;font-size:1.55rem;font-variant-numeric:tabular-nums}
.filters{display:flex;flex-wrap:wrap;gap:.8rem;margin:1.1rem 0;padding:.85rem}.filters label{flex:1 1 11rem;font-weight:650}
input,select{width:100%;margin-top:.25rem;padding:.54rem .64rem;border:1px solid #6c8180;border-radius:.35rem;background:#fff;color:var(--ink);font:inherit}
:focus-visible{outline:3px solid #1666a2;outline-offset:3px}[hidden]{display:none!important}
details{margin:.6rem 0;overflow:hidden}summary{cursor:pointer;padding:.85rem 1rem}
summary code{display:block;margin-top:.32rem;color:var(--muted)}
code{overflow-wrap:anywhere;word-break:normal;font-size:.88em}
.detail{padding:.8rem 1rem;border-top:1px solid var(--line)}
.status{font-weight:750}.confirmed .status{color:#08634b}.review .status{color:#8b4410}.pending .status{color:#1e5793}
a{color:#075b85}.info{margin:.8rem 0 0;padding:.7rem 0}article{border-top:1px solid var(--line);padding:.55rem 0}
@media print{body{background:#fff}.filters{display:none!important}details{break-inside:avoid}}
"""
SCRIPT = """
(() => {
  const filter = document.querySelector('#filter');
  const query = document.querySelector('#query');
  const rows = [...document.querySelectorAll('details[data-status]')];
  const count = document.querySelector('#count');
  document.querySelector('#controls').hidden = false;
  function refresh() {
    const term = query.value.trim().toLowerCase();
    let shown = 0;
    for (const row of rows) {
      row.hidden = !(filter.value === 'all' || filter.value === row.dataset.status)
        || !row.dataset.hash.includes(term);
      if (!row.hidden) shown++;
    }
    count.textContent = shown + ' of ' + rows.length + ' transactions shown';
    document.querySelector('#empty').hidden = shown !== 0;
  }
  filter.addEventListener('change', refresh);
  query.addEventListener('input', refresh);
  refresh();
})();
"""


def e(value):
    return escape(str(value), quote=True)


def safe_count(value):
    return str(value) if type(value) is int and value >= 0 else "not recorded"


def hash_tag(value):
    return base64.b64encode(hashlib.sha256(value.encode("utf-8")).digest()).decode("ascii")


def txn_card(row, fixture):
    tx = row.get("destination_tx")
    require(isinstance(tx, str) and TX.fullmatch(tx), "invalid report transaction hash")
    grp, label = LABELS.get(row.get("classification"), ("other", "Unclassified result"))
    examined = row.get("receipt_block", {})
    require(isinstance(examined, dict), "invalid receipt block information")
    ts = row.get("checked_at_utc") or "not recorded"
    text = [f'<details class="{grp}" data-status="{grp}" data-hash="{e(tx)}">',
            f'<summary><span class="status">{e(label)}</span><code>{e(tx)}</code></summary>',
            f'<div class="detail"><p>Checked: {e(ts)}</p>']
    if examined:
        text.append(f'<p>Receipt block: {safe_count(examined.get("height"))} · '
                    f'Finalized height: {safe_count(examined.get("finalized_height_at_check"))}</p>')
    if row.get("issue_code"):
        text.append(f'<p>Issue: <code>{e(row["issue_code"])}</code></p>')
    events = row.get("payouts", [])
    require(isinstance(events, list) and len(events) <= 48, "invalid payout count")
    for p in events:
        credit = p.get("token_credit", {})
        token = {1:"NACKL",3:"USDC"}.get(p.get("token_id"), "Unlisted token")
        text += [f'<article><b>{e(token)} · {e(p.get("amount_raw","?"))} base units</b>',
                 f'<p>Recipient: <code>{e(p.get("recipient","?"))}</code></p>',
                 f'<p>Bridge event: {safe_count(p.get("log_index"))} · '
                 f'Token credit: {e(credit.get("status","not recorded"))}</p>']
        transfer = credit.get("transfer")
        if transfer:
            text.append(f'<p>Token transfer log: {safe_count(transfer.get("log_index"))}</p>')
        text.append('</article>')
    if not fixture:
        text.append(f'<p><a rel="noreferrer noopener" href="https://sepolia.arbiscan.io/tx/{e(tx)}">Open on Arbiscan</a></p>')
    text.append('</div></details>')
    return grp, "\n".join(text)


def render(report):
    require(isinstance(report,dict) and report.get("scope") == "Arbitrum Sepolia Bridge v0.10.0, destination only"
            and report.get("shellnet_checked") is False and type(report.get("fixture_mode")) is bool,
            "expected Bridge destination batch evidence")
    rows = report.get("rows")
    require(isinstance(rows,list) and 1 <= len(rows) <= 20, "invalid batch report row count")
    cards = [txn_card(r, report["fixture_mode"]) for r in rows]
    totals = Counter(k for k,_ in cards)
    tiles = "".join(f'<div class="tile"><b>{totals[k]}</b>{e(label)}</div>' for k,label in GROUPS.items())
    options = '<option value="all">All transactions</option>'
    options += "".join(f'<option value="{k}">{e(label)}</option>' for k,label in GROUPS.items())
    policy = (f"default-src 'none'; script-src 'sha256-{hash_tag(SCRIPT)}'; style-src 'sha256-{hash_tag(CSS)}'; "
              "img-src 'none'; connect-src 'none'; base-uri 'none'; form-action 'none'")
    mode = "Simulation only" if report["fixture_mode"] else "Arbitrum Sepolia · Testnet only"
    body = "\n".join(x for _, x in cards)
    return f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="referrer" content="no-referrer"><meta http-equiv="Content-Security-Policy" content="{e(policy)}">
<title>{TITLE}</title><style>{CSS}</style></head>
<body><main><header class="hero"><p class="kicker">Acki Nacki Bridge / Support evidence</p>
<h1>{TITLE}</h1><p class="muted">{mode} · Bridge v0.10.0</p>
<p class="scope">Destination only. Shellnet source was not checked.</p>
<p class="muted">Saved results · no live requests.</p></header>
<section class="tiles" aria-label="Batch totals">{tiles}</section>
<div id="controls" class="filters" hidden><label>Show status<select id="filter">{options}</select></label>
<label>Find by hash<input id="query" type="search" maxlength="66" placeholder="Enter all or part of a hash"></label></div>
<p id="count" aria-live="polite">{len(rows)} transactions shown</p>
<p id="empty" hidden>No transactions match these filters.</p>
{body}
<p class="info muted">A missing receipt is not a failed withdrawal. This report does not verify the origin on Shellnet or the recipient's current balance.</p>
</main><script>{SCRIPT}</script></body></html>
"""


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("evidence",type=Path)
    parser.add_argument("output",type=Path)
    a = parser.parse_args()
    try:
        with a.evidence.open("rb") as f:
            raw=f.read(1024*1024+1)
        require(len(raw)<=1024*1024, "report evidence is too large")
        html=render(decode(raw))
        with a.output.open("x", encoding="utf-8", newline="") as out:
            out.write(html)
    except (OSError,ValueError,TypeError,AttributeError,KeyError) as err:
        print(f"Report not written: {err}",file=sys.stderr)
        return 2
    return 0


if __name__=="__main__":
    sys.exit(main())
