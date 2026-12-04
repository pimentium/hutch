"""Tests for the configuration file: events, actions and the program sent to the bunny."""

import logging
from pathlib import Path

import pytest

from hutch.events import (AnimationAction, BuildProgram, LoadEventConfig, RESOURCE_MAX_BYTES, SoundAction)

PROJECT_DIR = Path(__file__).resolve().parent.parent
ANIMATION = "{animation: {steps: [{wait: 1}]}}"


def _Load(folder, text):
    (folder / "a.mp3").write_bytes(b"A")
    (folder / "b b.mp3").write_bytes(b"B")
    path = folder / "events.yaml"
    path.write_text(text)
    return LoadEventConfig(path)


def _LastEarPositions(data):
    body = data[4:4 + int.from_bytes(data[:4], "big")]
    positions, pos = {}, 0
    while pos < len(body):
        opcode = body[pos + 1]
        if opcode == 8:
            positions[body[pos + 2]] = body[pos + 3]
        pos += 2 + {1: 1, 7: 6, 8: 3}[opcode]
    return positions


def TestRepositoryConfiguration():
    config = LoadEventConfig(PROJECT_DIR / "hutch.yaml")
    assert str(config.timezone) == "Europe/Zurich"
    sound, animation = config.login
    assert sound.path.name == "bunny3.mp3" and isinstance(animation, AnimationAction)
    stretch, chime, night = config.cron
    assert [rule.schedule for rule in config.cron] == ["0 9 * * *", "0 10-23 * * *", "0 0 * * *"]
    assert [rule.actions[0].path.name for rule in config.cron] == ["bunny2.mp3", "bunny1.mp3", "bunny1.mp3"]
    assert [len(rule.actions) for rule in config.cron] == [2, 1, 2]
    assert _LastEarPositions(stretch.actions[1].data) == {0: 0, 1: 0}  # ends with the ears up
    assert _LastEarPositions(night.actions[1].data) == {0: 5, 1: 5}  # horizontal
    for action in config.resources.values():
        if isinstance(action, SoundAction):
            assert action.path.stat().st_size <= RESOURCE_MAX_BYTES


def TestNoFileMeansNoEvents():
    config = LoadEventConfig(None)
    assert (config.login, config.cron, config.timezone) == ((), (), None)


@pytest.mark.parametrize("text", ["", "# only a comment\n", "events:\n", "events: {cron: []}"])
def TestEmptyConfiguration(tmp_path, text):
    config = _Load(tmp_path, text)
    assert (config.login, config.cron) == ((), ())


def TestSeveralActionsKeepTheirOrder(tmp_path):
    config = _Load(tmp_path, f"""
events:
  login:
    actions:
      - sound: a.mp3
      - {ANIMATION}
      - sound: {{file: b b.mp3, wait: true}}
      - {ANIMATION}
""")
    assert BuildProgram(config.login) == (
        "MU broadcast/hutch/sound/1-a\n"
        "CH broadcast/hutch/animation/2.chor\n"
        "MW\n"  # the first sound has to end before the next one starts
        "MU broadcast/hutch/sound/3-b-b\n"
        "MW\n"
        "CH broadcast/hutch/animation/4.chor\n")
    assert set(config.resources) == {action.resource for action in config.login}


def TestTrailingSoundIsWaitedFor(tmp_path):
    config = _Load(tmp_path, "events: {login: {actions: [{sound: a.mp3}, {sound: a.mp3}]}}")
    assert BuildProgram(config.login).splitlines()[1::2] == ["MW", "MW"]
    assert BuildProgram(()) == ""


def TestCronRules(tmp_path):
    config = _Load(tmp_path, """
timezone: UTC
events:
  cron:
    - {schedule: "*/5 * * * *", actions: [{sound: a.mp3}]}
    - {name: night, schedule: "0 22 * * mon-fri", actions: [{sound: a.mp3}]}
""")
    assert [rule.name for rule in config.cron] == ["*/5 * * * *", "night"]
    assert str(config.timezone) == "UTC"


