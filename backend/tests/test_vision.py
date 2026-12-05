"""Mocked tests for backend/services/vision.py and POST /api/scout + /api/bases/save."""
import asyncio
import io
import json
import sys
from pathlib import Path

import httpx
from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from api import main as api_main  # noqa: E402
from services import vision  # noqa: E402


class FakeStructuredVision:
    def __init__(self, output):
        self.output = output

    async def ainvoke(self, messages):
        return self.output


class FakeVisionModel:
    def __init__(self, output):
        self.output = output

    def with_structured_output(self, schema):
        return FakeStructuredVision(self.output)


def _dummy_png_bytes(width: int = 1000, height: int = 1000) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (width, height), color=(60, 90, 40)).save(buf, format="PNG")
    return buf.getvalue()


def _diamond_corners() -> dict[str, list[float]]:
    return {
        "top": [500.0, 100.0],
        "right": [900.0, 500.0],
        "bottom": [500.0, 900.0],
        "left": [100.0, 500.0],
    }


def test_perspective_transform_round_trip():
    corners = _diamond_corners()
    m, m_inv, ordered = vision.compute_perspective_transform(corners)
    assert ordered == corners

    for expected_grid, px_pt in (
        ((0.0, 0.0), corners["top"]),
        ((44.0, 0.0), corners["right"]),
        ((44.0, 44.0), corners["bottom"]),
        ((0.0, 44.0), corners["left"]),
        ((22.0, 22.0), [500.0, 500.0]),
    ):
        gx, gy = vision.image_to_grid(m, px_pt[0], px_pt[1])
        assert abs(gx - expected_grid[0]) < 1e-3
        assert abs(gy - expected_grid[1]) < 1e-3

        rx, ry = vision.grid_to_image(m_inv, gx, gy)
        assert abs(rx - px_pt[0]) < 1e-2
        assert abs(ry - px_pt[1]) < 1e-2


def test_vision_detection_snapping_overlap_drop_and_rules_uncertain(monkeypatch):
    monkeypatch.setenv("USE_YOLO", "false")
    corners = _diamond_corners()
    _, m_inv, _ = vision.compute_perspective_transform(corners)

    # Project known grid building centers into pixel coordinates
    th1_px = vision.grid_to_image(m_inv, 22.0, 22.0)        # town_hall (4x4 at 20,20)
    th2_px = vision.grid_to_image(m_inv, 10.0, 10.0)        # second town_hall (over limit at TH16!)
    cn_ok_px = vision.grid_to_image(m_inv, 31.5, 31.5)      # cannon (3x3 at 30,30), conf 0.95
    cn_overlap_px = vision.grid_to_image(m_inv, 31.8, 31.8) # overlapping cannon, lower conf 0.88 -> dropped
    wt_low_px = vision.grid_to_image(m_inv, 14.5, 30.5)     # wizard_tower, low conf 0.65 -> uncertain

    fake_out = vision.VisionDetectionOutput(
        town_hall_level=16,
        buildings=[
            vision.VisionBuilding(type="town_hall", x_px=th1_px[0], y_px=th1_px[1], confidence=0.96),
            vision.VisionBuilding(type="town_hall", x_px=th2_px[0], y_px=th2_px[1], confidence=0.94),
            vision.VisionBuilding(type="cannon", x_px=cn_ok_px[0], y_px=cn_ok_px[1], confidence=0.95),
            vision.VisionBuilding(type="cannon", x_px=cn_overlap_px[0], y_px=cn_overlap_px[1], confidence=0.88),
            vision.VisionBuilding(type="wizard_tower", x_px=wt_low_px[0], y_px=wt_low_px[1], confidence=0.65),
            vision.VisionBuilding(type="nonexistent_stat", x_px=500.0, y_px=500.0, confidence=0.99),
        ],
    )
    monkeypatch.setattr(vision, "get_model", lambda a, temperature=0.2: FakeVisionModel(fake_out))

    res = asyncio.run(vision.ascout_base_from_image(_dummy_png_bytes(), corners))
    assert res["source"] == "vision-model"
    assert res["base"]["source"] == "vision-model"
    assert len(res["transform"]["matrix"]) == 3
    assert len(res["transform"]["inverse_matrix"]) == 3

    bldgs = res["base"]["buildings"]
    # Overlapping cannon + unknown building type must be dropped: 4 buildings remain.
    assert len(bldgs) == 4
    types = [b["type"] for b in bldgs]
    assert types.count("cannon") == 1
    assert types.count("town_hall") == 2
    assert "wizard_tower" in types

    # Both town_halls (count > 1 at TH16) and low-conf wizard_tower (<0.8) must be uncertain.
    assert set(res["uncertain_ids"]) == {"town_hall_1", "town_hall_2", "wizard_tower"}
    assert len(res["count_violations"]) == 1
    assert res["count_violations"][0]["type"] == "town_hall"


