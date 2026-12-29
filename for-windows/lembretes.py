#!/usr/bin/env python3
"""Aplicativo de Lembretes Diários com Checklist obrigatória (Windows / Tkinter)."""

from __future__ import annotations

import argparse
import datetime
import json
import socket
import sys
import threading
import tkinter as tk
from pathlib import Path
from tkinter import font as tkfont
from tkinter import ttk
from typing import Dict, List, Set

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from storage import (  # noqa: E402
    ALL_DAYS,
    DAY_NAMES_SHORT,
    AppConfig,
    ScheduleSlot,
    Task,
    TaskStore,
    format_pt_date,
    normalize_time,
    sanitize_title,
)

__version__ = "1.1.0"
IPC_PORT = 47832

BG_APP = "#f4f6f9"
BG_CARD = "#ffffff"
BG_DONE = "#f0fdf4"
FG_TITLE = "#0f172a"
FG_MUTED = "#64748b"
GREEN = "#16a34a"
RED = "#dc2626"
BORDER = "#cbd5e1"


class TogglePillButton(tk.Button):
    """Toggle button styled green when active and red when inactive."""

    def __init__(
        self,
        master: tk.Widget,
        text: str,
        active: bool = True,
        width: int | None = None,
    ) -> None:
        self._active = active
        kwargs: dict[str, object] = {
            "text": text,
            "relief": tk.FLAT,
            "bd": 0,
            "padx": 8,
            "pady": 4,
            "fg": "#ffffff",
            "activeforeground": "#ffffff",
            "font": ("Segoe UI", 9, "bold"),
            "cursor": "hand2",
            "command": self.toggle,
        }
        if width is not None:
            kwargs["width"] = width
        super().__init__(master, **kwargs)
        self._sync_color()

    def is_active(self) -> bool:
        return self._active

    def set_active(self, value: bool) -> None:
        self._active = bool(value)
        self._sync_color()

    def toggle(self) -> None:
        self.set_active(not self._active)

    def _sync_color(self) -> None:
        color = GREEN if self._active else RED
        self.configure(bg=color, activebackground=color)


def build_weekday_selector(
    parent: tk.Widget,
    selected_days: List[int] | None = None,
) -> tuple[tk.Frame, List[TogglePillButton]]:
    """Build green/red weekday toggle pills + a 'Todos' button."""
    row = tk.Frame(parent, bg=BG_CARD)
    buttons: List[TogglePillButton] = []
    active_set = set(selected_days or ALL_DAYS)
    for idx, name in enumerate(DAY_NAMES_SHORT):
        btn = TogglePillButton(row, text=name, active=(idx in active_set))
        btn.pack(side=tk.LEFT, padx=(0, 4), expand=True, fill=tk.X)
        buttons.append(btn)

    all_btn = tk.Button(
        row,
        text="Todos",
        relief=tk.GROOVE,
        bg="#e2e8f0",
        fg=FG_TITLE,
        font=("Segoe UI", 9),
        command=lambda btns=buttons: [b.set_active(True) for b in btns],
    )
    all_btn.pack(side=tk.RIGHT, padx=(4, 0))
    return row, buttons


def extract_selected_days(buttons: List[TogglePillButton]) -> List[int]:
    """Return selected weekday indices, defaulting to all days if none active."""
    days = [i for i, b in enumerate(buttons) if b.is_active()]
    return days or list(ALL_DAYS)


def build_schedule_selector(
    parent: tk.Widget,
    available_schedules: List[str],
    selected_schedules: List[str] | None = None,
) -> tuple[tk.Frame, Dict[str, TogglePillButton]]:
    """Build green/red scheduled-time toggle pills + a 'Todos' button."""
    row = tk.Frame(parent, bg=BG_CARD)
    buttons: Dict[str, TogglePillButton] = {}
    if not available_schedules:
        lbl = tk.Label(
            row,
            text="Nenhum horário programado (será exibido sempre).",
            bg=BG_CARD,
            fg=FG_MUTED,
            font=("Segoe UI", 9),
        )
        lbl.pack(side=tk.LEFT, anchor="w")
        return row, buttons

    active_set = (
        set(selected_schedules)
        if selected_schedules
        else set(available_schedules)
    )
    for hhmm in available_schedules:
        btn = TogglePillButton(row, text=hhmm, active=(hhmm in active_set))
        btn.pack(side=tk.LEFT, padx=(0, 4))
        buttons[hhmm] = btn

    all_btn = tk.Button(
        row,
        text="Todos",
        relief=tk.GROOVE,
        bg="#e2e8f0",
        fg=FG_TITLE,
        font=("Segoe UI", 9),
        command=lambda btns=buttons: [b.set_active(True) for b in btns.values()],
    )
    all_btn.pack(side=tk.RIGHT, padx=(4, 0))
    return row, buttons


