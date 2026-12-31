import json
import os
import platform
import re
import sqlite3
import threading
import time
from pathlib import Path
from typing import Any, Dict, List, Optional

from .paths import get_app_dir, get_user_data_dir

BASE_DIR = get_app_dir()
DATA_DIR = get_user_data_dir()
DB_PATH = DATA_DIR / "gitstore.db"


def get_default_install_root() -> Path:
    """Cross-platform writable default sandbox folder on ANY computer (Windows/macOS/Linux)."""
    try:
        home_apps = Path.home() / "GitStoreApps"
        home_apps.mkdir(parents=True, exist_ok=True)
        return home_apps
    except Exception:
        fallback = BASE_DIR / "installed_apps"
        fallback.mkdir(parents=True, exist_ok=True)
        return fallback


def validate_or_heal_install_root(raw_path: Optional[str]) -> str:
    """Ensure install_root works on the current OS & machine (fixes copied DBs from other PCs/drives)."""
    s = (raw_path or "").strip()
    is_win = platform.system() == "Windows"

    if not s:
        return str(get_default_install_root())

    # Detect Windows path (e.g. D:\...) accidentally loaded on macOS / Linux
    if not is_win and (re.match(r"^[A-Za-z]:[\\/]", s) or "\\" in s):
        return str(get_default_install_root())

    # Detect POSIX root path (e.g. /Users/...) accidentally loaded on Windows
    if is_win and s.startswith("/"):
        return str(get_default_install_root())

    try:
        p = Path(s).expanduser()
        if is_win and p.drive and not os.path.exists(p.drive + "\\"):
            # Target drive (e.g. D:\) does not exist on this PC!
            return str(get_default_install_root())
        p.mkdir(parents=True, exist_ok=True)
        return str(p.resolve())
    except Exception:
        return str(get_default_install_root())


DEFAULT_INSTALL_ROOT = get_default_install_root()

_db_lock = threading.RLock()


def get_conn() -> sqlite3.Connection:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(DB_PATH), check_same_thread=False)
    conn.row_factory = sqlite3.Row
    return conn


def init_db() -> None:
    default_root = get_default_install_root()
    with _db_lock:
        conn = get_conn()
        cur = conn.cursor()
        cur.executescript(
            """
            CREATE TABLE IF NOT EXISTS api_cache (
                cache_key TEXT PRIMARY KEY,
                payload TEXT NOT NULL,
                updated_at REAL NOT NULL
            );

            CREATE TABLE IF NOT EXISTS settings (
                key TEXT PRIMARY KEY,
                value TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS installed_apps (
                app_id TEXT PRIMARY KEY,
                owner TEXT NOT NULL,
                repo TEXT NOT NULL,
                name TEXT NOT NULL,
                install_dir TEXT NOT NULL,
                install_type TEXT NOT NULL,
                start_command TEXT DEFAULT '',
                launch_url TEXT DEFAULT '',
                repo_url TEXT DEFAULT '',
                env_json TEXT DEFAULT '{}',
                meta_json TEXT DEFAULT '{}',
                installed_at REAL NOT NULL,
                updated_at REAL NOT NULL
            );

            CREATE TABLE IF NOT EXISTS feedback (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                repo_id TEXT NOT NULL,
                os_name TEXT NOT NULL,
                success INTEGER NOT NULL,
                note TEXT DEFAULT '',
                created_at REAL NOT NULL
            );

            CREATE TABLE IF NOT EXISTS recipe_votes (
                repo_id TEXT PRIMARY KEY,
                name TEXT NOT NULL,
                description TEXT DEFAULT '',
                stars INTEGER DEFAULT 0,
                votes INTEGER DEFAULT 1,
                updated_at REAL NOT NULL
            );

            CREATE TABLE IF NOT EXISTS bookmarks (
                repo_id TEXT PRIMARY KEY,
                meta_json TEXT NOT NULL,
                created_at REAL NOT NULL
            );

            CREATE TABLE IF NOT EXISTS translation_cache (
                cache_key TEXT PRIMARY KEY,
                target_lang TEXT NOT NULL,
                translated TEXT NOT NULL,
                provider TEXT DEFAULT 'google',
                updated_at REAL NOT NULL
            );

            CREATE TABLE IF NOT EXISTS running_pids (
                app_id TEXT PRIMARY KEY,
                pid INTEGER NOT NULL,
                launch_url TEXT DEFAULT '',
                command TEXT DEFAULT '',
                started_at REAL NOT NULL
            );
            """
        )

        defaults = {
            "china_mirror": "true",
            "github_mirror_prefix": "https://gh-proxy.com/",
            "pip_mirror": "https://pypi.tuna.tsinghua.edu.cn/simple",
            "npm_mirror": "https://registry.npmmirror.com",
            "github_token": "",
            "install_root": str(default_root),
            "auto_translate": "true",
            "ui_lang": "zh-CN",
            "llm_api_base": "",
            "llm_api_key": "",
            "llm_model": "gpt-4o-mini",
        }
        for k, v in defaults.items():
            cur.execute("INSERT OR IGNORE INTO settings(key, value) VALUES (?, ?)", (k, v))

        # Seed a few sample community recipe requests if empty
        cur.execute("SELECT COUNT(*) as cnt FROM recipe_votes")
        if cur.fetchone()["cnt"] == 0:
            now = time.time()
            seeds = [
                ("deepseek-ai/DeepSeek-V3", "DeepSeek-V3", "开源旗舰 MoE 大语言模型与推理部署脚本", 92000, 128),
                ("AUTOMATIC1111/stable-diffusion-webui", "Stable Diffusion WebUI", "经典 AI 绘画网页工作台一键整合包", 149000, 96),
                ("immich-app/immich", "Immich 私人 AI 相册", "Google Photos 最佳开源自托管替代品，支持人脸与语义搜图", 62000, 84),
                ("siyuan-note/siyuan", "思源笔记", "隐私优先的本地双链知识库与块级编辑器", 22000, 67),
                ("FlowiseAI/Flowise", "Flowise 拖拽式 LLM 编排", "低代码可视化搭建 AI Agent 与 RAG 流程", 35000, 53),
            ]
            for repo_id, name, desc, stars, votes in seeds:
                cur.execute(
                    "INSERT OR IGNORE INTO recipe_votes(repo_id, name, description, stars, votes, updated_at) VALUES (?, ?, ?, ?, ?, ?)",
                    (repo_id, name, desc, stars, votes, now),
                )

        conn.commit()
        conn.close()


