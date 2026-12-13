from contextlib import redirect_stdout, redirect_stderr
from copy import deepcopy
import io
import json
from pathlib import Path
import unittest
from unittest.mock import patch

import bridge_diagnose
from bridge_case import summary_for_expected_payout
from bridge_transport import QUERY_FIELDS, shellnet_query
from test_corroborate import comparison_document
from test_tracker import PAYOUT
from tracker import SHELL, Invalid

ROOT=Path(__file__).resolve().parents[1]
SNAPSHOT=ROOT/"examples"/"shellnet-nackl-snapshot.json"
SRC="3c7514b73110af1e6b7af758978c7d1cfc71f9b0c19de927cc76428d0a26485b"
WANTED={"recipient":"0x"+"1"*40,"token_id":1,"amount_raw":"10000000"}


class SourceTransport(unittest.TestCase):
    def test_exact_lookup_uses_only_allowed_hostname(self):
        with patch("bridge_transport.curl_json",return_value={"data":{"blockchain":{"transaction":{"id":SRC}}}}) as get:
            r=shellnet_query(SHELL,"transaction",SRC,QUERY_FIELDS["transaction"],False)
            self.assertEqual(r["id"],SRC)
            self.assertEqual(get.call_args.args[0],SHELL)
            self.assertEqual(get.call_args.args[2],{SHELL})

    def test_unknown_selection_and_hosts_never_call_transport(self):
        with patch("bridge_transport.curl_json") as get:
            for host, field, sel in [("https://mainnet.ackinacki.org/graphql","transaction",QUERY_FIELDS["transaction"]),
                                     (SHELL,"mutation","id"),(SHELL,"transaction","id nested query")]:
                with self.assertRaises(Invalid):
                    shellnet_query(host,field,SRC,sel,False)
            get.assert_not_called()

    def test_rpc_refusal_cannot_be_mistaken_for_not_observed(self):
        with patch("bridge_transport.curl_json",return_value={"errors":[{"message":"refused"}]}):
            with self.assertRaisesRegex(Invalid,"refused"):
                shellnet_query(SHELL,"transaction",SRC,QUERY_FIELDS["transaction"],False)


class EventBinding(unittest.TestCase):
    def test_exact_diagnostic_event_is_confirmed(self):
        d=comparison_document()
        p=d["sources"][0]["diagnosis"]["payouts"][0]
        self.assertTrue(summary_for_expected_payout(d,p)["matches_diagnostic_payout"])

    def test_same_amount_and_recipient_but_different_nullifier_does_not_bind(self):
        d=comparison_document()
        p=deepcopy(d["sources"][0]["diagnosis"]["payouts"][0])
        p["nullifier_observed_on_destination"]="0x"+"3"*64
        r=summary_for_expected_payout(d,p)
        self.assertFalse(r["matches_diagnostic_payout"])
        self.assertEqual(r["status"],"providers_agree_on_different_event")

    def test_incomplete_provider_never_corroborates(self):
        d=comparison_document()
        d["comparison"]["status"]="only_one_usable_observation"
        self.assertFalse(summary_for_expected_payout(d,{})["matches_diagnostic_payout"])


class CombinedCli(unittest.TestCase):
    def run_cli(self,archived,canonical=True):
        args=["--source-tx",SRC,"--tvm-cli","tvm-cli","--bridge-abi","bridge.abi.json","--payout-tx",PAYOUT,
              "--corroborate","--corroboration-client","curl"]
        args+=["--shellnet-snapshot",str(SNAPSHOT)] if archived else ["--shellnet-http-client","curl"]
        def source(url, tx, fixture, proof, query=None, message_bytes=None):
            if not archived:
                self.assertIs(query,shellnet_query)
            proof["source_tx"]=tx
            message_bytes["boc"]=b"sample"
            return "withdrawal_candidate_observed"
        def payout(url, tx, cand, wanted, fixture, report):
            report["payout"]={"tx":tx,"canonical":canonical}
            return "matching_payout_finalized" if canonical else "payout_not_canonical_at_rpc"
        out=io.StringIO()
        with patch("bridge_diagnose.shellnet",side_effect=source), patch("bridge_diagnose.get_payout",side_effect=payout), patch("bridge_diagnose.check_chain"), patch("bridge_diagnose.decode_boc",return_value=WANTED), patch("bridge_diagnose.compare_selected_payout",return_value={"status":"both_confirm_finalized_credit","matches_diagnostic_payout":True}) as corr, redirect_stdout(out):
            rc=bridge_diagnose.main(args)
        self.assertEqual(rc,0 if canonical else 2)
        if canonical:
            corr.assert_called_once()
        else:
            corr.assert_not_called()
        return json.loads(out.getvalue())

    def test_live_and_archived_never_get_same_result_label(self):
        self.assertEqual(self.run_cli(False)["end_to_end_observation"],"live_decoded_source_and_two_matching_destination_rpcs")
        self.assertEqual(self.run_cli(True)["end_to_end_observation"],"two_destination_rpcs_match_source_not_live_decoded")

    def test_noncanonical_result_is_never_promoted(self):
        self.assertEqual(self.run_cli(False,False)["end_to_end_observation"],"not_corroborated")

    def test_source_only_corrobation_is_rejected(self):
        with redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as exc:
            bridge_diagnose.main(["--source-tx",SRC,"--tvm-cli","t","--bridge-abi","a","--source-only","--corroborate"])
        self.assertEqual(exc.exception.code,2)