def extract_selected_schedules(
    buttons: Dict[str, TogglePillButton],
) -> List[str]:
    """Return selected HH:MM times, or [] when all (or none) are selected."""
    if not buttons:
        return []
    selected = sorted(hhmm for hhmm, btn in buttons.items() if btn.is_active())
    if not selected or len(selected) == len(buttons):
        return []
    return selected


class TaskEditDialog(tk.Toplevel):
    """Modal dialog for editing a reminder's title, weekdays, and display times."""

    def __init__(
        self,
        parent: tk.Tk,
        task: Task,
        available_schedules: List[str],
    ) -> None:
        super().__init__(parent)
        self.title("Editar Lembrete")
        self.configure(bg=BG_CARD, padx=14, pady=14)
        self.resizable(False, False)
        self.transient(parent)
        self.grab_set()

        self.result: tuple[str, List[int], List[str]] | None = None

        tk.Label(
            self,
            text="Descrição do lembrete:",
            bg=BG_CARD,
            fg=FG_TITLE,
            font=("Segoe UI", 10, "bold"),
        ).pack(anchor="w")

        self.entry = ttk.Entry(self, width=48)
        self.entry.insert(0, task.title)
        self.entry.pack(fill=tk.X, pady=(4, 10))
        self.entry.focus_set()

        tk.Label(
            self,
            text="Dias da semana:",
            bg=BG_CARD,
            fg=FG_TITLE,
            font=("Segoe UI", 10, "bold"),
        ).pack(anchor="w")
        days_row, self.day_buttons = build_weekday_selector(self, task.days)
        days_row.pack(fill=tk.X, pady=(4, 10))

        tk.Label(
            self,
            text="Horários de exibição:",
            bg=BG_CARD,
            fg=FG_TITLE,
            font=("Segoe UI", 10, "bold"),
        ).pack(anchor="w")
        sched_row, self.schedule_buttons = build_schedule_selector(
            self, available_schedules, task.schedule_times
        )
        sched_row.pack(fill=tk.X, pady=(4, 14))

        btn_row = tk.Frame(self, bg=BG_CARD)
        btn_row.pack(fill=tk.X)
        tk.Button(
            btn_row,
            text="Cancelar",
            command=self.destroy,
            padx=12,
            pady=4,
        ).pack(side=tk.RIGHT, padx=(6, 0))
        tk.Button(
            btn_row,
            text="Salvar",
            bg=GREEN,
            fg="#ffffff",
            font=("Segoe UI", 9, "bold"),
            command=self._on_save,
            padx=12,
            pady=4,
        ).pack(side=tk.RIGHT)

        self.bind("<Return>", lambda _e: self._on_save())
        self.bind("<Escape>", lambda _e: self.destroy())

    def _on_save(self) -> None:
        title = sanitize_title(self.entry.get())
        days = extract_selected_days(self.day_buttons)
        schedule_times = extract_selected_schedules(self.schedule_buttons)
        self.result = (title, days, schedule_times)
        self.destroy()


class ScrollableFrame(tk.Frame):
    """Vertical scrollable frame for checklist and manage lists."""

    def __init__(self, master: tk.Widget, bg: str = BG_APP) -> None:
        super().__init__(master, bg=bg)
        self.canvas = tk.Canvas(self, bg=bg, highlightthickness=0)
        self.scrollbar = ttk.Scrollbar(
            self, orient=tk.VERTICAL, command=self.canvas.yview
        )
        self.inner = tk.Frame(self.canvas, bg=bg)

        self.inner.bind(
            "<Configure>",
            lambda _e: self.canvas.configure(
                scrollregion=self.canvas.bbox("all")
            ),
        )
        self._window_id = self.canvas.create_window(
            (0, 0), window=self.inner, anchor="nw"
        )
        self.canvas.bind(
            "<Configure>",
            lambda e: self.canvas.itemconfigure(
                self._window_id, width=e.width
            ),
        )
        self.canvas.configure(yscrollcommand=self.scrollbar.set)
        self.canvas.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        self.scrollbar.pack(side=tk.RIGHT, fill=tk.Y)


