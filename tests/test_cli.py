"""Tests for command line parsing and settings precedence."""

import logging
from logging.handlers import RotatingFileHandler

import pytest

import server
from hutch.cli import BuildParser, BuildSettings
from hutch.config import LoadSettings
from hutch.welcome import HasLoginSound, LOGIN_SOUND_MAX_BYTES

MAC = "aabbccddeeff"
OTHER_MAC = "001122334455"


@pytest.fixture(name="project")
def ProjectFixture(tmp_path):
    folder = tmp_path / "project"
    folder.mkdir()
    return folder


def _Settings(project, argv, environ=None):
    return BuildSettings(BuildParser().parse_args(argv), environ or {}, project)


def TestDefaults(project):
    settings = _Settings(project, [])
    assert (settings.httpPort, settings.xmppPort) == (8080, 5222)
    assert settings.logLevel == "INFO" and settings.logFile is None and settings.accessLog
    assert settings.stateDir == project / "data"


def TestPrecedence(project):
    environ = {"HUTCH_HTTP_PORT": "1002", "HUTCH_XMPP_PORT": "2002"}
    settings = _Settings(project, ["--http-port", "1003"], environ)
    assert (settings.httpPort, settings.xmppPort, settings.publicHost) == (1003, 2002, "localhost")


def TestEnvFileIsIgnored(project, monkeypatch):
    (project / ".env").write_text("HUTCH_HTTP_PORT=1001\n")
    monkeypatch.chdir(project)
    assert _Settings(project, []).httpPort == 8080


@pytest.mark.parametrize("argv", [
    ["-p", "81"], ["--port", "81"], ["-v"], ["--verbose"], ["-q"], ["--quiet"], ["-h"],
    ["--env-file", "x"], ["--http-host", "0.0.0.0"], ["--xmpp-host", "0.0.0.0"],
])
def TestRemovedOptionsRejected(project, argv):
    with pytest.raises(SystemExit) as raised:
        _Settings(project, argv)
    assert raised.value.code == 2


def TestAllOptions(project, tmp_path):
    bootcode = tmp_path / "boot.bin"
    settings = _Settings(project, [
        "--listen-host", "0.0.0.0", "--xmpp-port", "5300",
        "--public-host", "rabbit.example.test", "--allow-device", "AA:BB:CC:DD:EE:FF",
        "--allow-device", OTHER_MAC, "--bootcode", str(bootcode), "--state-dir", str(tmp_path),
        "--log-level", "error", "--log-file", str(tmp_path / "a.log"), "--no-access-log",
    ], {"HUTCH_ALLOWED_DEVICES": "ffffffffffff"})
    assert (settings.listenHost, settings.xmppPort) == ("0.0.0.0", 5300)
    assert settings.publicHost == "rabbit.example.test"
    assert settings.allowedDevices == {MAC, OTHER_MAC}
    assert (settings.bootcodePath, settings.stateDir) == (bootcode, tmp_path)
    assert settings.logLevel == "ERROR" and settings.logFile == tmp_path / "a.log"
    assert not settings.accessLog


def TestListenHost(project):
    assert _Settings(project, []).listenHost == "127.0.0.1"
    environ = {"HUTCH_LISTEN_HOST": "0.0.0.0"}
    assert _Settings(project, [], environ).listenHost == "0.0.0.0"
    assert _Settings(project, ["--listen-host", "::1"], environ).listenHost == "::1"


def TestLogLevelOverridesEnvironment(project):
    settings = _Settings(project, ["--log-level", "debug"], {"HUTCH_LOG_LEVEL": "ERROR"})
    assert settings.logLevel == "DEBUG"


def TestAccessLogCanBeReenabled(project):
    assert not _Settings(project, [], {"HUTCH_ACCESS_LOG": "false"}).accessLog
    assert _Settings(project, ["--access-log"], {"HUTCH_ACCESS_LOG": "false"}).accessLog


def TestRelativePaths(project, tmp_path, monkeypatch):
    caller = tmp_path / "caller"
    caller.mkdir()
    monkeypatch.chdir(caller)
    settings = _Settings(project, ["--log-file", "run.log"], {"HUTCH_STATE_DIR": "./data"})
    assert settings.logFile == caller / "run.log"  # command line: caller's folder
    assert settings.stateDir == project / "data"  # environment: project folder


@pytest.mark.parametrize("argv", [
    ["--http-port", "x"], ["--xmpp-port", "-1"], ["--http-port", "70000"],
    ["--allow-device", "junk"], ["--log-level", "loud"], ["--http", "1"],
    ["--unknown"],
])
def TestBadArgumentsExitWithStatus2(project, argv):
    with pytest.raises(SystemExit) as raised:
        _Settings(project, argv)
    assert raised.value.code == 2


@pytest.mark.parametrize("env", [
    {"HUTCH_HTTP_PORT": "abc"}, {"HUTCH_LOG_LEVEL": "LOUD"}, {"HUTCH_ACCESS_LOG": "maybe"},
    {"HUTCH_ALLOWED_DEVICES": "junk"},
])
def TestBadEnvironmentRejected(env):
    with pytest.raises(ValueError):
        LoadSettings(env)


def TestMainReturns2OnBadSettings(monkeypatch, capsys):
    monkeypatch.setenv("HUTCH_HTTP_PORT", "abc")
    assert server.Main([]) == 2
    assert "Invalid port" in capsys.readouterr().err


def TestMainReturns2WhenLogFileUnusable(tmp_path, capsys):
    blocker = tmp_path / "file"
    blocker.write_text("")
    assert server.Main(["--log-file", str(blocker / "a.log")]) == 2
    assert "error" in capsys.readouterr().err


def TestConfigureLogging(project, tmp_path):
    root = logging.getLogger()
    original, originalLevel = root.handlers[:], root.level
    try:
        server.ConfigureLogging(_Settings(project, ["--log-level", "WARNING", "--log-file", str(tmp_path / "x" / "a.log")]))
        assert root.level == logging.WARNING
        assert any(isinstance(item, RotatingFileHandler) for item in root.handlers)
    finally:
        for handler in root.handlers[:]:
            root.removeHandler(handler)
            handler.close()
        for handler in original:
            root.addHandler(handler)
        root.setLevel(originalLevel)


def TestLoginSoundSetting(project, tmp_path):
    assert _Settings(project, []).loginSoundPath == project / "sounds" / "bunny3.mp3"
    environ = {"HUTCH_LOGIN_SOUND": "other/hello.mp3"}
    assert _Settings(project, [], environ).loginSoundPath == project / "other" / "hello.mp3"
    chosen = tmp_path / "cli.mp3"
    assert _Settings(project, ["--login-sound", str(chosen)], environ).loginSoundPath == chosen


def TestDefaultLoginSoundIsInTheRepository():
    path = LoadSettings({}, server.PROJECT_DIR).loginSoundPath
    assert HasLoginSound(path) and path.stat().st_size <= LOGIN_SOUND_MAX_BYTES


@pytest.mark.parametrize("size, level, expected", [
    (None, logging.INFO, "No login sound"),
    (100, logging.INFO, "100 bytes"),
    (300_000, logging.WARNING, "cuts it off"),
])
def TestLoginSoundIsReportedAtStartup(tmp_path, caplog, size, level, expected):
    path = tmp_path / "login.mp3"
    if size is not None:
        path.write_bytes(bytes(size))
    with caplog.at_level(logging.INFO, logger="hutch"):
        server.LogLoginSound(path)
    (record,) = caplog.records
    assert record.levelno == level and expected in record.getMessage()