def test_use_yolo_hook_dispatch(monkeypatch):
    monkeypatch.setenv("USE_YOLO", "true")
    corners = _diamond_corners()
    _, m_inv, _ = vision.compute_perspective_transform(corners)
    th_px = vision.grid_to_image(m_inv, 22.0, 22.0)

    monkeypatch.setattr(
        vision,
        "_detect_with_yolo",
        lambda img, w, h, stats: vision.VisionDetectionOutput(
            town_hall_level=16,
            buildings=[vision.VisionBuilding(type="town_hall", x_px=th_px[0], y_px=th_px[1], confidence=0.92)],
        ),
    )
    res = asyncio.run(vision.ascout_base_from_image(_dummy_png_bytes(), corners))
    assert res["source"] == "yolo"
    assert len(res["base"]["buildings"]) == 1


def test_yolo_default_scout_pt_and_gemini_fallback(monkeypatch, tmp_path):
    corners = _diamond_corners()
    _, m_inv, _ = vision.compute_perspective_transform(corners)
    sc_px = vision.grid_to_image(m_inv, 14.5, 14.5)
    eg_px = vision.grid_to_image(m_inv, 22.0, 22.0)

    # 1. Uses DEFAULT_YOLO_MODEL_PATH (backend/models/scout.pt) when YOLO_MODEL_PATH unset
    assert vision.DEFAULT_YOLO_MODEL_PATH == ROOT / "models" / "scout.pt"
    fake_weights = tmp_path / "scout.pt"
    fake_weights.write_bytes(b"stub")
    monkeypatch.setattr(vision, "DEFAULT_YOLO_MODEL_PATH", fake_weights)
    monkeypatch.delenv("YOLO_MODEL_PATH", raising=False)
    monkeypatch.setenv("USE_YOLO", "true")

    class _FakeTensor:
        def __init__(self, vals):
            self._vals = vals

        def __getitem__(self, idx):
            return _FakeTensor([self._vals[idx]]) if isinstance(self._vals[idx], (int, float)) else self._vals[idx]

        def __float__(self):
            return float(self._vals[0])

        def __int__(self):
            return int(self._vals[0])

        def tolist(self):
            return list(self._vals)

    class _FakeBox:
        def __init__(self, cls_idx, xyxy, conf):
            self.cls = _FakeTensor([cls_idx])
            self.xyxy = [_FakeTensor(xyxy)]
            self.conf = _FakeTensor([conf])

    class _FakeResult:
        names = {0: "scattershot", 1: "eagle"}
        boxes = [
            _FakeBox(0, [sc_px[0] - 20, sc_px[1] - 20, sc_px[0] + 20, sc_px[1] + 20], 0.91),
            _FakeBox(1, [eg_px[0] - 25, eg_px[1] - 25, eg_px[0] + 25, eg_px[1] + 25], 0.93),
        ]

    loaded_paths: list[str] = []
    vision._load_yolo_model.cache_clear()
    monkeypatch.setattr(
        vision,
        "_load_yolo_model",
        lambda path: loaded_paths.append(path) or (lambda rgb, **kw: [_FakeResult()]),
    )

    res = asyncio.run(vision.ascout_base_from_image(_dummy_png_bytes(), corners))
    assert loaded_paths == [str(fake_weights)]
    assert res["source"] == "yolo"
    assert {b["type"] for b in res["base"]["buildings"]} == {"scattershot", "eagle_artillery"}

    # 2. Falls back cleanly to Gemini vision when YOLO weights are missing or fail
    monkeypatch.setenv("YOLO_MODEL_PATH", str(tmp_path / "does_not_exist.pt"))
    fallback_out = vision.VisionDetectionOutput(
        town_hall_level=16,
        buildings=[vision.VisionBuilding(type="town_hall", x_px=eg_px[0], y_px=eg_px[1], confidence=0.95)],
    )
    monkeypatch.setattr(vision, "get_model", lambda a, temperature=0.2: FakeVisionModel(fallback_out))

    fallback_res = asyncio.run(vision.ascout_base_from_image(_dummy_png_bytes(), corners))
    assert fallback_res["source"] == "vision-model"
    assert fallback_res["base"]["buildings"][0]["type"] == "town_hall"


