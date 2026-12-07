"""Modular Computer Vision Pipeline for GreenMangaTL:
- Bubble Detector (RT-DETR-v2 + OpenCV Polygon Contour Extraction + Black Occlusion Filter)
- Panel Detector
- Coordinate Engine (Pixel + Normalized 0..1 + Polygons)
- Reading Order & Bubble-Text Association
- Language Detector
"""

import os
import re
import threading
from typing import Any, Dict, List, Optional, Tuple

import cv2
import numpy as np
import torch
from PIL import Image

RTDETR_MODEL_ID = os.environ.get("GM_RTDETR_MODEL", "ogkalu/comic-text-and-bubble-detector")

_rtdetr_lock = threading.Lock()
_rtdetr_processor = None
_rtdetr_model = None
def get_compute_device() -> str:
    pref = os.environ.get("MIT_USE_GPU", "auto").strip().lower()
    if pref in {"0", "false", "cpu"}:
        return "cpu"
    if pref in {"1", "true", "cuda", "gpu"}:
        return "cuda" if torch.cuda.is_available() else "cpu"
    return "cuda" if torch.cuda.is_available() else "cpu"


_rtdetr_device = get_compute_device()

_ID_WORDS = {
    "yang", "dan", "di", "ke", "dari", "ini", "itu", "aku", "kamu", "kau", "dia",
    "kita", "kami", "tidak", "tak", "apa", "kenapa", "mengapa", "bagaimana",
    "sudah", "belum", "akan", "bisa", "harus", "jangan", "kalau", "jika",
    "karena", "untuk", "dengan", "pada", "ada", "jadi", "saja", "aja", "kok",
    "sih", "dong", "deh", "nih", "tuh", "yah", "iya", "nggak", "gak", "enggak",
}


def is_rtdetr_available() -> bool:
    try:
        import transformers  # noqa: F401
        return True
    except ImportError:
        return False


def _load_rtdetr():
    global _rtdetr_processor, _rtdetr_model
    if _rtdetr_model is not None and _rtdetr_processor is not None:
        return _rtdetr_processor, _rtdetr_model

    from transformers import AutoImageProcessor, AutoModelForObjectDetection

    _rtdetr_processor = AutoImageProcessor.from_pretrained(RTDETR_MODEL_ID)
    _rtdetr_model = AutoModelForObjectDetection.from_pretrained(RTDETR_MODEL_ID)
    _rtdetr_model.to(_rtdetr_device)
    _rtdetr_model.eval()
    return _rtdetr_processor, _rtdetr_model


def detect_orientation(w: int, h: int, text: str = "") -> str:
    if h > w * 1.25:
        return "vertical"
    return "horizontal"


def generate_text_masks(
    img_w: int,
    img_h: int,
    text_regions: List[Dict[str, Any]],
    masks_dir: Optional[str] = None,
) -> List[Dict[str, Any]]:
    """Generate polygon mask metadata and optional binary PNG masks aligned to original image."""
    from pathlib import Path
    masks: List[Dict[str, Any]] = []
    out_dir = Path(masks_dir) if masks_dir else None
    if out_dir:
        out_dir.mkdir(parents=True, exist_ok=True)

    full_mask = np.zeros((img_h, img_w), dtype=np.uint8) if out_dir else None

    for reg in text_regions:
        mid = reg.get("mask_id") or f"mask_{reg['id']}"
        poly = reg.get("polygon") or []
        if not poly and "bbox" in reg:
            bb = reg["bbox"]
            x1, y1 = bb["x"], bb["y"]
            x2, y2 = x1 + bb["width"], y1 + bb["height"]
            poly = [[x1, y1], [x2, y1], [x2, y2], [x1, y2]]

        if out_dir and poly:
            pts = np.array(poly, dtype=np.int32)
            cv2.fillPoly(full_mask, [pts], 255)
            single_mask = np.zeros((img_h, img_w), dtype=np.uint8)
            cv2.fillPoly(single_mask, [pts], 255)
            Image.fromarray(single_mask, mode="L").save(out_dir / f"{mid}.png")

        masks.append(
            {
                "id": mid,
                "text_region_id": reg["id"],
                "type": "polygon",
                "points": poly,
                "png_url": f"/api/v1/masks/{mid}.png" if out_dir else None,
            }
        )

    if out_dir and full_mask is not None:
        combined_id = f"combined_{os.path.basename(str(out_dir))}"
        Image.fromarray(full_mask, mode="L").save(out_dir.parent / f"{combined_id}.png")

    return masks


