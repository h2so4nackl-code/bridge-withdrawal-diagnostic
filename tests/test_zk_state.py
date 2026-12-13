from copy import deepcopy
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path
import unittest

from bridge_evm_inclusion import load
from bridge_zk_offline import PINNED_BLOCK
from bridge_zk_state import verify_state
from tracker import Invalid

ROOT=Path(__file__).resolve().parents[1]
RT=load(ROOT/"examples/nackl-zk-runtime.json")
SNAP=load(ROOT/"examples/nackl-zk-state-snapshot.json")
HASH="0x1d02875848322d28e52fe6d0a56a9f80e12f1eabecfd3e65b93c59579a830c85"

def available():
    try:
        return version("py-evm")=="0.12.1b1" and version("trie")=="4.0.0"
    except PackageNotFoundError:
        return False

class StateProof(unittest.TestCase):
    def test_require_checkpoint_for_separate_block(self):
        with self.assertRaisesRegex(Invalid,"independently obtained"):
            verify_state(RT,SNAP)
        with self.assertRaisesRegex(Invalid,"different block"):
            verify_state(RT,SNAP,PINNED_BLOCK)

    def test_reject_modified_state_root(self):
        bad=deepcopy(SNAP)
        bad["block"]["stateRoot"]="0x"+"33"*32
        with self.assertRaisesRegex(Invalid,"header hash mismatch"):
            verify_state(RT,bad,HASH)

    def test_require_all_four_proofs(self):
        bad=deepcopy(SNAP)
        del bad["accounts"]["bridge"]
        with self.assertRaisesRegex(Invalid,"all four"):
            verify_state(RT,bad,HASH)

    @unittest.skipUnless(available(),"optional EVM dependencies not installed")
    def test_real_snapshot_wiring(self):
        result=verify_state(RT,SNAP,HASH)
        self.assertEqual(result["block_height"],337001459)
        self.assertEqual(result["status"],"snapshot_verifier_wiring_authenticated")
        self.assertFalse(result["payout_block_state_authenticated"])
        self.assertFalse(result["independent_chain_consensus_verification"])
        self.assertEqual(len(result["account_code_hashes"]),4)

    @unittest.skipUnless(available(),"optional EVM dependencies not installed")
    def test_change_account_proof(self):
        bad=deepcopy(SNAP)
        bad["accounts"]["adapter"]["accountProof"].pop(0)
        with self.assertRaisesRegex(ValueError,"under the supplied state root"):
            verify_state(RT,bad,HASH)

    @unittest.skipUnless(available(),"optional EVM dependencies not installed")
    def test_authentication_catches_changed_bridge_code(self):
        bad=deepcopy(SNAP)
        bad["bridge_code"]="0x6000"
        with self.assertRaisesRegex(Invalid,"runtime bytecode differs"):
            verify_state(RT,bad,HASH)

    @unittest.skipUnless(available(),"optional EVM dependencies not installed")
    def test_response_metadata_is_checked_against_trie_leaf(self):
        bad=deepcopy(SNAP)
        bad["accounts"]["adapter"]["nonce"]="0xb"
        with self.assertRaisesRegex(Invalid,"fields disagree"):
            verify_state(RT,bad,HASH)