class LembretesWindow:
    """Main Tkinter application window with Checklist and Management views."""

    def __init__(
        self,
        root: tk.Tk,
        store: TaskStore,
        start_in_manage: bool = False,
        active_slot: str | None = None,
    ) -> None:
        self.root = root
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
        self._current_view = "checklist"
        self.new_task_schedule_buttons: Dict[str, TogglePillButton] = {}

        self.root.title("Lembretes do Dia")
        self.root.geometry("560x640")
        self.root.minsize(480, 520)
        self.root.configure(bg=BG_APP)

        self.font_normal = tkfont.Font(family="Segoe UI", size=11)
        self.font_done = tkfont.Font(
            family="Segoe UI", size=11, overstrike=True
        )

        self._build_ui()

        if start_in_manage:
            self._switch_to_manage()
        else:
            self._switch_to_checklist()

        self.root.protocol("WM_DELETE_WINDOW", self._on_close_attempt)
        self.root.bind("<Unmap>", self._on_unmap)

        self._refresh_all()

    def _build_ui(self) -> None:
        # Header
        header = tk.Frame(
            self.root, bg=BG_CARD, padx=16, pady=12, highlightbackground=BORDER, highlightthickness=1
        )
        header.pack(fill=tk.X)

        left = tk.Frame(header, bg=BG_CARD)
        left.pack(side=tk.LEFT, fill=tk.X, expand=True)
        tk.Label(
            left,
            text="Lembretes do Dia",
            bg=BG_CARD,
            fg=FG_TITLE,
            font=("Segoe UI", 14, "bold"),
        ).pack(anchor="w")
        self.subtitle_lbl = tk.Label(
            left,
            text="",
            bg=BG_CARD,
            fg=FG_MUTED,
            font=("Segoe UI", 9),
        )
        self.subtitle_lbl.pack(anchor="w")
        self._update_header_subtitle()

        self.nav_btn = tk.Button(
            header,
            text="Gerenciar Lembretes",
            bg="#e2e8f0",
            fg=FG_TITLE,
            relief=tk.GROOVE,
            padx=10,
            pady=5,
            font=("Segoe UI", 9, "bold"),
            command=self._on_toggle_view,
        )
        self.nav_btn.pack(side=tk.RIGHT)

        self.container = tk.Frame(self.root, bg=BG_APP, padx=16, pady=12)
        self.container.pack(fill=tk.BOTH, expand=True)

        self.checklist_page = self._build_checklist_page()
        self.manage_page = self._build_manage_page()

    def _build_checklist_page(self) -> tk.Frame:
        page = tk.Frame(self.container, bg=BG_APP)

        # Progress card
        prog_card = tk.Frame(
            page, bg=BG_CARD, padx=12, pady=10, highlightbackground=BORDER, highlightthickness=1
        )
        prog_card.pack(fill=tk.X, pady=(0, 10))

        top = tk.Frame(prog_card, bg=BG_CARD)
        top.pack(fill=tk.X, pady=(0, 6))
        tk.Label(
            top,
            text="Checklist de Hoje",
            bg=BG_CARD,
            fg=FG_TITLE,
            font=("Segoe UI", 12, "bold"),
        ).pack(side=tk.LEFT)
        self.progress_lbl = tk.Label(
            top, text="0 de 0", bg=BG_CARD, fg=FG_MUTED, font=("Segoe UI", 9)
        )
        self.progress_lbl.pack(side=tk.RIGHT)

        self.progress_bar = ttk.Progressbar(
            prog_card, orient=tk.HORIZONTAL, mode="determinate", maximum=100
        )
        self.progress_bar.pack(fill=tk.X)

        self.checklist_scroll = ScrollableFrame(page, bg=BG_APP)
        self.checklist_scroll.pack(fill=tk.BOTH, expand=True, pady=(0, 10))

        # Footer
        footer = tk.Frame(page, bg=BG_APP)
        footer.pack(fill=tk.X)

        self.status_banner = tk.Label(
            footer,
            text="",
            bg="#fff7ed",
            fg="#9a3412",
            font=("Segoe UI", 9, "bold"),
            padx=10,
            pady=8,
            anchor="w",
            justify=tk.LEFT,
            wraplength=300,
        )
        self.status_banner.pack(side=tk.LEFT, fill=tk.X, expand=True)

        self.snooze_30_btn = tk.Button(
            footer,
            text="+30 min",
            relief=tk.GROOVE,
            bg="#e2e8f0",
            fg=FG_TITLE,
            padx=10,
            pady=6,
            command=lambda: self._on_snooze_clicked(30),
        )
        self.snooze_15_btn = tk.Button(
            footer,
            text="+15 min",
            relief=tk.GROOVE,
            bg="#e2e8f0",
            fg=FG_TITLE,
            padx=10,
            pady=6,
            command=lambda: self._on_snooze_clicked(15),
        )
        self.finish_btn = tk.Button(
            footer,
            text="Concluir e Fechar",
            bg=GREEN,
            fg="#ffffff",
            font=("Segoe UI", 9, "bold"),
            relief=tk.FLAT,
            padx=14,
            pady=6,
            command=self._on_finish_clicked,
        )
        return page

    def _build_collapsible_card(
        self, parent: tk.Widget, title: str, expanded: bool = False
    ) -> tuple[tk.Frame, tk.Frame, tk.Button, dict[str, bool]]:
        card = tk.Frame(
            parent, bg=BG_CARD, padx=12, pady=10, highlightbackground=BORDER, highlightthickness=1
        )
        header = tk.Frame(card, bg=BG_CARD)
        header.pack(fill=tk.X)

        tk.Label(
            header,
            text=title,
            bg=BG_CARD,
            fg=FG_TITLE,
            font=("Segoe UI", 11, "bold"),
        ).pack(side=tk.LEFT)

        state = {"expanded": expanded}
        body = tk.Frame(card, bg=BG_CARD, pady=6)
        if expanded:
            body.pack(fill=tk.X)

        toggle_btn = tk.Button(
            header,
            text="Recolher ▲" if expanded else "Expandir ▼",
            relief=tk.GROOVE,
            bg="#e2e8f0",
            fg=FG_TITLE,
            font=("Segoe UI", 9),
            padx=8,
            pady=2,
        )

        def on_toggle() -> None:
            state["expanded"] = not state["expanded"]
            if state["expanded"]:
                body.pack(fill=tk.X)
                toggle_btn.configure(text="Recolher ▲")
            else:
                body.pack_forget()
                toggle_btn.configure(text="Expandir ▼")

        toggle_btn.configure(command=on_toggle)
        toggle_btn.pack(side=tk.RIGHT)
        return card, body, toggle_btn, state

    def _build_manage_page(self) -> tk.Frame:
        page = tk.Frame(self.container, bg=BG_APP)

        # Novo Lembrete card
        add_card, add_body, self.add_toggle_btn, self.add_state = (
            self._build_collapsible_card(
                page, "Novo Lembrete", expanded=not self.tasks
            )
        )
        add_card.pack(fill=tk.X, pady=(0, 8))

        entry_row = tk.Frame(add_body, bg=BG_CARD)
        entry_row.pack(fill=tk.X, pady=(0, 6))
        self.new_task_entry = ttk.Entry(entry_row)
        self.new_task_entry.pack(side=tk.LEFT, fill=tk.X, expand=True, padx=(0, 8))
        self.new_task_entry.bind("<Return>", lambda _e: self._on_add_task())
        tk.Button(
            entry_row,
            text="Adicionar",
            bg="#2563eb",
            fg="#ffffff",
            font=("Segoe UI", 9, "bold"),
            relief=tk.FLAT,
            padx=12,
            pady=4,
            command=self._on_add_task,
        ).pack(side=tk.RIGHT)

        days_row, self.new_day_buttons = build_weekday_selector(add_body)
        days_row.pack(fill=tk.X, pady=(0, 6))

        tk.Label(
            add_body,
            text="Horários de exibição:",
            bg=BG_CARD,
            fg=FG_MUTED,
            font=("Segoe UI", 9),
        ).pack(anchor="w")
        self.new_task_sched_container = tk.Frame(add_body, bg=BG_CARD)
        self.new_task_sched_container.pack(fill=tk.X, pady=(4, 0))

        # Horários Programados card
        sched_card, sched_body, self.sched_toggle_btn, self.sched_state = (
            self._build_collapsible_card(
                page, "Horários Programados", expanded=False
            )
        )
        sched_card.pack(fill=tk.X, pady=(0, 8))

        self.boot_var = tk.BooleanVar(value=self.config.open_on_boot)
        tk.Checkbutton(
            sched_body,
            text="Abrir também ao ligar o computador",
            variable=self.boot_var,
            bg=BG_CARD,
            fg=FG_TITLE,
            activebackground=BG_CARD,
            command=self._on_boot_toggled,
        ).pack(anchor="w", pady=(0, 6))

        spin_row = tk.Frame(sched_body, bg=BG_CARD)
        spin_row.pack(fill=tk.X, pady=(0, 6))
        self.hour_var = tk.StringVar(value="09")
        self.min_var = tk.StringVar(value="00")
        tk.Spinbox(
            spin_row,
            from_=0,
            to=23,
            format="%02.0f",
            textvariable=self.hour_var,
            width=4,
            font=("Segoe UI", 10),
        ).pack(side=tk.LEFT)
        tk.Label(spin_row, text=":", bg=BG_CARD, font=("Segoe UI", 10, "bold")).pack(
            side=tk.LEFT, padx=3
        )
        tk.Spinbox(
            spin_row,
            from_=0,
            to=59,
            format="%02.0f",
            textvariable=self.min_var,
            width=4,
            font=("Segoe UI", 10),
        ).pack(side=tk.LEFT)
        tk.Button(
            spin_row,
            text="Adicionar Horário",
            relief=tk.GROOVE,
            bg="#e2e8f0",
            fg=FG_TITLE,
            padx=10,
            pady=3,
            command=self._on_add_schedule,
        ).pack(side=tk.LEFT, padx=(8, 0))

        sched_days_row, self.sched_day_buttons = build_weekday_selector(sched_body)
        sched_days_row.pack(fill=tk.X, pady=(0, 6))

        self.schedules_box = tk.Frame(sched_body, bg=BG_CARD)
        self.schedules_box.pack(fill=tk.X)

        self.manage_scroll = ScrollableFrame(page, bg=BG_APP)
        self.manage_scroll.pack(fill=tk.BOTH, expand=True)

        return page

    # ------------------------------------------------------------------
    # State & refresh helpers
    # ------------------------------------------------------------------

    def _update_header_subtitle(self) -> None:
        base = format_pt_date(datetime.date.today())
        if self.active_slot:
            self.subtitle_lbl.configure(
                text=f"{base}  •  Horário: {self.active_slot}"
            )
        else:
            self.subtitle_lbl.configure(text=base)

    def set_active_slot(self, slot_time: str | None) -> None:
        self.active_slot = (
            normalize_time(slot_time) if isinstance(slot_time, str) else None
        )
        self._update_header_subtitle()
        self._refresh_all()

    def today_tasks(self) -> List[Task]:
        weekday = datetime.date.today().weekday()
        return [
            t
            for t in self.tasks
            if t.applies_to_weekday(weekday)
            and t.applies_to_slot(self.active_slot)
        ]

    def is_locked(self) -> bool:
        today = self.today_tasks()
        if not today:
            return False
        return any(t.id not in self.checked_ids for t in today)

    def _apply_window_lock_state(self) -> None:
        self.root.attributes("-topmost", self.is_locked())

    def _save_all_config(self) -> None:
        self.config.tasks = self.tasks
        self.store.save_config(self.config)

    def _refresh_all(self) -> None:
        self._refresh_checklist()
        self._refresh_manage_list()
        self._refresh_schedules_list()
        self._refresh_new_task_schedules()
        self._apply_window_lock_state()

    def _refresh_new_task_schedules(self) -> None:
        for child in self.new_task_sched_container.winfo_children():
            child.destroy()
        available = [s.time for s in self.config.schedules]
        row, self.new_task_schedule_buttons = build_schedule_selector(
            self.new_task_sched_container, available, None
        )
        row.pack(fill=tk.X)

    def _refresh_checklist(self) -> None:
        parent = self.checklist_scroll.inner
        for child in parent.winfo_children():
            child.destroy()

        today = self.today_tasks()
        total = len(today)
        done_count = sum(1 for t in today if t.id in self.checked_ids)

        if total == 0:
            self.progress_lbl.configure(text="0 de 0")
            self.progress_bar["value"] = 100
            tk.Label(
                parent,
                text='Nenhum lembrete para hoje.\nClique em "Gerenciar Lembretes" para adicionar suas tarefas.',
                bg=BG_APP,
                fg=FG_MUTED,
                font=("Segoe UI", 10),
                justify=tk.CENTER,
                pady=40,
            ).pack(fill=tk.X)
        else:
            self.progress_lbl.configure(text=f"{done_count} de {total} concluídos")
            self.progress_bar["value"] = (done_count / total) * 100
            for task in today:
                self._create_checklist_row(parent, task)

        self._update_status_footer(total, done_count)

    def _create_checklist_row(self, parent: tk.Widget, task: Task) -> None:
        is_done = task.id in self.checked_ids
        bg = BG_DONE if is_done else BG_CARD
        row = tk.Frame(
            parent,
            bg=bg,
            padx=12,
            pady=10,
            highlightbackground="#bbf7d0" if is_done else BORDER,
            highlightthickness=1,
            cursor="hand2",
        )
        row.pack(fill=tk.X, pady=(0, 6))

        var = tk.BooleanVar(value=is_done)
        cb = tk.Checkbutton(
            row,
            variable=var,
            bg=bg,
            activebackground=bg,
            command=lambda tid=task.id, v=var: self._on_task_toggled(tid, v.get()),
        )
        cb.pack(side=tk.LEFT)

        lbl = tk.Label(
            row,
            text=task.title,
            bg=bg,
            fg=FG_MUTED if is_done else FG_TITLE,
            font=self.font_done if is_done else self.font_normal,
            anchor="w",
            justify=tk.LEFT,
            wraplength=430,
        )
        lbl.pack(side=tk.LEFT, fill=tk.X, expand=True, padx=(6, 0))

        def toggle_click(_e: object) -> None:
            new_val = not var.get()
            var.set(new_val)
            self._on_task_toggled(task.id, new_val)

        row.bind("<Button-1>", toggle_click)
        lbl.bind("<Button-1>", toggle_click)

    def _update_status_footer(self, total: int, done_count: int) -> None:
        self.snooze_15_btn.pack_forget()
        self.snooze_30_btn.pack_forget()
        self.finish_btn.pack_forget()

        if total == 0:
            self.status_banner.configure(
                text="Sem pendências para hoje.", bg=BG_DONE, fg="#166534"
            )
            self.finish_btn.configure(text="Fechar")
            self.finish_btn.pack(side=tk.RIGHT, padx=(6, 0))
        elif done_count < total:
            remaining = total - done_count
            plural = "item" if remaining == 1 else "itens"
            self.status_banner.configure(
                text=f"Falta concluir {remaining} {plural} para liberar o fechamento.",
                bg="#fff7ed",
                fg="#9a3412",
            )
            self.snooze_30_btn.pack(side=tk.RIGHT, padx=(6, 0))
            self.snooze_15_btn.pack(side=tk.RIGHT, padx=(6, 0))
        else:
            self.status_banner.configure(
                text="Tudo concluído! Você já pode fechar.",
                bg=BG_DONE,
                fg="#166534",
            )
            self.finish_btn.configure(text="Concluir e Fechar")
            self.finish_btn.pack(side=tk.RIGHT, padx=(6, 0))

    def _refresh_schedules_list(self) -> None:
        for child in self.schedules_box.winfo_children():
            child.destroy()

        if not self.config.schedules:
            tk.Label(
                self.schedules_box,
                text="Nenhum horário programado.",
                bg=BG_CARD,
                fg=FG_MUTED,
                font=("Segoe UI", 9),
            ).pack(anchor="w")
            return

        for slot in self.config.schedules:
            row = tk.Frame(self.schedules_box, bg=BG_CARD)
            row.pack(fill=tk.X, pady=2)
            tk.Label(
                row,
                text=slot.time,
                bg="#e2e8f0",
                fg="#475569",
                font=("Segoe UI", 9, "bold"),
                padx=6,
                pady=2,
            ).pack(side=tk.LEFT)
            tk.Label(
                row,
                text=slot.days_label(),
                bg=BG_CARD,
                fg=FG_MUTED,
                font=("Segoe UI", 9),
            ).pack(side=tk.LEFT, padx=8, fill=tk.X, expand=True)
            tk.Button(
                row,
                text="Remover",
                relief=tk.GROOVE,
                bg="#fee2e2",
                fg="#b91c1c",
                font=("Segoe UI", 8),
                command=lambda t=slot.time: self._on_remove_schedule(t),
            ).pack(side=tk.RIGHT)

    def _refresh_manage_list(self) -> None:
        parent = self.manage_scroll.inner
        for child in parent.winfo_children():
            child.destroy()

        if not self.tasks:
            tk.Label(
                parent,
                text="Nenhum lembrete cadastrado ainda.",
                bg=BG_APP,
                fg=FG_MUTED,
                font=("Segoe UI", 10),
                pady=24,
            ).pack(fill=tk.X)
            return

        for task in self.tasks:
            row = tk.Frame(
                parent,
                bg=BG_CARD,
                padx=12,
                pady=8,
                highlightbackground=BORDER,
                highlightthickness=1,
            )
            row.pack(fill=tk.X, pady=(0, 6))

            info = tk.Frame(row, bg=BG_CARD)
            info.pack(side=tk.LEFT, fill=tk.X, expand=True)
            tk.Label(
                info,
                text=task.title,
                bg=BG_CARD,
                fg=FG_TITLE,
                font=("Segoe UI", 10, "bold"),
                anchor="w",
                wraplength=310,
                justify=tk.LEFT,
            ).pack(anchor="w")

            badges = tk.Frame(info, bg=BG_CARD)
            badges.pack(anchor="w", pady=(4, 0))
            for text in (task.days_label(), task.schedules_label()):
                tk.Label(
                    badges,
                    text=text,
                    bg="#e2e8f0",
                    fg="#475569",
                    font=("Segoe UI", 8, "bold"),
                    padx=6,
                    pady=2,
                ).pack(side=tk.LEFT, padx=(0, 6))

            tk.Button(
                row,
                text="Excluir",
                bg=RED,
                fg="#ffffff",
                relief=tk.FLAT,
                font=("Segoe UI", 8, "bold"),
                padx=8,
                pady=3,
                command=lambda tid=task.id: self._on_delete_task(tid),
            ).pack(side=tk.RIGHT, padx=(6, 0))
            tk.Button(
                row,
                text="Editar",
                bg="#e2e8f0",
                fg=FG_TITLE,
                relief=tk.GROOVE,
                font=("Segoe UI", 8),
                padx=8,
                pady=3,
                command=lambda tid=task.id: self._on_edit_task(tid),
            ).pack(side=tk.RIGHT)

    # ------------------------------------------------------------------
    # Event handlers
    # ------------------------------------------------------------------

    def _on_close_attempt(self) -> None:
        if self.is_locked():
            self._switch_to_checklist()
            self.status_banner.configure(bg="#fef2f2", fg="#b91c1c")
            self.root.after(
                1200,
                lambda: self._update_status_footer(
                    len(self.today_tasks()),
                    sum(
                        1
                        for t in self.today_tasks()
                        if t.id in self.checked_ids
                    ),
                ),
            )
            return
        self.root.destroy()

    def _on_unmap(self, _event: object) -> None:
        if self.is_locked() and self.root.state() == "iconic":
            self.root.after(50, self._restore_window)

    def _restore_window(self) -> None:
        self.root.deiconify()
        self.root.lift()
        self.root.focus_force()

    def _on_task_toggled(self, task_id: str, checked: bool) -> None:
        if checked:
            self.checked_ids.add(task_id)
        else:
            self.checked_ids.discard(task_id)
        self._refresh_checklist()
        self._apply_window_lock_state()

    def _on_finish_clicked(self) -> None:
        if not self.is_locked():
            self.root.destroy()

    def _on_snooze_clicked(self, minutes: int) -> None:
        target = datetime.datetime.now() + datetime.timedelta(minutes=minutes)
        self.config.snooze_until = target.isoformat(timespec="seconds")
        self.config.snooze_slot = self.active_slot
        self._save_all_config()
        self.root.destroy()

    def _on_toggle_view(self) -> None:
        if self._current_view == "checklist":
            self._switch_to_manage()
        else:
            self._switch_to_checklist()

    def _switch_to_checklist(self) -> None:
        self._current_view = "checklist"
        self.manage_page.pack_forget()
        self.checklist_page.pack(fill=tk.BOTH, expand=True)
        self.nav_btn.configure(text="Gerenciar Lembretes")

    def _switch_to_manage(self) -> None:
        self._current_view = "manage"
        self.checklist_page.pack_forget()
        self.manage_page.pack(fill=tk.BOTH, expand=True)
        self.nav_btn.configure(text="Voltar à Checklist")

    def _on_boot_toggled(self) -> None:
        self.config.open_on_boot = bool(self.boot_var.get())
        self._save_all_config()

    def _on_add_schedule(self) -> None:
        try:
            hour = int(self.hour_var.get())
            minute = int(self.min_var.get())
        except ValueError:
            return
        hhmm = normalize_time(f"{hour:02d}:{minute:02d}")
        if hhmm is None:
            return
        days = extract_selected_days(self.sched_day_buttons)
        slot = ScheduleSlot(time=hhmm, days=days)
        self.config.schedules = [
            s for s in self.config.schedules if s.time != hhmm
        ]
        self.config.schedules.append(slot)
        self.config.schedules.sort(key=lambda s: s.time)
        self._save_all_config()
        self._refresh_schedules_list()
        self._refresh_new_task_schedules()

    def _on_remove_schedule(self, hhmm: str) -> None:
        self.config.schedules = [
            s for s in self.config.schedules if s.time != hhmm
        ]
        self._save_all_config()
        self._refresh_schedules_list()
        self._refresh_new_task_schedules()

    def _on_add_task(self) -> None:
        title = sanitize_title(self.new_task_entry.get())
        if not title:
            return
        days = extract_selected_days(self.new_day_buttons)
        schedule_times = extract_selected_schedules(
            self.new_task_schedule_buttons
        )
        task = Task(
            title=title,
            days=days,
            schedule_times=schedule_times,
        )
        self.tasks.append(task)
        self._save_all_config()
        self.new_task_entry.delete(0, tk.END)
        self._refresh_all()

    def _on_edit_task(self, task_id: str) -> None:
        task = next((t for t in self.tasks if t.id == task_id), None)
        if task is None:
            return
        available = [s.time for s in self.config.schedules]
        dialog = TaskEditDialog(self.root, task, available)
        self.root.wait_window(dialog)
        if dialog.result is not None:
            new_title, new_days, new_schedule_times = dialog.result
            if new_title:
                task.title = new_title
                task.days = new_days
                task.schedule_times = new_schedule_times
                self._save_all_config()
                self._refresh_all()

    def _on_delete_task(self, task_id: str) -> None:
        self.tasks = [t for t in self.tasks if t.id != task_id]
        self.checked_ids.discard(task_id)
        self._save_all_config()
        self._refresh_all()


