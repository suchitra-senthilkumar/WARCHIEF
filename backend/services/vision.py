"""Vision pipeline: perspective transform to 44x44 grid + Gemini vision / YOLO hook."""
from __future__ import annotations

import asyncio
import base64
import io
import logging
import os
from functools import lru_cache
from pathlib import Path
from typing import Any

import cv2
import numpy as np
from langchain_core.messages import HumanMessage
from PIL import Image
from pydantic import BaseModel, Field

from agents.config import get_model
from services.rules import check_base_counts, infer_town_hall
from simengine import load_stats

logger = logging.getLogger(__name__)

GRID = 44
GRID_CORNERS = np.array([[0.0, 0.0], [44.0, 0.0], [44.0, 44.0], [0.0, 44.0]], dtype=np.float32)
DEFAULT_YOLO_MODEL_PATH = Path(__file__).resolve().parents[1] / "models" / "scout.pt"

_YOLO_CLASS_ALIASES: dict[str, str] = {
    "ad": "air_defense",
    "inferno": "inferno_tower",
    "scattershot": "scattershot",
    "clancastle": "clan_castle",
    "canon": "cannon",
    "wizztower": "wizard_tower",
    "xbow": "x_bow",
    "mortar": "mortar",
    "airsweeper": "air_sweeper",
    "bombtower": "bomb_tower",
    "eagle": "eagle_artillery",
    "th13": "town_hall",
}


class VisionBuilding(BaseModel):
    type: str
    x_px: float
    y_px: float
    confidence: float = Field(default=0.85, ge=0.0, le=1.0)


class VisionDetectionOutput(BaseModel):
    town_hall_level: int | None = None
    buildings: list[VisionBuilding] = []


def _use_yolo() -> bool:
    return os.getenv("USE_YOLO", "false").strip().lower() in {"1", "true", "yes", "on"}


def _normalize_corners(corners: dict[str, Any] | list[Any]) -> tuple[np.ndarray, dict[str, list[float]]]:
    """Return (4x2 float32 src array, ordered corners dict) for top, right, bottom, left."""
    if isinstance(corners, dict):
        ordered = {
            name: [float(corners[name][0]), float(corners[name][1])]
            for name in ("top", "right", "bottom", "left")
        }
    elif isinstance(corners, (list, tuple)) and len(corners) == 4:
        names = ("top", "right", "bottom", "left")
        ordered = {
            name: [float(pt[0]), float(pt[1])]
            for name, pt in zip(names, corners)
        }
    else:
        raise ValueError("corners must be {top, right, bottom, left} or a 4-element list")

    src = np.array(
        [ordered["top"], ordered["right"], ordered["bottom"], ordered["left"]],
        dtype=np.float32,
    )
    return src, ordered


def compute_perspective_transform(
    corners: dict[str, Any] | list[Any],
) -> tuple[np.ndarray, np.ndarray, dict[str, list[float]]]:
    """Compute forward (image -> 44x44 grid) and inverse (grid -> image) homographies."""
    src, ordered = _normalize_corners(corners)
    matrix = cv2.getPerspectiveTransform(src, GRID_CORNERS)
    inverse_matrix = cv2.getPerspectiveTransform(GRID_CORNERS, src)
    return matrix, inverse_matrix, ordered


