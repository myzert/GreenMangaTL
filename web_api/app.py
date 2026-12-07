#!/usr/bin/env python3
"""GreenMangaTL REST API Engine (GPL-v3) — CV Bubble/Text/Coordinate Detection, OCR, Google Translate & LLM Pipeline."""

import asyncio
import base64
import gc
import hashlib
import hmac
import json
import os
import re
import secrets
import sys
import threading
import time
import traceback
import uuid
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any, Dict, List, Optional

import cv2
import numpy as np
import requests
import torch
from dotenv import load_dotenv
from fastapi import Depends, FastAPI, File, Form, HTTPException, Security, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, HTMLResponse, Response, StreamingResponse
from fastapi.security import APIKeyHeader, HTTPAuthorizationCredentials, HTTPBearer
from PIL import Image, ImageDraw, ImageFont
from pydantic import BaseModel, Field

BASE_DIR = Path(__file__).resolve().parent
load_dotenv(BASE_DIR / ".env")
load_dotenv(BASE_DIR.parent / ".env")

MIT_ROOT = Path(os.environ.get("MIT_ROOT", str(BASE_DIR.parent / "manga-image-translator"))).resolve()
if str(MIT_ROOT) not in sys.path:
    sys.path.insert(0, str(MIT_ROOT))
if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))

from manga_translator import MangaTranslator  # noqa: E402
from manga_translator.config import (  # noqa: E402
    Alignment,
    Config,
    Detector,
    DetectorConfig,
    Direction,
    Inpainter,
    InpainterConfig,
    Ocr,
    OcrConfig,
    RenderConfig,
    Renderer,
    Translator,
    TranslatorConfig,
)
from manga_translator.translators import TranslatorChain, dispatch as mit_dispatch  # noqa: E402
from manga_translator.utils import TextBlock  # noqa: E402
from batch_manager import _batches, cancel_batch, create_batch, extract_images_from_uploads, get_batch, run_batch_job  # noqa: E402
from cv_detector import (  # noqa: E402
    _rtdetr_model,
    build_structured_cv_output,
    detect_language,
    detect_rtdetr_v2,
    find_bubble_for_region,
    generate_text_masks,
    get_compute_device,
    is_rtdetr_available,
    normalize_bbox,
    sort_reading_order,
)
from google_tl import translate_google_batch, translate_google_sync  # noqa: E402
from llm_fix import apply_translator_overrides  # noqa: E402
from postprocess import postprocess_manga_text  # noqa: E402

PAGES_DIR = BASE_DIR / "pages_store"
MASKS_DIR = BASE_DIR / "masks_store"
FONTS_DIR = MIT_ROOT / "fonts"
PAGES_DIR.mkdir(parents=True, exist_ok=True)
MASKS_DIR.mkdir(parents=True, exist_ok=True)

APP_NAME = "GreenMangaTL"
APP_VERSION = "3.0.0"

AUTH_ENABLED = os.environ.get("GM_AUTH_ENABLED", "true").lower() in {"1", "true", "yes", "on"}
AUTH_USERNAME = os.environ.get("GM_USERNAME") or os.environ.get("TL_USERNAME", "admin")
AUTH_PASSWORD = os.environ.get("GM_PASSWORD") or os.environ.get("TL_PASSWORD", "admin")
API_KEY_SECRET = os.environ.get("GM_API_KEY") or os.environ.get("TL_API_KEY", "gmtl_live_change_me")
SESSION_SECRET = os.environ.get("GM_SESSION_SECRET") or os.environ.get("TL_SESSION_SECRET") or secrets.token_hex(32)
DISCORD_STATUS_WEBHOOK = os.environ.get("DISCORD_STATUS_WEBHOOK", "")
NH_API_KEY = os.environ.get("NH_API_KEY", "")

DEFAULT_DETECTOR = os.environ.get("GM_DEFAULT_DETECTOR", "default")
DEFAULT_OCR = os.environ.get("GM_DEFAULT_OCR", "48px")
DEFAULT_INPAINTER = os.environ.get("GM_DEFAULT_INPAINTER", "lama_large")
DEFAULT_TRANSLATOR = os.environ.get("GM_DEFAULT_TRANSLATOR", "google")


def _print_startup_banner() -> None:
    host = os.environ.get("GM_HOST", "0.0.0.0")
    port = os.environ.get("GM_PORT", os.environ.get("SERVER_PORT", "8080"))
    gpu = os.environ.get("MIT_USE_GPU", "0") == "1"
    print(
        f"""
============================================================
   ____                     __  __                         _____ _
  / ___|_ __ ___  ___ _ __ |  \\/  | __ _ _ __   __ _  __ _|_   _| |
 | |  _| '__/ _ \\/ _ \\ '_ \\| |\\/| |/ _` | '_ \\ / _` |/ _` | | | | |
 | |_| | | |  __/  __/ | | | |  | | (_| | | | | (_| | (_| | | | | |___
  \\____|_|  \\___|\\___|_| |_|_|  |_|\\__,_|_| |_|\\__,_|\\__,_| |_| |_____|

  {APP_NAME} REST API v{APP_VERSION} (GPL-v3)
  Server    : http://{host}:{port}
  OpenAPI   : http://{host}:{port}/docs  |  /redoc  |  /openapi.json
  Auth      : {"ENABLED (Password + X-API-Key)" if AUTH_ENABLED else "DISABLED"}
  Compute   : {"CUDA GPU" if gpu else "CPU"} (TORCH_THREADS={os.environ.get("TORCH_THREADS", "4")})
  RT-DETR-v2: {"Available" if is_rtdetr_available() else "Not installed (using CTD/DBNet)"}
  Translator: {DEFAULT_TRANSLATOR} (default) + Fixed LLM Support
============================================================
""".strip()
    )


@asynccontextmanager
async def lifespan(_app: FastAPI):
    _print_startup_banner()
    yield


app = FastAPI(
    title=f"{APP_NAME} API",
    description=(
        "GreenMangaTL (GPL-v3) Standalone REST API for Manga/Manhwa/Manhua Computer Vision & Translation: "
        "RT-DETR-v2 / CTD Bubble & Text Coordinate Detection, Multilingual OCR, Google Translate & Fixed LLM Translators, "
        "Inpainting, and Typesetting."
    ),
    version=APP_VERSION,
    license_info={"name": "GNU General Public License v3.0", "url": "https://www.gnu.org/licenses/gpl-3.0.html"},
    docs_url="/docs",
    redoc_url="/redoc",
    openapi_url="/openapi.json",
    lifespan=lifespan,
)