def _notify_running_instance(manage: bool, slot: str | None) -> bool:
    """If another instance is listening on IPC_PORT, forward args and return True."""
    try:
        with socket.create_connection(("127.0.0.1", IPC_PORT), timeout=0.5) as conn:
            payload = json.dumps({"manage": manage, "slot": slot}).encode("utf-8")
            conn.sendall(payload)
        return True
    except OSError:
        return False


def _start_ipc_server(win: LembretesWindow) -> None:
    """Listen on loopback IPC_PORT so repeated launches raise the existing window."""
    try:
        srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        srv.bind(("127.0.0.1", IPC_PORT))
        srv.listen(4)
    except OSError:
        return

    def accept_loop() -> None:
        while True:
            try:
                conn, _addr = srv.accept()
                with conn:
                    raw = conn.recv(1024).decode("utf-8", errors="ignore")
                data = json.loads(raw) if raw else {}
                manage = bool(data.get("manage", False))
                slot = data.get("slot")

                def apply_msg() -> None:
                    win.set_active_slot(slot)
                    if manage:
                        win._switch_to_manage()
                    else:
                        win._switch_to_checklist()
                    win._restore_window()

                win.root.after(0, apply_msg)
            except Exception:
                break

    t = threading.Thread(target=accept_loop, daemon=True)
    t.start()


def main(argv: List[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Lembretes Diários (Windows)")
    parser.add_argument("--manage", action="store_true")
    parser.add_argument("--on-boot", action="store_true")
    parser.add_argument("--slot", type=str, default=None)
    args = parser.parse_args(argv)

    store = TaskStore()
    if args.on_boot and not store.load_config().open_on_boot:
        return 0

    if _notify_running_instance(args.manage, args.slot):
        return 0

    root = tk.Tk()
    win = LembretesWindow(
        root=root,
        store=store,
        start_in_manage=args.manage,
        active_slot=args.slot,
    )
    _start_ipc_server(win)
    root.mainloop()
    return 0


if __name__ == "__main__":
    sys.exit(main())
