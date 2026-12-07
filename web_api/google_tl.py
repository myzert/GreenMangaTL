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
        try:
            resp = session.get(
                "https://translate.googleapis.com/translate_a/single",
                params={"client": "gtx", "sl": sl, "tl": tl, "dt": "t", "q": cleaned},
                timeout=10,
            )
            resp.raise_for_status()
            data = resp.json()
            translated = "".join(part[0] for part in (data[0] or []) if part and part[0])
            out.append(translated or cleaned)
        except Exception:
            out.append(cleaned)
    return out


async def translate_google_batch(texts: List[str], target_lang: str = "IND", source_lang: str = "auto") -> List[str]:
    return await asyncio.to_thread(translate_google_sync, texts, target_lang, source_lang)
