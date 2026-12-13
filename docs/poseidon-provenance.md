# Poseidon implementation provenance

The public-data-only Python implementation expresses the reference
Grain parameter generation, Cauchy matrix, unoptimized rounds and
padding defined in the Bridge-pinned
[pse-poseidon 19d3b09](https://github.com/axiom-crypto/pse-poseidon/tree/19d3b09481bda0e95e7c005906365d070fceb752).
The MIT option of that upstream project's MIT/Apache dual license is
included next to this note. The implementation uses no external
runtime package or downloaded parameters. Do not use it for secrets.

The pinned
[Bridge v0.10.0 event and block tree source](https://github.com/gosh-sh/bridge/tree/v0.10.0/crates/bridge-prover-libraries)
defines the leaf bytes (route + source message ID), ordered dense Merkle
tree, and field packing. The bundled tests reproduce the reference
node's Poseidon known-answer digest and verify the actual NACKL
withdrawal's root and destination nullifier.
