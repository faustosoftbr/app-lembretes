#!/usr/bin/env python3
"""Aplicativo de Lembretes Diários com Checklist obrigatória (GTK 3)."""

from __future__ import annotations

import argparse
import datetime
import html
import sys
from typing import List, Set

import gi

gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
from gi.repository import Gdk, Gio, GLib, Gtk, Pango  # noqa: E402

from storage import (  # noqa: E402
    ALL_DAYS,
    DAY_NAMES_FULL,
    DAY_NAMES_SHORT,
    MONTH_NAMES,
    AppConfig,
    ScheduleSlot,
    Task,
    TaskStore,
    normalize_time,
    sanitize_title,
)

__version__ = "1.0.1"

APP_CSS = """
window {
    background-color: #f4f6f9;
}

.header-title {
    font-size: 18px;
    font-weight: 700;
    color: #1e293b;
}

.date-subtitle {
    font-size: 13px;
    color: #64748b;
}

.card {
    background-color: #ffffff;
    border-radius: 10px;
    border: 1px solid #e2e8f0;
    padding: 12px;
}

.task-row {
    background-color: #ffffff;
    border-radius: 8px;
    border: 1px solid #e2e8f0;
    padding: 10px 14px;
    margin-bottom: 6px;
}

.task-row:hover {
    background-color: #f8fafc;
    border-color: #cbd5e1;
}

.task-row-done {
    background-color: #f0fdf4;
    border-color: #bbf7d0;
}

.task-title {
    font-size: 15px;
    color: #0f172a;
}

.task-title-done {
    font-size: 15px;
    color: #64748b;
}

.badge {
    font-size: 11px;
    font-weight: 600;
    color: #475569;
    background-color: #e2e8f0;
    border-radius: 6px;
    padding: 2px 8px;
}

.lock-banner {
    background-color: #fff7ed;
    border: 1px solid #fed7aa;
    border-radius: 8px;
    padding: 10px 14px;
    color: #9a3412;
    font-weight: 600;
    font-size: 13px;
}

.lock-banner-alert {
    background-color: #fef2f2;
    border: 1px solid #fecaca;
    color: #b91c1c;
}

.done-banner {
    background-color: #f0fdf4;
    border: 1px solid #86efac;
    border-radius: 8px;
    padding: 10px 14px;
    color: #166534;
    font-weight: 600;
    font-size: 13px;
}

.day-pill {
    padding: 4px 8px;
    font-size: 12px;
    font-weight: 600;
    min-width: 36px;
    border-radius: 6px;
    background-image: none;
    background-color: #dc2626;
    color: #ffffff;
    border: 1px solid #b91c1c;
}

.day-pill:hover {
    background-color: #b91c1c;
}

.day-pill:checked {
    background-image: none;
    background-color: #16a34a;
    color: #ffffff;
    border: 1px solid #15803d;
}

.day-pill:checked:hover {
    background-color: #15803d;
}

.btn-finish {
    background-color: #16a34a;
    color: #ffffff;
    font-weight: 700;
    padding: 8px 18px;
    border-radius: 8px;
}

.btn-finish:hover {
    background-color: #15803d;
}
"""


def format_pt_date(today: datetime.date) -> str:
    """Format date as 'Segunda-feira, 15 de Dezembro'."""
    weekday = DAY_NAMES_FULL[today.weekday()]
    month = MONTH_NAMES[today.month - 1]
    return f"{weekday}, {today.day} de {month}"


def build_schedule_selector(
    available_schedules: List[str],
    selected_schedules: List[str] | None = None,
) -> tuple[Gtk.Box, dict[str, Gtk.ToggleButton]]:
    """Build toggle pills for scheduled display times + a 'Todos' quick button."""
    row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=4)
    buttons: dict[str, Gtk.ToggleButton] = {}
    if not available_schedules:
        lbl = Gtk.Label(
            label="Nenhum horário programado (será exibido sempre).",
            xalign=0,
        )
        lbl.get_style_context().add_class("date-subtitle")
        row.pack_start(lbl, True, True, 0)
        return row, buttons

    active_set = (
        set(selected_schedules)
        if selected_schedules
        else set(available_schedules)
    )
    for hhmm in available_schedules:
        btn = Gtk.ToggleButton(label=hhmm)
        btn.get_style_context().add_class("day-pill")
        btn.set_active(hhmm in active_set)
        row.pack_start(btn, False, False, 0)
        buttons[hhmm] = btn

    all_btn = Gtk.Button(label="Todos")
    all_btn.connect(
        "clicked",
        lambda _b, btns=buttons: [b.set_active(True) for b in btns.values()],
    )
    row.pack_end(all_btn, False, False, 0)
    return row, buttons


