# Acki Nacki Bridge withdrawal

**Matching payout finalized**

Checked at (UTC): `2026-12-11T23:58:11+00:00`
Route: Shellnet → Arbitrum Sepolia, Bridge v0.10.0. Testnet only.

## Shellnet

- Evidence: Shellnet RPC.
- Last observed stage: `withdrawal_candidate_observed`.
- Source-field method: `decoded_indexed_boc_with_pinned_abi`.
- Origin transaction: `3c7514b73110af1e6b7af758978c7d1cfc71f9b0c19de927cc76428d0a26485b`.
- Bridge transaction: `60468d1e1b12c441a4a0128e19d80d5b1205c064900a9998d02ea6f2862c1804`.
- Withdrawal event message: `08f2dc99e0d7f3bc6ee19851a8d48513a0262320f09b9689761bd6054d439a76`.
- Event block hash: `a60d3fef94aa9de24bff9367372018e8dd9d390e917a2b0c0be8aff4f9c7ff11`.

## Arbitrum Sepolia

- Evidence: Arbitrum Sepolia RPC.
- Expected: `10000000` base units of NACKL.
- Expected recipient: `0xc042b3a06645177276002057bc98cdc461b0cff0`.
- Search window: blocks 336926604 through 336946603, inclusive.
- Destination head at start: 336984780.
- Search did not reach that head. Next unchecked block: 336946604.
- Destination transaction: [View destination transaction](https://sepolia.arbiscan.io/tx/0xf37f5d3b59c97f82c91b636465d860208633240178a063858062da7d14834979) (`0xf37f5d3b59c97f82c91b636465d860208633240178a063858062da7d14834979`).
- Log index: 1; payout block: 336938079.
- Payout block hash: `0x03981ef37128c9ca5a10c45b195e5cd0c97684d15e48294a85eb4ad3f61d9d7e`.
- RPC says canonical: yes.
- RPC finalized height: 336982332.

## Two-provider check

- Destination result: `both_confirm_finalized_credit`.
- Full observation: `live_decoded_source_and_two_matching_destination_rpcs`.
- publicnode: `destination_events_finalized`.
- arbitrum: `destination_events_finalized`.

## Token credit in the same receipt

- Asset: `NACKL`; token contract: `0x7d99f653f7fbe63d685ab4dfdc935efa2da8a318`.
- ERC-20 evidence: `observed_in_receipt`.
- Transfer log 0: `10000000` base units.
- From `0x0000000000000000000000000000000000000000` to `0xc042b3a06645177276002057bc98cdc461b0cff0`.


## Next step

No retry. Share this packet if support still needs evidence.

## What this does not prove

Destination amount, token and recipient can match the source event fields. This packet does not independently derive a nullifier or prove the Shellnet-to-Arbitrum link. The SHA-256 manifest checks file consistency, not authenticity or chain state. Share only if you intend to disclose the public transaction IDs and recipient.
