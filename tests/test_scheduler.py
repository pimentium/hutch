"""Tests for the cron scheduler, with a clock moved by hand."""

import asyncio
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

from hutch.events import CronRule, EventConfig, LoadEventConfig
from hutch.scheduler import CronScheduler, MAX_SLEEP_SECONDS

ZURICH = ZoneInfo("Europe/Zurich")
PROJECT_DIR = Path(__file__).resolve().parent.parent


class Clock:
    def __init__(self, start):
        self.now = start

    def __call__(self):
        return self.now

    def Advance(self, **amount):
        zone = self.now.tzinfo
        self.now = (self.now.astimezone(timezone.utc) + timedelta(**amount)).astimezone(zone)


def _Scheduler(start, *schedules, fire=None, config=None):
    config = config or EventConfig(cron=tuple(CronRule(text, text, ()) for text in schedules))
    clock = Clock(start)
    fired = []

    async def Fire(rule):
        fired.append((rule.name, clock.now))

    return CronScheduler(config, fire or Fire, clock), clock, fired


async def TestFiresOnceAtTheTime():
    scheduler, clock, fired = _Scheduler(datetime(2026, 12, 4, 8, 59, 50, tzinfo=ZURICH), "0 9 * * *")
    assert 9 < await scheduler.Tick() <= 10 and not fired
    clock.Advance(seconds=10)
    assert await scheduler.Tick() == MAX_SLEEP_SECONDS
    await scheduler.Tick()
    assert len(fired) == 1
    assert scheduler.nextRuns[0] == datetime(2026, 12, 5, 9, 0, tzinfo=ZURICH)


async def TestMissedRunIsSkippedNotMadeUp(caplog):
    scheduler, clock, fired = _Scheduler(datetime(2026, 12, 4, 8, 0, tzinfo=ZURICH), "0 * * * *")
    clock.Advance(hours=5, minutes=30)
    await scheduler.Tick()
    assert not fired and "too late" in caplog.text
    clock.Advance(minutes=30)
    await scheduler.Tick()
    assert len(fired) == 1


async def TestFailingRuleDoesNotStopTheOthers(caplog):
    calls = []

    async def Fire(rule):
        calls.append(rule.name)
        raise RuntimeError("boom")

    scheduler, clock, _ = _Scheduler(datetime(2026, 12, 4, 8, 59, tzinfo=ZURICH), "0 9 * * *", "0 * * * *", fire=Fire)
    clock.Advance(minutes=1)
    await scheduler.Tick()
    assert calls == ["0 9 * * *", "0 * * * *"] and "failed" in caplog.text


async def _Fired(start, hours):
    """(rule name, time) of everything the committed configuration runs in that span."""
    config = LoadEventConfig(PROJECT_DIR / "hutch.yaml")
    scheduler, clock, fired = _Scheduler(start, config=config)
    for _ in range(hours * 60):
        clock.Advance(minutes=1)
        await scheduler.Tick()
    return fired


DAY = [("morning tai chi", 9), *(("hourly chime", hour) for hour in range(10, 24)), ("good night", 0)]


async def TestRepositoryDay():
    fired = await _Fired(datetime(2026, 12, 4, 8, 0, tzinfo=ZURICH), 24)
    assert [(name, when.hour) for name, when in fired] == DAY
    assert all(when.minute == 0 for _, when in fired)


async def TestLocalTimeIsKeptAcrossSummerTimeChanges():
    for start in (datetime(2027, 3, 27, 23, 30, tzinfo=ZURICH), datetime(2027, 10, 30, 23, 30, tzinfo=ZURICH)):
        fired = await _Fired(start, 26)
        assert [(name, when.hour) for name, when in fired][:17] == [("good night", 0), *DAY]


async def TestRunWithoutRulesReturns():
    await asyncio.wait_for(CronScheduler(EventConfig(), None).Run(), 1)


async def TestMachineClockWhenNoTimeZoneIsSet():
    scheduler = CronScheduler(EventConfig(cron=(CronRule("x", "* * * * *", ()),)), None)
    assert scheduler.nextRuns[0].tzinfo is None and scheduler.nextRuns[0] > datetime.now()
