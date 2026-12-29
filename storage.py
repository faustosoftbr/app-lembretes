"""Persistence layer for daily reminder tasks."""

from __future__ import annotations

import datetime
import json
import os
import re
import uuid
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import List

MAX_TITLE_LENGTH = 200

ALL_DAYS = [0, 1, 2, 3, 4, 5, 6]
DAY_NAMES_SHORT = ["Seg", "Ter", "Qua", "Qui", "Sex", "Sáb", "Dom"]
DAY_NAMES_FULL = [
    "Segunda-feira",
    "Terça-feira",
    "Quarta-feira",
    "Quinta-feira",
    "Sexta-feira",
    "Sábado",
    "Domingo",
]
MONTH_NAMES = [
    "Janeiro",
    "Fevereiro",
    "Março",
    "Abril",
    "Maio",
    "Junho",
    "Julho",
    "Agosto",
    "Setembro",
    "Outubro",
    "Novembro",
    "Dezembro",
]


def sanitize_title(value: object) -> str:
    """Strip control characters and enforce maximum title length."""
    cleaned = re.sub(r"[\x00-\x1f\x7f]+", " ", str(value)).strip()
    return cleaned[:MAX_TITLE_LENGTH]


def normalize_days(raw_days: object) -> List[int]:
    """Normalize an iterable of weekday ints (0=Mon..6=Sun), defaulting to all days."""
    if not isinstance(raw_days, (list, tuple, set)):
        return list(ALL_DAYS)
    days: set[int] = set()
    for item in raw_days:
        try:
            day = int(item)
        except (ValueError, TypeError):
            continue
        if 0 <= day <= 6:
            days.add(day)
    return sorted(days) or list(ALL_DAYS)


def format_days_label(days: List[int]) -> str:
    """Return a human-readable Portuguese label for active weekdays."""
    if not days or set(days) == set(ALL_DAYS):
        return "Todos os dias"
    ordered = sorted(set(d for d in days if 0 <= d <= 6))
    if ordered == [0, 1, 2, 3, 4]:
        return "Seg a Sex"
    if ordered == [5, 6]:
        return "Fins de semana"
    return ", ".join(DAY_NAMES_SHORT[d] for d in ordered)


def normalize_schedule_times(raw_times: object) -> List[str]:
    """Normalize an iterable of HH:MM strings, returning sorted unique values."""
    if not isinstance(raw_times, (list, tuple, set)):
        return []
    times: set[str] = set()
    for item in raw_times:
        if isinstance(item, str):
            norm = normalize_time(item)
            if norm is not None:
                times.add(norm)
    return sorted(times)


@dataclass
class Task:
    """Represents a recurring daily or weekday-specific reminder."""

    title: str
    days: List[int] = field(default_factory=lambda: list(ALL_DAYS))
    id: str = field(default_factory=lambda: uuid.uuid4().hex[:12])
    schedule_times: List[str] = field(default_factory=list)

    def applies_to_weekday(self, weekday: int) -> bool:
        """Return True if this task should appear on the given weekday (0=Mon..6=Sun)."""
        return not self.days or weekday in self.days

    def applies_to_slot(self, slot_time: str | None) -> bool:
        """Return True if this task should appear for the given scheduled HH:MM slot."""
        if slot_time is None or not self.schedule_times:
            return True
        return slot_time in self.schedule_times

    def days_label(self) -> str:
        """Return a human-readable Portuguese label for active weekdays."""
        return format_days_label(self.days)

    def schedules_label(self) -> str:
        """Return a human-readable Portuguese label for active display times."""
        if not self.schedule_times:
            return "Todos os horários"
        return ", ".join(sorted(self.schedule_times))


@dataclass
class ScheduleSlot:
    """Represents a scheduled HH:MM opening time for specific weekdays."""

    time: str
    days: List[int] = field(default_factory=lambda: list(ALL_DAYS))

    def applies_to_weekday(self, weekday: int) -> bool:
        """Return True if this schedule applies on the given weekday (0=Mon..6=Sun)."""
        return not self.days or weekday in self.days

    def days_label(self) -> str:
        """Return a human-readable Portuguese label for active weekdays."""
        return format_days_label(self.days)


def normalize_time(value: str) -> str | None:
    """Validate and normalize an HH:MM string, or return None if invalid."""
    match = re.fullmatch(r"\s*(\d{1,2}):(\d{2})\s*", value)
    if not match:
        return None
    hour, minute = int(match.group(1)), int(match.group(2))
    if 0 <= hour <= 23 and 0 <= minute <= 59:
        return f"{hour:02d}:{minute:02d}"
    return None


@dataclass
class AppConfig:
    """Full persisted application configuration."""

    tasks: List[Task] = field(default_factory=list)
    schedules: List[ScheduleSlot] = field(default_factory=list)
    open_on_boot: bool = False
    snooze_until: str | None = None
    snooze_slot: str | None = None


