# Circuit 4 historical proof replay

The proof is read from the signed Arbitrum Sepolia payout transaction
0xf37f5d3b59c97f82c91b636465d860208633240178a063858062da7d14834979.
The timeline verifies the transaction, payout receipt and prior anchor
against the two archived block headers. The replay compares the proof's
12 public inputs with values reconstructed from the Shellnet withdrawal.

dRPC and Tenderly both returned the historical Bridge adapter address,
wrapper, Yul address and VK digest at Sepolia block 336938079, and both
returned the canonical ABI boolean true for the original proof. Their
downloaded bytecode agreed byte-for-byte. The Yul runtime is exactly the
suffix after the 32-byte constructor of the committed upstream
[BridgeWithdrawalAggregatorVerifier.bin](https://github.com/gosh-sh/bridge/blob/9a6a82202e3a2bbd2e9c8eb483ffb613c5ef3212/contracts/ethereum/verifiers/BridgeWithdrawalAggregatorVerifier.bin).
The immutable verification-key digest matches
[ShplonkDeployLib.sol](https://github.com/gosh-sh/bridge/blob/9a6a82202e3a2bbd2e9c8eb483ffb613c5ef3212/contracts/ethereum/script/ShplonkDeployLib.sol).
The Python tool separately pins all three runtime SHA-256 digests and
checks the immutable wiring again inside the local VM.

Only these three exact pinned runtimes are installed into an ephemeral local
VM. Execution is static, with a fixed gas budget, and requires a real
BN254 pairing result of 1 in the positive run and 0 in the negative run.
The negative test changes one scalar at proof word 111, after the public
inputs and VK digest. It does not submit a transaction or contact an RPC.

## Trust boundary

This verifies the complete Circuit 4 SHPLONK proof under the official verifier
and pinned key. It is not independent historical-state authentication of the
contract wiring, chain consensus/finality, or a full audit of the bridge and
its circuits. The archive providers did not serve historical state proofs
for these accounts at the payout height. Runtime provenance therefore rests
on the archived provider agreement and the pinned published artefact. The
tool is intentionally scoped to the archived deployment and payout block.
