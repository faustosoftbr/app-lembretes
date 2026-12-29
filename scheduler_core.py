"""Shared scheduling logic and structured logging for Linux and Windows daemons."""

from __future__ import annotations

import datetime
import json
from typing import List, Set

from storage import TaskStore


def log_event(event: str, **fields: object) -> None:
    """Emit a structured JSON log line to stdout."""
    payload = {
        "ts": datetime.datetime.now().isoformat(timespec="seconds"),
        "event": event,
        **fields,
    }
    print(json.dumps(payload, ensure_ascii=False), flush=True)


class ScheduleChecker:
    """Tracks which scheduled HH:MM slots are due or were missed during suspend."""

    def __init__(
        self,
        store: TaskStore,
        started_at: datetime.datetime | None = None,
    ) -> None:
        self.store = store
        self.started_at = started_at or datetime.datetime.now()
        self.handled_slots: Set[str] = set()
        self.last_snooze_slot: str | None = None
        self._mark_past_startup_slots()

    def _slot_key(self, date: datetime.date, hhmm: str) -> str:
        return f"{date.isoformat()} {hhmm}"

    def _parse_slot_dt(
        self, date: datetime.date, hhmm: str
    ) -> datetime.datetime:
        hour_str, min_str = hhmm.split(":", 1)
        return datetime.datetime(
            date.year, date.month, date.day, int(hour_str), int(min_str)
        )

    def _mark_past_startup_slots(self) -> None:
        config = self.store.load_config()
        today = self.started_at.date()
        weekday = today.weekday()
        for slot in config.schedules:
            if not slot.applies_to_weekday(weekday):
                continue
            slot_dt = self._parse_slot_dt(today, slot.time)
            if slot_dt < self.started_at:
                self.handled_slots.add(self._slot_key(today, slot.time))

    def check_due(self, now: datetime.datetime | None = None) -> List[str]:
        """Return scheduled HH:MM slots (or 'snooze') due at `now` and mark handled."""
        current = now or datetime.datetime.now()
        today = current.date()
        weekday = today.weekday()
        config = self.store.load_config()

        due: List[str] = []
        self.last_snooze_slot = None
        if config.snooze_until:
            try:
                snooze_dt = datetime.datetime.fromisoformat(config.snooze_until)
            except ValueError:
                snooze_dt = None
            if snooze_dt is not None and current >= snooze_dt:
                self.last_snooze_slot = config.snooze_slot
                config.snooze_until = None
                config.snooze_slot = None
                self.store.save_config(config)
                due.append("snooze")

        for slot in config.schedules:
            if not slot.applies_to_weekday(weekday):
                continue
            key = self._slot_key(today, slot.time)
            if key in self.handled_slots:
                continue
            slot_dt = self._parse_slot_dt(today, slot.time)
            if current >= slot_dt:
                self.handled_slots.add(key)
                due.append(slot.time)
        return due
