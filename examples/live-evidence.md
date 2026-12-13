# 0.01 test NACKL: observed and finalized

11 December 2026. A single withdrawal via Bridge v0.10.0, no real funds.
The diagnostic validated the archived Shellnet message path and read
the Arbitrum Sepolia receipt directly. The original source event was
decoded separately before the destination payout appeared.

- Shellnet origin multisig tx: `3c7514b73110af1e6b7af758978c7d1cfc71f9b0c19de927cc76428d0a26485b`
- Shellnet consuming Bridge tx: `60468d1e1b12c441a4a0128e19d80d5b1205c064900a9998d02ea6f2862c1804`
- WithdrawalInitiated message: `08f2dc99e0d7f3bc6ee19851a8d48513a0262320f09b9689761bd6054d439a76`
- Earlier checkpoint: Shellnet's anchor reached sequence 2,048,000, but no matching destination event had appeared through Arbitrum block 336932803. The anchor was not delivery.
- [Destination payout receipt](https://sepolia.arbiscan.io/tx/0xf37f5d3b59c97f82c91b636465d860208633240178a063858062da7d14834979), log 1, block 336938079.
- Canonical block hash: `0x03981ef37128c9ca5a10c45b195e5cd0c97684d15e48294a85eb4ad3f61d9d7e`
- First diagnostic receipt run: finalized height 336943660; see the attached machine-readable evidence for the metadata.
- Correlation: pinned emitter, fresh dedicated destination, token ID 1, and 10,000,000 base units. No independently derived Circuit-4 nullifier. No Mainnet claim.
