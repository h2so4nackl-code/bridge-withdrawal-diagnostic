from html.parser import HTMLParser
import re
import unittest

from bridge_report import CSS, SCRIPT, hash_tag, render
from tracker import Invalid

HASH = "0x" + "1"*64


def example(fixture=False):
    return {"scope":"Arbitrum Sepolia Bridge v0.10.0, destination only",
            "shellnet_checked":False,"fixture_mode":fixture,"rows":[
                {"destination_tx":HASH,"classification":"receipt_not_observed"},
                {"destination_tx":"0x"+"2"*64,"classification":"finalized_with_token_credit",
                 "payouts":[{"token_id":1,"log_index":1,"recipient":"0x"+"1"*40,"amount_raw":"10000000",
                             "token_credit":{"status":"observed_in_receipt","transfer":{"log_index":0}}}]}]}


class Meta(HTMLParser):
    def __init__(self):
        super().__init__()
        self.policy=""
    def handle_starttag(self,tag,attrs):
        attrs=dict(attrs)
        if tag=="meta" and attrs.get("http-equiv")=="Content-Security-Policy":
            self.policy=attrs["content"]


class Html(unittest.TestCase):
    def test_receipt_not_observed_never_becomes_failed(self):
        r=render(example())
        self.assertIn("Receipt not observed",r)
        self.assertIn("A missing receipt is not a failed withdrawal",r)
        self.assertIn("Shellnet source was not checked",r)

    def test_filters_and_individual_credit_evidence(self):
        r=render(example())
        self.assertEqual(len(re.findall(r"<details ",r)),2)
        self.assertIn('data-status="confirmed"',r)
        self.assertIn('data-status="missing"',r)
        self.assertIn("Token transfer log: 0",r)

    def test_report_contains_no_remote_script_or_style(self):
        r=render(example())
        m=Meta(); m.feed(r)
        self.assertIn("connect-src 'none'",m.policy)
        self.assertIn("sha256-"+hash_tag(SCRIPT),m.policy)
        self.assertIn("sha256-"+hash_tag(CSS),m.policy)
        self.assertNotRegex(r,r"<(?:script|link)[^>]*(?:src|href)=(?:[\x22\x27])https?:")

    def test_fixture_has_no_transaction_links(self):
        r=render(example(True))
        self.assertIn("Simulation only",r)
        self.assertNotIn("https://sepolia.arbiscan.io",r)

    def test_unknown_text_cannot_inject_markup(self):
        d=example()
        d["rows"][0]["issue_code"]='<img src=x onerror="alert(1)">'
        d["rows"][1]["payouts"][0]["recipient"]='</code><script>alert(1)</script>'
        r=render(d)
        self.assertNotIn("<img",r)
        self.assertNotIn("<script>alert",r)
        self.assertIn("&lt;img",r)

    def test_invalid_hash_cannot_be_a_link(self):
        d=example()
        d["rows"][0]["destination_tx"]="javascript:alert(1)"
        with self.assertRaises(Invalid):
            render(d)