def extract_selected_schedules(
    buttons: dict[str, Gtk.ToggleButton],
) -> List[str]:
    """Return selected HH:MM times, or [] when all (or none) are selected."""
    if not buttons:
        return []
    selected = sorted(hhmm for hhmm, btn in buttons.items() if btn.get_active())
    if not selected or len(selected) == len(buttons):
        return []
    return selected


class TaskEditDialog(Gtk.Dialog):
    """Dialog for editing a reminder's title, weekdays, and display times."""

    def __init__(
        self,
        parent: Gtk.Window,
        task: Task,
        available_schedules: List[str],
    ) -> None:
        super().__init__(title="Editar Lembrete", transient_for=parent, flags=0)
        self.add_buttons(
            "Cancelar", Gtk.ResponseType.CANCEL, "Salvar", Gtk.ResponseType.OK
        )
        self.set_default_size(400, -1)
        self.set_border_width(12)

        box = self.get_content_area()
        box.set_spacing(10)

        lbl_title = Gtk.Label(label="Descrição do lembrete:", xalign=0)
        box.pack_start(lbl_title, False, False, 0)

        self.entry = Gtk.Entry()
        self.entry.set_text(task.title)
        self.entry.set_activates_default(True)
        box.pack_start(self.entry, False, False, 0)

        lbl_days = Gtk.Label(label="Dias da semana:", xalign=0)
        box.pack_start(lbl_days, False, False, 4)

        days_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=4)
        self.day_buttons: List[Gtk.ToggleButton] = []
        active_days = set(task.days or ALL_DAYS)
        for idx, name in enumerate(DAY_NAMES_SHORT):
            btn = Gtk.ToggleButton(label=name)
            btn.get_style_context().add_class("day-pill")
            btn.set_active(idx in active_days)
            days_box.pack_start(btn, True, True, 0)
            self.day_buttons.append(btn)
        box.pack_start(days_box, False, False, 0)

        btn_all = Gtk.Button(label="Selecionar todos os dias")
        btn_all.connect("clicked", self._on_select_all)
        box.pack_start(btn_all, False, False, 0)

        lbl_sched = Gtk.Label(label="Horários de exibição:", xalign=0)
        box.pack_start(lbl_sched, False, False, 4)

        sched_row, self.schedule_buttons = build_schedule_selector(
            available_schedules, task.schedule_times
        )
        box.pack_start(sched_row, False, False, 0)

        self.set_default_response(Gtk.ResponseType.OK)
        self.show_all()

    def _on_select_all(self, _btn: Gtk.Button) -> None:
        for btn in self.day_buttons:
            btn.set_active(True)

    def get_values(self) -> tuple[str, List[int], List[str]]:
        """Return the edited title, selected weekday indices, and display times."""
        title = self.entry.get_text().strip()
        days = [i for i, b in enumerate(self.day_buttons) if b.get_active()]
        schedule_times = extract_selected_schedules(self.schedule_buttons)
        return title, (days or list(ALL_DAYS)), schedule_times


