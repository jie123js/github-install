<p align="center">
  <a href="./README.md">简体中文</a> · <b>English</b> · <a href="./README.zh-TW.md">繁體中文</a> · <a href="./README.ja.md">日本語</a> · <a href="./README.ko.md">한국어</a>
</p>

# GitStore · One-Click Open-Source App Store

Turn GitHub into an App Store-like open-source discovery and installer experience: full-site search, daily/weekly/monthly trending rankings, multi-language auto-translation, smart install-strategy detection, isolated directory/venv one-click installation, unified app management, shareable poster generation, and a native desktop GUI client (packable into a standalone Windows `.exe` with no Python required).

## Key Features

### 1. Discovery, Rankings & Curated Library
- **68 verified curated apps × 10 categories**: AI & LLM (8), Productivity (8), Self-Hosted (7), Media (7), Design (6), DevTools (12), System (6), Network (5), Browser Extensions (4), Privacy & Security (5).
- **5 live ranking views**: Official Curated, Daily Trending, Weekly Hot, Monthly Trends, and All-Time Stars — with pagination and sorting by Stars / Recently Updated / Forks.
- **8 starter collections**: Ready-to-use scenario bundles with one-click bookmarking or batch install queue.
- **Smart search & direct repo links**: Supports natural-language intent search (including Chinese queries) and pasting any `https://github.com/owner/repo` URL for instant installation analysis.

### 2. Smart Multi-Type Detection & Guided Installs
- **Release binaries (strict OS + CPU architecture filtering)**: Token-bounded matching and hard rejection of incompatible CPU architectures (prevents downloading `ARM64` binaries on `AMD64`/`x86_64` PCs, and fixes false substring matches such as `suse` inside `PowerToysUserSetup`). Prefers complete `.zip` archives over bare executables missing companion folders.
- **Adaptive install strategies**:
  - Portable green archives / official installers / Winget
  - Python source & packages (isolated `.venv`, never pollutes system Python)
  - Node.js apps & **MCP / CLI tools**: automatically detects `mcp.json`, `mcpName`, and `bin` entries; **prefers pre-built published npm packages** (`--ignore-scripts` to avoid `.nvmrc` locks and hanging `prebuild-install` hooks), supports one-click builds (`POST /api/installed/build`), and renders ready-to-copy `mcp.json` configs (for Cursor / Claude Code / Antigravity) plus beginner terminal guides inside the Installed card
  - Docker & Docker Compose
  - Browser extensions (auto-locates `manifest.json`, supports `--load-extension` isolated trial window and store links)
  - VS Code extensions (`.vsix` auto-installed via `code --install-extension`)
  - Tampermonkey userscripts (`.user.js`)
- **SSE live terminal & script export**: Real-time progress bar, steps, streaming logs, and mid-run cancellation; export standalone Windows `.bat` / macOS & Linux `.sh` install scripts.

### 3. Security & Reliability
- **Direct GitHub SHA-256 verification**: After downloading through a mirror, verifies against official GitHub checksum assets; deletes the file and aborts on mismatch.
- **Local CSRF protection with seamless token refresh**: Generates a per-session random `SESSION_TOKEN` injected into `index.html`; all `POST` endpoints enforce `X-GitStore-Token` and same-origin `Origin`/`Referer`, with `X-Frame-Options: DENY` and `X-Content-Type-Options: nosniff`. After a server restart, open tabs silently refresh their token on `403` and retry once.
- **Fault tolerance, multi-version takeover & path self-healing**:
  - Cross-platform default install root (`~/GitStoreApps`) that auto-heals invalid/missing drives;
  - Multi-path tool detection picks the highest installed Node.js/npm version (automatically bypassing shadowed older `nvm` binaries and prepending the winning `PATH` for child processes); refreshes Windows Registry `PATH` on demand without restarting;
  - Recognizes Winget "already up to date" exit codes (e.g. `2316632107`) as success with friendly guidance;
  - Automatic free-port switching for Web apps; toggleable mirrors with direct GitHub fallback; rate-limit-free Releases web fallback when GitHub REST API hits `403`.
- **Honest isolation boundaries**: Portable zips and Python `.venv` environments stay isolated inside their app folder; Winget and system installers follow standard OS installation paths and invoke the corresponding uninstallers (`winget uninstall` / `docker rm -f` / `docker compose down`) on removal.

### 4. Multi-Language Auto-Translation
- Real-time UI switching across **简体中文, 繁體中文, English, 日本語, 한국어**.
- Batch translation (Google Translate + MyMemory fallback, optional OpenAI-compatible LLM) with permanent SQLite cache and one-click full README translation.

