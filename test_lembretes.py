"""Tests for storage, schedule checker, and checklist lock logic."""

import datetime
import sys
import tempfile
import unittest
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent
LINUX_DIR = ROOT_DIR / "for-linux"
WINDOWS_DIR = ROOT_DIR / "for-windows"
for p in (str(ROOT_DIR), str(LINUX_DIR)):
    if p not in sys.path:
        sys.path.insert(0, p)

from lembretes import (  # noqa: E402
    LembretesWindow,
    build_schedule_selector,
    build_weekday_selector,
    extract_selected_days,
    extract_selected_schedules,
)
from scheduler_core import ScheduleChecker  # noqa: E402
from storage import (  # noqa: E402
    ALL_DAYS,
    MAX_TITLE_LENGTH,
    AppConfig,
    ScheduleSlot,
    Task,
    TaskStore,
    normalize_time,
    sanitize_title,
)


class TestStorage(unittest.TestCase):
    def test_task_applies_to_weekday(self) -> None:
        daily = Task(title="Beber água", days=list(ALL_DAYS))
        for day in range(7):
            self.assertTrue(daily.applies_to_weekday(day))

        mwf = Task(title="Academia", days=[0, 2, 4])
        self.assertTrue(mwf.applies_to_weekday(0))
        self.assertFalse(mwf.applies_to_weekday(1))
        self.assertTrue(mwf.applies_to_weekday(2))
        self.assertEqual(mwf.days_label(), "Seg, Qua, Sex")

    def test_days_label_presets(self) -> None:
        self.assertEqual(Task(title="A", days=list(ALL_DAYS)).days_label(), "Todos os dias")
        self.assertEqual(Task(title="B", days=[0, 1, 2, 3, 4]).days_label(), "Seg a Sex")
        self.assertEqual(Task(title="C", days=[5, 6]).days_label(), "Fins de semana")

    def test_store_roundtrip(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "tasks.json"
            store = TaskStore(path=path)
            self.assertEqual(store.load(), [])

            tasks = [
                Task(id="t1", title="Tomar café", days=list(ALL_DAYS)),
                Task(id="t2", title="Reunião", days=[0, 3]),
            ]
            store.save(tasks)
            loaded = store.load()
            self.assertEqual(len(loaded), 2)
            self.assertEqual(loaded[0].title, "Tomar café")
            self.assertEqual(loaded[1].days, [0, 3])

    def test_config_schedules_and_normalize(self) -> None:
        self.assertEqual(normalize_time("8:05"), "08:05")
        self.assertEqual(normalize_time("23:59"), "23:59")
        self.assertIsNone(normalize_time("25:00"))
        self.assertIsNone(normalize_time("abc"))

        with tempfile.TemporaryDirectory() as tmp:
            store = TaskStore(path=Path(tmp) / "tasks.json")
            cfg = AppConfig(
                tasks=[Task(title="Teste")],
                schedules=[
                    ScheduleSlot(time="14:00", days=[0, 2, 4]),
                    ScheduleSlot(time="09:00", days=list(ALL_DAYS)),
                ],
                open_on_boot=False,
            )
            store.save_config(cfg)
            loaded = store.load_config()
            self.assertEqual([s.time for s in loaded.schedules], ["09:00", "14:00"])
            self.assertEqual(loaded.schedules[1].days, [0, 2, 4])
            self.assertFalse(loaded.open_on_boot)

    def test_untrusted_json_graceful_fallback(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "tasks.json"
            store = TaskStore(path=path)

            path.write_text("{invalid json", encoding="utf-8")
            self.assertEqual(store.load_config().tasks, [])

            path.write_text('["not-a-dict"]', encoding="utf-8")
            self.assertEqual(store.load_config().tasks, [])

            path.write_text(
                '{"tasks": ["bad", {"title": "OK", "days": ["x", 99, 1]}]}',
                encoding="utf-8",
            )
            loaded = store.load_config()
            self.assertEqual(len(loaded.tasks), 1)
            self.assertEqual(loaded.tasks[0].days, [1])


class TestScheduleChecker(unittest.TestCase):
    def test_due_and_suspend_missed_slot(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            store = TaskStore(path=Path(tmp) / "tasks.json")
            # 2026-12-15 is Tuesday (weekday=1); 2026-12-16 is Wednesday (weekday=2)
            store.save_config(
                AppConfig(
                    schedules=[
                        ScheduleSlot(time="08:00"),
                        ScheduleSlot(time="09:00"),
                        ScheduleSlot(time="11:00", days=[2]),  # Wednesday only
                        ScheduleSlot(time="14:00"),
                    ]
                )
            )

            # Daemon starts at 08:30 on Tuesday: 08:00 was already past (skipped)
            started = datetime.datetime(2026, 12, 15, 8, 30)
            checker = ScheduleChecker(store, started_at=started)
            self.assertEqual(checker.check_due(started), [])

            # PC wakes from suspend at 11:15 on Tuesday:
            # 09:00 fires, 11:00 does NOT fire because it's Wednesday-only
            resumed = datetime.datetime(2026, 12, 15, 11, 15)
            self.assertEqual(checker.check_due(resumed), ["09:00"])
            self.assertEqual(checker.check_due(resumed), [])

            # Next day (Wednesday) at 11:00: 11:00 fires!
            wednesday = datetime.datetime(2026, 12, 16, 11, 0)
            self.assertEqual(checker.check_due(wednesday), ["08:00", "09:00", "11:00"])

    def test_snooze_triggers_once_and_clears(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            store = TaskStore(path=Path(tmp) / "tasks.json")
            target = datetime.datetime(2026, 12, 16, 19, 20)
            store.save_config(
                AppConfig(snooze_until=target.isoformat(timespec="seconds"))
            )

            checker = ScheduleChecker(
                store, started_at=datetime.datetime(2026, 12, 16, 19, 5)
            )
            self.assertEqual(
                checker.check_due(datetime.datetime(2026, 12, 16, 19, 19)), []
            )
            self.assertEqual(checker.check_due(target), ["snooze"])
            self.assertIsNone(store.load_config().snooze_until)
            self.assertEqual(checker.check_due(target), [])


class TestLembretesWindow(unittest.TestCase):
    def test_sanitize_title_bounds_and_control_chars(self) -> None:
        self.assertEqual(sanitize_title("  abc\n\tdef  "), "abc def")
        self.assertEqual(len(sanitize_title("x" * 300)), MAX_TITLE_LENGTH)

    def test_window_lock_and_snooze_flow(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            store = TaskStore(path=Path(tmp) / "tasks.json")
            task = Task(title="Revisar e-mails")
            store.save_config(AppConfig(tasks=[task]))

            win = LembretesWindow(store=store)
            self.assertTrue(win.is_locked())

            win.checked_ids.add(task.id)
            self.assertFalse(win.is_locked())

            win.checked_ids.clear()
            win._on_snooze_clicked(None, 30)
            self.assertIsNotNone(store.load_config().snooze_until)

    def test_per_reminder_schedule_slot_filtering_and_snooze_slot(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            store = TaskStore(path=Path(tmp) / "tasks.json")
            t_all = Task(title="Sempre", schedule_times=[])
            t_morning = Task(title="Manhã", schedule_times=["09:00"])
            t_afternoon = Task(title="Tarde", schedule_times=["14:00"])
            store.save_config(
                AppConfig(
                    tasks=[t_all, t_morning, t_afternoon],
                    schedules=[
                        ScheduleSlot(time="09:00"),
                        ScheduleSlot(time="14:00"),
                    ],
                )
            )

            win_manual = LembretesWindow(store=store)
            self.assertEqual(len(win_manual.today_tasks()), 3)

            win_09 = LembretesWindow(store=store, active_slot="09:00")
            self.assertEqual(
                [t.title for t in win_09.today_tasks()], ["Sempre", "Manhã"]
            )
            self.assertEqual(t_morning.schedules_label(), "09:00")
            self.assertEqual(t_all.schedules_label(), "Todos os horários")

            win_09._on_snooze_clicked(None, 15)
            loaded = store.load_config()
            self.assertEqual(loaded.snooze_slot, "09:00")

            snooze_dt = datetime.datetime.fromisoformat(loaded.snooze_until)
            checker = ScheduleChecker(store, started_at=snooze_dt)
            due = checker.check_due(snooze_dt)
            self.assertEqual(due, ["snooze"])
            self.assertEqual(checker.last_snooze_slot, "09:00")

    def test_collapsible_sections_toggle(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            store = TaskStore(path=Path(tmp) / "tasks.json")
            store.save_config(AppConfig(tasks=[Task(title="Exemplo")]))
            win = LembretesWindow(store=store)

            self.assertFalse(win.add_revealer.get_reveal_child())
            self.assertEqual(win.add_toggle_btn.get_label(), "Expandir ▼")
            win.add_toggle_btn.clicked()
            self.assertTrue(win.add_revealer.get_reveal_child())
            self.assertEqual(win.add_toggle_btn.get_label(), "Recolher ▲")
            win.add_toggle_btn.clicked()
            self.assertFalse(win.add_revealer.get_reveal_child())

            self.assertFalse(win.sched_revealer.get_reveal_child())
            win.sched_toggle_btn.clicked()
            self.assertTrue(win.sched_revealer.get_reveal_child())

    def test_selector_helpers(self) -> None:
        _row, day_btns = build_weekday_selector([0, 2, 4])
        self.assertEqual(extract_selected_days(day_btns), [0, 2, 4])
        for btn in day_btns:
            btn.set_active(False)
        self.assertEqual(extract_selected_days(day_btns), list(ALL_DAYS))

        _srow, sched_btns = build_schedule_selector(["09:00", "14:00"], ["09:00"])
        self.assertEqual(extract_selected_schedules(sched_btns), ["09:00"])
        sched_btns["14:00"].set_active(True)
        # All selected normalizes to [] ("Todos os horários")
        self.assertEqual(extract_selected_schedules(sched_btns), [])

    def test_windows_scheduler_module_loads(self) -> None:
        import importlib.util

        spec = importlib.util.spec_from_file_location(
            "win_scheduler", WINDOWS_DIR / "scheduler.py"
        )
        assert spec is not None and spec.loader is not None
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)

        with tempfile.TemporaryDirectory() as tmp:
            store = TaskStore(path=Path(tmp) / "tasks.json")
            daemon = mod.WindowsSchedulerDaemon(store=store, poll_seconds=15)
            self.assertTrue(daemon.app_script.name == "lembretes.py")
            self.assertEqual(daemon.app_script.parent.name, "for-windows")
            cmd = daemon._build_launch_command(["09:00"])
            self.assertEqual(cmd[-2:], ["--slot", "09:00"])


if __name__ == "__main__":
    unittest.main()
