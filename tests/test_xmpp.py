"""End-to-end XMPP tests with a scripted fake bunny (follows the reference-documented flow)."""

import asyncio
import base64
import re

import pytest

from hutch import xmppAuth
from hutch.config import Settings
from hutch.devices import DeviceStore
from hutch.events import ParseEventConfig
from hutch.packets import PACKET_AMBIENT, PACKET_MESSAGE, DeobfuscateMessage, ParsePackets
from hutch.xmppServer import XmppServer

MAC = "aabbccddeeff"
OTHER_MAC = "001122334455"
BUNNY_PASSWORD = "0123456789ab"
HEADER = "<?xml version='1.0' encoding='UTF-8'?><stream:stream to='h' xmlns='jabber:client' version='1.0'>"


class FakeBunny:
    def __init__(self, reader, writer):
        self.reader, self.writer = reader, writer

    async def Send(self, text):
        self.writer.write(text.encode())
        await self.writer.drain()

    async def Recv(self, until=None):
        data = b""
        while True:
            data += await asyncio.wait_for(self.reader.read(8192), 3)
            text = data.decode()
            if until is None or until in text:
                return text


@pytest.fixture(name="env")
async def EnvFixture(tmp_path):
    settings = Settings(allowedDevices=frozenset({MAC}), publicHost="h", xmppPort=0, stateDir=tmp_path)
    store = DeviceStore(settings.allowedDevices, tmp_path)
    events = ParseEventConfig({"events": {
        "login": {"actions": [{"animation": {"steps": [{"light": {"color": "red"}}]}}]},
        "cron": [{"name": "chime", "schedule": "0 * * * *",
                  "actions": [{"animation": {"steps": [{"lights_off": "all"}]}}]}]}}, tmp_path)
    server = XmppServer(settings, store, events)
    await server.Start()
    connections = []

    async def Connect():
        reader, writer = await asyncio.open_connection("127.0.0.1", server.port)
        connections.append(writer)
        return FakeBunny(reader, writer)

    yield server, store, Connect
    for writer in connections:
        writer.close()
    await server.Stop()


async def Register(bunny, mac=MAC):
    await bunny.Send(HEADER)
    await bunny.Recv("</stream:features>")
    await bunny.Send("<iq type='get' id='1'><query xmlns='violet:iq:register'/></iq>")
    await bunny.Recv("</iq>")
    await bunny.Send(f"<iq to='h' type='set' id='2'><query xmlns=\"violet:iq:register\">"
                     f"<username>{mac}</username><password>{BUNNY_PASSWORD}</password></query></iq>")


async def Login(bunny, mac=MAC, password=None):
    """Perform DIGEST-MD5 login; returns the response text after the final success."""
    secret = password or xmppAuth.DerivePassword(mac, BUNNY_PASSWORD)
    await bunny.Send("<auth xmlns='urn:ietf:params:xml:ns:xmpp-sasl' mechanism='DIGEST-MD5'/>")
    challenge = await bunny.Recv("</challenge>")
    nonce = re.search(r'nonce="([^"]*)"', base64.b64decode(
        re.search(r">(.*)</challenge>", challenge).group(1)).decode()).group(1)
    cnonce, nc, uri = "abcdef", "00000001", "xmpp/h"
    digest = xmppAuth.ComputeDigest(mac, secret, nonce, cnonce, nc, uri, "AUTHENTICATE")
    body = (f'username="{mac}",nonce="{nonce}",cnonce="{cnonce}",nc={nc},qop=auth,'
            f'digest-uri="{uri}",response={digest},charset=utf-8')
    await bunny.Send(f"<response xmlns='urn:ietf:params:xml:ns:xmpp-sasl'>"
                     f"{base64.b64encode(body.encode()).decode()}</response>")
    reply = await bunny.Recv()
    if "rspauth" in base64.b64decode(re.search(r">(.*)</challenge>", reply).group(1)).decode() \
            if "<challenge" in reply else False:
        await bunny.Send("<response xmlns='urn:ietf:params:xml:ns:xmpp-sasl'/>")
        return await bunny.Recv("<success")
    return reply


async def FullBoot(bunny):
    await Register(bunny)
    await bunny.Recv("</iq>")
    assert "<success" in await Login(bunny)
    await bunny.Send(HEADER)
    assert "<bind" in await bunny.Recv("</stream:features>")
    await bunny.Send("<iq type='set' id='3'><bind xmlns='urn:ietf:params:xml:ns:xmpp-bind'>"
                     "<resource>boot</resource></bind></iq>")
    assert f"{MAC}@h/boot" in await bunny.Recv("</iq>")
    await bunny.Send("<iq type='set' id='4'><session xmlns='urn:ietf:params:xml:ns:xmpp-session'/></iq>")
    await bunny.Recv("</iq>")
    await bunny.Send('<iq type="get" id="5"><query xmlns="violet:iq:sources">'
                     '<packet xmlns="violet:packet" format="1.0"/></query></iq>')
    return await bunny.Recv("</iq>")


