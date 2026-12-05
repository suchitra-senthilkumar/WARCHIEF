"""FastAPI server for War Chief (see docs/CONTRACTS.md section 5)."""
from __future__ import annotations

import asyncio
import base64
import json
import sys
import time
import uuid
from email.parser import BytesParser
from email.policy import default as email_default_policy
from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel
from sse_starlette.sse import EventSourceResponse

BACKEND_DIR = Path(__file__).resolve().parents[1]
REPO_ROOT = BACKEND_DIR.parent
DEMO_DIR = REPO_ROOT / "data" / "demo"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from agents.schemas import Event  # noqa: E402
from graphs.battle_graph import run_battle  # noqa: E402
from graphs.village_graph import run_village  # noqa: E402
from services.vision import ascout_base_from_image, auto_detect_diamond_corners  # noqa: E402

app = FastAPI(
    title="War Chief API",
    telemetry={"tracing": False, "metrics": False, "logs": False, "operation_spans": False},
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
)

RUNS: dict[str, dict[str, Any]] = {}
LATEST_APPROVED_PLAN: dict[str, Any] | None = None


class BattleRunRequest(BaseModel):
    base: dict[str, Any] | None = None
    player_tag: str = "#DEMO0001"


class VillageRunRequest(BaseModel):
    player_tag: str = "#DEMO0001"
    village_state: dict[str, Any]
    approved_plan: dict[str, Any] | None = None


class SaveBaseRequest(BaseModel):
    filename: str = "real_base_1.json"
    base: dict[str, Any]


def _load_example_base() -> dict[str, Any]:
    return json.loads((BACKEND_DIR / "examples" / "base.json").read_text(encoding="utf-8"))


def _new_run(kind: str) -> tuple[str, dict[str, Any]]:
    run_id = uuid.uuid4().hex[:12]
    record: dict[str, Any] = {
        "run_id": run_id,
        "kind": kind,
        "status": "running",
        "queue": asyncio.Queue(),
        "events": [],
        "result": None,
        "error": None,
        "task": None,
        "started_at": time.monotonic(),
    }
    RUNS[run_id] = record
    return run_id, record


def _load_default_battle_base() -> dict[str, Any]:
    real_base = DEMO_DIR / "real_base_1.json"
    if real_base.exists():
        return json.loads(real_base.read_text(encoding="utf-8"))
    return _load_example_base()


async def _run_battle_task(record: dict[str, Any], req: BattleRunRequest) -> None:
    queue: asyncio.Queue = record["queue"]
    try:
        base_map = req.base if req.base is not None else _load_default_battle_base()
        final_state = await run_battle(
            base=base_map,
            player_tag=req.player_tag or "#DEMO0001",
            event_queue=queue,
        )
        best = final_state.get("best") or {}
        summaries = final_state.get("summaries", [])
        replays = [s["replay"] for s in summaries if isinstance(s, dict) and "replay" in s]
        best_replay = (best.get("summary") or {}).get("replay") or (replays[0] if replays else None)
        global LATEST_APPROVED_PLAN
        verdict = final_state.get("verdict") or {}
        if verdict.get("verdict") == "approve" and best.get("plan"):
            LATEST_APPROVED_PLAN = best["plan"]

        record["events"] = [
            ev.model_dump() if isinstance(ev, Event) else ev
            for ev in final_state.get("events", [])
        ]
        record["result"] = {
            "plans": final_state.get("plans", []),
            "summaries": summaries,
            "replays": replays,
            "replay": best_replay,
            "final_plan": best.get("plan"),
            "best": best,
            "verdict": verdict,
            "briefing": final_state.get("briefing"),
            "critiques": final_state.get("critiques", []),
            "critic_findings": final_state.get("critic_findings"),
            "round": final_state.get("round", 0),
        }
        record["status"] = "done"
    except Exception as exc:  # noqa: BLE001
        record["status"] = "error"
        record["error"] = str(exc)
        elapsed = round(max(0.0, time.monotonic() - record["started_at"]), 2)
        await queue.put(
            Event(
                t=elapsed,
                agent="system",
                kind="final",
                text=f"Run ended with error: {exc}",
                data={"error": str(exc)},
            )
        )
    finally:
        await queue.put(None)


async def _run_village_task(record: dict[str, Any], req: VillageRunRequest) -> None:
    queue: asyncio.Queue = record["queue"]
    try:
        effective_plan = req.approved_plan if req.approved_plan is not None else LATEST_APPROVED_PLAN
        final_state = await run_village(
            village_state=req.village_state,
            player_tag=req.player_tag or "#DEMO0001",
            approved_plan=effective_plan,
            event_queue=queue,
        )
        record["events"] = [
            ev.model_dump() if isinstance(ev, Event) else ev
            for ev in final_state.get("events", [])
        ]
        record["result"] = {
            "schedule": final_state.get("schedule"),
            "priorities": final_state.get("priorities", []),
            "blocked_upgrades": final_state.get("blocked_upgrades", []),
            "verdict": final_state.get("verdict"),
        }
        record["status"] = "done"
    except Exception as exc:  # noqa: BLE001
        record["status"] = "error"
        record["error"] = str(exc)
        elapsed = round(max(0.0, time.monotonic() - record["started_at"]), 2)
        await queue.put(
            Event(
                t=elapsed,
                agent="system",
                kind="final",
                text=f"Run ended with error: {exc}",
                data={"error": str(exc)},
            )
        )
    finally:
        await queue.put(None)


