"""Minimal XMPP server speaking just enough of the Violet dialect for a Nabaztag:tag."""

from __future__ import annotations

import asyncio
import base64
import logging
import re
from enum import Enum, auto

from hutch import xmppAuth
from hutch.config import Settings, TryNormalizeMac
from hutch.devices import DeviceStore
from hutch.packets import BuildInitPacket, BuildMessagePacket
from hutch.events import Action, BuildProgram, CronRule, EventConfig

LOG = logging.getLogger("hutch.xmpp")

STREAM_ID_PRE_AUTH = "2173750751"
STREAM_ID_POST_AUTH = "1331400675"
XML_HEADER = "<?xml"
READ_SIZE = 4096
MAX_BUFFER = 65536
READ_TIMEOUT_SECONDS = 600
SEND_TIMEOUT_SECONDS = 10
# How long the bunny keeps a message it cannot run yet (it is busy or asleep).
LOGIN_TTL_SECONDS = 604800
CRON_TTL_SECONDS = 300  # a timed action is stale soon after its time
CLICK_TTL_SECONDS = 30  # the answer to a button press is expected at once

IQ_PATTERN = re.compile(r"<iq\s+([^>]*?)/?>(.*)</iq>", re.DOTALL)
ATTR_PATTERN = re.compile(r"""(\w+)=['"]([^'"]*)['"]""")
REGISTER_PATTERN = re.compile(
    r"<query xmlns=['\"]violet:iq:register['\"]><username>([0-9a-f]*)</username>"
    r"<password>([0-9a-f]*)</password></query>"
)
RESPONSE_BODY_PATTERN = re.compile(r"<response[^>]*>(.*)</response>", re.DOTALL)
RESOURCE_PATTERN = re.compile(r"<(bind|unbind)[^>]*><resource>([^<]*)</resource></(?:bind|unbind)>")
PRESENCE_PATTERN = re.compile(r"<presence from='([^']*)' id='([^']*)'")
CLICK_PATTERN = re.compile(r"<clic>([0-9]+)</clic>")
# In a click that ended a running program: <event/> or <event>program id</event>.
INTERRUPT_PATTERN = re.compile(r"<event[ />]|<event>")
SOURCES_QUERY = "violet:iq:sources"
SESSION_NS = "urn:ietf:params:xml:ns:xmpp-session"
BIND_NS = "urn:ietf:params:xml:ns:xmpp-bind"
SASL_NS = "urn:ietf:params:xml:ns:xmpp-sasl"


class Stage(Enum):
    START = auto()
    AUTH = auto()
    REGISTER = auto()
    RESPONSE = auto()
    FINAL_ACK = auto()
    NEW_STREAM = auto()
    READY = auto()


class XmppSplitter:
    """Splits the byte stream from the bunny into complete XML frames.

    The firmware's output is not a well-formed XML document (the stream element never
    closes while running), so we cut frames with simple rules instead of an XML parser.
    """

    HEADER = re.compile(r"^(<\?xml[^>]*\?>\s*<stream:stream[^>]*>)")
    SELF_CLOSED = re.compile(r"^(<[^>]*/>)")
    CLOSING = re.compile(r"^(</[^>]*>)")
    TAG_NAME = re.compile(r"^<([^\s>/]+)")

    def __init__(self) -> None:
        self._buffer = ""

    def Feed(self, data: bytes) -> list[str]:
        self._buffer = (self._buffer + data.decode("utf-8", errors="replace")).lstrip()
        if len(self._buffer) > MAX_BUFFER:
            raise ValueError("XMPP buffer overflow")
        frames: list[str] = []
        while self._buffer:
            before = self._buffer
            frame = self._NextFrame()
            if frame is None:
                if self._buffer != before:
                    continue  # garbage was dropped; keep parsing what follows
                break
            frames.append(frame)
            self._buffer = self._buffer[len(frame):].lstrip()
        return frames

    def _NextFrame(self) -> str | None:
        for pattern in (self.HEADER, self.SELF_CLOSED, self.CLOSING):
            match = pattern.match(self._buffer)
            if match:
                return match.group(1)
        tag = self.TAG_NAME.match(self._buffer)
        if not tag:
            # Garbage that is not a tag: drop up to the next '<' so we do not stall.
            nextTag = self._buffer.find("<", 1)
            self._buffer = "" if nextTag == -1 else self._buffer[nextTag:]
            return None
        end = self._buffer.find(f"</{tag.group(1)}>")
        if end == -1:
            return None
        return self._buffer[:end + len(tag.group(1)) + 3]


