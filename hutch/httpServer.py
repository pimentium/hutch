"""HTTP endpoints the bunny calls while booting (locate, bootcode) plus choreography files."""

from __future__ import annotations

import logging

from aiohttp import web

from hutch.config import Settings, TryNormalizeMac
from hutch.devices import DeviceStore
from hutch.welcome import BROAD_DIR, BuildWelcome, HasLoginSound, LOGIN_SOUND_PATH, WELCOME_PATH

LOG = logging.getLogger("hutch.http")
SETTINGS_KEY = web.AppKey("settings", Settings)
STORE_KEY = web.AppKey("store", DeviceStore)


async def Locate(request: web.Request) -> web.Response:
    """Tell the bunny which hosts to use for ping, broadcast and XMPP."""
    mac = TryNormalizeMac(request.query.get("sn"))
    store = request.app[STORE_KEY]
    if mac is None or not store.IsAllowed(mac):
        LOG.warning("locate.jsp refused (unknown or invalid device)")
        return web.Response(status=403, text="Forbidden")
    host = request.app[SETTINGS_KEY].publicHost
    LOG.info("locate.jsp for %s", mac)
    return web.Response(text=f"ping {host}\nbroad {host}/{BROAD_DIR}\nxmpp_domain {host}\n")


async def Bootcode(request: web.Request) -> web.Response:
    """Serve the bootcode binary to allowlisted bunnies."""
    mac = TryNormalizeMac(request.query.get("m"))
    store = request.app[STORE_KEY]
    if mac is None or not store.IsAllowed(mac):
        LOG.warning("bc.jsp refused (unknown or invalid device)")
        return web.Response(status=403, text="Forbidden")
    path = request.app[SETTINGS_KEY].bootcodePath
    if path is None or not path.is_file():
        LOG.error("Bootcode file is not configured or missing")
        return web.Response(status=503, text="Bootcode not available")
    LOG.info("bc.jsp for %s (version %s)", mac, request.query.get("v", "?"))
    return web.Response(body=path.read_bytes(), content_type="application/octet-stream")


async def Welcome(request: web.Request) -> web.Response:
    return web.Response(body=BuildWelcome(), content_type="application/octet-stream")


async def LoginSound(request: web.Request) -> web.StreamResponse:
    path = request.app[SETTINGS_KEY].loginSoundPath
    if not HasLoginSound(path):
        LOG.warning("The login sound was requested but there is no usable file")
        return web.Response(status=404, text="Not Found")
    return web.Response(body=path.read_bytes(), content_type="application/octet-stream")


async def LoginFailed(request: web.Request) -> web.Response:
    """The bunny calls this when its XMPP login failed, just before it registers again."""
    LOG.warning("The bunny reports a failed login (sendMailXMPP.jsp)")
    return web.Response(text="")


async def NotFound(request: web.Request) -> web.Response:
    # Logged on purpose: it shows what a real bunny asks for that we do not implement yet.
    LOG.warning("Unhandled request: %s %s", request.method, request.path)
    return web.Response(status=404, text="Not Found")


def CreateApp(settings: Settings, store: DeviceStore) -> web.Application:
    app = web.Application()
    app[SETTINGS_KEY] = settings
    app[STORE_KEY] = store
    app.router.add_get("/vl/locate.jsp", Locate)
    app.router.add_get("/vl/bc.jsp", Bootcode)
    app.router.add_get("/vl/sendMailXMPP.jsp", LoginFailed)
    app.router.add_get(f"/{BROAD_DIR}/{WELCOME_PATH}", Welcome)
    app.router.add_get(f"/{BROAD_DIR}/{LOGIN_SOUND_PATH}", LoginSound)
    app.router.add_route("*", "/{tail:.*}", NotFound)
    return app
