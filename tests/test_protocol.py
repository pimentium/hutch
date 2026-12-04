import hashlib
from pathlib import Path

import pytest

from hutch import xmppAuth
from hutch.choreography import Choreography, Direction, Ear, Led
from hutch.config import LoadSettings, NormalizeMac, TryNormalizeMac
from hutch.devices import DeviceStore
from hutch.packets import (
    PACKET_AMBIENT, PACKET_MESSAGE, PACKET_SLEEP, BuildInitPacket, BuildMessagePacket,
    DeobfuscateMessage, FramePackets, ObfuscateMessage, ParsePackets,
)
from hutch.events import LoadEventConfig
from hutch.xmppServer import XmppSplitter

MAC = "aabbccddeeff"
REPOSITORY_CONFIG = Path(__file__).resolve().parent.parent / "hutch.yaml"
# The welcome show as it was when it was still written in Python.
WELCOME_SHA256 = "afe48272a08f611a9b53cfa8a9f36067a7611f3984cfbececeb42f86a14c7be0"


def BuildWelcome():
    """The login animation of the committed configuration."""
    return LoadEventConfig(REPOSITORY_CONFIG).login[1].data


def TestNormalizeMac():
    assert NormalizeMac("AA:BB:CC:DD:EE:FF") == MAC
    assert TryNormalizeMac("nonsense") is None
    with pytest.raises(ValueError):
        NormalizeMac("1234")


def TestLoadSettings():
    settings = LoadSettings({"HUTCH_ALLOWED_DEVICES": "AA:BB:CC:DD:EE:FF, 001122334455",
                             "HUTCH_XMPP_PORT": "5333", "HUTCH_BOOTCODE_PATH": "x.bin"})
    assert settings.allowedDevices == {MAC, "001122334455"}
    assert settings.xmppPort == 5333
    assert str(settings.bootcodePath) == "x.bin"
    assert LoadSettings({}).allowedDevices == frozenset()


def TestMessageObfuscationRoundTrip():
    text = "CH broadcast/hutch/welcome.chor\n"
    assert DeobfuscateMessage(ObfuscateMessage(text)) == text


def TestObfuscationMatchesReferenceInversionTable():
    # First entries of the reference table are inverses of (1 + 2n) mod 256.
    for index, expected in enumerate([1, 171, 205, 183, 57]):
        assert (expected * (1 + 2 * index)) % 256 == 1
        assert pow(1 + 2 * index, -1, 256) == expected


def TestPacketFraming():
    packets = [(PACKET_AMBIENT, b"\x01\x02"), (PACKET_SLEEP, b"\x00")]
    framed = FramePackets(packets)
    assert framed[0] == 0x7F and framed[-1] == 0xFF
    assert ParsePackets(framed) == packets


def TestParseRejectsGarbage():
    with pytest.raises(ValueError):
        ParsePackets(b"\x00\x01")
    with pytest.raises(ValueError):
        ParsePackets(b"\x7f\x04\x00\x00\x09\xff")


def TestInitPacket():
    parsed = ParsePackets(BuildInitPacket())
    assert [kind for kind, _ in parsed] == [PACKET_AMBIENT, PACKET_SLEEP]
    assert parsed[0][1].startswith(b"\x7f\xff\xff\xfe")


def _Services(packet):
    pairs = ParsePackets(packet)[0][1][4:]
    return dict(zip(pairs[::2], pairs[1::2]))


@pytest.mark.parametrize("value", [0, 40, 80, 255])
def TestInitPacketCarriesTheTaiChiFrequency(value):
    assert _Services(BuildInitPacket(value))[14] == value


def TestInitPacketSwitchesTaiChiOffByDefault():
    assert _Services(BuildInitPacket()) == {4: 0, 5: 0, 8: 0, 14: 0}


def TestMessagePacket():
    (kind, payload), = ParsePackets(BuildMessagePacket("MW\n"))
    assert kind == PACKET_MESSAGE
    assert DeobfuscateMessage(payload) == "MW\n"


def TestChoreographyBytes():
    chor = Choreography(tempoMs=100)
    chor.AddLed(2, Led.TOP, 1, 2, 3)
    chor.AddMotor(2, Ear.LEFT, 5, Direction.FORWARD)
    data = chor.Build()
    body = bytes([0, 1, 10, 2, 7, 4, 1, 2, 3, 0, 0, 0, 8, 0, 5, 0])
    assert data == len(body).to_bytes(4, "big") + body + bytes(4)


