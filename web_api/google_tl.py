"""Standalone, fast Google Translate client for GreenMangaTL (no API key required)."""

import asyncio
from typing import List
import requests

_LANG_MAP = {
    "IND": "id",
    "ID": "id",
    "ENG": "en",
    "EN": "en",
    "JPN": "ja",
    "JA": "ja",
    "KOR": "ko",
    "KO": "ko",
    "CHS": "zh-CN",
    "CHT": "zh-TW",
    "ZHO": "zh-CN",
    "SPA": "es",
    "FRA": "fr",
    "DEU": "de",
    "RUS": "ru",
    "THA": "th",
    "VIE": "vi",
    "MSA": "ms",
}


def _to_google_lang(code: str) -> str:
    c = (code or "IND").strip()
    return _LANG_MAP.get(c.upper(), c.lower())


def _translate_one(session: requests.Session, text: str, sl: str, tl: str) -> str:
    # Primary: clients5.google.com (reliable, low-latency, avoids gtx Sorry page)
    try:
        r = session.get(
            "https://clients5.google.com/translate_a/t",
            params={"client": "dict-chrome-ex", "sl": sl, "tl": tl, "q": text},
            timeout=10,
        )
        if r.ok and r.text.lstrip().startswith("["):
            data = r.json()
            if isinstance(data, list) and data:
                if isinstance(data[0], list) and data[0]:
                    return str(data[0][0])
                if isinstance(data[0], str):
                    return data[0]
    except Exception:
        pass

    # Fallback: translate.googleapis.com
    try:
        r = session.get(
            "https://translate.googleapis.com/translate_a/single",
            params={"client": "gtx", "sl": sl, "tl": tl, "dt": "t", "q": text},
            timeout=10,
        )
        if r.ok and r.text.lstrip().startswith("["):
            data = r.json()
            translated = "".join(part[0] for part in (data[0] or []) if part and part[0])
            if translated:
                return translated
    except Exception:
        pass

    return text


def translate_google_sync(texts: List[str], target_lang: str = "IND", source_lang: str = "auto") -> List[str]:
    tl = _to_google_lang(target_lang)
    sl = "auto" if not source_lang or source_lang == "auto" else _to_google_lang(source_lang)
    out: List[str] = []
    session = requests.Session()
    session.headers.update({"User-Agent": "Mozilla/5.0"})

    for text in texts:
        cleaned = (text or "").strip()
        if not cleaned:
            out.append("")
            continue
        out.append(_translate_one(session, cleaned, sl, tl))
    return out


async def translate_google_batch(texts: List[str], target_lang: str = "IND", source_lang: str = "auto") -> List[str]:
    return await asyncio.to_thread(translate_google_sync, texts, target_lang, source_lang)
