"""Runtime configuration, read from a mapping of HUTCH_* variables."""

from __future__ import annotations

import os
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Mapping

MAC_PATTERN = re.compile(r"^[0-9a-f]{12}$")
LOG_LEVELS = ("DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL")
MAX_PORT = 65535
TRUE_VALUES = ("1", "true", "yes", "on")
FALSE_VALUES = ("0", "false", "no", "off")
DEFAULT_CONFIG_FILE = "hutch.yaml"


def NormalizeMac(value: str) -> str:
    """Return a MAC as 12 lowercase hex chars (accepts ':' and '-' separators)."""
    mac = value.strip().lower().replace(":", "").replace("-", "")
    if not MAC_PATTERN.match(mac):
        raise ValueError(f"Invalid MAC address: {value!r}")
    return mac


def TryNormalizeMac(value: str | None) -> str | None:
    """Like NormalizeMac but returns None instead of raising."""
    if value is None:
        return None
    try:
        return NormalizeMac(value)
    except ValueError:
        return None


def ParsePort(value: str) -> int:
    """A TCP port number; 0 lets the system pick a free one."""
    try:
        port = int(value)
    except ValueError:
        raise ValueError(f"Invalid port: {value!r}") from None
    if not 0 <= port <= MAX_PORT:
        raise ValueError(f"Port out of range 0-{MAX_PORT}: {port}")
    return port


def _ParseFlag(name: str, value: str) -> bool:
    flag = value.strip().lower()
    if flag in TRUE_VALUES:
        return True
    if flag in FALSE_VALUES:
        return False
    raise ValueError(f"{name} must be true or false, not {value!r}")


def _ParsePath(value: str, baseDir: Path | None) -> Path | None:
    """None for empty values. Relative paths are anchored at baseDir when given."""
    if not value.strip():
        return None
    path = Path(value.strip())
    return baseDir / path if baseDir is not None else path


@dataclass(frozen=True)
class Settings:
    allowedDevices: frozenset[str]
    publicHost: str = "localhost"
    listenHost: str = "127.0.0.1"
    httpPort: int = 8080
    xmppPort: int = 5222
    bootcodePath: Path | None = None
    stateDir: Path = Path("./data")
    logLevel: str = "INFO"
    logFile: Path | None = None
    accessLog: bool = True
    readyFile: Path | None = None
    configPath: Path | None = None  # events file; None: no events


def LoadSettings(env: Mapping[str, str] | None = None, baseDir: Path | None = None) -> Settings:
    """Build Settings from a mapping (defaults to os.environ). Raises ValueError if invalid."""
    source = os.environ if env is None else env
    rawDevices = source.get("HUTCH_ALLOWED_DEVICES", "")
    devices = frozenset(NormalizeMac(item) for item in rawDevices.split(",") if item.strip())
    logLevel = source.get("HUTCH_LOG_LEVEL", "INFO").upper()
    if logLevel not in LOG_LEVELS:
        raise ValueError(f"Unknown log level: {logLevel!r}")
    stateDir = _ParsePath(source.get("HUTCH_STATE_DIR", "") or "./data", baseDir)
    return Settings(
        allowedDevices=devices,
        publicHost=source.get("HUTCH_PUBLIC_HOST", "localhost"),
        listenHost=source.get("HUTCH_LISTEN_HOST", "127.0.0.1"),
        httpPort=ParsePort(source.get("HUTCH_HTTP_PORT", "8080")),
        xmppPort=ParsePort(source.get("HUTCH_XMPP_PORT", "5222")),
        bootcodePath=_ParsePath(source.get("HUTCH_BOOTCODE_PATH", ""), baseDir),
        stateDir=stateDir,
        logLevel=logLevel,
        logFile=_ParsePath(source.get("HUTCH_LOG_FILE", ""), baseDir),
        accessLog=_ParseFlag("HUTCH_ACCESS_LOG", source.get("HUTCH_ACCESS_LOG", "true") or "true"),
        readyFile=_ParsePath(source.get("HUTCH_READY_FILE", ""), baseDir),
        configPath=_ParsePath(source.get("HUTCH_CONFIG", "") or DEFAULT_CONFIG_FILE, baseDir),
    )
