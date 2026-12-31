import base64
import datetime
import json
import platform
import re
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from . import db, translator
from .paths import get_bundle_dir
from .system_env import detect_environment, evaluate_compatibility, get_environment_fast

BASE_DIR = get_bundle_dir()
RECIPES_PATH = BASE_DIR / "data" / "recipes.json"

_recipes_cache: Optional[List[Dict[str, Any]]] = None
_recipes_map: Dict[str, Dict[str, Any]] = {}


def load_recipes() -> List[Dict[str, Any]]:
    global _recipes_cache, _recipes_map
    if _recipes_cache is None:
        with open(RECIPES_PATH, "r", encoding="utf-8") as f:
            _recipes_cache = json.load(f)
        _recipes_map = {r["id"].lower(): r for r in _recipes_cache}
    return _recipes_cache


def get_recipe(repo_id: str) -> Optional[Dict[str, Any]]:
    load_recipes()
    return _recipes_map.get(repo_id.strip().lower())


def _github_headers() -> Dict[str, str]:
    settings = db.get_settings()
    headers = {
        "Accept": "application/vnd.github+json",
        "User-Agent": "GitStore-App/1.0",
        "X-GitHub-Api-Version": "2022-11-28",
    }
    token = settings.get("github_token", "").strip()
    if token:
        headers["Authorization"] = f"Bearer {token}"
    return headers


def github_get_json(url: str, cache_ttl: float = 600.0) -> Tuple[Optional[Any], Optional[str]]:
    cached = db.cache_get(url, max_age=cache_ttl)
    if cached is not None:
        return cached, None

    req = urllib.request.Request(url, headers=_github_headers())
    try:
        with urllib.request.urlopen(req, timeout=12) as resp:
            data = json.loads(resp.read().decode("utf-8"))
            db.cache_set(url, data)
            return data, None
    except urllib.error.HTTPError as e:
        stale = db.cache_get(url, allow_stale=True)
        err_msg = f"GitHub API HTTP {e.code}"
        if e.code == 403:
            err_msg = "GitHub 匿名接口频率受限，已自动切换本地缓存/精选数据（可在设置中填入 GitHub Token 解锁 5000 次/小时）"
        elif e.code == 404:
            err_msg = "未找到对应的 GitHub 仓库"
        return stale, err_msg
    except Exception as e:
        stale = db.cache_get(url, allow_stale=True)
        return stale, f"连接 GitHub API 失败 ({type(e).__name__})，已回退本地数据"


def _guess_category(item: Dict[str, Any]) -> Tuple[str, str]:
    text = " ".join(
        [
            item.get("name", ""),
            item.get("description", "") or "",
            " ".join(item.get("topics") or []),
        ]
    ).lower()
    if any(k in text for k in ["chrome-extension", "browser-extension", "webextension", "extension", "userscript", "tampermonkey", "addon"]):
        return "extensions", "浏览器与插件"
    if any(k in text for k in ["password", "encrypt", "vault", "security", "2fa", "totp", "privacy", "cleaner", "antivirus"]):
        return "security", "隐私与安全"
    if any(k in text for k in ["proxy", "vpn", "tunnel", "frp", "torrent", "downloader", "sync", "remote-desktop", "network", "p2p"]):
        return "network", "网络与下载"
    if any(k in text for k in ["design", "vector", "upscale", "screenshot", "diagram", "drawio", "rembg", "photoshop", "figma", "image-editor"]):
        return "design", "设计与图像"
    if any(k in text for k in ["llm", "ai", "gpt", "diffusion", "agent", "rag", "ollama", "whisper", "tts", "ocr", "mcp", "model"]):
        return "ai", "AI 与大模型"
    if any(k in text for k in ["docker", "self-hosted", "selfhosted", "server", "cloud", "nas", "panel", "dashboard", "wiki", "cms"]):
        return "selfhosted", "自托管与 NAS"
    if any(k in text for k in ["video", "audio", "music", "media", "ffmpeg", "player", "youtube", "subtitle", "obs", "gif"]):
        return "media", "影音与创作"
    if any(k in text for k in ["windows", "macos", "desktop", "launcher", "explorer", "file-manager", "system", "ventoy", "quicklook"]):
        return "system", "系统与美化"
    if any(k in text for k in ["pdf", "markdown", "note", "office", "editor", "whiteboard", "productivity", "transfer", "calendar"]):
        return "productivity", "效率与笔记"
    return "devtools", "开发与终端"


def _compute_activity_health(updated_iso: str, verified: bool) -> Dict[str, str]:
    if not updated_iso:
        return {"level": "active", "label": "🟢 精选维护"} if verified else {"level": "normal", "label": "🟡 未知活跃度"}
    try:
        dt = datetime.datetime.fromisoformat(updated_iso.replace("Z", "+00:00"))
        now = datetime.datetime.now(datetime.timezone.utc)
        days = max(0, (now - dt).days)
        if days <= 45:
            return {"level": "active", "label": f"🟢 {days}天前更新" if days > 0 else "🟢 今日活跃"}
        if days <= 240:
            return {"level": "normal", "label": f"🟡 {days // 30}个月前更新"}
        return {"level": "stale", "label": f"🔴 {round(days / 365, 1)}年未更新"}
    except Exception:
        return {"level": "active", "label": "🟢 活跃项目"} if verified else {"level": "normal", "label": "🟡 正常维护"}


def _is_likely_docs_only(item: Dict[str, Any]) -> bool:
    name = (item.get("name") or "").lower()
    desc = (item.get("description") or "").lower()
    lang = item.get("language")
    if name.startswith("awesome-") or "awesome" in (item.get("topics") or []):
        return True
    if not lang and any(k in desc for k in ["roadmap", "interview", "curated list", "free programming books", "tutorial", "cheatsheet", "guide"]):
        return True
    return False


