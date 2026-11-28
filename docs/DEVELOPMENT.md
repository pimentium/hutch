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
| `hutch/httpServer.py` | aiohttp app: `locate.jsp`, `bc.jsp`, welcome show, logged 404 |
| `hutch/xmppServer.py` | frame splitter, per-connection state machine, session registry |
| `hutch/xmppAuth.py` | DIGEST-MD5 and the registration password transform |
| `hutch/devices.py` | allowlist and stored passwords (`data/devices.json`) |
| `hutch/packets.py` | packet framing and message scrambling |
| `hutch/choreography.py` | `.chor` builder |
| `hutch/welcome.py` | the welcome show and its URL parts |

`XmppServer.sessions` maps MAC → authenticated `BunnySession`; `SendPacket` and `PlayWelcome` are the hooks a
future control API would use.

Session states: `START → AUTH → (REGISTER → AUTH) → RESPONSE → FINAL_ACK → NEW_STREAM → READY`.
Any unexpected frame before `READY` closes the connection.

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

Proprietary Violet firmware, user supplied, never committed (`data/` and `*.bin` are git-ignored). Its
licence status is unclear: some projects label OpenJabNab's copy GPL-2.0, others call it proprietary.

Files in OpenJabNab under `http-wrapper/ojn_local/bootcode/`:

| File | Bytes | SHA-256 |
|---|---|---|
| `bootcode.violet` (stock, use this first) | 102354 | `59e91c6a432056ee94b7c8fe8a1eb7da23a9f4539b9c60e031290322bce4de53` |
| `bootcode.ojn` (patched, fallback) | 102621 | `4b051f42a647e55deacea95d30bdf14c31283cfc2048e3bbe78991e4df7e6724` |

The same values are published by the ClaraVnk/nabaztag add-on project. Save the chosen file as
`data/bootcode.bin`.

## First run with a real bunny

Expected log lines, in order. The first missing one shows where to look.

| Log | If missing |
|---|---|
| `bc.jsp for <mac>` | server field (`host/vl`), Wi-Fi, port 80, listen address, firewall, allowlist |
| `locate.jsp for <mac>` | bootcode file rejected or broken |
| `Connection from …` (XMPP) | DNS name for `--public-host`, port 5222; look for `/http-bind` requests |
| `Registered device` (first time) / `Device … authenticated` | login details; check `Authentication failed` |
| `finished booting; playing welcome` | session dialogue differs from PROTOCOL.md |
| `GET /broad/hutch/welcome.chor` | URL building or message delivery |

Unknown requests are logged as `Unhandled request`. Check that port 80 is not taken by another program.

## Deployment (Docker: not built yet)

Postponed on purpose by the owner. Notes for that work:

- Configure through `HUTCH_*` variables. In a container use `HUTCH_LISTEN_HOST=0.0.0.0`; `--public-host` is
  the public DNS name. Persist the state directory (credentials and bootcode) as a volume.
- nginx must pass **plain** HTTP (no redirect to HTTPS) and raw TCP 5222 (`stream` module).

Untested example for nginx and Hutch on one machine (Hutch: `--http-port 8080 --xmpp-port 15222`):

```nginx
http {
    server {
        listen 80;
        server_name bunny.example.com;
        location /vl/    { proxy_pass http://127.0.0.1:8080; }
        location /broad/ { proxy_pass http://127.0.0.1:8080; }
    }
}
stream {
    server {
        listen 5222;
        proxy_pass 127.0.0.1:15222;
        proxy_timeout 1h;
    }
}
```

Add rate and connection limits when exposed to the internet.

## Open items

1. First test on real hardware (nothing is confirmed there).
2. Welcome show on hardware: confirm which ear is 0, LED order, and that the ears keep up with the speed.
3. Test the stale-password → re-registration path.
4. A way to forget a device without editing `data/devices.json` (`DeviceStore.Forget` exists, unused).
5. `ping` pages (`rfid.jsp`, `record.jsp`, …) and button or ear events.
6. Control API (play shows, set ears and LEDs, sound).
7. Docker and nginx.
8. Idea: a secret token in the server path (`host/vl/<token>`), within the 40-character field limit;
   needs a check that the built-in firmware accepts it.

## Reference projects (study only, do not copy or depend on)

- [OpenJabNab](https://github.com/OpenJabNab/OpenJabNab): server and bootcode sources
- [ClaraVnk/nabaztag](https://github.com/ClaraVnk/nabaztag): Home Assistant add-on and firmware notes
- [BunnyHop](https://github.com/davidchatting/BunnyHop): ESP32 local bridge
