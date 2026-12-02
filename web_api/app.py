#!/usr/bin/env python3
"""TL-NINONAKANO REST API Engine (Auth, API Key, OpenAPI, Real OCR/Translate/Typeset)."""

import asyncio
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
from pathlib import Path
from typing import Any, Dict, List, Optional

import cv2
import numpy as np
import requests
import torch
from dotenv import load_dotenv
from fastapi import Depends, FastAPI, File, Form, HTTPException, Security, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.security import APIKeyHeader, HTTPAuthorizationCredentials, HTTPBearer
from PIL import Image
from pydantic import BaseModel, Field

BASE_DIR = Path(__file__).resolve().parent
load_dotenv(BASE_DIR / ".env")

MIT_ROOT = Path(os.environ.get("MIT_ROOT", "/root/manga-tl/manga-image-translator")).resolve()
if str(MIT_ROOT) not in sys.path:
    sys.path.insert(0, str(MIT_ROOT))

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
from manga_translator.utils import TextBlock  # noqa: E402
from postprocess import postprocess_manga_text  # noqa: E402

PAGES_DIR = BASE_DIR / "pages_store"
FONTS_DIR = MIT_ROOT / "fonts"
PAGES_DIR.mkdir(parents=True, exist_ok=True)

AUTH_USERNAME = os.environ.get("TL_USERNAME", "yuri")
AUTH_PASSWORD = os.environ.get("TL_PASSWORD", "izanurdin")
API_KEY_SECRET = os.environ.get("TL_API_KEY", "nnk_live_change_me")
SESSION_SECRET = os.environ.get("TL_SESSION_SECRET", secrets.token_hex(32))
DISCORD_STATUS_WEBHOOK = os.environ.get("DISCORD_STATUS_WEBHOOK", "")
NH_API_KEY = os.environ.get("NH_API_KEY", "")

app = FastAPI(
    title="TL-NINONAKANO API",
    description="Manga Translation Workspace REST API: Bubble Detection, OCR, Translation, and Fast Typesetting.",
    version="2.0.0",
    docs_url="/docs",
    redoc_url="/redoc",
    openapi_url="/openapi.json",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "https://manga-tl.ninonakano.my.id",
        "http://manga-tl.ninonakano.my.id",
        "http://209.97.164.90",
        "http://209.97.164.90:8080",
        "*",
    ],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

api_key_header = APIKeyHeader(name="X-API-Key", auto_error=False)
bearer_scheme = HTTPBearer(auto_error=False)

_engine: Optional[MangaTranslator] = None
_engine_thread_lock = threading.Lock()
_pages_store: Dict[str, Dict[str, Any]] = {}


def get_engine() -> MangaTranslator:
    global _engine
    if _engine is None:
        torch.set_num_threads(int(os.environ.get("TORCH_THREADS", "4")))
        use_gpu = os.environ.get("MIT_USE_GPU", "0") == "1"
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
    if api_key and hmac.compare_digest(api_key, API_KEY_SECRET):
        return "api-key"
    if bearer and bearer.credentials:
        user = _verify_token(bearer.credentials)
        if user:
            return user
    raise HTTPException(status_code=401, detail="Unauthorized: invalid API key or session token")


def _send_discord_status(message: str) -> None:
    if not DISCORD_STATUS_WEBHOOK:
        return
    try:
        requests.post(DISCORD_STATUS_WEBHOOK, json={"content": message}, timeout=8)
    except Exception:
        pass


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


def _analyze_sync(
    img: Image.Image,
    translator_name: str,
    target_lang: str,
    font_name: str,
    glossary: Dict[str, str],
    api_key: str,
    auto_typeset: bool = True,
    fast_mode: bool = True,
):
    if api_key:
        if "gemini" in translator_name:
            os.environ["GEMINI_API_KEY"] = api_key
        elif "chatgpt" in translator_name or "openai" in translator_name:
            os.environ["OPENAI_API_KEY"] = api_key
        elif "deepseek" in translator_name:
            os.environ["DEEPSEEK_API_KEY"] = api_key
        elif "groq" in translator_name:
            os.environ["GROQ_API_KEY"] = api_key

    engine = get_engine()
    if font_name and (FONTS_DIR / font_name).exists():
        engine.font_path = str(FONTS_DIR / font_name)

    cfg = Config(
        translator=TranslatorConfig(
            translator=Translator(translator_name),
            target_lang=target_lang,
        ),
        detector=DetectorConfig(
            detector=Detector.default,
            detection_size=1280 if fast_mode else 2048,
        ),
        ocr=OcrConfig(ocr=Ocr.ocr48px, min_text_length=2, prob=0.35, ignore_bubble=5),
        inpainter=InpainterConfig(
            inpainter=Inpainter.lama_large,
            inpainting_size=1024 if fast_mode else 2048,
        ),
        render=RenderConfig(
            renderer=Renderer.manga2Eng,
            direction=Direction.h if target_lang.upper() in {"IND", "ENG"} else Direction.auto,
            alignment=Alignment.center,
            font_size_offset=0,
        ),
        kernel_size=9,
        mask_dilation_offset=50,
    )

    with _engine_thread_lock:
        loop = asyncio.new_event_loop()
        try:
            ctx = loop.run_until_complete(engine.translate(img, cfg))
            if ctx.text_regions:
                _preserve_dark_bubbles(ctx)
                for reg in ctx.text_regions:
                    if target_lang.upper() in {"IND", "ENG"}:
                        reg._direction = "h"
                    reg.translation = postprocess_manga_text(
                        reg.translation or "",
                        target_lang=target_lang,
                        glossary=glossary,
                    )
                if auto_typeset:
                    rendered = loop.run_until_complete(engine._run_text_rendering(cfg, ctx))
                    ctx.result = Image.fromarray(rendered) if not isinstance(rendered, Image.Image) else rendered
            return ctx, cfg
        finally:
            loop.close()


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

    # Rebuild or update TextBlocks from user-edited coordinates & translations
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