def test_train_scout_class_map_and_coco_to_yolo(tmp_path):
    import zipfile

    import train_scout

    assert train_scout.PRETRAINED_MODEL == "yolo26n.pt"
    assert train_scout.DEFAULT_WEIGHTS == ROOT / "models" / "scout.pt"
    assert train_scout.CLASS_MAP == {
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

    raw_dir = tmp_path / "raw"
    raw_dir.mkdir()
    out_dir = tmp_path / "yolo"

    coco = {
        "images": [{"id": 1, "file_name": "sample.png", "width": 100, "height": 100}],
        "categories": [
            {"id": 0, "name": "ad"},
            {"id": 1, "name": "wizztower"},
            {"id": 2, "name": "kingpad"},
        ],
        "annotations": [
            {"id": 1, "image_id": 1, "category_id": 0, "bbox": [10, 20, 20, 40]},
            {"id": 2, "image_id": 1, "category_id": 1, "bbox": [50, 50, 10, 10]},
            {"id": 3, "image_id": 1, "category_id": 2, "bbox": [0, 0, 10, 10]},
        ],
    }
    img_bytes = _dummy_png_bytes(100, 100)
    for zip_name in ("train.zip", "valid.zip", "test.zip"):
        with zipfile.ZipFile(raw_dir / zip_name, "w") as zf:
            zf.writestr("_annotations.coco.json", json.dumps(coco))
            zf.writestr("sample.png", img_bytes)

    data_yaml = train_scout.prepare_yolo_dataset(raw_dir=raw_dir, out_dir=out_dir)
    assert data_yaml.exists()
    yaml_text = data_yaml.read_text(encoding="utf-8")
    assert "nc: 12" in yaml_text
    assert "town_hall" in yaml_text

    lbl_lines = (out_dir / "labels" / "train" / "sample.txt").read_text(encoding="utf-8").splitlines()
    # kingpad dropped; ad and wizztower kept
    assert len(lbl_lines) == 2
    ad_idx = train_scout.NAME_TO_IDX["air_defense"]
    wt_idx = train_scout.NAME_TO_IDX["wizard_tower"]
    assert lbl_lines[0].startswith(f"{ad_idx} 0.200000 0.400000 0.200000 0.400000")
    assert lbl_lines[1].startswith(f"{wt_idx} 0.550000 0.550000 0.100000 0.100000")


def _synthetic_diamond_png_bytes(width: int = 800, height: int = 800) -> bytes:
    import cv2
    import numpy as np

    canvas = np.zeros((height, width, 3), dtype=np.uint8)
    diamond = np.array(
        [[width // 2, 100], [width - 80, height // 2], [width // 2, height - 100], [80, height // 2]],
        dtype=np.int32,
    )
    # Bright meadow green in BGR -> HSV hue ~50 (within green grass range)
    cv2.fillPoly(canvas, [diamond], (45, 165, 65))
    ok, encoded = cv2.imencode(".png", canvas)
    assert ok
    return encoded.tobytes()


def test_auto_detect_diamond_corners_and_api_scout_fallback(monkeypatch):
    # 1. Auto-detects clear green diamond on synthetic screenshot and returns None on blank image
    diamond_bytes = _synthetic_diamond_png_bytes()
    detected = vision.auto_detect_diamond_corners(diamond_bytes)
    assert detected is not None
    assert abs(detected["top"][1] - 100) < 15
    assert abs(detected["right"][0] - 720) < 15
    assert abs(detected["bottom"][1] - 700) < 15
    assert abs(detected["left"][0] - 80) < 15

    assert vision.auto_detect_diamond_corners(_dummy_png_bytes(400, 400)) is None

    # 2. Check real_base_1.png if present on disk
    real_shot = ROOT.parent / "data" / "demo" / "screenshots" / "real_base_1.png"
    if real_shot.exists():
        real_corners = vision.auto_detect_diamond_corners(real_shot.read_bytes())
        assert real_corners is not None

    # 3. POST /api/scout without corners: auto-detects diamond and includes range/hits on buildings
    fake_out = vision.VisionDetectionOutput(
        town_hall_level=16,
        buildings=[
            vision.VisionBuilding(type="inferno_tower", x_px=400.0, y_px=380.0, confidence=0.92),
            vision.VisionBuilding(type="air_defense", x_px=340.0, y_px=400.0, confidence=0.90),
            vision.VisionBuilding(type="clan_castle", x_px=430.0, y_px=420.0, confidence=0.91),
        ],
    )
    monkeypatch.setenv("USE_YOLO", "false")
    monkeypatch.setattr(vision, "get_model", lambda a, temperature=0.2: FakeVisionModel(fake_out))

    async def _run():
        transport = httpx.ASGITransport(app=api_main.app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            ok_resp = await client.post(
                "/api/scout",
                files={"screenshot": ("diamond.png", diamond_bytes, "image/png")},
            )
            assert ok_resp.status_code == 200
            ok_data = ok_resp.json()
            assert ok_data["auto_corners"] is True
            assert ok_data["transform"]["inverse_matrix"]
            by_type = {b["type"]: b for b in ok_data["base"]["buildings"]}
            assert by_type["inferno_tower"]["hits"] == "both"
            assert by_type["air_defense"]["hits"] == "air"
            assert by_type["clan_castle"]["hits"] == "cc"

            # Blank image without corners triggers needs_corners fallback
            blank_resp = await client.post(
                "/api/scout",
                files={"screenshot": ("blank.png", _dummy_png_bytes(500, 500), "image/png")},
            )
            assert blank_resp.status_code == 200
            blank_data = blank_resp.json()
            assert blank_data["needs_corners"] is True
            assert blank_data["image_size"] == {"width": 500, "height": 500}

    asyncio.run(_run())


def test_api_scout_multipart_and_save_base(monkeypatch, tmp_path):
    corners = _diamond_corners()
    _, m_inv, _ = vision.compute_perspective_transform(corners)
    th_px = vision.grid_to_image(m_inv, 22.0, 22.0)

    fake_out = vision.VisionDetectionOutput(
        town_hall_level=16,
        buildings=[vision.VisionBuilding(type="town_hall", x_px=th_px[0], y_px=th_px[1], confidence=0.95)],
    )
    monkeypatch.setenv("USE_YOLO", "false")
    monkeypatch.setattr(vision, "get_model", lambda a, temperature=0.2: FakeVisionModel(fake_out))
    monkeypatch.setattr(api_main, "DEMO_DIR", tmp_path)

    async def _run():
        transport = httpx.ASGITransport(app=api_main.app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            scout_resp = await client.post(
                "/api/scout",
                files={"screenshot": ("real_base_1.png", _dummy_png_bytes(), "image/png")},
                data={"corners": json.dumps(corners)},
            )
            assert scout_resp.status_code == 200
            payload = scout_resp.json()
            assert payload["source"] == "vision-model"
            assert payload["base"]["buildings"][0]["type"] == "town_hall"
            assert payload["transform"]["inverse_matrix"]

            save_resp = await client.post(
                "/api/bases/save",
                json={"filename": "real_base_1.json", "base": payload["base"]},
            )
            assert save_resp.status_code == 200
            assert save_resp.json()["saved"] == "data/demo/real_base_1.json"
            assert (tmp_path / "real_base_1.json").exists()

    asyncio.run(_run())