def normalize_bbox(x: int, y: int, w: int, h: int, img_w: int, img_h: int) -> Dict[str, float]:
    iw = max(1, img_w)
    ih = max(1, img_h)
    return {
        "x": round(x / iw, 5),
        "y": round(y / ih, 5),
        "width": round(w / iw, 5),
        "height": round(h / ih, 5),
    }


def detect_language(text: str) -> str:
    t = (text or "").strip()
    if not t:
        return "unknown"
    has_kana = bool(re.search(r"[\u3040-\u309F\u30A0-\u30FF]", t))
    has_hangul = bool(re.search(r"[\uAC00-\uD7AF\u1100-\u11FF]", t))
    has_cjk = bool(re.search(r"[\u4E00-\u9FFF]", t))
    if has_kana:
        return "ja"
    if has_hangul:
        return "ko"
    if has_cjk:
        return "zh"
    if re.search(r"[A-Za-z]", t):
        words = set(re.findall(r"[a-z]+", t.lower()))
        if words & _ID_WORDS:
            return "id"
        return "en"
    return "unknown"


def is_occlusion_or_censor_block(rgb_np: np.ndarray, x: int, y: int, w: int, h: int) -> bool:
    """Detect solid black censor bars or dark artwork occlusion so they are not classified as bubbles."""
    ih, iw = rgb_np.shape[:2]
    x1, y1 = max(0, x), max(0, y)
    x2, y2 = min(iw, x + w), min(ih, y + h)
    if x2 <= x1 or y2 <= y1:
        return False
    crop = rgb_np[y1:y2, x1:x2]
    gray = cv2.cvtColor(crop, cv2.COLOR_RGB2GRAY) if crop.ndim == 3 else crop
    dark_ratio = float(np.mean(gray < 35))
    std_val = float(np.std(gray))
    # Solid black censor / heavy dark occlusion with almost no bright text
    if dark_ratio > 0.82 and std_val < 38.0:
        return True
    return False


