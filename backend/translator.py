import hashlib
import json
import re
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from typing import Any, Dict, List, Optional, Tuple

from . import db

SUPPORTED_LANGS = {
    "zh-CN": {"name": "Simplified Chinese", "google": "zh-CN", "mymemory": "zh-CN"},
    "zh-TW": {"name": "Traditional Chinese", "google": "zh-TW", "mymemory": "zh-TW"},
    "en": {"name": "English", "google": "en", "mymemory": "en"},
    "ja": {"name": "Japanese", "google": "ja", "mymemory": "ja"},
    "ko": {"name": "Korean", "google": "ko", "mymemory": "ko"},
}


def normalize_lang(lang: Optional[str]) -> str:
    if not lang:
        return "zh-CN"
    raw = lang.strip()
    if raw in SUPPORTED_LANGS:
        return raw
    low = raw.lower()
    if low.startswith("zh-tw") or low.startswith("zh-hk") or low.startswith("zh-hant"):
        return "zh-TW"
    if low.startswith("zh"):
        return "zh-CN"
    if low.startswith("ja"):
        return "ja"
    if low.startswith("ko"):
        return "ko"
    if low.startswith("en"):
        return "en"
    return "zh-CN"


def _looks_like_target_lang(text: str, target_lang: str) -> bool:
    if not text or len(text.strip()) < 2:
        return True
    s = text.strip()
    total = max(1, len(re.sub(r"[\s0-9\W_]+", "", s)))
    cjk = len(re.findall(r"[\u4e00-\u9fff]", s))
    kana = len(re.findall(r"[\u3040-\u30ff]", s))
    hangul = len(re.findall(r"[\uac00-\ud7af]", s))
    latin = len(re.findall(r"[A-Za-z]", s))

    if target_lang == "zh-CN":
        # Already predominantly Chinese (and not Japanese kana)
        return cjk >= 3 and (cjk / total) >= 0.22 and kana == 0
    if target_lang == "en":
        return latin >= 4 and (cjk + kana + hangul) == 0
    if target_lang == "ja":
        return kana >= 2
    if target_lang == "ko":
        return hangul >= 2
    return False


def _cache_key(text: str, target_lang: str) -> str:
    digest = hashlib.md5(text.strip().encode("utf-8")).hexdigest()
    return f"{target_lang}:{digest}"