class StatusNotifyRequest(BaseModel):
    message: str


@app.get("/api/v1/health", tags=["System"])
async def health():
    fonts = sorted([f.name for f in FONTS_DIR.iterdir() if f.is_file()]) if FONTS_DIR.exists() else []
    return {
        "status": "ok",
        "service": "TL-NINONAKANO",
        "translators": [t.value for t in Translator],
        "fonts": fonts,
    }


@app.post("/api/v1/auth/login", tags=["Auth"])
async def login(req: LoginRequest):
    if req.username != AUTH_USERNAME or req.password != AUTH_PASSWORD:
        raise HTTPException(status_code=401, detail="Username atau password salah")
    return {"token": _sign_token(req.username), "username": req.username}


@app.get("/api/v1/auth/me", tags=["Auth"])
async def me(user: str = Depends(require_auth)):
    return {"authenticated": True, "user": user}


@app.post("/api/v1/pages/analyze", tags=["Pipeline"])
async def analyze_page(
    file: UploadFile = File(...),
    translator: str = Form("google"),
    target_lang: str = Form("IND"),
    font_name: str = Form("anime_ace_3.ttf"),
    glossary_json: str = Form("{}"),
    api_key: str = Form(""),
    auto_typeset: bool = Form(True),
    fast_mode: bool = Form(True),
    user: str = Depends(require_auth),
):
    """Run Bubble Detection + OCR + AI Translation + Inpainting on a single manga page."""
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
            _analyze_sync, img, translator, target_lang, font_name, glossary, api_key.strip(), auto_typeset, fast_mode
        )
    except Exception as exc:
        traceback.print_exc()
        _send_discord_status(f"[TL-NINONAKANO] Error analyze `{file.filename}`: {exc}")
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
                "original": reg.text or "",
                "translation": reg.translation or "",
            }
        )

    if auto_typeset:
        # Free heavy numpy/tensor buffers immediately so 200+ page batches never OOM
        del ctx
        gc.collect()
    else:
        # Keep only the 5 most recent pages in RAM for manual re-typeset
        if len(_pages_store) >= 5:
            oldest_key = next(iter(_pages_store))
            _pages_store.pop(oldest_key, None)
            gc.collect()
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

    _send_discord_status(f"[TL-NINONAKANO] `{file.filename}` selesai ({len(boxes)} bubble, translator={translator})")

    return {
        "page_id": page_id,
        "width": img.width,
        "height": img.height,
        "original_url": f"/api/v1/pages/{page_id}/image/original",
        "inpainted_url": f"/api/v1/pages/{page_id}/image/inpainted",
        "rendered_url": f"/api/v1/pages/{page_id}/image/rendered",
        "boxes": boxes,
    }


@app.post("/api/v1/pages/{page_id}/typeset", tags=["Pipeline"])
async def typeset_page(page_id: str, req: TypesetRequest, user: str = Depends(require_auth)):
    """Re-render edited coordinates & translations onto the inpainted image without re-running OCR."""
    rec = _pages_store.get(page_id)
    if not rec:
        raise HTTPException(status_code=404, detail="Page not found in memory (re-analyze if server restarted)")

    await asyncio.to_thread(
        _typeset_sync, rec["ctx"], rec["cfg"], req.boxes, req.font_name, req.font_size_offset, rec["rendered_path"]
    )
    v = uuid.uuid4().hex[:6]
    return {
        "page_id": page_id,
        "rendered_url": f"/api/v1/pages/{page_id}/image/rendered?v={v}",
    }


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
    _send_discord_status(f"[TL-NINONAKANO] ({user}) {req.message}")
    return {"status": "sent"}


class NhImportRequest(BaseModel):
    gallery: str = Field(..., description="nhentai gallery ID or URL (e.g. 557816)")
    api_key: Optional[str] = Field(default=None, description="Optional override nhentai v2 API key")


@app.post("/api/v1/nh/gallery", tags=["NH Import"])
async def import_nh_gallery(req: NhImportRequest, user: str = Depends(require_auth)):
    """Fetch gallery pages metadata from nhentai v2 API so they can be loaded into the workspace."""
    m = re.search(r"(\d+)", req.gallery)
    if not m:
        raise HTTPException(status_code=400, detail="Gallery ID tidak valid")
    gid = int(m.group(1))
    key = (req.api_key or NH_API_KEY).strip()
    headers = {"Accept": "application/json", "User-Agent": "TL-NINONAKANO/2.0"}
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
    """Proxy an image from nhentai CDN to avoid browser CORS restrictions."""
    if not url.startswith("https://"):
        raise HTTPException(status_code=400, detail="Invalid URL")
    headers = {"User-Agent": "TL-NINONAKANO/2.0"}
    if NH_API_KEY:
        headers["Authorization"] = f"Key {NH_API_KEY}"
    resp = requests.get(url, headers=headers, timeout=30)
    resp.raise_for_status()
    from fastapi.responses import Response
    ctype = resp.headers.get("Content-Type", "image/jpeg")
    return Response(content=resp.content, media_type=ctype)
