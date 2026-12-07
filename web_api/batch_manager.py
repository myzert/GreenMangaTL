"""Async Batch Chapter OCR Processor for GreenMangaTL."""

import asyncio
import re
import time
import uuid
from io import BytesIO
from pathlib import Path
from typing import Any, Callable, Dict, List, Tuple
from zipfile import ZipFile

from PIL import Image

IMAGE_EXTS = (".png", ".jpg", ".jpeg", ".webp", ".bmp")

_batches: Dict[str, Dict[str, Any]] = {}


def natural_sort_key(name: str):
    return [int(c) if c.isdigit() else c.lower() for c in re.split(r"(\d+)", str(name))]


def extract_images_from_uploads(files: List[Tuple[str, bytes]]) -> List[Tuple[str, bytes]]:
    items: List[Tuple[str, bytes]] = []
    for fname, data in sorted(files, key=lambda x: natural_sort_key(x[0])):
        low = fname.lower()
        if low.endswith((".zip", ".cbz")):
            with ZipFile(BytesIO(data)) as zf:
                entries = [
                    n for n in zf.namelist()
                    if not n.endswith("/") and "__MACOSX" not in n and n.lower().endswith(IMAGE_EXTS)
                ]
                for entry in sorted(entries, key=natural_sort_key):
                    items.append((Path(entry).name, zf.read(entry)))
        elif low.endswith(IMAGE_EXTS):
            items.append((Path(fname).name, data))
    return items


def create_batch(total_pages: int) -> Dict[str, Any]:
    batch_id = uuid.uuid4().hex[:12]
    rec = {
        "batch_id": batch_id,
        "status": "QUEUED",
        "total_pages": total_pages,
        "completed_pages": 0,
        "failed_pages": 0,
        "progress": 0,
        "created_at": time.time(),
        "duration_ms": 0,
        "pages": [],
        "error": None,
    }
    _batches[batch_id] = rec
    return rec


def get_batch(batch_id: str) -> Dict[str, Any]:
    return _batches.get(batch_id)


def cancel_batch(batch_id: str) -> bool:
    rec = _batches.get(batch_id)
    if not rec:
        return False
    if rec["status"] not in {"COMPLETED", "FAILED", "CANCELLED"}:
        rec["status"] = "CANCELLED"
    return True


async def run_batch_job(
    batch_id: str,
    items: List[Tuple[str, bytes]],
    process_page_fn: Callable[[str, Image.Image], Dict[str, Any]],
) -> None:
    rec = _batches[batch_id]
    t0 = time.time()
    try:
        rec["status"] = "PREPROCESSING"
        for idx, (fname, raw_bytes) in enumerate(items, start=1):
            if rec["status"] == "CANCELLED":
                return
            try:
                rec["status"] = "DETECTION"
                img = Image.open(BytesIO(raw_bytes)).convert("RGB")
                rec["status"] = "OCR"
                page_res = await asyncio.to_thread(process_page_fn, fname, img)
                rec["status"] = "MAPPING"
                rec["pages"].append({"page": idx, "filename": fname, "status": "completed", "result": page_res})
                rec["completed_pages"] += 1
            except Exception as exc:
                rec["pages"].append({"page": idx, "filename": fname, "status": "failed", "error": str(exc)})
                rec["failed_pages"] += 1
            rec["status"] = "READING_ORDER"
            rec["progress"] = round((idx / max(1, len(items))) * 100)

        rec["status"] = "COMPLETED"
        rec["progress"] = 100
    except Exception as exc:
        rec["status"] = "FAILED"
        rec["error"] = str(exc)
    finally:
        rec["duration_ms"] = int((time.time() - t0) * 1000)
