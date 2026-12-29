#!/usr/bin/env python3
"""Windows background scheduler for Lembretes (handles sleep/wake and scheduled slots)."""

from __future__ import annotations

import os
import signal
import subprocess
import sys
import time
from pathlib import Path
from typing import List

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from scheduler_core import ScheduleChecker, log_event  # noqa: E402
from storage import TaskStore  # noqa: E402

CREATE_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)


def resolve_pythonw_executable() -> str:
    """Prefer pythonw.exe on Windows to avoid flashing a console window."""
    if os.name != "nt":
        return sys.executable
    exe = Path(sys.executable)
    pythonw = exe.with_name("pythonw.exe")
    return str(pythonw) if pythonw.exists() else str(exe)


class WindowsSchedulerDaemon:
    """Wall-clock polling daemon that catches scheduled slots and sleep/wake."""

    def __init__(self, store: TaskStore, poll_seconds: int = 15) -> None:
        self.checker = ScheduleChecker(store)
        self.poll_seconds = poll_seconds
        if getattr(sys, "frozen", False):
            self.app_script = Path(sys.executable).resolve().with_name("AppLembretes.exe")
        else:
            self.app_script = Path(__file__).resolve().with_name("lembretes.py")
        self._running = True
        self._last_monotonic = time.monotonic()

    def stop(self, *_args: object) -> None:
        if self._running:
            log_event("scheduler_stopped")
            self._running = False

    def _build_launch_command(self, due_slots: List[str]) -> List[str]:
        if getattr(sys, "frozen", False):
            cmd = [str(self.app_script)]
        else:
            cmd = [resolve_pythonw_executable(), str(self.app_script)]
        non_snooze = [s for s in due_slots if s != "snooze"]
        active_slot = (
            non_snooze[-1]
            if non_snooze
            else self.checker.last_snooze_slot
        )
        if active_slot:
            cmd.extend(["--slot", active_slot])
        return cmd

    def _launch_app(self, due_slots: List[str]) -> None:
        log_event("schedule_triggered", slots=due_slots)
        cmd = self._build_launch_command(due_slots)

        kwargs: dict[str, object] = {}
        if os.name == "nt":
            kwargs["creationflags"] = CREATE_NO_WINDOW
        else:
            kwargs["start_new_session"] = True
        subprocess.Popen(cmd, **kwargs)  # type: ignore[arg-type]

    def step(self) -> None:
        """Run one poll iteration, detecting sleep/resume wall-clock jumps."""
        now_mono = time.monotonic()
        if now_mono - self._last_monotonic > max(60, self.poll_seconds * 3):
            log_event("system_resumed")
        self._last_monotonic = now_mono

        due = self.checker.check_due()
        if due:
            self._launch_app(due)

    def run(self) -> None:
        log_event("scheduler_started")
        signal.signal(signal.SIGTERM, self.stop)
        signal.signal(signal.SIGINT, self.stop)
        while self._running:
            self.step()
            for _ in range(self.poll_seconds):
                if not self._running:
                    break
                time.sleep(1)


def main() -> int:
    daemon = WindowsSchedulerDaemon(TaskStore())
    daemon.run()
    return 0


if __name__ == "__main__":
    sys.exit(main())
