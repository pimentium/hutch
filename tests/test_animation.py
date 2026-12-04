"""Tests for the animation commands."""

import pytest

from hutch.animation import CompileAnimation


def _Events(data):
    """(tick, opcode, parameters) for every step of a .chor file, without the tempo steps."""
    counts = {1: 1, 7: 6, 8: 3}
    body = data[4:4 + int.from_bytes(data[:4], "big")]
    assert data[-4:] == bytes(4)
    tick, pos, events = 0, 0, []
    while pos < len(body):
        tick += body[pos]
        opcode = body[pos + 1]
        events.append((tick, opcode, tuple(body[pos + 2:pos + 2 + counts[opcode]])))
        pos += 2 + counts[opcode]
    return events


def _Compile(*steps, **options):
    return _Events(CompileAnimation({"steps": list(steps), **options}))


def _Leds(events):
    return [(tick, params[0], params[1:4]) for tick, opcode, params in events if opcode == 7]


def _Motors(events):
    return [(tick, *params) for tick, opcode, params in events if opcode == 8]


def _Length(events):
    return events[-1][0]


def TestLightsAndWait():
    events = _Compile({"light": {"leds": "top", "color": "#102030"}}, {"wait": 0.5},
                      {"light": {"leds": ["left", "bottom"], "color": [1, 2, 3]}}, {"wait": 1},
                      {"lights_off": "all"})
    assert _Leds(events)[:3] == [(0, 4, (16, 32, 48)), (5, 0, (1, 2, 3)), (5, 3, (1, 2, 3))]
    assert _Leds(events)[3:] == [(15, led, (0, 0, 0)) for led in range(5)]


def TestTrailingWaitIsPartOfTheShow():
    assert _Length(_Compile({"light": {"color": "red"}}, {"wait": 2})) == 20


def TestTickLength():
    events = _Compile({"wait": 1}, {"light": {"color": "red"}}, tick_ms=50)
    assert events[0] == (0, 1, (5,)) and _Leds(events)[0][0] == 20


def TestEarCommand():
    events = _Compile({"ear": {"ears": "right", "position": 5, "direction": "backward"}},
                      {"ear": {"position": 16}})
    assert _Motors(events) == [(0, 1, 5, 1), (0, 0, 16, 0), (0, 1, 16, 0)]


def TestRotateStartsWhereTheEarIs():
    events = _Compile({"ear": {"ears": "left", "position": 10}}, {"wait": 1},
                      {"rotate": {"ears": "left", "turns": 0.5, "duration": 0.9}})
    positions = [position for _, _, position, _ in _Motors(events)[1:]]
    assert positions[-1] == (10 + 8) % 17 and len(positions) == 3


def TestRotateBackward():
    events = _Compile({"rotate": {"ears": "right", "direction": "backward"}})
    assert [position for _, _, position, _ in _Motors(events)] == [14, 11, 9, 6, 3, 0]
    assert _Length(events) == 24


def TestGlideMovesOnePositionAtATime():
    events = _Compile({"glide": {"ears": "left", "position": 3, "duration": 0.6}},
                      {"glide": {"ears": "left", "position": 15, "direction": "backward", "duration": 1}})
    assert [(tick, position, direction) for tick, _, position, direction in _Motors(events)] == [
        (2, 1, 0), (4, 2, 0), (6, 3, 0),
        (8, 2, 1), (10, 1, 1), (12, 0, 1), (14, 16, 1), (16, 15, 1)]


def TestGlideToWhereTheEarsAreOnlyWaits():
    events = _Compile({"glide": {"position": 0, "duration": 2}})
    assert not _Motors(events) and _Length(events) == 20


def TestRainbowAndFade():
    events = _Compile({"rainbow": {"duration": 0.5, "leds": "middle"}},
                      {"fade": {"leds": "middle", "color": "white", "duration": 0.4}})
    leds = _Leds(events)
    assert [tick for tick, _, _ in leds] == [0, 1, 2, 3, 4, 6, 7, 8, 9]
    assert leds[-1][2] == (255, 255, 255) and len({colour for _, _, colour in leds}) == len(leds)