def auto_detect_diamond_corners(image_bytes: bytes) -> dict[str, list[float]] | None:
    """Attempt to locate the 4 isometric meadow diamond corners (top, right, bottom, left).

    Returns ordered corner coordinates in pixels, or None if the diamond cannot be
    detected reliably (e.g. cropped, occluded, or blank images).
    """
    from PIL import UnidentifiedImageError

    try:
        with Image.open(io.BytesIO(image_bytes)) as img:
            rgb = np.array(img.convert("RGB"))
    except (UnidentifiedImageError, OSError):
        return None
    if rgb.size == 0:
        return None
    img_h, img_w = rgb.shape[:2]
    img_area = float(img_h * img_w)
    if img_h < 64 or img_w < 64:
        return None

    hsv = cv2.cvtColor(rgb, cv2.COLOR_RGB2HSV)
    mask = cv2.inRange(hsv, (25, 45, 50), (95, 255, 255))
    mask = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, np.ones((25, 25), np.uint8))
    mask = cv2.morphologyEx(mask, cv2.MORPH_OPEN, np.ones((15, 15), np.uint8))

    contours, _ = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    if not contours:
        return None

    largest = max(contours, key=cv2.contourArea)
    contour_area = float(cv2.contourArea(largest))
    area_frac = contour_area / img_area
    if area_frac < 0.08 or area_frac > 0.72:
        return None

    hull = cv2.convexHull(largest).reshape(-1, 2)
    top = hull[hull[:, 1].argmin()].astype(float)
    right = hull[hull[:, 0].argmax()].astype(float)
    bottom = hull[hull[:, 1].argmax()].astype(float)
    left = hull[hull[:, 0].argmin()].astype(float)

    dx = float(right[0] - left[0])
    dy = float(bottom[1] - top[1])
    if dx < 0.35 * img_w or dy < 0.25 * img_h:
        return None

    diamond_poly = np.array([top, right, bottom, left], dtype=np.float32)
    diamond_area = float(cv2.contourArea(diamond_poly))
    if diamond_area < 0.08 * img_area:
        return None

    # Ensure approximate diamond symmetry (top/bottom aligned, left/right aligned).
    if abs(float(top[0] - bottom[0])) > 0.28 * dx or abs(float(left[1] - right[1])) > 0.28 * dy:
        return None

    return {
        "top": [round(float(top[0]), 1), round(float(top[1]), 1)],
        "right": [round(float(right[0]), 1), round(float(right[1]), 1)],
        "bottom": [round(float(bottom[0]), 1), round(float(bottom[1]), 1)],
        "left": [round(float(left[0]), 1), round(float(left[1]), 1)],
    }


def image_to_grid(matrix: np.ndarray, x_px: float, y_px: float) -> tuple[float, float]:
    """Project one pixel point into 44x44 grid coordinates."""
    pts = np.array([[[float(x_px), float(y_px)]]], dtype=np.float32)
    out = cv2.perspectiveTransform(pts, matrix)
    return float(out[0, 0, 0]), float(out[0, 0, 1])


def grid_to_image(inverse_matrix: np.ndarray, gx: float, gy: float) -> tuple[float, float]:
    """Project one 44x44 grid coordinate back into image pixel coordinates."""
    pts = np.array([[[float(gx), float(gy)]]], dtype=np.float32)
    out = cv2.perspectiveTransform(pts, inverse_matrix)
    return float(out[0, 0, 0]), float(out[0, 0, 1])


def _normalize_building_type(raw_type: str, allowed: dict[str, Any]) -> str | None:
    key = (
        raw_type.strip()
        .lower()
        .replace("-", "_")
        .replace(" ", "_")
        .replace(".", "")
    )
    key = _YOLO_CLASS_ALIASES.get(key, key)
    if key in allowed:
        return key
    return None