async def TestFullBootRunsTheLoginActions(env):
    server, store, Connect = env
    bunny = await Connect()
    sources = await FullBoot(bunny)
    packetB64 = re.search(r"<packet[^>]*>(.*)</packet>", sources).group(1)
    assert ParsePackets(base64.b64decode(packetB64))[0][0] == PACKET_AMBIENT

    await bunny.Send("<iq type='set' id='6'><unbind xmlns='urn:ietf:params:xml:ns:xmpp-bind'>"
                     "<resource>boot</resource></unbind></iq>")
    text = await bunny.Recv("</message>")
    packet = re.search(r"<packet[^>]*>(.*)</packet>", text).group(1)
    (kind, payload), = ParsePackets(base64.b64decode(packet))
    assert kind == PACKET_MESSAGE
    assert DeobfuscateMessage(payload) == "CH broadcast/hutch/animation/1.chor\n"
    assert "ttl='604800'" in text
    assert MAC in server.sessions


async def TestBootTellsTheBunnyHowOftenToDoTaiChi(env):
    server, store, Connect = env
    server.events = ParseEventConfig({"taichi": "rare"}, store._path.parent)
    sources = await FullBoot(await Connect())
    packetB64 = re.search(r"<packet[^>]*>(.*)</packet>", sources).group(1)
    pairs = ParsePackets(base64.b64decode(packetB64))[0][1][4:]
    assert dict(zip(pairs[::2], pairs[1::2]))[14] == 40


async def _BootedBunnyWithButtonSounds(server, Connect, folder):
    for name in ("one.mp3", "two.mp3"):
        (folder / name).write_bytes(b"S")
    server.events = ParseEventConfig({"events": {
        "click": {"single": {"actions": [{"sound": "one.mp3"}]},
                  "double": {"actions": [{"sound": "two.mp3"}]}}}}, folder)
    bunny = await Connect()
    await FullBoot(bunny)
    for number, kind, resource in ((6, "bind", "idle"), (7, "unbind", "boot")):
        await bunny.Send(f"<iq type='set' id='{number}'><{kind} xmlns='urn:ietf:params:xml:ns:xmpp-bind'>"
                         f"<resource>{resource}</resource></{kind}></iq>")
        await bunny.Recv("/>" if kind == "unbind" else "</iq>")
    return bunny


def _Button(count, extra=""):
    return (f"<message from='{MAC}@h/idle' to='net.violet.platform@h' id='9'>"
            f"<button xmlns=\"violet:nabaztag:button\"><clic>{count}</clic>{extra}</button></message>")


@pytest.mark.parametrize("count, program", [(1, "MU broadcast/hutch/sound/1-one\nMW\n"),
                                            (2, "MU broadcast/hutch/sound/2-two\nMW\n")])
async def TestButtonPressRunsItsActions(env, tmp_path, count, program):
    server, _, Connect = env
    bunny = await _BootedBunnyWithButtonSounds(server, Connect, tmp_path)
    await bunny.Send(_Button(count))
    text = await bunny.Recv("</message>")
    packet = re.search(r"<packet[^>]*>(.*)</packet>", text).group(1)
    (kind, payload), = ParsePackets(base64.b64decode(packet))
    assert kind == PACKET_MESSAGE and DeobfuscateMessage(payload) == program
    assert "ttl='30'" in text and f"to='{MAC}@h/idle'" in text


@pytest.mark.parametrize("frame", [_Button(1, "<event/>"), _Button(2, "<event>7</event>"), _Button(3)])
async def TestPressThatRunsNothing(env, tmp_path, frame, caplog):
    """A press that stopped a running program, or a kind of press that has no event."""
    caplog.set_level("INFO", logger="hutch.xmpp")
    server, _, Connect = env
    bunny = await _BootedBunnyWithButtonSounds(server, Connect, tmp_path)
    await bunny.Send(frame)
    await bunny.Send(f"<presence from='{MAC}@h/idle' id='42'></presence>")
    assert "<message" not in await bunny.Recv("id='42'/>")
    assert "Button click x" in caplog.text


