# Acki Nacki Bridge withdrawal

**No match before the automatic search cap**

Checked at (UTC): `2026-12-11T23:09:06+00:00`
Route: Shellnet → Arbitrum Sepolia, Bridge v0.10.0. Testnet only.

## Shellnet

- Evidence: Archived Shellnet records (not live).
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
- Search window: blocks 336926604 through 336931603, inclusive.
- Destination head at start: 336977069.
- Search did not reach that head. Next unchecked block: 336931604.
- This packet can be used to continue a read-only scan.

## Next step

Continue in read-only mode from the next unchecked block. The capped search does not show the withdrawal failed.

## What this does not prove

Destination amount, token and recipient can match the source event fields. This packet does not independently derive a nullifier or prove the Shellnet-to-Arbitrum link. The SHA-256 manifest checks file consistency, not authenticity or chain state. Share only if you intend to disclose the public transaction IDs and recipient.
