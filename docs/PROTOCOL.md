# Nabaztag:tag protocol notes (stock firmware)

What Hutch knows about how the bunny behaves. Read this before changing anything the bunny sees.

## Sources and confidence

Primary source: [OpenJabNab](https://github.com/OpenJabNab/OpenJabNab), commit
`640257f3cef63fb428d80b8c171f3b15d17ab0ed`.

| Mark | Meaning |
|---|---|
| **[boot]** | read in the bootcode source, `bootcode/sources/*.mtl` (VM routines: `bootcode/compiler/mtl_linux`) |
| **[ojn]** | taken from the OpenJabNab *server* (`server/`), not seen in the bootcode |
| **[?]** | unconfirmed or conflicting |
| **[seen]** | observed on the owner's bunny |

Only what is marked **[seen]** has been observed on a real bunny. The bootcode sources were not rebuilt, so it is unconfirmed
that they match the served binary exactly (a few key strings are present in both shipped binaries).
The built-in (ROM) firmware, which downloads the bootcode, is not part of these sources.

## Boot sequence

| Step | Who | What |
|---|---|---|
| 1 | ROM | `GET <server>/bc.jsp?m=<mac>&v=<ver>…` [ojn] — exact query string [?] |
| 2 | bootcode | `GET <server>/locate.jsp?sn=<mac>&h=<hardware>&v=<revision>` [boot] |
| 3 | bootcode | XMPP session with `xmpp_domain` [boot] |
| 4 | server | pushes packets; bunny fetches referenced resources over HTTP [boot] |

`<server>` is the setup-page field, normally `host/vl`.

## HTTP

- Setup field: at most 40 characters are read; `/locate.jsp…` is appended to it directly [boot].
- Requests are `HTTP/1.0`, `User-Agent: MTL`, `Host:` without port [boot].
- URLs may start with `http://` (stripped) and may carry `host:port` (default 80). No TLS [boot]. Whether the
  ROM accepts a port in the field is [?].
- IP literals work for HTTP [boot].

`locate.jsp` answer, one `key value` per line [boot]:

```text
ping bunny.example.com
broad bunny.example.com/broad
xmpp_domain bunny.example.com
```

- `ping` is used as `<ping>/vl/<page>.jsp`: `record.jsp`, `rfid.jsp`, `itmode.jsp`, `sendMailXMPP.jsp` [boot].
  Hutch implements none of them yet (404, logged).
- `broad`: a resource path starting with `broadcast` has that word replaced by this value [boot].
  So `CH broadcast/hutch/animation/2.chor` → `bunny.example.com/broad/hutch/animation/2.chor`.
- Without `xmpp_domain` (or if `locate.jsp` fails) the bunny reboots [boot].

## XMPP transport

- DNS SRV query `_xmpp-client._tcp.<domain>`, then an address lookup of `<domain>`, port 5222 [boot].
  The lookup has no IP-literal shortcut, so use a DNS name. An IP works only if the DNS server answers it [?].
- `xmpp_domain host:port` connects directly to that port [boot]. Hutch does not announce a port.
- If TCP fails repeatedly the bootcode falls back to BOSH at `http://…/http-bind` [boot]. Hutch has no BOSH:
  an "Unhandled request … /http-bind" log line means TCP 5222 is not working.
- Keepalive: after 8 s without traffic the bunny sends a single space. It drops the session after 60 s without
  a successful read **or write**, so the server need not answer the space [boot].
- XEP-0199 ping is switched off (`doPing = nil`) [boot]. Hutch does not answer pings.
- The stream is not well-formed XML as a whole; Hutch splits frames itself.

## When the connection is lost

- **Closing the XMPP TCP connection reboots the bunny at once** (`XmppGateStreamClosed`, also for
  `</stream:stream>`) [boot]. So every server stop or restart is a cold boot of the bunny: `bc.jsp`, `locate.jsp`,
  login. The server cannot avoid this by closing differently; behind a proxy the proxy closes for it.
- A failed `locate.jsp` (not 200, e.g. a proxy's 502 while the server is down) reboots it again [boot]. After 10 s
  without an answer it asks again [boot].
- What the built-in firmware does when `bc.jsp` fails is not in these sources [?].
- A reset (RST) is ignored on an established connection; unacknowledged data then ends it, with the same reboot
  [boot, from reading `tcp.mtl`].
- If `locate.jsp` works but TCP 5222 does not, the bunny moves to BOSH; whether it returns to TCP by itself without
  a reboot is unclear [?].

**Problem seen on hardware** (2026-12-04): after a server restart with about 3 s of downtime, all LEDs stayed
yellow with the left one blinking now and then, no request reached Hutch, and only a power cycle brought the bunny
back [seen]. Likely the Wi-Fi does not come up after the bootcode's reboot, in the built-in firmware [?].
This section describes the **stock** bootcode; Hutch serves a patched one.

### The patched bootcode

`tools/patchBootcode.py` changes four functions of the stock file (identified by disassembly) [boot]. Not yet
confirmed on a bunny.

| Function | Stock | Patched |
|---|---|---|
| `XmppGateStreamClosed` | reboot | `XmppSessionIsDisconnected`: stop, wait 5 to 35 s, reconnect |
| `XmppGateReconnect` | after the TCP retries, or without a TCP socket so far: BOSH | always TCP |
| `_configcbhttp` (failed `locate.jsp`) | reboot | return; `runconfigwait` asks again after 10 s |
| `earResetRun` (reset finished) | ears not watched (`EARSMODE_WAIT`) | watched (`EARSMODE_WAITANDDETECT`), see [Ears](#ears-turned-by-hand) |

The reconnect routine is the one the stock firmware uses after a failed login or 60 s of silence, and it requests the
`idle` resource again after a reconnect (`endSleep`), so `unbind boot` and the login actions are expected again.
Other reboots remain: the type 9 packet, and `locate.jsp` answering 200 without `xmpp_domain`.

## Login and registration

1. Bunny opens `<?xml …?><stream:stream to='<domain>' …>`.
2. Server sends stream header and features: SASL mechanisms plus Violet `register`.
3. If the bunny has **no stored password**, or its last login failed, it registers [boot]:
   - `iq get` with `<query xmlns='violet:iq:register'/>`, expects `type='result'`;
   - `iq set` with `<username>` = MAC, `<password>` = hex(password XOR MAC);
   - on `result` it saves the password in flash, then authenticates on the same stream.
   The password is random, generated by the bunny.
4. `<auth … mechanism='DIGEST-MD5'/>`.
5. Challenge (base64): `nonce="…",qop="auth",charset=utf-8,algorithm=md5-sess`. `qop`, `charset` and
   `algorithm` must have exactly these values [boot]. Hutch sends no `realm`.
6. Response fields in order: `username`, (`realm` only if sent), `nonce`, `cnonce`, `nc=00000001`, `qop`,
   `digest-uri="xmpp/<domain>"`, `response`, `charset` [boot].
7. Server sends `rspauth=…`; the bunny verifies it and answers `<response …/>`; server sends `<success/>`.

Digest quirks: the 13-character `cnonce` includes a trailing NUL byte in the hashes [boot]; with no realm
the first hash input is `user::password` [boot]. `rspauth` uses an empty method name in A2 [boot].

On `<failure>` the bunny calls `sendMailXMPP.jsp`, reconnects and **registers again** [boot]. Consequences:

- A bunny that was registered with another server should recover by itself (not tested in Hutch).
- If Hutch holds a password but the bunny lost its own (reset), registration is refused until the entry is
  removed from `data/devices.json` (stop the server first).

## Session after login

Order [boot]: new stream → features with `bind` → bind resource `boot` → `session` → `iq get`
`violet:iq:sources` → bind resource `idle` → `session` → `presence` → `unbind` `boot`.

Hutch runs the `login` actions when it receives `unbind` of `boot`.

- Packets are delivered to a *resource* (`to='<mac>@<domain>/<resource>'`). `boot` is always accepted;
  otherwise `asleep` while sleeping and `idle` when awake. Packets for another resource are queued until
  their `ttl` expires [boot]. Hutch addresses the resource bound last.
- IQs initiated by the server must carry a `from` on the XMPP domain, or the bunny ends the session [boot].
- Bunny events arrive as `<message>`: button `<clic>1|2</clic>`, ears `<left>`/`<right>` [ojn]. Hutch acts on the
  button (below) and only logs the ears.

## Button

Awake and idle [boot]; all four gestures seen on the owner's bunny (2026-12-04) [seen]:

| Gesture | What the bunny sends |
|---|---|
| click | XMPP message, `<clic>1</clic>` |
| double click (second press within 0.5 s) | XMPP message, `<clic>2</clic>` |
| hold 1.5 s or more | records while held (at most 8 s), `POST /vl/record.jsp?sn=…&v=…&h=…&m=0` |
| click, then hold | the same with `m=1` |

The recording is the request body (IMA ADPCM WAV) [boot]; Hutch answers 404, so it is lost. While a program plays,
click and double click end it and are reported **with an `<event/>` or `<event>id</event>` element** inside `<button>`;
a long press does nothing. Asleep, presses are ignored [boot]. Hutch runs the `click.single` and `click.double`
actions only for a report without `<event`, with `ttl='30'`.

## Ears turned by hand

- The motors' hole counter shows a hand move: more than 2 of the 17 holes on an ear whose motor is off [boot]. In
  detection mode the bunny lights up amber, waits until the ear has been still for 2 s, turns the ears a full turn to
  measure them and, in a state that takes input (idle, for example), plays a sound and sends
  `<ears xmlns="violet:nabaztag:ears"><left>n</left><right>n</right></ears>` in a `<message>` [boot].
- Every ear reset ends **without** detection. Stock enables it only in `_wakeupNow` (the step after the wake-up reset)
  and at the end of a tai chi show [boot].
- A program that arrives during the wake-up reset replaces that pending step, so `_wakeupNow` never runs. Hutch's
  login actions, sent on `unbind boot`, arrive then [boot]. A reconnect (`stopEverythingAndResetToIdle`) resets the
  ears and runs no wake-up step either [boot]. On the owner's bunny a moved ear produced no message [seen]; that this
  is the reason is read from the source [boot].
- Patched: a finished reset always enables detection, also the one before sleeping, where stock does not watch.

## Packets

Base64 inside `<packet xmlns='violet:packet' format='1.0' ttl='…'>`, in a `<message>` (or the sources reply).

```text
0x7F  [type u8][length u24 big-endian][payload] …  0xFF
```

| Type | Meaning [boot] |
|---|---|
| 3 | ping delay (ignored by this bootcode) |
| 4 | information sources ("ambient") |
| 9 | reboot |
| 10 | program (text commands) |
| 11 | sleep mode: one byte, 0 = wake, 1 = sleep |

**Type 4:** four marker bytes (`7F FF FF FE`; a last byte of `FF` selects an old format) [boot], then
`(service, value)` pairs [ojn]: 1 weather, 2 stock, 3 traffic, 4 left ear, 5 right ear, 6 e-mail,
7 air quality, 8 nose, 14 tai chi.

**Type 10:** byte 0 is `0x00`; the rest is scrambled [boot]:

```text
key = 0x47
for each byte c:  p = ((c - 47) * key) mod 256 ;  key = (2*p + 1) mod 256
```

The text is `KEY value` lines. Seen in the bootcode: `MU` and `MC` (audio), `MW` (wait for audio),
`CH <url>` (choreography), `PL` (palette), `CL` (palette colour), `WT` (wait ms), `IS`/`IE` (interactive
mode), `IC`. Resources named by `MU`, `MC` and `CH` are downloaded before the program starts [boot].

## Sound

- `MU <url>` plays a downloaded resource and goes straight to the next command; `MW` waits until the sound has
  ended. `MC` does the same as `MU` with a 40000-byte limit [boot].
- `MU` and `CH` resources are limited to 300000 bytes including the HTTP header. A longer download is aborted
  and the truncated data is used [boot]. Anything but status 200 leaves the resource empty [boot].
- The bytes go unchanged to the audio chip [boot]. The bootcode itself plays MIDI and records IMA ADPCM WAV
  [boot]; its simulator decodes MP3, and MP3 on the real chip is expected [?].
- `ST <url>` streams instead of downloading first [boot]. Hutch does not use it.
- A second `MU` stops the first sound [boot]. Hutch puts `MW` before it and after the last sound.
- Timed events are sent with `ttl='300'` to the resource bound last, once that is not `boot`.

## Choreography files (`.chor`)

```text
[u32 big-endian body length]  body  00 00 00 00
body = repeated: [delay u8][opcode u8][parameters]
```

The player turns all LEDs off, skips the header **and the first delay byte**, then runs opcodes. Each delay is
counted in ticks before the following opcode. An unknown opcode (including the zero trailer) ends playback.
Playback pauses while audio buffers [boot].

| Opcode | Parameters | Meaning [boot] |
|---|---|---|
| 1 | `t` | tick length = `10 × t` ms |
| 7 | `led r g b x x` (6 bytes) | set one LED; hardware LED is `4 - led` |
| 8 | `ear position direction` | move an ear |
| 9 | `r g b` | set all LEDs |
| 10 | `led` | LED off |
| 14 | `led colour` | LED from palette |
| 16 | — | random sound |
| 17 | `ear delta` | move ear relative |
| 18 | `value skipHi skipLo` | conditional skip |
| 19 | — | wait for ears and audio |
| 20 | `ear direction` | set direction for opcode 17 |

- LED numbers in files: 0 bottom, 1 right, 2 middle, 3 left, 4 top [ojn].
- **Ears have 17 positions per turn** (`EARS_HOLES = 17`); values outside 0–16 count extra turns. Direction
  0 = forward, otherwise backward. A command equal to the current target is ignored [boot].
- Postures: 0 up (reference), 10 down (sleep) [boot]; the bootcode treats 0, 5, 10 and 14 as the four main
  positions and uses 3 for "ears forward" [boot]. That 5 and 14 are horizontal (front, back) is inferred [?].
- Ears stay where a choreography leaves them; the bootcode moves them back to the ambient positions when those
  change, and on wake-up and after streaming or interactive mode [boot].
- The built-in tai chi (about 200 s) runs at random times when ambient service 14 is not 0; no packet starts it at a
  given moment [boot]. The wait is `x × 60 × (64…191) / 128` seconds, where `x` is 255 for value 40, 40 for value 255
  and 80 for any other value [boot]. It is scheduled only when none is pending, while awake and idle; programs received
  during a show wait (`gProcessingState`) [boot]. Hutch always sends service 14, from `taichi`.
- Which ear is number 0 is [?]: the bootcode comment says right, the OpenJabNab server says left.

## Hutch compared with this document

| Item | State |
|---|---|
| URLs, `locate.jsp`, message scrambling, login format, `.chor` structure and tempo | consistent with the bootcode source |
| `rotate` in animations | uses the 17 positions: six steps per turn; assumes ears start at 0; timing untested |
| Long pauses in `.chor` | bridged by repeating the tempo opcode (delays add up [boot]) |
| `choreography.Ear` names 0 = `LEFT` | may be swapped; no visible effect while both ears get the same commands |
| Sounds (`MU` + `CH` + `MW`) and cron messages | follow the bootcode source; not tried on a bunny |
| `ping` pages, BOSH, XEP-0199 ping | not implemented |
| Login with a stale password followed by re-registration | not covered by a test |
