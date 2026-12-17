# Bridge Withdrawal Diagnostic

Read-only support tool for Acki Nacki Bridge v0.10.0, Shellnet to Arbitrum
Sepolia (chain ID 421614). Wallets, keys and signing are not required.
The CLI requires Python 3.10+. ZK replay requires the dependencies pinned in
`requirements-zk.txt`; live lookups require internet access. This is a
**v5.0.0 testnet beta**. The offline Mainnet preflight remains available; the live
Mainnet route is disabled. See the [demonstration report](examples/batch-recheck-live/summary.md).

## Start here: testnet beta

For saved review packages, v5 adds a [path-free operator queue](docs/offline-review.md#operator-triage-v50) that groups local repair steps and missing evidence separately.

After installing the pinned offline ZK dependencies, run the bundled public
USDC example without a wallet, RPC, or new transaction:

    python3 bridge.py review demo --output withdrawal-demo.html

See [installation and first run](START-HERE.md) for Windows and Linux.
Use `doctor --self-test` to validate the setup offline and
`diagnose-zk … --summary` for a shorter human-readable result.
The default JSON output is unchanged.

## Portable offline review in v2.0

The new `review` command packages the evidence and recomputes the checks
again on another machine. It separates destination ZK and ERC-20 credit
evidence, historical verifier wiring at the exact payout block (when
supplied), and optional Shellnet origin observations. Missing optional
evidence is labelled rather than inferred. See [the review workflow](docs/offline-review.md).

## Diagnose a payout using just its Sepolia hash (v1.19.0)

    python bridge.py diagnose-zk SEPOLIA_PAYOUT_TX_HASH

The command retrieves public data, independently rebuilds the destination
transaction and receipt commitments, and verifies the ZK proof locally.
See [setup, optional export and trust boundaries](docs/hash-diagnostic.md).

## Import archive-operator proofs without an API key (v1.18.0)

Use `import-state` to validate the operator's JSON-RPC response files
offline. See [the request and import workflow](docs/historical-state-import.md).

## Replay a second ZK proof and its payout (v1.17.0)

`prove-destination-zk` validates the published Circuit 4 proof and the
committed Sepolia token credit using the same pinned local EVM. See
[the USDC example and scope](docs/destination-zk.md).

## Capture the verifier state while a payout block is recent (v1.16.0)

`capture-live-state` captures the selected block without waiting for archive
availability. See [the read-only live workflow](docs/live-state-capture.md)
for smoke checks and exact payout hash capture.

## Capture the payout-block state proof (v1.15.0)

`capture-state` queries only the pinned Sepolia payout block and saves a
file only after checking all four EIP-1186 proofs and contract wiring. See
[historical capture and exact RPC requirements](docs/historical-capture.md).
No wallet, real funds, or new transaction is needed.

## Authenticate the deployed verifier code (v1.14.0)

Optional, using the same pinned Python dependencies as `prove-zk`. Verify
the EIP-1186 proofs for the four contracts against an exact Sepolia block
header, then check the immutable wiring locally. The included snapshot is
**later than the payout**. For the shipped example, use the cross-checked
block hash in the following command:

    python bridge.py verify-state examples/nackl-zk-runtime.json examples/nackl-zk-state-snapshot.json --expected-block-hash 0x1d02875848322d28e52fe6d0a56a9f80e12f1eabecfd3e65b93c59579a830c85

With actual state proofs for the payout block, pass their bundle to
`prove-zk --state-evidence`. A later snapshot will not be substituted.
See [capture results and trust limits](docs/state-proof.md).

## Verify the complete Circuit 4 ZK proof (v1.13.0)

The `prove-zk` command replays the official verifier in a local EVM. It is
optional; other commands still use only Python's standard library. In an
isolated Python 3.12 environment, install the pinned `requirements-zk.txt`
once. Then this command runs offline:

    python bridge.py prove-zk examples/nackl-timeline.json examples/nackl-zk-runtime.json

The original pairing must return true and the changed-proof control must
return false. See [runtime provenance and trust limits](docs/zk-verifier-provenance.md).
No wallet, RPC connection or transaction submission is used in this replay.

## Replay the Shellnet → Sepolia withdrawal timeline (v1.12.0)

    python3 bridge.py timeline examples/nackl-timeline.json

One offline command replays the source history path, verifies the anchor
registration against the anchor block transaction and receipt roots, then
verifies the payout transaction, calldata and token-credit receipt against
the payout block. It reports the interval between the two block timestamps
and a stable SHA-256 fingerprint of the structured verdict. That fingerprint
is for comparison, not a signature or a trust anchor.

Use `--anchor-block-hash` and `--payout-block-hash` together if you have both
hashes from an independently trusted source. With neither, the result checks
consistency with the archived evidence. Neither mode validates the chain
between those blocks, independent consensus/finality, or the full ZK proof.

The supported case remains Shellnet → Arbitrum Sepolia, Bridge v0.10.0.
No wallet, signing or external tool is needed for replay.

## Check the payout inside its Sepolia block (v1.11.0)

    python3 bridge.py inclusion examples/nackl-compact-evidence.json examples/nackl-sepolia-inclusion.json

This offline command recalculates both the receipt and transaction trie roots,
rebuilds the header hash, and checks the Bridge calldata against the signed
payout transaction at the same index as its receipt. The included testnet
case uses a two-transaction block; the two RPC providers returned the same
header and receipts. See [typed receipts](https://eips.ethereum.org/EIPS/eip-2718)
and the [Merkle Patricia trie](https://ethereum.org/developers/docs/data-structures-and-encoding/patricia-merkle-trie/).

Scope: up to 256 transactions, the included Nitro/London header shape and an
EIP-1559 payout. Optional `--expected-block-hash` compares with a hash supplied
from an independently trusted source; the tool does not establish that trust
itself. Without it, the block is checked against the archived case only.
This is not independent chain consensus/finality or full ZK verification.
When raw transactions are missing, the result expressly does not claim
cryptographic transaction hash or calldata binding.

## Verify a compact, single-file withdrawal case (v1.10.0)

    python3 bridge.py bundle verify examples/nackl-compact-evidence.json

This command decodes the Shellnet message directly from its BOC bytes, then
replays the archived source and destination observations. No TVM CLI, ABI
file, or RPC connection is required. The decoder supports the pinned
four-cell `WithdrawalInitiated` layout used by Bridge v0.10.0. Other layouts
are rejected rather than guessed. The [format reference](https://github.com/gosh-sh/bridge/blob/v0.10.0/crates/bridge-circuits/bridge-event-prove-circuit/src/EVENT_LAYOUT_COMPARISON.md)
describes the event fields. The decoder follows the actual ordered BOC
references, not the physical order of the stored cells.

Optional cross-check with the trusted TVM CLI 3.1.0 and pinned Bridge ABI:

    python3 bridge.py bundle verify examples/nackl-compact-evidence.json --tvm-cli PATH_TO_TVM_CLI --bridge-abi PATH_TO_ECCBRIDGE_ABI

The portable JSON combines the public source case, the two destination
observations, the transaction inputs, the recorded anchor, and the two
Merkle openings. The verifier derives the two leaf positions from the
source height and reconstructs the registered root with only 16 sibling
hashes. It does not need the metadata for all 256 blocks or an RPC
connection. For the included NACKL example the compact file is about
31 KB, compared with about 185 KB for the five input files combined.

To build it from a complete evidence set:

    python3 bridge.py bundle build CASE_JSON ORIGIN_JSON TRANSACTION_JSON ANCHOR_JSON HISTORY_JSON OUTPUT_JSON

Building first revalidates the full history and recomputes the compact
path. Verification checks the saved observations and cryptographic links
but does not authenticate RPCs, independently verify network consensus,
or run the full ZK verifier. Share only if you intend to reveal the public
transaction identifiers and recipient.

## Reconstruct the direct source-block history path (v1.8.0)

    python3 bridge.py history examples/full-nackl-case.json examples/nackl-source-origin.json examples/nackl-public-transaction.json examples/nackl-anchor-live.json examples/nackl-history-path.json --tvm-cli PATH_TO_TVM_CLI --bridge-abi PATH_TO_ECCBRIDGE_ABI

Offline mode rebuilds the exact source-block leaf from its ID, envelope
hash and independently recomputed event root. It reconstructs the
128-entry Layer 1 data window and the 128-entry Layer 2 data window
with the preceding-root leaves and zero padding, then verifies each
eight-sibling opening. It checks the derived L2 root against the
published Shellnet root and the pre-payout Sepolia anchor matched to
the transaction's proof inputs. The example uses 256 public Shellnet
block metadata records.

Use `--capture` with a new observations filename to fetch only the
required public blocks and write a reproducible bundle. The command
supports the direct next Layer 2 boundary for Bridge v0.10.0; it
refuses unsupported paths instead of guessing. See the pinned
[real-chain builder](https://github.com/gosh-sh/bridge/blob/v0.10.0/crates/bridge-prover-libraries/bridge-prover-lib/src/real_chain_builder.rs).

This verifies the Merkle computation against recorded roots. It does
not independently authenticate Shellnet headers, Sepolia receipt
inclusion, or execute the entire ZK verifier.

## Trace the proof's registered layer anchor (v1.7.0)

    python3 bridge.py anchor examples/full-nackl-case.json examples/nackl-source-origin.json examples/nackl-public-transaction.json --tvm-cli PATH_TO_TVM_CLI --bridge-abi PATH_TO_ECCBRIDGE_ABI

The check takes the root and layer from the published proof inputs
after verifying their linkage to the saved case. It searches up to
20,000 blocks ending at the payout for that layer's
`LayerAnchorAppended` events, requiring exactly agreeing results from
two Arbitrum Sepolia RPCs. It checks the append's successful receipt and
canonically finalized block and selects only a log strictly earlier
than the payout, including ordering inside a block. The root is then
compared with the named layer's history root reported by Shellnet
at the anchor height, accounting for little-endian encoding.

The report counts later appends on the same layer before payout. Fewer
than the pinned contract's 128 circular-buffer slots supports the
inference that this occurrence had not rotated out; this is a
log-based inference, not a storage proof. A bounded empty search is not
proof that the root was never registered. The matching roots do not
prove the full history path from the source event or independently
re-execute the ZK proof. See the [Bridge contract](https://github.com/gosh-sh/bridge/blob/v0.10.0/contracts/ethereum/src/AckiNackiBridge.sol)
and the included live report.

## Bind the published ZK proof inputs to the source case (v1.6.0)

    python3 bridge.py verify-zk examples/full-nackl-case.json examples/nackl-source-origin.json --transaction-json examples/nackl-public-transaction.json --tvm-cli PATH_TO_TVM_CLI --bridge-abi PATH_TO_ECCBRIDGE_ABI

Offline mode decodes the published `withdrawByProof` transaction only
after the case's source-derived nullifier and destination receipt
agree. It checks the block, Bridge address and calldata boundaries,
then compares the proof's re-exposed public inputs to the ABI tuple.
It checks each source-derived field, including sender, destination
chain and Bridge, token, amount and nullifier. The final root and
anchor layer are reported from calldata, not derived or verified as
historical state in offline mode.

Omit `--transaction-json` to try the historical verifier. The tool
requests the exact confirmed transaction, discovers the verifier via
the pinned Bridge getter at the payout block, and calls only the
read-only verifier at that same historical block. It requires the
historical block hash, bytecode fingerprint, public inputs, proof
fingerprint and boolean verdict to agree across the two providers.
It never calls the payout method or submits a transaction.

**Observed in this package:** the real NACKL proof inputs match the
reconstructed source, but public RPCs did not provide a usable historical
verification result in this environment. See
`examples/nackl-public-input-check.json` and
`examples/nackl-historical-zk-attempt.json`. This is not a full offline
ZK proof verification or independent authentication of Shellnet consensus.
See the pinned [Circuit-4 verifier interface](https://github.com/gosh-sh/bridge/blob/v0.10.0/contracts/ethereum/src/IBridgeWithdrawalVerifier.sol).

## Recompute the Circuit-4 linkage value (v1.5.0)

    python3 bridge.py verify-link examples/full-nackl-case.json examples/nackl-source-origin.json --tvm-cli PATH_TO_TVM_CLI --bridge-abi PATH_TO_ECCBRIDGE_ABI

This offline check reconstructs the source message hash and recomputes
the Poseidon event-tree root from the recorded Shellnet block list. It
decodes the source sender and payout fields with the pinned ABI. It
then computes the Circuit-4 nullifier from the source block, token,
amount, recipient halves, sender and event position, and compares
the result against the corroborated finalized destination event. The
destination nullifier is never an input to the local hash.

The included NACKL example matches both the reported Shellnet event
root and the Sepolia event nullifier. The expected records and roots
are still RPC observations: the command does not authenticate headers,
independently verify the full ZK proof, or qualify Mainnet. See
[cryptographic provenance](docs/poseidon-provenance.md).

## Recompute the Shellnet message ID and reported event position (v1.4.0)

    python3 bridge.py origin capture examples/full-nackl-case.json source-origin.json
    python3 bridge.py origin replay examples/full-nackl-case.json source-origin.json

The new check recomputes the TVM representation hash from the captured
BOC cell tree using SHA-256, including each child's depth and hash.
This differs from hashing the raw serialized file. It requires the
result to equal the source message ID before querying the exact
Shellnet block by its hash. It then uses the published tracked-message
list and the pinned Bridge prover ordering (route bytes, then message
list order) to reconstruct the reported event position.

This evidence is stronger than accepting the indexed message ID at
face value. The tracked list and root are still provider observations:
the tool does not verify a Poseidon inclusion path or derive the
Circuit-4 nullifier. The parser supports only the ordinary, unindexed
level-zero BOC profile; it rejects exotic or unsupported formats.
Replay uses only the saved case and block observation, with no RPC or
TVM CLI dependency. See `examples/nackl-source-origin.json` and the
[pinned prover's event-tree construction](https://github.com/gosh-sh/bridge/blob/v0.10.0/crates/bridge-prover-libraries/bridge-event-witness/src/enrich.rs).

## Capture and replay a full two-network case (v1.3.0)

    python3 bridge.py case capture SHELLNET_TX SEPOLIA_PAYOUT_TX full-case.json --tvm-cli PATH_TO_TVM_CLI --bridge-abi PATH_TO_ECCBRIDGE_ABI
    python3 bridge.py case replay full-case.json --tvm-cli PATH_TO_TVM_CLI --bridge-abi PATH_TO_ECCBRIDGE_ABI

Capture reads the four exact Shellnet source observations and the two
Sepolia providers, then writes a single case only if the decoded
source event matches a unique finalized credit corroborated by
both providers. No wallet access is required. If the payout hash
is unknown, use the automatic diagnostic below first.

Replay performs no RPC calls. It reconstructs the source message
path, decodes the captured public message BOC with the pinned ABI,
recomputes both destination diagnoses, and checks that the saved
conclusion matches the result. Shellnet order/identity changes,
mismatched recipient/token/amount and a changed destination diagnosis
all invalidate the case. Use the included `examples/full-nackl-case.json`
to replay the 0.01 test NACKL example without connecting to a provider.

A consistent case is not externally authenticated. It does not derive
a Circuit-4 nullifier from a source witness, independently verify
chain proof, or qualify Mainnet. Only share a case if you intend
to disclose its public transaction identifiers and recipient.

## Live Shellnet and two-provider destination report (v1.2.0)

    python3 bridge.py source --source-tx SHELLNET_TX_ID --tvm-cli PATH_TO_TVM_CLI --bridge-abi PATH_TO_ECCBRIDGE_ABI --shellnet-http-client curl --auto-payout --corroborate --corroboration-client curl --support-bundle my-live-case

Use the trusted installed TVM CLI and pinned ABI described below. The
new Shellnet curl mode queries only the [documented Shellnet endpoint](https://docs.ackinacki.com/for-developers/getting-started-with-acki-nacki)
and only the four transaction/message reads needed for the source trace.
Omit the snapshot flag for live source evidence. If access fails, it
does not silently fall back to old data.

After finding a canonical payout, the combined report compares its exact
transaction, block hash, log index, token, amount, recipient and observed
nullifier against both destination RPCs. It keeps first-observation and
two-provider statuses separate. If the requested corroboration is not
established, the report is still emitted and the command exits with code 2.
A match with an archived or manually
decoded source is not labeled live decoded Shellnet. If you already know
the destination hash, replace `--auto-payout` with `--payout-tx HASH`.

This is a live, read-only correlation of observations across the two
testnets. It still does not derive the nullifier from a source witness
or constitute independent cryptographic linkage.

## Corroborate delivery with two providers (v1.1.0)

    python3 bridge.py corroborate check ARBITRUM_SEPOLIA_TX_HASH --http-client curl --output comparison.json
    python3 bridge.py corroborate replay comparison.json

The tool requests the same transaction from PublicNode and the
[official Arbitrum Sepolia RPC](https://docs.arbitrum.io/chain-info).
It requires the same receipt block, exact Bridge and credit events,
and an observed finalized height covering that block from each
provider. The tips need not be at the same height. A provider that is
unreachable, a differing receipt, or incomplete finality cannot count
as agreement. The comparison can be replayed offline from the saved
RPC observations. The default HTTP client is Python; the documented
`--http-client curl` mode uses a trusted installed curl executable
without looking at any user curl configuration. No automatic fallback.

Two separately operated endpoints are stronger corroboration than
one response, not an independent chain proof: providers can share
infrastructure, and saved responses are not authenticated. This remains
destination-only Sepolia evidence and does not check the Shellnet origin.

## Release 1.0 · one CLI and replayable destination evidence

Use one command to access the existing tools, without installing a package:

    python3 bridge.py --help
    python3 bridge.py destination ARBITRUM_SEPOLIA_TX_HASH --support-bundle my-case
    python3 bridge.py audit capture ARBITRUM_SEPOLIA_TX_HASH audit.json
    python3 bridge.py audit replay audit.json

Audit capture records only the public pinned testnet RPC reads needed for
destination diagnosis. Replay does not connect to a network: it checks the
order and scope of the observations and recomputes the receipt, token
credit and finality result. It rejects a claim that differs from the saved
evidence. The result is not proof of provider authenticity, current chain
state, or linkage to a Shellnet source. See [qualification](docs/QUALIFICATION.md).

Replay the included live examples:

    python3 bridge.py audit replay examples/audit-nackl.json
    python3 bridge.py audit replay examples/audit-usdc.json

The wrapper also exposes `source`, `batch`, `report`, and `support`.
The original script entry points remain available.

## Open the offline browser report (v0.9.0)

Each batch now writes `report.html`. Open the file in a browser to
filter by outcome, search by all or part of a transaction hash, and
expand each receipt to see the Bridge and ERC-20 evidence.

The report needs no hosting and makes no live requests. It displays the
saved outcomes and marks simulations and destination-only scope. The
optional Arbiscan link opens an external page only when clicked.
Older batch results can be converted without rechecking the chain:

    python3 bridge_report.py PATH_TO_EVIDENCE_JSON report.html

The renderer refuses to overwrite an existing report. The bundled
examples include both the original live batch and the single-hash
recheck.

## Check a list of destination transactions (v0.8.0)

Create a UTF-8 file with one transaction hash per line (up to 20 unique
hashes, at most 16 KiB). Blank lines and lines beginning with `#` are
ignored. Repeated hashes are checked once, in first-seen order.

    python3 bridge_batch.py hashes.txt --output-folder my-bridge-batch

Open `results.csv` in Excel or LibreOffice for one row per transaction.
`evidence.json` contains the exact payout and credit events;
`summary.md` is the shareable overview. The files are written only to
a new directory. `recheck.txt` lists hashes for a later read-only check,
including when a receipt has not been observed. It does not submit
another withdrawal.

The report separates finalized token credit from a finalized Bridge
event without established credit. It also distinguishes a missing
receipt, nonfinalized receipt, or RPC error. An isolated error doesn't
stop other checks; when the node responds with HTTP 429 the program
stops requesting remaining receipts and marks them not checked.

The same destination-only limits apply: no wallet, no Shellnet claim,
and no Mainnet support. Exit 2 means invalid input or a partial
technical check; if the batch was partial the report is still saved
when requested. Exit 3 means the output folder could not be written.
The included live batch intentionally contains an unmatched hash, two
known payments, and a duplicate. The NACKL lookup was inconclusive
on the first attempt and was checked again separately.

## Quick check with only the Arbitrum Sepolia transaction hash (v0.7.0)

    python3 bridge_destination.py ARBITRUM_SEPOLIA_TX_HASH --support-bundle my-destination-case

This command requires Python and the public Sepolia RPC, not TVM CLI,
a wallet, an ABI or Shellnet credentials. It checks the destination
transaction receipt, enumerates events from the pinned Bridge contract,
checks block canonicality and finality, and separately checks ERC-20
credit for each event. A successful transaction with no matching Bridge
event is not a Bridge payout. Identical amount/token/recipient tuples in
a multi-payout receipt are reported as ambiguous instead of assigning
one credit to two events.

The generated dossier is marked **destination only**. It cannot say
which Shellnet transaction originated a payout, or whether the user
still holds those tokens. Use the full diagnostic when the source ID
is known. The ZIP includes live examples `examples/quick-nackl` and
`examples/quick-usdc`, produced from public destination hashes without
a Shellnet lookup.

## Verify that the recipient was credited (v0.6.0)

The receipt now reports two distinct facts: the Bridge event and any
matching ERC-20 credit. No extra command or wallet is needed. The
payout must have exactly one appropriate credit event emitted by
the published token contract, for the destination recipient and
integer amount, before the Bridge event in the same receipt:

- NACKL: a mint from the ERC-20 zero address.
- USDC: a transfer from the Bridge treasury contract.

This matches the [v0.10.0 deployment](https://github.com/gosh-sh/bridge/tree/v0.10.0#the-current-deployment),
[NACKL mint path](https://github.com/gosh-sh/bridge/blob/v0.10.0/contracts/ethereum/src/NacklMint.sol)
and [custody payout path](https://github.com/gosh-sh/bridge/blob/v0.10.0/contracts/ethereum/src/AckiNackiBridge.sol).
Missing, duplicate, inconsistent or wrong-amount logs don't establish
credit. The old JSON payout status refers to the Bridge event;
check the separate `token_credit.status` and `payout.finalized` fields
before reporting a finalized credit. This is not a check of the
wallet's current balance or an independent cross-chain proof.

Live examples:
- `examples/support-token-credit`: the 0.01 test NACKL payout, with the
  archived Shellnet source and live Arbitrum Sepolia receipt. Token mint
  log 0 and Bridge event log 1.
- `examples/usdc-receipt-control.json`: a successful public USDC
  destination receipt, with transfer log 0 and Bridge event log 1. Its
  Shellnet source was not checked, and no new transfer was sent.

## Resume a search without scanning the same blocks again (v0.5.0)

To save a starting point, run a v0.5+ automatic search with
`--support-bundle FIRST_CASE`. If it finishes without a match, the
packet includes the last checked block number and hash.

Use the same Shellnet transaction ID, CLI/ABI and source inputs:

    python3 bridge_diagnose.py --source-tx SHELLNET_TX_ID --tvm-cli PATH_TO_TVM_CLI --bridge-abi PATH_TO_ECCBRIDGE_ABI --resume-bundle FIRST_CASE --support-bundle NEXT_CASE

The diagnostic checks the packet files, re-derives the source details,
and revalidates the last scanned block on Arbitrum Sepolia. It starts
at the very next block and checks the old block hash again after the
new scan. If the hash changed (for example after a chain reorganization),
it stops rather than skipping that section of the chain; restart with
`--auto-payout`. If the head has not advanced, it reports that and
retains the checkpoint. Each resumed search remains bounded to 20,000
blocks or `--scan-limit NUMBER`; a confirmed matching payout is not a
resumable empty scan.

Only resume from a packet you generated or otherwise trust. The packet
checksums detect changes, not authenticity. A v0.4 or earlier packet
can still be verified, but cannot supply a v0.5 checkpoint.

See `examples/support-resume-first` and `examples/support-resume-final`
for a real Sepolia search in two steps, using archived Shellnet data.
No second withdrawal was sent.

## Find the payout automatically (v0.4.0)

If you don't know the destination hash or block range:

    python3 bridge_diagnose.py --source-tx SHELLNET_TX_ID --tvm-cli PATH_TO_TVM_CLI --bridge-abi PATH_TO_ECCBRIDGE_ABI --auto-payout

The diagnostic reads the creation time from the exact Shellnet message
decoded with the pinned ABI. It looks up the first Arbitrum Sepolia
block at or after that time minus 15 minutes (to allow for clock
differences), then scans forward, up to 20,000 blocks or the head
observed at the start. It checks matching emitter, recipient, token
and exact amount, then retrieves the actual receipt and finality. Pass
`--scan-limit NUMBER` (1 to 20000) to use a smaller budget.

The support packet reports the exact scanned block range and whether
it reached the observed head. If capped without a match, it also
reports the next unchecked block; continue from that block using the
explicit `--payout-range START END` mode, not by resending funds. Neither
an empty range nor an unavailable RPC proves that a withdrawal failed.
If the search head changes during the lookup, the result is inconclusive.
[Arbitrum timestamps are nondecreasing](https://docs.arbitrum.io/arbitrum-essentials/arbitrum-vs-ethereum/block-numbers-and-time),
but the 15-minute margin is a search heuristic, not a protocol bound.
Use a manually chosen earlier range if the chain clocks may differ more.

For the known 0.01 test NACKL example, append the following options to
the transaction-ID example below **instead of** the `--payout-tx` option:

    --auto-payout --support-bundle my-bridge-case

The example uses a timestamp from the archived Shellnet message and
queries Arbitrum Sepolia live; it neither signs nor independently
derives the transfer nullifier.

## Start from a Shellnet transaction ID (v0.3.0)

Install the verified official [TVM CLI v3.1.0](https://github.com/tvmlabs/tvm-cli/releases)
separately. Download the pinned [eccBridge ABI](https://github.com/gosh-sh/bridge/blob/v0.10.0/contracts/an/0.80.1_compiled/exchange/eccBridge.abi.json)
from Bridge v0.10.0. No executable or ABI is bundled, and the diagnostic
never installs software. It checks the ABI SHA-256 and recognizes the
build that was tested (TVM CLI commit
`fd76a8a928f6affcfc1aeddb7cc42f6cd11297a2`). The version check is not
binary authentication: use a verified official executable. Its decoder
is invoked locally with the BOC, ABI and isolated config; the diagnostic
does not invoke wallet, signing or broadcast commands.

From the extracted folder, substitute the two paths and transaction ID:

    python3 bridge_diagnose.py --source-tx SHELLNET_TX_ID --tvm-cli PATH_TO_TVM_CLI --bridge-abi PATH_TO_ECCBRIDGE_ABI --source-only

In this mode, the tool checks the Shellnet message path and decodes the
indexed event using the pinned ABI. It refuses to interpret a different
event, bridge, chain, unsupported token or invalid amount. It extracts
the recipient, token ID and integer amount without an evidence JSON.
No destination RPC is called with `--source-only`. Replace that switch
with `--payout-tx TX` or `--payout-range START END` to check a payout, and
add `--support-bundle NEW_FOLDER` to export the support files.
The original `--event-evidence` command still works.

### Reproduce automatic decoding with the public test

    python3 bridge_diagnose.py --source-tx 3c7514b73110af1e6b7af758978c7d1cfc71f9b0c19de927cc76428d0a26485b --tvm-cli PATH_TO_TVM_CLI --bridge-abi PATH_TO_ECCBRIDGE_ABI --shellnet-snapshot examples/shellnet-nackl-snapshot.json --payout-tx 0xf37f5d3b59c97f82c91b636465d860208633240178a063858062da7d14834979

See `examples/support-auto-decoded` for the produced report. This test
used the official Linux CLI, archived Shellnet source records and a live
Arbitrum Sepolia RPC receipt. Direct Shellnet returned HTTP 403 in this
environment; the script never silently uses a snapshot. Windows was
not exercised. A decoded indexed message and a matching destination
receipt are still **not** an independent cryptographic linkage.

## Reproduce the 0.01-test-NACKL result

From the extracted folder, run this single command:

    python3 bridge_diagnose.py --event-evidence examples/decoded-nackl-event.json --shellnet-snapshot examples/shellnet-nackl-snapshot.json --payout-range 336927569 336939000

Use `python` or `py -3` if that's your Python command on Windows.
This reads live Arbitrum Sepolia RPC, not live Shellnet: the supplied
snapshot contains the four public Shellnet records captured during the
test because live Shellnet returned HTTP 403 to this client's query.
Do not treat the archive as authenticated live data. Omit
`--shellnet-snapshot` to query live Shellnet; an unavailable endpoint
produces `inconclusive` instead of silently falling back to the archive.

For other withdrawals, build an event file using the keys in
`examples/decoded-nackl-event.json`. Read the corresponding public source
records using the older tracker or your Shellnet explorer/GraphQL client,
and decode the BOC with the official TVM tooling and the v0.10.0 Bridge ABI.
For a known destination transaction use `--payout-tx TX` instead of the
range. Range mode searches at most 20,000 blocks, in chunks of 5,000, for
the pinned emitter, recipient, and token. It checks amount and verifies
the matching log against the receipt; multiple matches are inconclusive.

| Result | What it means |
|---|---|
| `matching_payout_not_observed_in_range` | No matching event in that window. Not proof the withdrawal failed. |
| `matching_payout_not_yet_finalized` | Canonical matching receipt observed; finalized height is still below the payout. |
| `matching_payout_visible_finality_unknown` | Matching receipt is visible; the finality RPC response was unavailable or inconsistent. |
| `matching_payout_finalized` | Matching receipt in a canonical block covered by the RPC's finalized height. |
| `payout_not_canonical_at_rpc` / `inconclusive` | Do not confirm delivery; inspect the reason/evidence and recheck in read-only mode. |

The JSON reports the last visible source stage, transaction, log index,
block hash, and finalized RPC checkpoint. The event's nullifier is shown
only as an observed destination value, **not** as an independent link
back to the source. Same recipient, token, and amount may recur; even an
unambiguous match in one window is not cryptographic attribution. No
Mainnet support. Do not retry a withdrawal based on an empty range,
a missing receipt, or an RPC error.

## Export a shareable support packet (v0.2.0)

Add `--support-bundle my-bridge-case` to the diagnostic command. The new
folder contains `support.md` (timeline, evidence and next step),
`evidence.json` (machine-readable results), and `sha256.json` (file checksums).
It refuses to overwrite an existing folder. An inconclusive network
observation can still produce a packet; exit code 2 is the diagnostic
result, while 3 means the packet could not be written. Review the
public identifiers and recipient before sharing; nothing is sent by the tool.

Verify a received packet offline:

    python3 bridge_support.py verify my-bridge-case

The manifest detects accidental changes, not malicious replacements of
both the files and manifest. It does not authenticate the chain data.
The included `support-earlier-window` and `support-finalized` directories
are two live destination queries against different fixed block windows,
not a claim that the earlier window was queried at an earlier time.
Both use the same archived Shellnet evidence.

## Verified example and tests

See [Live evidence](examples/live-evidence.md). All automated tests are
offline loopback fixtures, including archived public Shellnet data.

    python3 -m unittest discover -s tests -v

Reference: [pinned deployment](https://github.com/gosh-sh/bridge/tree/v0.10.0#the-current-deployment)
and [EVM event semantics](https://github.com/gosh-sh/bridge/blob/v0.10.0/docs/EVM-contracts-spec.md).

---

# Bridge Transfer Tracker v0.1.0

A Python 3.10+ read-only tracker for the Acki Nacki bridge **v0.10.0**,
from Shellnet to Arbitrum Sepolia (chain ID 421614). It does not sign,
broadcast, retry withdrawals, generate proofs, or access Mainnet.

    python3 tracker.py <shellnet-origin-multisig-transaction-hash>

This follows the exact outgoing message from the origin transaction to the
pinned eccBridge account, then its consuming transaction, then the
unique matching external-out message. It records both transaction IDs,
the message ID, reported block hash and SHA-256 of the message BOC.
A candidate is not a decoded burn: the marker and BOC header do not prove
the payload's event type, amount or finality. A null result is "not
observed", not evidence of failure. Multiple matches are inconclusive.

## Optional payout evidence

To go beyond the Shellnet candidate, supply an independently obtained
binding from the reviewed bridge witness/public inputs, tying the exact
origin TX, consuming TX, message, block and raw BOC digest to the actual
Circuit 4 nullifier. The binding is this tool's interchange format, not a
claim that the bridge exposes that JSON. The checker cannot derive or
authenticate the statement from a bare transaction hash. Do not copy
values from a payout log into a binding to "confirm" that same payout.
Keep the expected binding SHA-256 in a separate trusted record.

Binding fields (schema 1): chain_id (421614), dst_bridge (the v0.10.0
deployment), source_tx, bridge_tx, withdrawal_message, block_hash,
boc_sha256, nullifier (a 32-byte hex word), recipient (a 20-byte EVM
address), token_id (1 for NACKL, 3 for USDC), and amount_raw (a positive
decimal string in the token's smallest units).

    python3 tracker.py <source-hash> --binding binding.json \
      --binding-sha256 <trusted-hash> --payout-tx <arb-sepolia-tx-hash>

Instead of --payout-tx, use --payout-range START_BLOCK END_BLOCK to
issue one bounded log lookup (at most 256 blocks) restricted to the
pinned bridge, event signature and supplied nullifier. Then the tool
independently fetches the receipt. An empty range says nothing about
earlier/later payouts. No broad scanning or alternate endpoints.

The receipt must succeed and the log must match the bridge, event
signature, nullifier, recipient, token and amount. The tracker checks for
a matching canonical block response and reports whether the RPC's
finalized block height includes it. A match is conditional on the supplied
binding and on the providers' reports, not a proof verification. The
reported Sepolia explorer link is provided for a matched event receipt.

## Sources and test

- [Pinned bridge deployment](https://github.com/gosh-sh/bridge/tree/v0.10.0#the-current-deployment).
- [Official transaction/message walk](https://github.com/gosh-sh/bridge/blob/v0.10.0/crates/bridge-relayer-daemon/src/withdraw_e2e/capture.rs).
- [EVM event and public inputs documentation](https://github.com/gosh-sh/bridge/blob/v0.10.0/docs/EVM-contracts-spec.md).
- [Official nullifier extraction from a witness](https://github.com/gosh-sh/bridge/blob/v0.10.0/crates/bridge-relayer-daemon/src/withdraw_claimer.rs).

    python3 -m unittest discover -s tests -v

Synthetic loopback fixtures exercise successful/failed attribution,
partial and ambiguous Shellnet traces, exact log comparisons, unfinalized
and noncanonical responses and refusal on Mainnet. The public RPC only
answered a chain-ID read (421614) in the original v0.1.0 qualification.
The later live observation belongs to the separate diagnostic above.

### Shellnet NACKL canary replay

The scenario in `tests/fixtures/shellnet_nackl_canary.json` replays four public Shellnet responses from one 0.01 NACKL test withdrawal. The source event was decoded separately as `WithdrawalInitiated`; the tracker itself still reports the source message as a candidate because it does not decode the BOC. All EVM responses used by the replay, including the matching receipt, are synthetic and say nothing about whether the live payout occurred.

`payout_check` is separate from `last_shellnet_stage`: `not_performed` does not mean unpaid; an empty supplied block range is not a failure; a field mismatch remains inconclusive. The existing top-level `status` values are unchanged.

### Mainnet preparation

Version 1.21.0 adds offline deployment preflight. It compares a candidate profile and
a separate observation file, but cannot activate or validate a production route.
See [Mainnet preflight](docs/mainnet-preflight.md).
