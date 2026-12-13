from contextlib import redirect_stdout
from copy import deepcopy
from importlib.metadata import PackageNotFoundError, version
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from bridge_evm_inclusion import load
from bridge_state_import import assemble, import_verified, main, responses
from tracker import Invalid, Unavailable

ROOT=Path(__file__).resolve().parents[1]
RT=ROOT/"examples/nackl-zk-runtime.json"
SOURCE=ROOT/"examples/recent-state-rpc-test-responses.json"
BATCH=load(SOURCE)
SNAP=load(ROOT/"examples/nackl-zk-live-capture.json")
HASH=SNAP["block"]["hash"]

def available():
    try: return version("py-evm")=="0.12.1b1"
    except PackageNotFoundError: return False

class StateImport(unittest.TestCase):
    def test_batch_and_separate_files_have_same_identity(self):
        self.assertEqual(responses([BATCH]),responses(list(reversed(BATCH))))
        self.assertEqual(assemble([BATCH],historical=False),SNAP)

    def test_no_substitution_in_historical_mode(self):
        with self.assertRaisesRegex(Invalid,"different block"):
            assemble([BATCH])

    def test_many_responses_and_aliases_do_not_pass(self):
        with self.assertRaisesRegex(Invalid,"duplicate RPC response ID"):
            responses([BATCH,BATCH[0]])
        with self.assertRaisesRegex(Invalid,"missing RPC responses"):
            responses([BATCH[:-1]])
        b=deepcopy(BATCH)
        b[0]["id"]=True
        with self.assertRaisesRegex(Invalid,"invalid RPC response identity"):
            responses([b])

    def test_accounts_cannot_be_swapped(self):
        b=deepcopy(BATCH)
        a,c=[next(x for x in b if x["id"]==i) for i in (3,4)]
        a["result"],c["result"]=c["result"],a["result"]
        with self.assertRaisesRegex(Invalid,"wrong address"):
            assemble([b],historical=False)

    def test_rpc_error_report_does_not_repeat_provider_text(self):
        b=deepcopy(BATCH)
        b[0].pop("result")
        b[0]["error"]={"code":-32000,"message":"historical state missing; secret endpoint"}
        with self.assertRaisesRegex(Unavailable,r"^RPC response 7: historical_trie_unavailable$"):
            responses([b])

    def test_snapshot_cannot_be_combined_with_original_zk(self):
        with self.assertRaisesRegex(Invalid,"cannot attach a snapshot"):
            import_verified(load(RT),[BATCH],capsule={},snapshot_hash=HASH)

    @unittest.skipUnless(available(),"optional EVM not installed")
    def test_actual_eip1186_snapshot_batch_and_local_wiring(self):
        with patch("socket.socket.connect",side_effect=AssertionError("network not allowed")):
            evidence,result=import_verified(load(RT),[BATCH],snapshot_hash=HASH)
        self.assertEqual(evidence,SNAP)
        self.assertEqual(result["status"],"snapshot_import_verified")
        self.assertFalse(result["state"]["payout_block_state_authenticated"])

    def test_wrong_block_leaves_no_evidence_file(self):
        with tempfile.TemporaryDirectory() as t:
            out=Path(t)/"rejected.json"
            with patch("sys.argv",["import-state",str(RT),str(out),str(SOURCE)]),redirect_stdout(io.StringIO()) as captured:
                self.assertEqual(main(),2)
            self.assertFalse(out.exists())
            self.assertEqual(json.loads(captured.getvalue())["status"],"rpc_state_not_imported")
