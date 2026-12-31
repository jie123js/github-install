import argparse
import hmac
import json
import mimetypes
import os
import queue
import secrets
import sys
import threading
import urllib.parse
import webbrowser
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Dict, Tuple

from backend import db, github_client, installer, system_env, translator
from backend.paths import get_bundle_dir

BASE_DIR = get_bundle_dir()
STATIC_DIR = BASE_DIR / "static"

# Per-session cryptographic CSRF / API token (injected into index.html for same-origin UI only)
SESSION_TOKEN = os.environ.get("GITSTORE_SESSION_TOKEN") or secrets.token_urlsafe(32)


class GitStoreHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, format: str, *args: Any) -> None:
        # Clean concise console log (guard stdout for --noconsole / pythonw mode)
        if sys.stdout is not None and args and str(args[0]).startswith(("GET /api/", "POST /api/", "DELETE /api/")):
            try:
                print(f"[API] {args[0]} -> {args[1]}")
            except Exception:
                pass

    def _send_json(self, payload: Any, status: int = 200) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        self.wfile.write(body)

    def _verify_local_auth(self) -> bool:
        """Prevent cross-site CSRF attacks from malicious web pages targeting localhost."""
        origin = (self.headers.get("Origin") or "").strip()
        if origin:
            parsed = urllib.parse.urlparse(origin)
            if parsed.hostname not in ("127.0.0.1", "localhost"):
                return False
        referer = (self.headers.get("Referer") or "").strip()
        if referer and not origin:
            parsed_ref = urllib.parse.urlparse(referer)
            if parsed_ref.hostname not in ("127.0.0.1", "localhost"):
                return False
        token = (self.headers.get("X-GitStore-Token") or "").strip()
        return bool(token) and hmac.compare_digest(token, SESSION_TOKEN)

    def _read_json_body(self) -> Dict[str, Any]:
        length = int(self.headers.get("Content-Length") or 0)
        if length <= 0:
            return {}
        raw = self.rfile.read(min(length, 2 * 1024 * 1024))
        try:
            return json.loads(raw.decode("utf-8"))
        except Exception:
            return {}

    def _serve_static(self, req_path: str) -> None:
        rel = req_path.lstrip("/") or "index.html"
        target = (STATIC_DIR / rel).resolve()
        try:
            target.relative_to(STATIC_DIR.resolve())
        except ValueError:
            self.send_error(HTTPStatus.FORBIDDEN)
            return

        if not target.exists() or target.is_dir():
            target = STATIC_DIR / "index.html"
        if not target.exists():
            self.send_error(HTTPStatus.NOT_FOUND, "Frontend files missing")
            return

        data = target.read_bytes()
        ctype, _ = mimetypes.guess_type(str(target))
        if not ctype:
            ctype = "application/octet-stream"
        if ctype.startswith(("text/", "application/javascript")):
            ctype += "; charset=utf-8"

        # Inject per-session anti-CSRF token into index.html (never cached)
        is_index = target.name.lower() == "index.html"
        if is_index:
            html_txt = data.decode("utf-8", errors="ignore")
            meta_tag = f'<meta name="gitstore-token" content="{SESSION_TOKEN}" />\n</head>'
            if "</head>" in html_txt:
                html_txt = html_txt.replace("</head>", meta_tag, 1)
            data = html_txt.encode("utf-8")

        self.send_response(HTTPStatus.OK)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "DENY")
        if is_index:
            self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(data)

    def _handle_sse_task(self, task_id: str) -> None:
        task = installer.get_task(task_id)
        if not task:
            self._send_json({"error": "任务不存在"}, status=404)
            return

        self.send_response(HTTPStatus.OK)
        self.send_header("Content-Type", "text/event-stream; charset=utf-8")
        self.send_header("Cache-Control", "no-cache")
        self.send_header("Connection", "keep-alive")
        self.end_headers()

        def write_event(data_obj: Dict[str, Any]) -> bool:
            try:
                chunk = f"data: {json.dumps(data_obj, ensure_ascii=False)}\n\n".encode("utf-8")
                self.wfile.write(chunk)
                self.wfile.flush()
                return True
            except Exception:
                return False

        # Send initial snapshot first
        snap = task.to_dict()
        if not write_event({"type": "snapshot", **snap}):
            return
        if snap["status"] in ("success", "failed", "cancelled"):
            return

        sub = task.subscribe()
        try:
            while True:
                try:
                    ev = sub.get(timeout=15.0)
                    if not write_event({"type": "update", **ev}):
                        break
                    if ev["status"] in ("success", "failed", "cancelled"):
                        break
                except queue.Empty:
                    try:
                        self.wfile.write(b": keepalive\n\n")
                        self.wfile.flush()
                    except Exception:
                        break
        finally:
            task.unsubscribe(sub)

    def do_GET(self) -> None:
        parsed = urllib.parse.urlparse(self.path)
        path = parsed.path
        qs = urllib.parse.parse_qs(parsed.query)
        q1 = lambda k, default="": (qs.get(k) or [default])[0]

        try:
            if path == "/api/health":
                return self._send_json({"ok": True, "app": "GitStore"})

            if path == "/api/env":
                refresh = q1("refresh") == "1"
                return self._send_json(system_env.detect_environment(force_refresh=refresh))

            if path == "/api/rankings":
                period = q1("period", "curated")
                language = q1("language", "")
                category = q1("category", "all")
                sort = q1("sort", "stars")
                page = max(1, int(q1("page", "1") or "1"))
                lang = q1("lang", db.get_settings().get("ui_lang", "zh-CN"))
                return self._send_json(github_client.get_rankings(period=period, language=language, category=category, sort=sort, page=page, target_lang=lang))

            if path == "/api/search":
                query = q1("q", "")
                language = q1("language", "")
                category = q1("category", "all")
                sort = q1("sort", "stars")
                page = max(1, int(q1("page", "1") or "1"))
                lang = q1("lang", db.get_settings().get("ui_lang", "zh-CN"))
                return self._send_json(github_client.search_repositories(query=query, language=language, category=category, sort=sort, page=page, target_lang=lang))

            if path == "/api/repo/analyze":
                repo = q1("repo", "").strip()
                if not repo:
                    return self._send_json({"error": "缺少 repo 参数"}, status=400)
                lang = q1("lang", db.get_settings().get("ui_lang", "zh-CN"))
                return self._send_json(github_client.analyze_repository(repo, target_lang=lang))

            if path == "/api/repo/script":
                repo = q1("repo", "").strip()
                os_type = q1("os", "windows")
                res = installer.generate_install_script(repo, os_type=os_type)
                if res.get("error"):
                    return self._send_json(res, status=400)
                if q1("download") == "1":
                    content = res["content"].encode("utf-8")
                    self.send_response(HTTPStatus.OK)
                    self.send_header("Content-Type", "application/octet-stream")
                    self.send_header("Content-Disposition", f'attachment; filename="{res["filename"]}"')
                    self.send_header("Content-Length", str(len(content)))
                    self.end_headers()
                    self.wfile.write(content)
                    return
                return self._send_json(res)

            if path.startswith("/api/tasks/") and path.endswith("/stream"):
                task_id = path.split("/")[3]
                return self._handle_sse_task(task_id)

            if path.startswith("/api/tasks/"):
                task_id = path.split("/")[3]
                task = installer.get_task(task_id)
                if not task:
                    return self._send_json({"error": "任务不存在"}, status=404)
                return self._send_json(task.to_dict())

            if path == "/api/installed":
                return self._send_json({"items": installer.list_apps_with_runtime()})

            if path == "/api/installed/check-updates":
                return self._send_json(installer.check_installed_updates())

            if path.startswith("/api/batch/"):
                batch_id = path.split("/")[3]
                b = installer.get_batch_status(batch_id)
                if not b:
                    return self._send_json({"error": "批量任务不存在"}, status=404)
                return self._send_json(b)

            if path == "/api/settings":
                return self._send_json(db.get_settings())

            if path == "/api/votes":
                return self._send_json({"items": db.list_recipe_votes()})

            if path == "/api/bookmarks":
                return self._send_json({"items": db.list_bookmarks()})

            if path == "/api/collections":
                # 8 rich curated packs for beginners, creators, self-hosters & GitHub power users
                collections = [
                    {
                        "id": "ai-starter",
                        "title": "2026 本地 AI 装机全家桶",
                        "subtitle": "零费用离线跑 DeepSeek + Cherry Studio / Open WebUI + 私人知识库 + AI 绘图配音",
                        "badge": "人气最高",
                        "accent": "from-indigo",
                        "repos": ["ollama/ollama", "CherryHQ/cherry-studio", "Mintplex-Labs/anything-llm", "janhq/jan", "open-webui/open-webui", "comfyanonymous/ComfyUI", "2noise/ChatTTS"],
                    },
                    {
                        "id": "office-boost",
                        "title": "打工人效率翻倍神器榜",
                        "subtitle": "微软官方神器 + 局域网秒传文件 + 空格预览 + 免费 PDF + 思源/AppFlowy 笔记",
                        "badge": "小白必装",
                        "accent": "from-emerald",
                        "repos": ["microsoft/PowerToys", "localsend/localsend", "QL-Win/QuickLook", "Flow-Launcher/Flow.Launcher", "siyuan-note/siyuan", "AppFlowy-IO/AppFlowy", "microsoft/markitdown"],
                    },
                    {
                        "id": "geek-terminal",
                        "title": "GitHub 老鸟极客终端 & 开发套件",
                        "subtitle": "Rust 终端三件套 (rg/fzf/bat/yazi) + Lazygit + WezTerm + Bruno + DBeaver + DevToys",
                        "badge": "老鸟挚爱",
                        "accent": "from-cyan",
                        "repos": ["jesseduffield/lazygit", "BurntSushi/ripgrep", "junegunn/fzf", "sharkdp/bat", "sxyazi/yazi", "wezterm/wezterm", "usebruno/bruno", "dbeaver/dbeaver", "DevToys-app/DevToys"],
                    },
                    {
                        "id": "creator-media",
                        "title": "自媒体 & 设计剪辑全免费全家桶",
                        "subtitle": "无水印 OBS 录屏 + 1秒无损剪辑 + AI 无损放大 + 离线 AI 抠图 + 流程图 Draw.io",
                        "badge": "创作者必备",
                        "accent": "from-amber",
                        "repos": ["obsproject/obs-studio", "mifi/lossless-cut", "HandBrake/HandBrake", "NickeManarin/ScreenToGif", "upscayl/upscayl", "danielgatis/rembg", "ShareX/ShareX", "jgraph/drawio-desktop"],
                    },
                    {
                        "id": "selfhost-pro",
                        "title": "个人云盘、NAS 与自动化工作站",
                        "subtitle": "AList 聚合网盘 + Immich 私有 AI 相册 + Memos + Uptime Kuma + Dify + n8n",
                        "badge": "NAS 极客",
                        "accent": "from-indigo",
                        "repos": ["alist-org/alist", "immich-app/immich", "usememos/memos", "filebrowser/filebrowser", "louislam/uptime-kuma", "langgenius/dify", "n8n-io/n8n", "fatedier/frp"],
                    },
                    {
                        "id": "browser-must",
                        "title": "浏览器必装四大神级开源插件",
                        "subtitle": "全网去广告 + 沉浸式双语翻译 + 护眼暗黑模式 + Refined GitHub 老鸟增强",
                        "badge": "上网提效",
                        "accent": "from-emerald",
                        "repos": ["gorhill/uBlock", "immersive-translate/immersive-translate", "darkreader/darkreader", "refined-github/refined-github"],
                    },
                    {
                        "id": "privacy-shield",
                        "title": "隐私安全、密码防线与高速下载",
                        "subtitle": "KeePassXC/Bitwarden 密码库 + Ente 2FA + 网盘加密 + P2P 同步 + 纯净下载器",
                        "badge": "安全防线",
                        "accent": "from-amber",
                        "repos": ["keepassxreboot/keepassxc", "bitwarden/clients", "cryptomator/cryptomator", "ente-io/ente", "bleachbit/bleachbit", "syncthing/syncthing", "agalwood/Motrix", "GopeedLab/gopeed"],
                    },
                    {
                        "id": "instant-try",
                        "title": "5 秒极速体验区（轻量免显卡）",
                        "subtitle": "超小体积绿色单文件或轻沙箱，不挑硬件不需要 Docker，点一下立即感受丝滑安装",
                        "badge": "新手推荐",
                        "accent": "from-cyan",
                        "repos": ["Textualize/rich-cli", "httpie/cli", "yt-dlp/yt-dlp", "rustdesk/rustdesk", "flameshot-org/flameshot", "notepad-plus-plus/notepad-plus-plus", "ventoy/Ventoy"],
                    },
                ]
                return self._send_json({"items": collections})

            return self._serve_static(path)
        except Exception as e:
            return self._send_json({"error": f"服务器内部错误: {e}"}, status=500)

    def do_POST(self) -> None:
        if not self._verify_local_auth():
            return self._send_json({"error": "安全校验失败：缺少有效的本地会话令牌 (CSRF 保护已拦截)"}, status=403)

        parsed = urllib.parse.urlparse(self.path)
        path = parsed.path
        body = self._read_json_body()

        try:
            if path == "/api/batch-install":
                repos = body.get("repos") if isinstance(body.get("repos"), list) else []
                if not repos:
                    return self._send_json({"error": "缺少要批量安装的仓库列表"}, status=400)
                return self._send_json(installer.start_batch_install(repos))

            if path.startswith("/api/batch/") and path.endswith("/cancel"):
                batch_id = path.split("/")[3]
                return self._send_json(installer.cancel_batch_install(batch_id))
            if path == "/api/install":
                repo = str(body.get("repo") or "").strip()
                if not repo:
                    return self._send_json({"error": "缺少 repo 参数"}, status=400)
                env_vars = body.get("env") if isinstance(body.get("env"), dict) else {}
                preferred_asset = body.get("asset") if isinstance(body.get("asset"), dict) else None
                task = installer.start_install_task(repo, env_vars=env_vars, preferred_asset=preferred_asset)
                return self._send_json({"task_id": task.task_id, "status": task.status})

            if path.startswith("/api/tasks/") and path.endswith("/cancel"):
                task_id = path.split("/")[3]
                task = installer.get_task(task_id)
                if task:
                    task.cancel()
                return self._send_json({"ok": True})

            if path == "/api/installed/start":
                app_id = str(body.get("app_id") or "")
                return self._send_json(installer.start_installed_app(app_id))

            if path == "/api/installed/stop":
                app_id = str(body.get("app_id") or "")
                return self._send_json(installer.stop_installed_app(app_id))

            if path == "/api/installed/stop-all":
                return self._send_json(installer.stop_all_running_apps())

            if path == "/api/installed/open-root":
                return self._send_json(installer.open_install_root_folder())

            if path == "/api/installed/uninstall":
                app_id = str(body.get("app_id") or "")
                return self._send_json(installer.uninstall_installed_app(app_id))

            if path == "/api/installed/open":
                app_id = str(body.get("app_id") or "")
                return self._send_json(installer.open_app_folder(app_id))

            if path == "/api/installed/open-env":
                app_id = str(body.get("app_id") or "")
                return self._send_json(installer.open_app_env_file(app_id))

            if path == "/api/installed/terminal":
                app_id = str(body.get("app_id") or "")
                return self._send_json(installer.open_app_terminal(app_id))

            if path == "/api/installed/shortcut":
                app_id = str(body.get("app_id") or "")
                return self._send_json(installer.create_desktop_shortcut(app_id))

            if path == "/api/installed/update":
                app_id = str(body.get("app_id") or "")
                if not app_id:
                    return self._send_json({"error": "缺少 app_id"}, status=400)
                task = installer.start_update_task(app_id)
                return self._send_json({"task_id": task.task_id, "status": task.status})

            if path == "/api/installed/build":
                app_id = str(body.get("app_id") or "")
                if not app_id:
                    return self._send_json({"error": "缺少 app_id"}, status=400)
                task = installer.start_build_app_task(app_id)
                return self._send_json({"task_id": task.task_id, "status": task.status})

            if path == "/api/installed/trial-extension":
                app_id = str(body.get("app_id") or "")
                return self._send_json(installer.launch_extension_trial(app_id))

            if path == "/api/deps/install":
                dep_id = str(body.get("dep_id") or "").strip()
                if not dep_id:
                    return self._send_json({"error": "缺少 dep_id"}, status=400)
                task = installer.start_dep_install_task(dep_id)
                return self._send_json({"task_id": task.task_id, "status": task.status})

            if path == "/api/diagnose":
                logs = str(body.get("logs") or "")
                return self._send_json(installer.diagnose_log(logs))

            if path == "/api/settings":
                return self._send_json(db.update_settings(body))

            if path == "/api/translate":
                text = str(body.get("text") or "")
                lang = str(body.get("lang") or db.get_settings().get("ui_lang", "zh-CN"))
                is_long = bool(body.get("long", False))
                if not text.strip():
                    return self._send_json({"translated": "", "changed": False})
                if is_long or len(text) > 500:
                    res, changed = translator.translate_long_text(text, target_lang=lang)
                else:
                    res, changed = translator.translate_text(text, target_lang=lang, force=True)
                return self._send_json({"translated": res, "changed": changed, "lang": translator.normalize_lang(lang)})

            if path == "/api/feedback":
                repo = str(body.get("repo") or "").strip()
                success = bool(body.get("success", True))
                note = str(body.get("note") or "")
                os_name = system_env.detect_environment()["os"]
                if not repo:
                    return self._send_json({"error": "缺少 repo"}, status=400)
                return self._send_json(db.add_feedback(repo, os_name, success, note))

            if path == "/api/votes":
                repo = str(body.get("repo") or "").strip()
                parsed_repo = github_client.parse_github_repo_input(repo) or repo
                if "/" not in parsed_repo:
                    return self._send_json({"error": "请输入正确的 GitHub 仓库名，例如 owner/repo 或完整链接"}, status=400)
                res = db.vote_recipe_request(
                    parsed_repo,
                    name=str(body.get("name") or ""),
                    description=str(body.get("description") or ""),
                    stars=int(body.get("stars") or 0),
                )
                return self._send_json(res)

            if path == "/api/bookmarks/toggle":
                repo = str(body.get("repo") or "").strip()
                meta = body.get("meta") if isinstance(body.get("meta"), dict) else None
                if not repo:
                    return self._send_json({"error": "缺少 repo"}, status=400)
                return self._send_json(db.toggle_bookmark(repo, meta=meta))

            if path == "/api/bookmarks/batch":
                items = body.get("items") if isinstance(body.get("items"), list) else []
                return self._send_json(db.batch_add_bookmarks(items))

            if path == "/api/open-url":
                url = str(body.get("url") or "").strip()
                parsed_url = urllib.parse.urlparse(url)
                if parsed_url.scheme not in ("http", "https") or not parsed_url.netloc:
                    return self._send_json({"error": "仅允许打开 http/https 链接"}, status=400)
                webbrowser.open(url)
                return self._send_json({"ok": True, "url": url})

            return self._send_json({"error": "未知接口"}, status=404)
        except Exception as e:
            return self._send_json({"error": f"处理请求失败: {e}"}, status=500)


def create_server(host: str = "127.0.0.1", port: int = 8765) -> Tuple[ThreadingHTTPServer, int]:
    db.init_db()
    # Warm up hardware/environment detection in background
    threading.Thread(target=system_env.detect_environment, daemon=True).start()
    server = ThreadingHTTPServer((host, port), GitStoreHandler)
    actual_port = int(server.server_address[1])
    return server, actual_port


def run_server(host: str = "127.0.0.1", port: int = 8765, open_browser: bool = False) -> None:
    server, actual_port = create_server(host=host, port=port)
    url = f"http://{host}:{actual_port}"
    if sys.stdout is not None:
        try:
            print("=" * 56)
            print("  GitStore 开源一键装 已启动！")
            print(f"  访问地址: {url}")
            print("  按 Ctrl+C 停止服务")
            print("=" * 56)
        except Exception:
            pass

    if open_browser:
        threading.Timer(0.8, lambda: webbrowser.open(url)).start()

    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\n正在关闭 GitStore 服务...")
    finally:
        server.server_close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="GitStore - GitHub 开源宝藏发现与一键安装平台")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--open", action="store_true", help="启动后自动打开浏览器")
    args = parser.parse_args()
    run_server(host=args.host, port=args.port, open_browser=args.open)
