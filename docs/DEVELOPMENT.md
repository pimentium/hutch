# Developing Hutch

For people and AI assistants. Rules and decisions in short: [CLAUDE.md](../CLAUDE.md).
Bunny behaviour: [PROTOCOL.md](PROTOCOL.md). Using the server: [README.md](../README.md).

## Setup and daily commands

```bash
python3 -m venv .venv
.venv/bin/pip install -r requirements-dev.txt
```

```bash
.venv/bin/python -m pytest
```

```bash
./start.sh --log-level DEBUG --log-file data/hutch.log
```

Developed and tested on macOS with Python 3.15. The code targets 3.11+, which has not been tested.

## Architecture

One process, one asyncio event loop, two listeners sharing one `DeviceStore`.

| File | Role |
|---|---|
| `server.py` | entry point: arguments, logging, signals, start and stop |
| `start.sh` | restart loop around `server.py` |
| `hutch/cli.py` | `argparse` options; merges them over the environment |
| `hutch/config.py` | `Settings`, validation, MAC normalisation |
| `hutch/httpServer.py` | aiohttp app: `locate.jsp`, `bc.jsp`, event sounds and animations, logged 404 |
| `hutch/xmppServer.py` | frame splitter, per-connection state machine, session registry |
| `hutch/xmppAuth.py` | DIGEST-MD5 and the registration password transform |
| `hutch/devices.py` | allowlist and stored passwords (`data/devices.json`) |
| `hutch/packets.py` | packet framing and message scrambling |
| `hutch/choreography.py` | `.chor` builder |
| `hutch/events.py` | loads `hutch.yaml`, actions, the program sent to the bunny |
| `hutch/animation.py` | animation commands → `.chor` |
| `hutch/scheduler.py` | cron events |
| `hutch/ready.py` | writes the ready file once both listeners run (container health) |

`XmppServer.sessions` maps MAC → authenticated `BunnySession`; `SendPacket` and `RunActions` are the hooks a
future control API would use.

Session states: `START → AUTH → (REGISTER → AUTH) → RESPONSE → FINAL_ACK → NEW_STREAM → READY`.
Any unexpected frame before `READY` closes the connection.

### Adding an event or an action

- Event: a key under `events` in `ParseEventConfig`, a field in `EventConfig`, and a call of
  `BunnySession.RunActions` where it happens (button and ear messages arrive in `_HandleDeviceEvent`).
- Action: a dataclass with a `resource` in `events.py`, parsing in `_Parser.Action`, its commands in `BuildProgram`
  and, if it has a file, serving in `httpServer.Resource`.
- Animation command: a `_Timeline` method and an entry in `COMMANDS`. Avoid YAML words such as `on` and `off` as
  keys or names (YAML 1.1 reads them as booleans).
- Document it in the README, "Events".

## Conventions

- CamelCase classes, functions and methods; camelCase locals and parameters; UPPER_CASE constants.
  Names fixed by Python or libraries stay as they are.
- Popular libraries where they help (aiohttp). The XMPP dialect is non-standard, so it is hand written.
- Never log passwords, digests or whole authentication frames. MAC addresses do appear in logs.
- Placeholders only in committable files: `aa:bb:cc:dd:ee:ff`, `bunny.example.com`.

### Adding a setting

1. Field in `Settings` and parsing in `LoadSettings` (`HUTCH_*` variable).
2. Long option in `BuildParser` and an entry in `OVERRIDES`. No short forms or aliases.
3. README option table.
4. Tests for default, environment, command line and invalid value.

### Exit status contract (`server.py` ↔ `start.sh`)

| Status | Meaning | `start.sh` |
|---|---|---|
| 0, 130, 143 | requested or normal stop | exits |
| 2 | bad arguments or settings, unusable log file | exits with 2 |
| anything else | failure (crash, busy port) | restarts after `--restart-delay` |

`start.sh` must run on macOS bash 3.2 and must not `cd`, so that relative command line paths follow the
caller. `XmppServer.Stop` aborts open connections, otherwise shutdown hangs while a bunny is connected.

## Testing

- pytest with `pytest-asyncio`; test functions are named `Test*` (see `pytest.ini`).
- `test_xmpp.py` drives the server with a scripted fake bunny. It shares digest helpers with the server, so it
  proves self-consistency, not compatibility with hardware. Check protocol changes against the bootcode.
- `test_service.py` starts real processes: `start.sh` with a fake service (`HUTCH_SERVICE`, `HUTCH_PYTHON`),
  and `server.py` on free ports.
- External services are never contacted.

State in every report what was verified for real and what only with mocks.

## Bootcode

Proprietary Violet firmware, committed by the owner's decision (see CLAUDE.md). Its licence status is unclear: some
projects label OpenJabNab's copy GPL-2.0, others call it proprietary.

