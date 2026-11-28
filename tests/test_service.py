"""Tests for the service entry point (server.py) and the restart script (start.sh)."""

import asyncio
import json
import os
import signal
import socket
import subprocess
import sys
import time
from pathlib import Path

import pytest

import server
from hutch.config import Settings

ROOT = Path(__file__).resolve().parent.parent
START_SCRIPT = ROOT / "start.sh"
WAIT_SECONDS = 10

# Fake service: logs each start, then behaves as FAKE_PLAN says (one entry per start).
FAKE_SERVICE = """
import json, os, signal, sys, time
log = os.environ["FAKE_LOG"]
with open(log, "a") as handle:
    handle.write("start\\n")
with open(log + ".args", "w") as handle:
    json.dump(sys.argv[1:], handle)
plan = os.environ["FAKE_PLAN"].split(",")
with open(log) as handle:
    count = handle.read().count("start")
step = plan[min(count, len(plan)) - 1]
if step == "run":
    def Stop(*args):
        sys.exit(0)
    signal.signal(signal.SIGTERM, Stop)
    signal.signal(signal.SIGINT, Stop)
    with open(log, "a") as handle:
        handle.write("ready\\n")
    time.sleep(60)
if step == "selfterm":
    os.kill(os.getpid(), signal.SIGTERM)
    time.sleep(60)
sys.exit(int(step))
"""


def _DefaultSignals():
    # The test runner may have SIGINT ignored; a terminal session does not.
    signal.signal(signal.SIGINT, signal.SIG_DFL)


@pytest.fixture(name="launch")
def LaunchFixture(tmp_path):
    fake = tmp_path / "fake.py"
    fake.write_text(FAKE_SERVICE)
    log = tmp_path / "starts.log"
    processes = []

    def Launch(plan, delay="0", args=()):
        env = dict(os.environ, HUTCH_PYTHON=sys.executable, HUTCH_SERVICE=str(fake),
                   HUTCH_RESTART_DELAY=delay, FAKE_LOG=str(log), FAKE_PLAN=plan)
        process = subprocess.Popen([str(START_SCRIPT), *args], env=env, start_new_session=True,
                                   preexec_fn=_DefaultSignals)
        processes.append(process)
        return process, log

    yield Launch
    for process in processes:
        try:
            os.killpg(process.pid, signal.SIGKILL)
        except (ProcessLookupError, PermissionError):
            pass
        process.wait(WAIT_SECONDS)


def _WaitFor(log, text):
    deadline = time.monotonic() + WAIT_SECONDS
    while time.monotonic() < deadline:
        if log.exists() and text in log.read_text():
            return
        time.sleep(0.02)
    raise AssertionError(f"Timed out waiting for {text!r}")


def _Starts(log):
    return log.read_text().count("start")


def TestScriptExitsOnNormalExit(launch):
    process, log = launch("0")
    assert process.wait(WAIT_SECONDS) == 0
    assert _Starts(log) == 1


def TestScriptRestartsAfterFailures(launch):
    process, log = launch("1,3,0")
    assert process.wait(WAIT_SECONDS) == 0
    assert _Starts(log) == 3


def TestScriptDoesNotRestartAfterBadArguments(launch):
    process, log = launch("2,0")
    assert process.wait(WAIT_SECONDS) == 2
    assert _Starts(log) == 1


def TestScriptPassesArgumentsUnchanged(launch):
    args = ["--http-port", "81", "--log-file", "my logs/a b.log", "", "*", "-h"]
    process, log = launch("0", args=["--restart-delay", "0", *args, "--restart-delay=0"])
    assert process.wait(WAIT_SECONDS) == 0
    assert json.loads(Path(f"{log}.args").read_text()) == args


def TestScriptWorksWithoutArguments(launch):
    process, log = launch("0")
    assert process.wait(WAIT_SECONDS) == 0
    assert json.loads(Path(f"{log}.args").read_text()) == []


def TestScriptRestartDelayOption(launch):
    process, log = launch("1,0", delay="60", args=["--restart-delay", "0"])
    assert process.wait(WAIT_SECONDS) == 0
    assert _Starts(log) == 2


@pytest.mark.parametrize("args", [["--restart-delay"], ["--restart-delay", "soon"],
                                  ["--restart-delay="]])
def TestScriptRejectsBadRestartDelay(launch, args):
    process, log = launch("0", args=args)
    assert process.wait(WAIT_SECONDS) == 2
    assert not log.exists()


def _Run(command, cwd):
    env = dict(os.environ, HUTCH_PYTHON=sys.executable, NO_COLOR="1", PYTHON_COLORS="0")
    env.pop("HUTCH_SERVICE", None)
    return subprocess.run(command, cwd=cwd, env=env, capture_output=True, text=True,
                          timeout=WAIT_SECONDS)