@pytest.mark.parametrize("text, message", [
    ("timezone: Mars/Olympus", "unknown time zone"),
    ("sound: a.mp3", "unknown key sound"),
    ("events: {logout: {}}", "unknown key logout"),
    ("events: {login: {}}", "missing actions"),
    ("events: {login: {actions: []}}", "list of actions"),
    ("events: {login: {actions: [{dance: 1}]}}", "either 'sound"),
    ("events: {login: {actions: [{sound: a.mp3, animation: {}}]}}", "either 'sound"),
    ("events: {login: {actions: [{sound: missing.mp3}]}}", "no sound file"),
    ("events: {login: {actions: [{sound: {file: a.mp3, wait: soon}}]}}", "true or false"),
    ("events: {cron: [{schedule: '61 * * * *', actions: [{sound: a.mp3}]}]}", "not a cron expression"),
    ("events: {cron: [{schedule: '* * * * * *', actions: [{sound: a.mp3}]}]}", "not a cron expression"),
    ("events: {cron: [{schedule: 5, actions: [{sound: a.mp3}]}]}", "not a cron expression"),
    ("events: {cron: [{actions: [{sound: a.mp3}]}]}", "missing schedule"),
    ("events: {cron: {}, cron: []}", "appears twice"),
    ("events: [", "events.yaml"),
    ("timezone: !!python/name:os.system", "events.yaml"),
])
def TestMistakesAreReported(tmp_path, text, message):
    with pytest.raises(ValueError, match=message):
        _Load(tmp_path, text)


def TestMissingFile(tmp_path):
    with pytest.raises(OSError):
        LoadEventConfig(tmp_path / "none.yaml")


def TestLongSoundIsAcceptedWithAWarning(tmp_path, caplog):
    (tmp_path / "long.mp3").write_bytes(bytes(RESOURCE_MAX_BYTES + 1))
    with caplog.at_level(logging.WARNING):
        config = _Load(tmp_path, "events: {login: {actions: [{sound: long.mp3}]}}")
    assert len(config.login) == 1 and "cuts it off" in caplog.text


@pytest.mark.parametrize("text, value", [
    ("", 0), ("taichi:", 0), ("taichi: off", 0), ("taichi: 'off'", 0),
    ("taichi: rare", 40), ("taichi: normal", 80), ("taichi: often", 255)])
def TestTaiChiFrequency(tmp_path, text, value):
    assert _Load(tmp_path, text).taichi == value


@pytest.mark.parametrize("setting", ["on", "true", "sometimes", "80", "0", "[rare]"])
def TestUnknownTaiChiFrequencyIsReported(tmp_path, setting):
    with pytest.raises(ValueError, match="taichi: expected one of off, rare, normal, often"):
        _Load(tmp_path, f"taichi: {setting}")


def TestClickAndDoubleClickEvents(tmp_path):
    config = _Load(tmp_path, "events:\n"
                   "  click:\n"
                   "    single: {actions: [{sound: a.mp3}]}\n"
                   "    double: {actions: [{sound: b b.mp3}, {sound: a.mp3}]}\n")
    assert [action.path.name for action in config.click] == ["a.mp3"]
    assert [action.path.name for action in config.doubleClick] == ["b b.mp3", "a.mp3"]
    assert {action.resource for action in config.click + config.doubleClick} == set(config.resources)


@pytest.mark.parametrize("text", ["events:\n  click:\n", "events: {click: {}}", "events: {click: {single:, double:}}"])
def TestClicksAreOptional(tmp_path, text):
    config = _Load(tmp_path, text)
    assert config.click == config.doubleClick == ()


def TestOneKindOfClickIsEnough(tmp_path):
    config = _Load(tmp_path, "events: {click: {double: {actions: [{sound: a.mp3}]}}}")
    assert config.click == () and len(config.doubleClick) == 1


@pytest.mark.parametrize("text, message", [
    ("events: {click: {single: {}}}", "events.click.single"),
    ("events: {click: {double: {actions: []}}}", "events.click.double.actions"),
    ("events: {click: {triple: {actions: [{sound: a.mp3}]}}}", "triple"),
    ("events: {click: {actions: [{sound: a.mp3}]}}", "actions"),
    ("events: {double_click: {actions: [{sound: a.mp3}]}}", "double_click"),
    ("events: {click: []}", "events.click"),
    ("events: {click: {single: {actions: [{sound: none.mp3}]}}}", "events.click.single.actions")])
def TestClickMistakesAreReported(tmp_path, text, message):
    with pytest.raises(ValueError, match=message):
        _Load(tmp_path, text)


def TestRepositoryButtonSounds():
    config = LoadEventConfig(PROJECT_DIR / "hutch.yaml")
    assert [action.path.name for action in config.click] == ["bunny1.mp3"]
    assert [action.path.name for action in config.doubleClick] == ["bunny2.mp3"]
