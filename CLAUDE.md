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
- No `.env` file support. Configuration is command line > environment > defaults.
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
- Login sound: `sounds/bunny3.mp3` by default, the owner's choice (`--login-sound` / `HUTCH_LOGIN_SOUND`), sent as `MU`, `CH`, `MW` with
  the welcome show; the deployment packs `sounds/`. Keep it at most 290,000 bytes (the bootcode truncates).
- XMPP is hand written (regex frame splitter): the dialect is not standard XMPP.
- Welcome show: `CH broadcast/hutch/welcome.chor` sent on `unbind boot`, served at
  `/broad/hutch/welcome.chor` because `locate.jsp` announces `broad <public-host>/broad`.
- `--public-host` must be a DNS name without port or path (XMPP looks it up in DNS).
- The bootcode is proprietary. By the owner's decision (2026-11) it **is committed** (`data/bootcode.bin`, plus the patched fallback
  `data/bootcode.ojn.bin`) so that the deployment takes it from the repository; keep the repository private. Never commit anything else
  from `data/` (`devices.json` holds the bunnies' passwords: it is git-ignored).

## Commands
- Run: `./start.sh --help`
- Test: `.venv/bin/python -m pytest`

## Status
Version 0.1. The test suite passes with mocks and a fake bunny. **Nothing has run on a real bunny.**
Repository: github.com/pimentium/hutch.
