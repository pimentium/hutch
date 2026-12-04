# Hutch

A self-hosted server for the **Nabaztag:tag** (the 2008 Wi-Fi rabbit, stock firmware).
Version 0.1: your bunny connects and authenticates, then performs what you configure in [`hutch.yaml`](hutch.yaml):
by default a sound, a full ear rotation and a rainbow sweep when it has connected, sounds for a button click and double click, a morning stretch at 09:00, a chime on the
hour from 10:00 to 23:00, and at midnight a chime with the ears laid horizontal. See [events](#events).

> **Status: early.** A real bunny has logged in and fetched its login sound and animation; most other behaviour is
> only tested with mocks (see "What is verified" below).
>
> With the stock bootcode the bunny stayed offline after a server restart until it was unplugged, and under Hutch it
> reported no ear moves. The patched bootcode in `data/bunnycode.bin` is meant to fix both; neither fix has been
> confirmed on a bunny yet ([server restarts](#server-restarts), [the ears](#the-ears)).

More: [development guide](docs/DEVELOPMENT.md) · [protocol notes](docs/PROTOCOL.md)

## How the bunny talks to a server

`<server>` is what you enter on the bunny's setup page, for example `bunny.example.com/vl`.

1. `GET <server>/bc.jsp?m=<mac>&v=<ver>` → the built-in firmware downloads the bootcode.
2. `GET <server>/locate.jsp?sn=<mac>&h=<hw>&v=<rev>` → the bootcode asks which hosts to use. Hutch answers
   `ping <host>`, `broad <host>/broad` and `xmpp_domain <host>`, where `<host>` is `--public-host`.
3. The bunny looks up `<host>` in DNS, opens TCP port **5222** and speaks an XMPP dialect: it registers a
   password (first time only), logs in with SASL DIGEST-MD5, binds, asks for its initial state, then sends
   `unbind boot`.
4. Hutch sends the actions of the `login` event, for example `MU broadcast/hutch/sound/…` and
   `CH broadcast/hutch/animation/….chor`. The bunny replaces `broadcast` with the `broad` value, downloads the files
   from `<host>/broad/hutch/…` and plays them. Timed (`cron`) events are sent the same way.

## Server restarts

The stock bootcode reboots the bunny when it loses the server, and after such a reboot the real bunny could not
rejoin Wi-Fi (all LEDs yellow) until it was unplugged. The patched `data/bunnycode.bin` keeps running instead:

- when the connection closes, it waits 5 to 35 seconds and logs in again (the base LED is violet meanwhile), so the
  login actions run again;
- if the server is still away, it keeps trying;
- if it is switched on while the server is down but the bootcode itself was delivered, it asks again every 10 seconds.

**After installing or changing the bootcode, unplug the bunny and plug it in once**: it only loads it when switched
on. Switching it on while the server is completely down is not covered: the bootcode cannot be downloaded then.
To go back to the stock behaviour on the server, make the deployment workflow copy `data/bootcode.bin` to
`release/data/bunnycode.bin` (and adjust the test that checks that line).

**Not tried on a real bunny yet.** To check: restart the server and watch the log for a new `authenticated` line
within about a minute, without touching the bunny.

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
  firmware, committed in this repository by the owner's decision (its licence status is unclear: keep the repository
  private). Serve `data/bunnycode.bin`: the stock file (`data/bootcode.bin`) with a few bytes patched, see
  [server restarts](#server-restarts). Pass
  `--bootcode data/bunnycode.bin`. Without it, `bc.jsp` answers 503. Known file sources and checksums:
  [development guide](docs/DEVELOPMENT.md#bootcode).

## Run locally

```bash
python3 -m venv .venv
.venv/bin/pip install -r requirements-dev.txt   # requirements.txt is enough without tests
./start.sh --allow-device aa:bb:cc:dd:ee:ff --bootcode data/bunnycode.bin   # local check only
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
./start.sh --allow-device aa:bb:cc:dd:ee:ff --bootcode data/bunnycode.bin \
    --public-host bunny.example.com --listen-host 0.0.0.0 --http-port 80
```

```bash
./start.sh --log-level DEBUG --log-file data/hutch.log --restart-delay 10
```

To run once without restarts, use `.venv/bin/python server.py` with the same options.

## Events

[`hutch.yaml`](hutch.yaml) says what the bunny does and when. Another file can be chosen with `--config`. Hutch reads
it at startup (restart after a change) and refuses to start, naming the place, when something in it is wrong.

```yaml
timezone: Europe/Zurich       # for cron; without it the clock of the machine is used
taichi: normal                # the bunny's own tai chi: off (default), rare, normal or often

events:
  login:                      # the bunny has finished booting
    actions:
      - sound: sounds/bunny3.mp3
      - animation:
          steps:
            - rotate: {ears: both, turns: 1}

  click:                      # the button on the head
    single:                   # pressed once; 'double' for twice
      actions:
        - sound: sounds/bunny1.mp3

  cron:                       # at fixed times
    - name: hourly chime      # optional, used in the log
      schedule: "0 10-23 * * *"
      actions:
        - sound: sounds/bunny1.mp3
```

**Cron schedules** have the five usual fields: minute, hour, day of month, month, day of week. The example runs at
every full hour from 10:00 to 23:00; midnight is hour `0`. A time is skipped, not made up later, when no bunny is connected or
Hutch was not running. A bunny that is busy keeps the message for up to 5 minutes.

### The button

`click` has two parts, `single` and `double`, each with its own `actions` and each optional. They run when the button
on the head is pressed once, or twice within half a second, while the bunny is awake. The configured `hutch.yaml` plays `bunny1.mp3` and `bunny2.mp3`. On a double click
the bunny first starts a chord of its own. A press while something is playing only stops it. Presses are ignored while
the bunny sleeps. Holding the button records from the microphone; Hutch does not handle recordings.

### The ears

Turn an ear by hand, about a quarter turn, while the bunny is awake and idle. It lights up amber, 2 seconds after the
ear stops it turns both ears to measure where they were, plays a short sound and reports the positions. Hutch logs
`Ears moved on <mac>`; no actions can be configured for it.

This needs the patched `data/bunnycode.bin` (unplug the bunny once after installing it). The stock bootcode starts
watching the ears only when its wake-up ear turn has finished undisturbed: the login actions arrive during that turn,
and a reconnect does not watch them again either. The patch also leaves the ears watched while the bunny sleeps, which
Hutch never asks it to do. Taken from the bootcode source, **not yet tried on a bunny**.

### Tai chi

The bootcode contains the original tai chi, a show of about 3 minutes. `taichi` only says how often the bunny
starts it; it chooses the moment itself, so it cannot be set to a time (for that, write an animation and a cron rule,
like the 09:00 morning stretch in `hutch.yaml`).

| Value | Random wait between shows |
|---|---|
| `off` | never |
| `rare` | about 2 to 6.5 hours |
| `normal` | about 40 minutes to 2 hours |
| `often` | about 20 to 60 minutes |

It only starts while the bunny is awake and idle, and the first show comes after one such wait. What Hutch sends during
a show waits until it ends; a cron message older than 5 minutes by then is dropped. The value is sent when the bunny
logs in. After changing the frequency, a show that is already scheduled keeps its old time; unplug the bunny to apply
the new one at once. Taken from the bootcode source, not yet seen on a bunny.

### Actions

An event has a list of actions, performed in order.

| Action | Form | Behaviour |
|---|---|---|
| `sound` | `sound: file.mp3` or `sound: {file: file.mp3, wait: true}` | plays a file; the next animation runs along with it, unless `wait: true`. Another sound waits for it to end |
| `animation` | `animation: {tick_ms: 100, steps: [...]}` | moves ears and lights; the next action starts when it has ended |

Sound paths are relative to the folder of the configuration file.

### Animation commands

`steps` is a list with one command per item. Commands run one after another; times are in **seconds** and rounded to
`tick_ms` (10–2550 in steps of 10, default 100). An animation lasts at most 300 seconds.

| Command | Example | Meaning | Takes time |
|---|---|---|---|
| `wait` | `wait: 0.5` | pause | yes |
| `light` | `light: {leds: [left, right], color: "#ff8800"}` | set LEDs (`leds` default `all`) | no |
| `lights_off` | `lights_off: all` | switch LEDs off | no |
| `fade` | `fade: {leds: all, color: black, duration: 1.2}` | change gradually from the current colour (default: to black) | yes |
| `rainbow` | `rainbow: {leds: all, duration: 2.4}` | colours chase around the LEDs once | yes |
| `ear` | `ear: {ears: left, position: 8, direction: forward}` | send ears to a position 0–16; they keep moving while the animation goes on | no |
| `glide` | `glide: {ears: both, position: 5, direction: forward, duration: 4}` | move ears slowly to a position | yes |
| `rotate` | `rotate: {ears: both, turns: 1, direction: forward, duration: 2.4}` | turn ears (default 2.4 s per turn) | yes |
| `together` | `together: [ {rotate: {}}, {rainbow: {}} ]` | run commands at the same time; ends with the longest | yes |
| `sequence` | `sequence: [ ... ]` | commands one after another, useful inside `together` | yes |
| `repeat` | `repeat: {times: 3, steps: [ ... ]}` | do the steps several times | yes |

- LEDs: `top`, `left`, `middle`, `right`, `bottom`, a list of these, or `all`.
- Colours: `black`, `white`, `red`, `green`, `blue`, `yellow`, `cyan`, `magenta`, `orange`, `purple`, `pink`,
  `"#rrggbb"` or `[red, green, blue]`.
- Ears: `left`, `right`, `both`; direction `forward` or `backward`. Positions: 0 up, 5 horizontal to the front, 10
  down, 14 horizontal to the back (taken from the bootcode, not checked on a bunny).
- Hutch cannot see where the ears are: each animation assumes they start at position 0. After one that leaves them
  elsewhere (the midnight event), start the next with `ear: {position: 0, direction: backward}` and a `wait`, as the
  morning stretch does, before using `glide` or `rotate`. Ears stay where an animation leaves them.
- LEDs keep their last colour when an animation ends, so finish with `fade` or `lights_off`.

For example, three red blinks:

```yaml
- animation:
    steps:
      - repeat:
          times: 3
          steps:
            - light: {color: red}
            - wait: 0.3
            - lights_off: all
            - wait: 0.3
```

### Sound files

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

The volume is set on the bunny. The deployment packs `hutch.yaml` and the committed files in `sounds/`.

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
| `Bootcode file is not configured or missing` | pass `--bootcode data/bunnycode.bin` |
| No XMPP connection, or requests for `/http-bind` | DNS name resolves for the bunny; port 5222 reachable |
| `server.py: error: …hutch.yaml: …` | the message names the wrong entry in the configuration file |
| A cron time passed and nothing happened | log: `Cron rule … no bunny is connected` or `Skipping`; check `timezone` |
| `already registered` after resetting the bunny | stop Hutch, remove that MAC from `data/devices.json`, start again |

Use `--log-level DEBUG` for more detail. A step-by-step list is in the
[development guide](docs/DEVELOPMENT.md#first-run-with-a-real-bunny).

## Configuration

Server settings are options or variables; what the bunny does is in [`hutch.yaml`](#events). Priority: command line,
then environment variables, then defaults. There is no `.env` file support.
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
| `--config FILE` | `HUTCH_CONFIG` | `hutch.yaml` | [events](#events) and their actions; the file must exist |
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
`data/bunnycode.bin`, `hutch.yaml`, `sounds/` and the libraries in `deps/`) and uploads it to the container's signed webhook. The container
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
  scripted fake bunny, HTTP endpoints, the configuration file, animation commands, the cron times (with a clock
  moved by hand, including summer time changes), clean shutdown of the real service on signals, and `start.sh`
  restart/stop behaviour (with a fake service).
- **Checked by reading the bootcode source** (from the OpenJabNab repository, not run): the setup field,
  `locate.jsp`, the show's URL and file structure, DNS lookup for XMPP, login and registration format, session
  order and message encoding. Details and confidence marks: [protocol notes](docs/PROTOCOL.md).
- **Seen on a real bunny** (server log, 2026-12-04): login, the download of the login sound and animation, click and
  double click (logged), and the recording upload after a long press and after click-then-hold (not handled: 404).
- **Not verified on a real bunny:** the rest of the above,
  how animations look (ear movement, which ear is which, LED order, speed), whether sounds play and whether cron
  messages arrive. The Docker deployment and its health check have not run on the real server yet.
