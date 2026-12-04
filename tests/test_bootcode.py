from pathlib import Path

import pytest

from tools.patchBootcode import (GATE_RECONNECT, GATE_STREAM_CLOSED, LOCATE_ANSWERED, PATCHED_FILE, PATCHES,
                                 SESSION_DISCONNECTED, STOCK_FILE, BODY_START, FUNCTION_HEADER_BYTES, FunctionTable,
                                 Main, PatchBootcode)

STOCK = STOCK_FILE.read_bytes()
PATCHED = PATCHED_FILE.read_bytes()
LOG_FUNCTIONS = (3,)
SESSION = "session"

# Opcodes of the virtual machine that the two interpreted paths use.
EXEC, RET, INTB, INT, NIL, DROP, GETLOCALB = 0, 1, 2, 3, 4, 5, 7
NE, GOTO, ELSE, GETGLOBALB, GETGLOBAL, SECHOLN, REBOOT = 23, 28, 29, 36, 37, 96, 136


def Run(image, function, arguments):
    """Interpret one function of the bootcode. Calls are recorded, not followed. Returns (calls, rebooted)."""
    functions = FunctionTable(image)
    code = functions[function] + FUNCTION_HEADER_BYTES
    stack, calls, pc = [], [], code

    def Read(size):
        nonlocal pc
        value = int.from_bytes(image[pc:pc + size], "little")
        pc += size
        return value

    for _ in range(200):
        opcode = Read(1)
        if opcode == EXEC:
            target = stack.pop()
            count = image[functions[target]]
            passed = [stack.pop() for _ in range(count)][::-1]
            calls.append((target, passed))
            stack.append(0)
        elif opcode == RET:
            return calls, False
        elif opcode == INTB:
            stack.append(Read(1))
        elif opcode == INT:
            stack.append(Read(4))
        elif opcode == NIL:
            stack.append(None)
        elif opcode == DROP:
            stack.pop()
        elif opcode == GETLOCALB:
            stack.append(arguments[Read(1)])
        elif opcode in (GETGLOBALB, GETGLOBAL):
            if opcode == GETGLOBALB:
                Read(1)
            else:
                stack.pop()
            stack.append("a constant")
        elif opcode == NE:
            stack.append(int(stack.pop() != stack.pop()))
        elif opcode == GOTO:
            pc = code + Read(2)
        elif opcode == ELSE:
            target = Read(2)
            if not stack.pop():
                pc = code + target
        elif opcode == SECHOLN:
            pass
        elif opcode == REBOOT:
            return calls, True
        else:
            raise AssertionError(f"unexpected opcode {opcode}")
    raise AssertionError("the function does not end")


def Calls(calls):
    return [call for call in calls if call[0] not in LOG_FUNCTIONS]


def TestCommittedBootcodeIsTheStockOneWithThesePatches():
    assert PatchBootcode(STOCK) == PATCHED


def TestOnlyThePatchedBytesDiffer():
    functions = FunctionTable(STOCK)
    assert len(PATCHED) == len(STOCK) and FunctionTable(PATCHED) == functions
    allowed = {functions[patch.function] + patch.offset + i for patch in PATCHES for i in range(len(patch.old))}
    changed = {i for i, (old, new) in enumerate(zip(STOCK, PATCHED)) if old != new}
    assert changed and changed <= allowed
    assert min(changed) > BODY_START


def TestTheDeploymentShipsThePatchedFile():
    workflow = (Path(__file__).resolve().parent.parent / ".github/workflows/deploy.yml").read_text()
    assert "cp data/bunnycode.bin release/data/ " in workflow
    assert "bootcode.bin" not in workflow


def TestStockRebootsWhenTheConnectionCloses():
    assert Run(STOCK, GATE_STREAM_CLOSED, [SESSION, 0])[1]


def TestPatchedReconnectsWhenTheConnectionCloses():
    calls, rebooted = Run(PATCHED, GATE_STREAM_CLOSED, [SESSION, 0])
    assert not rebooted
    assert Calls(calls) == [(SESSION_DISCONNECTED, [SESSION])]


def TestStockRebootsWhenLocateFails():
    assert Run(STOCK, LOCATE_ANSWERED, ["request", None])[1]


def TestPatchedWaitsWhenLocateFails():
    calls, rebooted = Run(PATCHED, LOCATE_ANSWERED, ["request", None])
    assert not rebooted and Calls(calls) == []


@pytest.mark.parametrize("offset", [92, 216])
def TestReconnectAlwaysTakesTheTcpBranch(offset):
    """Both outcomes of the condition now lead to the instruction right after it."""
    position = FunctionTable(PATCHED)[GATE_RECONNECT] + offset
    target = int.from_bytes(PATCHED[position + 1:position + 3], "little")
    assert PATCHED[position] == ELSE
    assert target + FUNCTION_HEADER_BYTES == offset + 3


@pytest.mark.parametrize("image", [PATCHED, STOCK[:-1], b"", b"amber"])
def TestAnythingButTheStockBootcodeIsRefused(image):
    with pytest.raises(ValueError):
        PatchBootcode(image)


@pytest.mark.parametrize("image", [b"", b"x" * 100, STOCK[:-8] + b"Mind"])
def TestFunctionTableRefusesOtherFiles(image):
    with pytest.raises(ValueError):
        FunctionTable(image)


def TestCommandWritesThePatchedFile(tmp_path, capsys):
    output = tmp_path / "out.bin"
    assert Main(["--input", str(STOCK_FILE), "--output", str(output)]) == 0
    assert output.read_bytes() == PATCHED
    assert "instead of rebooting" in capsys.readouterr().out


@pytest.mark.parametrize("name", ["missing.bin", "other.bin"])
def TestCommandWritesNothingForABadInput(tmp_path, name, capsys):
    (tmp_path / "other.bin").write_bytes(b"something else")
    output = tmp_path / "out.bin"
    assert Main(["--input", str(tmp_path / name), "--output", str(output)]) == 2
    assert not output.exists()
    assert "error" in capsys.readouterr().err


def TestCommandHasNoShortOptions():
    with pytest.raises(SystemExit):
        Main(["-h"])