def ParseIq(frame: str) -> tuple[dict[str, str], str] | None:
    """Return (attributes, inner content) of an <iq> frame."""
    match = IQ_PATTERN.search(frame)
    if not match:
        return None
    return dict(ATTR_PATTERN.findall(match.group(1))), match.group(2)


HIDDEN_CONTENT_TAGS = ("auth", "response", "challenge", "success", "failure")
OPENING_TAG = re.compile(r"^<[^>]*>")
DESCRIPTION_LIMIT = 200


def DescribeFrame(frame: str) -> str:
    """A log-safe description of a frame: never shows passwords, digests or other authentication content."""
    text = frame.strip()
    if text.startswith(XML_HEADER):
        return "stream header"
    tag = SplitterTag(text)
    if "<password>" in text or tag in HIDDEN_CONTENT_TAGS:
        opening = OPENING_TAG.match(text)
        return f"{opening.group(0) if opening else '<' + tag + '>'} ({len(text)} bytes, content hidden)"
    return " ".join(text.split())[:DESCRIPTION_LIMIT]


def SplitterTag(text: str) -> str:
    match = XmppSplitter.TAG_NAME.match(text)
    return match.group(1) if match else ""


def _Iq(attrOrder: list[str], attrs: dict[str, str], content: str | None) -> str:
    rendered = " ".join(f"{name}='{attrs[name]}'" for name in attrOrder)
    if content is None:
        return f"<iq {rendered}/>"
    return f"<iq {rendered}>{content}</iq>"