# ---- Cache ----
def cache_get(key: str, max_age: float = 900.0, allow_stale: bool = False) -> Optional[Any]:
    with _db_lock:
        conn = get_conn()
        row = conn.execute("SELECT payload, updated_at FROM api_cache WHERE cache_key = ?", (key,)).fetchone()
        conn.close()
        if not row:
            return None
        age = time.time() - row["updated_at"]
        if not allow_stale and age > max_age:
            return None
        try:
            return json.loads(row["payload"])
        except Exception:
            return None


def cache_set(key: str, payload: Any) -> None:
    with _db_lock:
        conn = get_conn()
        conn.execute(
            "INSERT OR REPLACE INTO api_cache(cache_key, payload, updated_at) VALUES (?, ?, ?)",
            (key, json.dumps(payload, ensure_ascii=False), time.time()),
        )
        conn.commit()
        conn.close()


# ---- Settings ----
def get_settings() -> Dict[str, Any]:
    with _db_lock:
        conn = get_conn()
        rows = conn.execute("SELECT key, value FROM settings").fetchall()
        res: Dict[str, Any] = {r["key"]: r["value"] for r in rows}
        res["china_mirror"] = str(res.get("china_mirror", "true")).lower() == "true"
        res["auto_translate"] = str(res.get("auto_translate", "true")).lower() == "true"

        raw_root = res.get("install_root", "")
        healed_root = validate_or_heal_install_root(raw_root)
        if healed_root != raw_root:
            conn.execute("INSERT OR REPLACE INTO settings(key, value) VALUES (?, ?)", ("install_root", healed_root))
            conn.commit()
        res["install_root"] = healed_root
        res["default_install_root"] = str(get_default_install_root())
        conn.close()
        return res


def update_settings(patch: Dict[str, Any]) -> Dict[str, Any]:
    allowed = {
        "china_mirror",
        "github_mirror_prefix",
        "pip_mirror",
        "npm_mirror",
        "github_token",
        "install_root",
        "auto_translate",
        "ui_lang",
        "llm_api_base",
        "llm_api_key",
        "llm_model",
    }
    with _db_lock:
        conn = get_conn()
        for k, v in patch.items():
            if k not in allowed:
                continue
            val = "true" if (isinstance(v, bool) and v) else ("false" if isinstance(v, bool) else str(v).strip())
            if k == "install_root":
                val = validate_or_heal_install_root(val)
            conn.execute("INSERT OR REPLACE INTO settings(key, value) VALUES (?, ?)", (k, val))
        conn.commit()
        conn.close()
    return get_settings()