def _enrich_repo(raw: Dict[str, Any], env: Dict[str, Any], installed_ids: set) -> Dict[str, Any]:
    full_name = raw.get("full_name") or f"{raw.get('owner', {}).get('login', '')}/{raw.get('name', '')}"
    owner = raw.get("owner", {}).get("login") if isinstance(raw.get("owner"), dict) else full_name.split("/")[0]
    repo = raw.get("name") or full_name.split("/")[-1]
    recipe = get_recipe(full_name)

    if recipe:
        cat_key, cat_label = recipe["category"], recipe["category_label"]
        display_name = recipe["name"]
        tagline = recipe["tagline"]
        desc = recipe["description"]
        tags = recipe.get("tags", [])
        verified = True
        install_type = recipe["install_type"]
        success_rate = recipe.get("success_rate", 96)
        platforms = recipe.get("platforms", ["windows", "macos", "linux"])
        needs_docker = recipe.get("needs_docker", False)
        needs_gpu = recipe.get("needs_gpu", False)
        min_ram_gb = recipe.get("min_ram_gb", 2)
        min_vram_gb = recipe.get("min_vram_gb", 0)
        audience = recipe.get("audience", [])
        env_fields = recipe.get("env_fields", [])
        install_steps_desc = recipe.get("install_steps_desc", [])
    else:
        cat_key, cat_label = _guess_category(raw)
        display_name = repo
        raw_desc = (raw.get("description") or "").strip()
        if not raw_desc:
            tagline = "暂无项目简介，点开查看智能安装分析与 README"
            desc = tagline
        else:
            # Clamp overly long descriptions (e.g. 2000-char NLP lists) on cards while keeping full text for detail view
            tagline = (raw_desc[:180].rstrip() + "…") if len(raw_desc) > 180 else raw_desc
            desc = raw_desc[:600]
        tags = (raw.get("topics") or [])[:4]
        verified = False
        install_type = "docs_only" if _is_likely_docs_only(raw) else "auto_detect"
        success_rate = None
        platforms = ["windows", "macos", "linux"]
        needs_docker = False
        needs_gpu = False
        min_ram_gb = 2
        min_vram_gb = 0
        audience = ["开源探索者"]
        env_fields = []
        install_steps_desc = []

    fb = db.get_feedback_summary(full_name)
    if fb["rate"] is not None:
        success_rate = fb["rate"]

    stars = raw.get("stargazers_count")
    if stars is None and recipe:
        stars = recipe.get("stars_fallback", 0)

    obj = {
        "id": full_name,
        "owner": owner,
        "repo": repo,
        "name": display_name,
        "tagline": tagline,
        "description": desc,
        "html_url": raw.get("html_url") or f"https://github.com/{full_name}",
        "avatar_url": (raw.get("owner") or {}).get("avatar_url", "") if isinstance(raw.get("owner"), dict) else f"https://github.com/{owner}.png?size=96",
        "stars": int(stars or 0),
        "forks": int(raw.get("forks_count") or 0),
        "language": raw.get("language") or (recipe.get("language") if recipe else "") or "Unknown",
        "license": ((raw.get("license") or {}).get("spdx_id") if isinstance(raw.get("license"), dict) else "") or (recipe.get("license") if recipe else "") or "Open Source",
        "updated_at": raw.get("pushed_at") or raw.get("updated_at") or "",
        "activity": _compute_activity_health(raw.get("pushed_at") or raw.get("updated_at") or "", verified),
        "created_at": raw.get("created_at") or "",
        "category": cat_key,
        "category_label": cat_label,
        "tags": tags,
        "audience": audience,
        "verified": verified,
        "install_type": install_type,
        "success_rate": success_rate,
        "platforms": platforms,
        "needs_docker": needs_docker,
        "needs_gpu": needs_gpu,
        "min_ram_gb": min_ram_gb,
        "min_vram_gb": min_vram_gb,
        "env_fields": env_fields,
        "install_steps_desc": install_steps_desc,
        "installed": full_name.lower() in installed_ids,
        "is_docs_only": install_type == "docs_only",
    }
    obj["compatibility"] = evaluate_compatibility(obj, env)
    return obj


def _curated_as_enriched(env: Dict[str, Any], installed_ids: set, category: str = "all", language: str = "") -> List[Dict[str, Any]]:
    recipes = load_recipes()
    out = []
    for r in recipes:
        if category and category != "all" and r["category"] != category:
            continue
        if language and r.get("language", "").lower() != language.lower():
            continue
        fake_raw = {
            "full_name": r["id"],
            "name": r["repo"],
            "owner": {"login": r["owner"], "avatar_url": f"https://github.com/{r['owner']}.png?size=96"},
            "stargazers_count": r.get("stars_fallback", 10000),
            "forks_count": int(r.get("stars_fallback", 10000) * 0.12),
            "language": r.get("language", ""),
            "html_url": f"https://github.com/{r['id']}",
            "description": r["tagline"],
        }
        out.append(_enrich_repo(fake_raw, env, installed_ids))
    out.sort(key=lambda x: x["stars"], reverse=True)
    return out


