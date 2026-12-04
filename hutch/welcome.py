"""What a bunny does when it has connected: the login sound, a full ear rotation and a colour sweep."""

from __future__ import annotations

import colorsys
from pathlib import Path

from hutch.choreography import Choreography, Direction, Ear, Led

# The bootcode replaces a leading "broadcast" in resource paths with the "broad" value from
# locate.jsp, so "CH broadcast/<path>" is fetched from "<public host>/<BROAD_DIR>/<path>".
BROAD_DIR = "broad"
WELCOME_PATH = "hutch/welcome.chor"
LOGIN_SOUND_PATH = "hutch/loginsound"  # no extension: the audio chip recognises the format from the bytes
# The bootcode stops downloading a resource after 300000 bytes (HTTP header included) and plays what it got.
LOGIN_SOUND_MAX_BYTES = 290_000
WELCOME_TEMPO_MS = 100
EAR_POSITIONS = 17  # positions per full turn, as counted by the bootcode (EARS_HOLES)
EAR_STEPS = 6
SWEEP_TICKS = 24
FADE_TICKS = 12
LED_COUNT = 5
LED_ORDER = [Led.BOTTOM, Led.RIGHT, Led.MIDDLE, Led.LEFT, Led.TOP]


def _HueToRgb(hue: float, value: float) -> tuple[int, int, int]:
    red, green, blue = colorsys.hsv_to_rgb(hue % 1.0, 1.0, value)
    return int(red * 255), int(green * 255), int(blue * 255)


def HasLoginSound(path: Path | None) -> bool:
    return path is not None and path.is_file() and path.stat().st_size > 0


def BuildWelcomeProgram(withSound: bool) -> str:
    """The commands pushed to the bunny. It downloads every named file before it starts the first one."""
    show = f"CH broadcast/{WELCOME_PATH}\n"
    if not withSound:
        return show
    # MU starts the sound and goes on at once, so the show runs along with it; MW waits for the sound to end.
    return f"MU broadcast/{LOGIN_SOUND_PATH}\n{show}MW\n"


def BuildWelcome() -> bytes:
    chor = Choreography(tempoMs=WELCOME_TEMPO_MS)

    # Ears: both turn forward one full revolution in evenly spread steps, then rest at 0.
    for index in range(1, EAR_STEPS + 1):
        position = round(index * EAR_POSITIONS / EAR_STEPS) % EAR_POSITIONS
        for ear in (Ear.LEFT, Ear.RIGHT):
            chor.AddMotor(index * 4, ear, position, Direction.FORWARD)

    # LEDs: a rainbow chasing around the five LEDs ...
    for tick in range(SWEEP_TICKS):
        for ledIndex, led in enumerate(LED_ORDER):
            hue = tick / SWEEP_TICKS + ledIndex / LED_COUNT
            chor.AddLed(tick, led, *_HueToRgb(hue, 1.0))

    # ... then a soft fade to off.
    finalHue = (SWEEP_TICKS - 1) / SWEEP_TICKS
    for fadeStep in range(1, FADE_TICKS + 1):
        brightness = 1.0 - fadeStep / FADE_TICKS
        for ledIndex, led in enumerate(LED_ORDER):
            hue = finalHue + ledIndex / LED_COUNT
            chor.AddLed(SWEEP_TICKS + fadeStep, led, *_HueToRgb(hue, brightness))

    return chor.Build()
