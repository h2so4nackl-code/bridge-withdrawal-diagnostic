# Mainnet preparation, not Mainnet support

Run `python bridge.py mainnet-preflight` to see the built-in production gate.
For an offline comparison, run:

    python bridge.py mainnet-preflight --candidate candidate.json --observation observation.json

Candidate JSON has schema `bridge-mainnet-candidate-v1`, source_network
`acki-nacki-mainnet`, integer destination_chain_id and deployment_height,
deployment_source (official project URL), and contracts. Observation JSON
has schema `bridge-mainnet-observation-v1`, integer chain_id and block_number,
block_hash, and contracts. Each contracts object contains bridge,
withdrawal_verifier, nackl, and usdc, each with address and
runtime_code_keccak256 (Keccak-256 of deployed runtime bytes).
The two files are untrusted local inputs. A match does **not** authenticate
the URL, contracts, block, proof or deployment, and cannot enable the route.
A known testnet chain is rejected; other IDs are still untrusted candidates.

Before enabling a real route in a future release:

1. Record official deployment documentation and the precise network pair.
   Check the verified contracts, runtime pins and token mapping, including
   the actual implementation if any of the addresses are proxies.
2. Pin the deployed withdrawal verifier/version and capture public evidence
   at an exact block through independent read-only sources. Treat conflicting
   responses or missing history as unconfirmed, not successful.
3. Replay an existing finalized production payout with its data bound to the
   correct chain and bridge, and report destination credit, ZK verification,
   source linkage, and historical contract state separately. The testnet's
   fixed verifier, deployment addresses and finality assumptions are not a
   substitute for a production profile.

No keys, signing, transactions or fresh withdrawals are needed for preflight
or for observing an existing public payout. No Mainnet deployment details
or payout sample were verified for this release.

For a smoke test with deliberately fictional deployment data:

    python bridge.py mainnet-preflight --candidate examples/mainnet-preflight/synthetic-candidate.json --observation examples/mainnet-preflight/synthetic-observation.json

The expected result is `offline_inputs_match` and the route still disabled.