def TestFadeOutIsDarkAtTheEnd():
    leds = _Leds(_Compile({"light": {"color": "red"}}, {"fade": {"duration": 0.2}}))
    assert [colour for _, led, colour in leds if led == 0] == [(255, 0, 0), (127, 0, 0), (0, 0, 0)]


def TestTogetherEndsWithTheLongest():
    events = _Compile({"together": [{"wait": 2}, {"sequence": [{"wait": 0.5}, {"light": {"color": "red"}}]}]},
                      {"lights_off": "top"})
    assert _Leds(events)[0][0] == 5 and _Leds(events)[-1][0] == 20


def TestFadeUsesTheColourOfThatMomentNotTheLastWritten():
    events = _Compile({"together": [{"sequence": [{"wait": 0.1}, {"light": {"leds": "top", "color": "blue"}}]},
                                    {"light": {"leds": "top", "color": "red"}}]},
                      {"fade": {"leds": "top", "duration": 0.2}})
    assert _Leds(events)[-2] == (2, 4, (0, 0, 127))


def TestRepeat():
    events = _Compile({"repeat": {"times": 3, "steps": [{"light": {"leds": "top", "color": "red"}}, {"wait": 0.2},
                                                        {"lights_off": "top"}, {"wait": 0.2}]}})
    assert [tick for tick, _, _ in _Leds(events)] == [0, 2, 4, 6, 8, 10]
    assert _Length(events) == 12


def TestLongPause():
    assert _Length(_Compile({"wait": 100}, {"light": {"color": "red"}})) == 1000


@pytest.mark.parametrize("spec, message", [
    ({}, "missing steps"),
    ({"steps": []}, "list of commands"),
    ({"steps": [{"dance": 1}]}, "not one of"),
    ({"steps": [{"wait": 1, "light": {}}]}, "one command"),
    ({"steps": [{"wait": 0}]}, "duration"),
    ({"steps": [{"wait": "1"}]}, "duration"),
    ({"steps": [{"wait": True}]}, "duration"),
    ({"steps": [{"light": {"color": "mauve"}}]}, "not a colour"),
    ({"steps": [{"light": {"color": False}}]}, "not a colour"),
    ({"steps": [{"light": {"color": [0, 0, 256]}}]}, "not a colour"),
    ({"steps": [{"light": {"leds": "nose", "color": "red"}}]}, "not one of"),
    ({"steps": [{"light": {"leds": [], "color": "red"}}]}, "no LEDs"),
    ({"steps": [{"ear": {"position": 17}}]}, "from 0 to 16"),
    ({"steps": [{"ear": {"ears": "middle", "position": 1}}]}, "not one of"),
    ({"steps": [{"glide": {"position": 5}}]}, "missing duration"),
    ({"steps": [{"glide": {"position": 17, "duration": 1}}]}, "from 0 to 16"),
    ({"steps": [{"glide": {"position": 5, "duration": 0.4}}]}, "too short"),
    ({"steps": [{"rotate": {"turns": 0}}]}, "turns"),
    ({"steps": [{"rotate": {"duration": 0.3}}]}, "too short"),
    ({"steps": [{"rotate": {"speed": 2}}]}, "unknown key speed"),
    ({"steps": [{"repeat": {"times": 0, "steps": [{"wait": 1}]}}]}, "times"),
    ({"steps": [{"repeat": {"times": 1000, "steps": [{"wait": 1}]}}]}, "longer than"),
    ({"steps": [{"repeat": {"times": 1000, "steps": [{"repeat": {"times": 1000, "steps": [
        {"light": {"color": "red"}}]}}]}}]}, "too long"),
    ({"steps": [{"wait": 1}], "tick_ms": 15}, "tick_ms"),
])
def TestMistakesAreReported(spec, message):
    with pytest.raises(ValueError, match=message):
        CompileAnimation(spec)