def _translate_via_llm(text: str, target_lang: str, settings: Dict[str, Any]) -> Optional[str]:
    api_key = (settings.get("llm_api_key") or "").strip()
    if not api_key:
        return None
    base = (settings.get("llm_api_base") or "https://api.openai.com/v1").rstrip("/")
    model = (settings.get("llm_model") or "gpt-4o-mini").strip()
    lang_name = SUPPORTED_LANGS[target_lang]["name"]
    url = base if base.endswith("/chat/completions") else f"{base}/chat/completions"

    payload = {
        "model": model,
        "temperature": 0.2,
        "messages": [
            {
                "role": "system",
                "content": f"Translate the following open-source software text accurately and naturally into {lang_name}. Keep technical terms, code snippets, and project names intact. Output only the translated text.",
            },
            {"role": "user", "content": text},
        ],
    }
    req = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers={
            "Content-Type": "application/json",
            "Authorization": f"Bearer {api_key}",
            "User-Agent": "GitStore-Translator/1.0",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            data = json.loads(resp.read().decode("utf-8"))
            content = data["choices"][0]["message"]["content"].strip()
            return content if content else None
    except Exception:
        return None


def _translate_via_google(text: str, target_lang: str) -> Optional[str]:
    tl = SUPPORTED_LANGS[target_lang]["google"]
    qs = urllib.parse.urlencode({"client": "gtx", "sl": "auto", "tl": tl, "dt": "t", "q": text})
    url = f"https://translate.googleapis.com/translate_a/single?{qs}"
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    try:
        with urllib.request.urlopen(req, timeout=5) as resp:
            data = json.loads(resp.read().decode("utf-8"))
            if isinstance(data, list) and data and isinstance(data[0], list):
                parts = [seg[0] for seg in data[0] if isinstance(seg, list) and seg and seg[0]]
                out = "".join(parts).strip()
                return out if out else None
    except Exception:
        pass
    return None


def _batch_translate_texts(texts: List[str], target_lang: str) -> Dict[str, str]:
    """Batch-translate uncached short strings in 1-3 HTTP calls instead of N calls."""
    lang = normalize_lang(target_lang)
    settings = db.get_settings()
    result_map: Dict[str, str] = {}
    to_fetch: List[str] = []

    for raw in texts:
        s = (raw or "").strip()
        if not s or s in result_map:
            continue
        if _looks_like_target_lang(s, lang):
            result_map[s] = s
            continue
        cached = db.translation_get(_cache_key(s, lang))
        if cached is not None:
            result_map[s] = cached
        else:
            to_fetch.append(s)

    if not to_fetch:
        return result_map

    # If user explicitly configured LLM, use parallel single calls with LLM
    if settings.get("llm_api_key"):
        def _one(s: str) -> Tuple[str, str]:
            t, _ = translate_text(s, target_lang=lang)
            return s, t
        with ThreadPoolExecutor(max_workers=6) as pool:
            for k, v in pool.map(_one, to_fetch):
                result_map[k] = v
        return result_map

    # Group into small newline-joined batches (<= 1400 chars, <= 12 lines each) for blazing fast Google Translate
    batches: List[List[str]] = []
    cur: List[str] = []
    cur_len = 0
    for s in to_fetch:
        single_line = re.sub(r"\s+", " ", s).strip()
        if cur and (cur_len + len(single_line) > 1350 or len(cur) >= 12):
            batches.append(cur)
            cur = []
            cur_len = 0
        cur.append(s)
        cur_len += len(single_line) + 2
    if cur:
        batches.append(cur)

    def _run_batch(batch: List[str]) -> Dict[str, str]:
        out: Dict[str, str] = {}
        # Prefix each line with an index marker so even multi-line translations align cleanly
        numbered = [f"[{i}] " + re.sub(r"\s+", " ", s).strip() for i, s in enumerate(batch)]
        joined = "\n".join(numbered)
        translated_block = _translate_via_google(joined, lang)
        if translated_block:
            # Parse [0] ... [1] ... segments
            matches = list(re.finditer(r"\[(\d+)\]\s*", translated_block))
            if matches:
                for idx_m, m in enumerate(matches):
                    item_idx = int(m.group(1))
                    start = m.end()
                    end = matches[idx_m + 1].start() if idx_m + 1 < len(matches) else len(translated_block)
                    val = translated_block[start:end].strip()
                    if 0 <= item_idx < len(batch) and val:
                        orig = batch[item_idx]
                        db.translation_set(_cache_key(orig, lang), lang, val, provider="google_batch")
                        out[orig] = val
                if len(out) >= max(1, len(batch) - 2):
                    for orig in batch:
                        out.setdefault(orig, orig)
                    return out

        # Fast parallel fallback with tight budget so UI never hangs
        missing = [s for s in batch if s not in out]
        if missing:
            def _single(orig: str) -> Tuple[str, str]:
                t = _translate_via_google(orig, lang)
                if t:
                    db.translation_set(_cache_key(orig, lang), lang, t, provider="google")
                    return orig, t
                return orig, orig

            with ThreadPoolExecutor(max_workers=6) as subpool:
                for k, v in subpool.map(_single, missing):
                    out[k] = v
        return out

    with ThreadPoolExecutor(max_workers=4) as pool:
        for part in pool.map(_run_batch, batches):
            result_map.update(part)

    return result_map


def _translate_via_mymemory(text: str, target_lang: str) -> Optional[str]:
    if len(text) > 480:
        return None
    tl = SUPPORTED_LANGS[target_lang]["mymemory"]
    # MyMemory requires explicit source lang; assume en unless text contains CJK
    src = "zh-CN" if re.search(r"[\u4e00-\u9fff]", text) else "en"
    if src == tl:
        return text
    qs = urllib.parse.urlencode({"q": text, "langpair": f"{src}|{tl}"})
    url = f"https://api.mymemory.translated.net/get?{qs}"
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    try:
        with urllib.request.urlopen(req, timeout=8) as resp:
            data = json.loads(resp.read().decode("utf-8"))
            translated = ((data.get("responseData") or {}).get("translatedText") or "").strip()
            if translated and "MYMEMORY WARNING" not in translated.upper():
                return translated
    except Exception:
        pass
    return None


def translate_text(text: str, target_lang: str = "zh-CN", force: bool = False) -> Tuple[str, bool]:
    """Returns (result_text, was_translated)."""
    if not text or not text.strip():
        return text, False

    lang = normalize_lang(target_lang)
    clean = text.strip()
    if not force and _looks_like_target_lang(clean, lang):
        return clean, False

    ck = _cache_key(clean, lang)
    cached = db.translation_get(ck)
    if cached is not None:
        return cached, (cached.strip() != clean)

    settings = db.get_settings()
    translated = None
    provider = "google"

    if settings.get("llm_api_key"):
        translated = _translate_via_llm(clean, lang, settings)
        if translated:
            provider = "llm"

    if not translated:
        translated = _translate_via_google(clean, lang)
        provider = "google"

    if not translated:
        translated = _translate_via_mymemory(clean, lang)
        provider = "mymemory"

    if translated and translated.strip():
        db.translation_set(ck, lang, translated.strip(), provider=provider)
        return translated.strip(), (translated.strip() != clean)

    return clean, False


def translate_long_text(text: str, target_lang: str = "zh-CN") -> Tuple[str, bool]:
    """Translate multi-paragraph README text cleanly while preserving structure."""
    if not text or not text.strip():
        return text, False

    lang = normalize_lang(target_lang)
    ck = _cache_key("LONG::" + text[:4000], lang)
    cached = db.translation_get(ck)
    if cached is not None:
        return cached, True

    paragraphs = re.split(r"(\n\s*\n)", text[:3200])
    chunks: List[str] = []
    buf = ""
    for part in paragraphs:
        if len(buf) + len(part) > 750 and buf.strip():
            chunks.append(buf)
            buf = part
        else:
            buf += part
    if buf:
        chunks.append(buf)

    def _work(c: str) -> str:
        if not c.strip():
            return c
        res, _ = translate_text(c, target_lang=lang, force=True)
        return res

    with ThreadPoolExecutor(max_workers=4) as pool:
        results = list(pool.map(_work, chunks))

    joined = "\n\n".join(r.strip() for r in results if r is not None).strip()
    if joined and joined != text.strip():
        db.translation_set(ck, lang, joined, provider="multi")
        return joined, True
    return text, False


def translate_repo_items(items: List[Dict[str, Any]], target_lang: str = "zh-CN") -> List[Dict[str, Any]]:
    settings = db.get_settings()
    if not settings.get("auto_translate", True):
        return items

    lang = normalize_lang(target_lang)

    # Collect all strings to translate in batch (only tagline + name for list cards; description if different)
    texts_to_translate: List[str] = []
    for item in items:
        orig_tag = (item.get("tagline") or "").strip()
        orig_desc = (item.get("description") or orig_tag).strip()
        orig_name = (item.get("name") or item.get("repo") or "").strip()
        item["original_tagline"] = orig_tag
        item["original_description"] = orig_desc
        item["original_name"] = orig_name

        if orig_tag:
            texts_to_translate.append(orig_tag)
        if lang != "zh-CN" and item.get("verified") and orig_name:
            texts_to_translate.append(orig_name)
        if orig_desc and orig_desc != orig_tag and len(items) <= 3:
            # Full description only needed in detail view (list cards display tagline)
            texts_to_translate.append(orig_desc)

    tmap = _batch_translate_texts(texts_to_translate, lang)

    cat_labels = {
        "zh-CN": {
            "ai": "AI 与大模型", "productivity": "效率与笔记", "selfhosted": "自托管与 NAS",
            "media": "影音与创作", "devtools": "开发与终端", "system": "系统与美化",
            "network": "网络与下载", "extensions": "浏览器与插件", "security": "隐私与安全", "design": "设计与图像",
        },
        "zh-TW": {
            "ai": "AI 與大模型", "productivity": "效率與筆記", "selfhosted": "自託管與 NAS",
            "media": "影音與創作", "devtools": "開發與終端", "system": "系統與美化",
            "network": "網路與下載", "extensions": "瀏覽器與外掛", "security": "隱私與安全", "design": "設計與圖像",
        },
        "en": {
            "ai": "AI & LLMs", "productivity": "Productivity", "selfhosted": "Self-Hosted",
            "media": "Media & Video", "devtools": "Dev & Terminal", "system": "System & OS",
            "network": "Network & Sync", "extensions": "Browser Add-ons", "security": "Privacy & Security", "design": "Design & Image",
        },
        "ja": {
            "ai": "AI・LLM", "productivity": "効率化・ノート", "selfhosted": "セルフホスト",
            "media": "動画・音声", "devtools": "開発・ターミナル", "system": "システム",
            "network": "通信・ダウンロード", "extensions": "ブラウザ拡張", "security": "プライバシー", "design": "デザイン・画像",
        },
        "ko": {
            "ai": "AI 및 LLM", "productivity": "생산성·노트", "selfhosted": "셀프호스팅",
            "media": "미디어·영상", "devtools": "개발·터미널", "system": "시스템",
            "network": "네트워크·다운로드", "extensions": "브라우저 확장", "security": "보안·프라이버시", "design": "디자인·이미지",
        },
    }

    for item in items:
        orig_tag = item["original_tagline"]
        orig_desc = item["original_description"]
        orig_name = item["original_name"]

        t_tag = tmap.get(orig_tag, orig_tag)
        item["tagline"] = t_tag
        item["translated"] = bool(t_tag and t_tag != orig_tag)

        if lang != "zh-CN" and item.get("verified"):
            item["name"] = tmap.get(orig_name, orig_name)

        if orig_desc in tmap:
            item["description"] = tmap[orig_desc]
            item["translated"] = item["translated"] or (item["description"] != orig_desc)
        else:
            item["description"] = t_tag

        cat = item.get("category", "devtools")
        item["category_label"] = cat_labels.get(lang, cat_labels["zh-CN"]).get(cat, item.get("category_label", ""))

    return items