async def _detect_with_vision_model(
    image_bytes: bytes,
    mime_type: str,
    width: int,
    height: int,
    stats: dict[str, Any],
) -> VisionDetectionOutput:
    """Ask Gemini vision (`get_model('scout')`) for building types and pixel centers."""
    allowed_types = list(stats.get("buildings", {}).keys())
    prompt = (
        f"Inspect this {width}x{height} pixel game base screenshot.\n"
        "Detect every visible building inside the base diamond.\n"
        f"Use ONLY these building `type` keys: {', '.join(allowed_types)}.\n"
        "For each building return its `type`, center pixel coordinates (`x_px`, `y_px` within "
        f"0..{width} and 0..{height}), and `confidence` between 0 and 1.\n"
        "Also estimate `town_hall_level` if visible, or null."
    )
    b64 = base64.b64encode(image_bytes).decode("ascii")
    msg = HumanMessage(
        content=[
            {"type": "text", "text": prompt},
            {"type": "image_url", "image_url": {"url": f"data:{mime_type};base64,{b64}"}},
        ]
    )
    model = get_model("scout")
    structured = model.with_structured_output(VisionDetectionOutput)
    if hasattr(structured, "ainvoke"):
        raw = await structured.ainvoke([msg])
    else:
        raw = structured.invoke([msg])
    if isinstance(raw, VisionDetectionOutput):
        return raw
    if isinstance(raw, dict):
        return VisionDetectionOutput.model_validate(raw)
    if hasattr(raw, "model_dump"):
        return VisionDetectionOutput.model_validate(raw.model_dump())
    raise TypeError(f"Unexpected vision output type: {type(raw).__name__}")


@lru_cache(maxsize=2)
def _load_yolo_model(model_path: str):
    from ultralytics import YOLO

    return YOLO(model_path)


def _detect_with_yolo(
    image_bytes: bytes,
    width: int,
    height: int,
    stats: dict[str, Any],
) -> VisionDetectionOutput:
    """Detect buildings using trained YOLO26 weights (defaults to backend/models/scout.pt)."""
    model_path = os.getenv("YOLO_MODEL_PATH", "").strip() or str(DEFAULT_YOLO_MODEL_PATH)
    if not Path(model_path).exists():
        raise FileNotFoundError(f"YOLO weights not found at {model_path}")

    model = _load_yolo_model(model_path)
    with Image.open(io.BytesIO(image_bytes)) as img:
        rgb = img.convert("RGB")
        results = model(rgb, imgsz=640, conf=0.25, verbose=False)

    detections: list[VisionBuilding] = []
    allowed = stats.get("buildings", {})
    for res in results:
        names = res.names or {}
        for box in res.boxes:
            cls_name = names.get(int(box.cls[0]), "")
            btype = _normalize_building_type(cls_name, allowed)
            if not btype:
                continue
            x1, y1, x2, y2 = box.xyxy[0].tolist()
            detections.append(
                VisionBuilding(
                    type=btype,
                    x_px=(x1 + x2) / 2.0,
                    y_px=(y1 + y2) / 2.0,
                    confidence=float(box.conf[0]),
                )
            )
    return VisionDetectionOutput(buildings=detections)