### 5. Productivity Tools for Beginners & Power Users
- **"Ready on this PC" filter & Hardware Check**: Detects OS, CPU arch, RAM, physical GPU/VRAM (ignoring virtual adapters), Chrome/Edge, and `git` / `python` / `node` / `docker` / `winget` / `vscode` / `ffmpeg` — with one-click Winget dependency install.
- **Side-by-side comparison, bookmarks & recently viewed**.
- **Stack JSON export/import & persistent batch install queue** with auto-retry and cancel support.
- **Unified Installed Manager**: Start / stop / stop-all, PID recovery across restarts, update check, desktop shortcuts, pre-activated terminal, `.env` editor.
- **Fast first-paint & smooth loading transitions**: Non-blocking background environment warmup (`get_environment_fast()` + lock deduplication) drops cold curated listing load from ~12s to <1s, paired with a top animated progress bar, dark/light shimmer skeleton cards, and card fade-in animations.
- **GBK/UTF-8 console decoding & smart diagnostics**: Correctly decodes Chinese Windows console errors and accurately diagnoses arch mismatch, port conflicts, missing Python modules, outdated Node, `.nvmrc` locks, unbuilt source runtimes, missing `package.json`, Winget already-latest codes, timeouts, missing VC++ runtimes, and missing companion assets.
- **Extras**: HTML5 Canvas poster generator (3:4 & 16:9), dark/light theme, keyboard shortcuts (`/` to search, `Esc` to close).

---

## Quick Start

### Option 1: Native Desktop GUI (Recommended, No Console Window)
1. Install desktop dependencies:
   ```bash
   pip install -r requirements-desktop.txt
   ```
2. On **Windows**, double-click `start_gui.bat` or run:
   ```bash
   python desktop.py
   ```
   - Powered by `pywebview` (Edge WebView2 on Windows) with auto free-port selection and persistent storage;
   - External links open in your default system browser; closing the window cleanly stops the backend;
   - Falls back gracefully to browser mode if `pywebview` is not installed.

### Option 2: Standalone Windows `.exe` (No Python Required)
- Run `build_exe.bat` to build `dist\GitStore\GitStore.exe` (zip and share the whole `dist\GitStore` folder).
- Packaged builds store runtime DB, cache, and WebView data under `%LOCALAPPDATA%\GitStore`, keeping bundled assets read-only and clean.

### Option 3: Zero-Dependency Browser Mode
Pure Python 3 standard-library backend + zero-build frontend:
- **Windows**: double-click `start.bat` or run `python server.py --port 8765 --open`.
- **macOS / Linux**: run `./start.sh` or `python3 server.py --port 8765 --open`.

Then open `http://127.0.0.1:8765`.

---

## Project Structure

```text
.
├── desktop.py                 # Native desktop GUI launcher (pywebview + auto free-port + --smoke-test)
├── server.py                  # Zero-dependency Python HTTP/SSE backend & CSRF auth
├── backend/
│   ├── paths.py               # Dev / PyInstaller frozen path & system Python discovery
│   ├── db.py                  # SQLite persistence & cross-platform install root self-healing
│   ├── github_client.py       # Rankings, search, OS/arch hard-filtered asset scoring & classification
│   ├── installer.py           # Multi-strategy installer, SHA-256, batch queue, runtime & diagnostics
│   ├── system_env.py          # Hardware/tool detection, multi-version Node takeover & compatibility
│   └── translator.py          # Multi-language batch translation & SQLite cache
├── static/                    # Zero-build SPA (index.html / css / js)
├── data/
│   └── recipes.json           # 68 verified curated app recipes
├── scripts/make_icon.py       # Multi-size icon generator
├── assets/gitstore.ico        # Windows app icon
├── tests/test_core.py         # Core unit tests
├── requirements-desktop.txt   # Desktop & packaging deps (pywebview / pyinstaller)
├── gitstore.spec              # PyInstaller spec
├── build_exe.bat              # One-click Windows .exe build script
├── start_gui.bat              # Windows GUI launcher
├── start.bat                  # Windows browser launcher
└── start.sh                   # macOS / Linux browser launcher
```

---

## Development & Testing

```bash
# Run core unit tests (16 tests)
python -m unittest discover -s tests -v

# Headless desktop smoke test (also works as GitStore.exe --smoke-test --smoke-out report.json)
python desktop.py --smoke-test
```

---

## Changelog

### 2026-12-31
- **5-language documentation**: Added full README translations for `English`, `繁體中文`, `日本語`, and `한국어` with a unified top language switcher bar.
- **Fast first-paint & loading transitions**: Added `get_environment_fast()` background warmup with lock deduplication (<1s cold curated load vs ~12s before), top gradient progress bar, dark/light shimmer skeletons, and context-aware status hints.
- **MCP / CLI detection & pre-built npm packages**: Honest pre-install labels; prefers pre-built published npm packages (`--ignore-scripts` to avoid hung `prebuild-install` scripts) with automatic `.nvmrc` fallback; added one-click Build (`POST /api/installed/build`), copyable `mcp.json` snippets, terminal example commands, and 4-step beginner usage guides.
- **Multi-version Node.js auto-takeover & Winget polish**: Automatically picks the highest installed Node/npm version bypassing older `nvm` entries, refreshes Windows Registry `PATH`, and treats Winget already-up-to-date exit codes (`2316632107`) as success.
- **Reliability & security fixes**: Seamless CSRF token refresh on server restart, fixed `start_installed_app` working-directory override, fixed `2026` year false-positive in Node diagnosis, fixed modal stuck-at-10% error UI, and fixed desktop external link `apiPost` call.
- **Tests**: Expanded unit tests from 10 to 16 (all passing).

---

## Disclaimer

GitStore is an open-source discovery and local installation helper. All apps and source code come from third-party GitHub repositories. While GitStore verifies official SHA-256 checksums when provided and enforces local CSRF protections, please review third-party projects before running installers or executables.
