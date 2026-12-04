# Hutch

A self-hosted server for the **Nabaztag:tag** (the 2008 Wi-Fi rabbit, stock firmware).
Version 0.1: your bunny connects, authenticates, and plays a welcome show (full ear rotation + a rainbow
sweep that fades out), together with a [login sound](#login-sound).

> **Status: not yet tried on a real bunny.** Everything is tested with mocks and a scripted fake bunny
> (see "What is verified" below). Expect to adjust details on first contact with the hardware.

More: [development guide](docs/DEVELOPMENT.md) · [protocol notes](docs/PROTOCOL.md)

## How the bunny talks to a server

`<server>` is what you enter on the bunny's setup page, for example `bunny.example.com/vl`.

1. `GET <server>/bc.jsp?m=<mac>&v=<ver>` → the built-in firmware downloads the bootcode.
2. `GET <server>/locate.jsp?sn=<mac>&h=<hw>&v=<rev>` → the bootcode asks which hosts to use. Hutch answers
   `ping <host>`, `broad <host>/broad` and `xmpp_domain <host>`, where `<host>` is `--public-host`.
3. The bunny looks up `<host>` in DNS, opens TCP port **5222** and speaks an XMPP dialect: it registers a
   password (first time only), logs in with SASL DIGEST-MD5, binds, asks for its initial state, then sends
   `unbind boot`.
4. Hutch sends `CH broadcast/hutch/welcome.chor`. The bunny replaces `broadcast` with the `broad` value,
   downloads `<host>/broad/hutch/welcome.chor` and plays it. With a login sound it also gets
   `MU broadcast/hutch/loginsound`, and plays both at the same time.

## Security: read this

The stock firmware has **no TLS and no client certificates**. Putting nginx in front cannot change that.

What Hutch does:
- **Allowlist**: only MACs in `HUTCH_ALLOWED_DEVICES` get `locate.jsp`, `bc.jsp`, registration or login.
- **Password**: the bunny registers its own password the first time (only allowlisted MACs can); later logins
  need a DIGEST-MD5 proof, so the password is not sent in clear on login. Registration happens once, so
  the first connection of your bunny should happen on a network you trust. Re-registering is refused until
  you delete the device's entry from `data/devices.json`.
- State file is created with mode 0600 and is git-ignored.

What it cannot do on the public internet (you accepted this risk):
- Traffic is plain text. MAC addresses are visible and can be spoofed to fetch `locate`/`bc`.
- The registration exchange is plain text, so a passive observer on the path could learn the secret.
- Mitigation: keep the server behind WireGuard/Tailscale or restrict ports 80/5222 to your home IP at the
  firewall. A reverse proxy (nginx) can add rate limits but not encryption.

## Requirements

- Python 3.11+ (developed on 3.15)
- The **bootcode binary**: the program the bunny downloads and runs at every start. It is proprietary Violet
  firmware. The copy at `data/bootcode.bin` is committed in this repository by the owner's decision (its licence
  status is unclear: keep the repository private); `data/bootcode.ojn.bin` is the patched fallback. Pass
  `--bootcode data/bootcode.bin`. Without it, `bc.jsp` answers 503. Known file sources and checksums:
  [development guide](docs/DEVELOPMENT.md#bootcode).

## Run locally

```bash
python3 -m venv .venv
.venv/bin/pip install -r requirements-dev.txt   # requirements.txt is enough without tests
./start.sh --allow-device aa:bb:cc:dd:ee:ff --bootcode data/bootcode.bin   # local check only
```

`start.sh` runs `server.py` (using `.venv` if present) and restarts it after a failure, such as a crash or a
busy port. It exits on Ctrl-C, on SIGTERM, when the service exits normally, and on invalid arguments or
settings (exit status 2).

## Command line

```bash
./start.sh --help
```

Both scripts accept the same server options; `start.sh` adds `--restart-delay SECONDS` (default 3).

```bash
./start.sh --allow-device aa:bb:cc:dd:ee:ff --bootcode data/bootcode.bin \
    --public-host bunny.example.com --listen-host 0.0.0.0 --http-port 80
```

```bash
./start.sh --log-level DEBUG --log-file data/hutch.log --restart-delay 10
```

To run once without restarts, use `.venv/bin/python server.py` with the same options.

## Login sound

The bunny plays `sounds/bunny3.mp3` together with the welcome show every time it finishes booting. To use another
file, point `--login-sound` at it (for example `--login-sound sounds/bunny1.mp3`). If the file does not exist there
is no sound.

| Property | Use |
|---|---|
| Format | **MP3** (the audio chip should also play WAV and MIDI) |
| Channels, rate, bit rate | mono, 44.1 kHz, 64 kbit/s |
| Size | at most 290,000 bytes (about 35 seconds at 64 kbit/s); a longer file is cut off |
| Tags | none: tags and cover art count against the size |

Convert with [ffmpeg](https://ffmpeg.org):

```bash
ffmpeg -i input.wav -vn -map_metadata -1 -ac 1 -ar 44100 -b:a 64k -id3v2_version 0 sounds/mysound.mp3
```

The file is read at each boot of the bunny, so you can replace it without restarting. The volume is set on the
bunny. The deployment packs the committed files in `sounds/`.

## Connecting your bunny

- **Host name:** give `--public-host` a name that the bunny's DNS server resolves to your machine. A plain IP
  address works for HTTP but will probably fail for XMPP, because the bootcode looks the name up in DNS.
- **Ports:** the bunny needs HTTP on port 80 (on Linux this needs privileges) and XMPP on 5222. `locate.jsp` announces no port, so another
  `--http-port` only works behind something that forwards port 80 to it (such as a reverse proxy).
- **Reachability:** the defaults listen on 127.0.0.1 only. Use `--listen-host 0.0.0.0` to accept the bunny.
- **Bunny setup page** (steps not verified on a device): hold the button while powering on, join the `NabaztagXX` network, open the advanced
  settings and set the server field to `<public-host>/vl`, for example `bunny.example.com/vl`. Keep it
  within 40 characters and do not use `https://`.

## Troubleshooting

| Symptom | Check |
|---|---|
| No `bc.jsp` line in the log | server field is `<public-host>/vl`; port 80 is free and forwarded; `--listen-host`; firewall |
| `refused (unknown or invalid device)` | the bunny's MAC is in `--allow-device` |
| `Bootcode file is not configured or missing` | pass `--bootcode data/bootcode.bin` |
| No XMPP connection, or requests for `/http-bind` | DNS name resolves for the bunny; port 5222 reachable |
| `already registered` after resetting the bunny | stop Hutch, remove that MAC from `data/devices.json`, start again |

Use `--log-level DEBUG` for more detail. A step-by-step list is in the
[development guide](docs/DEVELOPMENT.md#first-run-with-a-real-bunny).

## Configuration

Priority: command line, then environment variables, then defaults. There is no `.env` file support.
Relative paths on the command line are resolved against your current folder; relative paths in environment
variables against the project folder.

| Option | Variable | Default | Meaning |
|---|---|---|---|
| `--http-port` | `HUTCH_HTTP_PORT` | `8080` | HTTP port |
| `--xmpp-port` | `HUTCH_XMPP_PORT` | `5222` | XMPP port (the stock bootcode always uses 5222) |
| `--listen-host` | `HUTCH_LISTEN_HOST` | `127.0.0.1` | address both services listen on |
| `--public-host` | `HUTCH_PUBLIC_HOST` | `localhost` | host name announced to the bunny (no port or path) |
| `--allow-device MAC` (repeatable) | `HUTCH_ALLOWED_DEVICES` | empty | allowed bunnies; the option replaces the list |
| `--bootcode FILE` | `HUTCH_BOOTCODE_PATH` | none | bootcode file to serve |
| `--login-sound FILE` | `HUTCH_LOGIN_SOUND` | `sounds/bunny3.mp3` | sound played after the bunny connects, if the file exists |
| `--state-dir DIR` | `HUTCH_STATE_DIR` | `data` | registered device credentials |
| `--log-level LEVEL` | `HUTCH_LOG_LEVEL` | `INFO` | DEBUG, INFO, WARNING, ERROR or CRITICAL |
| `--log-file FILE` | `HUTCH_LOG_FILE` | none | also log to a file (5 MB, 3 old files kept) |
| `--access-log`, `--no-access-log` | `HUTCH_ACCESS_LOG` | on | log each HTTP request |
| `--ready-file FILE` | `HUTCH_READY_FILE` | none | write this file once HTTP and XMPP listen (used by the Docker deployment) |

`start.sh --restart-delay` can also be set with the `HUTCH_RESTART_DELAY` environment variable.

## Deployment (self-updating container)

Hutch runs on the owner's server in one Docker container that updates itself; the server side is in the
[minions repository](https://github.com/pimentium/minions) (role `hutch`). On every push to `main`, the workflow
`.github/workflows/deploy.yml` runs the tests, packs the release (`hutch/`, `server.py`, `requirements.txt`,
`data/bootcode.bin`, `sounds/` and the libraries in `deps/`) and uploads it to the container's signed webhook. The container
installs it, restarts hutch and goes back to the previous version when the new one does not become ready (hutch
writes `HUTCH_READY_FILE` once HTTP and XMPP listen).

One-time setup on GitHub (repository settings, Secrets and variables, Actions):

| Kind | Name | Value |
|---|---|---|
| Variable | `DEPLOY_URL` | `https://<server>/hooks/hutch` (without it the workflow only runs the tests) |
| Secret | `DEPLOY_SECRET` | the same value as `hutch_hook_secret` on the server |

The workflow downloads the libraries for the server's Python: `PYTHON_VERSION` in the workflow must equal
`hutch_python` of the role. The allowed MAC addresses and networks are server secrets, not part of this repository.
The rabbit's setup field is `<public-host>/vl` (plain HTTP on port 80, XMPP on TCP 5222, both reachable only from the
owner's network).

## Tests

```bash
.venv/bin/python -m pytest
```

## What is verified

- **Mocks / local only:** the test suite covers packet framing, message scrambling round-trip, choreography
  bytes, XMPP frame splitting, allowlist, registration, DIGEST-MD5 login, the full boot dialogue with a
  scripted fake bunny, HTTP endpoints, clean shutdown of the real service on signals, and `start.sh`
  restart/stop behaviour (with a fake service).
- **Checked by reading the bootcode source** (from the OpenJabNab repository, not run): the setup field,
  `locate.jsp`, the show's URL and file structure, DNS lookup for XMPP, login and registration format, session
  order and message encoding. Details and confidence marks: [protocol notes](docs/PROTOCOL.md).
- **Not verified on a real bunny:** all of the above, the first `bc.jsp` request (made by built-in firmware),
  how the show looks (ear movement, which ear is which, LED order, speed) and whether the login sound plays. The Docker deployment and its health check have not run on the real server yet.
