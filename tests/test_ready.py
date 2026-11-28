"""Tests for the ready file (a signal for the supervisor of a container)."""

import asyncio
import os
import time

import server
from hutch.cli import BuildParser, BuildSettings
from hutch.config import LoadSettings, Settings
from hutch.ready import WriteReadyFile


def TestNoPathWritesNothing():
    assert WriteReadyFile(None) is False


def TestWritesTimeAndLeavesNoTempFile(tmp_path):
    target = tmp_path / "ready"
    before = time.time()
    assert WriteReadyFile(target) is True
    assert before - 1 <= float(target.read_text()) <= time.time() + 1
    assert [item.name for item in tmp_path.iterdir()] == ["ready"]


def TestOverwritesAnOlderFile(tmp_path):
    target = tmp_path / "ready"
    target.write_text("0\n")
    assert WriteReadyFile(target) is True
    assert float(target.read_text()) > 1


def TestUnwritableFolderReturnsFalseWithoutRaising(tmp_path, caplog):
    assert WriteReadyFile(tmp_path / "missing" / "ready") is False
    assert "Could not write the ready file" in caplog.text


def TestSettingFromEnvironmentAndCommandLine(tmp_path):
    assert LoadSettings({}).readyFile is None
    project = tmp_path / "project"
    assert LoadSettings({"HUTCH_READY_FILE": "run/ready"}, baseDir=project).readyFile == project / "run" / "ready"
    args = BuildParser().parse_args(["--ready-file", str(tmp_path / "x")])
    settings = BuildSettings(args, {"HUTCH_READY_FILE": "other"}, project)
    assert settings.readyFile == tmp_path / "x"


async def TestServerWritesTheFileOnlyWhenListening(tmp_path):
    target = tmp_path / "ready"
    settings = Settings(allowedDevices=frozenset(), httpPort=0, xmppPort=0, stateDir=tmp_path, readyFile=target)
    stopEvent = asyncio.Event()
    task = asyncio.create_task(server.RunServer(settings, stopEvent))
    for _ in range(300):
        if target.exists():
            break
        await asyncio.sleep(0.01)
    assert target.exists()
    stopEvent.set()
    await asyncio.wait_for(task, 3)


async def TestServerWritesNothingWhenAPortIsBusy(tmp_path):
    import socket
    target = tmp_path / "ready"
    with socket.socket() as busy:
        busy.bind(("127.0.0.1", 0))
        busy.listen()
        settings = Settings(allowedDevices=frozenset(), httpPort=busy.getsockname()[1], xmppPort=0,
                            stateDir=tmp_path, readyFile=target)
        try:
            await server.RunServer(settings, asyncio.Event())
        except OSError:
            pass
    assert not target.exists()
    assert os.listdir(tmp_path) == []
