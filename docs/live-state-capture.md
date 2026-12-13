# Capturing state before the proof window expires

Install the optional dependencies in requirements-zk.txt as for verify-state.
Run a read-only smoke check on the current deployment:

    python bridge.py capture-live-state examples/nackl-zk-runtime.json live-state.json --head

For a future user-initiated test transfer, provide the **Arbitrum Sepolia
payout transaction hash** as soon as it is known, not the Shellnet origin
hash. If known before inclusion, the tool can poll the receipt for up to
120 seconds:

    python bridge.py capture-live-state examples/nackl-zk-runtime.json payout-state.json --payout-tx SEPOLIA_PAYOUT_TX --wait-seconds 120

The payout mode verifies both providers report the same successful Bridge
receipt and block, fetches four account proofs for that precise height, and
reconstructs the header, code hashes and immutable wiring offline. The
receipt observation itself is not a transaction-trie proof or independent
finality. The conservative 96-block guard is not an RPC availability
guarantee; collect immediately. If too old, do not switch to head mode for
that payout. Head mode is a standalone deployment check, never historical
payout evidence. No transaction is submitted in either mode.
The old archived proof command is still scoped to the original payout.

Qualification: the head path used the official Sepolia node and PublicNode
for block 337002678, saved the four proofs and replayed them offline.
Pending/received payout control paths were regression-tested using simulated
receipts; no new Bridge payout was initiated for this release.
