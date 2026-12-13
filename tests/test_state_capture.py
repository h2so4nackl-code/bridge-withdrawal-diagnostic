from contextlib import redirect_stdout
from copy import deepcopy
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from bridge_evm_inclusion import load
from bridge_state_capture import CASES, PINNED_BLOCK, TAG, capture, endpoint, error_kind, main, reader, save_new
from tracker import Invalid, Unavailable

ROOT=Path(__file__).resolve().parents[1]
RT=ROOT/"examples/nackl-zk-runtime.json"
BLOCK=load(ROOT/"examples/nackl-sepolia-inclusion.json")["block"]
LATER=load(ROOT/"examples/nackl-zk-state-snapshot.json")

def fake_archive(method,args):
    if method=="eth_chainId": return "0x66eee"
    if method=="eth_getBlockByNumber":
        assert args==[TAG,False]
        return BLOCK
    if method=="eth_getProof":
        assert args[1:]==[[],TAG]
        return deepcopy(LATER["accounts"][next(k for k,v in CASES.items() if v==args[0])])
    if method=="eth_getCode":
        assert args==[CASES["bridge"],TAG]
        return LATER["bridge_code"]
    raise AssertionError(method)

class StateCapture(unittest.TestCase):
    def test_exact_read_only_queries_and_validation_before_export(self):
        calls=[]
        def read(m,p):
            calls.append((m,p))
            return fake_archive(m,p)
        def verify(runtime,e,h):
            self.assertEqual(h,PINNED_BLOCK)
            self.assertEqual(set(e["accounts"]),set(CASES))
            self.assertNotIn("transactions",e["block"])
            return {"payout_block_state_authenticated":True}
        e,v=capture(load(RT),read,verify)
        self.assertEqual([x[0] for x in calls],["eth_chainId","eth_getBlockByNumber",*[ "eth_getProof"]*4,
                         "eth_getCode","eth_getBlockByNumber"])
        self.assertTrue(v["payout_block_state_authenticated"])

    def test_recent_header_is_rejected_before_fetching_proofs(self):
        def read(m,p):
            return "0x66eee" if m=="eth_chainId" else LATER["block"] if m=="eth_getBlockByNumber" else self.fail(m)
        with self.assertRaisesRegex(Invalid,"different block"):
            capture(load(RT),read)

    def test_recent_proofs_fail_on_real_payout_header(self):
        try:
            import trie
        except ImportError:
            self.skipTest("optional trie package is not installed")
        with self.assertRaisesRegex(ValueError,"under the supplied state root"):
            capture(load(RT),fake_archive)

    def test_chain_mismatch_stops_after_first_request(self):
        with self.assertRaisesRegex(Invalid,"not Arbitrum Sepolia"):
            capture(load(RT),lambda m,p: "0x1" if m=="eth_chainId" else self.fail(m))

    def test_output_is_atomic_and_does_not_replace(self):
        with tempfile.TemporaryDirectory() as t:
            p=Path(t)/"out.json"
            self.assertEqual(len(save_new(p,{"a":"b"})),64)
            with self.assertRaises(FileExistsError): save_new(p,{"a":"different"})
            self.assertEqual(json.loads(p.read_bytes()),{"a":"b"})
            self.assertEqual(list(Path(t).iterdir()),[p])

    def test_unavailable_leaves_no_evidence(self):
        with tempfile.TemporaryDirectory() as t:
            p=Path(t)/"out.json"
            with patch("bridge_state_capture.reader",side_effect=Unavailable("historical_trie_unavailable")), \
                 patch("sys.argv",["capture",str(RT),str(p)]), redirect_stdout(io.StringIO()) as out:
                self.assertEqual(main(),2)
            self.assertFalse(p.exists())
            self.assertEqual(json.loads(out.getvalue())["reason"],"historical_trie_unavailable")

    def test_only_read_methods_and_tls_endpoint(self):
        for url in ("http://example.org","https://u:pw@example.org","https://example.org:8443","https://example.org/#key"):
            with self.assertRaises(Invalid): endpoint(url)
        with self.assertRaises(Invalid):
            reader("https://example.org/path/api-key")("eth_sendRawTransaction",[])

    def test_provider_error_is_classified_without_echoing_credentials(self):
        self.assertEqual(error_kind({"code":-32000,"message":"historical state 123 is not available"}),
                         "historical_trie_unavailable")
        self.assertEqual(error_kind({"code":-32602,"message":"personal token [SECRET]"}),"authentication_required")