def extract_bubble_polygon(rgb_np: np.ndarray, x: int, y: int, w: int, h: int) -> List[List[int]]:
    """Extract an irregular/oval/elongated bubble polygon via OpenCV contours inside the ROI."""
    ih, iw = rgb_np.shape[:2]
    x1, y1 = max(0, x), max(0, y)
    x2, y2 = min(iw, x + w), min(ih, y + h)
    fallback = [[x1, y1], [x2, y1], [x2, y2], [x1, y2]]
    if (x2 - x1) < 12 or (y2 - y1) < 12:
        return fallback

    crop = rgb_np[y1:y2, x1:x2]
    gray = cv2.cvtColor(crop, cv2.COLOR_RGB2GRAY) if crop.ndim == 3 else crop
    # Try bright bubble interior first, then dark bubble interior
    _, th_light = cv2.threshold(gray, 190, 255, cv2.THRESH_BINARY)
    contours, _ = cv2.findContours(th_light, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    if not contours:
        return fallback

    largest = max(contours, key=cv2.contourArea)
    roi_area = float((x2 - x1) * (y2 - y1))
    if cv2.contourArea(largest) < roi_area * 0.20:
        return fallback

    eps = 0.015 * cv2.arcLength(largest, True)
    approx = cv2.approxPolyDP(largest, eps, True)
    pts = [[int(pt[0][0] + x1), int(pt[0][1] + y1)] for pt in approx]
    return pts if len(pts) >= 4 else fallback


def detect_panels(rgb_np: np.ndarray) -> List[Dict[str, Any]]:
    """Lightweight panel detector using connected dark/bordered regions."""
    ih, iw = rgb_np.shape[:2]
    gray = cv2.cvtColor(rgb_np, cv2.COLOR_RGB2GRAY) if rgb_np.ndim == 3 else rgb_np
    edges = cv2.Canny(gray, 50, 150)
    dilated = cv2.dilate(edges, np.ones((5, 5), np.uint8), iterations=2)
    contours, _ = cv2.findContours(dilated, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)

    min_area = (iw * ih) * 0.04
    panels = []
    for c in contours:
        x, y, w, h = cv2.boundingRect(c)
        if w * h >= min_area and w > 60 and h > 60:
            panels.append({"x": int(x), "y": int(y), "width": int(w), "height": int(h)})

    panels.sort(key=lambda p: (p["y"] // 180, -p["x"]))
    return [
        {
            "id": f"panel_{idx}",
            "bbox": p,
            "normalized_bbox": normalize_bbox(p["x"], p["y"], p["width"], p["height"], iw, ih),
            "reading_order": idx,
        }
        for idx, p in enumerate(panels, start=1)
    ]


def sort_reading_order(boxes: List[Dict[str, Any]], mode: str = "manga") -> List[Dict[str, Any]]:
    """Sort bounding boxes by reading order ('manga': R-to-L, 'ltr': L-to-R, 'webtoon': top-to-bottom)."""
    if mode == "webtoon":
        ordered = sorted(boxes, key=lambda b: (b["y"] // 80, b["x"]))
    elif mode == "ltr":
        ordered = sorted(boxes, key=lambda b: (b["y"] // 120, b["x"]))
    else:
        ordered = sorted(boxes, key=lambda b: (b["y"] // 120, -(b["x"] + b["w"])))
    for idx, b in enumerate(ordered, start=1):
        b["reading_order"] = idx
        b["id"] = f"B{idx}"
    return ordered


def _iou(a: Tuple[int, int, int, int], b: Tuple[int, int, int, int]) -> float:
    ax1, ay1, aw, ah = a
    bx1, by1, bw, bh = b
    ax2, ay2 = ax1 + aw, ay1 + ah
    bx2, by2 = bx1 + bw, by1 + bh
    ix1, iy1 = max(ax1, bx1), max(ay1, by1)
    ix2, iy2 = min(ax2, bx2), min(ay2, by2)
    inter = max(0, ix2 - ix1) * max(0, iy2 - iy1)
    if inter <= 0:
        return 0.0
    union = aw * ah + bw * bh - inter
    return inter / max(1, union)


def _center_inside(inner: Tuple[int, int, int, int], outer: Tuple[int, int, int, int]) -> bool:
    ix, iy, iw, ih = inner
    ox, oy, ow, oh = outer
    cx, cy = ix + iw / 2.0, iy + ih / 2.0
    return ox <= cx <= (ox + ow) and oy <= cy <= (oy + oh)


def detect_rtdetr_v2(
    img: Image.Image,
    threshold: float = 0.30,
    reading_order: str = "manga",
) -> List[Dict[str, Any]]:
    """Run ogkalu/comic-text-and-bubble-detector (RT-DETR-v2) with occlusion filtering and polygons."""
    rgb = img.convert("RGB")
    rgb_np = np.array(rgb)

    with _rtdetr_lock:
        processor, model = _load_rtdetr()
        inputs = processor(images=rgb, return_tensors="pt").to(_rtdetr_device)
        with torch.no_grad():
            outputs = model(**inputs)
        target_sizes = torch.tensor([[rgb.height, rgb.width]], device=_rtdetr_device)
        results = processor.post_process_object_detection(outputs, target_sizes=target_sizes, threshold=threshold)[0]

    id2label = getattr(model.config, "id2label", {})
    boxes: List[Dict[str, Any]] = []
    for score, label_id, box in zip(results["scores"], results["labels"], results["boxes"]):
        x1, y1, x2, y2 = [int(round(v)) for v in box.tolist()]
        x1, y1 = max(0, x1), max(0, y1)
        x2, y2 = min(rgb.width, x2), min(rgb.height, y2)
        w, h = max(1, x2 - x1), max(1, y2 - y1)
        label = str(id2label.get(int(label_id), f"class_{int(label_id)}"))

        # Filter out black censor bars / dark artwork occlusions classified as bubbles
        if "bubble" in label.lower() and is_occlusion_or_censor_block(rgb_np, x1, y1, w, h):
            continue

        polygon = (
            extract_bubble_polygon(rgb_np, x1, y1, w, h)
            if "bubble" in label.lower()
            else [[x1, y1], [x2, y1], [x2, y2], [x1, y2]]
        )

        boxes.append(
            {
                "id": "B0",
                "label": label,
                "x": x1,
                "y": y1,
                "w": w,
                "h": h,
                "normalized_bbox": normalize_bbox(x1, y1, w, h, rgb.width, rgb.height),
                "confidence": round(float(score), 4),
                "polygon": polygon,
                "reading_order": 0,
            }
        )
    return sort_reading_order(boxes, mode=reading_order)


def find_bubble_for_region(
    img_np: np.ndarray,
    rtdetr_bubbles: List[Dict[str, Any]],
    rx1: int,
    ry1: int,
    rx2: int,
    ry2: int,
) -> Optional[Dict[str, int]]:
    """Find the enclosing speech bubble (RT-DETR-v2 first, then OpenCV white-bubble contour fallback)."""
    ih, iw = img_np.shape[:2]
    rw, rh = max(1, rx2 - rx1), max(1, ry2 - ry1)
    r_tuple = (rx1, ry1, rw, rh)

    best_b = None
    best_score = 0.0
    for b in rtdetr_bubbles:
        bw, bh = b.get("w", 0), b.get("h", 0)
        bx, by = b.get("x", 0), b.get("y", 0)
        if bw <= 0 or bh <= 0:
            continue
        b_tuple = (bx, by, bw, bh)
        if _center_inside(r_tuple, b_tuple):
            # Prefer tightest enclosing bubble with decent overlap
            score = 1.0 + _iou(r_tuple, b_tuple)
        else:
            score = _iou(r_tuple, b_tuple)
        if score > best_score and score >= 0.2:
            best_score = score
            best_b = {"x": int(bx), "y": int(by), "width": int(bw), "height": int(bh)}

    if best_b is not None:
        return best_b

    # OpenCV fallback: find enclosing bright bubble contour around text center on inpainted image
    cx = max(0, min(iw - 1, (rx1 + rx2) // 2))
    cy = max(0, min(ih - 1, (ry1 + ry2) // 2))
    gray = cv2.cvtColor(img_np, cv2.COLOR_RGB2GRAY) if img_np.ndim == 3 else img_np
    if gray[cy, cx] < 180:
        return None

    # Local ROI around text box to keep contour search fast
    pad = max(rw, rh, 120)
    lx1, ly1 = max(0, rx1 - pad), max(0, ry1 - pad)
    lx2, ly2 = min(iw, rx2 + pad), min(ih, ry2 + pad)
    roi = gray[ly1:ly2, lx1:lx2]
    _, th = cv2.threshold(roi, 200, 255, cv2.THRESH_BINARY)
    contours, _ = cv2.findContours(th, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    rcx, rcy = cx - lx1, cy - ly1
    for c in contours:
        if cv2.pointPolygonTest(c, (float(rcx), float(rcy)), False) >= 0:
            bx, by, bw, bh = cv2.boundingRect(c)
            if bw >= rw * 0.8 and bh >= rh * 0.8 and bw < iw * 0.85 and bh < ih * 0.85:
                return {"x": int(lx1 + bx), "y": int(ly1 + by), "width": int(bw), "height": int(bh)}
    return None


def build_structured_cv_output(
    img: Image.Image,
    raw_detections: List[Dict[str, Any]],
    ocr_regions: List[Dict[str, Any]],
    reading_order: str = "manga",
) -> Dict[str, Any]:
    """Assemble the professional structured JSON (panels, bubbles with polygons, text_regions, evaluation)."""
    rgb_np = np.array(img.convert("RGB"))
    iw, ih = img.width, img.height
    panels = detect_panels(rgb_np)

    # Separate bubble containers from text detections
    bubble_dets = [d for d in raw_detections if "bubble" in d.get("label", "").lower() and "text" not in d.get("label", "").lower()]
    if not bubble_dets:
        # Fallback: treat 'bubble' class or outer containers as bubbles
        bubble_dets = [d for d in raw_detections if d.get("label", "").lower() == "bubble"]

    bubbles: List[Dict[str, Any]] = []
    for idx, b in enumerate(bubble_dets, start=1):
        bid = f"bubble_{idx:03d}"
        bx, by, bw, bh = b["x"], b["y"], b["w"], b["h"]
        bubbles.append(
            {
                "id": bid,
                "polygon": b.get("polygon") or [[bx, by], [bx + bw, by], [bx + bw, by + bh], [bx, by + bh]],
                "bbox": {"x": bx, "y": by, "width": bw, "height": bh},
                "normalized_bbox": normalize_bbox(bx, by, bw, bh, iw, ih),
                "confidence": b.get("confidence", 1.0),
                "tail": None,
                "text_regions": [],
            }
        )

    # Sort OCR text regions by reading order
    sorted_ocr = sort_reading_order(list(ocr_regions), mode=reading_order)
    text_regions: List[Dict[str, Any]] = []
    overlaps: List[Dict[str, Any]] = []
    issues: List[str] = []

    for idx, reg in enumerate(sorted_ocr, start=1):
        tid = f"text_{idx:03d}"
        rx, ry, rw, rh = reg["x"], reg["y"], reg["w"], reg["h"]
        matched_bubble_id: Optional[str] = None
        best_score = 0.0

        scored_bubbles = []
        for b in bubbles:
            bb = b["bbox"]
            b_tuple = (bb["x"], bb["y"], bb["width"], bb["height"])
            r_tuple = (rx, ry, rw, rh)
            score = (1.0 + _iou(r_tuple, b_tuple)) if _center_inside(r_tuple, b_tuple) else _iou(r_tuple, b_tuple)
            if score >= 0.15:
                scored_bubbles.append((score, b["id"]))

        scored_bubbles.sort(key=lambda item: item[0], reverse=True)
        matched_bubble_id = scored_bubbles[0][1] if scored_bubbles else None
        mapping_status = "unassigned"
        if len(scored_bubbles) >= 2 and (scored_bubbles[0][0] - scored_bubbles[1][0]) < 0.15:
            mapping_status = "ambiguous"
        elif matched_bubble_id:
            mapping_status = "matched"

        if matched_bubble_id:
            for b in bubbles:
                if b["id"] == matched_bubble_id:
                    b["text_regions"].append(tid)
                    break

        text_val = reg.get("text", "")
        lang = detect_language(text_val)
        region_type = "dialogue" if matched_bubble_id else ("sfx" if len(text_val) <= 12 else "narration")
        mask_id = f"mask_{tid}"
        poly = [[rx, ry], [rx + rw, ry], [rx + rw, ry + rh], [rx, ry + rh]]

        text_regions.append(
            {
                "id": tid,
                "bubble_id": matched_bubble_id,
                "mapping_status": mapping_status,
                "text": text_val,
                "language": lang,
                "orientation": detect_orientation(rw, rh, text_val),
                "bbox": {"x": rx, "y": ry, "width": rw, "height": rh},
                "normalized_bbox": normalize_bbox(rx, ry, rw, rh, iw, ih),
                "polygon": poly,
                "confidence": round(float(reg.get("confidence", 0.0)), 4),
                "type": region_type,
                "reading_order": idx,
                "mask_id": mask_id,
            }
        )

    # Check overlapping text regions
    for i in range(len(text_regions)):
        for j in range(i + 1, len(text_regions)):
            a = text_regions[i]["bbox"]
            b = text_regions[j]["bbox"]
            iou_val = _iou((a["x"], a["y"], a["width"], a["height"]), (b["x"], b["y"], b["width"], b["height"]))
            if iou_val > 0.35:
                overlaps.append({"a": text_regions[i]["id"], "b": text_regions[j]["id"], "iou": round(iou_val, 3)})

    if overlaps:
        issues.append(f"Detected {len(overlaps)} overlapping text region pair(s).")
    if not text_regions:
        issues.append("No text regions detected; try lowering threshold or using detector=ctd / fast_mode=false.")

    return {
        "image": {"width": iw, "height": ih},
        "panels": panels,
        "bubbles": bubbles,
        "text_regions": text_regions,
        "issues": issues,
        "evaluation": {
            "missed_text": [],
            "false_positives": [],
            "overlapping_regions": overlaps,
            "recommendations": [
                "Use fast_mode=false (detection_size=2048) for pages with very small or dense text.",
                "Combine detector=rtdetr_v2 for bubble polygons with ocr=48px for multilingual text.",
            ],
        },
    }
