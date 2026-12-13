# Recovering the state proof for the payout block

The tool needs Sepolia **chain 421614**, block **336938079**. Generic
archive support is not sufficient. According to the
[Arbitrum archive guide](https://docs.arbitrum.io/run-a-node/more-types/run-archive-node),
historical `eth_getProof` on PathDB additionally requires retained and
indexed trie-node history covering that block. Enabling it today on a node
already past the payout does not backfill the old trie-node history.
A provider can serve historical `eth_call` while refusing historical
`eth_getProof` for exactly that reason.

Ask for confirmation that the provider can actually execute
`eth_getProof` (not only `eth_call`) on that block before paying.
The capture command uses only read methods and never writes an evidence
file unless all four proofs and the immutable wiring are verified.
It does not replace an existing file.

Public preflight (expect failure if the provider pruned trie-node history):

    python bridge.py capture-state examples/nackl-zk-runtime.json payout-state.json --provider arbitrum

For an approved archive endpoint with the required history, set the
`BRIDGE_ARCHIVE_RPC_URL` variable privately in your local environment.
Do not paste a credential into chat or put it into evidence files. Then run:

    python bridge.py capture-state examples/nackl-zk-runtime.json payout-state.json --provider custom

After a successful capture, replay the whole case and the historical code
authentication offline:

    python bridge.py prove-zk examples/nackl-timeline.json examples/nackl-zk-runtime.json --state-evidence payout-state.json

Install the optional dependencies in requirements-zk.txt before a full
historical capture. The existing later-block snapshot remains only a
positive control, not a substitute for the payout block.
