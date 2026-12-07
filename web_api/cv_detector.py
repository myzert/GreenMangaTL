"""Computer Vision Bubble, Text, and Coordinate Detector (RT-DETR-v2 + Fallback)."""

import os
import threading
from typing import Any, Dict, List

import torch
from PIL import Image

RTDETR_MODEL_ID = os.environ.get("GM_RTDETR_MODEL", "ogkalu/comic-text-and-bubble-detector")

_rtdetr_lock = threading.Lock()
_rtdetr_processor = None
_rtdetr_model = None
_rtdetr_device = "cuda" if (os.environ.get("MIT_USE_GPU", "0") == "1" and torch.cuda.is_available()) else "cpu"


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


def sort_reading_order(boxes: List[Dict[str, Any]], mode: str = "manga") -> List[Dict[str, Any]]:
    """Sort bounding boxes by reading order ('manga': right-to-left top-to-bottom, 'webtoon': top-to-bottom)."""
    if mode == "webtoon":
        ordered = sorted(boxes, key=lambda b: (b["y"] // 80, b["x"]))
    else:
        ordered = sorted(boxes, key=lambda b: (b["y"] // 120, -(b["x"] + b["w"])))
    for idx, b in enumerate(ordered, start=1):
        b["reading_order"] = idx
        b["id"] = f"B{idx}"
    return ordered


def detect_rtdetr_v2(
    img: Image.Image,
    threshold: float = 0.35,
    reading_order: str = "manga",
) -> List[Dict[str, Any]]:
    """Run ogkalu/comic-text-and-bubble-detector (RT-DETR-v2) for bubble, text_bubble, and text_free."""
    with _rtdetr_lock:
        processor, model = _load_rtdetr()
        rgb = img.convert("RGB")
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
        boxes.append(
            {
                "id": "B0",
                "label": label,
                "x": x1,
                "y": y1,
                "w": w,
                "h": h,
                "confidence": round(float(score), 4),
                "polygon": [[x1, y1], [x2, y1], [x2, y2], [x1, y2]],
                "reading_order": 0,
            }
        )
    return sort_reading_order(boxes, mode=reading_order)