# ---- Installed Apps ----
def list_installed_apps() -> List[Dict[str, Any]]:
    with _db_lock:
        conn = get_conn()
        rows = conn.execute("SELECT * FROM installed_apps ORDER BY installed_at DESC").fetchall()
        conn.close()
        apps = []
        for r in rows:
            item = dict(r)
            item["env"] = json.loads(item.pop("env_json", "{}") or "{}")
            item["meta"] = json.loads(item.pop("meta_json", "{}") or "{}")
            item["exists_on_disk"] = os.path.exists(item["install_dir"])
            apps.append(item)
        return apps


def get_installed_app(app_id: str) -> Optional[Dict[str, Any]]:
    with _db_lock:
        conn = get_conn()
        r = conn.execute("SELECT * FROM installed_apps WHERE app_id = ?", (app_id,)).fetchone()
        conn.close()
        if not r:
            return None
        item = dict(r)
        item["env"] = json.loads(item.pop("env_json", "{}") or "{}")
        item["meta"] = json.loads(item.pop("meta_json", "{}") or "{}")
        item["exists_on_disk"] = os.path.exists(item["install_dir"])
        return item


def upsert_installed_app(app: Dict[str, Any]) -> None:
    now = time.time()
    with _db_lock:
        conn = get_conn()
        conn.execute(
            """
            INSERT OR REPLACE INTO installed_apps(
                app_id, owner, repo, name, install_dir, install_type,
                start_command, launch_url, repo_url, env_json, meta_json,
                installed_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, COALESCE((SELECT installed_at FROM installed_apps WHERE app_id = ?), ?), ?)
            """,
            (
                app["app_id"],
                app["owner"],
                app["repo"],
                app["name"],
                app["install_dir"],
                app["install_type"],
                app.get("start_command", ""),
                app.get("launch_url", ""),
                app.get("repo_url", ""),
                json.dumps(app.get("env", {}), ensure_ascii=False),
                json.dumps(app.get("meta", {}), ensure_ascii=False),
                app["app_id"],
                now,
                now,
            ),
        )
        conn.commit()
        conn.close()


def delete_installed_app(app_id: str) -> None:
    with _db_lock:
        conn = get_conn()
        conn.execute("DELETE FROM installed_apps WHERE app_id = ?", (app_id,))
        conn.commit()
        conn.close()


# ---- Feedback & Success Rate ----
def add_feedback(repo_id: str, os_name: str, success: bool, note: str = "") -> Dict[str, Any]:
    with _db_lock:
        conn = get_conn()
        conn.execute(
            "INSERT INTO feedback(repo_id, os_name, success, note, created_at) VALUES (?, ?, ?, ?, ?)",
            (repo_id.lower(), os_name, 1 if success else 0, note[:300], time.time()),
        )
        conn.commit()
        conn.close()
    return get_feedback_summary(repo_id)


def get_feedback_summary(repo_id: str) -> Dict[str, Any]:
    with _db_lock:
        conn = get_conn()
        rows = conn.execute(
            "SELECT os_name, success, note, created_at FROM feedback WHERE repo_id = ? ORDER BY created_at DESC LIMIT 50",
            (repo_id.lower(),),
        ).fetchall()
        conn.close()
    total = len(rows)
    ok = sum(1 for r in rows if r["success"] == 1)
    by_os: Dict[str, Dict[str, int]] = {}
    for r in rows:
        o = r["os_name"]
        by_os.setdefault(o, {"total": 0, "ok": 0})
        by_os[o]["total"] += 1
        by_os[o]["ok"] += 1 if r["success"] == 1 else 0
    return {
        "total": total,
        "ok": ok,
        "rate": round((ok / total) * 100) if total > 0 else None,
        "by_os": {
            k: {"total": v["total"], "rate": round((v["ok"] / v["total"]) * 100)}
            for k, v in by_os.items()
        },
        "recent": [dict(r) for r in rows[:6]],
    }


# ---- Recipe Votes (Wishlist) ----
def list_recipe_votes() -> List[Dict[str, Any]]:
    with _db_lock:
        conn = get_conn()
        rows = conn.execute("SELECT * FROM recipe_votes ORDER BY votes DESC, updated_at DESC LIMIT 40").fetchall()
        conn.close()
        return [dict(r) for r in rows]


