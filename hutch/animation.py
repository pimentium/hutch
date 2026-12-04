"""Compiles the animation commands of the configuration file into a choreography (.chor) file.

Commands run one after another. 'ear', 'light' and 'lights_off' take no time; 'wait', 'glide', 'rotate',
'rainbow' and 'fade' last for their duration; 'together' runs its commands at the same time.
"""

from __future__ import annotations

import colorsys
import re
from typing import Any, Callable

from hutch.choreography import Choreography, Direction, Ear, Led

EAR_POSITIONS = 17  # positions per full turn, as counted by the bootcode (EARS_HOLES)
STEPS_PER_TURN = 6  # a rotation is sent as this many target positions per turn
DEFAULT_TICK_MS = 100
MIN_TICK_MS = 10
MAX_TICK_MS = 2550
MAX_SECONDS = 300
MAX_COMMANDS = 10_000

NAMED_COLORS = {
    "black": (0, 0, 0), "white": (255, 255, 255), "red": (255, 0, 0), "green": (0, 255, 0),
    "blue": (0, 0, 255), "yellow": (255, 255, 0), "cyan": (0, 255, 255), "magenta": (255, 0, 255),
    "orange": (255, 128, 0), "purple": (128, 0, 255), "pink": (255, 64, 128),
}
HEX_COLOR = re.compile(r"^#([0-9a-fA-F]{6})$")
LED_NAMES = {led.name.lower(): led for led in Led}
EAR_NAMES = {"left": (Ear.LEFT,), "right": (Ear.RIGHT,), "both": (Ear.LEFT, Ear.RIGHT)}
DIRECTION_NAMES = {"forward": Direction.FORWARD, "backward": Direction.BACKWARD}

Color = tuple[float, float, float]


def CheckKeys(value: Any, where: str, allowed: tuple[str, ...], required: tuple[str, ...] = ()) -> dict:
    """The value as a mapping with only known keys. Raises ValueError naming the place."""
    if not isinstance(value, dict):
        raise ValueError(f"{where}: expected a mapping with {', '.join(allowed)}")
    unknown = [str(key) for key in value if key not in allowed]
    if unknown:
        raise ValueError(f"{where}: unknown key {', '.join(unknown)} (allowed: {', '.join(allowed)})")
    missing = [key for key in required if key not in value]
    if missing:
        raise ValueError(f"{where}: missing {', '.join(missing)}")
    return value


