"""Violet packet format carried (base64) inside XMPP <message> stanzas.

Layout: 0x7F, then repeated [type(1) length(3, big endian) payload], then 0xFF.
"""

from __future__ import annotations

PACKET_AMBIENT = 0x04
PACKET_MESSAGE = 0x0A
PACKET_SLEEP = 0x0B

SERVICE_MOVE_LEFT_EAR = 4
SERVICE_MOVE_RIGHT_EAR = 5
SERVICE_NOSE = 8
SERVICE_TAICHI = 14  # how often the bootcode starts its own tai chi; 0 never
NOSE_OFF = 0
TAICHI_OFF = 0

PACKET_START = 0x7F
PACKET_END = 0xFF
MESSAGE_SEED = 35
MESSAGE_OFFSET = 47


def FramePackets(packets: list[tuple[int, bytes]]) -> bytes:
    """Wrap (type, payload) pairs into one framed packet buffer."""
    out = bytearray([PACKET_START])
    for packetType, payload in packets:
        out.append(packetType)
        out += len(payload).to_bytes(3, "big")
        out += payload
    out.append(PACKET_END)
    return bytes(out)


def ParsePackets(data: bytes) -> list[tuple[int, bytes]]:
    """Inverse of FramePackets. Raises ValueError on malformed input."""
    if len(data) < 2 or data[0] != PACKET_START or data[-1] != PACKET_END:
        raise ValueError("Packet buffer must start with 0x7F and end with 0xFF")
    body = data[1:-1]
    packets: list[tuple[int, bytes]] = []
    pos = 0
    while pos < len(body):
        if pos + 4 > len(body):
            raise ValueError("Truncated packet header")
        packetType = body[pos]
        length = int.from_bytes(body[pos + 1:pos + 4], "big")
        payload = body[pos + 4:pos + 4 + length]
        if len(payload) != length:
            raise ValueError("Truncated packet payload")
        packets.append((packetType, payload))
        pos += 4 + length
    return packets


def BuildAmbientPayload(services: dict[int, int]) -> bytes:
    """Ambient packet payload: 7F FF FF FE marker followed by (service, value) pairs."""
    out = bytearray(b"\x7f\xff\xff\xfe")
    for service, value in sorted(services.items()):
        out += bytes([service, value])
    return bytes(out)


def BuildSleepPayload(asleep: bool) -> bytes:
    return bytes([1 if asleep else 0])


def ObfuscateMessage(text: str) -> bytes:
    """Scramble a command message the way the bunny firmware expects it."""
    out = bytearray([0])
    previous = MESSAGE_SEED
    for char in text.encode("ascii"):
        inverse = pow(1 + 2 * previous, -1, 256)
        out.append((inverse * char + MESSAGE_OFFSET) % 256)
        previous = char
    return bytes(out)


def DeobfuscateMessage(payload: bytes) -> str:
    current = MESSAGE_SEED
    chars = bytearray()
    for code in payload[1:]:
        current = ((code - MESSAGE_OFFSET) * (1 + 2 * current)) % 256
        chars.append(current)
    return chars.decode("ascii", errors="replace")


def BuildMessagePacket(text: str) -> bytes:
    """A complete framed packet carrying one command message (e.g. 'CH path')."""
    return FramePackets([(PACKET_MESSAGE, ObfuscateMessage(text))])


def BuildInitPacket(taichi: int = TAICHI_OFF) -> bytes:
    """Packet sent in answer to the bunny's boot-time 'sources' query: nose off, ears at 0, awake.

    The tai chi value is always sent: a bunny that reconnects without rebooting keeps the old one otherwise.
    """
    ambient = BuildAmbientPayload({
        SERVICE_NOSE: NOSE_OFF,
        SERVICE_MOVE_LEFT_EAR: 0,
        SERVICE_MOVE_RIGHT_EAR: 0,
        SERVICE_TAICHI: taichi,
    })
    return FramePackets([(PACKET_AMBIENT, ambient), (PACKET_SLEEP, BuildSleepPayload(False))])