def get_rankings(period: str = "curated", language: str = "", category: str = "all", sort: str = "stars", page: int = 1, target_lang: str = "zh-CN") -> Dict[str, Any]:
    env = get_environment_fast()
    installed_ids = {a["app_id"].lower() for a in db.list_installed_apps()}

    if period == "curated":
        items = _curated_as_enriched(env, installed_ids, category=category, language=language)
        if sort == "forks":
            items.sort(key=lambda x: x.get("forks", 0), reverse=True)
        elif sort == "success":
            items.sort(key=lambda x: (x.get("success_rate") or 0, x.get("stars", 0)), reverse=True)
        else:
            items.sort(key=lambda x: x.get("stars", 0), reverse=True)
        page_size = 24
        start = (page - 1) * page_size
        sliced = items[start : start + page_size]
        translator.translate_repo_items(sliced, target_lang=target_lang)
        return {
            "period": period,
            "source": "curated",
            "warning": None,
            "total": len(items),
            "curated_total": len(load_recipes()),
            "page": page,
            "has_more": (start + page_size) < len(items),
            "items": sliced,
        }

    today = datetime.date.today()
    # Use real UTC-ish date window; if system clock is ahead of real world (e.g. 2026-12), GitHub API still handles pushed/created gracefully,
    # so we detect empty results and automatically fall back to recent active stars query!
    if period == "daily":
        since = (today - datetime.timedelta(days=3)).isoformat()
        q = f"created:>{since} stars:>15"
        ttl = 600
    elif period == "weekly":
        since = (today - datetime.timedelta(days=10)).isoformat()
        q = f"created:>{since} stars:>50"
        ttl = 900
    elif period == "monthly":
        since = (today - datetime.timedelta(days=35)).isoformat()
        q = f"created:>{since} stars:>150"
        ttl = 1200
    else:  # overall
        q = "stars:>25000"
        ttl = 3600

    if language:
        q += f" language:{language}"
    if category and category != "all":
        cat_kw = {
            "ai": "ai OR llm OR agent",
            "productivity": "productivity OR markdown OR pdf OR notes",
            "selfhosted": "self-hosted OR docker OR homelab",
            "media": "video OR audio OR ffmpeg OR obs",
            "devtools": "cli OR developer-tools OR terminal OR git",
            "system": "desktop OR windows OR launcher OR file-manager",
            "network": "network OR downloader OR sync OR tunnel OR remote-desktop",
            "extensions": "chrome-extension OR browser-extension OR webextension",
            "security": "password-manager OR encryption OR privacy OR security",
            "design": "design OR screenshot OR diagram OR vector OR upscale",
        }.get(category, "")
        if cat_kw:
            q += f" ({cat_kw})"

    gh_sort = sort if sort in ("stars", "updated", "forks") else "stars"
    url = (
        "https://api.github.com/search/repositories?"
        + urllib.parse.urlencode({"q": q, "sort": gh_sort, "order": "desc", "per_page": 24, "page": page})
    )
    data, err = github_get_json(url, cache_ttl=ttl)

    # If the system date is far ahead or query returned 0 items, retry with recently pushed trending repos
    if data and len(data.get("items") or []) == 0 and period in ("daily", "weekly", "monthly"):
        fallback_q = {
            "daily": "stars:>500",
            "weekly": "stars:>2000",
            "monthly": "stars:>8000",
        }[period]
        if language:
            fallback_q += f" language:{language}"
        sort_mode = "updated" if period == "daily" else "stars"
        url2 = (
            "https://api.github.com/search/repositories?"
            + urllib.parse.urlencode({"q": fallback_q, "sort": sort_mode, "order": "desc", "per_page": 24, "page": page})
        )
        data, err = github_get_json(url2, cache_ttl=ttl)

    if not data or not data.get("items"):
        items = _curated_as_enriched(env, installed_ids, category=category, language=language)
        translator.translate_repo_items(items, target_lang=target_lang)
        return {
            "period": period,
            "source": "fallback_curated",
            "warning": err or "暂时无法获取实时榜单，已为你展示官方精选热门项目",
            "total": len(items),
            "curated_total": len(load_recipes()),
            "items": items,
        }

    items = [_enrich_repo(r, env, installed_ids) for r in data.get("items", [])]
    translator.translate_repo_items(items, target_lang=target_lang)
    total_cnt = min(int(data.get("total_count", len(items))), 1000)
    return {
        "period": period,
        "source": "github_live",
        "warning": err,
        "total": total_cnt,
        "curated_total": len(load_recipes()),
        "page": page,
        "has_more": (page * 24) < total_cnt and len(items) >= 20,
        "items": items,
    }


def parse_github_repo_input(query: str) -> Optional[str]:
    q = query.strip()
    m = re.match(r"^(?:https?://)?github\.com/([A-Za-z0-9_.-]+)/([A-Za-z0-9_.-]+?)(?:\.git)?(?:/.*)?$", q)
    if m:
        return f"{m.group(1)}/{m.group(2)}"
    m2 = re.match(r"^([A-Za-z0-9_.-]+)/([A-Za-z0-9_.-]+)$", q)
    if m2:
        return f"{m2.group(1)}/{m2.group(2)}"
    return None


def search_repositories(query: str, language: str = "", category: str = "all", sort: str = "stars", page: int = 1, target_lang: str = "zh-CN") -> Dict[str, Any]:
    env = get_environment_fast()
    installed_ids = {a["app_id"].lower() for a in db.list_installed_apps()}
    q_clean = query.strip()
    curated_total = len(load_recipes())

    if not q_clean:
        return get_rankings(period="curated", language=language, category=category, sort=sort, page=page, target_lang=target_lang)

    # Direct repo URL or owner/repo shortcut
    direct = parse_github_repo_input(q_clean)
    if direct:
        repo_data, err = github_get_json(f"https://api.github.com/repos/{direct}", cache_ttl=300)
        if repo_data and repo_data.get("full_name"):
            items = [_enrich_repo(repo_data, env, installed_ids)]
            translator.translate_repo_items(items, target_lang=target_lang)
            return {
                "query": q_clean,
                "direct_match": True,
                "source": "github_live",
                "warning": err,
                "total": 1,
                "curated_total": curated_total,
                "items": items,
            }
        # Check curated recipe fallback
        rec = get_recipe(direct)
        if rec:
            items = [x for x in _curated_as_enriched(env, installed_ids) if x["id"].lower() == direct.lower()]
            translator.translate_repo_items(items, target_lang=target_lang)
            return {"query": q_clean, "direct_match": True, "source": "curated", "warning": err, "total": len(items), "curated_total": curated_total, "items": items}

    # Local curated matches first (supports Chinese search seamlessly!)
    ql = q_clean.lower()
    # Map everyday Chinese intents to English GitHub search terms so non-English beginners can find global repos
    intent_map = {
        "视频下载": "video downloader",
        "下视频": "video downloader",
        "剪辑": "video editor",
        "剪视频": "video editor",
        "录屏": "screen recorder",
        "截图": "screenshot ocr",
        "传文件": "file transfer airdrop",
        "远程": "remote desktop",
        "向日葵": "remote desktop",
        "画画": "ai image generator stable diffusion",
        "绘图": "ai image generator",
        "抠图": "background remover",
        "配音": "text to speech tts",
        "语音": "speech to text whisper tts",
        "笔记": "markdown note taking",
        "网盘": "cloud storage webdav",
        "相册": "photo management self-hosted",
        "聊天": "local llm chat ui",
        "翻译": "translator browser extension",
        "听歌": "music player open source",
        "下载器": "download manager",
        "压缩": "archive manager zip",
        "清理": "system cleaner windows",
    }

    local_hits = []
    if page == 1:
        for item in _curated_as_enriched(env, installed_ids, category=category, language=language):
            hay = " ".join(
                [item["id"], item["name"], item["tagline"], item["description"], item["category_label"], " ".join(item["tags"])]
            ).lower()
            if ql in hay or any(k in ql and k in hay for k in intent_map):
                local_hits.append(item)

    gh_q = q_clean
    # If query contains Chinese characters, automatically translate or map to English so GitHub search returns rich global results!
    if re.search(r"[\u4e00-\u9fff]", q_clean):
        mapped = None
        for ck, ek in intent_map.items():
            if ck in q_clean:
                mapped = ek
                break
        if mapped:
            gh_q = mapped
        else:
            en_q, did = translator.translate_text(q_clean, target_lang="en", force=True)
            if did and en_q:
                gh_q = en_q

    if language:
        gh_q += f" language:{language}"
    if category and category != "all":
        cat_kw = {
            "ai": "ai OR llm OR agent",
            "productivity": "productivity OR markdown OR pdf OR notes",
            "selfhosted": "self-hosted OR docker OR homelab",
            "media": "video OR audio OR ffmpeg OR obs",
            "devtools": "cli OR developer-tools OR terminal OR git",
            "system": "desktop OR windows OR launcher OR file-manager",
            "network": "network OR downloader OR sync OR tunnel OR remote-desktop",
            "extensions": "chrome-extension OR browser-extension OR webextension",
            "security": "password-manager OR encryption OR privacy OR security",
            "design": "design OR screenshot OR diagram OR vector OR upscale",
        }.get(category, "")
        if cat_kw:
            gh_q += f" ({cat_kw})"
    params = {"q": gh_q, "per_page": 24, "page": page}
    if sort in ("stars", "updated", "forks"):
        params["sort"] = sort
        params["order"] = "desc"

    url = "https://api.github.com/search/repositories?" + urllib.parse.urlencode(params)
    data, err = github_get_json(url, cache_ttl=300)

    seen = {x["id"].lower() for x in local_hits}
    merged = list(local_hits)
    if data and data.get("items"):
        for raw in data["items"]:
            enriched = _enrich_repo(raw, env, installed_ids)
            if enriched["id"].lower() not in seen:
                seen.add(enriched["id"].lower())
                merged.append(enriched)

    translator.translate_repo_items(merged, target_lang=target_lang)
    total_cnt = int((data or {}).get("total_count", len(merged)))
    return {
        "query": q_clean,
        "category": category,
        "direct_match": False,
        "source": "github_live" if (data and data.get("items")) else "local_fallback",
        "warning": err,
        "total": total_cnt,
        "curated_total": curated_total,
        "page": page,
        "has_more": (page * 24) < min(total_cnt, 1000) and len((data or {}).get("items") or []) >= 20,
        "items": merged,
    }


