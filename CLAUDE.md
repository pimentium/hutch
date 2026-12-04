# CLAUDE.md — Hutch

Self-hosted server for the Nabaztag:tag (2008 Wi-Fi rabbit, stock firmware). Python, asyncio, aiohttp.

Read before working:
- [docs/PROTOCOL.md](docs/PROTOCOL.md) — what the bunny does, with confidence marks. **Check it (and the
  bootcode source it cites) before changing anything the bunny sees; do not guess.**
- [docs/DEVELOPMENT.md](docs/DEVELOPMENT.md) — architecture, testing, bootcode, deployment notes, open items.
- [README.md](README.md) — user guide.

## Owner's hard rules
- Python. CamelCase for classes, methods and functions; camelCase for locals and parameters; UPPER_CASE for
  global constants.
- Use popular libraries where possible.
- Learn from existing Nabaztag server projects but do not use them directly; implement the protocols yourself.
- **Never commit or push** without explicit confirmation. Leave local changes for review.
- **No secrets or confidential info in committable files** (code, tests, docs, fixtures, comments): use
  placeholders such as `aa:bb:cc:dd:ee:ff` and `bunny.example.com`. Do not read or print local state or
  session files (`data/`).
- Ask clarifying questions and push back on bad approaches before building. Give a recommendation, not a survey.
- Tests are required for every new script and every change (pytest, external services mocked).
- Say plainly what was verified against the real service and what only with mocks.
- Keep README.md (user) and this file (key information and decisions) current.
- Must be easy to run locally and be deployable in Docker later.

## Owner's decisions (do not reintroduce)
- No `src/` folder. No distribution packaging (no `pyproject.toml`/`setup.py`, never `pip install -e`);
  dependencies live in `requirements*.txt`, pytest config in `pytest.ini`.
- No `.env` file support. Server configuration is command line > environment > defaults.
- Long option names only: no short forms or aliases (`--help`, not `-h`).
- One `--listen-host` for both services.
- Entry point `server.py` at the root; `start.sh` restarts it on failure only.
- No Dockerfile or nginx files in this repository: the server side (image, container, nginx) lives in the minions repository; this
  repository only holds the workflow `.github/workflows/deploy.yml` (tests, release tarball, signed upload) and the ready file
  (`--ready-file` / `HUTCH_READY_FILE`, written once HTTP and XMPP listen).
- Public internet exposure with plain-text traffic is an accepted risk (stock firmware has no TLS).

## Design decisions
- Security = MAC allowlist + the password the bunny registers on first contact (trust on first use),
  verified with DIGEST-MD5. A proxy can add rate limits, never encryption.
- Events and their actions live in `hutch.yaml` (committed; `--config` / `HUTCH_CONFIG`): `login`, `cron` and `click`
  (`single`, `double`);
  actions `sound` and `animation`. Checked and compiled at startup; an error exits with status 2. Server settings
  stay out of that file (MACs are secrets). No actions are hard-coded.
- Owner's choices in `hutch.yaml` (`timezone: Europe/Zurich`): login plays `sounds/bunny3.mp3` with the ear turn and
  rainbow; 09:00 `bunny2.mp3` with the morning stretch; tai chi `normal`; click
  `bunny1.mp3`, double click `bunny2.mp3` (a press that stopped playback runs nothing); 10:00-23:00 hourly `bunny1.mp3`; 24:00 `bunny1.mp3`, ears horizontal.
- "Tai chi" means only the bootcode's own show, set with `taichi: off|rare|normal|often` (random times; ambient
  service 14). The 09:00 "morning stretch" is our own animation. Do not copy the bootcode's `chordef_taichi`
  (proprietary).
- Libraries: PyYAML, croniter (approved by the owner). Sounds at most 290,000 bytes (the bootcode truncates).
- XMPP is hand written (regex frame splitter): the dialect is not standard XMPP.
- Actions are one `10` packet (`MU` / `CH` / `MW`) sent on `unbind boot` or at a cron time; files are served at
  `/broad/hutch/…` because `locate.jsp` announces `broad <public-host>/broad`. Missed cron times are not made up.
- `--public-host` must be a DNS name without port or path (XMPP looks it up in DNS).
- The bootcode is proprietary. By the owner's decision (2026-11) it **is committed** so that the deployment takes it
  from the repository; keep the repository private. Never commit anything else from `data/` (`devices.json` holds the
  bunnies' passwords: it is git-ignored).
- By the owner's decision (2026-12) the bunny is served our **patched** `data/bunnycode.bin`: a software reboot leaves
  the real bunny without Wi-Fi, so a lost connection reconnects instead. `tools/patchBootcode.py` makes it from the
  stock `data/bootcode.bin`; never edit either by hand (a test compares them). The deployment ships only
  `data/bunnycode.bin`; the server's setup (minions repository, role `hutch`) must name that file.
  `data/bootcode.ojn.bin` is OpenJabNab's own patched build, unused, without these patches. Never send the bunny the reboot packet (type 9).
- Owner's decision (2026-12): also patched so that every finished ear reset watches for ears turned by hand (stock:
  Hutch's login actions and every reconnect left them unwatched). Ear moves are only logged.

## Commands
- Run: `./start.sh --help`
- Test: `.venv/bin/python -m pytest`

## Status
Version 0.1. The test suite passes with mocks and a fake bunny. On the real bunny, login and the download of the
login sound and animation have been seen in the server log (2026-12-04).
A server restart left the stock bootcode's bunny offline until power cycled; the patched bootcode is meant to fix
that, and the ear patch is meant to make ear moves reported (none was on the real bunny). **Neither patch is confirmed
on the bunny yet** (docs/PROTOCOL.md, "The patched bootcode").
Repository: github.com/pimentium/hutch.
