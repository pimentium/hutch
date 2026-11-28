"""Allowlist and credential store for bunnies."""

from __future__ import annotations

import json
import os
import tempfile
from pathlib import Path

from hutch.config import NormalizeMac

STORE_FILE = "devices.json"


class DeviceStore:
    """Allowed MACs plus the password each bunny registered on first connection.

    The bunny picks its own password at registration (trust on first use, but only for
    allowlisted MACs). The password is stored in a state file with 0600 permissions,
    because DIGEST-MD5 verification needs it in recoverable form.
    """

    def __init__(self, allowedDevices: frozenset[str], stateDir: Path) -> None:
        self._allowed = frozenset(NormalizeMac(mac) for mac in allowedDevices)
        self._path = stateDir / STORE_FILE
        self._passwords: dict[str, str] = self._Load()

    def IsAllowed(self, mac: str) -> bool:
        return mac in self._allowed

    def GetPassword(self, mac: str) -> str | None:
        return self._passwords.get(mac)

    def Register(self, mac: str, password: str) -> bool:
        """Store a password for an allowed MAC. False if not allowed or already registered."""
        if not self.IsAllowed(mac) or mac in self._passwords:
            return False
        self._passwords[mac] = password
        self._Save()
        return True

    def Forget(self, mac: str) -> None:
        """Drop a stored password so the bunny can register again (e.g. after a factory reset)."""
        if self._passwords.pop(mac, None) is not None:
            self._Save()

    def _Load(self) -> dict[str, str]:
        if not self._path.exists():
            return {}
        return json.loads(self._path.read_text())

    def _Save(self) -> None:
        self._path.parent.mkdir(parents=True, exist_ok=True)
        fd, tmpName = tempfile.mkstemp(dir=self._path.parent)
        with os.fdopen(fd, "w") as handle:
            json.dump(self._passwords, handle)
        os.chmod(tmpName, 0o600)
        os.replace(tmpName, self._path)
