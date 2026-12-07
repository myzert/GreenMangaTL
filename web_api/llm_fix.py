"""Runtime fixes for manga-image-translator LLM & Google Translate configuration."""

import importlib
import os
from typing import Optional

from manga_translator.config import Translator
from manga_translator.translators import keys as mit_keys
from manga_translator.translators import translator_cache

# Override broken/outdated defaults in manga-image-translator/keys.py
if getattr(mit_keys, "OPENAI_MODEL", "") in ("", "gpt-6-luna"):
    mit_keys.OPENAI_MODEL = os.environ.get("OPENAI_MODEL", "gpt-4o-mini")
if getattr(mit_keys, "GEMINI_MODEL", "") in ("", "gemini-1.5-flash-002"):
    mit_keys.GEMINI_MODEL = os.environ.get("GEMINI_MODEL", "gemini-2.0-flash")

_MODULE_MAP = {
    "chatgpt": ("manga_translator.translators.chatgpt", "OPENAI_API_KEY", "OPENAI_MODEL", "OPENAI_API_BASE"),
    "chatgpt_2stage": ("manga_translator.translators.chatgpt_2stage", "OPENAI_API_KEY", "OPENAI_MODEL", "OPENAI_API_BASE"),
    "gemini": ("manga_translator.translators.gemini", "GEMINI_API_KEY", "GEMINI_MODEL", None),
    "gemini_2stage": ("manga_translator.translators.gemini_2stage", "GEMINI_API_KEY", "GEMINI_MODEL", None),
    "deepseek": ("manga_translator.translators.deepseek", "DEEPSEEK_API_KEY", "DEEPSEEK_MODEL", "DEEPSEEK_API_BASE"),
    "groq": ("manga_translator.translators.groq", "GROQ_API_KEY", "GROQ_MODEL", None),
    "custom_openai": ("manga_translator.translators.custom_openai", "CUSTOM_OPENAI_API_KEY", "CUSTOM_OPENAI_MODEL", "CUSTOM_OPENAI_API_BASE"),
    "api_route": ("manga_translator.translators.api_route", "API_ROUTE_API_KEY", "API_ROUTE_MODEL", "API_ROUTE_API_BASE"),
    "atlascloud": ("manga_translator.translators.atlascloud", "ATLASCLOUD_API_KEY", "ATLASCLOUD_MODEL", "ATLASCLOUD_API_BASE"),
}


def apply_translator_overrides(
    translator_name: str,
    api_key: Optional[str] = None,
    llm_model: Optional[str] = None,
    api_base: Optional[str] = None,
) -> None:
    """Propagate per-request API key, model, and base URL into keys.py, module globals, and clear cache."""
    spec = _MODULE_MAP.get(translator_name)
    if not spec:
        return

    mod_name, key_var, model_var, base_var = spec
    changed = False

    try:
        mod = importlib.import_module(mod_name)
    except Exception:
        mod = None

    if api_key and api_key.strip():
        val = api_key.strip()
        os.environ[key_var] = val
        setattr(mit_keys, key_var, val)
        if mod is not None:
            setattr(mod, key_var, val)
        changed = True

    if llm_model and llm_model.strip():
        val = llm_model.strip()
        os.environ[model_var] = val
        setattr(mit_keys, model_var, val)
        if mod is not None:
            setattr(mod, model_var, val)
        changed = True
    elif mod is not None:
        # Ensure patched defaults (e.g. gpt-4o-mini / gemini-2.0-flash) are synced to module
        setattr(mod, model_var, getattr(mit_keys, model_var))

    if base_var and api_base and api_base.strip():
        val = api_base.strip()
        os.environ[base_var] = val
        setattr(mit_keys, base_var, val)
        if mod is not None:
            setattr(mod, base_var, val)
        changed = True

    if changed:
        try:
            translator_cache.pop(Translator(translator_name), None)
        except Exception:
            translator_cache.clear()