def get_latest_release_tag(repo_id: str) -> str:
    """Fast latest release tag lookup (prefers cache / rate-limit-free web redirect)."""
    cached_web = db.cache_get(f"web_release::{repo_id.lower()}", max_age=600.0)
    if isinstance(cached_web, dict) and cached_web.get("tag"):
        return str(cached_web["tag"])
    tag, _ = _fetch_release_assets_web_fallback(repo_id)
    if tag:
        return tag
    rel, _ = github_get_json(f"https://api.github.com/repos/{repo_id}/releases/latest", cache_ttl=600.0)
    if isinstance(rel, dict) and rel.get("tag_name"):
        return str(rel["tag_name"])
    return ""


def _fetch_release_assets_web_fallback(repo_id: str) -> Tuple[str, List[Dict[str, Any]]]:
    """Rate-limit-free fallback: scrape GitHub's official releases/expanded_assets HTML when REST API hits 403.
    Follows repo renames (e.g. alist-org/alist -> AlistGo/alist) and falls back to /releases for pre-release-only repos.
    """
    cache_key = f"web_release::{repo_id.lower()}"
    cached = db.cache_get(cache_key, max_age=900.0)
    if isinstance(cached, dict):
        return cached.get("tag", ""), cached.get("assets", [])

    headers = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"}
    try:
        req = urllib.request.Request(f"https://github.com/{repo_id}/releases/latest", headers=headers)
        with urllib.request.urlopen(req, timeout=12) as resp:
            final_url = resp.geturl()
            body_html = resp.read().decode("utf-8", errors="ignore")

        canonical_repo = repo_id
        m_repo = re.search(r"https://github\.com/([^/]+/[^/]+)/releases", final_url)
        if m_repo:
            canonical_repo = m_repo.group(1)

        tag = ""
        if "/releases/tag/" in final_url:
            tag = final_url.rstrip("/").split("/releases/tag/")[-1].split("?")[0]
        else:
            # Pre-release-only repository (e.g. FreeTubeApp/FreeTube) — pick first tag on /releases page
            m_tag = re.search(r'href="/' + re.escape(canonical_repo) + r'/releases/tag/([^"/?#]+)"', body_html, re.IGNORECASE)
            if not m_tag:
                return "", []
            tag = urllib.parse.unquote(m_tag.group(1))

        exp_url = f"https://github.com/{canonical_repo}/releases/expanded_assets/{urllib.parse.quote(tag)}"
        req2 = urllib.request.Request(exp_url, headers=headers)
        with urllib.request.urlopen(req2, timeout=12) as resp2:
            html = resp2.read().decode("utf-8", errors="ignore")

        # Match download links under canonical_repo (supports renamed GitHub orgs/repos!)
        pattern = re.compile(r'href="(/' + re.escape(canonical_repo) + r'/releases/download/[^"]+)"', re.IGNORECASE)
        seen = set()
        assets: List[Dict[str, Any]] = []
        for m in pattern.finditer(html):
            rel = m.group(1)
            if rel in seen:
                continue
            seen.add(rel)
            name = urllib.parse.unquote(rel.split("/")[-1])
            window = html[m.end() : m.end() + 900]
            sm = re.search(r"(\d+(?:\.\d+)?)\s*(GB|MB|KB|Bytes)", window, re.IGNORECASE)
            size_mb = 0.0
            if sm:
                val = float(sm.group(1))
                unit = sm.group(2).upper()
                if unit == "GB":
                    size_mb = round(val * 1024, 2)
                elif unit == "MB":
                    size_mb = round(val, 2)
                elif unit == "KB":
                    size_mb = round(val / 1024.0, 2)
                else:
                    size_mb = round(val / (1024.0 * 1024.0), 4)
            assets.append({
                "name": name,
                "size_mb": size_mb,
                "download_url": "https://github.com" + rel,
            })

        if assets:
            db.cache_set(cache_key, {"tag": tag, "assets": assets})
        return tag, assets
    except Exception:
        return "", []


def _has_token(text: str, token: str) -> bool:
    """Match token only on non-alphanumeric boundaries so e.g. 'suse' never matches 'PowerToysUserSetup'."""
    return bool(re.search(rf"(?<![a-z0-9]){re.escape(token)}(?![a-z0-9])", text))


def _detect_asset_arch(low: str) -> str:
    """Classify a release asset's target CPU architecture."""
    if any(_has_token(low, k) for k in ("universal", "universal2", "all-arch", "multiarch")):
        return "universal"
    if any(_has_token(low, k) for k in ("arm64", "aarch64")) or "apple-silicon" in low or "macos-apple" in low:
        return "arm64"
    if (
        "x86_64" in low
        or "x86-64" in low
        or "amd64" in low
        or "win64" in low
        or "win-x64" in low
        or "win_x64" in low
        or any(_has_token(low, k) for k in ("x64", "intel"))
    ):
        return "x64"
    if any(_has_token(low, k) for k in ("armv7", "armv6", "armhf", "arm", "riscv", "riscv64", "ppc64", "ppc64le", "s390x", "mips", "mips64")):
        return "other_arch"
    if any(_has_token(low, k) for k in ("win32", "i386", "i686", "ia32", "x86")):
        return "x86"
    return "unknown"