def _parse_snooze_until(value: object) -> str | None:
    """Validate an ISO-8601 snooze timestamp string or return None."""
    if not isinstance(value, str) or not value.strip():
        return None
    try:
        datetime.datetime.fromisoformat(value.strip())
    except ValueError:
        return None
    return value.strip()


def format_pt_date(today: datetime.date) -> str:
    """Format date as 'Segunda-feira, 15 de Dezembro'."""
    weekday = DAY_NAMES_FULL[today.weekday()]
    month = MONTH_NAMES[today.month - 1]
    return f"{weekday}, {today.day} de {month}"


def default_data_path() -> Path:
    """Return the platform-appropriate config path for storing tasks."""
    if os.name == "nt":
        appdata = os.environ.get("APPDATA")
        base = Path(appdata) if appdata else Path.home() / "AppData" / "Roaming"
        return base / "app-lembretes" / "tasks.json"
    config_home = os.environ.get("XDG_CONFIG_HOME")
    base = Path(config_home) if config_home else Path.home() / ".config"
    return base / "app-lembretes" / "tasks.json"


def _parse_schedule_entry(entry: object) -> ScheduleSlot | None:
    """Parse either a legacy 'HH:MM' string or a {'time', 'days'} dict."""
    if isinstance(entry, str):
        norm = normalize_time(entry)
        return ScheduleSlot(time=norm) if norm else None
    if isinstance(entry, dict):
        norm = normalize_time(str(entry.get("time", "")))
        if not norm:
            return None
        days = normalize_days(entry.get("days", ALL_DAYS))
        return ScheduleSlot(time=norm, days=days)
    if isinstance(entry, ScheduleSlot):
        norm = normalize_time(entry.time)
        return ScheduleSlot(time=norm, days=normalize_days(entry.days)) if norm else None
    return None


def _dedupe_schedules(entries: List[ScheduleSlot]) -> List[ScheduleSlot]:
    by_time: dict[str, ScheduleSlot] = {}
    for item in entries:
        slot = _parse_schedule_entry(item)
        if slot is not None:
            by_time[slot.time] = slot
    return [by_time[t] for t in sorted(by_time)]


class TaskStore:
    """Loads and saves reminder tasks and schedule config to a JSON file."""

    def __init__(self, path: Path | None = None) -> None:
        self.path = path or default_data_path()

    def load_config(self) -> AppConfig:
        """Load tasks, scheduled times, and boot preference from disk."""
        if not self.path.exists():
            return AppConfig()
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError):
            return AppConfig()
        if not isinstance(raw, dict):
            return AppConfig()

        tasks: List[Task] = []
        for item in raw.get("tasks", []):
            if not isinstance(item, dict):
                continue
            title = sanitize_title(item.get("title", ""))
            if not title:
                continue
            days = normalize_days(item.get("days", ALL_DAYS))
            schedule_times = normalize_schedule_times(
                item.get("schedule_times", [])
            )
            task_id = str(item.get("id") or uuid.uuid4().hex[:12])
            tasks.append(
                Task(
                    id=task_id,
                    title=title,
                    days=days,
                    schedule_times=schedule_times,
                )
            )

        raw_schedules = [
            slot
            for entry in raw.get("schedules", [])
            if (slot := _parse_schedule_entry(entry)) is not None
        ]
        schedules = _dedupe_schedules(raw_schedules)
        open_on_boot = bool(raw.get("open_on_boot", False))
        snooze_until = _parse_snooze_until(raw.get("snooze_until"))
        raw_snooze_slot = raw.get("snooze_slot")
        snooze_slot = (
            normalize_time(raw_snooze_slot)
            if isinstance(raw_snooze_slot, str)
            else None
        )
        return AppConfig(
            tasks=tasks,
            schedules=schedules,
            open_on_boot=open_on_boot,
            snooze_until=snooze_until,
            snooze_slot=snooze_slot,
        )

    def save_config(self, config: AppConfig) -> None:
        """Persist full application config atomically to disk."""
        self.path.parent.mkdir(parents=True, exist_ok=True)
        schedules = _dedupe_schedules(config.schedules)
        snooze_slot = (
            normalize_time(config.snooze_slot)
            if isinstance(config.snooze_slot, str)
            else None
        )
        payload = {
            "tasks": [asdict(t) for t in config.tasks],
            "schedules": [asdict(s) for s in schedules],
            "open_on_boot": bool(config.open_on_boot),
            "snooze_until": _parse_snooze_until(config.snooze_until),
            "snooze_slot": snooze_slot,
        }
        tmp_path = self.path.with_suffix(".tmp")
        try:
            tmp_path.write_text(
                json.dumps(payload, ensure_ascii=False, indent=2),
                encoding="utf-8",
            )
            tmp_path.replace(self.path)
        finally:
            if tmp_path.exists():
                tmp_path.unlink(missing_ok=True)

    def load(self) -> List[Task]:
        """Load only tasks from disk."""
        return self.load_config().tasks

    def save(self, tasks: List[Task]) -> None:
        """Persist tasks while preserving existing schedule config."""
        config = self.load_config()
        config.tasks = tasks
        self.save_config(config)
