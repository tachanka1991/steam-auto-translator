"""Standalone Windows GUI app that auto-translates pages inside the Steam Desktop client."""

from __future__ import annotations

import os
from pathlib import Path
import sys
import threading
import tkinter as tk
from tkinter import messagebox, ttk
import urllib.parse

from translator_core import (
    SteamCDPManager,
    TranslatorService,
    detect_steam_dir,
    get_debug_flag_path,
    is_autostart_enabled,
    load_settings,
    save_settings,
    set_autostart,
)

# Palette inspired by the Steam client
BG_DARK = "#171a21"
BG_PANEL = "#1b2838"
BG_CARD = "#203044"
BG_INPUT = "#0e141b"
TEXT_MAIN = "#e5edf3"
TEXT_MUTED = "#8f98a0"
ACCENT = "#66c0f4"
ACCENT_BTN = "#1a9fff"
GREEN = "#a4d007"
AMBER = "#e3b341"
RED = "#d94141"

SOURCE_LANGS = [
    ("Автоопределение", "auto"),
    ("English", "en"),
    ("中文 (китайский)", "zh-CN"),
    ("日本語 (японский)", "ja"),
    ("한국어 (корейский)", "ko"),
    ("Deutsch", "de"),
    ("Français", "fr"),
    ("Español", "es"),
    ("Polski", "pl"),
]

TARGET_LANGS = [
    ("Русский", "ru"),
    ("Українська", "uk"),
    ("English", "en"),
    ("Deutsch", "de"),
    ("Français", "fr"),
    ("Español", "es"),
    ("Polski", "pl"),
    ("中文 (упрощ.)", "zh-CN"),
    ("日本語", "ja"),
    ("한국어", "ko"),
]


