# Portable offline withdrawal review

From the repository directory, after installing the pinned ZK replay dependencies
described in START-HERE:

    python3 bridge.py review pack examples/usdc-destination-zk.json examples/nackl-zk-runtime.json usdc-review.json
    python3 bridge.py review verify usdc-review.json

The pinned verifier runtime is shared by the two supported tokens despite
its historical filename. The command uses only local files and a local
EVM; it never contacts an RPC or submits a transaction. The first command
verifies the supplied evidence before writing a new file and refuses to
overwrite an existing package. Share public fixtures only; this command
does not redact input.

Pass `--expected-package-sha256 DIGEST` to verification if the sender
communicates the printed canonical package digest separately. This is a digest
of the sorted compact JSON without a trailing newline; it is not the raw file
checksum. The built-in per-role checksums detect accidental changes, not producer
identity or tampering by someone who can recalculate the manifest.
`--expected-block-hash HASH` is only meaningful with a separate trusted
source for the payout block hash.

- **Destination:** rebuilds Sepolia transaction and receipt commitments, verifies
  the payout proof locally, and checks the exact ERC-20 credit in the receipt.
- **Historical verifier state:** optional `--state FILE` checks verifier wiring
  under the same payout header. A later snapshot will not pass the payout
  check. This does not independently authenticate Sepolia consensus.
- **Shellnet origin:** optional `--origin-case FILE --origin-observation FILE`
  replays the archived source message and its reported position. The case's
  recorded destination reference must agree with the verified payout, but
  that is not an independent source-to-destination proof. A missing
  optional item is reported as not supplied.

An included item that fails replay fails the command rather than silently
downgrading. Mainnet is not supported.

## Reports and comparisons (v2.1)

    python3 bridge.py review report usdc-review.json --output usdc-review.txt
    python3 bridge.py review compare earlier-review.json usdc-review.json

The plain-text report is deterministic, can be printed without writing
a file and does not overwrite existing outputs. Both commands replay
evidence first; they do not read previously saved verdicts as truth.
Comparison requires the same payout and labels evidence unchanged,
added, missing, or changed. Exit 0 means no regression was observed,
2 means invalid/unverified input or a different payout, and 3 means
evidence is missing or changed and needs review. Neither report nor
comparison authenticates Shellnet consensus or links origin independently.

## Batch review (v2.2)

    python3 bridge.py review batch usdc-review.json second-review.json --output results.json
    python3 bridge.py review batch usdc-review.json second-review.json --require state --require origin

The batch replays review packages, not raw transaction fixtures. Each
JSON row is identified by its 1-based position in the input list, without
echoing filenames or including raw evidence. An unreadable or unverifiable
package does not stop the rest. Identical canonical package content is
replayed once per batch; repeats retain a row and point to the first item.
At most 16 files, 16 MiB per file and 64 MiB total are read. Only regular
files are accepted.

By default, destination evidence is sufficient for a valid row; unsupplied
historical state and Shellnet origin remain visible. Add either or both
requirements to distinguish an incomplete row from an invalid one. Exit
0 means all rows are valid for the selected scope, 3 means at least one is
incomplete and no row is invalid, and 2 means invalid input or output
failure. Stdout and the optional new output file contain the same JSON on
completion. The file is never overwritten. No network access is required.

## Public demo and standalone HTML (v3.0)

    python3 bridge.py review demo --output withdrawal-demo.html
    python3 bridge.py review batch usdc-review.json second-review.json --format html --output withdrawal-batch.html

The demo uses a bundled public USDC payout and verifier runtime. After
installing dependencies it runs entirely offline, requires no wallet,
and never submits a transaction. The HTML has no scripts or external
assets. It reports destination ZK and credit, historical verifier state,
and Shellnet origin observations in separate columns, without raw
evidence or local paths. It includes public payout identifiers; share it
only if you are comfortable disclosing those identifiers. Existing JSON
and text commands remain unchanged except for release version labels.

## Operator triage (v5.0)

    python3 bridge.py review triage usdc-review.json second-review.json --output operator-queue.json

The queue replays these saved packages offline and groups follow-up by
reason: missing or unreadable local files, invalid packages, historical
state, and Shellnet origin. It uses 1-based input order, omitting package
paths, raw evidence, and payout IDs. Exact repeats reference their first
item and do not duplicate work. It writes deterministic JSON and never
overwrites an existing output.

Triage defaults to requiring both historical and origin scopes. Use
`--destination-only` for destination review or repeat `--require` with
selected scopes. Exit 0 means no follow-up for that scope, 3 means missing
scope with no invalid replay, and 2 means invalid input/output. A queue
item is not a failed transfer; a clear item is not independent cross-chain
or consensus proof. Triage does not fetch evidence or submit transactions.
