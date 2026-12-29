# Steam Auto Translator

**English** | [Русский](README.ru.md)

[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)
[![Platform: Windows](https://img.shields.io/badge/Platform-Windows%2010%2F11-0078D6.svg)](#requirements)
[![Python: 3.8+](https://img.shields.io/badge/Python-3.8%2B-3776AB.svg)](#requirements)
[![Dependencies: Zero](https://img.shields.io/badge/Dependencies-None-a4d007.svg)](#how-it-works)

A **zero-dependency Windows desktop utility** that automatically translates pages **directly inside the official Steam desktop client** — Store, Community, Reviews, Workshops, Forums, News, and Library modals.

No browser extensions. No `pip install`. No Steam binary patching. No VAC risk.

## Features

- **Translates inside the Steam desktop client** — attaches via Steam's built-in Chromium DevTools Protocol (CEF) port (`127.0.0.1:8080`) to Store/Community views as well as the main Steam client window (`about:blank?createflags=...`).
- **Safe & fully reversible** — Steam executables and files are never modified and VAC is not touched. Remote debugging is toggled via an empty `.cef-enable-remote-debugging` file in your Steam folder.
- **Automatic & dynamic translation** — translates newly opened pages, infinite-scroll reviews, comments, forums, and tab switches in real time (`MutationObserver`).
- **Smart exclusions** — skips prices, usernames, code blocks, links, numbers, the Library sidebar game list (so game titles stay original), and text already in your target language (e.g. Cyrillic when translating to RU/UK).
- **Rate-limit resilient (`HTTP 429`)** — uses native multi-`q` array batching via `clients5.google.com/translate_a/t?client=dict-chrome-ex` with automatic cooldown fallback to `translate.googleapis.com` and gentle request pacing.
- **Persistent local cache (`cache.json`)** — previously translated phrases load instantaneously with zero network requests.
- **One-click Original / Translate toggle** — from the desktop control panel or the compact floating pill inside Steam (with original text shown on hover).
- **Bilingual UI (English / Russian)** — automatically matches your Windows UI language, with an instant `EN / RU` toggle in the header.
- **Start with Windows (optional)** — starts minimized to the taskbar (`--minimized`) when enabled.
- **Free & anonymous** — no API keys, no Google account, and no billing required.

## Requirements

- Windows 10 or 11
- Python 3.8+ (with Tkinter, included in the standard Windows Python installer)
- Steam desktop client

## Quick Start

1. Download this repository (**Code → Download ZIP** and extract, or `git clone https://github.com/tachanka1991/steam-auto-translator.git`).
2. Run **`start.bat`** (or `SteamAutoTranslator.pyw`).
3. Click **Enable Steam Debugging** — this creates an empty `.cef-enable-remote-debugging` file inside your Steam folder.
   - If Windows denies write access to `Program Files (x86)\Steam`, right-click `start.bat` → **Run as administrator** once (or manually create an empty file named `.cef-enable-remote-debugging` in the folder containing `steam.exe`).
4. **Fully restart Steam** (`Steam → Exit`, then launch Steam again).
5. Once the status dot turns green (**Connected to Steam**), open any Store page, review section, forum, workshop, or Library news modal inside Steam — it translates automatically.

## Disabling / Uninstalling

1. Click **Disable Steam Debugging** in the app (deletes `.cef-enable-remote-debugging`), then restart Steam.
2. Uncheck **Start with Windows** if enabled.
3. Delete the folder.

## How It Works

| File | Purpose |
| --- | --- |
| `SteamAutoTranslator.pyw` | Steam-themed Tkinter GUI (EN/RU UI), Steam debug flag toggle, Windows autostart, and live tab list. |
| `translator_core.py` | Steam folder detection, pure-stdlib RFC 6455 WebSocket/CDP client (`SimpleWSClient`), tab manager (`SteamCDPManager`), and batched Google Translate client with fallback & disk cache. |
| `injected.js` | Injected DOM translator communicating over CDP `Runtime.addBinding` (bypasses Steam page CSP cleanly), prioritizing visible viewport nodes and preserving originals for lossless restore. |
| `start.bat` | Launches the GUI without a console window using any installed `pyw` / `pythonw`. |

## Privacy & Billing FAQ

- **Does this touch my Google account or bill me?** No. There is no account, no API key, and no payment method anywhere in the code. Requests use the anonymous Google Translate endpoint used by browser translators.
- **What leaves my PC?** Communication with Steam is strictly local (`127.0.0.1:8080`). Only new untranslated text snippets are sent to Google Translate. Already-translated strings are served from your local `cache.json`.
- **Will Steam or VAC ban me?** Steam files are never patched and no game process memory is ever accessed. It only uses Chromium's standard `.cef-enable-remote-debugging` flag for Steam's UI views.

## License

[MIT](LICENSE)
