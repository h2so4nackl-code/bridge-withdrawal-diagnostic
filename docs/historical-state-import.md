# Import the operator's RPC responses (v1.18.0)

Send the operator examples/historical-state-rpc-request.json. Ask for the
unchanged JSON-RPC responses, preserving request IDs 1–7. The responses
can be one batch array or split into up to seven files, in any order.
No account token or API key is needed for the offline import.

With the pinned requirements-zk.txt dependencies installed:

    python bridge.py import-state examples/nackl-zk-runtime.json payout-state.json operator-response.json --timeline examples/nackl-timeline.json

The tool checks the original Sepolia payout header and its state root,
then authenticates all four account proofs and the immutable verifier wiring.
With --timeline it also replays the original ZK proof. Only then does it
write payout-state.json, without replacing an existing file. Bad or
missing IDs, wrong chain or block, mismatched proofs, and malformed accounts
or bytecode are rejected. The output does not establish block finality
independently, and authentication does not rely on who supplied the JSON.

## Positive control, not the payout proof

The included recent-state-rpc-test-responses.json repackages the real
block 337002678 capture into batch form in reverse ID order. It is not a
response for block 336938079. It passes only with the separate explicit
--snapshot-test-block-hash option and cannot be combined with --timeline.
No historical response for the payout block is included.
