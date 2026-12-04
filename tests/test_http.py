import pytest
from aiohttp.test_utils import TestClient, TestServer

from hutch.config import Settings
from hutch.devices import DeviceStore
from hutch.httpServer import CreateApp
from hutch.packets import BuildMessagePacket, DeobfuscateMessage, ParsePackets
from hutch.welcome import BuildWelcome, WELCOME_PATH

MAC = "aabbccddeeff"


@pytest.fixture(name="makeClient")
async def MakeClientFixture(tmp_path):
    clients = []

    async def Make(bootcode=True):
        path = tmp_path / "bootcode.bin"
        path.write_bytes(b"BOOT")
        settings = Settings(allowedDevices=frozenset({MAC}), publicHost="rabbit.example.test",
                            bootcodePath=path if bootcode else None, stateDir=tmp_path)
        client = TestClient(TestServer(CreateApp(settings, DeviceStore(settings.allowedDevices, tmp_path))))
        await client.start_server()
        clients.append(client)
        return client

    yield Make
    for client in clients:
        await client.close()


async def TestLocateAllowed(makeClient):
    client = await makeClient()
    response = await client.get("/vl/locate.jsp", params={"sn": "AA:BB:CC:DD:EE:FF"})
    assert response.status == 200
    assert await response.text() == (
        "ping rabbit.example.test\nbroad rabbit.example.test/broad\nxmpp_domain rabbit.example.test\n")


@pytest.mark.parametrize("params", [{"sn": "001122334455"}, {"sn": "junk"}, {}])
async def TestLocateRefusesUnknown(makeClient, params):
    client = await makeClient()
    assert (await client.get("/vl/locate.jsp", params=params)).status == 403


async def TestBootcode(makeClient):
    client = await makeClient()
    response = await client.get("/vl/bc.jsp", params={"m": MAC, "v": "1"})
    assert response.status == 200 and await response.read() == b"BOOT"
    assert (await client.get("/vl/bc.jsp", params={"m": "001122334455"})).status == 403


async def TestBootcodeMissing(makeClient):
    client = await makeClient(bootcode=False)
    assert (await client.get("/vl/bc.jsp", params={"m": MAC})).status == 503


def _BootcodeResourceUrl(broad, resource):
    """The bootcode's rule: a leading 'broadcast' is replaced by the locate.jsp 'broad' value."""
    if resource.startswith("broadcast"):
        return broad + resource[len("broadcast"):]
    return resource


async def TestWelcomeUrlAsBuiltByBootcode(makeClient):
    client = await makeClient()
    locate = await (await client.get("/vl/locate.jsp", params={"sn": MAC})).text()
    servers = dict(line.split(" ", 1) for line in locate.splitlines())
    (kind, payload), = ParsePackets(BuildMessagePacket(f"CH broadcast/{WELCOME_PATH}\n"))
    command, resource = DeobfuscateMessage(payload).strip().split(" ")
    url = _BootcodeResourceUrl(servers["broad"], resource)
    assert (command, url) == ("CH", "rabbit.example.test/broad/hutch/welcome.chor")
    response = await client.get(url[url.index("/"):])
    assert response.status == 200 and await response.read() == BuildWelcome()


@pytest.mark.parametrize("path", ["/hutch/welcome.chor", "/broadcast/hutch/welcome.chor",
                                  "/vl/p4.jsp"])
async def TestUnknownPaths(makeClient, path):
    client = await makeClient()
    assert (await client.get(path)).status == 404


async def TestLoginFailureReportIsAnswered(makeClient):
    client = await makeClient()
    assert (await client.get("/vl/sendMailXMPP.jsp?m=0019db9edbfa&d=x&r=y&v=1")).status == 200