async def TestEarsTurnedByHandAreOnlyLogged(env, tmp_path, caplog):
    caplog.set_level("INFO", logger="hutch.xmpp")
    server, _, Connect = env
    bunny = await _BootedBunnyWithButtonSounds(server, Connect, tmp_path)
    await bunny.Send(f"<message from='{MAC}@h/idle' to='net.openjabnab.platform@h/services' id='9'>"
                     "<ears xmlns=\"violet:nabaztag:ears\"><left>5</left><right>0</right></ears></message>")
    await bunny.Send(f"<presence from='{MAC}@h/idle' id='42'></presence>")
    assert "<message" not in await bunny.Recv("id='42'/>")
    assert f"Ears moved on {MAC}" in caplog.text


async def TestCronRuleReachesABootedBunny(env, caplog):
    server, store, Connect = env
    rule = server.events.cron[0]
    with caplog.at_level("INFO", logger="hutch.xmpp"):
        await server.RunCronRule(rule)
    assert "no bunny is connected" in caplog.text

    bunny = await Connect()
    await FullBoot(bunny)
    session = server.sessions[MAC]
    assert not session.ready  # still on the boot resource
    await bunny.Send("<iq type='set' id='6'><bind xmlns='urn:ietf:params:xml:ns:xmpp-bind'>"
                     "<resource>idle</resource></bind></iq>")
    await bunny.Recv("</iq>")
    assert session.ready
    await server.RunCronRule(rule)
    text = await bunny.Recv("</message>")
    assert f"to='{MAC}@h/idle'" in text and "ttl='300'" in text
    packet = re.search(r"<packet[^>]*>(.*)</packet>", text).group(1)
    (_, payload), = ParsePackets(base64.b64decode(packet))
    assert DeobfuscateMessage(payload) == "CH broadcast/hutch/animation/2.chor\n"


async def TestUnknownDeviceCannotRegister(env):
    _, store, Connect = env
    bunny = await Connect()
    await Register(bunny, OTHER_MAC)
    assert await bunny.reader.read(100) == b""  # server closed the connection
    assert store.GetPassword(OTHER_MAC) is None


async def TestWrongPasswordRejected(env):
    _, store, Connect = env
    first = await Connect()
    await Register(first)
    await first.Recv("</iq>")
    second = await Connect()
    await second.Send(HEADER)
    await second.Recv("</stream:features>")
    assert "not-authorized" in await Login(second, password="deadbeef0000")


async def TestConnectionStaysOpenAfterFailedLoginSoTheBunnyCanRegisterAgain(env):
    _, store, Connect = env
    second = await Connect()
    await second.Send(HEADER)
    await second.Recv("</stream:features>")
    assert "not-authorized" in await Login(second, password="deadbeef0000")
    await second.Send("<iq type='get' id='r1'><query xmlns='violet:iq:register'/></iq>")
    assert "violet:iq:register" in await second.Recv("</iq>")


async def TestSecondRegistrationRejected(env):
    _, store, Connect = env
    first = await Connect()
    await Register(first)
    await first.Recv("</iq>")
    second = await Connect()
    await Register(second)
    assert await second.reader.read(100) == b""
    assert store.GetPassword(MAC) == xmppAuth.DerivePassword(MAC, BUNNY_PASSWORD)


async def TestGarbageDoesNotCrash(env):
    server, _, Connect = env
    bunny = await Connect()
    await bunny.Send("not xml at all")
    await bunny.Send("<auth/>")
    assert await bunny.reader.read(100) == b""
    other = await Connect()
    await other.Send(HEADER)
    assert "<stream:features>" in await other.Recv("</stream:features>")


# ---- diagnostics: why a connection ended (never with secrets) -------------------------------------

from hutch.xmppServer import DescribeFrame  # noqa: E402


def TestDescribeFrameHidesSecrets():
    assert DescribeFrame(HEADER) == "stream header"
    registration = ("<iq to='h' type='set' id='2'><query xmlns=\"violet:iq:register\">"
                    f"<username>{MAC}</username><password>{BUNNY_PASSWORD}</password></query></iq>")
    described = DescribeFrame(registration)
    assert BUNNY_PASSWORD not in described and "content hidden" in described
    response = "<response xmlns='urn:ietf:params:xml:ns:xmpp-sasl'>c2VjcmV0</response>"
    described = DescribeFrame(response)
    assert "c2VjcmV0" not in described and "<response xmlns=" in described and "content hidden" in described
    assert "violet:iq:sources" in DescribeFrame("<iq type='get' id='7'><query xmlns='violet:iq:sources'/></iq>")
    assert len(DescribeFrame("<iq>" + "x" * 1000 + "</iq>")) <= 200


