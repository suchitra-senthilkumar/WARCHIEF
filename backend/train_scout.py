"""Train a YOLO26n building detector on keremberke and save backend/models/scout.pt.

Usage:
    python backend/train_scout.py
"""
from __future__ import annotations

import argparse
import collections
import json
import shutil
import zipfile
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parent
REPO_ROOT = BACKEND_DIR.parent
KEREMBERKE_DIR = REPO_ROOT / "data" / "datasets" / "keremberke"
RAW_DATA_DIR = KEREMBERKE_DIR / "data"
YOLO_DATA_DIR = KEREMBERKE_DIR / "yolo_dataset"
RUNS_DIR = KEREMBERKE_DIR / "runs"
DEFAULT_WEIGHTS = BACKEND_DIR / "models" / "scout.pt"
PRETRAINED_MODEL = "yolo26n.pt"

CLASS_MAP: dict[str, str] = {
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
CLASS_NAMES: list[str] = sorted(CLASS_MAP.values())
NAME_TO_IDX: dict[str, int] = {name: i for i, name in enumerate(CLASS_NAMES)}

SPLIT_ZIPS: dict[str, str] = {
    "train": "train.zip",
    "val": "valid.zip",
    "test": "test.zip",
}


def prepare_yolo_dataset(
    raw_dir: Path = RAW_DATA_DIR,
    out_dir: Path = YOLO_DATA_DIR,
    force: bool = False,
) -> Path:
    """Convert keremberke COCO zips into YOLO format if data.yaml is missing (or force=True)."""
    data_yaml = out_dir / "data.yaml"
    if data_yaml.exists() and not force:
        return data_yaml

    per_class_counts: collections.Counter[str] = collections.Counter()

    for split_name, zip_name in SPLIT_ZIPS.items():
        zip_path = raw_dir / zip_name
        if not zip_path.exists():
            raise FileNotFoundError(f"Missing dataset archive: {zip_path}")

        img_out = out_dir / "images" / split_name
        lbl_out = out_dir / "labels" / split_name
        img_out.mkdir(parents=True, exist_ok=True)
        lbl_out.mkdir(parents=True, exist_ok=True)

        with zipfile.ZipFile(zip_path, "r") as zf:
            coco = json.loads(zf.read("_annotations.coco.json").decode("utf-8"))
            cat_id_to_raw = {c["id"]: c["name"] for c in coco["categories"]}
            anns_by_img: dict[int, list[dict]] = collections.defaultdict(list)
            for ann in coco["annotations"]:
                anns_by_img[ann["image_id"]].append(ann)

            available_files = set(zf.namelist())
            written_imgs = 0
            written_boxes = 0

            for img in coco["images"]:
                fname = img["file_name"]
                width = float(img["width"])
                height = float(img["height"])
                if width <= 0 or height <= 0 or fname not in available_files:
                    continue

                (img_out / fname).write_bytes(zf.read(fname))
                lines: list[str] = []
                for ann in anns_by_img.get(img["id"], []):
                    raw_cat = cat_id_to_raw.get(ann["category_id"], "")
                    mapped = CLASS_MAP.get(raw_cat)
                    if mapped is None:
                        continue
                    bx, by, bw, bh = [float(v) for v in ann["bbox"]]
                    if bw <= 0 or bh <= 0:
                        continue
                    xc = max(0.0, min(1.0, (bx + bw / 2.0) / width))
                    yc = max(0.0, min(1.0, (by + bh / 2.0) / height))
                    wn = max(0.0, min(1.0, bw / width))
                    hn = max(0.0, min(1.0, bh / height))
                    if wn <= 0 or hn <= 0:
                        continue
                    cls_id = NAME_TO_IDX[mapped]
                    lines.append(f"{cls_id} {xc:.6f} {yc:.6f} {wn:.6f} {hn:.6f}")
                    per_class_counts[mapped] += 1
                    written_boxes += 1

                stem = Path(fname).stem
                (lbl_out / f"{stem}.txt").write_text("\n".join(lines), encoding="utf-8")
                written_imgs += 1

            print(f"[{split_name}] {written_imgs} images, {written_boxes} mapped boxes")

    yaml_lines = [
        f"path: {out_dir.as_posix()}",
        "train: images/train",
        "val: images/val",
        "test: images/test",
        f"nc: {len(CLASS_NAMES)}",
        "names:",
        *[f"  {i}: {name}" for i, name in enumerate(CLASS_NAMES)],
    ]
    data_yaml.write_text("\n".join(yaml_lines) + "\n", encoding="utf-8")
    print(f"Prepared YOLO dataset at {data_yaml}")
    print(f"Class distribution: {dict(sorted(per_class_counts.items()))}")
    return data_yaml


def _resolve_base_weights() -> str:
    local_cache = KEREMBERKE_DIR / PRETRAINED_MODEL
    if local_cache.exists():
        return str(local_cache)
    return PRETRAINED_MODEL


def train_and_evaluate(
    epochs: int = 40,
    imgsz: int = 640,
    device: str = "cpu",
    output_path: Path = DEFAULT_WEIGHTS,
    force_convert: bool = False,
) -> Path:
    """Train smallest YOLO26 model (yolo26n.pt), save weights, and print per-class mAP50."""
    from ultralytics import YOLO

    data_yaml = prepare_yolo_dataset(force=force_convert)
    base_weights = _resolve_base_weights()
    print(f"Training {base_weights} (imgsz={imgsz}, epochs={epochs}, device={device})...")

    model = YOLO(base_weights)
    model.train(
        data=str(data_yaml),
        imgsz=imgsz,
        epochs=epochs,
        device=device,
        workers=0,
        project=str(RUNS_DIR),
        name="scout_yolo26n",
        exist_ok=True,
    )

    best_pt = RUNS_DIR / "scout_yolo26n" / "weights" / "best.pt"
    if not best_pt.exists():
        best_pt = RUNS_DIR / "scout_yolo26n" / "weights" / "last.pt"
    if not best_pt.exists():
        raise FileNotFoundError(f"Training did not produce weights under {RUNS_DIR / 'scout_yolo26n'}")

    output_path.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(best_pt, output_path)
    print(f"Saved trained model to {output_path}")

    val_model = YOLO(str(output_path))
    metrics = val_model.val(
        data=str(data_yaml),
        imgsz=imgsz,
        device=device,
        workers=0,
    )

    print(f"\nOverall mAP50: {metrics.box.map50:.4f} | mAP50-95: {metrics.box.map:.4f}")
    print("Per-class mAP50:")
    idx_to_ap50 = {
        int(cls_idx): float(ap50)
        for cls_idx, ap50 in zip(metrics.box.ap_class_index, metrics.box.ap50)
    }
    names = val_model.names
    for cls_idx in sorted(names.keys()):
        ap50 = idx_to_ap50.get(int(cls_idx), float("nan"))
        print(f"  {int(cls_idx):2d} {names[cls_idx]:<16s} mAP50={ap50:.4f}")

    return output_path


def main() -> None:
    parser = argparse.ArgumentParser(description="Train YOLO26n scout detector on keremberke dataset.")
    parser.add_argument("--epochs", type=int, default=40)
    parser.add_argument("--imgsz", type=int, default=640)
    parser.add_argument("--device", type=str, default="cpu")
    parser.add_argument("--output", type=Path, default=DEFAULT_WEIGHTS)
    parser.add_argument("--force-convert", action="store_true")
    args = parser.parse_args()

    train_and_evaluate(
        epochs=args.epochs,
        imgsz=args.imgsz,
        device=args.device,
        output_path=args.output,
        force_convert=args.force_convert,
    )


if __name__ == "__main__":
    main()