class LembretesWindow(Gtk.ApplicationWindow):
    """Main application window with Checklist and Management views."""

    def __init__(
        self,
        store: TaskStore,
        start_in_manage: bool = False,
        application: Gtk.Application | None = None,
        active_slot: str | None = None,
    ) -> None:
        if application is not None:
            super().__init__(application=application, title="Lembretes do Dia")
        else:
            super().__init__(title="Lembretes do Dia")
        self.store = store
        self.active_slot: str | None = (
            normalize_time(active_slot) if isinstance(active_slot, str) else None
        )
        self.config: AppConfig = self.store.load_config()
        if (
            self.config.snooze_until is not None
            or self.config.snooze_slot is not None
        ):
            self.config.snooze_until = None
            self.config.snooze_slot = None
            self.store.save_config(self.config)
        self.tasks: List[Task] = self.config.tasks
        self.checked_ids: Set[str] = set()
        self._alert_timeout_id: int | None = None
        self.new_task_schedule_buttons: dict[str, Gtk.ToggleButton] = {}

        self.set_default_size(520, 600)
        self.set_position(Gtk.WindowPosition.CENTER)

        self._apply_css()
        self._build_ui()

        if start_in_manage:
            self._switch_to_manage()
        else:
            self._switch_to_checklist()

        self.connect("realize", self._on_realize)
        self.connect("delete-event", self._on_delete_event)
        self.connect("window-state-event", self._on_window_state_event)

        self._refresh_all()

    def _apply_css(self) -> None:
        provider = Gtk.CssProvider()
        provider.load_from_data(APP_CSS.encode("utf-8"))
        Gtk.StyleContext.add_provider_for_screen(
            Gdk.Screen.get_default(),
            provider,
            Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION,
        )

    def _build_ui(self) -> None:
        self.header = Gtk.HeaderBar()
        self.header.set_title("Lembretes do Dia")
        self._update_header_subtitle()
        self.header.set_show_close_button(True)

        self.nav_btn = Gtk.Button(label="Gerenciar Lembretes")
        self.nav_btn.connect("clicked", self._on_toggle_view)
        self.header.pack_end(self.nav_btn)
        self.set_titlebar(self.header)

        root = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        root.set_border_width(16)
        self.add(root)

        self.stack = Gtk.Stack()
        self.stack.set_transition_type(Gtk.StackTransitionType.SLIDE_LEFT_RIGHT)
        self.stack.set_transition_duration(180)
        root.pack_start(self.stack, True, True, 0)

        self.stack.add_named(self._build_checklist_page(), "checklist")
        self.stack.add_named(self._build_manage_page(), "manage")

    def _build_checklist_page(self) -> Gtk.Widget:
        page = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)

        # Progress header
        progress_card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        progress_card.get_style_context().add_class("card")

        top_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        lbl_heading = Gtk.Label(label="Checklist de Hoje", xalign=0)
        lbl_heading.get_style_context().add_class("header-title")
        top_row.pack_start(lbl_heading, True, True, 0)

        self.progress_label = Gtk.Label(label="0 de 0", xalign=1)
        self.progress_label.get_style_context().add_class("date-subtitle")
        top_row.pack_end(self.progress_label, False, False, 0)
        progress_card.pack_start(top_row, False, False, 0)

        self.progress_bar = Gtk.ProgressBar()
        progress_card.pack_start(self.progress_bar, False, False, 0)
        page.pack_start(progress_card, False, False, 0)

        # Checklist items
        scrolled = Gtk.ScrolledWindow()
        scrolled.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        self.checklist_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        scrolled.add(self.checklist_box)
        page.pack_start(scrolled, True, True, 0)

        # Status banner + snooze / finish buttons
        footer = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        self.status_banner = Gtk.Label(label="", xalign=0, wrap=True)
        self.status_banner.get_style_context().add_class("lock-banner")
        footer.pack_start(self.status_banner, True, True, 0)

        self.snooze_15_btn = Gtk.Button(label="+15 min")
        self.snooze_15_btn.set_tooltip_text("Fechar e reabrir daqui a 15 minutos")
        self.snooze_15_btn.connect("clicked", self._on_snooze_clicked, 15)
        footer.pack_end(self.snooze_15_btn, False, False, 0)

        self.snooze_30_btn = Gtk.Button(label="+30 min")
        self.snooze_30_btn.set_tooltip_text("Fechar e reabrir daqui a 30 minutos")
        self.snooze_30_btn.connect("clicked", self._on_snooze_clicked, 30)
        footer.pack_end(self.snooze_30_btn, False, False, 0)

        self.finish_btn = Gtk.Button(label="Concluir e Fechar")
        self.finish_btn.get_style_context().add_class("btn-finish")
        self.finish_btn.connect("clicked", self._on_finish_clicked)
        footer.pack_end(self.finish_btn, False, False, 0)

        page.pack_end(footer, False, False, 0)
        return page

    def _build_collapsible_card(
        self, title: str, expanded: bool = False
    ) -> tuple[Gtk.Box, Gtk.Box, Gtk.Revealer, Gtk.Button]:
        card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        card.get_style_context().add_class("card")

        header_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        lbl = Gtk.Label(label=title, xalign=0)
        lbl.get_style_context().add_class("header-title")
        header_row.pack_start(lbl, True, True, 0)

        toggle_btn = Gtk.Button(
            label="Recolher ▲" if expanded else "Expandir ▼"
        )
        header_row.pack_end(toggle_btn, False, False, 0)
        card.pack_start(header_row, False, False, 0)

        revealer = Gtk.Revealer()
        revealer.set_transition_type(Gtk.RevealerTransitionType.SLIDE_DOWN)
        revealer.set_transition_duration(180)
        revealer.set_reveal_child(expanded)

        content = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        revealer.add(content)
        card.pack_start(revealer, False, False, 0)

        def on_toggle(_btn: Gtk.Button) -> None:
            new_state = not revealer.get_reveal_child()
            revealer.set_reveal_child(new_state)
            toggle_btn.set_label("Recolher ▲" if new_state else "Expandir ▼")

        toggle_btn.connect("clicked", on_toggle)
        return card, content, revealer, toggle_btn

    def _build_manage_page(self) -> Gtk.Widget:
        page = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)

        # Add new task card (collapsible)
        add_card, add_body, self.add_revealer, self.add_toggle_btn = (
            self._build_collapsible_card(
                "Novo Lembrete", expanded=not self.tasks
            )
        )

        entry_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        self.new_task_entry = Gtk.Entry()
        self.new_task_entry.set_placeholder_text("Ex: Tomar remédio, revisar agenda...")
        self.new_task_entry.connect("activate", self._on_add_task)
        entry_row.pack_start(self.new_task_entry, True, True, 0)

        add_btn = Gtk.Button(label="Adicionar")
        add_btn.get_style_context().add_class("suggested-action")
        add_btn.connect("clicked", self._on_add_task)
        entry_row.pack_end(add_btn, False, False, 0)
        add_body.pack_start(entry_row, False, False, 0)

        days_row, self.new_day_buttons = self._build_weekday_selector()
        add_body.pack_start(days_row, False, False, 0)

        lbl_task_sched = Gtk.Label(label="Horários de exibição:", xalign=0)
        lbl_task_sched.get_style_context().add_class("date-subtitle")
        add_body.pack_start(lbl_task_sched, False, False, 0)

        self.new_task_sched_container = Gtk.Box(
            orientation=Gtk.Orientation.HORIZONTAL, spacing=4
        )
        add_body.pack_start(self.new_task_sched_container, False, False, 0)

        page.pack_start(add_card, False, False, 0)

        # Scheduled times card (collapsible)
        sched_card, sched_body, self.sched_revealer, self.sched_toggle_btn = (
            self._build_collapsible_card(
                "Horários Programados", expanded=False
            )
        )

        self.boot_check = Gtk.CheckButton(
            label="Abrir também ao ligar o computador"
        )
        self.boot_check.set_active(self.config.open_on_boot)
        self.boot_check.connect("toggled", self._on_boot_toggled)
        sched_body.pack_start(self.boot_check, False, False, 0)

        sched_input_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        self.hour_spin = Gtk.SpinButton.new_with_range(0, 23, 1)
        self.hour_spin.set_value(9)
        self.hour_spin.set_numeric(True)
        self.hour_spin.connect("output", self._format_two_digits)

        colon_lbl = Gtk.Label(label=":")

        self.min_spin = Gtk.SpinButton.new_with_range(0, 59, 1)
        self.min_spin.set_value(0)
        self.min_spin.set_numeric(True)
        self.min_spin.connect("output", self._format_two_digits)

        add_sched_btn = Gtk.Button(label="Adicionar Horário")
        add_sched_btn.connect("clicked", self._on_add_schedule)

        sched_input_row.pack_start(self.hour_spin, False, False, 0)
        sched_input_row.pack_start(colon_lbl, False, False, 0)
        sched_input_row.pack_start(self.min_spin, False, False, 0)
        sched_input_row.pack_start(add_sched_btn, False, False, 0)
        sched_body.pack_start(sched_input_row, False, False, 0)

        sched_days_row, self.sched_day_buttons = self._build_weekday_selector()
        sched_body.pack_start(sched_days_row, False, False, 0)

        self.schedules_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        sched_body.pack_start(self.schedules_box, False, False, 0)

        page.pack_start(sched_card, False, False, 0)

        # Saved tasks list
        scrolled = Gtk.ScrolledWindow()
        scrolled.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        self.manage_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        scrolled.add(self.manage_box)
        page.pack_start(scrolled, True, True, 0)

        return page

    # ------------------------------------------------------------------
    # Logic & state helpers
    # ------------------------------------------------------------------

    def _update_header_subtitle(self) -> None:
        base = format_pt_date(datetime.date.today())
        if self.active_slot:
            self.header.set_subtitle(f"{base}  •  Horário: {self.active_slot}")
        else:
            self.header.set_subtitle(base)

    def set_active_slot(self, slot_time: str | None) -> None:
        """Update the active scheduled slot filter and refresh the checklist."""
        self.active_slot = (
            normalize_time(slot_time) if isinstance(slot_time, str) else None
        )
        self._update_header_subtitle()
        self._refresh_all()

    def today_tasks(self) -> List[Task]:
        """Return tasks scheduled for today's weekday and active slot."""
        weekday = datetime.date.today().weekday()
        return [
            t
            for t in self.tasks
            if t.applies_to_weekday(weekday)
            and t.applies_to_slot(self.active_slot)
        ]

    def is_locked(self) -> bool:
        """Return True if today has pending unchecked tasks."""
        today = self.today_tasks()
        if not today:
            return False
        return any(t.id not in self.checked_ids for t in today)

    def _apply_window_lock_state(self) -> None:
        locked = self.is_locked()
        self.set_keep_above(locked)
        self.set_deletable(not locked)

        gdk_win = self.get_window()
        if gdk_win is not None:
            if locked:
                gdk_win.set_functions(
                    Gdk.WMFunction.MOVE | Gdk.WMFunction.RESIZE
                )
            else:
                gdk_win.set_functions(Gdk.WMFunction.ALL)

    def _refresh_all(self) -> None:
        self._refresh_checklist()
        self._refresh_manage_list()
        self._refresh_schedules_list()
        self._refresh_new_task_schedules()
        self._apply_window_lock_state()

    def _refresh_new_task_schedules(self) -> None:
        for child in self.new_task_sched_container.get_children():
            self.new_task_sched_container.remove(child)
        available = [s.time for s in self.config.schedules]
        row, self.new_task_schedule_buttons = build_schedule_selector(
            available, None
        )
        self.new_task_sched_container.pack_start(row, True, True, 0)
        self.new_task_sched_container.show_all()

    def _save_all_config(self) -> None:
        self.config.tasks = self.tasks
        self.store.save_config(self.config)

    def _format_two_digits(self, spin: Gtk.SpinButton) -> bool:
        spin.set_text(f"{int(spin.get_value()):02d}")
        return True

    def _refresh_schedules_list(self) -> None:
        for child in self.schedules_box.get_children():
            self.schedules_box.remove(child)

        if not self.config.schedules:
            lbl = Gtk.Label(label="Nenhum horário programado.", xalign=0)
            lbl.get_style_context().add_class("date-subtitle")
            self.schedules_box.pack_start(lbl, False, False, 0)
        else:
            for slot in self.config.schedules:
                row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
                time_lbl = Gtk.Label(label=slot.time)
                time_lbl.get_style_context().add_class("badge")
                row.pack_start(time_lbl, False, False, 0)

                days_lbl = Gtk.Label(label=slot.days_label(), xalign=0)
                days_lbl.get_style_context().add_class("date-subtitle")
                row.pack_start(days_lbl, True, True, 0)

                rm_btn = Gtk.Button(label="Remover")
                rm_btn.connect("clicked", self._on_remove_schedule, slot.time)
                row.pack_end(rm_btn, False, False, 0)
                self.schedules_box.pack_start(row, False, False, 0)

        self.schedules_box.show_all()

    def _refresh_checklist(self) -> None:
        for child in self.checklist_box.get_children():
            self.checklist_box.remove(child)

        today = self.today_tasks()
        total = len(today)
        done_count = sum(1 for t in today if t.id in self.checked_ids)

        if total == 0:
            self.progress_label.set_text("0 de 0")
            self.progress_bar.set_fraction(1.0)
            empty = Gtk.Label(
                label="Nenhum lembrete para hoje.\nClique em \"Gerenciar Lembretes\" para adicionar suas tarefas.",
                justify=Gtk.Justification.CENTER,
                wrap=True,
            )
            empty.get_style_context().add_class("date-subtitle")
            empty.set_margin_top(40)
            self.checklist_box.pack_start(empty, False, False, 0)
        else:
            self.progress_label.set_text(f"{done_count} de {total} concluídos")
            self.progress_bar.set_fraction(done_count / total)
            for task in today:
                self.checklist_box.pack_start(
                    self._create_checklist_row(task), False, False, 0
                )

        self.checklist_box.show_all()
        self._update_status_footer(total, done_count)

    def _create_checklist_row(self, task: Task) -> Gtk.Widget:
        is_done = task.id in self.checked_ids

        event_box = Gtk.EventBox()
        row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=12)
        row.get_style_context().add_class("task-row")
        if is_done:
            row.get_style_context().add_class("task-row-done")

        check = Gtk.CheckButton()
        check.set_active(is_done)
        check.connect("toggled", self._on_task_toggled, task.id)
        row.pack_start(check, False, False, 0)

        label = Gtk.Label(xalign=0, wrap=True)
        label.set_line_wrap_mode(Pango.WrapMode.WORD_CHAR)
        escaped = html.escape(task.title)
        if is_done:
            label.set_markup(f"<s>{escaped}</s>")
            label.get_style_context().add_class("task-title-done")
        else:
            label.set_text(task.title)
            label.get_style_context().add_class("task-title")
        row.pack_start(label, True, True, 0)

        event_box.add(row)
        event_box.connect(
            "button-press-event",
            lambda _w, _e, cb=check: cb.set_active(not cb.get_active()),
        )
        return event_box

    def _update_status_footer(self, total: int, done_count: int) -> None:
        ctx = self.status_banner.get_style_context()
        ctx.remove_class("lock-banner")
        ctx.remove_class("lock-banner-alert")
        ctx.remove_class("done-banner")

        if total == 0:
            ctx.add_class("done-banner")
            self.status_banner.set_text("Sem pendências para hoje.")
            self.snooze_15_btn.set_visible(False)
            self.snooze_30_btn.set_visible(False)
            self.finish_btn.set_visible(True)
            self.finish_btn.set_label("Fechar")
        elif done_count < total:
            remaining = total - done_count
            ctx.add_class("lock-banner")
            plural = "item" if remaining == 1 else "itens"
            self.status_banner.set_text(
                f"Falta concluir {remaining} {plural} para liberar o fechamento."
            )
            self.snooze_15_btn.set_visible(True)
            self.snooze_30_btn.set_visible(True)
            self.finish_btn.set_visible(False)
        else:
            ctx.add_class("done-banner")
            self.status_banner.set_text("Tudo concluído! Você já pode fechar.")
            self.snooze_15_btn.set_visible(False)
            self.snooze_30_btn.set_visible(False)
            self.finish_btn.set_visible(True)
            self.finish_btn.set_label("Concluir e Fechar")

    def _refresh_manage_list(self) -> None:
        for child in self.manage_box.get_children():
            self.manage_box.remove(child)

        if not self.tasks:
            empty = Gtk.Label(
                label="Nenhum lembrete cadastrado ainda.",
                justify=Gtk.Justification.CENTER,
            )
            empty.get_style_context().add_class("date-subtitle")
            empty.set_margin_top(24)
            self.manage_box.pack_start(empty, False, False, 0)
        else:
            for task in self.tasks:
                self.manage_box.pack_start(
                    self._create_manage_row(task), False, False, 0
                )

        self.manage_box.show_all()

    def _create_manage_row(self, task: Task) -> Gtk.Widget:
        row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        row.get_style_context().add_class("task-row")

        info_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        title_lbl = Gtk.Label(label=task.title, xalign=0, wrap=True)
        title_lbl.get_style_context().add_class("task-title")
        info_box.pack_start(title_lbl, False, False, 0)

        badge = Gtk.Label(label=task.days_label(), xalign=0)
        badge.get_style_context().add_class("badge")
        sched_badge = Gtk.Label(label=task.schedules_label(), xalign=0)
        sched_badge.get_style_context().add_class("badge")
        badge_wrap = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        badge_wrap.pack_start(badge, False, False, 0)
        badge_wrap.pack_start(sched_badge, False, False, 0)
        info_box.pack_start(badge_wrap, False, False, 0)

        row.pack_start(info_box, True, True, 0)

        edit_btn = Gtk.Button(label="Editar")
        edit_btn.connect("clicked", self._on_edit_task, task.id)
        row.pack_end(edit_btn, False, False, 0)

        del_btn = Gtk.Button(label="Excluir")
        del_btn.get_style_context().add_class("destructive-action")
        del_btn.connect("clicked", self._on_delete_task, task.id)
        row.pack_end(del_btn, False, False, 0)

        return row

    # ------------------------------------------------------------------
    # Event handlers
    # ------------------------------------------------------------------

    def _on_realize(self, _widget: Gtk.Widget) -> None:
        self._apply_window_lock_state()

    def _on_delete_event(self, _widget: Gtk.Widget, _event: Gdk.Event) -> bool:
        if self.is_locked():
            self._switch_to_checklist()
            self._flash_lock_alert()
            return True
        self.destroy()
        return False

    def _on_window_state_event(
        self, _widget: Gtk.Widget, event: Gdk.EventWindowState
    ) -> bool:
        if self.is_locked() and (
            event.new_window_state & Gdk.WindowState.ICONIFIED
        ):
            GLib.idle_add(self._restore_window)
        return False

    def _restore_window(self) -> bool:
        self.deiconify()
        self.present()
        return False

    def _flash_lock_alert(self) -> None:
        ctx = self.status_banner.get_style_context()
        ctx.add_class("lock-banner-alert")
        if self._alert_timeout_id is not None:
            GLib.source_remove(self._alert_timeout_id)
        self._alert_timeout_id = GLib.timeout_add(
            1200, self._clear_lock_alert
        )

    def _clear_lock_alert(self) -> bool:
        self.status_banner.get_style_context().remove_class("lock-banner-alert")
        self._alert_timeout_id = None
        return False

    def _on_task_toggled(self, check: Gtk.CheckButton, task_id: str) -> None:
        if check.get_active():
            self.checked_ids.add(task_id)
        else:
            self.checked_ids.discard(task_id)
        self._refresh_checklist()
        self._apply_window_lock_state()

    def _on_finish_clicked(self, _btn: Gtk.Button) -> None:
        if not self.is_locked():
            self.destroy()

    def _on_snooze_clicked(self, _btn: Gtk.Button, minutes: int) -> None:
        target = datetime.datetime.now() + datetime.timedelta(minutes=minutes)
        self.config.snooze_until = target.isoformat(timespec="seconds")
        self.config.snooze_slot = self.active_slot
        self._save_all_config()
        self.destroy()

    def _on_toggle_view(self, _btn: Gtk.Button) -> None:
        if self.stack.get_visible_child_name() == "checklist":
            self._switch_to_manage()
        else:
            self._switch_to_checklist()

    def _switch_to_checklist(self) -> None:
        self.stack.set_visible_child_name("checklist")
        self.nav_btn.set_label("Gerenciar Lembretes")

    def _switch_to_manage(self) -> None:
        self.stack.set_visible_child_name("manage")
        self.nav_btn.set_label("Voltar à Checklist")

    def _build_weekday_selector(
        self,
    ) -> tuple[Gtk.Box, List[Gtk.ToggleButton]]:
        row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=4)
        buttons: List[Gtk.ToggleButton] = []
        for name in DAY_NAMES_SHORT:
            btn = Gtk.ToggleButton(label=name)
            btn.get_style_context().add_class("day-pill")
            btn.set_active(True)
            row.pack_start(btn, True, True, 0)
            buttons.append(btn)

        all_btn = Gtk.Button(label="Todos")
        all_btn.connect("clicked", lambda _b, btns=buttons: self._set_all_days(btns))
        row.pack_end(all_btn, False, False, 0)
        return row, buttons

    @staticmethod
    def _set_all_days(buttons: List[Gtk.ToggleButton]) -> None:
        for btn in buttons:
            btn.set_active(True)

    def _on_boot_toggled(self, check: Gtk.CheckButton) -> None:
        self.config.open_on_boot = check.get_active()
        self._save_all_config()

    def _on_add_schedule(self, _btn: Gtk.Button) -> None:
        hhmm = f"{int(self.hour_spin.get_value()):02d}:{int(self.min_spin.get_value()):02d}"
        days = [i for i, b in enumerate(self.sched_day_buttons) if b.get_active()]
        slot = ScheduleSlot(time=hhmm, days=days or list(ALL_DAYS))
        self.config.schedules = [
            s for s in self.config.schedules if s.time != hhmm
        ]
        self.config.schedules.append(slot)
        self.config.schedules.sort(key=lambda s: s.time)
        self._save_all_config()
        self._refresh_schedules_list()
        self._refresh_new_task_schedules()

    def _on_remove_schedule(self, _btn: Gtk.Button, hhmm: str) -> None:
        self.config.schedules = [
            s for s in self.config.schedules if s.time != hhmm
        ]
        self._save_all_config()
        self._refresh_schedules_list()
        self._refresh_new_task_schedules()

    def _on_add_task(self, _widget: Gtk.Widget) -> None:
        title = sanitize_title(self.new_task_entry.get_text())
        if not title:
            return
        days = [i for i, b in enumerate(self.new_day_buttons) if b.get_active()]
        schedule_times = extract_selected_schedules(
            self.new_task_schedule_buttons
        )
        task = Task(
            title=title,
            days=days or list(ALL_DAYS),
            schedule_times=schedule_times,
        )
        self.tasks.append(task)
        self._save_all_config()
        self.new_task_entry.set_text("")
        self._refresh_all()

    def _on_edit_task(self, _btn: Gtk.Button, task_id: str) -> None:
        task = next((t for t in self.tasks if t.id == task_id), None)
        if task is None:
            return
        available = [s.time for s in self.config.schedules]
        dialog = TaskEditDialog(self, task, available)
        response = dialog.run()
        if response == Gtk.ResponseType.OK:
            raw_title, new_days, new_schedule_times = dialog.get_values()
            new_title = sanitize_title(raw_title)
            if new_title:
                task.title = new_title
                task.days = new_days
                task.schedule_times = new_schedule_times
                self._save_all_config()
                self._refresh_all()
        dialog.destroy()

    def _on_delete_task(self, _btn: Gtk.Button, task_id: str) -> None:
        self.tasks = [t for t in self.tasks if t.id != task_id]
        self.checked_ids.discard(task_id)
        self._save_all_config()
        self._refresh_all()