class BunnySession:
    """One connected bunny (one TCP connection)."""

    def __init__(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter,
                 server: "XmppServer") -> None:
        self._reader = reader
        self._writer = writer
        self._server = server
        self._stage = Stage.START
        self._splitter = XmppSplitter()
        self._nonce = ""
        self.mac: str | None = None
        self.resource = ""

    async def Run(self) -> None:
        peer = self._writer.get_extra_info("peername")
        LOG.info("Connection from %s", peer)
        try:
            while True:
                data = await asyncio.wait_for(self._reader.read(READ_SIZE), READ_TIMEOUT_SECONDS)
                if not data:
                    LOG.info("Connection %s closed by the device in stage %s", peer, self._stage.name)
                    break
                for frame in self._splitter.Feed(data):
                    LOG.debug("Received in stage %s: %s", self._stage.name, DescribeFrame(frame))
                    stage = self._stage.name
                    if not await self._HandleFrame(frame):
                        LOG.warning("Closing connection %s: the frame was not accepted in stage %s: %s",
                                    peer, stage, DescribeFrame(frame))
                        return
        except (asyncio.TimeoutError, ConnectionError, ValueError) as error:
            LOG.info("Closing connection %s: %r", peer, error)
        finally:
            self._server.Detach(self)
            self._writer.close()

    async def SendPacket(self, packet: bytes, ttlSeconds: int = LOGIN_TTL_SECONDS) -> None:
        """Deliver a framed Violet packet to the bunny as an XMPP message."""
        domain = self._server.domain
        body = base64.b64encode(packet).decode()
        stanza = (f"<message from='net.openjabnab.platform@{domain}/services' "
                  f"to='{self.mac}@{domain}/{self.resource}' id='hutch-{self._server.NextId()}'>"
                  f"<packet xmlns='violet:packet' format='1.0' ttl='{ttlSeconds}'>{body}</packet></message>")
        await self._Send(stanza)

    async def RunActions(self, actions: tuple[Action, ...], ttlSeconds: int = LOGIN_TTL_SECONDS) -> None:
        """Send the bunny one program that performs the actions."""
        await self.SendPacket(BuildMessagePacket(BuildProgram(actions)), ttlSeconds)

    @property
    def ready(self) -> bool:
        """Past the boot resource: the bunny takes messages sent to the resource it bound."""
        return self.mac is not None and self.resource not in ("", "boot")

    async def _Send(self, text: str) -> None:
        LOG.debug("Sending: %s", DescribeFrame(text))
        self._writer.write(text.encode())
        await self._writer.drain()

    async def _HandleFrame(self, frame: str) -> bool:
        """Process one frame. Returns False when the connection must be closed."""
        if not frame.strip():
            return True
        if self._stage is Stage.READY:
            return await self._HandleReady(frame)
        return await self._HandleAuth(frame)

    # ----- authentication -----

    async def _HandleAuth(self, frame: str) -> bool:
        stage = self._stage
        if stage is Stage.START:
            return await self._AuthStart(frame)
        if stage is Stage.AUTH:
            return await self._AuthChoose(frame)
        if stage is Stage.REGISTER:
            return await self._AuthRegister(frame)
        if stage is Stage.RESPONSE:
            return await self._AuthResponse(frame)
        if stage is Stage.FINAL_ACK:
            return await self._AuthFinalAck(frame)
        if stage is Stage.NEW_STREAM:
            return await self._AuthNewStream(frame)
        return False

    async def _AuthStart(self, frame: str) -> bool:
        if not frame.startswith(XML_HEADER):
            LOG.warning("The first frame is not an XML stream header")
            return False
        domain = self._server.domain
        await self._Send(
            f"<?xml version='1.0'?><stream:stream xmlns='jabber:client' "
            f"xmlns:stream='http://etherx.jabber.org/streams' id='{STREAM_ID_PRE_AUTH}' "
            f"from='{domain}' version='1.0' xml:lang='en'>"
            f"<stream:features><mechanisms xmlns='{SASL_NS}'><mechanism>DIGEST-MD5</mechanism>"
            f"<mechanism>PLAIN</mechanism></mechanisms>"
            f"<register xmlns='http://violet.net/features/violet-register'/></stream:features>")
        self._stage = Stage.AUTH
        return True

    async def _AuthChoose(self, frame: str) -> bool:
        parsed = ParseIq(frame)
        if parsed and parsed[0].get("type") == "get" and "violet:iq:register" in parsed[1]:
            attrs = {"id": parsed[0].get("id", ""), "type": "result",
                     "from": self._server.domain, "to": parsed[0].get("from", "")}
            content = ("<query xmlns='violet:iq:register'><instructions>Choose a username and "
                       "password to register with this server</instructions><username/>"
                       "<password/></query>")
            await self._Send(_Iq(["from", "id", "type"], attrs, content))
            self._stage = Stage.REGISTER
            return True
        if frame.startswith("<auth") and "DIGEST-MD5" in frame:
            self._nonce = xmppAuth.GenerateNonce()
            await self._Send(f"<challenge xmlns='{SASL_NS}'>"
                             f"{xmppAuth.BuildChallenge(self._nonce)}</challenge>")
            self._stage = Stage.RESPONSE
            return True
        LOG.warning("Unexpected frame in AUTH stage")
        return False

    async def _AuthRegister(self, frame: str) -> bool:
        parsed = ParseIq(frame)
        match = REGISTER_PATTERN.search(parsed[1]) if parsed else None
        if not parsed or parsed[0].get("type") != "set" or not match:
            LOG.warning("Registration request not understood")
            return False
        user, password = match.groups()
        mac = TryNormalizeMac(user)
        if mac is None or not self._server.store.IsAllowed(mac):
            LOG.warning("Registration refused: device not on the allowlist")
            return False
        try:
            secret = xmppAuth.DerivePassword(user, password)
        except ValueError:
            LOG.warning("Registration refused: the password could not be decoded")
            return False
        if not self._server.store.Register(mac, secret):
            LOG.warning("Registration refused for %s: already registered", mac)
            return False
        LOG.info("Registered device %s", mac)
        attrs = {"id": parsed[0].get("id", ""), "type": "result",
                 "from": self._server.domain, "to": parsed[0].get("from", "")}
        await self._Send(_Iq(["id", "type"], attrs, parsed[1]))
        self._stage = Stage.AUTH
        return True

    async def _AuthResponse(self, frame: str) -> bool:
        body = RESPONSE_BODY_PATTERN.search(frame)
        parsed = xmppAuth.ParseResponse(body.group(1)) if body else None
        if parsed is None:
            LOG.warning("The login response could not be parsed: %s",
                        xmppAuth.DescribeResponse(body.group(1)) if body else "no response body")
            return False
        mac = TryNormalizeMac(parsed.username)
        password = self._server.store.GetPassword(mac) if mac else None
        allowed = mac is not None and self._server.store.IsAllowed(mac)
        if not allowed or password is None or not xmppAuth.VerifyResponse(parsed, password, self._nonce):
            LOG.warning("Authentication failed")
            await self._Send(f"<failure xmlns='{SASL_NS}'><not-authorized/></failure>")
            # Stay connected, as a Jabber server does: the bunny reacts to the failure by warning the web
            # server and registering again, and it needs the stream for that (or it closes it itself).
            self._stage = Stage.AUTH
            return True
        self.mac = mac
        await self._Send(f"<challenge xmlns='{SASL_NS}'>"
                         f"{xmppAuth.BuildRspAuth(parsed, password)}</challenge>")
        self._stage = Stage.FINAL_ACK
        return True

    async def _AuthFinalAck(self, frame: str) -> bool:
        if not frame.startswith("<response"):
            LOG.warning("Expected the final login response")
            return False
        await self._Send(f"<success xmlns='{SASL_NS}'/>")
        self._stage = Stage.NEW_STREAM
        return True

    async def _AuthNewStream(self, frame: str) -> bool:
        if not frame.startswith(XML_HEADER):
            LOG.warning("Expected a new XML stream header after the login")
            return False
        domain = self._server.domain
        await self._Send(
            f"<?xml version='1.0'?><stream:stream xmlns='jabber:client' "
            f"xmlns:stream='http://etherx.jabber.org/streams' id='{STREAM_ID_POST_AUTH}' "
            f"from='{domain}' version='1.0' xml:lang='en'>"
            f"<stream:features><bind xmlns='{BIND_NS}'><required/></bind>"
            f"<unbind xmlns='{BIND_NS}'/><session xmlns='{SESSION_NS}'/></stream:features>")
        self._stage = Stage.READY
        self._server.Attach(self)
        LOG.info("Device %s authenticated", self.mac)
        return True

    # ----- authenticated traffic -----

    async def _HandleReady(self, frame: str) -> bool:
        if frame.startswith("<iq"):
            return await self._HandleIq(frame)
        if frame.startswith("<presence"):
            match = PRESENCE_PATTERN.match(frame)
            if match:
                sender, presenceId = match.groups()
                await self._Send(f"<presence from='{sender}' to='{sender}' id='{presenceId}'/>")
            return True
        if frame.startswith("<message"):
            await self._HandleDeviceEvent(frame)
            return True
        if frame.startswith("</stream:stream"):
            return False
        LOG.debug("Ignoring frame from %s", self.mac)
        return True

    async def _HandleDeviceEvent(self, frame: str) -> None:
        click = CLICK_PATTERN.search(frame)
        if "<button" in frame and click:
            await self._HandleClick(int(click.group(1)), INTERRUPT_PATTERN.search(frame) is not None)
        elif "<ears" in frame:
            LOG.info("Ears moved on %s", self.mac)
        else:
            LOG.info("Unknown message from %s", self.mac)

    async def _HandleClick(self, count: int, interrupted: bool) -> None:
        if interrupted:  # the press was meant to stop what was playing: do not start something new
            LOG.info("Button click x%s on %s stopped what it was doing", count, self.mac)
            return
        events = self._server.events
        actions = {1: events.click, 2: events.doubleClick}.get(count, ())
        if not actions or not self.ready:
            LOG.info("Button click x%s on %s", count, self.mac)
            return
        LOG.info("Button click x%s on %s; running %d action(s)", count, self.mac, len(actions))
        await self.RunActions(actions, CLICK_TTL_SECONDS)

    async def _HandleIq(self, frame: str) -> bool:
        parsed = ParseIq(frame)
        if parsed is None:
            return True
        attrs, content = parsed
        reply = {"id": attrs.get("id", ""), "type": "result",
                 "from": attrs.get("to", ""), "to": attrs.get("from", "")}
        resourceMatch = RESOURCE_PATTERN.search(content)
        if resourceMatch and resourceMatch.group(1) == "bind":
            self.resource = resourceMatch.group(2)
            jid = f"{self.mac}@{self._server.domain}/{self.resource}"
            await self._Send(_Iq(["id", "type"], reply,
                                 f"<bind xmlns='{BIND_NS}'><jid>{jid}</jid></bind>"))
        elif content.strip() == f"<session xmlns='{SESSION_NS}'/>":
            await self._Send(_Iq(["type", "to", "from", "id"], reply,
                                 f"<session xmlns='{SESSION_NS}'/>"))
        elif SOURCES_QUERY in content:
            packet = base64.b64encode(BuildInitPacket(self._server.events.taichi)).decode()
            await self._Send(_Iq(["from", "to", "id", "type"], reply,
                                 f"<query xmlns='{SOURCES_QUERY}'><packet xmlns='violet:packet' "
                                 f"format='1.0' ttl='604800'>{packet}</packet></query>"))
        elif resourceMatch and resourceMatch.group(1) == "unbind":
            await self._Send(_Iq(["id", "type"], reply, None))
            if resourceMatch.group(2) == "boot":
                actions = self._server.events.login
                LOG.info("Device %s finished booting; running %d login action(s)", self.mac, len(actions))
                if actions:
                    await self.RunActions(actions)
        else:
            LOG.warning("Unknown IQ from %s", self.mac)
        return True


