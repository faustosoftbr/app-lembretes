#!/usr/bin/env python3
"""Background scheduler that opens Lembretes at configured times and after suspend."""

from __future__ import annotations

import datetime
import json
import signal
import subprocess
import sys
from pathlib import Path
from typing import List, Set

from gi.repository import Gio, GLib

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
        self.last_snooze_slot: str | None = None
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


class SchedulerDaemon:
    """GLib daemon polling wall clock and listening for suspend/resume events."""

    def __init__(self, store: TaskStore) -> None:
        self.checker = ScheduleChecker(store)
        self.app_script = Path(__file__).resolve().with_name("lembretes.py")
        self.loop = GLib.MainLoop()
        self._subscribe_sleep_signal()

    def _subscribe_sleep_signal(self) -> None:
        try:
            bus = Gio.bus_get_sync(Gio.BusType.SYSTEM, None)
            bus.signal_subscribe(
                "org.freedesktop.login1",
                "org.freedesktop.login1.Manager",
                "PrepareForSleep",
                "/org/freedesktop/login1",
                None,
                Gio.DBusSignalFlags.NONE,
                self._on_prepare_for_sleep,
                None,
            )
        except Exception as exc:
            # Periodic timer still catches missed schedules on resume.
            log_event("dbus_subscribe_failed", error=str(exc))

    def _on_prepare_for_sleep(
        self,
        _connection: Gio.DBusConnection,
        _sender: str,
        _object_path: str,
        _interface: str,
        _signal: str,
        parameters: GLib.Variant,
        _user_data: object,
    ) -> None:
        sleeping = bool(parameters.unpack()[0])
        if not sleeping:
            # Resumed from suspend: give the desktop 2s to settle, then check.
            log_event("system_resumed")
            GLib.timeout_add_seconds(2, self._check_once)

    def _check_once(self) -> bool:
        due = self.checker.check_due()
        if due:
            self._launch_app(due)
        return False

    def _on_poll(self) -> bool:
        due = self.checker.check_due()
        if due:
            self._launch_app(due)
        return True

    def _launch_app(self, due_slots: List[str]) -> None:
        log_event("schedule_triggered", slots=due_slots)
        cmd = [sys.executable, str(self.app_script)]
        non_snooze = [s for s in due_slots if s != "snooze"]
        active_slot = (
            non_snooze[-1]
            if non_snooze
            else self.checker.last_snooze_slot
        )
        if active_slot:
            cmd.extend(["--slot", active_slot])
        subprocess.Popen(cmd, start_new_session=True)

    def _on_shutdown_signal(self) -> bool:
        log_event("scheduler_stopped")
        self.loop.quit()
        return GLib.SOURCE_REMOVE

    def run(self) -> None:
        log_event("scheduler_started")
        GLib.unix_signal_add(
            GLib.PRIORITY_DEFAULT, signal.SIGTERM, self._on_shutdown_signal
        )
        GLib.unix_signal_add(
            GLib.PRIORITY_DEFAULT, signal.SIGINT, self._on_shutdown_signal
        )
        GLib.timeout_add_seconds(15, self._on_poll)
        self.loop.run()


def main() -> int:
    daemon = SchedulerDaemon(TaskStore())
    daemon.run()
    return 0


if __name__ == "__main__":
    sys.exit(main())
