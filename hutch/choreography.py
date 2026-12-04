"""Choreography (.chor) binary builder: timed LED and ear-motor actions."""

from __future__ import annotations

from dataclasses import dataclass
from enum import IntEnum

OP_SET_TEMPO = 0x01
OP_LED = 0x07
OP_MOTOR = 0x08
MAX_DELTA = 255


class Led(IntEnum):
    BOTTOM = 0
    RIGHT = 1
    MIDDLE = 2
    LEFT = 3
    TOP = 4


class Ear(IntEnum):
    LEFT = 0
    RIGHT = 1


class Direction(IntEnum):
    FORWARD = 0
    BACKWARD = 1


@dataclass(frozen=True)
class _Action:
    tick: int
    data: bytes


class Choreography:
    """Collects actions on a tick timeline and serializes them."""

    def __init__(self, tempoMs: int = 100) -> None:
        self.tempoMs = tempoMs
        self._actions: list[_Action] = []

    def AddLed(self, tick: int, led: Led, red: int, green: int, blue: int) -> None:
        data = bytes([OP_LED, int(led), red, green, blue, 0, 0])
        self._actions.append(_Action(tick, data))

    def AddMotor(self, tick: int, ear: Ear, position: int, direction: Direction) -> None:
        data = bytes([OP_MOTOR, int(ear), position, int(direction)])
        self._actions.append(_Action(tick, data))

    def Build(self, endTick: int = 0) -> bytes:
        """Serialize. The show lasts at least until endTick, even if nothing happens at its end."""
        tempo = bytes([OP_SET_TEMPO, max(1, min(255, self.tempoMs // 10))])
        body = bytearray([0]) + tempo
        last = 0
        # Stable sort keeps insertion order for actions sharing a tick.
        actions = sorted(self._actions, key=lambda item: item.tick)
        if endTick > (actions[-1].tick if actions else 0):
            actions.append(_Action(endTick, tempo))  # setting the tempo again changes nothing: a pure pause
        for action in actions:
            delta = action.tick - last
            while delta > MAX_DELTA:  # a delay is one byte: bridge long pauses with no-op steps
                body.append(MAX_DELTA)
                body += tempo
                delta -= MAX_DELTA
            body.append(delta)
            body += action.data
            last = action.tick
        return len(body).to_bytes(4, "big") + bytes(body) + bytes(4)
