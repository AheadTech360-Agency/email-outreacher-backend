"""The test clock (research R6): the time a scheduler, inbox-reader or warmer pass is told it is.

It starts at real time and only moves forward. Database-stamped times (step runs, created_at) use the database's real
clock, so a test time earlier than real time would put them "in the future"; refusing to go backwards prevents that.
The last time used is kept in e2e/.state/clock.json so separate `harness tick` runs share one timeline.
"""

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

from harness.settings import STATE

CLOCK_FILE = STATE / "clock.json"


class ClockWentBackwards(Exception):
    pass


class TestClock:
    __test__ = False  # not a pytest test class

    def __init__(self, path: Path | None = CLOCK_FILE) -> None:
        self.path = path
        saved = self._saved()
        real = datetime.now(UTC)
        self._now = max(saved, real) if saved else real

    def _saved(self) -> datetime | None:
        if self.path is None or not self.path.exists():
            return None
        return datetime.fromisoformat(json.loads(self.path.read_text(encoding="utf-8"))["now"])

    def _save(self) -> None:
        if self.path is not None:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            self.path.write_text(json.dumps({"now": self._now.isoformat()}), encoding="utf-8")

    @property
    def now(self) -> datetime:
        return self._now

    def set(self, when: datetime) -> datetime:
        if when.tzinfo is None:
            raise ValueError("The test clock needs a timezone-aware time.")
        if when < self._now:
            raise ClockWentBackwards(f"{when.isoformat()} is before the clock's {self._now.isoformat()}; it only moves forward.")
        self._now = when.astimezone(UTC)
        self._save()
        return self._now

    def advance(self, days: float = 0, hours: float = 0, minutes: float = 0) -> datetime:
        return self.set(self._now + timedelta(days=days, hours=hours, minutes=minutes))

    def catch_up(self) -> datetime:
        """Move to real time if real time has passed the clock (start of a test)."""
        return self.set(max(self._now, datetime.now(UTC)))

    def reset(self) -> None:
        """Forget the saved timeline (`reset`): the next clock starts at real time."""
        if self.path is not None and self.path.exists():
            self.path.unlink()
        self._now = datetime.now(UTC)


def parse_advance(text: str) -> timedelta:
    """'2d3h30m' -> timedelta. Units: d, h, m."""
    import re

    parts = re.fullmatch(r"(?:(\d+)d)?(?:(\d+)h)?(?:(\d+)m)?", text.strip())
    if not text.strip() or parts is None:
        raise ValueError(f"Can't read {text!r}; use something like 2d, 3h, 2d3h or 90m.")
    d, h, m = (int(x or 0) for x in parts.groups())
    return timedelta(days=d, hours=h, minutes=m)