async def ascout_base_from_image(
    image_bytes: bytes,
    corners: dict[str, Any] | list[Any],
    mime_type: str = "image/png",
) -> dict[str, Any]:
    """Run vision detection + perspective projection + footprint snapping + rule checks."""
    with Image.open(io.BytesIO(image_bytes)) as img:
        img_w, img_h = img.size

    matrix, inverse_matrix, ordered_corners = compute_perspective_transform(corners)
    stats = load_stats()
    allowed_buildings = stats.get("buildings", {})

    if _use_yolo():
        try:
            detection = await asyncio.to_thread(_detect_with_yolo, image_bytes, img_w, img_h, stats)
            if detection.buildings:
                source = "yolo"
            else:
                logger.warning("YOLO returned 0 buildings; falling back to Gemini vision.")
                source = "vision-model"
                detection = await _detect_with_vision_model(image_bytes, mime_type, img_w, img_h, stats)
        except Exception as exc:  # noqa: BLE001
            logger.warning("YOLO detection failed (%s); falling back to Gemini vision.", exc)
            source = "vision-model"
            detection = await _detect_with_vision_model(image_bytes, mime_type, img_w, img_h, stats)
    else:
        source = "vision-model"
        detection = await _detect_with_vision_model(image_bytes, mime_type, img_w, img_h, stats)

    # Convert pixel centers -> 44x44 grid -> snap to footprints -> drop overlaps (higher confidence wins).
    candidates: list[tuple[float, str, int, int, int]] = []
    for det in detection.buildings:
        btype = _normalize_building_type(det.type, allowed_buildings)
        if not btype:
            continue
        gx, gy = image_to_grid(matrix, det.x_px, det.y_px)
        if gx < -1.5 or gx > GRID + 1.5 or gy < -1.5 or gy > GRID + 1.5:
            continue
        sz = int(allowed_buildings[btype].get("size", 3))
        tx = max(0, min(GRID - sz, int(round(gx - sz / 2.0))))
        ty = max(0, min(GRID - sz, int(round(gy - sz / 2.0))))
        candidates.append((float(det.confidence), btype, tx, ty, sz))

    candidates.sort(key=lambda item: -item[0])

    occupied: set[tuple[int, int]] = set()
    placed: list[dict[str, Any]] = []
    type_counts: dict[str, int] = {}

    for conf, btype, tx, ty, sz in candidates:
        footprint = {(tx + dx, ty + dy) for dx in range(sz) for dy in range(sz)}
        if footprint & occupied:
            continue
        occupied.update(footprint)
        type_counts[btype] = type_counts.get(btype, 0) + 1
        b_stat = allowed_buildings[btype]
        placed_entry: dict[str, Any] = {
            "type": btype,
            "x": tx,
            "y": ty,
            "size": sz,
            "confidence": round(conf, 3),
        }
        if b_stat.get("range") is not None:
            placed_entry["range"] = b_stat["range"]
        if b_stat.get("hits") is not None:
            placed_entry["hits"] = b_stat["hits"]
        elif btype == "clan_castle":
            placed_entry["range"] = 12
            placed_entry["hits"] = "cc"
        placed.append(placed_entry)

    # Assign unique IDs cleanly (plain name if only 1 of that type, else _1, _2, ...).
    seen_per_type: dict[str, int] = {}
    for item in placed:
        btype = item["type"]
        if type_counts[btype] == 1:
            item["id"] = btype
        else:
            seen_per_type[btype] = seen_per_type.get(btype, 0) + 1
            item["id"] = f"{btype}_{seen_per_type[btype]}"

    base: dict[str, Any] = {
        "name": "Scouted Base",
        "camp_capacity": 80,
        "spell_capacity": 6,
        "buildings": placed,
        "walls": [],
        "trap_counts": {"giant_bomb": 2, "air_bomb": 1},
        "trap_candidates": {},
        "known_traps": [],
        "source": source,
    }
    if detection.town_hall_level is not None:
        base["town_hall"] = int(detection.town_hall_level)

    th = infer_town_hall(base, fallback_th=16)
    count_violations = check_base_counts(base, town_hall=th)
    over_limit_ids = {bid for v in count_violations for bid in v.get("ids", [])}

    uncertain_ids: list[str] = []
    for item in placed:
        is_uncertain = item["confidence"] < 0.8 or item["id"] in over_limit_ids
        if is_uncertain:
            item["uncertain"] = True
            uncertain_ids.append(item["id"])

    avg_conf = round(sum(b["confidence"] for b in placed) / len(placed), 3) if placed else 0.0

    return {
        "base": base,
        "confidence": avg_conf,
        "source": source,
        "uncertain_ids": uncertain_ids,
        "count_violations": count_violations,
        "transform": {
            "grid": GRID,
            "corners": ordered_corners,
            "matrix": matrix.tolist(),
            "inverse_matrix": inverse_matrix.tolist(),
            "image_size": {"width": img_w, "height": img_h},
        },
    }


def scout_base_from_image(
    image_bytes: bytes,
    corners: dict[str, Any] | list[Any],
    mime_type: str = "image/png",
) -> dict[str, Any]:
    """Synchronous wrapper for ascout_base_from_image."""
    return asyncio.run(ascout_base_from_image(image_bytes, corners, mime_type=mime_type))
