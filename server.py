#!/usr/bin/env python3
"""Hutch service entry point: runs the HTTP and XMPP listeners in one event loop."""

from __future__ import annotations

import asyncio
import logging
import os
import signal
import sys
from logging.handlers import RotatingFileHandler
from pathlib import Path

from aiohttp import web
from aiohttp.log import access_logger

from hutch.cli import BuildParser, BuildSettings
from hutch.config import Settings
from hutch.devices import DeviceStore
from hutch.events import EventConfig, LoadEventConfig
from hutch.httpServer import CreateApp
from hutch.ready import WriteReadyFile
from hutch.scheduler import CronScheduler
from hutch.xmppServer import XmppServer

LOG = logging.getLogger("hutch")
PROJECT_DIR = Path(__file__).resolve().parent
STOP_SIGNALS = (signal.SIGINT, signal.SIGTERM)
SHUTDOWN_TIMEOUT_SECONDS = 3
LOG_FORMAT = "%(asctime)s %(levelname)s %(name)s: %(message)s"
LOG_FILE_MAX_BYTES = 5 * 1024 * 1024
LOG_FILE_BACKUPS = 3
EXIT_CONFIG_ERROR = 2  # start.sh does not restart on this status


async def RunServer(settings: Settings, stopEvent: asyncio.Event, events: EventConfig = EventConfig()) -> None:
    """Serve until stopEvent is set, then close both listeners."""
    store = DeviceStore(settings.allowedDevices, settings.stateDir)
    runner = web.AppRunner(CreateApp(settings, store, events), shutdown_timeout=SHUTDOWN_TIMEOUT_SECONDS,
                           access_log=access_logger if settings.accessLog else None)
    xmpp = XmppServer(settings, store, events)
    cronTask: asyncio.Task | None = None
    await runner.setup()
    try:
        await web.TCPSite(runner, settings.listenHost, settings.httpPort).start()
        await xmpp.Start()
        httpPort = runner.addresses[0][1]
        LOG.info("Listening on %s: HTTP port %s, XMPP port %s, %d device(s) allowed",
                 settings.listenHost, httpPort, xmpp.port, len(settings.allowedDevices))
        if not settings.allowedDevices:
            LOG.warning("No allowed devices configured: every device will be refused")
        LOG.info("Events: %d login, %d click, %d double click action(s), %d cron rule(s), tai chi %s, from %s",
                 len(events.login), len(events.click), len(events.doubleClick), len(events.cron),
                 "on" if events.taichi else "off", settings.configPath or "no configuration file")
        cronTask = asyncio.create_task(CronScheduler(events, xmpp.RunCronRule).Run())
        WriteReadyFile(settings.readyFile)  # both listeners are up: tell a supervisor (no-op without a ready file)
        await stopEvent.wait()
        LOG.info("Shutting down")
    finally:
        if cronTask:
            cronTask.cancel()
            await asyncio.gather(cronTask, return_exceptions=True)
        await xmpp.Stop()
        await runner.cleanup()


async def RunUntilSignalled(settings: Settings, events: EventConfig) -> None:
    """Run the server until Ctrl-C (SIGINT) or SIGTERM asks for a clean exit."""
    stopEvent = asyncio.Event()
    loop = asyncio.get_running_loop()
    for stopSignal in STOP_SIGNALS:
        loop.add_signal_handler(stopSignal, stopEvent.set)
    await RunServer(settings, stopEvent, events)


def ConfigureLogging(settings: Settings) -> None:
    """Log to the console and, if configured, to a rotating file. Raises OSError."""
    handlers: list[logging.Handler] = [logging.StreamHandler()]
    if settings.logFile:
        settings.logFile.parent.mkdir(parents=True, exist_ok=True)
        handlers.append(RotatingFileHandler(settings.logFile, maxBytes=LOG_FILE_MAX_BYTES,
                                            backupCount=LOG_FILE_BACKUPS))
    logging.basicConfig(level=settings.logLevel, format=LOG_FORMAT, handlers=handlers, force=True)


def Main(argv: list[str] | None = None) -> int:
    """Return 0 on a requested stop, 2 on bad arguments or settings. Other failures raise."""
    args = BuildParser().parse_args(argv)  # exits itself on --help or bad usage
    try:
        settings = BuildSettings(args, os.environ, PROJECT_DIR)
        ConfigureLogging(settings)
        events = LoadEventConfig(settings.configPath)
    except (ValueError, OSError) as error:
        print(f"server.py: error: {error}", file=sys.stderr)
        return EXIT_CONFIG_ERROR
    try:
        asyncio.run(RunUntilSignalled(settings, events))
    except KeyboardInterrupt:
        pass  # Ctrl-C before the signal handlers were installed
    return 0


if __name__ == "__main__":
    sys.exit(Main())