class LembretesApplication(Gtk.Application):
    """Single-instance GTK application for Lembretes."""

    def __init__(self, store: TaskStore) -> None:
        super().__init__(
            application_id="com.fausto.AppLembretes",
            flags=Gio.ApplicationFlags.HANDLES_COMMAND_LINE,
        )
        self.store = store
        self.window: LembretesWindow | None = None
        self.start_in_manage = False
        self.active_slot: str | None = None

    def do_command_line(self, command_line: Gio.ApplicationCommandLine) -> int:
        argv = command_line.get_arguments()[1:]
        parser = argparse.ArgumentParser(add_help=False)
        parser.add_argument("--manage", action="store_true")
        parser.add_argument("--on-boot", action="store_true")
        parser.add_argument("--slot", type=str, default=None)
        args, _unknown = parser.parse_known_args(argv)

        if args.on_boot and not self.store.load_config().open_on_boot:
            return 0

        self.start_in_manage = args.manage
        self.active_slot = (
            normalize_time(args.slot) if isinstance(args.slot, str) else None
        )
        self.activate()
        return 0

    def do_activate(self) -> None:
        if self.window is None or not self.window.get_visible():
            self.window = LembretesWindow(
                store=self.store,
                start_in_manage=self.start_in_manage,
                application=self,
                active_slot=self.active_slot,
            )
            self.window.show_all()
            self.window._update_status_footer(
                len(self.window.today_tasks()),
                sum(
                    1
                    for t in self.window.today_tasks()
                    if t.id in self.window.checked_ids
                ),
            )
        else:
            self.window.set_active_slot(self.active_slot)
            if self.start_in_manage:
                self.window._switch_to_manage()
            else:
                self.window._switch_to_checklist()
            self.window.present()


def main(argv: List[str] | None = None) -> int:
    app = LembretesApplication(TaskStore())
    return app.run(argv if argv is not None else sys.argv)


if __name__ == "__main__":
    sys.exit(main())
