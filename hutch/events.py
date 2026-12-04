"""The YAML configuration file: which actions the bunny performs on which events.

Everything is checked and compiled when the file is loaded, so a mistake stops the server at startup.
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Mapping, Union
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import yaml
from croniter import croniter

from hutch.animation import CheckKeys, CompileAnimation
from hutch.packets import TAICHI_OFF

LOG = logging.getLogger("hutch.events")

# The bootcode replaces a leading "broadcast" in resource paths with the "broad" value from
# locate.jsp, so "CH broadcast/<path>" is fetched from "<public host>/<BROAD_DIR>/<path>".
BROAD_DIR = "broad"
RESOURCE_DIR = "hutch"
# The bootcode stops downloading a resource after 300000 bytes (HTTP header included) and uses what it got.
RESOURCE_MAX_BYTES = 290_000
CRON_FIELDS = 5
# 'taichi' values as the bootcode reads them. The waits between shows are random: rare 2 to 6.5 hours,
# normal 40 minutes to 2 hours, often 20 to 60 minutes.
TAICHI_FREQUENCIES = {"off": TAICHI_OFF, "rare": 40, "normal": 80, "often": 255}
UNSAFE_NAME = re.compile(r"[^A-Za-z0-9_-]+")


@dataclass(frozen=True)
class SoundAction:
    resource: str  # path below BROAD_DIR under which the bunny downloads it
    path: Path
    wait: bool = False  # finish the sound before the next action starts


@dataclass(frozen=True)
class AnimationAction:
    resource: str
    data: bytes  # the compiled .chor file


Action = Union[SoundAction, AnimationAction]


@dataclass(frozen=True)
class CronRule:
    name: str
    schedule: str
    actions: tuple[Action, ...]


@dataclass(frozen=True)
class EventConfig:
    timezone: ZoneInfo | None = None  # None: the clock of this machine
    login: tuple[Action, ...] = ()
    cron: tuple[CronRule, ...] = ()
    resources: Mapping[str, Action] = field(default_factory=dict)
    taichi: int = TAICHI_OFF  # sent to the bunny when it logs in
    click: tuple[Action, ...] = ()  # the button, pressed once
    doubleClick: tuple[Action, ...] = ()


def BuildProgram(actions: tuple[Action, ...]) -> str:
    """The commands pushed to the bunny for a list of actions, in order.

    The bunny downloads every named file before it starts the first one. MU starts a sound and goes on at
    once, so a following animation runs along with it. CH waits for the animation to end. MW waits for the
    sound to end; it is needed before another sound (which would cut the first off) and at the end.
    """
    lines = []
    playing = False
    for action in actions:
        if isinstance(action, SoundAction):
            if playing:
                lines.append("MW")
            lines.append(f"MU broadcast/{action.resource}")
            playing = not action.wait
            if action.wait:
                lines.append("MW")
        else:
            lines.append(f"CH broadcast/{action.resource}")
    if playing:
        lines.append("MW")
    return "".join(f"{line}\n" for line in lines)


class _UniqueKeyLoader(yaml.SafeLoader):
    """Plain YAML keeps only the last of two equal keys; that would silently drop settings."""


def _ConstructMapping(loader: _UniqueKeyLoader, node: yaml.MappingNode) -> dict:
    seen = set()
    for keyNode, _ in node.value:
        key = loader.construct_object(keyNode, deep=True)
        if key in seen:
            raise ValueError(f"line {keyNode.start_mark.line + 1}: key {key!r} appears twice")
        seen.add(key)
    return loader.construct_mapping(node, deep=True)


_UniqueKeyLoader.add_constructor(yaml.resolver.BaseResolver.DEFAULT_MAPPING_TAG, _ConstructMapping)


class _Parser:
    def __init__(self, folder: Path) -> None:
        self.folder = folder  # relative sound paths start here
        self.resources: dict[str, Action] = {}

    def Event(self, events: Mapping[str, Any], name: str, where: str) -> tuple[Action, ...]:
        """The actions of an event that has nothing but actions; none if it is not configured."""
        if events.get(name) is None:
            return ()
        section = CheckKeys(events[name], f"{where}.{name}", ("actions",), ("actions",))
        return self.Actions(section["actions"], f"{where}.{name}.actions")

    def Actions(self, value: Any, where: str) -> tuple[Action, ...]:
        if not isinstance(value, list) or not value:
            raise ValueError(f"{where}: expected a list of actions")
        return tuple(self.Action(item, f"{where}[{index}]") for index, item in enumerate(value))

    def Action(self, value: Any, where: str) -> Action:
        if not isinstance(value, dict) or len(value) != 1 or next(iter(value)) not in ("sound", "animation"):
            raise ValueError(f"{where}: each action is either 'sound: …' or 'animation: …'")
        (kind, params), = value.items()
        number = len(self.resources) + 1
        if kind == "sound":
            action: Action = self._Sound(params, number, f"{where}.sound")
        else:
            data = CompileAnimation(params, f"{where}.animation")
            if len(data) > RESOURCE_MAX_BYTES:
                raise ValueError(f"{where}.animation: too long for the bunny ({len(data)} bytes)")
            action = AnimationAction(f"{RESOURCE_DIR}/animation/{number}.chor", data)
        self.resources[action.resource] = action
        return action

    def _Sound(self, params: Any, number: int, where: str) -> SoundAction:
        if isinstance(params, str):
            params = {"file": params}
        params = CheckKeys(params, where, ("file", "wait"), ("file",))
        name, wait = params["file"], params.get("wait", False)
        if not isinstance(name, str) or not isinstance(wait, bool):
            raise ValueError(f"{where}: 'file' is a path and 'wait' is true or false")
        path = self.folder / name
        if not path.is_file() or not path.stat().st_size:
            raise ValueError(f"{where}: no sound file (or an empty one) at {path}")
        if path.stat().st_size > RESOURCE_MAX_BYTES:
            LOG.warning("Sound %s has %d bytes: the bunny cuts it off after about %d",
                        path, path.stat().st_size, RESOURCE_MAX_BYTES)
        # No extension needed (the audio chip looks at the bytes); the file name helps when reading logs.
        safeName = UNSAFE_NAME.sub("-", path.stem)[:32]
        return SoundAction(f"{RESOURCE_DIR}/sound/{number}-{safeName}", path, wait)

    def CronRules(self, value: Any, where: str) -> tuple[CronRule, ...]:
        if not isinstance(value, list):
            raise ValueError(f"{where}: expected a list of rules")
        rules = []
        for index, item in enumerate(value):
            place = f"{where}[{index}]"
            item = CheckKeys(item, place, ("name", "schedule", "actions"), ("schedule", "actions"))
            schedule = item["schedule"]
            if (not isinstance(schedule, str) or len(schedule.split()) != CRON_FIELDS
                    or not croniter.is_valid(schedule)):
                raise ValueError(f"{place}: {schedule!r} is not a cron expression with {CRON_FIELDS} fields "
                                 f"(minute hour day month weekday)")
            rules.append(CronRule(str(item.get("name", schedule)), schedule,
                                  self.Actions(item["actions"], f"{place}.actions")))
        return tuple(rules)


def _ParseTaichi(value: Any) -> int:
    if value is None or value is False:  # YAML reads an unquoted 'off' as false
        return TAICHI_OFF
    if not isinstance(value, str) or value not in TAICHI_FREQUENCIES:
        raise ValueError(f"taichi: expected one of {', '.join(TAICHI_FREQUENCIES)}, not {value!r}")
    return TAICHI_FREQUENCIES[value]


def ParseEventConfig(document: Any, folder: Path) -> EventConfig:
    """Check and compile the parsed YAML document. Raises ValueError."""
    top = CheckKeys(document or {}, "configuration", ("timezone", "taichi", "events"))
    timezone = None
    if top.get("timezone") is not None:
        try:
            timezone = ZoneInfo(str(top["timezone"]))
        except (ZoneInfoNotFoundError, ValueError):
            raise ValueError(f"timezone: unknown time zone {top['timezone']!r}") from None
    taichi = _ParseTaichi(top.get("taichi"))
    events = CheckKeys(top.get("events") or {}, "events", ("login", "cron", "click"))
    parser = _Parser(folder)
    login = parser.Event(events, "login", "events")
    cron = parser.CronRules(events.get("cron") or [], "events.cron")
    clicks = CheckKeys({} if events.get("click") is None else events["click"], "events.click", ("single", "double"))
    click, doubleClick = (parser.Event(clicks, kind, "events.click") for kind in ("single", "double"))
    return EventConfig(timezone, login, cron, parser.resources, taichi, click, doubleClick)


def LoadEventConfig(path: Path | None) -> EventConfig:
    """Read the configuration file; None means no events. Raises ValueError or OSError."""
    if path is None:
        return EventConfig()
    try:
        document = yaml.load(path.read_text(encoding="utf-8"), Loader=_UniqueKeyLoader)
        return ParseEventConfig(document, path.parent)
    except (yaml.YAMLError, ValueError) as error:
        raise ValueError(f"{path}: {error}") from None