class SteamTranslatorApp:
    def __init__(self, root: tk.Tk, start_minimized: bool = False) -> None:
        self.root = root
        self.root.title("Steam Auto Translator — для клиента Steam")
        self.root.geometry("470x635")
        self.root.minsize(440, 580)
        self.root.configure(bg=BG_DARK)

        self.steam_dir = detect_steam_dir()
        self.flag_path = get_debug_flag_path(self.steam_dir)
        self.settings = load_settings()
        self.translator = TranslatorService()
        self._ui_dirty = threading.Event()
        self._ui_dirty.set()

        self.manager = SteamCDPManager(
            settings=self.settings,
            translator=self.translator,
            on_update=lambda: self._ui_dirty.set(),
        )

        self._build_styles()
        self._build_ui()
        self._load_vars_from_settings()

        self.manager.start()
        self.root.protocol("WM_DELETE_WINDOW", self._on_close)
        if start_minimized:
            self.root.iconify()
        self._schedule_refresh()

    def _build_styles(self) -> None:
        style = ttk.Style(self.root)
        style.theme_use("clam")
        style.configure("TCombobox", fieldbackground=BG_INPUT, background=BG_CARD, foreground=TEXT_MAIN, arrowcolor=ACCENT, bordercolor="#304860")
        style.map("TCombobox", fieldbackground=[("readonly", BG_INPUT)], selectbackground=[("readonly", BG_CARD)], selectforeground=[("readonly", TEXT_MAIN)])

    def _build_ui(self) -> None:
        # Header
        header = tk.Frame(self.root, bg="#10151c", padx=16, pady=12)
        header.pack(fill="x")

        logo = tk.Label(header, text="T", bg=ACCENT_BTN, fg="#ffffff", font=("Segoe UI", 14, "bold"), width=2, height=1)
        logo.pack(side="left", padx=(0, 10))

        title_wrap = tk.Frame(header, bg="#10151c")
        title_wrap.pack(side="left", fill="x", expand=True)
        tk.Label(title_wrap, text="Steam Auto Translator", bg="#10151c", fg="#ffffff", font=("Segoe UI", 12, "bold")).pack(anchor="w")
        tk.Label(title_wrap, text="Автоперевод прямо внутри приложения Steam", bg="#10151c", fg=TEXT_MUTED, font=("Segoe UI", 9)).pack(anchor="w")

        self.var_enabled = tk.BooleanVar()
        self.btn_master = tk.Checkbutton(
            header,
            text="ВКЛ",
            variable=self.var_enabled,
            command=self._on_settings_changed,
            indicatoron=False,
            selectcolor=GREEN,
            bg="#3d4450",
            fg="#111111",
            activebackground=GREEN,
            font=("Segoe UI", 9, "bold"),
            padx=12,
            pady=4,
            bd=0,
            cursor="hand2",
        )
        self.btn_master.pack(side="right")

        body = tk.Frame(self.root, bg=BG_DARK, padx=14, pady=12)
        body.pack(fill="both", expand=True)

        # Steam Connection Card
        conn_card = tk.Frame(body, bg=BG_CARD, padx=12, pady=10, highlightthickness=1, highlightbackground="#2d445f")
        conn_card.pack(fill="x", pady=(0, 10))

        status_row = tk.Frame(conn_card, bg=BG_CARD)
        status_row.pack(fill="x")

        self.status_dot = tk.Canvas(status_row, width=12, height=12, bg=BG_CARD, highlightthickness=0)
        self.status_dot_oval = self.status_dot.create_oval(1, 1, 11, 11, fill=AMBER, outline="")
        self.status_dot.pack(side="left", padx=(0, 8))

        self.lbl_status = tk.Label(status_row, text="Проверка подключения к Steam...", bg=BG_CARD, fg=TEXT_MAIN, font=("Segoe UI", 10, "bold"))
        self.lbl_status.pack(side="left", anchor="w")

        steam_text = f"Steam: {self.steam_dir}" if self.steam_dir else "Папка Steam не найдена автоматически"
        self.lbl_steam_path = tk.Label(conn_card, text=steam_text, bg=BG_CARD, fg=TEXT_MUTED, font=("Segoe UI", 8))
        self.lbl_steam_path.pack(anchor="w", pady=(3, 6))

        self.lbl_hint = tk.Label(
            conn_card,
            text="",
            bg=BG_CARD,
            fg="#cbd8e3",
            font=("Segoe UI", 8),
            justify="left",
            wraplength=410,
        )
        self.lbl_hint.pack(anchor="w", pady=(0, 8))

        btn_row = tk.Frame(conn_card, bg=BG_CARD)
        btn_row.pack(fill="x")

        self.btn_debug_toggle = tk.Button(
            btn_row,
            text="Включить отладку Steam",
            command=self._toggle_debug_flag,
            bg="#2a475e",
            fg=TEXT_MAIN,
            activebackground="#375d7b",
            activeforeground="#ffffff",
            font=("Segoe UI", 9, "bold"),
            relief="flat",
            padx=10,
            pady=5,
            cursor="hand2",
        )
        self.btn_debug_toggle.pack(side="left")

        self.btn_open_steam_dir = tk.Button(
            btn_row,
            text="Открыть папку Steam",
            command=self._open_steam_dir,
            bg=BG_PANEL,
            fg=TEXT_MUTED,
            activebackground="#2a475e",
            activeforeground="#ffffff",
            font=("Segoe UI", 8),
            relief="flat",
            padx=10,
            pady=5,
            cursor="hand2",
        )
        self.btn_open_steam_dir.pack(side="right")

        # Languages Card
        lang_card = tk.Frame(body, bg=BG_PANEL, padx=12, pady=10, highlightthickness=1, highlightbackground="#25364a")
        lang_card.pack(fill="x", pady=(0, 10))

        lang_grid = tk.Frame(lang_card, bg=BG_PANEL)
        lang_grid.pack(fill="x")
        lang_grid.columnconfigure(0, weight=1)
        lang_grid.columnconfigure(1, weight=1)

        tk.Label(lang_grid, text="С языка", bg=BG_PANEL, fg=TEXT_MUTED, font=("Segoe UI", 8)).grid(row=0, column=0, sticky="w", padx=(0, 6))
        tk.Label(lang_grid, text="На язык", bg=BG_PANEL, fg=TEXT_MUTED, font=("Segoe UI", 8)).grid(row=0, column=1, sticky="w", padx=(6, 0))

        self.cb_source = ttk.Combobox(lang_grid, state="readonly", values=[x[0] for x in SOURCE_LANGS], font=("Segoe UI", 9))
        self.cb_source.grid(row=1, column=0, sticky="ew", padx=(0, 6), pady=(3, 0))
        self.cb_source.bind("<<ComboboxSelected>>", lambda _e: self._on_settings_changed())

        self.cb_target = ttk.Combobox(lang_grid, state="readonly", values=[x[0] for x in TARGET_LANGS], font=("Segoe UI", 9))
        self.cb_target.grid(row=1, column=1, sticky="ew", padx=(6, 0), pady=(3, 0))
        self.cb_target.bind("<<ComboboxSelected>>", lambda _e: self._on_settings_changed())

        # Options Card
        opt_card = tk.Frame(body, bg=BG_PANEL, padx=12, pady=9, highlightthickness=1, highlightbackground="#25364a")
        opt_card.pack(fill="x", pady=(0, 10))

        self.var_auto = tk.BooleanVar()
        self.var_skip_script = tk.BooleanVar()
        self.var_hover_orig = tk.BooleanVar()
        self.var_attrs = tk.BooleanVar()
        self.var_float_btn = tk.BooleanVar()
        self.var_client_ui = tk.BooleanVar()
        self.var_autostart = tk.BooleanVar()

        for var, label, cmd in (
            (self.var_auto, "Переводить страницы автоматически при открытии", self._on_settings_changed),
            (self.var_skip_script, "Пропускать уже понятный текст (кириллицу для RU/UK)", self._on_settings_changed),
            (self.var_hover_orig, "Показывать оригинал при наведении", self._on_settings_changed),
            (self.var_attrs, "Переводить подсказки и поля (title / placeholder)", self._on_settings_changed),
            (self.var_float_btn, "Показывать мини-кнопку внутри окна Steam", self._on_settings_changed),
            (self.var_client_ui, "Также переводить библиотеку и новости (окно Steam)", self._on_settings_changed),
            (self.var_autostart, "Запускать вместе с Windows (автозапуск)", self._on_autostart_toggled),
        ):
            tk.Checkbutton(
                opt_card,
                text=label,
                variable=var,
                command=cmd,
                bg=BG_PANEL,
                fg=TEXT_MAIN,
                selectcolor=BG_INPUT,
                activebackground=BG_PANEL,
                activeforeground="#ffffff",
                font=("Segoe UI", 9),
                anchor="w",
                cursor="hand2",
            ).pack(fill="x", pady=1)

        # Action Buttons
        actions = tk.Frame(body, bg=BG_DARK)
        actions.pack(fill="x", pady=(0, 10))
        actions.columnconfigure(0, weight=2)
        actions.columnconfigure(1, weight=1)
        actions.columnconfigure(2, weight=1)

        tk.Button(
            actions,
            text="Перевести все вкладки",
            command=self.manager.translate_all,
            bg=ACCENT_BTN,
            fg="#ffffff",
            activebackground="#2bb0ff",
            activeforeground="#ffffff",
            font=("Segoe UI", 9, "bold"),
            relief="flat",
            pady=8,
            cursor="hand2",
        ).grid(row=0, column=0, sticky="ew", padx=(0, 6))

        tk.Button(
            actions,
            text="Оригинал",
            command=self.manager.restore_all,
            bg="#2a475e",
            fg=TEXT_MAIN,
            activebackground="#375d7b",
            activeforeground="#ffffff",
            font=("Segoe UI", 9, "bold"),
            relief="flat",
            pady=8,
            cursor="hand2",
        ).grid(row=0, column=1, sticky="ew", padx=(0, 6))

        tk.Button(
            actions,
            text="Сброс кэша",
            command=self._clear_cache,
            bg=BG_PANEL,
            fg=TEXT_MUTED,
            activebackground="#2a475e",
            activeforeground="#ffffff",
            font=("Segoe UI", 8),
            relief="flat",
            pady=8,
            cursor="hand2",
        ).grid(row=0, column=2, sticky="ew")

        # Connected Tabs List
        tabs_card = tk.Frame(body, bg=BG_PANEL, padx=10, pady=8, highlightthickness=1, highlightbackground="#25364a")
        tabs_card.pack(fill="both", expand=True)

        tabs_header = tk.Frame(tabs_card, bg=BG_PANEL)
        tabs_header.pack(fill="x", pady=(0, 4))
        tk.Label(tabs_header, text="Активные страницы Steam", bg=BG_PANEL, fg=TEXT_MUTED, font=("Segoe UI", 8, "bold")).pack(side="left")
        self.lbl_cache = tk.Label(tabs_header, text="Кэш: 0", bg=BG_PANEL, fg=TEXT_MUTED, font=("Segoe UI", 8))
        self.lbl_cache.pack(side="right")

        self.tabs_list = tk.Listbox(
            tabs_card,
            bg=BG_INPUT,
            fg=TEXT_MAIN,
            selectbackground=BG_CARD,
            highlightthickness=0,
            bd=0,
            font=("Consolas", 9),
        )
        self.tabs_list.pack(fill="both", expand=True)

    def _load_vars_from_settings(self) -> None:
        self.var_enabled.set(bool(self.settings.get("enabled", True)))
        self.var_auto.set(bool(self.settings.get("autoTranslate", True)))
        self.var_skip_script.set(bool(self.settings.get("skipTargetScript", True)))
        self.var_hover_orig.set(bool(self.settings.get("showOriginalOnHover", True)))
        self.var_attrs.set(bool(self.settings.get("translateAttributes", True)))
        self.var_float_btn.set(bool(self.settings.get("showFloatingButton", True)))
        self.var_client_ui.set(bool(self.settings.get("includeClientUI", False)))
        self.var_autostart.set(is_autostart_enabled())

        src = self.settings.get("sourceLang", "auto")
        tgt = self.settings.get("targetLang", "ru")
        self.cb_source.current(next((i for i, x in enumerate(SOURCE_LANGS) if x[1] == src), 0))
        self.cb_target.current(next((i for i, x in enumerate(TARGET_LANGS) if x[1] == tgt), 0))
        self._refresh_master_button()

    def _refresh_master_button(self) -> None:
        if self.var_enabled.get():
            self.btn_master.config(text="ВКЛ", bg=GREEN, fg="#111111")
        else:
            self.btn_master.config(text="ВЫКЛ", bg="#3d4450", fg="#c7d5e0")

    def _on_settings_changed(self) -> None:
        self.settings.update(
            {
                "enabled": self.var_enabled.get(),
                "autoTranslate": self.var_auto.get(),
                "skipTargetScript": self.var_skip_script.get(),
                "showOriginalOnHover": self.var_hover_orig.get(),
                "translateAttributes": self.var_attrs.get(),
                "showFloatingButton": self.var_float_btn.get(),
                "includeClientUI": self.var_client_ui.get(),
                "sourceLang": SOURCE_LANGS[max(0, self.cb_source.current())][1],
                "targetLang": TARGET_LANGS[max(0, self.cb_target.current())][1],
            }
        )
        self._refresh_master_button()
        save_settings(self.settings)
        self.manager.update_settings(self.settings)
        self._ui_dirty.set()

    def _on_autostart_toggled(self) -> None:
        desired = self.var_autostart.get()
        try:
            set_autostart(desired)
        except OSError as exc:
            self.var_autostart.set(is_autostart_enabled())
            messagebox.showerror("Ошибка автозапуска", str(exc))

    def _toggle_debug_flag(self) -> None:
        if not self.flag_path:
            messagebox.showwarning(
                "Steam не найден",
                "Не удалось найти папку Steam. Создайте пустой файл\n.cef-enable-remote-debugging\nв папке с steam.exe вручную и перезапустите Steam.",
            )
            return

        if self.flag_path.exists():
            try:
                self.flag_path.unlink()
                messagebox.showinfo(
                    "Отладка выключена",
                    f"Файл удалён:\n{self.flag_path}\n\nПосле следующего перезапуска Steam режим отладки отключится.",
                )
            except PermissionError:
                messagebox.showerror(
                    "Нет прав",
                    f"Не удалось удалить файл:\n{self.flag_path}\n\nЗапустите приложение от имени администратора или удалите файл вручную.",
                )
            except OSError as exc:
                messagebox.showerror("Ошибка", str(exc))
        else:
            try:
                self.flag_path.write_text("", encoding="utf-8")
                messagebox.showinfo(
                    "Готово — перезапустите Steam",
                    f"Создан файл:\n{self.flag_path}\n\n"
                    "Теперь полностью закройте Steam (через меню Steam → Выход) и запустите его снова.\n"
                    "Это приложение само подключится к Steam автоматически.",
                )
            except PermissionError:
                messagebox.showerror(
                    "Нет прав на запись",
                    f"Windows не дал создать файл:\n{self.flag_path}\n\n"
                    "Запустите start.bat от имени администратора (ПКМ → Запуск от имени администратора)\n"
                    "или вручную создайте пустой файл .cef-enable-remote-debugging в папке Steam.",
                )
            except OSError as exc:
                messagebox.showerror("Ошибка", str(exc))
        self._ui_dirty.set()

    def _open_steam_dir(self) -> None:
        if self.steam_dir and self.steam_dir.exists():
            os.startfile(str(self.steam_dir))

    def _clear_cache(self) -> None:
        removed = self.translator.clear_cache()
        self._ui_dirty.set()
        messagebox.showinfo("Кэш очищен", f"Удалено сохранённых переводов: {removed}")

    def _refresh_ui(self) -> None:
        snap = self.manager.get_snapshot()
        flag_exists = bool(self.flag_path and self.flag_path.exists())
        tabs = snap["tabs"]
        port = int(self.settings.get("cdpPort") or 8080)

        if snap["cdp_reachable"]:
            self.status_dot.itemconfig(self.status_dot_oval, fill=GREEN)
            self.lbl_status.config(text=f"Подключено к Steam • вкладок: {len(tabs)}")
            self.lbl_hint.config(
                text="Мост работает напрямую через встроенный CEF-интерфейс Steam (127.0.0.1:"
                f"{port}). Открывайте магазин, отзывы, форумы или мастерскую."
            )
        elif flag_exists:
            self.status_dot.itemconfig(self.status_dot_oval, fill=AMBER)
            self.lbl_status.config(text="Отладка включена — перезапустите Steam")
            self.lbl_hint.config(
                text="Файл .cef-enable-remote-debugging найден, но порт "
                f"127.0.0.1:{port} ещё не открыт. Полностью выйдите из Steam и запустите его заново."
            )
        else:
            self.status_dot.itemconfig(self.status_dot_oval, fill=RED)
            self.lbl_status.config(text="Нужно включить отладку CEF в Steam")
            self.lbl_hint.config(
                text="Нажмите «Включить отладку Steam» ниже — приложение создаст пустой файл "
                ".cef-enable-remote-debugging (файлы Steam не изменяются, VAC не затрагивается). "
                "Затем перезапустите Steam."
            )

        self.btn_debug_toggle.config(
            text="Выключить отладку Steam" if flag_exists else "Включить отладку Steam"
        )
        self.lbl_cache.config(text=f"Кэш: {snap['cache_size']}")

        self.tabs_list.delete(0, "end")
        if not tabs:
            self.tabs_list.insert(
                "end",
                "Пока нет открытых страниц магазина/сообщества." if snap["cdp_reachable"] else "Ожидание подключения к Steam...",
            )
        else:
            for t in tabs:
                raw_url = t.get("url") or ""
                if raw_url.startswith("about:blank"):
                    short = f"{t.get('title') or 'Steam'} (окно клиента)"[:40]
                else:
                    parsed = urllib.parse.urlparse(raw_url)
                    short = f"{parsed.hostname or ''}{parsed.path or ''}"[:40]
                if t.get("lastError"):
                    state = f"ошибка: {t['lastError']}"
                elif t.get("isTranslating"):
                    state = f"перевод... {t.get('translatedCount', 0)}"
                elif t.get("isTranslatedMode"):
                    state = f"OK ({t.get('translatedCount', 0)})"
                else:
                    state = "оригинал"
                self.tabs_list.insert("end", f"{short:<40} | {state}")

    def _schedule_refresh(self) -> None:
        if self._ui_dirty.is_set():
            self._ui_dirty.clear()
            self._refresh_ui()
        self.root.after(450, self._schedule_refresh)

    def _on_close(self) -> None:
        save_settings(self.settings)
        self.manager.stop()
        self.root.destroy()


def main() -> None:
    start_minimized = "--minimized" in sys.argv[1:]
    root = tk.Tk()
    try:
        SteamTranslatorApp(root, start_minimized=start_minimized)
    except Exception:
        import traceback
        err_text = traceback.format_exc()
        log_path = Path(__file__).resolve().parent / "error.log"
        try:
            log_path.write_text(err_text, encoding="utf-8")
        except OSError:
            pass
        messagebox.showerror("Ошибка запуска Steam Auto Translator", f"{err_text}\nЛог сохранён в: {log_path}")
        root.destroy()
        return
    root.mainloop()


if __name__ == "__main__":
    main()
