"""Runs the 'cron' events at their times."""

from __future__ import annotations

import asyncio
import logging
from datetime import datetime, timedelta
from typing import Awaitable, Callable

from croniter import croniter

from hutch.events import CronRule, EventConfig

LOG = logging.getLogger("hutch.cron")
# Sleep in short steps and compare with the wall clock: it can jump (NTP, a laptop waking up).
MAX_SLEEP_SECONDS = 20.0
MIN_SLEEP_SECONDS = 0.05
# A run that is later than this is dropped rather than made up: a chime at the wrong time is no use.
LATE_LIMIT = timedelta(seconds=90)


class CronScheduler:
    def __init__(self, config: EventConfig, fire: Callable[[CronRule], Awaitable[None]],
                 clock: Callable[[], datetime] | None = None) -> None:
        self._rules = config.cron
        self._fire = fire
        # With no configured time zone, datetime.now(None) is the local time of this machine.
        self._clock = clock or (lambda: datetime.now(config.timezone))
        now = self._clock()
        self.nextRuns = [self._NextRun(rule, now) for rule in self._rules]
        for rule, nextRun in zip(self._rules, self.nextRuns):
            LOG.info("Cron rule '%s' (%s): next run %s", rule.name, rule.schedule, nextRun.isoformat(" "))

    @staticmethod
    def _NextRun(rule: CronRule, after: datetime) -> datetime:
        return croniter(rule.schedule, after).get_next(datetime)

    async def Tick(self) -> float:
        """Run what is due and return how many seconds to sleep before looking again."""
        now = self._clock()
        for index, rule in enumerate(self._rules):
            due = self.nextRuns[index]
            # timestamp(): differences stay correct across summer time changes
            lateness = now.timestamp() - due.timestamp()
            if lateness < 0:
                continue
            self.nextRuns[index] = self._NextRun(rule, now)
            if lateness > LATE_LIMIT.total_seconds():
                LOG.warning("Skipping cron rule '%s' due at %s: it is too late now", rule.name, due.isoformat(" "))
                continue
            LOG.info("Cron rule '%s' is due", rule.name)
            try:
                await self._fire(rule)
            except Exception:  # one failing rule must not stop the others for good
                LOG.exception("Cron rule '%s' failed", rule.name)
        waits = [nextRun.timestamp() - self._clock().timestamp() for nextRun in self.nextRuns]
        return max(MIN_SLEEP_SECONDS, min([MAX_SLEEP_SECONDS, *waits]))

    async def Run(self) -> None:
        """Until cancelled. Returns at once when there are no rules."""
        while self._rules:
            await asyncio.sleep(await self.Tick())