async def TestCloseByDeviceIsLogged(env, caplog):
    caplog.set_level("INFO", logger="hutch.xmpp")
    _, _, Connect = env
    bunny = await Connect()
    await bunny.Send(HEADER)
    await bunny.Recv("</stream:features>")
    bunny.writer.close()
    for _ in range(100):
        if "closed by the device in stage AUTH" in caplog.text:
            break
        await asyncio.sleep(0.02)
    assert "closed by the device in stage AUTH" in caplog.text


async def TestRejectedFrameIsLoggedWithStageAndNoSecrets(env, caplog):
    caplog.set_level("INFO", logger="hutch.xmpp")
    _, _, Connect = env
    bunny = await Connect()
    await bunny.Send(HEADER)
    await bunny.Recv("</stream:features>")
    await bunny.Send("<auth xmlns='urn:ietf:params:xml:ns:xmpp-sasl' mechanism='DIGEST-MD5'/>")
    await bunny.Recv("</challenge>")
    await bunny.Send("<response xmlns='urn:ietf:params:xml:ns:xmpp-sasl'>@@secret@@</response>")
    for _ in range(100):
        if "Closing connection" in caplog.text:
            break
        await asyncio.sleep(0.02)
    assert "The login response could not be parsed" in caplog.text
    assert "not base64" in caplog.text or "@@secret@@" not in caplog.text
    assert "the frame was not accepted in stage RESPONSE" in caplog.text
    assert "@@secret@@" not in caplog.text


async def TestDebugLogShowsTheDialogueWithoutSecrets(env, caplog):
    caplog.set_level("DEBUG", logger="hutch.xmpp")
    _, _, Connect = env
    bunny = await Connect()
    await Register(bunny)
    await bunny.Recv("</iq>")
    await Login(bunny)
    assert "Received in stage START: stream header" in caplog.text
    assert "Sending: stream header" in caplog.text
    assert "Received in stage AUTH: <auth" in caplog.text
    assert BUNNY_PASSWORD not in caplog.text
    assert "rspauth" not in caplog.text


def TestDescribeResponseHidesNoncesAndDigest():
    body = ('username="aabbccddeeff",nonce="123",cnonce="abcdefghijklm",nc=00000001,qop=auth,'
            'digest-uri="xmpp/h",response=0123456789abcdef0123456789abcdef,charset=utf-8')
    text = xmppAuth.DescribeResponse(base64.b64encode(body.encode() + b"\x00").decode())
    assert 'username="aabbccddeeff"' in text and 'digest-uri="xmpp/h"' in text and "nc=00000001" in text
    for secret in ("123", "abcdefghijklm", "0123456789abcdef"):
        assert secret not in text
    assert text.count("<hidden>") == 3
    assert "empty or not base64" in xmppAuth.DescribeResponse("%%%")
    assert "username=" in xmppAuth.DescribeResponse(base64.b64encode(b"username=x").decode().rstrip("="))


async def TestUnparsableResponseShowsItsShapeButNotItsSecrets(env, caplog):
    caplog.set_level("INFO", logger="hutch.xmpp")
    _, _, Connect = env
    bunny = await Connect()
    await bunny.Send(HEADER)
    await bunny.Recv("</stream:features>")
    await bunny.Send("<auth xmlns='urn:ietf:params:xml:ns:xmpp-sasl' mechanism='DIGEST-MD5'/>")
    await bunny.Recv("</challenge>")
    body = ('username="aabbccddeeff",realm="x",nonce="999",cnonce="topsecretcnonce",nc=00000001,qop=auth,'
            'digest-uri="xmpp/h",response=deadbeefdeadbeef,charset=utf-8')
    await bunny.Send("<response xmlns='urn:ietf:params:xml:ns:xmpp-sasl'>"
                     f"{base64.b64encode(body.encode()).decode()}</response>")
    for _ in range(100):
        if "could not be parsed" in caplog.text:
            break
        await asyncio.sleep(0.02)
    assert 'realm="x"' in caplog.text
    assert "topsecretcnonce" not in caplog.text and "deadbeefdeadbeef" not in caplog.text


def TestResponseWithoutBase64PaddingIsStillParsed():
    body = ('username="aabbccddeeff",nonce="1",cnonce="abcdefghijklm",nc=00000001,qop=auth,'
            'digest-uri="xmpp/h",response=ab,charset=utf-8x')
    unpadded = base64.b64encode(body.encode()).decode().rstrip("=")
    assert xmppAuth.ParseResponse(unpadded) is not None