cors_origins = [o.strip() for o in os.environ.get("GM_CORS_ORIGINS", "*").split(",") if o.strip()]
app.add_middleware(
    CORSMiddleware,
    allow_origins=cors_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

api_key_header = APIKeyHeader(name="X-API-Key", auto_error=False)
bearer_scheme = HTTPBearer(auto_error=False)

_engine: Optional[MangaTranslator] = None
_engine_thread_lock = threading.Lock()
_pages_store: Dict[str, Dict[str, Any]] = {}
_debug_store: Dict[str, Dict[str, Any]] = {}

_SERVER_STARTED_AT = time.time()
_server_stats: Dict[str, Any] = {
    "total_requests": 0,
    "active_requests": 0,
    "failed_requests": 0,
    "pages_processed": 0,
    "total_bubbles": 0,
    "total_text_regions": 0,
    "recent_jobs": [],
}


def _record_job_metric(endpoint: str, filename: str, status: str, duration_ms: int, detail: str = "", bubbles: int = 0, regions: int = 0) -> None:
    _server_stats["pages_processed"] += 1
    _server_stats["total_bubbles"] += bubbles
    _server_stats["total_text_regions"] += regions
    if status != "ok":
        _server_stats["failed_requests"] += 1
    _server_stats["recent_jobs"].append(
        {
            "time": time.strftime("%H:%M:%S"),
            "endpoint": endpoint,
            "filename": filename,
            "status": status,
            "duration_ms": duration_ms,
            "detail": detail,
        }
    )
    if len(_server_stats["recent_jobs"]) > 20:
        _server_stats["recent_jobs"] = _server_stats["recent_jobs"][-20:]


def _get_ram_info() -> Dict[str, float]:
    try:
        meminfo = {}
        with open("/proc/meminfo", "r", encoding="utf-8") as f:
            for line in f:
                k, v = line.split(":", 1)
                meminfo[k.strip()] = int(v.strip().split()[0])
        total_kb = meminfo.get("MemTotal", 0)
        avail_kb = meminfo.get("MemAvailable", meminfo.get("MemFree", 0))
        used_kb = max(0, total_kb - avail_kb)
        return {
            "total_gb": round(total_kb / 1048576, 2),
            "used_gb": round(used_kb / 1048576, 2),
            "percent": round((used_kb / max(1, total_kb)) * 100, 1),
        }
    except Exception:
        return {"total_gb": 0.0, "used_gb": 0.0, "percent": 0.0}


def _collect_live_status() -> Dict[str, Any]:
    import shutil
    import cv_detector as _cvd

    ram = _get_ram_info()
    du = shutil.disk_usage(str(BASE_DIR))
    disk_total = round(du.total / (1024 ** 3), 2)
    disk_used = round(du.used / (1024 ** 3), 2)
    disk_pct = round((du.used / max(1, du.total)) * 100, 1)
    try:
        load_1m = float(os.getloadavg()[0])
    except Exception:
        load_1m = 0.0

    batches_summary = [
        {
            "batch_id": b["batch_id"],
            "status": b["status"],
            "progress": b["progress"],
            "completed_pages": b["completed_pages"],
            "total_pages": b["total_pages"],
            "duration_ms": b["duration_ms"],
        }
        for b in list(_batches.values())[-10:]
    ]

    return {
        "service": APP_NAME,
        "version": APP_VERSION,
        "uptime_seconds": int(time.time() - _SERVER_STARTED_AT),
        "compute": {
            "device": get_compute_device(),
            "cuda_available": torch.cuda.is_available(),
            "engine_loaded": _engine is not None,
            "rtdetr_loaded": getattr(_cvd, "_rtdetr_model", None) is not None,
        },
        "system": {
            "cpu_cores": os.cpu_count() or 1,
            "load_1m": load_1m,
            "ram_total_gb": ram["total_gb"],
            "ram_used_gb": ram["used_gb"],
            "ram_percent": ram["percent"],
            "disk_total_gb": disk_total,
            "disk_used_gb": disk_used,
            "disk_percent": disk_pct,
        },
        "metrics": {
            "total_requests": _server_stats["total_requests"],
            "active_requests": _server_stats["active_requests"],
            "failed_requests": _server_stats["failed_requests"],
            "pages_processed": _server_stats["pages_processed"],
            "total_bubbles": _server_stats["total_bubbles"],
            "total_text_regions": _server_stats["total_text_regions"],
            "cached_pages": len(_pages_store),
            "debug_records": len(_debug_store),
        },
        "batches": batches_summary,
        "recent_jobs": _server_stats["recent_jobs"],
    }


def get_engine() -> MangaTranslator:
    global _engine
    if _engine is None:
        torch.set_num_threads(int(os.environ.get("TORCH_THREADS", "4")))
        use_gpu = get_compute_device() == "cuda"
        default_font = FONTS_DIR / "anime_ace_3.ttf"
        _engine = MangaTranslator(
            params={
                "use_gpu": use_gpu,
                "font_path": str(default_font) if default_font.exists() else "",
                "kernel_size": 9,
            }
        )
    return _engine


def _sign_token(username: str) -> str:
    exp = int(time.time()) + 86400 * 7
    payload = f"{username}:{exp}"
    sig = hmac.new(SESSION_SECRET.encode(), payload.encode(), hashlib.sha256).hexdigest()
    return f"{payload}:{sig}"


def _verify_token(token: str) -> Optional[str]:
    try:
        username, exp_s, sig = token.split(":", 2)
        if int(exp_s) < int(time.time()):
            return None
        payload = f"{username}:{exp_s}"
        expected = hmac.new(SESSION_SECRET.encode(), payload.encode(), hashlib.sha256).hexdigest()
        if hmac.compare_digest(sig, expected):
            return username
    except Exception:
        return None
    return None


async def require_auth(
    api_key: Optional[str] = Security(api_key_header),
    bearer: Optional[HTTPAuthorizationCredentials] = Security(bearer_scheme),
) -> str:
    if not AUTH_ENABLED:
        return "anonymous"
    if api_key and hmac.compare_digest(api_key, API_KEY_SECRET):
        return "api-key"
    if bearer and bearer.credentials:
        user = _verify_token(bearer.credentials)
        if user:
            return user
    raise HTTPException(status_code=401, detail="Unauthorized: invalid API key or Bearer token")


def _send_discord_status(message: str) -> None:
    if not DISCORD_STATUS_WEBHOOK:
        return
    try:
        requests.post(DISCORD_STATUS_WEBHOOK, json={"content": message}, timeout=8)
    except Exception:
        pass


def _parse_enum(enum_cls: Any, value: str, fallback: Any) -> Any:
    try:
        return enum_cls(value)
    except Exception:
        return fallback


def _free_memory() -> None:
    gc.collect()
    if torch.cuda.is_available():
        try:
            torch.cuda.empty_cache()
        except Exception:
            pass


def _wrap_text_to_width(draw: ImageDraw.ImageDraw, text: str, font: ImageFont.FreeTypeFont, max_w: int) -> List[str]:
    words = text.replace("\n", " ").split()
    if not words:
        return []
    lines: List[str] = []
    cur = words[0]
    for w in words[1:]:
        cand = f"{cur} {w}"
        bbox = draw.textbbox((0, 0), cand, font=font, stroke_width=2)
        if (bbox[2] - bbox[0]) <= max_w:
            cur = cand
        else:
            lines.append(cur)
            cur = w
    lines.append(cur)
    return lines


def _render_fitted_text(
    inpainted_img: Image.Image,
    regions: List[Any],
    rtdetr_bubbles: List[Dict[str, Any]],
    font_path: Path,
    font_size_offset: int = 0,
) -> Image.Image:
    """Render translated text strictly inside each detected bubble & page frame (zero overflow)."""
    out = inpainted_img.convert("RGB").copy()
    inp_np = np.array(out)
    draw = ImageDraw.Draw(out)
    iw, ih = out.size
    margin = 8

    for reg in regions or []:
        text = (getattr(reg, "translation", None) or getattr(reg, "text", "") or "").strip()
        if not text:
            continue

        xyxy = [int(v) for v in (reg.xyxy.tolist() if hasattr(reg.xyxy, "tolist") else reg.xyxy)]
        rx1, ry1, rx2, ry2 = xyxy
        bubble = find_bubble_for_region(inp_np, rtdetr_bubbles, rx1, ry1, rx2, ry2)
        reg._bubble_box = bubble

        if bubble:
            bx, by, bw, bh = bubble["x"], bubble["y"], bubble["width"], bubble["height"]
            pad_x = max(6, int(bw * 0.12))
            pad_y = max(6, int(bh * 0.12))
            tx1 = max(margin, bx + pad_x)
            ty1 = max(margin, by + pad_y)
            tx2 = min(iw - margin, bx + bw - pad_x)
            ty2 = min(ih - margin, by + bh - pad_y)
            if tx2 - tx1 < 18 or ty2 - ty1 < 18:
                tx1, ty1 = max(margin, bx + 4), max(margin, by + 4)
                tx2, ty2 = min(iw - margin, bx + bw - 4), min(ih - margin, by + bh - 4)
        else:
            tx1 = max(margin, min(iw - margin - 20, rx1))
            ty1 = max(margin, min(ih - margin - 20, ry1))
            tx2 = min(iw - margin, max(tx1 + 20, rx2))
            ty2 = min(ih - margin, max(ty1 + 20, ry2))

        box_w = max(16, tx2 - tx1)
        box_h = max(16, ty2 - ty1)

        # Fit font size so wrapped text never exceeds (box_w, box_h)
        max_fs = max(12, min(40, int(min(box_w, box_h) * 0.34))) + font_size_offset
        max_fs = max(10, min(52, max_fs))

        chosen_font = None
        chosen_lines: List[str] = [text]
        chosen_line_h = 14
        for fs in range(max_fs, 8, -1):
            try:
                f = ImageFont.truetype(str(font_path), fs) if font_path.exists() else ImageFont.load_default()
            except Exception:
                f = ImageFont.load_default()
            lines = _wrap_text_to_width(draw, text, f, box_w)
            if not lines:
                continue
            line_h = int(fs * 1.22)
            total_h = line_h * len(lines)
            max_line_w = max((draw.textbbox((0, 0), ln, font=f, stroke_width=2)[2] - draw.textbbox((0, 0), ln, font=f, stroke_width=2)[0]) for ln in lines)
            if total_h <= box_h and max_line_w <= box_w:
                chosen_font = f
                chosen_lines = lines
                chosen_line_h = line_h
                break

        if chosen_font is None:
            try:
                chosen_font = ImageFont.truetype(str(font_path), 9) if font_path.exists() else ImageFont.load_default()
            except Exception:
                chosen_font = ImageFont.load_default()
            chosen_lines = _wrap_text_to_width(draw, text, chosen_font, box_w) or [text]
            chosen_line_h = 11

        fg = (int(getattr(reg, "fg_r", 0)), int(getattr(reg, "fg_g", 0)), int(getattr(reg, "fg_b", 0)))
        is_light_fg = (fg[0] + fg[1] + fg[2]) / 3.0 > 128
        fill_color = (255, 255, 255) if is_light_fg else (15, 15, 15)
        stroke_color = (10, 10, 10) if is_light_fg else (255, 255, 255)

        total_h = chosen_line_h * len(chosen_lines)
        cur_y = ty1 + max(0, (box_h - total_h) // 2)
        for ln in chosen_lines:
            if cur_y + chosen_line_h > ty2 + 2:
                break
            lb = draw.textbbox((0, 0), ln, font=chosen_font, stroke_width=2)
            lw = lb[2] - lb[0]
            cur_x = tx1 + max(0, (box_w - lw) // 2)
            draw.text((cur_x, cur_y), ln, font=chosen_font, fill=fill_color, stroke_width=2, stroke_fill=stroke_color)
            cur_y += chosen_line_h

    return out


def _preserve_dark_bubbles(ctx: Any) -> None:
    if not ctx.text_regions or ctx.img_rgb is None or ctx.img_inpainted is None:
        return

    orig = np.array(ctx.img_rgb)
    inp = np.array(ctx.img_inpainted).copy()
    h, w = orig.shape[:2]
    mask_arr = np.array(ctx.mask) if getattr(ctx, "mask", None) is not None else None

    for reg in ctx.text_regions:
        xyxy = [int(v) for v in (reg.xyxy.tolist() if hasattr(reg.xyxy, "tolist") else reg.xyxy)]
        x1, y1, x2, y2 = max(0, xyxy[0]), max(0, xyxy[1]), min(w, xyxy[2]), min(h, xyxy[3])
        if x2 <= x1 or y2 <= y1:
            continue

        patch = orig[y1:y2, x1:x2]
        gray = cv2.cvtColor(patch, cv2.COLOR_RGB2GRAY) if patch.ndim == 3 else patch
        ch1, ch2 = y1 + (y2 - y1) // 4, y2 - (y2 - y1) // 4
        cw1, cw2 = x1 + (x2 - x1) // 4, x2 - (x2 - x1) // 4
        center_patch = orig[ch1:ch2, cw1:cw2] if ch2 > ch1 and cw2 > cw1 else patch
        c_gray = cv2.cvtColor(center_patch, cv2.COLOR_RGB2GRAY) if center_patch.ndim == 3 else center_patch
        dark_ratio = float(np.mean(c_gray < 60))
        is_light_fg = (getattr(reg, "fg_r", 0) + getattr(reg, "fg_g", 0) + getattr(reg, "fg_b", 0)) / 3.0 > 120
        if dark_ratio < 0.45 or not is_light_fg:
            continue

        dark_pixels = patch[gray < 60]
        fill_color = np.median(dark_pixels, axis=0).astype(np.uint8) if len(dark_pixels) > 0 else np.array([0, 0, 0], dtype=np.uint8)
        pad = 28
        rx1, ry1, rx2, ry2 = max(0, x1 - pad), max(0, y1 - pad), min(w, x2 + pad), min(h, y2 + pad)
        inp[ry1:ry2, rx1:rx2] = orig[ry1:ry2, rx1:rx2]

        tx1, ty1, tx2, ty2 = max(0, x1 - 3), max(0, y1 - 3), min(w, x2 + 3), min(h, y2 + 3)
        t_orig = orig[ty1:ty2, tx1:tx2]
        t_gray = cv2.cvtColor(t_orig, cv2.COLOR_RGB2GRAY) if t_orig.ndim == 3 else t_orig
        erase_mask = (t_gray > 75).astype(np.uint8) * 255
        if mask_arr is not None:
            m_crop = (mask_arr[ty1:ty2, tx1:tx2] > 127).astype(np.uint8) * 255
            if m_crop.shape[:2] == erase_mask.shape[:2]:
                erase_mask = cv2.bitwise_and(erase_mask, cv2.dilate(m_crop, np.ones((5, 5), np.uint8)))
        erase_mask = cv2.dilate(erase_mask, np.ones((5, 5), np.uint8))
        inp[ty1:ty2, tx1:tx2][erase_mask > 0] = fill_color

        reg.fg_r, reg.fg_g, reg.fg_b = 255, 255, 255
        reg.bg_r, reg.bg_g, reg.bg_b = 0, 0, 0

    ctx.img_inpainted = inp


def _build_config(
    translator_name: str,
    target_lang: str,
    detector_name: str,
    ocr_name: str,
    inpainter_name: str,
    fast_mode: bool,
) -> Config:
    mit_detector = "ctd" if detector_name == "rtdetr_v2" else detector_name
    det_enum = _parse_enum(Detector, mit_detector, Detector.default)
    ocr_enum = _parse_enum(Ocr, ocr_name, Ocr.ocr48px)
    inp_enum = _parse_enum(Inpainter, inpainter_name, Inpainter.lama_large)
    tl_enum = _parse_enum(Translator, translator_name, Translator.none)

    return Config(
        translator=TranslatorConfig(translator=tl_enum, target_lang=target_lang),
        detector=DetectorConfig(detector=det_enum, detection_size=1280 if fast_mode else 2048),
        ocr=OcrConfig(ocr=ocr_enum, min_text_length=1, prob=0.22, ignore_bubble=0),
        inpainter=InpainterConfig(inpainter=inp_enum, inpainting_size=1024 if fast_mode else 2048),
        render=RenderConfig(
            renderer=Renderer.manga2Eng,
            direction=Direction.h if target_lang.upper() in {"IND", "ENG"} else Direction.auto,
            alignment=Alignment.center,
            font_size_offset=0,
        ),
        kernel_size=9,
        mask_dilation_offset=50,
    )


def _detect_only_sync(img: Image.Image, detector_name: str, threshold: float, reading_order: str, fast_mode: bool):
    if detector_name == "rtdetr_v2":
        if is_rtdetr_available():
            return detect_rtdetr_v2(img, threshold=threshold, reading_order=reading_order), "rtdetr_v2"
        detector_name = "ctd"

    engine = get_engine()
    cfg = _build_config("none", "ENG", detector_name, DEFAULT_OCR, "none", fast_mode)
    with _engine_thread_lock:
        loop = asyncio.new_event_loop()
        try:
            ctx = loop.run_until_complete(engine.translate(img, cfg))
            boxes = []
            for reg in ctx.text_regions or []:
                xyxy = [int(v) for v in (reg.xyxy.tolist() if hasattr(reg.xyxy, "tolist") else reg.xyxy)]
                x1, y1, x2, y2 = xyxy
                boxes.append(
                    {
                        "id": "B0",
                        "label": "text",
                        "x": x1,
                        "y": y1,
                        "w": max(1, x2 - x1),
                        "h": max(1, y2 - y1),
                        "normalized_bbox": normalize_bbox(x1, y1, max(1, x2 - x1), max(1, y2 - y1), img.width, img.height),
                        "confidence": round(float(getattr(reg, "prob", 1.0)), 4),
                        "polygon": [[x1, y1], [x2, y1], [x2, y2], [x1, y2]],
                        "reading_order": 0,
                    }
                )
            return sort_reading_order(boxes, mode=reading_order), detector_name
        finally:
            loop.close()


def _analyze_sync(
    img: Image.Image,
    translator_name: str,
    target_lang: str,
    font_name: str,
    glossary: Dict[str, str],
    api_key: str,
    llm_model: str,
    api_base: str,
    detector_name: str,
    ocr_name: str,
    inpainter_name: str,
    auto_typeset: bool = True,
    fast_mode: bool = True,
):
    apply_translator_overrides(translator_name, api_key=api_key, llm_model=llm_model, api_base=api_base)

    engine = get_engine()
    if font_name and (FONTS_DIR / font_name).exists():
        engine.font_path = str(FONTS_DIR / font_name)

    use_builtin_google = translator_name.lower() == "google"
    cfg = _build_config("none" if use_builtin_google else translator_name, target_lang, detector_name, ocr_name, inpainter_name, fast_mode)

    with _engine_thread_lock:
        loop = asyncio.new_event_loop()
        try:
            ctx = loop.run_until_complete(engine.translate(img, cfg))
            if ctx.text_regions:
                _preserve_dark_bubbles(ctx)
                if use_builtin_google:
                    src_texts = [reg.text or "" for reg in ctx.text_regions]
                    tl_texts = translate_google_sync(src_texts, target_lang=target_lang)
                    for reg, tl_t in zip(ctx.text_regions, tl_texts):
                        reg.translation = tl_t
                for reg in ctx.text_regions:
                    if target_lang.upper() in {"IND", "ENG"}:
                        reg._direction = "h"
                    reg.translation = postprocess_manga_text(
                        reg.translation or "",
                        target_lang=target_lang,
                        glossary=glossary,
                    )
                if auto_typeset and inpainter_name != "none":
                    inp_base = (
                        Image.fromarray(ctx.img_inpainted)
                        if ctx.img_inpainted is not None and not isinstance(ctx.img_inpainted, Image.Image)
                        else (ctx.img_inpainted if ctx.img_inpainted is not None else img)
                    )
                    rtdetr_bubbles = []
                    if is_rtdetr_available():
                        try:
                            dets = detect_rtdetr_v2(img, threshold=0.28, reading_order="manga")
                            rtdetr_bubbles = [
                                d for d in dets
                                if "bubble" in d.get("label", "").lower() and "text" not in d.get("label", "").lower()
                            ]
                        except Exception:
                            rtdetr_bubbles = []
                    font_p = FONTS_DIR / font_name if font_name else (FONTS_DIR / "anime_ace_3.ttf")
                    ctx.result = _render_fitted_text(inp_base, ctx.text_regions, rtdetr_bubbles, font_p, 0)
            return ctx, cfg
        finally:
            loop.close()
            _free_memory()


def _typeset_sync(
    ctx: Any,
    cfg: Config,
    boxes: List["BubbleBox"],
    font_name: str,
    font_size_offset: int,
    out_path: Path,
):
    engine = get_engine()
    if font_name and (FONTS_DIR / font_name).exists():
        engine.font_path = str(FONTS_DIR / font_name)
    cfg.render.font_size_offset = font_size_offset

    new_regions: List[TextBlock] = []
    existing = ctx.text_regions or []
    for i, b in enumerate(boxes):
        x1, y1, x2, y2 = int(b.x), int(b.y), int(b.x + b.w), int(b.y + b.h)
        if i < len(existing):
            reg = existing[i]
            reg.lines = np.array([[[x1, y1], [x2, y1], [x2, y2], [x1, y2]]], dtype=np.int32)
            reg.text = b.original
            reg.translation = b.translation
            reg._direction = "h"
            new_regions.append(reg)
        else:
            lines = np.array([[[x1, y1], [x2, y1], [x2, y2], [x1, y2]]], dtype=np.int32)
            tb = TextBlock(
                lines=lines,
                texts=[b.original],
                font_size=max(14, int(b.h * 0.18)),
                fg_colors=(0, 0, 0),
                bg_colors=(255, 255, 255),
                translation=b.translation,
                target_lang=cfg.translator.target_lang,
                _direction="h",
            )
            new_regions.append(tb)

    ctx.text_regions = new_regions
    with _engine_thread_lock:
        loop = asyncio.new_event_loop()
        try:
            rendered = loop.run_until_complete(engine._run_text_rendering(cfg, ctx))
            img_out = Image.fromarray(rendered) if not isinstance(rendered, Image.Image) else rendered
            img_out.save(out_path, format="PNG")
        finally:
            loop.close()


class LoginRequest(BaseModel):
    username: str
    password: str


class BubbleBox(BaseModel):
    id: str = "B1"
    x: int
    y: int
    w: int = Field(..., ge=1)
    h: int = Field(..., ge=1)
    original: str = ""
    translation: str = ""


class TypesetRequest(BaseModel):
    boxes: List[BubbleBox]
    font_name: str = "anime_ace_3.ttf"
    font_size_offset: int = 0


class TextTranslateRequest(BaseModel):
    texts: List[str] = Field(..., min_length=1, description="List of source strings to translate")
    translator: str = Field(default="google", description="Translator engine (default: google)")
    target_lang: str = Field(default="IND", description="Target language code (e.g. IND, ENG, JPN)")
    api_key: str = Field(default="", description="Optional LLM API key")
    llm_model: str = Field(default="", description="Optional LLM model override (e.g. gpt-4o-mini, gemini-2.0-flash)")
    api_base: str = Field(default="", description="Optional OpenAI-compatible base URL")


class StatusNotifyRequest(BaseModel):
    message: str


class NhImportRequest(BaseModel):
    gallery: str = Field(..., description="nhentai gallery ID or URL (e.g. 557816)")
    api_key: Optional[str] = Field(default=None, description="Optional override nhentai v2 API key")


@app.middleware("http")
async def _track_requests_middleware(request, call_next):
    if not request.url.path.startswith("/api/v1/status"):
        _server_stats["total_requests"] += 1
    _server_stats["active_requests"] += 1
    try:
        response = await call_next(request)
        if response.status_code >= 500:
            _server_stats["failed_requests"] += 1
        return response
    finally:
        _server_stats["active_requests"] = max(0, _server_stats["active_requests"] - 1)


@app.get("/", tags=["System"])
async def root():
    """API-only root index with OpenAPI, Test UI, and Live Status links."""
    return {
        "service": APP_NAME,
        "version": APP_VERSION,
        "license": "GPL-3.0",
        "auth_enabled": AUTH_ENABLED,
        "playground": "/ui",
        "live_status": "/status",
        "status_json": "/api/v1/status",
        "docs": "/docs",
        "redoc": "/redoc",
        "openapi": "/openapi.json",
        "health": "/api/v1/health",
    }


@app.get("/status", response_class=HTMLResponse, tags=["System"])
async def live_status_page():
    """Built-in Live Server Status Dashboard (SSE real-time telemetry)."""
    html_path = BASE_DIR / "status.html"
    if not html_path.exists():
        raise HTTPException(status_code=404, detail="Status page not found")
    return HTMLResponse(content=html_path.read_text(encoding="utf-8"))


@app.get("/api/v1/status", tags=["System"])
async def get_live_status():
    """Real-time server status JSON (CPU, RAM, Disk, Compute Device, Active Requests, Batch Queue, Recent Jobs)."""
    return _collect_live_status()


@app.get("/api/v1/status/stream", tags=["System"])
async def stream_live_status():
    """Server-Sent Events (SSE) stream pushing live server telemetry every 2 seconds."""
    async def event_generator():
        while True:
            yield f"data: {json.dumps(_collect_live_status())}\n\n"
            await asyncio.sleep(2)

    return StreamingResponse(event_generator(), media_type="text/event-stream")


@app.get("/ui", response_class=HTMLResponse, tags=["System"])
async def test_playground():
    """Built-in Test UI/UX Playground for testing GreenMangaTL API endpoints."""
    html_path = BASE_DIR / "playground.html"
    if not html_path.exists():
        raise HTTPException(status_code=404, detail="Playground UI not found")
    return HTMLResponse(content=html_path.read_text(encoding="utf-8"))


@app.get("/api/v1/health", tags=["System"])
async def health():
    fonts = sorted([f.name for f in FONTS_DIR.iterdir() if f.is_file()]) if FONTS_DIR.exists() else []
    detectors = (["rtdetr_v2"] if is_rtdetr_available() else []) + [d.value for d in Detector]
    translators = [t.value for t in Translator]
    if "google" not in translators:
        translators.insert(0, "google")
    return {
        "status": "ok",
        "service": APP_NAME,
        "version": APP_VERSION,
        "auth_enabled": AUTH_ENABLED,
        "rtdetr_available": is_rtdetr_available(),
        "detectors": detectors,
        "ocrs": [o.value for o in Ocr],
        "inpainters": [i.value for i in Inpainter],
        "translators": translators,
        "fonts": fonts,
    }


@app.get("/api/v1/models", tags=["System"])
async def list_models(user: str = Depends(require_auth)):
    """List available CV detectors, OCR engines, inpainters, translators, and fonts."""
    return await health()


@app.post("/api/v1/auth/login", tags=["Auth"])
async def login(req: LoginRequest):
    """Exchange username & password for a 7-day Bearer session token."""
    if not AUTH_ENABLED:
        return {"token": _sign_token(req.username or "guest"), "username": req.username or "guest", "auth_enabled": False}
    if not (hmac.compare_digest(req.username, AUTH_USERNAME) and hmac.compare_digest(req.password, AUTH_PASSWORD)):
        raise HTTPException(status_code=401, detail="Invalid username or password")
    return {"token": _sign_token(req.username), "username": req.username, "token_type": "bearer"}


@app.get("/api/v1/auth/me", tags=["Auth"])
async def me(user: str = Depends(require_auth)):
    return {"authenticated": True, "user": user, "auth_enabled": AUTH_ENABLED}


@app.post("/api/v1/detect", tags=["Computer Vision"])
async def detect_only(
    file: UploadFile = File(...),
    detector: str = Form("rtdetr_v2"),
    threshold: float = Form(0.35),
    reading_order: str = Form("manga"),
    fast_mode: bool = Form(True),
    user: str = Depends(require_auth),
):
    """Fast CV-only Bubble, Text, and Coordinate Detector (RT-DETR-v2 / CTD / DBNet)."""
    raw_bytes = await file.read()
    from io import BytesIO
    img = Image.open(BytesIO(raw_bytes)).convert("RGB")
    boxes, used_detector = await asyncio.to_thread(_detect_only_sync, img, detector, threshold, reading_order, fast_mode)
    return {
        "detector": used_detector,
        "width": img.width,
        "height": img.height,
        "total_boxes": len(boxes),
        "boxes": boxes,
    }


@app.post("/api/v1/ocr", tags=["Computer Vision"])
async def ocr_only(
    file: UploadFile = File(...),
    detector: str = Form(DEFAULT_DETECTOR),
    ocr: str = Form(DEFAULT_OCR),
    fast_mode: bool = Form(True),
    user: str = Depends(require_auth),
):
    """Run Bubble/Text Detection + Multilingual OCR only (no translation or inpainting)."""
    raw_bytes = await file.read()
    from io import BytesIO
    img = Image.open(BytesIO(raw_bytes)).convert("RGB")
    ctx, _ = await asyncio.to_thread(
        _analyze_sync, img, "none", "ENG", "anime_ace_3.ttf", {}, "", "", "", detector, ocr, "none", False, fast_mode
    )
    boxes = []
    for idx, reg in enumerate(ctx.text_regions or []):
        xyxy = [int(v) for v in (reg.xyxy.tolist() if hasattr(reg.xyxy, "tolist") else reg.xyxy)]
        bx1, by1, bx2, by2 = xyxy
        bw, bh = max(1, bx2 - bx1), max(1, by2 - by1)
        txt = reg.text or ""
        boxes.append(
            {
                "id": f"B{idx + 1}",
                "x": bx1,
                "y": by1,
                "w": bw,
                "h": bh,
                "normalized_bbox": normalize_bbox(bx1, by1, bw, bh, img.width, img.height),
                "language": detect_language(txt),
                "confidence": round(float(getattr(reg, "prob", 1.0)), 4),
                "text": txt,
            }
        )
    del ctx
    gc.collect()
    return {"width": img.width, "height": img.height, "total_boxes": len(boxes), "boxes": boxes}


@app.post("/api/v1/cv/extract", tags=["Computer Vision"])
async def cv_extract_structured(
    file: UploadFile = File(...),
    bubble_detector: str = Form("rtdetr_v2"),
    text_detector: str = Form(DEFAULT_DETECTOR),
    ocr: str = Form(DEFAULT_OCR),
    threshold: float = Form(0.30),
    reading_order: str = Form("manga"),
    fast_mode: bool = Form(True),
    user: str = Depends(require_auth),
):
    """Modular CV + OCR Engine (No Translation): Panels, Bubble Polygons, Text Regions, Normalized Coords, Language & Evaluation."""
    raw_bytes = await file.read()
    from io import BytesIO
    img = Image.open(BytesIO(raw_bytes)).convert("RGB")

    # 1. Bubble & Region Detection (RT-DETR-v2 with polygon + black occlusion filter)
    raw_dets, _ = await asyncio.to_thread(_detect_only_sync, img, bubble_detector, threshold, reading_order, fast_mode)

    # 2. OCR Extraction (Multilingual, small-text friendly)
    ctx, _ = await asyncio.to_thread(
        _analyze_sync, img, "none", "ENG", "anime_ace_3.ttf", {}, "", "", "", text_detector, ocr, "none", False, fast_mode
    )
    ocr_regions = []
    for reg in ctx.text_regions or []:
        xyxy = [int(v) for v in (reg.xyxy.tolist() if hasattr(reg.xyxy, "tolist") else reg.xyxy)]
        x1, y1, x2, y2 = xyxy
        ocr_regions.append(
            {
                "x": x1,
                "y": y1,
                "w": max(1, x2 - x1),
                "h": max(1, y2 - y1),
                "text": reg.text or "",
                "confidence": float(getattr(reg, "prob", 0.9)),
            }
        )
    del ctx
    gc.collect()

    return await asyncio.to_thread(build_structured_cv_output, img, raw_dets, ocr_regions, reading_order)


def _run_manga_ocr_engine_sync(
    filename: str,
    img: Image.Image,
    bubble_detector: str = "rtdetr_v2",
    text_detector: str = DEFAULT_DETECTOR,
    ocr: str = DEFAULT_OCR,
    threshold: float = 0.30,
    reading_order: str = "manga",
    fast_mode: bool = True,
    save_masks: bool = True,
) -> Dict[str, Any]:
    t0 = time.time()
    debug_id = uuid.uuid4().hex[:12]

    # 1. Bubble detection (sync)
    raw_dets, _ = _detect_only_sync(img, bubble_detector, threshold, reading_order, fast_mode)

    # 2. OCR extraction (sync, no translation)
    ctx, _ = _analyze_sync(
        img, "none", "ENG", "anime_ace_3.ttf", {}, "", "", "", text_detector, ocr, "none", False, fast_mode
    )
    ocr_regions = []
    for reg in ctx.text_regions or []:
        xyxy = [int(v) for v in (reg.xyxy.tolist() if hasattr(reg.xyxy, "tolist") else reg.xyxy)]
        x1, y1, x2, y2 = xyxy
        ocr_regions.append(
            {
                "x": x1,
                "y": y1,
                "w": max(1, x2 - x1),
                "h": max(1, y2 - y1),
                "text": reg.text or "",
                "confidence": float(getattr(reg, "prob", 0.9)),
            }
        )
    del ctx
    gc.collect()

    structured = build_structured_cv_output(img, raw_dets, ocr_regions, reading_order)
    masks_dir = str(MASKS_DIR / debug_id) if save_masks else None
    masks = generate_text_masks(img.width, img.height, structured["text_regions"], masks_dir=masks_dir)

    duration_ms = int((time.time() - t0) * 1000)
    result = {
        "engine": {"name": f"{APP_NAME} OCR Engine", "version": APP_VERSION, "device": get_compute_device()},
        "debug_id": debug_id,
        "image": {"filename": filename, "width": img.width, "height": img.height},
        "processing": {"status": "completed", "duration_ms": duration_ms},
        "panels": structured["panels"],
        "bubbles": structured["bubbles"],
        "text_regions": structured["text_regions"],
        "masks": masks,
        "issues": structured["issues"],
    }
    if len(_debug_store) >= 20:
        _debug_store.pop(next(iter(_debug_store)), None)
    _debug_store[debug_id] = result
    _record_job_metric(
        "/api/v1/analyze",
        filename,
        "ok",
        duration_ms,
        f"{len(structured['bubbles'])} bubbles, {len(structured['text_regions'])} regions",
        bubbles=len(structured["bubbles"]),
        regions=len(structured["text_regions"]),
    )
    return result


@app.post("/api/v1/bubbles", tags=["Computer Vision"])
async def detect_bubbles_only(
    file: UploadFile = File(...),
    threshold: float = Form(0.30),
    reading_order: str = Form("manga"),
    fast_mode: bool = Form(True),
    user: str = Depends(require_auth),
):
    """Dedicated Speech Bubble Detector (RT-DETR-v2 + OpenCV Polygons + Black Occlusion Filter)."""
    raw_bytes = await file.read()
    from io import BytesIO
    img = Image.open(BytesIO(raw_bytes)).convert("RGB")
    dets, used = await asyncio.to_thread(_detect_only_sync, img, "rtdetr_v2", threshold, reading_order, fast_mode)
    bubbles = [
        d for d in dets
        if "bubble" in d.get("label", "").lower() and "text" not in d.get("label", "").lower()
    ]
    return {
        "detector": used,
        "width": img.width,
        "height": img.height,
        "total_bubbles": len(bubbles),
        "bubbles": bubbles,
    }


@app.post("/api/v1/analyze", tags=["Manga OCR Engine"])
async def manga_ocr_analyze(
    file: UploadFile = File(...),
    bubble_detector: str = Form("rtdetr_v2"),
    text_detector: str = Form(DEFAULT_DETECTOR),
    ocr: str = Form(DEFAULT_OCR),
    threshold: float = Form(0.30),
    reading_order: str = Form("manga"),
    fast_mode: bool = Form(True),
    save_masks: bool = Form(True),
    user: str = Depends(require_auth),
):
    """Standard Manga OCR Engine Pipeline (No Translation): Panels, Bubbles, Polygons, OCR, Masks, Reading Order."""
    raw_bytes = await file.read()
    from io import BytesIO
    img = Image.open(BytesIO(raw_bytes)).convert("RGB")
    return await asyncio.to_thread(
        _run_manga_ocr_engine_sync,
        file.filename or "page.png",
        img,
        bubble_detector,
        text_detector,
        ocr,
        threshold,
        reading_order,
        fast_mode,
        save_masks,
    )


@app.post("/api/v1/batch", tags=["Manga OCR Engine"])
async def start_batch_ocr(
    files: List[UploadFile] = File(...),
    bubble_detector: str = Form("rtdetr_v2"),
    text_detector: str = Form(DEFAULT_DETECTOR),
    ocr: str = Form(DEFAULT_OCR),
    reading_order: str = Form("manga"),
    fast_mode: bool = Form(True),
    user: str = Depends(require_auth),
):
    """Queue a batch chapter OCR job (accepts ZIP/CBZ or multiple PNG/JPG/WebP images)."""
    uploads = [(f.filename or "page.png", await f.read()) for f in files]
    items = extract_images_from_uploads(uploads)
    if not items:
        raise HTTPException(status_code=400, detail="No valid images or ZIP/CBZ found")
    rec = create_batch(len(items))

    def _process_one(fname: str, img: Image.Image) -> Dict[str, Any]:
        return _run_manga_ocr_engine_sync(
            fname, img, bubble_detector, text_detector, ocr, 0.30, reading_order, fast_mode, False
        )

    asyncio.create_task(run_batch_job(rec["batch_id"], items, _process_one))
    return {"batch_id": rec["batch_id"], "status": rec["status"], "total_pages": rec["total_pages"]}


@app.get("/api/v1/batch/{batch_id}", tags=["Manga OCR Engine"])
async def get_batch_status(batch_id: str, user: str = Depends(require_auth)):
    """Get batch chapter OCR status, progress, and combined JSON results."""
    rec = get_batch(batch_id)
    if not rec:
        raise HTTPException(status_code=404, detail="Batch not found")
    return rec


@app.post("/api/v1/batch/{batch_id}/cancel", tags=["Manga OCR Engine"])
async def cancel_batch_job(batch_id: str, user: str = Depends(require_auth)):
    if not cancel_batch(batch_id):
        raise HTTPException(status_code=404, detail="Batch not found")
    return {"batch_id": batch_id, "status": "CANCELLED"}


@app.get("/api/v1/masks/{mask_id}.png", tags=["Manga OCR Engine"])
async def get_mask_png(mask_id: str):
    """Download a binary PNG text mask generated by /api/v1/analyze."""
    safe = re.sub(r"[^a-zA-Z0-9_-]", "", mask_id)
    matches = list(MASKS_DIR.glob(f"*/{safe}.png")) + list(MASKS_DIR.glob(f"{safe}.png"))
    if not matches:
        raise HTTPException(status_code=404, detail="Mask PNG not found")
    return FileResponse(str(matches[0]), media_type="image/png")


@app.get("/api/v1/debug/{debug_id}", tags=["Manga OCR Engine"])
async def get_debug_info(debug_id: str, user: str = Depends(require_auth)):
    """Inspect stored CV + OCR debug output for a processed page."""
    rec = _debug_store.get(debug_id)
    if not rec:
        raise HTTPException(status_code=404, detail="Debug record not found")
    return rec


@app.post("/api/v1/translate/text", tags=["Translation"])
async def translate_text_batch(req: TextTranslateRequest, user: str = Depends(require_auth)):
    """Standalone text translation endpoint using Google Translate (default) or fixed LLM translators."""
    if req.translator.lower() == "google":
        translated = await translate_google_batch(req.texts, target_lang=req.target_lang)
    else:
        apply_translator_overrides(req.translator, api_key=req.api_key, llm_model=req.llm_model, api_base=req.api_base)
        chain = TranslatorChain(f"{req.translator}:{req.target_lang}")
        translated = await mit_dispatch(chain, req.texts)
    return {
        "translator": req.translator,
        "target_lang": req.target_lang,
        "translations": [postprocess_manga_text(t or "", target_lang=req.target_lang) for t in translated],
    }


@app.post("/api/v1/pages/analyze", tags=["Pipeline"])
async def analyze_page(
    file: UploadFile = File(...),
    translator: str = Form(DEFAULT_TRANSLATOR),
    target_lang: str = Form("IND"),
    detector: str = Form(DEFAULT_DETECTOR),
    ocr: str = Form(DEFAULT_OCR),
    inpainter: str = Form(DEFAULT_INPAINTER),
    font_name: str = Form("anime_ace_3.ttf"),
    glossary_json: str = Form("{}"),
    api_key: str = Form(""),
    llm_model: str = Form(""),
    api_base: str = Form(""),
    auto_typeset: bool = Form(True),
    fast_mode: bool = Form(True),
    include_base64: bool = Form(False),
    user: str = Depends(require_auth),
):
    """Run full pipeline: returns 2 output images (rendered translated + clean no-text inpainted) and JSON boxes."""
    page_id = uuid.uuid4().hex[:12]
    pdir = PAGES_DIR / page_id
    pdir.mkdir(parents=True, exist_ok=True)

    orig_path = pdir / "original.png"
    inpainted_path = pdir / "inpainted.png"
    rendered_path = pdir / "rendered.png"

    raw_bytes = await file.read()
    tmp_path = pdir / Path(file.filename or "page.png").name
    tmp_path.write_bytes(raw_bytes)
    img = Image.open(tmp_path).convert("RGB")
    img.save(orig_path, format="PNG")

    try:
        glossary = json.loads(glossary_json) if glossary_json.strip() else {}
    except json.JSONDecodeError:
        glossary = {}

    try:
        ctx, cfg = await asyncio.to_thread(
            _analyze_sync,
            img,
            translator,
            target_lang,
            font_name,
            glossary,
            api_key.strip(),
            llm_model.strip(),
            api_base.strip(),
            detector,
            ocr,
            inpainter,
            auto_typeset,
            fast_mode,
        )
    except Exception as exc:
        traceback.print_exc()
        _send_discord_status(f"[{APP_NAME}] Error analyze `{file.filename}`: {exc}")
        raise HTTPException(status_code=500, detail=str(exc))

    if ctx.img_inpainted is not None:
        inp_img = Image.fromarray(ctx.img_inpainted) if not isinstance(ctx.img_inpainted, Image.Image) else ctx.img_inpainted
        inp_img.save(inpainted_path, format="PNG")
    else:
        img.save(inpainted_path, format="PNG")

    if ctx.result is not None:
        ctx.result.save(rendered_path, format="PNG")
    else:
        img.save(rendered_path, format="PNG")

    boxes: List[Dict[str, Any]] = []
    for idx, reg in enumerate(ctx.text_regions or []):
        xyxy = reg.xyxy.tolist() if hasattr(reg.xyxy, "tolist") else list(reg.xyxy)
        bx1, by1, bx2, by2 = [int(v) for v in xyxy]
        boxes.append(
            {
                "id": f"B{idx + 1}",
                "panel_id": int(getattr(reg, "panel_index", -1)),
                "x": bx1,
                "y": by1,
                "w": max(1, bx2 - bx1),
                "h": max(1, by2 - by1),
                "bubble": getattr(reg, "_bubble_box", None),
                "original": reg.text or "",
                "translation": reg.translation or "",
            }
        )

    if auto_typeset:
        del ctx
        _free_memory()
    else:
        if len(_pages_store) >= 3:
            oldest_key = next(iter(_pages_store))
            _pages_store.pop(oldest_key, None)
            _free_memory()
        _pages_store[page_id] = {
            "page_id": page_id,
            "filename": file.filename,
            "width": img.width,
            "height": img.height,
            "ctx": ctx,
            "cfg": cfg,
            "orig_path": orig_path,
            "inpainted_path": inpainted_path,
            "rendered_path": rendered_path,
        }

    _send_discord_status(f"[{APP_NAME}] `{file.filename}` selesai ({len(boxes)} bubble, translator={translator})")
    _record_job_metric(
        "/api/v1/pages/analyze",
        file.filename or "page.png",
        "ok",
        0,
        f"translator={translator}, {len(boxes)} boxes",
        bubbles=len(boxes),
        regions=len(boxes),
    )

    payload: Dict[str, Any] = {
        "page_id": page_id,
        "width": img.width,
        "height": img.height,
        "original_url": f"/api/v1/pages/{page_id}/image/original",
        "inpainted_url": f"/api/v1/pages/{page_id}/image/inpainted",
        "rendered_url": f"/api/v1/pages/{page_id}/image/rendered",
        "boxes": boxes,
    }
    if include_base64:
        payload["inpainted_base64"] = base64.b64encode(inpainted_path.read_bytes()).decode("ascii")
        payload["rendered_base64"] = base64.b64encode(rendered_path.read_bytes()).decode("ascii")
    return payload


@app.post("/api/v1/pages/clean", tags=["Pipeline"])
async def clean_page_no_text(
    file: UploadFile = File(...),
    detector: str = Form(DEFAULT_DETECTOR),
    ocr: str = Form(DEFAULT_OCR),
    inpainter: str = Form(DEFAULT_INPAINTER),
    fast_mode: bool = Form(True),
    output: str = Form("png"),
    include_base64: bool = Form(False),
    user: str = Depends(require_auth),
):
    """Remove all text/bubbles from a manga page (returns clean no-text PNG or JSON + boxes)."""
    res = await analyze_page(
        file=file,
        translator="none",
        target_lang="ENG",
        detector=detector,
        ocr=ocr,
        inpainter=inpainter,
        font_name="anime_ace_3.ttf",
        glossary_json="{}",
        api_key="",
        llm_model="",
        api_base="",
        auto_typeset=False,
        fast_mode=fast_mode,
        include_base64=include_base64,
        user=user,
    )
    inpainted_path = PAGES_DIR / res["page_id"] / "inpainted.png"
    if output.lower() == "json":
        return res
    return Response(content=inpainted_path.read_bytes(), media_type="image/png")


@app.delete("/api/v1/pages/{page_id}", tags=["Pipeline"])
async def delete_page(page_id: str, user: str = Depends(require_auth)):
    """Delete stored page images from memory and disk."""
    import shutil
    _pages_store.pop(page_id, None)
    pdir = PAGES_DIR / page_id
    if pdir.exists():
        shutil.rmtree(pdir, ignore_errors=True)
    return {"deleted": page_id}


@app.post("/api/v1/pages/translate", tags=["Pipeline"])
async def translate_page_direct(
    file: UploadFile = File(...),
    translator: str = Form(DEFAULT_TRANSLATOR),
    target_lang: str = Form("IND"),
    detector: str = Form(DEFAULT_DETECTOR),
    ocr: str = Form(DEFAULT_OCR),
    inpainter: str = Form(DEFAULT_INPAINTER),
    font_name: str = Form("anime_ace_3.ttf"),
    api_key: str = Form(""),
    llm_model: str = Form(""),
    api_base: str = Form(""),
    fast_mode: bool = Form(True),
    user: str = Depends(require_auth),
):
    """Single-call manga translation: returns the rendered PNG image directly."""
    res = await analyze_page(
        file=file,
        translator=translator,
        target_lang=target_lang,
        detector=detector,
        ocr=ocr,
        inpainter=inpainter,
        font_name=font_name,
        glossary_json="{}",
        api_key=api_key,
        llm_model=llm_model,
        api_base=api_base,
        auto_typeset=True,
        fast_mode=fast_mode,
        user=user,
    )
    rendered_path = PAGES_DIR / res["page_id"] / "rendered.png"
    return Response(content=rendered_path.read_bytes(), media_type="image/png")


@app.post("/api/v1/pages/{page_id}/typeset", tags=["Pipeline"])
async def typeset_page(page_id: str, req: TypesetRequest, user: str = Depends(require_auth)):
    """Re-render edited coordinates & translations onto the inpainted image without re-running OCR."""
    rec = _pages_store.get(page_id)
    if not rec:
        raise HTTPException(status_code=404, detail="Page not found in memory (re-analyze with auto_typeset=false)")

    await asyncio.to_thread(
        _typeset_sync, rec["ctx"], rec["cfg"], req.boxes, req.font_name, req.font_size_offset, rec["rendered_path"]
    )
    v = uuid.uuid4().hex[:6]
    return {"page_id": page_id, "rendered_url": f"/api/v1/pages/{page_id}/image/rendered?v={v}"}


@app.get("/api/v1/pages/{page_id}/image/{kind}", tags=["Pipeline"])
async def get_page_image(page_id: str, kind: str):
    if kind not in {"original", "inpainted", "rendered"}:
        raise HTTPException(status_code=400, detail="Invalid image kind")
    p = PAGES_DIR / page_id / f"{kind}.png"
    if not p.exists():
        raise HTTPException(status_code=404, detail="Image not found")
    return FileResponse(str(p), media_type="image/png")


@app.post("/api/v1/status/discord", tags=["System"])
async def notify_discord(req: StatusNotifyRequest, user: str = Depends(require_auth)):
    _send_discord_status(f"[{APP_NAME}] ({user}) {req.message}")
    return {"status": "sent"}


@app.post("/api/v1/nh/gallery", tags=["NH Import"])
async def import_nh_gallery(req: NhImportRequest, user: str = Depends(require_auth)):
    """Fetch gallery pages metadata from nhentai v2 API."""
    m = re.search(r"(\d+)", req.gallery)
    if not m:
        raise HTTPException(status_code=400, detail="Invalid Gallery ID")
    gid = int(m.group(1))
    key = (req.api_key or NH_API_KEY).strip()
    headers = {"Accept": "application/json", "User-Agent": f"{APP_NAME}/{APP_VERSION}"}
    if key:
        headers["Authorization"] = f"Key {key}"

    cdn_r = requests.get("https://nhentai.net/api/v2/cdn", headers=headers, timeout=15)
    cdn_r.raise_for_status()
    cdn_host = cdn_r.json()["image_servers"][0].rstrip("/")
    if not cdn_host.startswith("http"):
        cdn_host = f"https://{cdn_host}"

    gal_r = requests.get(f"https://nhentai.net/api/v2/galleries/{gid}", headers=headers, timeout=20)
    gal_r.raise_for_status()
    gal = gal_r.json()
    title = gal.get("title", {}).get("pretty") or gal.get("title", {}).get("english") or f"NH-{gid}"
    pages = []
    for p in gal.get("pages", []):
        img_url = f"{cdn_host}/{p['path'].lstrip('/')}"
        ext = Path(p["path"]).suffix or ".jpg"
        pages.append(
            {
                "number": p["number"],
                "width": p.get("width", 0),
                "height": p.get("height", 0),
                "filename": f"nh_{gid}_p{int(p['number']):03d}{ext}",
                "proxy_url": f"/api/v1/nh/image?url={requests.utils.quote(img_url, safe='')}",
            }
        )
    return {"gallery_id": gid, "title": title, "total_pages": len(pages), "pages": pages}


@app.get("/api/v1/nh/image", tags=["NH Import"])
async def proxy_nh_image(url: str, user: str = Depends(require_auth)):
    """Proxy an image from nhentai CDN."""
    if not url.startswith("https://"):
        raise HTTPException(status_code=400, detail="Invalid URL")
    headers = {"User-Agent": f"{APP_NAME}/{APP_VERSION}"}
    if NH_API_KEY:
        headers["Authorization"] = f"Key {NH_API_KEY}"
    resp = requests.get(url, headers=headers, timeout=30)
    resp.raise_for_status()
    ctype = resp.headers.get("Content-Type", "image/jpeg")
    return Response(content=resp.content, media_type=ctype)
