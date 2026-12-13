"""Decode a pinned Bridge event using a separately installed official TVM CLI."""
import hashlib
import os
from pathlib import Path
import re
import subprocess
import tempfile

from tracker import AN_BRIDGE, CHAIN, EVM_BRIDGE, SENTINEL, Invalid, decode, hx, require

ABI_SHA256 = "b46dc3bb03f668fd4704b9d555104aa5799ca00f4891c637c3e20d928e39db23"
DECODER_COMMIT = "fd76a8a928f6affcfc1aeddb7cc42f6cd11297a2"


def unsigned(value, bits, label):
    require(isinstance(value, str) and len(value) <= 80, f"invalid {label}")
    if re.fullmatch(r"0x[0-9a-fA-F]+", value):
        n = int(value[2:], 16)
    else:
        require(re.fullmatch(r"(?:0|[1-9][0-9]*)", value), f"invalid {label}")
        n = int(value)
    require(n < 2**bits, f"{label} out of range")
    return n


def withdrawal_fields(doc):
    require(isinstance(doc, dict) and doc.get("Type") == "external outbound message",
            "decoded message is not external outbound")
    header = doc.get("Header")
    require(isinstance(header, dict) and str(header.get("source", "")).lower() == AN_BRIDGE
            and str(header.get("destination", "")).lower() == SENTINEL, "decoded envelope does not match the Shellnet Bridge")
    body = doc.get("BodyCall")
    require(isinstance(body, dict) and set(body) == {"WithdrawalInitiated"}, "decoded event is not WithdrawalInitiated")
    evt = body["WithdrawalInitiated"]
    require(isinstance(evt, dict) and set(evt) == {"dstChainId", "recipient", "amount", "tokenId", "dstBridge", "sender"},
            "unexpected withdrawal event fields")
    require(unsigned(evt["dstChainId"], 256, "destination chain ID") == CHAIN
            and f"0x{unsigned(evt['dstBridge'], 160, 'destination bridge'):040x}" == EVM_BRIDGE,
            "decoded event targets a different deployment")
    recipient = hx(evt["recipient"], 40, "recipient", True)
    amount = unsigned(evt["amount"], 128, "amount")
    token = unsigned(evt["tokenId"], 32, "token ID")
    require(token in (1, 3) and amount > 0, "unsupported withdrawal token or zero amount")
    require(isinstance(evt["sender"], str) and re.fullmatch(r"-?[0-9]+:[0-9a-fA-F]{64}", evt["sender"]),
            "invalid Shellnet sender in decoded event")
    return {"recipient": recipient, "token_id": token, "amount_raw": str(amount)}


def run_local(program, args, folder, env):
    try:
        p = subprocess.run([str(program), *args], cwd=folder, env=env, stdin=subprocess.DEVNULL,
                           stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=12, check=False)
    except subprocess.TimeoutExpired as e:
        raise Invalid("local TVM decoder timed out") from e
    except OSError as e:
        raise Invalid("local TVM decoder could not start") from e
    require(p.returncode == 0 and len(p.stdout) <= 65536, "local TVM decoder failed or returned oversized output")
    return p.stdout


def decode_boc(raw, program, abi, metadata=None):
    require(isinstance(raw, bytes) and 4 < len(raw) <= 96*1024
            and raw.startswith(b"\xb5\xee\x9c\x72"), "invalid message BOC")
    p = program.resolve(strict=True)
    require(p.is_file(), "TVM CLI path must point to a trusted installed executable")
    with abi.open("rb") as f:
        abi_data = f.read(128*1024 + 1)
    require(len(abi_data) <= 128*1024 and hashlib.sha256(abi_data).hexdigest() == ABI_SHA256,
            "ABI SHA-256 does not match the pinned official Bridge v0.10.0 release")
    with tempfile.TemporaryDirectory(prefix="bridge-decode-") as work:
        root = Path(work)
        msg, local_abi, config = root/"message.boc", root/"eccBridge.abi.json", root/"isolated-config.json"
        msg.write_bytes(raw)
        local_abi.write_bytes(abi_data)
        env = {"HOME": work, "USERPROFILE": work, "XDG_CONFIG_HOME": work}
        if os.name == "nt":
            env.update({k: os.environ[k] for k in ("SystemRoot", "WINDIR") if k in os.environ})
        version = run_local(p, ["version"], work, env).decode()
        require(re.search(r"(?m)^(?:tonos_cli|tvm-cli) 3\.1\.0\s*$", version)
                and f"COMMIT_ID: {DECODER_COMMIT}" in version, "unqualified TVM CLI build; use the official 3.1.0 release")
        result = run_local(p, ["--config", str(config), "--json", "decode", "msg", str(msg),
                               "--abi", str(local_abi)], work, env)
        doc = decode(result)
        fields = withdrawal_fields(doc)
        if metadata is not None:
            timestamp = unsigned(doc["Header"].get("created_at"), 32, "source message timestamp")
            require(timestamp > 0, "source message timestamp is unavailable")
            metadata["timestamp"] = timestamp
            metadata["sender_account"] = hx(doc["BodyCall"]["WithdrawalInitiated"]["sender"].split(":",1)[1],64,"sender account")
        return fields
