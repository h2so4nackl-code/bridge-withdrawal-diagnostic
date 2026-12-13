# Verifier code authentication (v1.14.0)

The payout was in Arbitrum Sepolia block **336938079**. Public historical
`eth_getProof` calls did not produce account-trie witnesses for that block:
the official node and PublicNode reported unavailable historical state,
Tenderly reported the proof window was exceeded, and dRPC reported unknown
state. Public Alchemy and Ankr routes did not provide the needed proof.
This is a provider-availability limit, not a failed ZK proof.

A live positive control uses Arbitrum Sepolia block **337001459**. The official
node returned the four EIP-1186 account proofs; PublicNode, Tenderly and dRPC
separately agreed on the block hash and state root. The diagnostic recomputes
the header hash, authenticates the Bridge, adapter, wrapper and Yul runtime
hashes against the state root, then checks the immutable addresses and VK
digest by executing only getters locally. No storage keys are needed in this
deployment because these references are immutable in the runtime.

Separate-block evidence requires a caller-supplied block hash from a trusted
source. The live sample is **not the payout-block state proof**, and supplying
it to the payout-specific `prove-zk --state-evidence` path is rejected.
Canonicality/finality of the supplied checkpoint is the caller's trust
assumption, not a result of this tool.

Reference: [EIP-1186](https://eips.ethereum.org/EIPS/eip-1186).
