"""Read the pinned v0.10.0 WithdrawalInitiated encoding without a TVM runtime.

This is not a general ABI/BOC decoder. Unsupported message formats fail closed.
"""
from bridge_cell import parse_cells
from bridge_decode import withdrawal_fields
from tracker import require

EVENT_ID = bytes.fromhex("728804fc")


class Bits:
    def __init__(self, descriptors, data):
        unused = 0
        if descriptors[1] & 1:
            unused = (data[-1] & -data[-1]).bit_length()
        self.left = len(data) * 8 - unused
        self.word = int.from_bytes(data, "big") >> unused

    def take(self, n):
        require(0 < n <= self.left, "truncated WithdrawalInitiated bit field")
        self.left -= n
        return (self.word >> self.left) & ((1 << n) - 1)


def std_address(bits):
    require(bits.take(3) == 0b100, "expected standard internal address without anycast")
    workchain = bits.take(8)
    if workchain >= 128:
        workchain -= 256
    return f"{workchain}:{bits.take(256):064x}"


def decode_native(raw, metadata=None):
    entries = parse_cells(raw)
    require(len(entries) == 4, "expected exactly four WithdrawalInitiated cells")
    ds, data, refs = entries[0]
    require(refs == [1], "expected one referenced TVM event body")
    header = Bits(ds, data)
    require(header.take(2) == 0b11, "expected an external outbound message")
    source = std_address(header)
    require(header.take(2) == 0b01 and header.take(9) == 256,
            "expected the 256-bit Shellnet external destination")
    destination = f":{header.take(256):064x}"
    header.take(64)  # created_lt, not used as event time
    timestamp = header.take(32)
    require(timestamp > 0, "source message timestamp is unavailable")
    require(header.take(2) == 0b01 and header.left == 0,
            "expected no StateInit and a referenced event body")

    ds, data, refs = entries[1]
    require(len(refs) == 2 and set(refs) == {2, 3} and ds == b"\x02\x98",
            "unsupported WithdrawalInitiated body layout")
    require(data[:4] == EVENT_ID, "unexpected WithdrawalInitiated ABI selector")
    rd, recipient, _ = entries[refs[0]]
    sd, sender, _ = entries[refs[1]]
    require(rd == b"\x00\x28" and sd == b"\x00\x43",
            "expected exact recipient and sender leaf cells in ABI order")
    sender_bits = Bits(sd, sender)
    address = std_address(sender_bits)
    require(sender_bits.left == 0, "unexpected sender bits")

    def number(x):
        return str(int.from_bytes(x, "big"))

    event = {"dstChainId": number(data[4:36]), "recipient": recipient.hex(),
             "amount": number(data[36:52]), "tokenId": number(data[52:56]),
             "dstBridge": number(data[56:76]), "sender": address}
    fields = withdrawal_fields({"Type": "external outbound message",
                                "Header": {"source": source, "destination": destination},
                                "BodyCall": {"WithdrawalInitiated": event}})
    if metadata is not None:
        metadata.update(timestamp=timestamp, sender_account=address.split(":", 1)[1])
    return fields
