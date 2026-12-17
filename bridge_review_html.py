"""Portable, escaped, no-script HTML for offline withdrawal review results."""
from html import escape


def render(result):
    def cell(value):
        return "<td>" + escape(str(value), quote=True) + "</td>"

    counts = result["summary"]
    rows = []
    for row in result["items"]:
        scope = row.get("scope", {})
        details = []
        if row.get("missing_required_scope"):
            details.append("Missing required scope: " + ", ".join(row["missing_required_scope"]))
        if row.get("reason"):
            details.append(row["reason"])
        if row.get("repeated_from"):
            details.append(f"Repeat of item {row['repeated_from']}")
        rows.append("<tr>" + "".join(cell(x) for x in (
            row["item"], row["status"], row.get("payout", "—"), scope.get("destination", "—"),
            scope.get("state", "—"), scope.get("origin", "—"), "; ".join(details) or "—",
        )) + "</tr>")
    required = ", ".join(result.get("required_optional_scopes", [])) or "none"
    title = "Bridge Withdrawal Review v5.0.0"
    return "\n".join((
        "<!doctype html>", '<html lang="en"><head><meta charset="utf-8">',
        '<meta name="viewport" content="width=device-width, initial-scale=1">',
        '<meta http-equiv="Content-Security-Policy" content="default-src \'none\'; style-src \'unsafe-inline\'">',
        "<title>" + title + "</title>",
        "<style>body{font:1rem system-ui,sans-serif;margin:2rem;color:#17233c;background:#f8fafc}"
        "main{max-width:90rem;margin:auto}table{border-collapse:collapse;width:100%;background:#fff}"
        "th,td{text-align:left;vertical-align:top;padding:.65rem;border:1px solid #cbd5e1;overflow-wrap:anywhere}"
        "th{background:#e2e8f0}.table{overflow-x:auto}caption{text-align:left;padding:.6rem 0}"
        "</style></head><body><main>",
        "<h1>" + title + "</h1>",
        "<p>Testnet only: Shellnet → Arbitrum Sepolia.</p>",
        "<p>Valid: " + escape(str(counts["valid"])) + " · Incomplete: "
        + escape(str(counts["incomplete"])) + " · Invalid: " + escape(str(counts["invalid"])) + "</p>",
        "<p>Required optional scopes: " + escape(required) + ".</p>",
        '<div class="table"><table><caption>Offline package replay results, in input order</caption>',
        '<thead><tr><th scope="col">Item</th><th scope="col">Result</th><th scope="col">Public payout ID</th>'
        '<th scope="col">Sepolia ZK and credit</th><th scope="col">Historical verifier state</th>'
        '<th scope="col">Shellnet origin observation</th><th scope="col">Notes</th></tr></thead><tbody>',
        *rows,
        "</tbody></table></div>",
        "<p>A destination check is not independent chain consensus or an independent "
        "Shellnet-to-Sepolia proof. An origin observation only replays reported Shellnet evidence. "
        "Missing historical state or origin is not a failed transfer.</p>",
        "<p>No transaction submitted. This file contains no raw evidence or local paths.</p>",
        "</main></body></html>", "",
    ))
