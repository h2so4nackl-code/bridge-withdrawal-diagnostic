import unittest
from unittest.mock import patch

from bridge_casebook import conclusion, replay, source_values, SourceReplay, SCHEMA
from bridge_transport import QUERY_FIELDS
from test_corroborate import comparison_document
from test_tracker import SOURCE, FORWARD, BRIDGE, EVENT, graph, RECIPIENT
from tracker import Invalid

EXPECTED={"recipient":RECIPIENT,"amount_raw":"123","token_id":3}


def fixture_document():
    rows=graph()
    messages=sorted(QUERY_FIELDS["message"])
    path=[
        ("transaction",SOURCE,QUERY_FIELDS["transaction"]),
        ("message",FORWARD,next(x for x in messages if "dst_transaction" in x)),
        ("transaction",BRIDGE,QUERY_FIELDS["transaction"]),
        ("message",EVENT,next(x for x in messages if "src_transaction" in x)),
    ]
    doc={"schema":SCHEMA,"scope":"Shellnet to Arbitrum Sepolia, Bridge v0.10.0","shellnet_tx":SOURCE,
         "recorded_at_utc":"2026-12-11T00:00:00+00:00","destination_observations":comparison_document(),
         "shellnet_observations":[{"field":f,"hash":h,"selection":s,"result":rows[h]} for f,h,s in path]}
    source,expected=source_values(SOURCE,SourceReplay(doc["shellnet_observations"]),None,None)
    doc["conclusion"]=conclusion(source,expected,doc["destination_observations"])
    return doc


def decode_fixture(raw, metadata):
    metadata["timestamp"]=1797014029
    return dict(EXPECTED)


class Casebook(unittest.TestCase):
    def setUp(self):
        stub=patch("bridge_casebook.decode_native",side_effect=decode_fixture)
        self.decoder=stub.start()
        self.addCleanup(stub.stop)

    def test_complete_replay_is_offline_and_no_new_proof_claim(self):
        d=fixture_document()
        with patch("bridge_casebook.shellnet_query") as source, patch("bridge_casebook.capture_comparison") as dest:
            v=replay(d,None,None)
        self.assertEqual(v["status"],"source_and_destination_observations_reproduced")
        self.assertFalse(v["independent_source_to_destination_proof"])
        self.assertFalse(v["rpc_authenticity_verified"])
        source.assert_not_called()
        dest.assert_not_called()

    def test_source_rows_out_of_order_are_refused(self):
        d=fixture_document()
        d["shellnet_observations"].reverse()
        with self.assertRaisesRegex(Invalid,"query scope"):
            replay(d,None,None)

    def test_source_row_replaced_with_another_identity_is_refused(self):
        d=fixture_document()
        d["shellnet_observations"][2]["result"]["id"]="d"*64
        with self.assertRaisesRegex(Invalid,"transaction response identity"):
            replay(d,None,None)

    def test_completed_case_rejects_missing_observation(self):
        d=fixture_document()
        d["shellnet_observations"].pop()
        with self.assertRaisesRegex(Invalid,"four"):
            replay(d,None,None)

    def test_edited_case_report_is_refused_even_without_a_checksum(self):
        d=fixture_document()
        d["conclusion"]["expected"]["amount_raw"]="124"
        with self.assertRaisesRegex(Invalid,"conclusion differs"):
            replay(d,None,None)

    def test_decoded_amount_must_match_destination_exactly(self):
        d=fixture_document()
        def diff(raw,metadata):
            return decode_fixture(raw,metadata) | {"amount_raw":"124"}
        self.decoder.side_effect=diff
        with self.assertRaisesRegex(Invalid,"do not select exactly one"):
            replay(d,None,None)

    def test_edited_provider_diagnosis_is_refused(self):
        d=fixture_document()
        d["destination_observations"]["sources"][0]["diagnosis"]["status"]="receipt_not_observed"
        with self.assertRaisesRegex(Invalid,"provider diagnosis differs"):
            replay(d,None,None)