class XmppServer:
    """Listens for bunnies and tracks the authenticated ones."""

    def __init__(self, settings: Settings, store: DeviceStore, events: EventConfig = EventConfig()) -> None:
        self.settings = settings
        self.events = events
        self.store = store
        self.domain = settings.publicHost
        self.sessions: dict[str, BunnySession] = {}
        self._server: asyncio.base_events.Server | None = None
        self._writers: set[asyncio.StreamWriter] = set()
        self._counter = 0

    def NextId(self) -> int:
        self._counter += 1
        return self._counter

    def Attach(self, session: BunnySession) -> None:
        if session.mac:
            self.sessions[session.mac] = session

    def Detach(self, session: BunnySession) -> None:
        if session.mac and self.sessions.get(session.mac) is session:
            del self.sessions[session.mac]

    async def RunCronRule(self, rule: CronRule) -> None:
        """Perform a timed event on every bunny that is connected now. Nothing is kept for later."""
        sessions = [session for session in self.sessions.values() if session.ready]
        if not sessions:
            LOG.info("Cron rule '%s': no bunny is connected", rule.name)
        for session in sessions:
            try:
                await asyncio.wait_for(session.RunActions(rule.actions, CRON_TTL_SECONDS), SEND_TIMEOUT_SECONDS)
                LOG.info("Cron rule '%s' sent to %s", rule.name, session.mac)
            except (asyncio.TimeoutError, OSError) as error:
                LOG.warning("Cron rule '%s' could not be sent to %s: %r", rule.name, session.mac, error)

    async def _OnConnect(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        self._writers.add(writer)
        try:
            await BunnySession(reader, writer, self).Run()
        finally:
            self._writers.discard(writer)

    async def Start(self) -> None:
        self._server = await asyncio.start_server(
            self._OnConnect, self.settings.listenHost, self.settings.xmppPort)

    @property
    def port(self) -> int:
        assert self._server is not None
        return self._server.sockets[0].getsockname()[1]

    async def Stop(self) -> None:
        if self._server:
            self._server.close()
            # wait_closed() waits for open connections, so drop them or shutdown would hang.
            for writer in list(self._writers):
                writer.transport.abort()
            await self._server.wait_closed()
