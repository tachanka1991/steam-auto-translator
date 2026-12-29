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
    detect_default_ui_lang,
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
    ("Auto-detect", "Автоопределение", "auto"),
    ("English", "English", "en"),
    ("Chinese", "中文 (китайский)", "zh-CN"),
    ("Japanese", "日本語 (японский)", "ja"),
    ("Korean", "한국어 (корейский)", "ko"),
    ("German", "Deutsch", "de"),
    ("French", "Français", "fr"),
    ("Spanish", "Español", "es"),
    ("Polish", "Polski", "pl"),
]

TARGET_LANGS = [
    ("English", "English", "en"),
    ("Russian", "Русский", "ru"),
    ("Ukrainian", "Українська", "uk"),
    ("German", "Deutsch", "de"),
    ("French", "Français", "fr"),
    ("Spanish", "Español", "es"),
    ("Polish", "Polski", "pl"),
    ("Chinese (Simplified)", "中文 (упрощ.)", "zh-CN"),
    ("Japanese", "日本語", "ja"),
    ("Korean", "한국어", "ko"),
]

UI_TEXT = {
    "en": {
        "window_title": "Steam Auto Translator — Desktop Client",
        "subtitle": "Auto-translate directly inside the Steam desktop app",
        "on": "ON",
        "off": "OFF",
        "checking": "Checking Steam connection...",
        "steam_dir": "Steam: {path}",
        "steam_not_found": "Steam folder not found automatically",
        "enable_debug": "Enable Steam Debugging",
        "disable_debug": "Disable Steam Debugging",
        "open_steam_dir": "Open Steam Folder",
        "from_lang": "From language",
        "to_lang": "To language",
        "opt_auto": "Translate Steam pages automatically on open",
        "opt_skip_script": "Skip text already in target script (e.g. Cyrillic for RU/UK)",
        "opt_hover_orig": "Show original text on hover",
        "opt_attrs": "Translate tooltips & placeholders (title / placeholder)",
        "opt_float_btn": "Show compact toggle button inside Steam",
        "opt_client_ui": "Also translate Library & news modals (Steam client window)",
        "opt_autostart": "Start with Windows (minimized)",
        "btn_translate_all": "Translate All Tabs",
        "btn_original": "Original",
        "btn_clear_cache": "Clear Cache",
        "active_tabs": "Active Steam Pages",
        "cache_label": "Cache: {count}",
        "status_connected": "Connected to Steam • tabs: {count}",
        "hint_connected": (
            "Bridge active via Steam's built-in CEF port (127.0.0.1:{port}). "
            "Open Store, reviews, forums, workshop, or Library news."
        ),
        "status_flag_ready": "Debugging enabled — restart Steam",
        "hint_flag_ready": (
            "Found .cef-enable-remote-debugging, but 127.0.0.1:{port} is not open yet. "
            "Fully exit Steam (Steam → Exit) and launch it again."
        ),
        "status_need_flag": "Enable CEF debugging in Steam",
        "hint_need_flag": (
            "Click \"Enable Steam Debugging\" below to create an empty .cef-enable-remote-debugging "
            "file (Steam files are never modified and VAC is not touched), then restart Steam."
        ),
        "no_tabs_connected": "No open Store / Community pages yet.",
        "waiting_steam": "Waiting for Steam connection...",
        "tab_client_suffix": "client window",
        "tab_error": "error: {err}",
        "tab_translating": "translating... {count}",
        "tab_ok": "OK ({count})",
        "tab_original": "original",
        "msg_autostart_err": "Autostart Error",
        "msg_steam_missing_title": "Steam Not Found",
        "msg_steam_missing": (
            "Could not locate your Steam folder.\n"
            "Create an empty file named .cef-enable-remote-debugging next to steam.exe and restart Steam."
        ),
        "msg_debug_off_title": "Debugging Disabled",
        "msg_debug_off": "Removed file:\n{path}\n\nCEF debugging will turn off after restarting Steam.",
        "msg_no_perm_title": "Permission Denied",
        "msg_no_perm_del": "Could not remove:\n{path}\n\nRun the app as Administrator or delete it manually.",
        "msg_no_perm_add": (
            "Windows denied creating:\n{path}\n\n"
            "Right-click start.bat → Run as administrator once, or create an empty "
            ".cef-enable-remote-debugging file in your Steam folder manually."
        ),
        "msg_debug_on_title": "Done — Restart Steam",
        "msg_debug_on": (
            "Created file:\n{path}\n\n"
            "Now fully exit Steam (Steam → Exit) and start it again.\n"
            "This app will connect automatically."
        ),
        "msg_cache_title": "Cache Cleared",
        "msg_cache_body": "Removed saved translations: {count}",
        "msg_err_title": "Error",
        "msg_startup_err_title": "Steam Auto Translator Startup Error",
        "msg_startup_err_log": "Log saved to: {path}",
    },
    "ru": {
        "window_title": "Steam Auto Translator — для клиента Steam",
        "subtitle": "Автоперевод прямо внутри приложения Steam",
        "on": "ВКЛ",
        "off": "ВЫКЛ",
        "checking": "Проверка подключения к Steam...",
        "steam_dir": "Steam: {path}",
        "steam_not_found": "Папка Steam не найдена автоматически",
        "enable_debug": "Включить отладку Steam",
        "disable_debug": "Выключить отладку Steam",
        "open_steam_dir": "Открыть папку Steam",
        "from_lang": "С языка",
        "to_lang": "На язык",
        "opt_auto": "Переводить страницы автоматически при открытии",
        "opt_skip_script": "Пропускать уже понятный текст (кириллицу для RU/UK)",
        "opt_hover_orig": "Показывать оригинал при наведении",
        "opt_attrs": "Переводить подсказки и поля (title / placeholder)",
        "opt_float_btn": "Показывать мини-кнопку внутри окна Steam",
        "opt_client_ui": "Также переводить библиотеку и новости (окно Steam)",
        "opt_autostart": "Запускать вместе с Windows (свёрнутым)",
        "btn_translate_all": "Перевести все вкладки",
        "btn_original": "Оригинал",
        "btn_clear_cache": "Сброс кэша",
        "active_tabs": "Активные страницы Steam",
        "cache_label": "Кэш: {count}",
        "status_connected": "Подключено к Steam • вкладок: {count}",
        "hint_connected": (
            "Мост работает напрямую через встроенный CEF-интерфейс Steam (127.0.0.1:{port}). "
            "Открывайте магазин, отзывы, форумы или мастерскую."
        ),
        "status_flag_ready": "Отладка включена — перезапустите Steam",
        "hint_flag_ready": (
            "Файл .cef-enable-remote-debugging найден, но порт 127.0.0.1:{port} ещё не открыт. "
            "Полностью выйдите из Steam и запустите его заново."
        ),
        "status_need_flag": "Нужно включить отладку CEF в Steam",
        "hint_need_flag": (
            "Нажмите «Включить отладку Steam» ниже — приложение создаст пустой файл "
            ".cef-enable-remote-debugging (файлы Steam не изменяются, VAC не затрагивается). "
            "Затем перезапустите Steam."
        ),
        "no_tabs_connected": "Пока нет открытых страниц магазина/сообщества.",
        "waiting_steam": "Ожидание подключения к Steam...",
        "tab_client_suffix": "окно клиента",
        "tab_error": "ошибка: {err}",
        "tab_translating": "перевод... {count}",
        "tab_ok": "OK ({count})",
        "tab_original": "оригинал",
        "msg_autostart_err": "Ошибка автозапуска",
        "msg_steam_missing_title": "Steam не найден",
        "msg_steam_missing": (
            "Не удалось найти папку Steam. Создайте пустой файл\n"
            ".cef-enable-remote-debugging\nв папке с steam.exe вручную и перезапустите Steam."
        ),
        "msg_debug_off_title": "Отладка выключена",
        "msg_debug_off": "Файл удалён:\n{path}\n\nПосле следующего перезапуска Steam режим отладки отключится.",
        "msg_no_perm_title": "Нет прав",
        "msg_no_perm_del": "Не удалось удалить файл:\n{path}\n\nЗапустите приложение от имени администратора или удалите файл вручную.",
        "msg_no_perm_add": (
            "Windows не дал создать файл:\n{path}\n\n"
            "Запустите start.bat от имени администратора (ПКМ → Запуск от имени администратора)\n"
            "или вручную создайте пустой файл .cef-enable-remote-debugging в папке Steam."
        ),
        "msg_debug_on_title": "Готово — перезапустите Steam",
        "msg_debug_on": (
            "Создан файл:\n{path}\n\n"
            "Теперь полностью закройте Steam (через меню Steam → Выход) и запустите его снова.\n"
            "Это приложение само подключится к Steam автоматически."
        ),
        "msg_cache_title": "Кэш очищен",
        "msg_cache_body": "Удалено сохранённых переводов: {count}",
        "msg_err_title": "Ошибка",
        "msg_startup_err_title": "Ошибка запуска Steam Auto Translator",
        "msg_startup_err_log": "Лог сохранён в: {path}",
    },
}


