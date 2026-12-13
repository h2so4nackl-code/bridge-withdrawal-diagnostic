# Bridge Withdrawal Diagnostic 1.0 qualification

## Scope

Read-only support tooling for the pinned Acki Nacki Bridge v0.10.0
Shellnet to Arbitrum Sepolia deployment. No wallet access, transaction
submission, proof generation, or Mainnet support.

## Evidence levels

1. **Destination receipt not observed:** no receipt from this RPC at the check,
   not a failed withdrawal. A timed-out or malformed response is inconclusive.
2. **Bridge event observed:** a successful receipt on the configured testnet
   contains the matching Bridge log. An ERC-20 transfer alone isn't enough.
3. **Token credit observed:** an exact matching mint/treasury transfer by the
   pinned token contract in that same receipt. An unexpected or ambiguous log
   doesn't establish credit.
4. **Finality reported by the RPC:** the canonical receipt block is covered
   by the provider's finalized height. This is separate from finding a log.
5. **Source correlation:** for a full diagnostic, source recipient, token and
   amount are compared with the destination. The source BOC can be decoded
   locally with the pinned ABI. This is not a cryptographic source-to-payout
   linkage or a light-client verification.

The offline audit recomputes 2–4 from saved, projected RPC responses. It
rejects modified conclusions, unexpected calls and transcripts out of order.
It is not a signature on the file or on the RPC response. Someone who changes
both the input observations and the matching result can create a consistent
document. Confirm material decisions independently.

## Live and local tests

- NACKL: one testnet withdrawal of 0.01; source observed and decoded during
  original test. Current package uses archived Shellnet records. Arbitrum
  Sepolia payout and token credit verified live and preserved for replay.
- USDC: one existing public destination receipt; verified destination only.
- Public Shellnet HTTP 403 in this environment remains a known gap for live
  source inspection. No arbitrary-transaction live Shellnet qualification.
- Offline fixtures cover RPC outages, wrong chains and tokens, ambiguous
  logs, missing receipts, finality, reorganized scan checkpoints, and tampering.
- See README for the exact commands. No claim of Android or Mainnet validation.

## Release gates

Run the standard-library suite, the local HTML control test, and both
offline audit replays from a clean unpacked archive. The supplied
`github-ci.yml` is a workflow template for a repository that places
this project under `diagnostic/` (copy it to the repository's
`.github/workflows/`). It pins the GitHub Actions revisions and uses
read-only repository permissions; the tests use loopback fixtures and
saved public examples. Hosted Windows qualification requires a real
GitHub Actions run; the package does not claim that result in advance.

Publish only the project source and its public testnet examples; never
include wallet state, private keys, environment files or credentials.

## Two-provider test (v1.1)

PublicNode and the official Arbitrum Sepolia RPC both returned the
same finalized Bridge and token credit events for the published NACKL
and USDC destination examples. The included JSON files replay offline.
The Python-only partial observation is retained separately to illustrate
that an unavailable provider does not count as agreement. Neither run
revalidated the Shellnet origin or independently verified a chain proof.

## Live source check (v1.2)

The previously archived Shellnet source was queried successfully using
the explicit curl mode. The official TVM CLI decoded the indexed
WithdrawalInitiated message with the pinned ABI. Both PublicNode and
the official Arbitrum Sepolia RPC found the corresponding final
destination receipt and token credit. The report distinguishes that
observation from verification of independent source-to-destination proof.

## Portable compact replay (v1.10.0)

The same historical NACKL evidence can be replayed using only Python's
standard library. The TVM CLI comparison is optional and must be requested
with both `--tvm-cli` and `--bridge-abi`. The bridge layout is restricted to
the four-cell `WithdrawalInitiated` profile, Bridge v0.10.0. Native replay is
not consensus verification, live RPC authentication, or full ZK verification.
The delivered evidence is historic testnet data; no new transfer is needed.
