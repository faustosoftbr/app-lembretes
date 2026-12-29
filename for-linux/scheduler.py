#!/usr/bin/env python3
"""Linux/XFCE background scheduler using GLib and systemd-logind D-Bus."""

from __future__ import annotations

import subprocess
import sys
import signal
from pathlib import Path
from typing import List

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from gi.repository import Gio, GLib  # noqa: E402

from scheduler_core import ScheduleChecker, log_event  # noqa: E402
from storage import TaskStore  # noqa: E402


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
