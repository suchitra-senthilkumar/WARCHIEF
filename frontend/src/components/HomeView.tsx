import { useState } from "react";
import { saveConfirmedBase, scoutScreenshot } from "../api";
import { BUILDING_SIZES, BUILDING_TYPES, SAMPLE_BASE } from "../data/demo";
import { buildTransformFromCorners } from "../homography";
import type {
  BaseBuilding,
  BaseMap,
  BasePreset,
  ScreenshotPreset,
  TransformData,
} from "../types";
import {
  CORNER_ORDER,
  ScreenshotScoutCanvas,
  type CornerName,
} from "./ScreenshotScoutCanvas";

interface HomeViewProps {
  presets: BasePreset[];
  screenshots: ScreenshotPreset[];
  activeBase: BaseMap;
  onChangeBase: (base: BaseMap) => void;
  screenshotUrl: string;
  screenshotName: string;
  onSelectScreenshot: (url: string, name: string, blob?: Blob) => void;
  uploadedBlob: Blob | null;
  transform: TransformData | null;
  onChangeTransform: (t: TransformData | null) => void;
  playerTag: string;
  onChangeTag: (tag: string) => void;
  onRunWarRoom: () => void;
  onPlanVillage: () => void;
}

export function HomeView({
  presets,
  screenshots,
  activeBase,
  onChangeBase,
  screenshotUrl,
  screenshotName,
  onSelectScreenshot,
  uploadedBlob,
  transform,
  onChangeTransform,
  playerTag,
  onChangeTag,
  onRunWarRoom,
  onPlanVillage,
}: HomeViewProps) {
  const [corners, setCorners] = useState<Partial<Record<CornerName, [number, number]>>>({});
  const [imgSize, setImgSize] = useState<{ width: number; height: number }>({
    width: 1920,
    height: 1920,
  });
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [addType, setAddType] = useState<string>("cannon");
  const [addMode, setAddMode] = useState(false);
  const [detecting, setDetecting] = useState(false);
  const [saving, setSaving] = useState(false);
  const [statusMsg, setStatusMsg] = useState<string>("");

  const nextCorner = CORNER_ORDER.find((c) => !corners[c]);
  const allCornersSet = CORNER_ORDER.every((c) => Boolean(corners[c]));

  const handleSetCorner = (name: CornerName, pt: [number, number]) => {
    const updated = { ...corners, [name]: pt };
    setCorners(updated);
    if (CORNER_ORDER.every((c) => Boolean(updated[c]))) {
      const full = {
        top: updated.top!,
        right: updated.right!,
        bottom: updated.bottom!,
        left: updated.left!,
      };
      onChangeTransform(buildTransformFromCorners(full, imgSize));
      setStatusMsg("4 corners set. Click 'Detect Buildings' or edit manually.");
    }
  };

  const handleResetCorners = () => {
    setCorners({});
    onChangeTransform(null);
    setSelectedId(null);
    setStatusMsg("Click the 4 diamond corners in order: Top, Right, Bottom, Left.");
  };

  const handleUploadFile = (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    if (!file) return;
    const url = URL.createObjectURL(file);
    onSelectScreenshot(url, file.name, file);
    setCorners({});
    onChangeTransform(null);
    setSelectedId(null);
    setStatusMsg(`Loaded ${file.name}. Click the 4 corners (Top, Right, Bottom, Left).`);
  };

  const handleDetectBuildings = async () => {
    if (!allCornersSet) return;
    const fullCorners = {
      top: corners.top!,
      right: corners.right!,
      bottom: corners.bottom!,
      left: corners.left!,
    };
    setDetecting(true);
    setStatusMsg("Detecting buildings with Scout vision model…");

    try {
      let blob = uploadedBlob;
      if (!blob) {
        const imgResp = await fetch(screenshotUrl);
        blob = await imgResp.blob();
      }
      const res = await scoutScreenshot(blob, screenshotName, fullCorners);
      if (res.base && res.transform) {
        onChangeBase(res.base);
        onChangeTransform(res.transform);
        const uncCount = res.uncertain_ids?.length ?? 0;
        setStatusMsg(
          `Detected ${res.base.buildings.length} buildings via ${res.source ?? "vision-model"}` +
            (uncCount > 0 ? ` (${uncCount} uncertain in orange).` : "."),
        );
      }
    } catch {
      // Offline fallback: apply sample buildings with local perspective transform
      const fallbackTransform = buildTransformFromCorners(fullCorners, imgSize);
      onChangeBase({ ...SAMPLE_BASE, name: `Scouted ${screenshotName}` });
      onChangeTransform(fallbackTransform);
      setStatusMsg("Backend unreachable — loaded sample detections on your 4-corner transform.");
    } finally {
      setDetecting(false);
    }
  };

  const handleMoveBuilding = (id: string, x: number, y: number) => {
    onChangeBase({
      ...activeBase,
      buildings: activeBase.buildings.map((b) => (b.id === id ? { ...b, x, y } : b)),
    });
  };

  const handleDeleteBuilding = (id: string) => {
    onChangeBase({
      ...activeBase,
      buildings: activeBase.buildings.filter((b) => b.id !== id),
    });
    if (selectedId === id) setSelectedId(null);
  };

  const handleAddBuildingAt = (x: number, y: number) => {
    const sz = BUILDING_SIZES[addType] ?? 3;
    const clampedX = Math.max(0, Math.min(44 - sz, x));
    const clampedY = Math.max(0, Math.min(44 - sz, y));
    const existingIds = new Set(activeBase.buildings.map((b) => b.id));
    let n = 1;
    let newId = `${addType}_${n}`;
    while (existingIds.has(newId)) {
      n += 1;
      newId = `${addType}_${n}`;
    }
    const created: BaseBuilding = {
      id: newId,
      type: addType,
      x: clampedX,
      y: clampedY,
      size: sz,
      confidence: 1.0,
    };
    onChangeBase({
      ...activeBase,
      buildings: [...activeBase.buildings, created],
    });
    setSelectedId(newId);
    setAddMode(false);
    setStatusMsg(`Added ${newId} at (${clampedX}, ${clampedY}).`);
  };

  const handleConfirmBase = async () => {
    setSaving(true);
    try {
      const res = await saveConfirmedBase(activeBase, "real_base_1.json");
      setStatusMsg(`Confirmed & saved to ${res.saved}. Ready for War Room.`);
    } catch {
      setStatusMsg("Confirmed base in session (start backend to persist data/demo/real_base_1.json).");
    } finally {
      setSaving(false);
    }
  };

  return (
    <div className="home-layout">
      <section className="panel parchment-card home-controls">
        <div className="eyebrow">Real Screenshot Scouting</div>
        <h1>Prepare Your War Strategy</h1>

        <div className="form-group">
          <label htmlFor="screenshot-upload">1. Upload Screenshot or Quick-Pick</label>
          <input
            id="screenshot-upload"
            type="file"
            accept="image/*"
            className="parchment-input"
            onChange={handleUploadFile}
          />
          {screenshots.length > 0 && (
            <div className="quick-pick-row">
              {screenshots.map((sc) => (
                <button
                  key={sc.id}
                  type="button"
                  className={`btn btn-sm ${screenshotName === sc.id ? "btn-gold" : "btn-wood"}`}
                  onClick={() => {
                    onSelectScreenshot(sc.url, sc.id);
                    setCorners({});
                    onChangeTransform(null);
                    setSelectedId(null);
                    setStatusMsg(`Selected ${sc.id}. Click the 4 diamond corners.`);
                  }}
                >
                  {sc.label}
                </button>
              ))}
            </div>
          )}
        </div>

        <div className="form-group">
          <label>2. Click the 4 Diamond Corners</label>
          <div className="corner-status-row">
            {CORNER_ORDER.map((c, idx) => (
              <span key={c} className={`pill ${corners[c] ? "pill-ok" : ""}`}>
                {idx + 1}. {c} {corners[c] ? "✓" : ""}
              </span>
            ))}
          </div>
          <div className="cta-row">
            <button
              type="button"
              className="btn btn-gold btn-sm"
              disabled={!allCornersSet || detecting}
              onClick={handleDetectBuildings}
            >
              {detecting ? "Detecting…" : "Detect Buildings"}
            </button>
            <button type="button" className="btn btn-wood btn-sm" onClick={handleResetCorners}>
              Reset Corners
            </button>
          </div>
        </div>

        <div className="form-group">
          <label htmlFor="add-bldg-select">3. Adjust Buildings (Drag / Add / Delete)</label>
          <div className="editor-row">
            <select
              id="add-bldg-select"
              className="parchment-input"
              value={addType}
              onChange={(e) => setAddType(e.target.value)}
            >
              {BUILDING_TYPES.map((t) => (
                <option key={t} value={t}>
                  {t}
                </option>
              ))}
            </select>
            <button
              type="button"
              className={`btn btn-sm ${addMode ? "btn-gold" : "btn-wood"}`}
              disabled={!transform?.matrix}
              onClick={() => setAddMode((v) => !v)}
            >
              {addMode ? "Click Map…" : "Add on Map"}
            </button>
            <button
              type="button"
              className="btn btn-wood btn-sm"
              onClick={() => handleAddBuildingAt(20, 20)}
            >
              + Center
            </button>
            <button
              type="button"
              className="btn btn-wood btn-sm"
              disabled={!selectedId}
              onClick={() => selectedId && handleDeleteBuilding(selectedId)}
            >
              Delete
            </button>
          </div>
        </div>

        <div className="form-group">
          <label htmlFor="preset-select">Or Load Saved Base JSON</label>
          <select
            id="preset-select"
            className="parchment-input"
            value=""
            onChange={(e) => {
              const found = presets.find((p) => p.id === e.target.value);
              if (found) {
                onChangeBase(found.base);
                setStatusMsg(`Loaded ${found.source}.`);
              }
            }}
          >
            <option value="">Choose a base JSON preset…</option>
            {presets.map((p) => (
              <option key={p.id} value={p.id}>
                {p.label} ({p.source})
              </option>
            ))}
          </select>
        </div>

        <div className="form-group">
          <label htmlFor="player-tag">Commander Tag</label>
          <input
            id="player-tag"
            type="text"
            className="parchment-input"
            value={playerTag}
            onChange={(e) => onChangeTag(e.target.value)}
            placeholder="#DEMO0001"
          />
        </div>

        {statusMsg && <div className="parchment-inset">{statusMsg}</div>}

        <div className="stat-strip">
          <div className="stat-chip">
            <span>Buildings</span>
            <strong>{activeBase.buildings.length}</strong>
          </div>
          <div className="stat-chip">
            <span>Uncertain</span>
            <strong>
              {activeBase.buildings.filter((b) => b.uncertain || (b.confidence ?? 1) < 0.8).length}
            </strong>
          </div>
          <div className="stat-chip">
            <span>Camp Cap</span>
            <strong>{activeBase.camp_capacity ?? 80}</strong>
          </div>
        </div>

        <div className="cta-row">
          <button type="button" className="btn btn-gold" disabled={saving} onClick={handleConfirmBase}>
            {saving ? "Saving…" : "Confirm base"}
          </button>
          <button type="button" className="btn btn-gold" onClick={onRunWarRoom}>
            Run War Room
          </button>
          <button type="button" className="btn btn-wood" onClick={onPlanVillage}>
            Plan my village
          </button>
        </div>
      </section>

      <section className="panel wood-frame home-preview">
        <header className="panel-header">
          <div className="panel-title-wrap">
            <h2>{screenshotName}</h2>
            <span className="pill">
              {nextCorner
                ? `Click ${nextCorner.toUpperCase()} corner`
                : addMode
                  ? `Click map to place ${addType}`
                  : "Drag boxes to adjust"}
            </span>
          </div>
        </header>

        <ScreenshotScoutCanvas
          imageUrl={screenshotUrl}
          corners={corners}
          onSetCorner={handleSetCorner}
          onImageLoaded={setImgSize}
          transform={transform}
          buildings={activeBase.buildings}
          selectedId={selectedId}
          onSelectBuilding={setSelectedId}
          onMoveBuilding={handleMoveBuilding}
          addMode={addMode}
          onAddAtGrid={handleAddBuildingAt}
        />

        <div className="legend-row">
          <span className="legend-item">
            <i className="swatch swatch-ok" /> Confident Building
          </span>
          <span className="legend-item">
            <i className="swatch swatch-trap" /> Uncertain (&lt;80% or Over Limit)
          </span>
          <span className="legend-item">
            <i className="swatch swatch-arrow" /> Diamond Corner
          </span>
        </div>
      </section>
    </div>
  );
}