def _is_arch_compatible(asset_arch: str, host_is_arm: bool, os_name: str) -> bool:
    """Hard compatibility check: never select ARM64 on AMD64/x86_64 PCs."""
    if asset_arch in ("unknown", "universal"):
        return True
    if asset_arch == "other_arch":
        return False
    if not host_is_arm:
        return asset_arch in ("x64", "x86")
    if os_name == "linux":
        return asset_arch == "arm64"
    return asset_arch in ("arm64", "x64")


def _is_other_os_asset(low: str, os_name: str) -> bool:
    other_exts = {
        "windows": (".dmg", ".pkg", ".appimage", ".tar.xz", ".tar.gz", ".deb", ".rpm", ".apk", ".ipa", ".flatpak"),
        "macos": (".exe", ".msi", ".appimage", ".deb", ".rpm", ".apk", ".ipa", ".flatpak"),
        "linux": (".exe", ".msi", ".dmg", ".pkg", ".apk", ".ipa"),
    }.get(os_name, ())
    if low.endswith(other_exts):
        return True

    other_tokens = {
        "windows": ("linux", "darwin", "macos", "osx", "freebsd", "openbsd", "netbsd", "android", "ios", "suse", "opensuse", "ubuntu", "debian", "fedora", "archlinux"),
        "macos": ("windows", "win64", "win32", "linux", "freebsd", "openbsd", "netbsd", "android", "suse", "opensuse", "ubuntu", "debian", "fedora", "archlinux"),
        "linux": ("windows", "win64", "win32", "darwin", "macos", "osx", "freebsd", "openbsd", "netbsd", "android", "ios"),
    }.get(os_name, ())
    return any(_has_token(low, tok) for tok in other_tokens)


def _select_best_release_asset(
    assets: List[Dict[str, Any]],
    os_name: str,
    repo_name: str,
    arch_override: Optional[str] = None,
    pattern: str = "",
) -> Tuple[Optional[Dict[str, Any]], List[Dict[str, Any]]]:
    """Score and rank GitHub release assets by OS, CPU arch (hard-filtered), and completeness."""
    if not assets:
        return None, []

    arch_raw = (arch_override or platform.machine()).lower()
    is_arm = any(k in arch_raw for k in ("arm", "aarch64"))

    ignore_exts = (
        ".sha256", ".sha512", ".md5", ".sig", ".asc", ".txt", ".json", ".yml", ".yaml",
        ".blockmap", ".deb", ".rpm", ".apk", ".ipa", ".flatpak", ".zst", ".sbom", ".digest",
    )
    ignore_words = (
        "sha256", "checksum", "sums", "license", "notice", "source", "-src", "_src",
        "symbols", "debug", "pdb", "-check", "_check", "verify", "signature", "sbom", "unsigned", "digest",
    )

    scored: List[Tuple[int, float, Dict[str, Any]]] = []
    repo_low = repo_name.lower()

    has_full_zip = any(
        a["name"].lower().endswith(".zip")
        and not a["name"].lower().endswith(ignore_exts)
        and not any(w in a["name"].lower() for w in ignore_words)
        and not _is_other_os_asset(a["name"].lower(), os_name)
        and _is_arch_compatible(_detect_asset_arch(a["name"].lower()), is_arm, os_name)
        for a in assets
    )

    for a in assets:
        name = a.get("name", "")
        low = name.lower()
        size_mb = float(a.get("size_mb") or 0.0)

        if low.endswith(ignore_exts) or any(w in low for w in ignore_words):
            continue
        if _is_other_os_asset(low, os_name):
            continue
        if size_mb > 0 and size_mb <= 0.02:
            continue

        asset_arch = _detect_asset_arch(low)
        if not _is_arch_compatible(asset_arch, is_arm, os_name):
            continue

        score = 10
        # CPU architecture preference (incompatible ones were already hard-rejected above)
        if is_arm:
            if asset_arch == "arm64":
                score += 40
            elif asset_arch == "universal":
                score += 35
            elif asset_arch == "x64":
                score -= 15
        else:
            if asset_arch == "x64":
                score += 40
            elif asset_arch == "universal":
                score += 30
            elif asset_arch == "x86":
                score -= 20

        if os_name == "windows":
            if any(k in low for k in ("win64", "windows", "win-x64", "win_x64", "x86_64-pc-windows", "windows-amd64", "windows_amd64", "windows_x86_64")):
                score += 35
            if "sciter" in low:
                score -= 12

            if low.endswith(".zip"):
                score += 42
                if repo_low in low:
                    score += 10
            elif low.endswith(".exe") and any(k in low for k in ("setup", "installer", "install")):
                score += 40
            elif low.endswith(".exe"):
                score += 18 if has_full_zip else 39  # Prefer runnable single .exe over .msi when no zip exists
            elif low.endswith(".msi"):
                score += 34
            elif low.endswith(".7z"):
                score += 12
        elif os_name == "macos":
            if any(k in low for k in ("darwin", "macos", "osx")):
                score += 35
            if low.endswith(".dmg"):
                score += 45
            elif low.endswith((".zip", ".tar.gz")):
                score += 30
            elif low.endswith(".pkg"):
                score += 28
        else:
            if "linux" in low:
                score += 35
            if low.endswith(".appimage"):
                score += 45
            elif low.endswith((".tar.gz", ".tar.xz", ".zip")):
                score += 30

        if size_mb >= 5.0:
            score += 8
        elif size_mb >= 1.0:
            score += 4

        scored.append((score, size_mb, a))

    if not scored:
        return None, assets

    scored.sort(key=lambda x: (x[0], x[1]), reverse=True)
    compatible_ranked = [x[2] for x in scored]
    ranked_names = {x["name"] for x in compatible_ranked}
    ranked_assets = list(compatible_ranked)
    for a in assets:
        if a["name"] not in ranked_names:
            ranked_assets.append(a)

    best_asset = compatible_ranked[0]
    if pattern:
        pat_low = pattern.lower()
        pat_match = next((a for a in compatible_ranked if pat_low in a["name"].lower()), None)
        if pat_match:
            best_asset = pat_match
    return best_asset, ranked_assets


