# Diagnose a Sepolia payout from a hash (v1.19.0)

With curl and the pinned dependencies in requirements-zk.txt installed:

    python bridge.py diagnose-zk SEPOLIA_PAYOUT_TX_HASH

Use the Arbitrum Sepolia transaction hash, not the Shellnet origin hash.
The command queries only the official Sepolia node and PublicNode, compares
the transaction, block header and committed receipt fields, retrieves the
signed block transactions, rebuilds both trie roots, and executes the
official pinned Circuit 4 proof in a local EVM. It checks the exact token
credit from the committed receipt. It stops with a specific reason if
a required observation is missing or inconsistent. Live capture is limited
to blocks with at most 32 transactions to bound RPC work.

Optionally save the validated public evidence for offline replay:

    python bridge.py diagnose-zk SEPOLIA_PAYOUT_TX_HASH --evidence payout-evidence.json
    python bridge.py prove-destination-zk payout-evidence.json examples/nackl-zk-runtime.json

Finality is shown separately as the two RPCs' reported finalized heights,
not a consensus proof. This destination diagnostic does not authenticate
historical contract state independently or reconstruct the Shellnet origin.
The older timeline command remains available for the archived NACKL source
case. No new transaction, wallet, API key or signing is used.
