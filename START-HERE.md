# Bridge Withdrawal Diagnostic v5.0.0 testnet beta

After installing the pinned ZK dependencies below, replay an existing public
USDC payout offline and save a report:

    python3 bridge.py review demo --output withdrawal-demo.html


This version is read-only and supports the pinned Acki Nacki Bridge v0.10.0
deployment on Arbitrum Sepolia. It does not use a wallet or send transactions.
It is not a mainnet tool or a substitute for a formal audit.

## 1. Set up Python 3.12 in the extracted ZIP folder

On Windows (PowerShell, no activation or Administrator required):

    py -3.12 -m venv .venv
    .\.venv\Scripts\python.exe -m pip install -r requirements-zk.txt
    .\.venv\Scripts\python.exe bridge.py doctor --self-test

On Linux:

    python3.12 -m venv .venv
    .venv/bin/python -m pip install -r requirements-zk.txt
    .venv/bin/python bridge.py doctor --self-test

The bundled self-test verifies the public USDC proof locally, without
connecting to the network. A live lookup also needs curl on your PATH.

## 2. Run the testnet diagnosis using the Sepolia payout hash

On Windows:

    .\.venv\Scripts\python.exe bridge.py diagnose-zk SEPOLIA_PAYOUT_TX_HASH --summary

On Linux:

    .venv/bin/python bridge.py diagnose-zk SEPOLIA_PAYOUT_TX_HASH --summary

Replace SEPOLIA_PAYOUT_TX_HASH with the destination transaction hash, not
the Shellnet origin hash. Remove --summary for machine-readable JSON.
Use --evidence payout.json to save reusable public evidence.

A successful lookup proves the destination receipt, token credit and ZK
proof under the pinned verifier. The finality line reflects what the two
RPCs report; it is not an independent consensus proof. This mode does not
independently authenticate the historical state of the verifier contracts
or reconstruct the Shellnet origin. For the latter, use the bundled NACKL
timeline. See docs/hash-diagnostic.md and docs/historical-state-import.md.

[Package an existing payout for independent offline review](docs/offline-review.md).

## Mainnet preparation (1.21.0)

`python bridge.py mainnet-preflight` shows the production route status.
It remains disabled. The original live diagnostic commands still use testnet only.
See [Mainnet preflight](docs/mainnet-preflight.md) for what can be checked offline.