def analyze_repository(repo_id: str, target_lang: str = "zh-CN") -> Dict[str, Any]:
    env = detect_environment()
    installed_ids = {a["app_id"].lower() for a in db.list_installed_apps()}
    recipe = get_recipe(repo_id)

    repo_data, err = github_get_json(f"https://api.github.com/repos/{repo_id}", cache_ttl=600)
    if not repo_data or not repo_data.get("full_name"):
        if recipe:
            repo_data = {
                "full_name": recipe["id"],
                "name": recipe["repo"],
                "owner": {"login": recipe["owner"], "avatar_url": f"https://github.com/{recipe['owner']}.png?size=96"},
                "stargazers_count": recipe.get("stars_fallback", 10000),
                "forks_count": int(recipe.get("stars_fallback", 10000) * 0.12),
                "language": recipe.get("language", ""),
                "html_url": f"https://github.com/{recipe['id']}",
                "description": recipe["tagline"],
                "default_branch": "main",
            }
        else:
            return {"error": err or f"无法获取仓库 {repo_id} 的信息"}

    enriched = _enrich_repo(repo_data, env, installed_ids)
    default_branch = repo_data.get("default_branch") or "main"

    # Fetch root contents, latest release & README in parallel (3x faster detail load!)
    with ThreadPoolExecutor(max_workers=3) as pool:
        f_contents = pool.submit(github_get_json, f"https://api.github.com/repos/{repo_id}/contents", 900)
        f_release = pool.submit(github_get_json, f"https://api.github.com/repos/{repo_id}/releases/latest", 900)
        f_readme = pool.submit(github_get_json, f"https://api.github.com/repos/{repo_id}/readme", 1200)
        contents, _ = f_contents.result()
        release_data, _ = f_release.result()
        readme_data, _ = f_readme.result()

    file_names = []
    if isinstance(contents, list):
        file_names = [c.get("name", "") for c in contents if isinstance(c, dict)]
    file_set = {f.lower() for f in file_names}

    release_assets = []
    release_tag = ""
    if isinstance(release_data, dict) and isinstance(release_data.get("assets"), list):
        release_tag = release_data.get("tag_name", "") or ""
        for a in release_data["assets"]:
            release_assets.append(
                {
                    "name": a.get("name", ""),
                    "size_mb": round((a.get("size") or 0) / (1024 * 1024), 2),
                    "download_url": a.get("browser_download_url", ""),
                }
            )

    # If GitHub REST API was rate-limited (403) and returned no assets, use rate-limit-free web fallback!
    if not release_assets:
        web_tag, web_assets = _fetch_release_assets_web_fallback(repo_id)
        if web_assets:
            release_assets = web_assets
            if not release_tag:
                release_tag = web_tag

    # Fetch README excerpt (and preserve raw links for store URL extraction)
    readme_excerpt = ""
    raw_md_full = ""
    if isinstance(readme_data, dict) and readme_data.get("content"):
        try:
            raw_md_full = base64.b64decode(readme_data["content"]).decode("utf-8", errors="ignore")
            # Strip HTML images/badges for clean readable excerpt
            cleaned = re.sub(r"<[^>]+>", "", raw_md_full)
            cleaned = re.sub(r"!\[[^\]]*\]\([^)]+\)", "", cleaned)
            cleaned = re.sub(r"\n{3,}", "\n\n", cleaned).strip()
            readme_excerpt = cleaned[:2600]
        except Exception:
            pass

    # Extract official browser extension store links if present in README
    store_links: Dict[str, str] = {}
    if raw_md_full:
        m_chrome = re.search(r"https://(?:chromewebstore\.google\.com|chrome\.google\.com/webstore)/detail/[^\s)\"'>]+", raw_md_full)
        m_edge = re.search(r"https://microsoftedge\.microsoft\.com/addons/detail/[^\s)\"'>]+", raw_md_full)
        m_firefox = re.search(r"https://addons\.mozilla\.org/[^\s)\"'>]+/addon/[^\s)\"'>]+", raw_md_full)
        m_vscode = re.search(r"https://marketplace\.visualstudio\.com/items\?itemName=[^\s)\"'>]+", raw_md_full)
        if m_chrome:
            store_links["chrome_store"] = m_chrome.group(0).rstrip(".,;")
        if m_edge:
            store_links["edge_store"] = m_edge.group(0).rstrip(".,;")
        if m_firefox:
            store_links["firefox_store"] = m_firefox.group(0).rstrip(".,;")
        if m_vscode:
            store_links["vscode_store"] = m_vscode.group(0).rstrip(".,;")

    # Detect special plugin types: browser extension, VS Code .vsix, Tampermonkey .user.js
    vsix_asset = next((a for a in release_assets if a["name"].lower().endswith(".vsix")), None)
    userscript_file = next((f for f in file_names if f.lower().endswith(".user.js")), None)
    crx_or_ext_asset = next(
        (
            a for a in release_assets
            if a["name"].lower().endswith(".crx")
            or any(k in a["name"].lower() for k in ("chrome", "edge", "chromium", "extension", "mv3")) and a["name"].lower().endswith(".zip")
        ),
        None,
    )
    topics_low = {t.lower() for t in (repo_data.get("topics") or [])}
    desc_low = (repo_data.get("description") or "").lower()
    is_browser_ext = (
        "manifest.json" in file_set
        or bool(crx_or_ext_asset)
        or bool(store_links.get("chrome_store") or store_links.get("edge_store"))
        or bool(topics_low & {"chrome-extension", "browser-extension", "webextension", "edge-extension", "firefox-addon"})
        or any(k in desc_low for k in ("chrome extension", "browser extension", "edge extension", "浏览器插件", "浏览器扩展"))
    )

    # Determine install strategy & UX installation mode (direct_launch | guided_steps | auto_plugin | docs_only)
    detected_strategy = enriched["install_type"]
    strategy_label = "官方认证配方"
    install_mode = "direct_launch"
    install_mode_label = "🟢 一步直装 · 下载即启动"
    steps_desc = list(enriched.get("install_steps_desc") or [])
    guided_steps: List[Dict[str, str]] = []
    matched_asset = None

    if recipe:
        strategy_label = "官方精选配方 (Verified)"
        pat = (recipe.get("release_patterns") or {}).get(env["os"], "")
        matched_asset, release_assets = _select_best_release_asset(
            release_assets,
            env["os"],
            enriched["repo"],
            pattern=pat,
        )
        if recipe.get("needs_docker") or recipe.get("env_fields"):
            install_mode = "guided_steps"
            install_mode_label = "🟡 向导式安装 · 填完配置一键启动"
    else:
        # Auto-detect best install method for arbitrary GitHub repo!
        matched_asset, release_assets = _select_best_release_asset(release_assets, env["os"], enriched["repo"])

        if enriched["is_docs_only"]:
            detected_strategy = "docs_only"
            install_mode = "docs_only"
            install_mode_label = "📖 文档/合集仓库 · 无需安装"
            strategy_label = "文档 / 资源清单类仓库"
            steps_desc = [
                "智能识别到该仓库为文档、教程或资源合集，无需编译或安装依赖",
                "仍支持一键克隆到本地离线阅读，或直接点击右上角前往 GitHub 浏览",
            ]
        elif vsix_asset:
            detected_strategy = "vscode_extension"
            matched_asset = vsix_asset
            install_mode = "auto_plugin"
            install_mode_label = "🟢 VS Code 插件 · 真一键自动装入编辑器"
            strategy_label = f"智能识别：VS Code 扩展插件 ({vsix_asset['name']})"
            steps_desc = [
                f"自动下载官方扩展包 {vsix_asset['name']} ({vsix_asset['size_mb']} MB)",
                "自动调用 `code --install-extension` 一键静默安装到本机 VS Code",
                "安装完成后重启/刷新 VS Code 即可直接使用",
            ]
            guided_steps = [
                {"step": "1", "title": "自动装入 VS Code", "desc": "系统会自动调用 VS Code 命令行把 .vsix 插件装进编辑器。"},
                {"step": "2", "title": "打开 VS Code 即可生效", "desc": "如未自动安装，也可在 VS Code 扩展栏点击右上角 `...` -> 从 VSIX 安装。"},
            ]
        elif userscript_file:
            detected_strategy = "userscript"
            install_mode = "guided_steps"
            install_mode_label = "🔵 油猴脚本 · 2步傻瓜装进浏览器"
            strategy_label = f"智能识别：油猴用户脚本 ({userscript_file})"
            raw_script_url = f"https://raw.githubusercontent.com/{repo_id}/{default_branch}/{userscript_file}"
            store_links["userscript_url"] = raw_script_url
            steps_desc = [
                f"定位到脚本文件 {userscript_file} 并保存到本地备份",
                "装完后点击【一键唤起油猴安装】，浏览器自动弹出确认安装界面",
            ]
            guided_steps = [
                {"step": "1", "title": "确认浏览器已装油猴 (Tampermonkey / ScriptCat)", "desc": "如果还没装，先点下方按钮去浏览器商店装一个油猴管理器（仅需一次）。"},
                {"step": "2", "title": "一键安装此脚本", "desc": "点击【打开脚本直链】，油猴会自动拦截并弹出“安装”大按钮，点一下即可生效！"},
            ]
        elif is_browser_ext:
            detected_strategy = "browser_extension"
            if crx_or_ext_asset:
                matched_asset = crx_or_ext_asset
            install_mode = "guided_steps"
            install_mode_label = "🔵 浏览器插件 · 自动备好 + 傻瓜向导加载"
            strategy_label = (
                f"智能识别：Chrome / Edge 浏览器插件 ({matched_asset['name']})"
                if matched_asset
                else "智能识别：Chrome / Edge 浏览器插件（源码自动打包/解压）"
            )
            steps_desc = [
                "自动下载并解压浏览器扩展完整目录（源码版将尝试自动构建出 dist 目录并定位 manifest.json）",
                "支持【⚡ 一键启动独立浏览器秒试用】（零手动操作，打开即带插件！）",
                "也提供傻瓜式 3 步引导（一键复制路径 + 自动打开扩展页）轻松装入你的主力浏览器",
            ]
            guided_steps = [
                {"step": "1", "title": "想先体验？直接点【独立窗口秒试用】", "desc": "无需任何手动设置，系统自动拉起一个已加载好该插件的独立 Chrome/Edge 窗口！"},
                {"step": "2", "title": "装进主力浏览器：复制路径 & 打开扩展页", "desc": "在 Chrome/Edge 地址栏打开 chrome://extensions（或 edge://extensions），打开右上角【开发者模式】。"},
                {"step": "3", "title": "点击【加载已解压的扩展程序】", "desc": "按 Ctrl+V 粘贴我们帮你复制好的插件文件夹路径并回车，3 秒完成安装！"},
            ]
        elif matched_asset:
            detected_strategy = "release_binary"
            install_mode = "direct_launch"
            install_mode_label = "🟢 一步直装 · 绿色包/安装程序即装即用"
            strategy_label = f"智能识别：官方预编译安装包 ({matched_asset['name']})"
            steps_desc = [
                f"从 GitHub Releases 自动下载适配 {env['os']} 的完整预编译包 ({matched_asset['size_mb']} MB)",
                "自动开启国内加速镜像并解压至独立沙箱目录，自动识别主程序与工作目录",
                "安装完成直接点击启动，随时可一键彻底卸载",
            ]
        elif "docker-compose.yml" in file_set or "docker-compose.yaml" in file_set or "compose.yml" in file_set:
            detected_strategy = "docker_compose"
            install_mode = "guided_steps"
            install_mode_label = "🟡 容器编排 · 需 Docker 环境一键拉起"
            strategy_label = "智能识别：Docker Compose 容器编排"
            enriched["needs_docker"] = True
            steps_desc = [
                "克隆仓库源码到独立沙箱目录并自动生成默认 .env 配置",
                "通过 Docker Compose 自动拉取并启动全套服务容器",
                "若本机未装 Docker，可点下方【一键补装 Docker】或导出脚本去服务器运行",
            ]
            guided_steps = [
                {"step": "1", "title": "确保 Docker Desktop 已安装并处于运行状态", "desc": "若未安装，可直接点击下方【一键安装 Docker Desktop】按钮。"},
                {"step": "2", "title": "一键拉取并启动服务", "desc": "安装完成后在【已安装管理】中点击“打开界面”即可访问。"},
            ]
        elif "requirements.txt" in file_set or "pyproject.toml" in file_set or "setup.py" in file_set:
            detected_strategy = "git_python_venv"
            install_mode = "direct_launch"
            install_mode_label = "🟢 Python 沙箱一键装 · 自动隔离环境"
            strategy_label = "智能识别：Python 独立虚拟环境一键安装"
            steps_desc = [
                "克隆项目源码到独立目录（支持国内镜像加速）",
                "自动创建隔离 Python .venv 虚拟环境，绝不污染系统环境",
                "自动切换清华镜像源安装依赖，并智能探测启动入口（app.py / main.py / webui.py）",
            ]
            if ".env.example" in file_set or ".env.sample" in file_set:
                install_mode = "guided_steps"
                install_mode_label = "🟡 装完需填配置 · 提供可视化配置引导"
                guided_steps = [
                    {"step": "1", "title": "自动准备环境与默认 .env 配置", "desc": "安装时会自动把 .env.example 复制为 .env 配置文件。"},
                    {"step": "2", "title": "按需填写 API Key 等参数", "desc": "安装完成后在【已安装管理】点【打开配置文件】填入密钥，再点一键启动即可。"},
                ]
        elif "package.json" in file_set:
            detected_strategy = "git_node"
            is_mcp_repo = (
                "mcp.json" in file_set
                or ".cursor-plugin" in file_set
                or ".claude-plugin" in file_set
                or bool(topics_low & {"mcp", "mcp-server", "model-context-protocol"})
                or "mcp server" in desc_low
                or "model context protocol" in desc_low
            )
            is_cli_repo = (not is_mcp_repo) and (
                bool(topics_low & {"cli", "command-line", "terminal"})
                or any(k in desc_low for k in ("command-line", "command line", "cli tool", "from your terminal"))
            )
            if is_mcp_repo:
                install_mode = "guided_steps"
                install_mode_label = "🔌 MCP / AI 命令行工具 · 无独立窗口，装完按向导接入"
                strategy_label = "智能识别：MCP Server / CLI 工具（需接入 AI 客户端或终端使用）"
                steps_desc = [
                    "克隆项目源码到独立沙箱目录，自动使用最新版 Node.js 安装依赖",
                    "若项目包含 build / build:cached 构建脚本，将自动编译运行时",
                    "装完后在【已安装管理】提供一键复制的 MCP 接入配置与终端命令教程",
                ]
                guided_steps = [
                    {"step": "1", "title": "注意：此类工具没有独立桌面窗口或网页界面", "desc": "它是给 Cursor / Claude Code / Antigravity 等 AI 助手调用的扩展能力，或在命令行里直接运行。"},
                    {"step": "2", "title": "装完一键复制 MCP 配置接入 AI 客户端", "desc": "安装完成后在【已安装管理】卡片内点击【📋 复制 MCP 配置】，粘贴到你的 AI 工具 MCP 设置即可。"},
                    {"step": "3", "title": "也可直接在专属终端里敲命令使用", "desc": "点击卡片上的【💻 打开专属终端】，复制示例命令即可体验 CLI 功能。"},
                ]
            elif is_cli_repo:
                install_mode = "guided_steps"
                install_mode_label = "💻 命令行工具 · 装完在专属终端运行"
                strategy_label = "智能识别：Node.js 命令行工具（无图形界面）"
                steps_desc = [
                    "克隆项目源码到独立沙箱目录，自动安装依赖并在需要时编译",
                    "装完后在【已安装管理】点击【💻 打开专属终端】运行命令",
                ]
                guided_steps = [
                    {"step": "1", "title": "此类项目为命令行工具（无弹窗界面）", "desc": "安装完成后直接打开专属终端输入命令即可使用。"},
                    {"step": "2", "title": "查看卡片内新手教程与示例命令", "desc": "我们会自动读取 package.json 生成可直接复制的运行命令。"},
                ]
            else:
                install_mode = "guided_steps"
                install_mode_label = "🟡 Node.js 应用 · 自动装依赖并启动服务"
                strategy_label = "智能识别：Node.js 项目一键拉取与装依赖"
                steps_desc = [
                    "克隆项目源码到独立沙箱目录",
                    "自动使用国内 npm 镜像源执行 npm install 安装依赖",
                    "自动识别 dev / start 启动命令，装完点启动并在日志中查看访问地址",
                ]
                guided_steps = [
                    {"step": "1", "title": "检查 Node.js 版本（推荐 Node 18/20 LTS）", "desc": "如本机 Node 版本过旧，可直接点下方【一键升级 Node.js LTS】。"},
                    {"step": "2", "title": "一键启动并查看本地访问地址", "desc": "启动后若为网页应用，日志里会显示 http://localhost:xxxx 链接，点击即可访问。"},
                ]
        else:
            detected_strategy = "git_clone_only"
            install_mode = "guided_steps"
            install_mode_label = "🔵 源码克隆 · 附带傻瓜上手指引"
            strategy_label = "智能识别：一键克隆源码到隔离沙箱"
            steps_desc = [
                "使用高速镜像一键克隆完整源码到独立目录",
                "安装完成后可点击【打开目录】或查看下方 README 中文翻译按步骤使用",
            ]
            guided_steps = [
                {"step": "1", "title": "已完成源码一键拉取", "desc": "该仓库没有标准预编译包或单一安装清单，已完整下载到独立目录。"},
                {"step": "2", "title": "查看中文翻译后的 README 操作指引", "desc": "点击【一键翻译 README】可查看作者原版使用说明，或点击【打开目录】直接查看文件。"},
            ]

    enriched["install_type"] = detected_strategy
    enriched["install_mode"] = install_mode
    enriched["install_mode_label"] = install_mode_label
    enriched["strategy_label"] = strategy_label
    enriched["install_steps_desc"] = steps_desc
    enriched["guided_steps"] = guided_steps
    enriched["store_links"] = store_links
    enriched["has_env_example"] = (".env.example" in file_set) or (".env.sample" in file_set)
    enriched["default_branch"] = default_branch
    # Extract official checksum files (SHA256SUMS, *.sha256, checksums.txt, *.DIGEST) for post-download integrity verification
    checksum_assets = [
        a for a in release_assets
        if (any(k in a["name"].lower() for k in ("sha256", "checksum", "shasum")) or a["name"].lower().endswith(".digest"))
        and not a["name"].lower().endswith((".sig", ".asc"))
    ]

    enriched["root_files"] = file_names[:30]
    enriched["release_tag"] = release_tag
    enriched["release_assets"] = release_assets[:20]
    enriched["checksum_assets"] = checksum_assets[:8]
    enriched["matched_asset"] = matched_asset
    enriched["readme_excerpt"] = readme_excerpt
    enriched["feedback"] = db.get_feedback_summary(repo_id)
    enriched["compatibility"] = evaluate_compatibility(enriched, env)
    enriched["recipe"] = recipe
    enriched["warning"] = err
    translator.translate_repo_items([enriched], target_lang=target_lang)
    return enriched