def vote_recipe_request(repo_id: str, name: str = "", description: str = "", stars: int = 0) -> Dict[str, Any]:
    repo_id = repo_id.strip()
    now = time.time()
    with _db_lock:
        conn = get_conn()
        row = conn.execute("SELECT * FROM recipe_votes WHERE lower(repo_id) = lower(?)", (repo_id,)).fetchone()
        if row:
            new_votes = row["votes"] + 1
            conn.execute(
                "UPDATE recipe_votes SET votes = ?, updated_at = ? WHERE repo_id = ?",
                (new_votes, now, row["repo_id"]),
            )
            result = dict(row)
            result["votes"] = new_votes
        else:
            display_name = name or repo_id.split("/")[-1]
            conn.execute(
                "INSERT INTO recipe_votes(repo_id, name, description, stars, votes, updated_at) VALUES (?, ?, ?, ?, 1, ?)",
                (repo_id, display_name, description[:240], int(stars or 0), now),
            )
            result = {
                "repo_id": repo_id,
                "name": display_name,
                "description": description[:240],
                "stars": int(stars or 0),
                "votes": 1,
                "updated_at": now,
            }
        conn.commit()
        conn.close()
        return result


# ---- Bookmarks ----
def list_bookmarks() -> List[Dict[str, Any]]:
    with _db_lock:
        conn = get_conn()
        rows = conn.execute("SELECT repo_id, meta_json, created_at FROM bookmarks ORDER BY created_at DESC").fetchall()
        conn.close()
        out = []
        for r in rows:
            try:
                meta = json.loads(r["meta_json"])
            except Exception:
                meta = {"id": r["repo_id"]}
            meta["bookmarked_at"] = r["created_at"]
            out.append(meta)
        return out


def toggle_bookmark(repo_id: str, meta: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    key = repo_id.strip()
    with _db_lock:
        conn = get_conn()
        existing = conn.execute("SELECT repo_id FROM bookmarks WHERE lower(repo_id) = lower(?)", (key,)).fetchone()
        if existing:
            conn.execute("DELETE FROM bookmarks WHERE repo_id = ?", (existing["repo_id"],))
            conn.commit()
            conn.close()
            return {"bookmarked": False, "repo_id": key}
        conn.execute(
            "INSERT OR REPLACE INTO bookmarks(repo_id, meta_json, created_at) VALUES (?, ?, ?)",
            (key, json.dumps(meta or {"id": key}, ensure_ascii=False), time.time()),
        )
        conn.commit()
        conn.close()
        return {"bookmarked": True, "repo_id": key}


def batch_add_bookmarks(items: List[Dict[str, Any]]) -> Dict[str, Any]:
    added = 0
    now = time.time()
    with _db_lock:
        conn = get_conn()
        for it in items:
            key = str(it.get("id") or it.get("repo") or "").strip()
            if not key or "/" not in key:
                continue
            existing = conn.execute("SELECT repo_id FROM bookmarks WHERE lower(repo_id) = lower(?)", (key,)).fetchone()
            if not existing:
                conn.execute(
                    "INSERT INTO bookmarks(repo_id, meta_json, created_at) VALUES (?, ?, ?)",
                    (key, json.dumps({"id": key, "name": it.get("name") or key.split("/")[-1], "tagline": it.get("tagline") or "", "stars": it.get("stars") or 0}, ensure_ascii=False), now),
                )
                added += 1
        conn.commit()
        conn.close()
    return {"ok": True, "added": added}


# ---- Translation Cache ----
def translation_get(cache_key: str) -> Optional[str]:
    with _db_lock:
        conn = get_conn()
        row = conn.execute("SELECT translated FROM translation_cache WHERE cache_key = ?", (cache_key,)).fetchone()
        conn.close()
        return row["translated"] if row else None


def translation_set(cache_key: str, target_lang: str, translated: str, provider: str = "google") -> None:
    with _db_lock:
        conn = get_conn()
        conn.execute(
            "INSERT OR REPLACE INTO translation_cache(cache_key, target_lang, translated, provider, updated_at) VALUES (?, ?, ?, ?, ?)",
            (cache_key, target_lang, translated, provider, time.time()),
        )
        conn.commit()
        conn.close()


# ---- Persisted Running PIDs (survives server restarts) ----
def save_running_pid(app_id: str, pid: int, launch_url: str = "", command: str = "") -> None:
    with _db_lock:
        conn = get_conn()
        conn.execute(
            "INSERT OR REPLACE INTO running_pids(app_id, pid, launch_url, command, started_at) VALUES (?, ?, ?, ?, ?)",
            (app_id.lower(), int(pid), launch_url, command, time.time()),
        )
        conn.commit()
        conn.close()


def remove_running_pid(app_id: str) -> None:
    with _db_lock:
        conn = get_conn()
        conn.execute("DELETE FROM running_pids WHERE app_id = ?", (app_id.lower(),))
        conn.commit()
        conn.close()


def list_running_pids() -> Dict[str, Dict[str, Any]]:
    with _db_lock:
        conn = get_conn()
        rows = conn.execute("SELECT * FROM running_pids").fetchall()
        conn.close()
        return {r["app_id"]: dict(r) for r in rows}
