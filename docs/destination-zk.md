# Independent destination test: USDC (v1.17.0)

This optional command uses the same pinned local EVM as prove-zk:

    python bridge.py prove-destination-zk examples/usdc-destination-zk.json examples/nackl-zk-runtime.json

The input case records transaction
[0x877f652f…](https://sepolia.arbiscan.io/tx/0x877f652f87af7510da0e852215e2bc29b3af205a2871b7490de6355372e575d2)
in Sepolia block 336920537. The Arbitrum official node and PublicNode
agreed on the transaction, header and encoded receipts. The checker
reconstructs the header, both trie roots and payout calldata. It then
runs the official Circuit 4 pairing against the original proof and
compares its public values with the committed Bridge event and the
committed USDC transfer from the Bridge. The transfer amount is 500 base
units. The same checker also supports the NACKL mint receipt.

dRPC and Tenderly independently returned the same historical adapter
address and a true result for the original USDC proof in a read-only
historical call. The local EVM validates the full proof under the release
key, but it does not independently authenticate historical contract state
or network consensus. This destination-only mode does not fetch or
reconstruct the Shellnet origin or independently replay the anchor path.
The original NACKL timeline command still covers the reconstructed
Shellnet source case.

No transaction was submitted for this check.
