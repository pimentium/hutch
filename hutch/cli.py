"""Command line arguments. Precedence: command line > environment > defaults."""

from __future__ import annotations

import argparse
from pathlib import Path
from typing import Callable, Mapping

from hutch.config import LOG_LEVELS, LoadSettings, NormalizeMac, ParsePort, Settings

DESCRIPTION = "Hutch: a self-hosted server for the Nabaztag:tag."
EPILOG = """\
Every option overrides the environment variable shown in brackets. Relative paths
given here are resolved against the current directory; relative paths in environment
variables against the project folder.

examples:
  server.py --http-port 80 --public-host bunny.example.com --listen-host 0.0.0.0
  server.py --log-level DEBUG --log-file data/hutch.log
"""

# argparse destination -> environment variable it overrides
OVERRIDES = {
    "publicHost": "HUTCH_PUBLIC_HOST",
    "listenHost": "HUTCH_LISTEN_HOST",
    "httpPort": "HUTCH_HTTP_PORT",
    "xmppPort": "HUTCH_XMPP_PORT",
    "bootcode": "HUTCH_BOOTCODE_PATH",
    "stateDir": "HUTCH_STATE_DIR",
    "logLevel": "HUTCH_LOG_LEVEL",
    "logFile": "HUTCH_LOG_FILE",
    "accessLog": "HUTCH_ACCESS_LOG",
    "readyFile": "HUTCH_READY_FILE",
    "loginSound": "HUTCH_LOGIN_SOUND",
}


def _ArgType(parse: Callable[[str], object]) -> Callable[[str], object]:
    """Make argparse show the parser's own error message."""
    def Convert(value: str) -> object:
        try:
            return parse(value)
        except ValueError as error:
            raise argparse.ArgumentTypeError(str(error)) from None
    return Convert


def _CliPath(value: str) -> str:
    return str(Path(value).expanduser().absolute())


def BuildParser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="server.py", description=DESCRIPTION, epilog=EPILOG, allow_abbrev=False,
        add_help=False, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--help", action="help", help="show this help message and exit")

    network = parser.add_argument_group("network")
    network.add_argument("--http-port", dest="httpPort", metavar="PORT", type=_ArgType(ParsePort),
                         help="HTTP port to listen on [HUTCH_HTTP_PORT, default 8080]")
    network.add_argument("--xmpp-port", dest="xmppPort", metavar="PORT", type=_ArgType(ParsePort),
                         help="XMPP port to listen on; the stock bootcode always connects to 5222 "
                              "[HUTCH_XMPP_PORT, default 5222]")
    network.add_argument("--listen-host", dest="listenHost", metavar="ADDRESS",
                         help="address both services listen on; 0.0.0.0 for all interfaces "
                              "[HUTCH_LISTEN_HOST, default 127.0.0.1]")
    network.add_argument("--public-host", dest="publicHost", metavar="HOST",
                         help="host name the bunny uses to reach this server, without port or "
                              "path; XMPP needs a DNS name, not an IP "
                              "[HUTCH_PUBLIC_HOST, default localhost]")

    devices = parser.add_argument_group("devices and files")
    devices.add_argument("--allow-device", dest="allowedDevices", metavar="MAC", action="append",
                         type=_ArgType(NormalizeMac),
                         help="allow this bunny; repeat for several. Replaces the configured list "
                              "[HUTCH_ALLOWED_DEVICES]")
    devices.add_argument("--bootcode", metavar="FILE", type=_CliPath,
                         help="bootcode file served to the bunny [HUTCH_BOOTCODE_PATH]")
    devices.add_argument("--state-dir", dest="stateDir", metavar="DIR", type=_CliPath,
                         help="folder for device credentials [HUTCH_STATE_DIR, default data]")

    devices.add_argument("--login-sound", dest="loginSound", metavar="FILE", type=_CliPath,
                         help="sound the bunny plays after it connects; no sound if the file does not exist "
                              "[HUTCH_LOGIN_SOUND, default sounds/bunny3.mp3 in the project folder]")

    logs = parser.add_argument_group("logging")
    logs.add_argument("--log-level", dest="logLevel", type=str.upper, choices=LOG_LEVELS,
                      help="how much to log [HUTCH_LOG_LEVEL, default INFO]")
    logs.add_argument("--log-file", dest="logFile", metavar="FILE", type=_CliPath,
                      help="also write the log to this file, rotated at 5 MB, 3 old files kept "
                           "[HUTCH_LOG_FILE]")
    logs.add_argument("--access-log", dest="accessLog", action=argparse.BooleanOptionalAction,
                      help="log each HTTP request [HUTCH_ACCESS_LOG, default on]")

    supervision = parser.add_argument_group("supervision")
    supervision.add_argument("--ready-file", dest="readyFile", metavar="FILE", type=_CliPath,
                             help="write this file once HTTP and XMPP are listening, for a supervisor such as "
                                  "the Docker deployment [HUTCH_READY_FILE]")
    return parser


def BuildSettings(args: argparse.Namespace, environ: Mapping[str, str],
                  baseDir: Path) -> Settings:
    """Merge environment and command line. Raises ValueError if the result is invalid."""
    merged = dict(environ)
    for destination, variable in OVERRIDES.items():
        value = getattr(args, destination)
        if value is not None:
            merged[variable] = str(value)
    if args.allowedDevices:
        merged["HUTCH_ALLOWED_DEVICES"] = ",".join(args.allowedDevices)
    return LoadSettings(merged, baseDir=baseDir)
