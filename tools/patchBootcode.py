#!/usr/bin/env python3
"""Makes data/bunnycode.bin from the stock data/bootcode.bin: no reboot on a lost connection, ear moves stay noticed.

On the real bunny a software reboot leaves the Wi-Fi dead until it is power cycled, and the stock bootcode
reboots whenever the XMPP connection closes. It also notices an ear turned by hand only after the step that follows
the wake-up ear reset, which a program arriving during the reset (our login actions) or a reconnect skips. The
patches change a few bytes inside existing functions of the
compiled program (nothing moves, the size stays the same). See docs/PROTOCOL.md, "The patched bootcode".

File layout: "amber", 8 hex digits (body length), body, "Mind". Body: [u32 n][globals, n - 4 bytes]
[u32 b][bytecode, b bytes][u16 count][count x u32 function offsets in the bytecode]. Integers are little-endian.
A function is [u8 arguments][u16 locals][instructions]; jump targets count from the first instruction.
"""

from __future__ import annotations

import argparse
import hashlib
import sys
from dataclasses import dataclass
from pathlib import Path

DATA_DIR = Path(__file__).resolve().parent.parent / "data"
STOCK_FILE = DATA_DIR / "bootcode.bin"
PATCHED_FILE = DATA_DIR / "bunnycode.bin"
STOCK_SHA256 = "59e91c6a432056ee94b7c8fe8a1eb7da23a9f4539b9c60e031290322bce4de53"
FILE_MAGIC = b"amber"
FILE_END = b"Mind"
BODY_START = len(FILE_MAGIC) + 8
FUNCTION_HEADER_BYTES = 3

# Function numbers in the stock bootcode.
GATE_STREAM_CLOSED = 228    # XmppGateStreamClosed(session, mode)
SESSION_DISCONNECTED = 218  # XmppSessionIsDisconnected(session): reconnect after 5 to 35 s
GATE_RECONNECT = 253        # XmppGateReconnect(session, displayLeds)
LOCATE_ANSWERED = 383       # _configcbhttp(request, answer): the answer of locate.jsp
EAR_RESET_RUN = 309         # earResetRun(): turns the ears until their zero position is found


@dataclass(frozen=True)
class Patch:
    function: int
    offset: int  # from the start of the function, its header included
    old: bytes
    new: bytes
    purpose: str


PATCHES = (
    Patch(GATE_STREAM_CLOSED, 13, bytes.fromhex("0358fe0704035467fb138801"),
          # getlocal 0; push 218; call; return (the rest is never reached)
          bytes([0x07, 0x00, 0x02, SESSION_DISCONNECTED, 0x00, 0x01]) + bytes(6),
          "a closed connection: reconnect instead of rebooting"),
    # The next two make a condition's 'else' jump lead to the following instruction: always the TCP branch.
    Patch(GATE_RECONNECT, 92, bytes.fromhex("1d8700"), bytes.fromhex("1d5c00"),
          "reconnect with TCP even if no TCP socket was ever opened"),
    Patch(GATE_RECONNECT, 216, bytes.fromhex("1d1a01"), bytes.fromhex("1dd800"),
          "keep retrying TCP instead of falling back to BOSH, which Hutch does not speak"),
    # push 0 in place of the reboot's result; jump to where the reboot would have gone on
    Patch(LOCATE_ANSWERED, 120, bytes.fromhex("0358fe0704035467fb1388"), bytes.fromhex("02001c8000") + bytes(6),
          "a failed locate.jsp: the bootcode's 10 s timeout asks again instead of rebooting"),
    # The last step, 'earsmode = EARSMODE_WAIT', pushes global 1006; global 1007 is EARSMODE_WAITANDDETECT.
    Patch(EAR_RESET_RUN, 448, bytes.fromhex("03ee030000"), bytes.fromhex("03ef030000"),
          "a finished ear reset: notice ears turned by hand from then on"),
)


def FunctionTable(image: bytes) -> list[int]:
    """The position in the file of every function. Raises ValueError for something that is not a bootcode."""
    if len(image) < BODY_START + len(FILE_END) or not image.startswith(FILE_MAGIC) or not image.endswith(FILE_END):
        raise ValueError("not a bootcode file")
    globalsLength = int.from_bytes(image[BODY_START:BODY_START + 4], "little")
    lengthAt = BODY_START + globalsLength
    codeStart = lengthAt + 4
    tableAt = codeStart + int.from_bytes(image[lengthAt:codeStart], "little")
    count = int.from_bytes(image[tableAt:tableAt + 2], "little")
    entries = tableAt + 2
    if entries + 4 * count + len(FILE_END) != len(image):
        raise ValueError("not a bootcode file: the function table does not fit")
    return [codeStart + int.from_bytes(image[entries + 4 * i:entries + 4 * i + 4], "little") for i in range(count)]


def PatchBootcode(image: bytes) -> bytes:
    """The patched copy of the stock bootcode. Raises ValueError for any other input."""
    if hashlib.sha256(image).hexdigest() != STOCK_SHA256:
        raise ValueError("this is not the stock bootcode the patches were made for (checksum differs)")
    functions = FunctionTable(image)
    patched = bytearray(image)
    for patch in PATCHES:
        start = functions[patch.function] + patch.offset
        if patched[start:start + len(patch.old)] != patch.old or len(patch.new) != len(patch.old):
            raise ValueError(f"unexpected bytes where the patch goes: {patch.purpose}")
        patched[start:start + len(patch.new)] = patch.new
    return bytes(patched)


def Main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0], add_help=False, allow_abbrev=False)
    parser.add_argument("--help", action="help", help="show this help and exit")
    parser.add_argument("--input", type=Path, default=STOCK_FILE, help="stock bootcode [data/bootcode.bin]")
    parser.add_argument("--output", type=Path, default=PATCHED_FILE, help="patched file [data/bunnycode.bin]")
    args = parser.parse_args(argv)
    try:
        patched = PatchBootcode(args.input.read_bytes())
        args.output.write_bytes(patched)
    except (OSError, ValueError) as error:
        print(f"patchBootcode.py: error: {error}", file=sys.stderr)
        return 2
    for patch in PATCHES:
        print(f"patched: {patch.purpose}")
    print(f"wrote {args.output} (SHA-256 {hashlib.sha256(patched).hexdigest()})")
    return 0


if __name__ == "__main__":
    sys.exit(Main())