class SteamTranslatorApp:
    def __init__(self, root: tk.Tk, start_minimized: bool = False) -> None:
        self.root = root
        self.steam_dir = detect_steam_dir()
        self.flag_path = get_debug_flag_path(self.steam_dir)
        self.settings = load_settings()
        if self.settings.get("uiLang") not in ("en", "ru"):
            self.settings["uiLang"] = detect_default_ui_lang()

        self.root.title(self._t("window_title"))
        self.root.geometry("480x635")
        self.root.minsize(450, 580)
        self.root.configure(bg=BG_DARK)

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
        self._apply_ui_language()

        self.manager.start()
        self.root.protocol("WM_DELETE_WINDOW", self._on_close)
        if start_minimized:
            self.root.iconify()
        self._schedule_refresh()

    def _ui_lang(self) -> str:
        return "ru" if self.settings.get("uiLang") == "ru" else "en"

    def _t(self, key: str, **kwargs: object) -> str:
        text = UI_TEXT[self._ui_lang()].get(key, UI_TEXT["en"].get(key, key))
        return text.format(**kwargs) if kwargs else text

    def _lang_label(self, entry: tuple[str, str, str]) -> str:
        return entry[1] if self._ui_lang() == "ru" else entry[0]

    def _build_styles(self) -> None:
        style = ttk.Style(self.root)
        style.theme_use("clam")
        style.configure(
            "TCombobox",
            fieldbackground=BG_INPUT,
            background=BG_CARD,
            foreground=TEXT_MAIN,
            arrowcolor=ACCENT,
            bordercolor="#304860",
        )
        style.map(
            "TCombobox",
            fieldbackground=[("readonly", BG_INPUT)],
            selectbackground=[("readonly", BG_CARD)],
            selectforeground=[("readonly", TEXT_MAIN)],
        )

    def _build_ui(self) -> None:
        # Header
        header = tk.Frame(self.root, bg="#10151c", padx=16, pady=12)
        header.pack(fill="x")

        logo = tk.Label(header, text="T", bg=ACCENT_BTN, fg="#ffffff", font=("Segoe UI", 14, "bold"), width=2, height=1)
        logo.pack(side="left", padx=(0, 10))

        title_wrap = tk.Frame(header, bg="#10151c")
        title_wrap.pack(side="left", fill="x", expand=True)
        tk.Label(title_wrap, text="Steam Auto Translator", bg="#10151c", fg="#ffffff", font=("Segoe UI", 12, "bold")).pack(anchor="w")
        self.lbl_subtitle = tk.Label(title_wrap, text="", bg="#10151c", fg=TEXT_MUTED, font=("Segoe UI", 9))
        self.lbl_subtitle.pack(anchor="w")

        self.var_enabled = tk.BooleanVar()
        self.btn_master = tk.Checkbutton(
            header,
            text="",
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

        self.btn_ui_lang = tk.Button(
            header,
            text="EN",
            command=self._toggle_ui_language,
            bg="#2a475e",
            fg=TEXT_MAIN,
            activebackground="#375d7b",
            activeforeground="#ffffff",
            font=("Segoe UI", 8, "bold"),
            relief="flat",
            padx=8,
            pady=4,
            cursor="hand2",
        )
        self.btn_ui_lang.pack(side="right", padx=(0, 8))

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

        self.lbl_status = tk.Label(status_row, text="", bg=BG_CARD, fg=TEXT_MAIN, font=("Segoe UI", 10, "bold"))
        self.lbl_status.pack(side="left", anchor="w")

        self.lbl_steam_path = tk.Label(conn_card, text="", bg=BG_CARD, fg=TEXT_MUTED, font=("Segoe UI", 8))
        self.lbl_steam_path.pack(anchor="w", pady=(3, 6))

        self.lbl_hint = tk.Label(
            conn_card,
            text="",
            bg=BG_CARD,
            fg="#cbd8e3",
            font=("Segoe UI", 8),
            justify="left",
            wraplength=420,
        )
        self.lbl_hint.pack(anchor="w", pady=(0, 8))

        btn_row = tk.Frame(conn_card, bg=BG_CARD)
        btn_row.pack(fill="x")

        self.btn_debug_toggle = tk.Button(
            btn_row,
            text="",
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
            text="",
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

        self.lbl_from = tk.Label(lang_grid, text="", bg=BG_PANEL, fg=TEXT_MUTED, font=("Segoe UI", 8))
        self.lbl_from.grid(row=0, column=0, sticky="w", padx=(0, 6))
        self.lbl_to = tk.Label(lang_grid, text="", bg=BG_PANEL, fg=TEXT_MUTED, font=("Segoe UI", 8))
        self.lbl_to.grid(row=0, column=1, sticky="w", padx=(6, 0))

        self.cb_source = ttk.Combobox(lang_grid, state="readonly", font=("Segoe UI", 9))
        self.cb_source.grid(row=1, column=0, sticky="ew", padx=(0, 6), pady=(3, 0))
        self.cb_source.bind("<<ComboboxSelected>>", lambda _e: self._on_settings_changed())

        self.cb_target = ttk.Combobox(lang_grid, state="readonly", font=("Segoe UI", 9))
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

        self._option_checks: list[tuple[tk.Checkbutton, str]] = []
        for var, key, cmd in (
            (self.var_auto, "opt_auto", self._on_settings_changed),
            (self.var_skip_script, "opt_skip_script", self._on_settings_changed),
            (self.var_hover_orig, "opt_hover_orig", self._on_settings_changed),
            (self.var_attrs, "opt_attrs", self._on_settings_changed),
            (self.var_float_btn, "opt_float_btn", self._on_settings_changed),
            (self.var_client_ui, "opt_client_ui", self._on_settings_changed),
            (self.var_autostart, "opt_autostart", self._on_autostart_toggled),
        ):
            cb = tk.Checkbutton(
                opt_card,
                text="",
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
            )
            cb.pack(fill="x", pady=1)
            self._option_checks.append((cb, key))

        # Action Buttons
        actions = tk.Frame(body, bg=BG_DARK)
        actions.pack(fill="x", pady=(0, 10))
        actions.columnconfigure(0, weight=2)
        actions.columnconfigure(1, weight=1)
        actions.columnconfigure(2, weight=1)

        self.btn_translate_all = tk.Button(
            actions,
            text="",
            command=self.manager.translate_all,
            bg=ACCENT_BTN,
            fg="#ffffff",
            activebackground="#2bb0ff",
            activeforeground="#ffffff",
            font=("Segoe UI", 9, "bold"),
            relief="flat",
            pady=8,
            cursor="hand2",
        )
        self.btn_translate_all.grid(row=0, column=0, sticky="ew", padx=(0, 6))

        self.btn_original = tk.Button(
            actions,
            text="",
            command=self.manager.restore_all,
            bg="#2a475e",
            fg=TEXT_MAIN,
            activebackground="#375d7b",
            activeforeground="#ffffff",
            font=("Segoe UI", 9, "bold"),
            relief="flat",
            pady=8,
            cursor="hand2",
        )
        self.btn_original.grid(row=0, column=1, sticky="ew", padx=(0, 6))

        self.btn_clear_cache = tk.Button(
            actions,
            text="",
            command=self._clear_cache,
            bg=BG_PANEL,
            fg=TEXT_MUTED,
            activebackground="#2a475e",
            activeforeground="#ffffff",
            font=("Segoe UI", 8),
            relief="flat",
            pady=8,
            cursor="hand2",
        )
        self.btn_clear_cache.grid(row=0, column=2, sticky="ew")

        # Connected Tabs List
        tabs_card = tk.Frame(body, bg=BG_PANEL, padx=10, pady=8, highlightthickness=1, highlightbackground="#25364a")
        tabs_card.pack(fill="both", expand=True)

        tabs_header = tk.Frame(tabs_card, bg=BG_PANEL)
        tabs_header.pack(fill="x", pady=(0, 4))
        self.lbl_active_tabs = tk.Label(tabs_header, text="", bg=BG_PANEL, fg=TEXT_MUTED, font=("Segoe UI", 8, "bold"))
        self.lbl_active_tabs.pack(side="left")
        self.lbl_cache = tk.Label(tabs_header, text="", bg=BG_PANEL, fg=TEXT_MUTED, font=("Segoe UI", 8))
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

    def _apply_ui_language(self) -> None:
        self.root.title(self._t("window_title"))
        self.lbl_subtitle.config(text=self._t("subtitle"))
        self.btn_ui_lang.config(text="RU" if self._ui_lang() == "en" else "EN")
        self.lbl_steam_path.config(
            text=self._t("steam_dir", path=self.steam_dir) if self.steam_dir else self._t("steam_not_found")
        )
        self.btn_open_steam_dir.config(text=self._t("open_steam_dir"))
        self.lbl_from.config(text=self._t("from_lang"))
        self.lbl_to.config(text=self._t("to_lang"))

        src_idx = max(0, self.cb_source.current())
        tgt_idx = max(0, self.cb_target.current())
        self.cb_source.config(values=[self._lang_label(x) for x in SOURCE_LANGS])
        self.cb_target.config(values=[self._lang_label(x) for x in TARGET_LANGS])
        self.cb_source.current(src_idx)
        self.cb_target.current(tgt_idx)

        for cb, key in self._option_checks:
            cb.config(text=self._t(key))

        self.btn_translate_all.config(text=self._t("btn_translate_all"))
        self.btn_original.config(text=self._t("btn_original"))
        self.btn_clear_cache.config(text=self._t("btn_clear_cache"))
        self.lbl_active_tabs.config(text=self._t("active_tabs"))
        self._refresh_master_button()
        self._refresh_ui()

    def _toggle_ui_language(self) -> None:
        self.settings["uiLang"] = "ru" if self._ui_lang() == "en" else "en"
        save_settings(self.settings)
        self.manager.update_settings(self.settings)
        self._apply_ui_language()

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
        tgt = self.settings.get("targetLang", "en")
        self.cb_source.config(values=[self._lang_label(x) for x in SOURCE_LANGS])
        self.cb_target.config(values=[self._lang_label(x) for x in TARGET_LANGS])
        self.cb_source.current(next((i for i, x in enumerate(SOURCE_LANGS) if x[2] == src), 0))
        self.cb_target.current(next((i for i, x in enumerate(TARGET_LANGS) if x[2] == tgt), 0))
        self._refresh_master_button()

    def _refresh_master_button(self) -> None:
        if self.var_enabled.get():
            self.btn_master.config(text=self._t("on"), bg=GREEN, fg="#111111")
        else:
            self.btn_master.config(text=self._t("off"), bg="#3d4450", fg="#c7d5e0")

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
                "sourceLang": SOURCE_LANGS[max(0, self.cb_source.current())][2],
                "targetLang": TARGET_LANGS[max(0, self.cb_target.current())][2],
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
            messagebox.showerror(self._t("msg_autostart_err"), str(exc))

    def _toggle_debug_flag(self) -> None:
        if not self.flag_path:
            messagebox.showwarning(self._t("msg_steam_missing_title"), self._t("msg_steam_missing"))
            return

        if self.flag_path.exists():
            try:
                self.flag_path.unlink()
                messagebox.showinfo(self._t("msg_debug_off_title"), self._t("msg_debug_off", path=self.flag_path))
            except PermissionError:
                messagebox.showerror(self._t("msg_no_perm_title"), self._t("msg_no_perm_del", path=self.flag_path))
            except OSError as exc:
                messagebox.showerror(self._t("msg_err_title"), str(exc))
        else:
            try:
                self.flag_path.write_text("", encoding="utf-8")
                messagebox.showinfo(self._t("msg_debug_on_title"), self._t("msg_debug_on", path=self.flag_path))
            except PermissionError:
                messagebox.showerror(self._t("msg_no_perm_title"), self._t("msg_no_perm_add", path=self.flag_path))
            except OSError as exc:
                messagebox.showerror(self._t("msg_err_title"), str(exc))
        self._ui_dirty.set()

    def _open_steam_dir(self) -> None:
        if self.steam_dir and self.steam_dir.exists():
            os.startfile(str(self.steam_dir))

    def _clear_cache(self) -> None:
        removed = self.translator.clear_cache()
        self._ui_dirty.set()
        messagebox.showinfo(self._t("msg_cache_title"), self._t("msg_cache_body", count=removed))

    def _refresh_ui(self) -> None:
        snap = self.manager.get_snapshot()
        flag_exists = bool(self.flag_path and self.flag_path.exists())
        tabs = snap["tabs"]
        port = int(self.settings.get("cdpPort") or 8080)

        if snap["cdp_reachable"]:
            self.status_dot.itemconfig(self.status_dot_oval, fill=GREEN)
            self.lbl_status.config(text=self._t("status_connected", count=len(tabs)))
            self.lbl_hint.config(text=self._t("hint_connected", port=port))
        elif flag_exists:
            self.status_dot.itemconfig(self.status_dot_oval, fill=AMBER)
            self.lbl_status.config(text=self._t("status_flag_ready"))
            self.lbl_hint.config(text=self._t("hint_flag_ready", port=port))
        else:
            self.status_dot.itemconfig(self.status_dot_oval, fill=RED)
            self.lbl_status.config(text=self._t("status_need_flag"))
            self.lbl_hint.config(text=self._t("hint_need_flag"))

        self.btn_debug_toggle.config(
            text=self._t("disable_debug") if flag_exists else self._t("enable_debug")
        )
        self.lbl_cache.config(text=self._t("cache_label", count=snap["cache_size"]))

        self.tabs_list.delete(0, "end")
        if not tabs:
            self.tabs_list.insert(
                "end",
                self._t("no_tabs_connected") if snap["cdp_reachable"] else self._t("waiting_steam"),
            )
        else:
            for t in tabs:
                raw_url = t.get("url") or ""
                if raw_url.startswith("about:blank"):
                    short = f"{t.get('title') or 'Steam'} ({self._t('tab_client_suffix')})"[:40]
                else:
                    parsed = urllib.parse.urlparse(raw_url)
                    short = f"{parsed.hostname or ''}{parsed.path or ''}"[:40]
                if t.get("lastError"):
                    state = self._t("tab_error", err=t["lastError"])
                elif t.get("isTranslating"):
                    state = self._t("tab_translating", count=t.get("translatedCount", 0))
                elif t.get("isTranslatedMode"):
                    state = self._t("tab_ok", count=t.get("translatedCount", 0))
                else:
                    state = self._t("tab_original")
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
        ui = UI_TEXT[detect_default_ui_lang()]
        messagebox.showerror(
            ui["msg_startup_err_title"],
            f"{err_text}\n{ui['msg_startup_err_log'].format(path=log_path)}",
        )
        root.destroy()
        return
    root.mainloop()


if __name__ == "__main__":
    main()