def _parse_scout_multipart(content_type: str, body: bytes) -> tuple[bytes | None, str, Any | None]:
    """Parse multipart/form-data without external python-multipart dependency."""
    raw = (
        f"Content-Type: {content_type}\r\nMIME-Version: 1.0\r\n\r\n".encode("latin-1")
        + body
    )
    msg = BytesParser(policy=email_default_policy).parsebytes(raw)
    image_bytes: bytes | None = None
    mime_type = "image/png"
    corners: Any | None = None

    if msg.is_multipart():
        for part in msg.iter_parts():
            name = part.get_param("name", header="content-disposition")
            filename = part.get_filename()
            payload = part.get_payload(decode=True) or b""
            if name in ("screenshot", "file", "image") or filename:
                image_bytes = payload
                mime_type = part.get_content_type() or "image/png"
            elif name == "corners" and payload:
                corners = json.loads(payload.decode("utf-8"))
    return image_bytes, mime_type, corners


@app.post("/api/scout")
async def scout_endpoint(request: Request) -> dict[str, Any]:
    """Accept a multipart screenshot (+ optional 4 corners) and return base map + transform."""
    body = await request.body()
    content_type = request.headers.get("content-type", "")
    image_bytes: bytes | None = None
    mime_type = "image/png"
    corners: Any | None = None

    if "multipart/form-data" in content_type:
        image_bytes, mime_type, corners = _parse_scout_multipart(content_type, body)
    elif "application/json" in content_type and body:
        payload = json.loads(body.decode("utf-8"))
        corners = payload.get("corners")
        b64 = payload.get("image_base64")
        if b64:
            image_bytes = base64.b64decode(b64)
        mime_type = payload.get("mime_type", "image/png")

    if image_bytes:
        resolved_corners = corners
        auto_detected = False
        if resolved_corners is None:
            resolved_corners = auto_detect_diamond_corners(image_bytes)
            auto_detected = resolved_corners is not None
        if resolved_corners is None:
            import io
            from PIL import Image, UnidentifiedImageError

            try:
                with Image.open(io.BytesIO(image_bytes)) as img:
                    img_w, img_h = img.size
            except (UnidentifiedImageError, OSError):
                img_w = 0
                img_h = 0
            if img_w > 0 and img_h > 0:
                return {
                    "needs_corners": True,
                    "image_size": {"width": img_w, "height": img_h},
                    "message": "Could not auto-detect base diamond corners; please click Top, Right, Bottom, Left.",
                }
        else:
            try:
                payload = await ascout_base_from_image(image_bytes, resolved_corners, mime_type=mime_type)
                payload["auto_corners"] = auto_detected
                return payload
            except ValueError as exc:
                raise HTTPException(status_code=400, detail=str(exc)) from exc

    base = _load_example_base()
    return {
        "base": base,
        "confidence": 0.95,
        "transform": {"grid": 44, "scale": 1.0, "offset_x": 0.0, "offset_y": 0.0},
    }


@app.post("/api/bases/save")
async def save_base_endpoint(req: SaveBaseRequest) -> dict[str, Any]:
    """Save a confirmed base JSON into data/demo/<filename>."""
    safe_name = Path(req.filename).name or "real_base_1.json"
    if not safe_name.endswith(".json"):
        safe_name = f"{safe_name}.json"
    DEMO_DIR.mkdir(parents=True, exist_ok=True)
    target = DEMO_DIR / safe_name
    target.write_text(json.dumps(req.base, indent=2), encoding="utf-8")
    return {"saved": f"data/demo/{safe_name}", "base": req.base}


@app.post("/api/battle/run")
async def battle_run_endpoint(req: BattleRunRequest) -> dict[str, str]:
    """Start an asynchronous battle-planning run and return its run_id."""
    run_id, record = _new_run("battle")
    record["task"] = asyncio.create_task(_run_battle_task(record, req))
    return {"run_id": run_id}


@app.post("/api/village/run")
async def village_run_endpoint(req: VillageRunRequest) -> dict[str, str]:
    """Start an asynchronous village-planning run and return its run_id."""
    run_id, record = _new_run("village")
    record["task"] = asyncio.create_task(_run_village_task(record, req))
    return {"run_id": run_id}


@app.get("/api/runs/{run_id}/events")
async def run_events_endpoint(run_id: str) -> EventSourceResponse:
    """Stream schemas.Event JSON messages over SSE, ending with kind 'final'."""
    record = RUNS.get(run_id)
    if record is None:
        raise HTTPException(status_code=404, detail=f"Unknown run_id: {run_id}")

    queue: asyncio.Queue = record["queue"]

    async def event_generator():
        while True:
            item = await queue.get()
            if item is None:
                break
            ev = item if isinstance(item, Event) else Event.model_validate(item)
            yield {"data": ev.model_dump_json()}
            if ev.kind == "final":
                break

    return EventSourceResponse(event_generator())


@app.get("/api/runs/{run_id}")
async def run_status_endpoint(run_id: str) -> dict[str, Any]:
    """Return the current status and final result for a run."""
    record = RUNS.get(run_id)
    if record is None:
        raise HTTPException(status_code=404, detail=f"Unknown run_id: {run_id}")
    return {"status": record["status"], "result": record["result"]}