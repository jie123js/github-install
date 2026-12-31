"""GitStore native desktop GUI launcher (pywebview + Edge WebView2)."""
import argparse
import inspect
import json
import platform
import socket
import sys
import threading
import time
import urllib.request
import webbrowser
from pathlib import Path

import server
from backend import db, installer
from backend.paths import get_user_data_dir, is_frozen


def _safe_print(msg: str) -> None:
    if sys.stdout is not None:
        try:
            print(msg, flush=True)
        except Exception:
            pass


def _wait_for_port(host: str, port: int, timeout: float = 3.0) -> bool:
    deadline = time.time() + timeout
    while time.time() < deadline:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            s.settimeout(0.2)
            if s.connect_ex((host, port)) == 0:
                return True
        time.sleep(0.05)
    return False


def _run_smoke_test(host: str, target_port: int, smoke_out: str = "") -> int:
    report = {
        "ok": False,
        "frozen": is_frozen(),
        "webview_available": False,
        "http_status": 0,
        "token_injected": False,
        "recipes_count": 0,
        "db_path": str(db.DB_PATH),
        "user_data_dir": str(get_user_data_dir()),
        "error": "",
    }
    httpd = None
    try:
        try:
            import webview  # noqa: F401
            report["webview_available"] = True
        except Exception as e:
            report["error"] = f"webview import failed: {e}"

        httpd, actual_port = server.create_server(host=host, port=target_port)
        t = threading.Thread(target=httpd.serve_forever, daemon=True)
        t.start()
        _wait_for_port(host, actual_port, timeout=3.0)

        base = f"http://{host}:{actual_port}"
        with urllib.request.urlopen(base + "/", timeout=5) as resp:
            html = resp.read().decode("utf-8", errors="ignore")
            report["http_status"] = resp.status
            report["token_injected"] = f'content="{server.SESSION_TOKEN}"' in html

        with urllib.request.urlopen(base + "/api/rankings?period=curated&page=1", timeout=10) as resp:
            data = json.loads(resp.read().decode("utf-8"))
            items = data.get("items") or []
            from backend import github_client
            report["api_page_items"] = len(items)
            report["recipes_count"] = len(github_client.load_recipes())

        db_resolved = Path(db.DB_PATH).resolve()
        ud_resolved = get_user_data_dir().resolve()
        in_user_dir = False
        try:
            db_resolved.relative_to(ud_resolved)
            in_user_dir = True
        except ValueError:
            in_user_dir = False
        report["db_in_user_data_dir"] = in_user_dir

        if is_frozen() and hasattr(sys, "_MEIPASS"):
            meipass = Path(sys._MEIPASS).resolve()
            try:
                db_resolved.relative_to(meipass)
                report["db_in_meipass"] = True
            except ValueError:
                report["db_in_meipass"] = False
        else:
            report["db_in_meipass"] = False

        report["ok"] = bool(
            report["webview_available"]
            and report["http_status"] == 200
            and report["token_injected"]
            and report["recipes_count"] >= 60
            and report["db_in_user_data_dir"]
            and not report["db_in_meipass"]
        )
    except Exception as e:
        report["error"] = str(e)
    finally:
        if httpd is not None:
            try:
                httpd.shutdown()
                httpd.server_close()
            except Exception:
                pass

    text = json.dumps(report, ensure_ascii=False, indent=2)
    if smoke_out:
        out_path = Path(smoke_out)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(text, encoding="utf-8")
    _safe_print(text)
    return 0 if report["ok"] else 1


def main() -> int:
    parser = argparse.ArgumentParser(description="GitStore 开源一键装 - 桌面客户端")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=0, help="本地端口，0 表示自动选择空闲端口")
    parser.add_argument("--debug", action="store_true", help="启用 WebView2 开发者工具")
    parser.add_argument("--smoke-test", action="store_true", help="无界面自检并退出")
    parser.add_argument("--smoke-out", default="", help="自检 JSON 报告输出路径")
    args = parser.parse_args()

    target_port = args.port if args.port > 0 else installer.find_free_port(8765)

    if args.smoke_test:
        return _run_smoke_test(args.host, target_port, args.smoke_out)

    httpd, actual_port = server.create_server(host=args.host, port=target_port)
    srv_thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    srv_thread.start()
    _wait_for_port(args.host, actual_port, timeout=3.0)
    url = f"http://{args.host}:{actual_port}"

    try:
        try:
            import webview
        except ImportError:
            _safe_print(f"未安装 pywebview，已回退使用默认浏览器打开：{url}")
            webbrowser.open(url)
            try:
                while srv_thread.is_alive():
                    time.sleep(0.5)
            except KeyboardInterrupt:
                pass
            return 0

        webview.create_window(
            "GitStore · 开源一键装",
            url,
            width=1320,
            height=840,
            min_size=(960, 640),
            background_color="#0b1020",
            text_select=True,
        )

        storage_dir = get_user_data_dir() / "webview_data"
        storage_dir.mkdir(parents=True, exist_ok=True)

        sig = inspect.signature(webview.start)
        start_kwargs = {}
        if "debug" in sig.parameters:
            start_kwargs["debug"] = bool(args.debug)
        if "private_mode" in sig.parameters:
            start_kwargs["private_mode"] = False
        if "storage_path" in sig.parameters:
            start_kwargs["storage_path"] = str(storage_dir)

        if platform.system() == "Windows" and "gui" in sig.parameters:
            try:
                webview.start(gui="edgechromium", **start_kwargs)
            except Exception:
                webview.start(**start_kwargs)
        else:
            webview.start(**start_kwargs)
        return 0
    finally:
        try:
            httpd.shutdown()
            httpd.server_close()
        except Exception:
            pass


if __name__ == "__main__":
    raise SystemExit(main())