| File in `data/` | What it is |
|---|---|
| `bootcode.bin` | `bootcode.violet`, unchanged |
| `bunnycode.bin` | served to the bunny: the stock file after `tools/patchBootcode.py` |
| `bootcode.ojn.bin` | OpenJabNab's patched build; unused |

```bash
.venv/bin/python tools/patchBootcode.py
```

The tool only accepts the stock file (checksum) and overwrites bytes in place; each patch states the bytes it expects.
`tests/test_bootcode.py` checks that the committed file matches the tool and interprets two of the patched functions
with a very small interpreter of its own (not the bunny's virtual machine); the ear patch is checked by reading the
constant it stores. The opcodes and the file layout are those
of OpenJabNab's `bootcode/compiler/mtl_linux` (`vbc.h`, `vloader.c`, `vinterp.c`); no code from there is run or copied.
Function numbers were identified by disassembling the stock file and comparing with the bootcode sources.

Files in OpenJabNab under `http-wrapper/ojn_local/bootcode/`:

| File | Bytes | SHA-256 |
|---|---|---|
| `bootcode.violet` (stock, use this first) | 102354 | `59e91c6a432056ee94b7c8fe8a1eb7da23a9f4539b9c60e031290322bce4de53` |
| `bootcode.ojn` (patched, fallback) | 102621 | `4b051f42a647e55deacea95d30bdf14c31283cfc2048e3bbe78991e4df7e6724` |

The same values are published by the ClaraVnk/nabaztag add-on project.

## First run with a real bunny

Expected log lines, in order. The first missing one shows where to look.

| Log | If missing |
|---|---|
| `bc.jsp for <mac>` | server field (`host/vl`), Wi-Fi, port 80, listen address, firewall, allowlist |
| `locate.jsp for <mac>` | bootcode file rejected or broken |
| `Connection from …` (XMPP) | DNS name for `--public-host`, port 5222; look for `/http-bind` requests |
| `Registered device` (first time) / `Device … authenticated` | login details; check `Authentication failed` |
| `finished booting; running … login action(s)` | session dialogue differs from PROTOCOL.md |
| `GET /broad/hutch/sound/…`, `GET /broad/hutch/animation/…` | URL building or message delivery |

Unknown requests are logged as `Unhandled request`. Check that port 80 is not taken by another program.

## Deployment (self-updating container)

Built in the minions repository (role `hutch`, container, nginx, firewall); see README, "Deployment". What matters here:

- The workflow packs `hutch/`, `sounds/`, `hutch.yaml`, `server.py`, `requirements.txt`, `data/bunnycode.bin` and `deps/` (libraries as prebuilt wheels for the
  server's Python, `PYTHONPATH=deps`) and uploads the tarball. The release is read-only on the server, so the sources are
  compiled in the workflow (`compileall --invalidation-mode unchecked-hash`): after changing a `.py` in a release by hand, delete its
  `.pyc`, or the old code runs.
- In the container: `HUTCH_LISTEN_HOST=0.0.0.0`, `HUTCH_STATE_DIR=/state` (volume), `HUTCH_BOOTCODE_PATH=data/bunnycode.bin` (relative to
  the release), `HUTCH_READY_FILE=/tmp/app-ready`, `HUTCH_ALLOWED_DEVICES` (secret), `HUTCH_PUBLIC_HOST=bunny.pimentium.com`.
- The rabbit has no TLS: nginx passes **plain** HTTP on port 80 (`/vl/`, `/broad/` of the one host name) and raw TCP 5222 (`stream`),
  both only for the owner's network. hutch sees nginx's address as the client; the real one is in nginx's logs.

## Open items

1. Try the patched bootcode on the bunny: server restart, a longer outage, switching on while the server is away, and
   turning an ear after a login and after a reconnect.
2. Animations on hardware: confirm which ear is 0, LED order, and that the ears keep up with the speed.
3. Test the stale-password → re-registration path.
4. A way to forget a device without editing `data/devices.json` (`DeviceStore.Forget` exists, unused).
5. On hardware: confirm that MP3 plays together with an animation, and that cron messages arrive.
6. `ping` pages (`rfid.jsp`, `record.jsp`, …) and actions for ear moves (only logged).
7. Control API (play shows, set ears and LEDs, sound).
8. Docker and nginx: done in the minions repository; first real deployment pending.
9. Idea: a secret token in the server path (`host/vl/<token>`), within the 40-character field limit;
   needs a check that the built-in firmware accepts it.

## Reference projects (study only, do not copy or depend on)

- [OpenJabNab](https://github.com/OpenJabNab/OpenJabNab): server and bootcode sources
- [ClaraVnk/nabaztag](https://github.com/ClaraVnk/nabaztag): Home Assistant add-on and firmware notes
- [BunnyHop](https://github.com/davidchatting/BunnyHop): ESP32 local bridge