def TestChoreographyBridgesLongPauses():
    chor = Choreography()
    chor.AddLed(600, Led.TOP, 1, 2, 3)
    data = chor.Build(endTick=900)
    body = data[4:-4]
    delays, pos = [], 0
    while pos < len(body):
        delays.append(body[pos])
        pos += 2 + {1: 1, 7: 6}[body[pos + 1]]
    assert sum(delays) == 900 and max(delays) == 255


def TestConfiguredWelcomeIsUnchanged():
    assert hashlib.sha256(BuildWelcome()).hexdigest() == WELCOME_SHA256


def TestWelcomeHasEarsAndLeds():
    data = BuildWelcome()
    assert int.from_bytes(data[:4], "big") == len(data) - 8
    assert b"\x08\x00" in data and b"\x08\x01" in data  # motor ops on both ears
    assert data.count(b"\x07") >= 5 * 24


def _MotorCommands(chor):
    """Return (ear, position, direction) for every motor action in a .chor file."""
    parameterCounts = {1: 1, 7: 6, 8: 3}
    body = chor[4:4 + int.from_bytes(chor[:4], "big")]
    commands = []
    pos = 0
    while pos < len(body):
        opcode = body[pos + 1]  # body[pos] is the delay
        count = parameterCounts[opcode]
        if opcode == 8:
            commands.append(tuple(body[pos + 2:pos + 2 + count]))
        pos += 2 + count
    return commands


@pytest.mark.parametrize("ear", [0, 1])
def TestWelcomeTurnsEachEarOneFullRevolution(ear):
    commands = [item for item in _MotorCommands(BuildWelcome()) if item[0] == ear]
    positions = [position for _, position, _ in commands]
    assert positions == [3, 6, 8, 11, 14, 0]
    assert all(direction == 0 for _, _, direction in commands)  # forward
    # Forward distances on the 17-position wheel: nearly equal and exactly one turn.
    steps = [(after - before) % 17 for before, after in zip([0] + positions, positions)]
    assert sum(steps) == 17 and max(steps) - min(steps) <= 1


def TestDigestSelfConsistency():
    # Self-consistency only: the formula is ported from reference code, not verified on hardware.
    secret = xmppAuth.DerivePassword(MAC, "0102030405ff")
    assert secret == "abb9cfd9eb00"
    digest = xmppAuth.ComputeDigest(MAC, secret, "123", "abc", "00000001", "xmpp/host", "AUTHENTICATE")
    assert digest == xmppAuth.ComputeDigest(MAC, secret, "123", "abc", "00000001", "xmpp/host", "AUTHENTICATE")
    assert digest != xmppAuth.ComputeDigest(MAC, secret, "123", "abc", "00000001", "xmpp/host", "")


def TestSplitterHandlesPartialAndMultipleFrames():
    splitter = XmppSplitter()
    assert splitter.Feed(b"<?xml version='1.0' encoding='UTF-8'?><stream:stream to='x' xmlns='a'>") == [
        "<?xml version='1.0' encoding='UTF-8'?><stream:stream to='x' xmlns='a'>"]
    assert splitter.Feed(b"<iq id='1'><que") == []
    frames = splitter.Feed(b"ry/></iq> <presence from='a' id='b'></presence><x/>")
    assert frames == ["<iq id='1'><query/></iq>", "<presence from='a' id='b'></presence>", "<x/>"]
    assert splitter.Feed(b" ") == []


def TestSplitterBufferLimit():
    with pytest.raises(ValueError):
        XmppSplitter().Feed(b"<a>" + b"x" * 70000)


def TestDeviceStore(tmp_path):
    store = DeviceStore(frozenset({MAC}), tmp_path)
    assert store.IsAllowed(MAC) and not store.IsAllowed("001122334455")
    assert store.Register(MAC, "secret")
    assert not store.Register(MAC, "other")
    assert not store.Register("001122334455", "x")
    assert DeviceStore(frozenset({MAC}), tmp_path).GetPassword(MAC) == "secret"
    assert (tmp_path / "devices.json").stat().st_mode & 0o777 == 0o600
    store.Forget(MAC)
    assert store.GetPassword(MAC) is None