def TestScriptHelpFromAnotherFolder(tmp_path):
    result = _Run([str(START_SCRIPT), "--help"], tmp_path)
    assert result.returncode == 0
    assert "usage: start.sh" in result.stdout and "--restart-delay" in result.stdout
    assert "usage: server.py" in result.stdout and "--http-port" in result.stdout


def TestServiceHelp(tmp_path):
    result = _Run([sys.executable, str(ROOT / "server.py"), "--help"], tmp_path)
    assert result.returncode == 0
    for option in ("--http-port", "--xmpp-port", "--log-level", "--log-file", "--allow-device"):
        assert option in result.stdout


@pytest.mark.parametrize("args", [["--nonsense"], ["--http-port", "99999"], ["-h"]])
def TestScriptStopsOnRealBadArguments(tmp_path, args):
    result = _Run([str(START_SCRIPT), *args], tmp_path)
    assert result.returncode == 2
    assert "restarting" not in result.stderr


def TestScriptDoesNotRestartAfterSigterm(launch):
    process, log = launch("selfterm")
    assert process.wait(WAIT_SECONDS) == 0
    assert _Starts(log) == 1


def TestScriptStopsOnCtrlC(launch):
    process, log = launch("run")
    _WaitFor(log, "ready")
    os.killpg(process.pid, signal.SIGINT)  # Ctrl-C signals the whole process group
    assert process.wait(WAIT_SECONDS) == 0
    assert _Starts(log) == 1


def TestScriptForwardsSigterm(launch):
    process, log = launch("run")
    _WaitFor(log, "ready")
    process.terminate()  # only the script receives it
    assert process.wait(WAIT_SECONDS) == 0
    assert _Starts(log) == 1


def TestScriptStopsDuringRestartDelay(launch):
    process, log = launch("1", delay="60")
    _WaitFor(log, "start")
    time.sleep(0.5)  # let the script reach its restart delay
    os.killpg(process.pid, signal.SIGINT)
    assert process.wait(WAIT_SECONDS) == 0
    assert _Starts(log) == 1


def _Settings(tmp_path, **overrides):
    values = dict(allowedDevices=frozenset(), httpPort=0, xmppPort=0, stateDir=tmp_path)
    values.update(overrides)
    return Settings(**values)


async def TestRunServerStopsWithConnectedClient(tmp_path, monkeypatch):
    started = []
    originalStart = server.XmppServer.Start

    async def Start(self):
        await originalStart(self)
        started.append(self)

    monkeypatch.setattr(server.XmppServer, "Start", Start)
    stopEvent = asyncio.Event()
    task = asyncio.create_task(server.RunServer(_Settings(tmp_path), stopEvent))
    while not started:
        await asyncio.sleep(0.01)
    reader, writer = await asyncio.open_connection("127.0.0.1", started[0].port)
    await asyncio.sleep(0.05)
    stopEvent.set()
    await asyncio.wait_for(task, 3)
    writer.close()


async def TestRunServerFailsWhenPortBusy(tmp_path):
    with socket.socket() as busy:
        busy.bind(("127.0.0.1", 0))
        busy.listen()
        settings = _Settings(tmp_path, httpPort=busy.getsockname()[1])
        with pytest.raises(OSError):
            await server.RunServer(settings, asyncio.Event())


@pytest.mark.parametrize("stopSignal", [signal.SIGINT, signal.SIGTERM])
def TestRealServiceExitsCleanlyOnSignal(tmp_path, stopSignal):
    # No HUTCH_* variables: only the arguments configure the service.
    env = {key: value for key, value in os.environ.items() if not key.startswith("HUTCH_")}
    logFile = tmp_path / "logs" / "service.log"
    command = [sys.executable, str(ROOT / "server.py"),
               "--allow-device", "aa:bb:cc:dd:ee:ff", "--http-port", "0", "--xmpp-port", "0",
               "--state-dir", str(tmp_path), "--log-file", str(logFile)]
    output = tmp_path / "console.log"
    with output.open("w") as handle:
        process = subprocess.Popen(command, env=env, stdout=handle, stderr=handle,
                                   preexec_fn=_DefaultSignals)
        try:
            _WaitFor(logFile, "Listening on")
            process.send_signal(stopSignal)
            assert process.wait(WAIT_SECONDS) == 0
        finally:
            process.kill()
    assert "Traceback" not in output.read_text()
    assert "Shutting down" in logFile.read_text() and "Shutting down" in output.read_text()