def _IsNumber(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _Choice(value: Any, choices: dict, where: str):
    if not isinstance(value, str) or value not in choices:
        raise ValueError(f"{where}: {value!r} is not one of {', '.join(choices)}")
    return choices[value]


def _Position(value: Any, where: str) -> int:
    if type(value) is not int or not 0 <= value < EAR_POSITIONS:
        raise ValueError(f"{where}: position must be a whole number from 0 to {EAR_POSITIONS - 1}")
    return value


def _Leds(value: Any, where: str) -> list[Led]:
    """'all', one LED name or a list of names, in the fixed LED order."""
    if value == "all":
        return list(Led)
    names = value if isinstance(value, list) else [value]
    if not names:
        raise ValueError(f"{where}: no LEDs given")
    return sorted({_Choice(name, LED_NAMES, where) for name in names})


def _Color(value: Any, where: str) -> Color:
    if isinstance(value, str):
        if value in NAMED_COLORS:
            return NAMED_COLORS[value]
        match = HEX_COLOR.match(value)
        if match:
            return tuple(bytes.fromhex(match.group(1)))
    if (isinstance(value, list) and len(value) == 3
            and all(isinstance(part, int) and not isinstance(part, bool) and 0 <= part <= 255 for part in value)):
        return tuple(value)
    raise ValueError(f"{where}: {value!r} is not a colour: use a name ({', '.join(NAMED_COLORS)}), "
                     f"\"#rrggbb\" or [red, green, blue]")


class _Timeline:
    """Builds the choreography and remembers what each LED and ear was told, and when."""

    def __init__(self, tickMs: int) -> None:
        self.tickMs = tickMs
        self.chor = Choreography(tempoMs=tickMs)
        self.commands = 0
        self._colors: dict[Led, list[tuple[int, Color]]] = {led: [] for led in Led}
        self._positions: dict[Ear, list[tuple[int, int]]] = {ear: [] for ear in Ear}

    @staticmethod
    def _ValueAt(history: list, tick: int, default):
        """The latest value set at or before tick; of several at the same tick, the one written last."""
        best, value = -1, default
        for when, written in history:
            if best <= when <= tick:
                best, value = when, written
        return value

    def ColorAt(self, led: Led, tick: int) -> Color:
        return self._ValueAt(self._colors[led], tick, NAMED_COLORS["black"])

    def PositionAt(self, ear: Ear, tick: int) -> int:
        return self._ValueAt(self._positions[ear], tick, 0)  # ears are taken to start at 0

    def _Count(self) -> None:
        self.commands += 1
        if self.commands > MAX_COMMANDS:
            raise ValueError(f"The animation is too long: more than {MAX_COMMANDS} single movements and lights")

    def SetLed(self, tick: int, led: Led, color: Color) -> None:
        self._Count()
        self._colors[led].append((tick, color))
        self.chor.AddLed(tick, led, *(int(part) for part in color))

    def MoveEar(self, tick: int, ear: Ear, position: int, direction: Direction) -> None:
        self._Count()
        self._positions[ear].append((tick, position))
        self.chor.AddMotor(tick, ear, position, direction)

    def Ticks(self, value: Any, where: str) -> int:
        """A duration in seconds as a whole number of ticks (at least one)."""
        if not _IsNumber(value) or not 0 < value <= MAX_SECONDS:
            raise ValueError(f"{where}: {value!r} is not a duration in seconds (above 0, at most {MAX_SECONDS})")
        return max(1, round(value * 1000 / self.tickMs))

    def CheckEnd(self, tick: int, where: str) -> int:
        if tick * self.tickMs > MAX_SECONDS * 1000:
            raise ValueError(f"{where}: the animation lasts longer than {MAX_SECONDS} seconds")
        return tick

    # ----- commands: each takes its parameters and the start tick and returns the end tick -----

    def Wait(self, params: Any, start: int, where: str) -> int:
        return start + self.Ticks(params, where)

    def Light(self, params: Any, start: int, where: str) -> int:
        params = CheckKeys(params, where, ("leds", "color"), ("color",))
        color = _Color(params["color"], where)
        for led in _Leds(params.get("leds", "all"), where):
            self.SetLed(start, led, color)
        return start

    def LightsOff(self, params: Any, start: int, where: str) -> int:
        for led in _Leds(params, where):
            self.SetLed(start, led, NAMED_COLORS["black"])
        return start

    def MoveTo(self, params: Any, start: int, where: str) -> int:
        params = CheckKeys(params, where, ("ears", "position", "direction"), ("position",))
        position = _Position(params["position"], where)
        direction = _Choice(params.get("direction", "forward"), DIRECTION_NAMES, where)
        for ear in _Choice(params.get("ears", "both"), EAR_NAMES, where):
            self.MoveEar(start, ear, position, direction)
        return start

    def Glide(self, params: Any, start: int, where: str) -> int:
        """Move slowly to a position: one position at a time, spread over the duration."""
        params = CheckKeys(params, where, ("ears", "position", "direction", "duration"), ("position", "duration"))
        position = _Position(params["position"], where)
        duration = self.Ticks(params["duration"], where)
        direction = _Choice(params.get("direction", "forward"), DIRECTION_NAMES, where)
        sign = 1 if direction is Direction.FORWARD else -1
        self.CheckEnd(start + duration, where)
        for ear in _Choice(params.get("ears", "both"), EAR_NAMES, where):
            origin = self.PositionAt(ear, start)
            distance = (sign * (position - origin)) % EAR_POSITIONS
            if duration < distance:
                raise ValueError(f"{where}: too short for {distance} positions: at least "
                                 f"{distance * self.tickMs / 1000} s")
            for index in range(1, distance + 1):
                self.MoveEar(start + round(index * duration / distance), ear,
                             (origin + sign * index) % EAR_POSITIONS, direction)
        return start + duration

    def Rotate(self, params: Any, start: int, where: str) -> int:
        params = CheckKeys(params, where, ("ears", "turns", "direction", "duration"))
        turns = params.get("turns", 1)
        if not _IsNumber(turns) or not 0 < turns <= 100:
            raise ValueError(f"{where}: turns must be a number above 0, at most 100")
        duration = self.Ticks(params.get("duration", 2.4 * turns), where)
        steps = max(1, round(STEPS_PER_TURN * turns))
        if duration < steps:
            raise ValueError(f"{where}: too short for {turns} turn(s): at least {steps * self.tickMs / 1000} s")
        direction = _Choice(params.get("direction", "forward"), DIRECTION_NAMES, where)
        sign = 1 if direction is Direction.FORWARD else -1
        ears = _Choice(params.get("ears", "both"), EAR_NAMES, where)
        origins = {ear: self.PositionAt(ear, start) for ear in ears}
        for index in range(1, steps + 1):
            offset = round(index * round(EAR_POSITIONS * turns) / steps)
            for ear in ears:
                self.MoveEar(start + round(index * duration / steps), ear,
                             (origins[ear] + sign * offset) % EAR_POSITIONS, direction)
        return start + duration

    def Rainbow(self, params: Any, start: int, where: str) -> int:
        params = CheckKeys(params, where, ("leds", "duration"))
        duration = self.Ticks(params.get("duration", 2.4), where)
        leds = _Leds(params.get("leds", "all"), where)
        self.CheckEnd(start + duration, where)
        for tick in range(duration):
            for led in leds:
                hue = (tick / duration + int(led) / len(Led)) % 1.0
                self.SetLed(start + tick, led, tuple(part * 255 for part in colorsys.hsv_to_rgb(hue, 1.0, 1.0)))
        return start + duration

    def Fade(self, params: Any, start: int, where: str) -> int:
        params = CheckKeys(params, where, ("leds", "color", "duration"))
        duration = self.Ticks(params.get("duration", 1.2), where)
        target = _Color(params.get("color", "black"), where)
        leds = _Leds(params.get("leds", "all"), where)
        origins = {led: self.ColorAt(led, start) for led in leds}
        self.CheckEnd(start + duration, where)
        for step in range(1, duration + 1):
            done = step / duration
            for led in leds:
                self.SetLed(start + step, led,
                            tuple(old * (1 - done) + new * done for old, new in zip(origins[led], target)))
        return start + duration

    def Together(self, params: Any, start: int, where: str) -> int:
        return max(self.Run(command, start, f"{where}[{index}]")
                   for index, command in enumerate(_CommandList(params, where)))

    def Sequence(self, params: Any, start: int, where: str) -> int:
        for index, command in enumerate(_CommandList(params, where)):
            start = self.Run(command, start, f"{where}[{index}]")
        return start

    def Repeat(self, params: Any, start: int, where: str) -> int:
        params = CheckKeys(params, where, ("times", "steps"), ("times", "steps"))
        times = params["times"]
        if type(times) is not int or not 1 <= times <= 1000:
            raise ValueError(f"{where}: times must be a whole number from 1 to 1000")
        for _ in range(times):
            start = self.Sequence(params["steps"], start, f"{where}.steps")
        return start

    def Run(self, command: Any, start: int, where: str) -> int:
        if not isinstance(command, dict) or len(command) != 1:
            raise ValueError(f"{where}: each step is one command, such as '- wait: 1'")
        (name, params), = command.items()
        handler = _Choice(name, COMMANDS, where)
        return self.CheckEnd(handler(self, params, start, f"{where}.{name}"), where)


COMMANDS: dict[str, Callable[[_Timeline, Any, int, str], int]] = {
    "wait": _Timeline.Wait,
    "light": _Timeline.Light,
    "lights_off": _Timeline.LightsOff,
    "ear": _Timeline.MoveTo,
    "glide": _Timeline.Glide,
    "rotate": _Timeline.Rotate,
    "rainbow": _Timeline.Rainbow,
    "fade": _Timeline.Fade,
    "together": _Timeline.Together,
    "sequence": _Timeline.Sequence,
    "repeat": _Timeline.Repeat,
}


def _CommandList(value: Any, where: str) -> list:
    if not isinstance(value, list) or not value:
        raise ValueError(f"{where}: expected a list of commands")
    return value


def CompileAnimation(spec: Any, where: str = "animation") -> bytes:
    """Turn {'steps': [...], 'tick_ms': 100} into .chor bytes. Raises ValueError."""
    spec = CheckKeys(spec, where, ("tick_ms", "steps"), ("steps",))
    tickMs = spec.get("tick_ms", DEFAULT_TICK_MS)
    if type(tickMs) is not int or not MIN_TICK_MS <= tickMs <= MAX_TICK_MS or tickMs % 10:
        raise ValueError(f"{where}: tick_ms must be a multiple of 10 from {MIN_TICK_MS} to {MAX_TICK_MS}")
    timeline = _Timeline(tickMs)
    end = timeline.Sequence(spec["steps"], 0, f"{where}.steps")
    return timeline.chor.Build(endTick=end)
