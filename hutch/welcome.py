"""The 'welcome' show played when a bunny connects: full ear rotation and a colour sweep."""

from __future__ import annotations

import colorsys

from hutch.choreography import Choreography, Direction, Ear, Led

# The bootcode replaces a leading "broadcast" in resource paths with the "broad" value from
# locate.jsp, so "CH broadcast/<path>" is fetched from "<public host>/<BROAD_DIR>/<path>".
BROAD_DIR = "broad"
WELCOME_PATH = "hutch/welcome.chor"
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
