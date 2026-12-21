"""FastAPI backend for the Local Wedding & Family Media Organizer."""

from __future__ import annotations

import json
import os
import shutil
import string
import subprocess
import sys
import threading
from pathlib import Path
from typing import Any, Optional

from fastapi import FastAPI, HTTPException, Query
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from organizer.agents.curator_agent import answer_curator_query
from organizer.agents.media_agent import hamming_distance_hex
from organizer.config import OrganizerConfig, RELATIONSHIP_ROLES, WEDDING_EVENTS
from organizer.db import Database
from organizer.models import (
    AlbumCreateRequest,
    AlbumItemsRequest,
    CuratorQueryRequest,
    DeleteMediaRequest,
    ExportRequest,
    GroupTagsRequest,
    PeopleMergeRequest,
    PersonUpdateRequest,
    ReindexRequest,
    ScanRequest,
    TagPersonRequest,
)
from organizer.pipeline import run_organization_pipeline
from organizer.services.exporter import execute_export


STATIC_DIR = Path(__file__).parent / "static"


def create_app(config: Optional[OrganizerConfig] = None) -> FastAPI:
    cfg = config or OrganizerConfig()
    db = Database(cfg.db_path)

    app = FastAPI(title="FrameKeep — Local AI Photo & Video Organizer", version="0.1.0")
    app.state.config = cfg
    app.state.db = db

    _AGENT_ORDER = ["MediaAgent", "FaceAgent", "QualityAgent", "VisionAgent", "CuratorAgent"]

    def _fresh_agent_states(active_agents: Optional[list[str]] = None) -> dict[str, str]:
        active = set(active_agents or _AGENT_ORDER)
        return {name: ("pending" if name in active else "skipped") for name in _AGENT_ORDER}

    scan_state: dict[str, Any] = {
        "running": False,
        "stopped": False,
        "can_resume": False,
        "stage": "Idle",
        "current": 0,
        "total": 0,
        "message": "Ready to scan a local folder.",
        "logs": [],
        "error": None,
        "agents": _fresh_agent_states(),
    }
    scan_lock = threading.Lock()
    scan_stop_event = threading.Event()
    last_job: dict[str, Any] = {"type": None, "payload": None}

    watch_state: dict[str, Any] = {
        "watching": False,
        "folder": None,
        "last_event": None,
    }
    watch_stop_event = threading.Event()

    if STATIC_DIR.exists():
        app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")

    @app.get("/")
    def index() -> FileResponse:
        return FileResponse(STATIC_DIR / "index.html")

    @app.get("/api/settings")
    def get_settings() -> dict[str, Any]:
        return cfg.public_settings()

    @app.post("/api/settings")
    def update_settings(payload: dict[str, Any]) -> dict[str, Any]:
        cfg.save_settings(payload)
        return {"saved": True, "settings": cfg.public_settings()}

    @app.get("/api/config/meta")
    def get_meta() -> dict[str, Any]:
        dynamic_events = [e["name"] for e in db.get_stats().get("events", [])]
        return {
            "events": dynamic_events or WEDDING_EVENTS,
            "relationships": RELATIONSHIP_ROLES,
            "ollama_url": cfg.ollama_url,
            "ollama_vision_model": cfg.ollama_vision_model,
        }

    @app.post("/api/fs/pick-native")
    def pick_native_folder(initial_dir: Optional[str] = Query(default=None)) -> dict[str, Any]:
        """Open the native Windows/Linux OS folder selection dialog."""
        safe_init = initial_dir if initial_dir and Path(initial_dir).exists() else ""
        script = (
            "import sys, tkinter as tk; "
            "from tkinter import filedialog; "
            "r = tk.Tk(); r.withdraw(); r.attributes('-topmost', True); r.update(); "
            "d = filedialog.askdirectory(parent=r, title='Select Media Folder', initialdir=sys.argv[1] or None); "
            "r.destroy(); print(d or '')"
        )
        try:
            proc = subprocess.run(
                [sys.executable, "-c", script, safe_init],
                capture_output=True,
                text=True,
                timeout=120,
            )
            if proc.returncode != 0:
                return {"supported": False, "path": ""}
            selected = proc.stdout.strip()
            return {"supported": True, "path": selected}
        except Exception:
            return {"supported": False, "path": ""}

    @app.get("/api/fs/list")
    def list_folders(path: Optional[str] = Query(default=None)) -> dict[str, Any]:
        """Browse local drives and subdirectories for folder selection."""
        if not path or not path.strip():
            if os.name == "nt":
                drives = [f"{d}:\\" for d in string.ascii_uppercase if Path(f"{d}:\\").exists()]
                return {"current": "", "parent": None, "folders": drives}
            return {"current": "/", "parent": None, "folders": [str(p) for p in Path("/").iterdir() if p.is_dir()]}

        target = Path(path)
        if not target.exists() or not target.is_dir():
            raise HTTPException(status_code=400, detail=f"Directory not found: {path}")

        folders: list[str] = []
        try:
            for entry in sorted(target.iterdir(), key=lambda p: p.name.lower()):
                if entry.is_dir() and not entry.name.startswith("$"):
                    folders.append(str(entry))
        except PermissionError:
            pass

        parent = str(target.parent) if target.parent != target else ""
        return {"current": str(target), "parent": parent, "folders": folders[:200]}

    @app.get("/api/stats")
    def get_stats() -> dict[str, Any]:
        return db.get_stats()

    @app.post("/api/reindex")
    def reindex_all(req: Optional[ReindexRequest] = None) -> dict[str, Any]:
        """Reindex all currently indexed media using selected agents (default: Face, Quality, Vision, Curator)."""
        items = db.query_media(limit=50000)
        if not items:
            raise HTTPException(status_code=400, detail="No indexed media found. Scan a folder first.")

        default_reindex = ["FaceAgent", "QualityAgent", "VisionAgent", "CuratorAgent"]
        chosen = [a for a in (req.agents if req and req.agents else default_reindex) if a in default_reindex]
        if not chosen:
            raise HTTPException(status_code=400, detail="Select at least one agent to reindex.")

        scan_stop_event.clear()
        last_job["type"] = "reindex"
        last_job["payload"] = {"agents": chosen}

        with scan_lock:
            if scan_state["running"]:
                raise HTTPException(status_code=409, detail="A scan or reindex is already running.")
            scan_state.update({
                "running": True,
                "stopped": False,
                "can_resume": False,
                "stage": "Reindexing",
                "current": 0,
                "total": len(items),
                "message": f"Reindexing {len(items)} items ({', '.join(chosen)})...",
                "logs": [],
                "error": None,
                "open_faces_when_done": "FaceAgent" in chosen,
                "agents": _fresh_agent_states(chosen),
            })

        def _progress(stage: str, current: int, total: int, message: str) -> None:
            with scan_lock:
                scan_state["stage"] = stage
                scan_state["current"] = current
                scan_state["total"] = total
                scan_state["message"] = message
                scan_state["logs"] = (scan_state["logs"] + [f"[{stage}] {message}"])[-40:]
                if stage in _AGENT_ORDER:
                    if total > 0 and current >= total:
                        scan_state["agents"][stage] = "done"
                    elif scan_state["agents"].get(stage) != "skipped":
                        scan_state["agents"][stage] = "running"

        def _worker() -> None:
            try:
                from organizer.agents import (
                    AgentContext,
                    AgentOrchestrator,
                    CuratorAgent,
                    FaceAgent,
                    QualityAgent,
                    VisionAgent,
                )
                first_parent = str(Path(items[0].file_path).parent)
                ctx = AgentContext(
                    config=cfg,
                    db=db,
                    source_folder=first_parent,
                    use_vlm=cfg.use_vlm,
                    stop_event=scan_stop_event,
                    progress_cb=_progress,
                )
                ctx.media_items = items
                registry = [
                    ("FaceAgent", FaceAgent),
                    ("QualityAgent", QualityAgent),
                    ("VisionAgent", VisionAgent),
                    ("CuratorAgent", CuratorAgent),
                ]
                AgentOrchestrator([cls() for name, cls in registry if name in chosen]).execute(ctx)
                # Refresh FTS5 for all items
                with db.connect() as conn:
                    db._refresh_fts_for_media_ids(conn, [it.id for it in items if it.id is not None])
                was_stopped = scan_stop_event.is_set()
                with scan_lock:
                    scan_state["running"] = False
                    scan_state["stopped"] = was_stopped
                    scan_state["can_resume"] = was_stopped
                    scan_state["stage"] = "Stopped" if was_stopped else "Complete"
                    scan_state["message"] = (
                        "Reindex stopped — click Resume to continue from saved progress."
                        if was_stopped
                        else "Reindex complete! Assign names to extracted faces."
                    )
                    if not was_stopped:
                        for name in _AGENT_ORDER:
                            if scan_state["agents"].get(name) != "skipped":
                                scan_state["agents"][name] = "done"
            except Exception as exc:
                with scan_lock:
                    scan_state["running"] = False
                    scan_state["stage"] = "Error"
                    scan_state["error"] = str(exc)
                    scan_state["message"] = f"Reindex error: {exc}"

        threading.Thread(target=_worker, daemon=True).start()
        return {"started": True, "total": len(items)}

    @app.post("/api/rescore")
    def rescore_library() -> dict[str, Any]:
        """Re-run QualityAgent (sharpness, social, duplicates) and CuratorAgent on already-indexed items."""
        from organizer.agents import AgentContext, CuratorAgent, QualityAgent
        items = db.query_media(limit=50000)
        if not items:
            return {"rescored": 0, "stats": db.get_stats()}
        ctx = AgentContext(config=cfg, db=db, source_folder="")
        ctx.media_items = items
        QualityAgent().run(ctx)
        CuratorAgent().run(ctx)
        return {"rescored": len(items), "stats": db.get_stats()}

    @app.post("/api/reset")
    def reset_all(keep_faces: bool = Query(default=False)) -> dict[str, Any]:
        """Reset the database index without touching original media files. Optionally keep face & name details."""
        with scan_lock:
            if scan_state["running"]:
                raise HTTPException(status_code=409, detail="Cannot reset while a scan is running.")
            scan_state.update({
                "running": False,
                "stage": "Idle",
                "current": 0,
                "total": 0,
                "message": "Index reset (faces & names kept)." if keep_faces else "Index reset. Original files were not touched.",
                "logs": [],
                "error": None,
                "open_faces_when_done": False,
            })

        cleared = db.reset_index(keep_faces=keep_faces)
        thumbs_removed = 0
        if not keep_faces and cfg.thumbs_dir.exists():
            for thumb in cfg.thumbs_dir.glob("*.jpg"):
                try:
                    thumb.unlink()
                    thumbs_removed += 1
                except Exception:
                    pass
        return {"reset": True, "keep_faces": keep_faces, **cleared, "thumbs_cleared": thumbs_removed}

    @app.post("/api/media/{media_id}/group-tags")
    def set_group_tags(media_id: int, req: GroupTagsRequest) -> dict[str, Any]:
        ok = db.set_media_group_tags(media_id, req.tags)
        if not ok:
            raise HTTPException(status_code=404, detail="Media item not found")
        return {"updated": True, "tags": req.tags}

    @app.get("/api/scan/status")
    def get_scan_status() -> dict[str, Any]:
        with scan_lock:
            return dict(scan_state)

    @app.post("/api/scan/stop")
    def stop_scan() -> dict[str, Any]:
        """Request graceful stop of the running scan/reindex (all saved progress is preserved)."""
        with scan_lock:
            if not scan_state["running"]:
                return {"stopping": False, "message": "No scan or reindex is running."}
            scan_stop_event.set()
            scan_state["message"] = "Stopping agents safely (saving progress)..."
        return {"stopping": True}

    @app.post("/api/scan/resume")
    def resume_scan() -> dict[str, Any]:
        """Resume the last stopped scan or reindex (skips unchanged files & already-extracted faces)."""
        if last_job["type"] == "scan" and last_job["payload"]:
            return start_scan(ScanRequest(**last_job["payload"]))
        if last_job["type"] == "reindex" and last_job["payload"]:
            return reindex_all(ReindexRequest(**last_job["payload"]))
        raise HTTPException(status_code=400, detail="No stopped scan/reindex to resume.")

    @app.post("/api/scan")
    def start_scan(req: ScanRequest) -> dict[str, Any]:
        folder = Path(req.folder_path)
        if not folder.exists() or not folder.is_dir():
            raise HTTPException(status_code=400, detail=f"Folder not found: {req.folder_path}")

        if not req.include_photos and not req.include_videos:
            raise HTTPException(status_code=400, detail="Select at least Photos or Videos to scan.")
        chosen_scan = [a for a in (req.agents if req.agents else _AGENT_ORDER) if a in _AGENT_ORDER]
        if not chosen_scan:
            raise HTTPException(status_code=400, detail="Select at least one agent to run.")

        scan_stop_event.clear()
        last_job["type"] = "scan"
        last_job["payload"] = req.model_dump()

        with scan_lock:
            if scan_state["running"]:
                raise HTTPException(status_code=409, detail="A scan is already running.")
            scan_state.update({
                "running": True,
                "stopped": False,
                "can_resume": False,
                "stage": "Starting",
                "current": 0,
                "total": 1,
                "message": f"Starting AI agents ({', '.join(chosen_scan)}) on {req.folder_path}...",
                "logs": [],
                "error": None,
                "open_faces_when_done": False,
                "agents": _fresh_agent_states(chosen_scan),
            })

        def _progress(stage: str, current: int, total: int, message: str) -> None:
            with scan_lock:
                scan_state["stage"] = stage
                scan_state["current"] = current
                scan_state["total"] = total
                scan_state["message"] = message
                scan_state["logs"] = (scan_state["logs"] + [f"[{stage}] {message}"])[-40:]
                if stage in _AGENT_ORDER:
                    if total > 0 and current >= total:
                        scan_state["agents"][stage] = "done"
                    else:
                        scan_state["agents"][stage] = "running"

        def _worker() -> None:
            try:
                run_organization_pipeline(
                    req.folder_path,
                    config=cfg,
                    recursive=req.recursive,
                    include_photos=req.include_photos,
                    include_videos=req.include_videos,
                    use_vlm=req.use_vlm,
                    selected_agents=chosen_scan,
                    stop_event=scan_stop_event,
                    progress_cb=_progress,
                )
                was_stopped = scan_stop_event.is_set()
                with scan_lock:
                    scan_state["running"] = False
                    scan_state["stopped"] = was_stopped
                    scan_state["can_resume"] = was_stopped
                    scan_state["stage"] = "Stopped" if was_stopped else "Complete"
                    scan_state["message"] = (
                        "Scan stopped — click Resume to continue where you left off."
                        if was_stopped
                        else "AI organization complete!"
                    )
                    if not was_stopped:
                        for name in _AGENT_ORDER:
                            if scan_state["agents"].get(name) != "skipped":
                                scan_state["agents"][name] = "done"
            except Exception as exc:
                with scan_lock:
                    scan_state["running"] = False
                    scan_state["stage"] = "Error"
                    scan_state["error"] = str(exc)
                    scan_state["message"] = f"Error: {exc}"

        threading.Thread(target=_worker, daemon=True).start()
        return {"started": True, "folder": req.folder_path}

    @app.get("/api/media")
    def list_media(
        event: Optional[str] = Query(default=None),
        person_id: Optional[int] = Query(default=None),
        relationship: Optional[str] = Query(default=None),
        media_type: Optional[str] = Query(default=None),
        date: Optional[str] = Query(default=None),
        location: Optional[str] = Query(default=None),
        orientation: Optional[str] = Query(default=None),
        camera: Optional[str] = Query(default=None),
        album_id: Optional[int] = Query(default=None),
        only_best: bool = Query(default=False),
        only_social: bool = Query(default=False),
        only_duplicates: bool = Query(default=False),
        only_blurry: bool = Query(default=False),
        only_needs_review: bool = Query(default=False),
        search: Optional[str] = Query(default=None),
        sort_by: str = Query(default="taken_at"),
        limit: int = Query(default=300, le=2000),
        offset: int = Query(default=0, ge=0),
    ) -> dict[str, Any]:
        items = db.query_media(
            event=event,
            person_id=person_id,
            relationship=relationship,
            media_type=media_type,
            date=date,
            location=location,
            orientation=orientation,
            camera=camera,
            album_id=album_id,
            only_best=only_best,
            only_social=only_social,
            only_duplicates=only_duplicates,
            only_blurry=only_blurry,
            only_needs_review=only_needs_review,
            search=search,
            sort_by=sort_by,
            limit=limit,
            offset=offset,
        )
        return {"count": len(items), "items": [it.model_dump() for it in items]}

    @app.get("/api/media/{media_id}/file")
    def serve_media_file(media_id: int) -> FileResponse:
        item = db.get_media_by_id(media_id)
        if not item or not Path(item.file_path).exists():
            raise HTTPException(status_code=404, detail="Media file not found")
        return FileResponse(item.file_path)

    @app.get("/api/thumbs/{filename}")
    def serve_thumb(filename: str) -> FileResponse:
        safe_name = Path(filename).name
        target = cfg.thumbs_dir / safe_name
        if not target.exists():
            raise HTTPException(status_code=404, detail="Thumbnail not found")
        return FileResponse(target)

    @app.get("/api/faces/overview")
    def faces_overview(limit: int = Query(default=100, le=500)) -> dict[str, Any]:
        """Return UNIQUE people clusters and deduplicated unlabeled face representatives."""
        import numpy as np

        people = [p.model_dump() for p in db.list_people()]
        # Deduplicate unlabeled faces (person_id IS NULL) into unique representatives by cosine similarity
        unique_unlabeled: list[dict[str, Any]] = []
        with db.connect() as conn:
            rows = conn.execute(
                """
                SELECT f.id, f.media_id, f.person_id, f.thumb_path, f.bbox, f.embedding,
                       m.file_name, m.thumb_path AS media_thumb
                FROM faces f
                JOIN media m ON m.id = f.media_id
                WHERE f.person_id IS NULL
                ORDER BY f.id DESC
                LIMIT 1000
                """
            ).fetchall()

        # Compute named person centroids for AI name auto-suggestion
        centroids = db.get_named_person_centroids()
        people_rel = {p.id: p.relationship for p in db.list_people() if p.id is not None}

        rep_vecs: list[tuple[int, np.ndarray]] = []
        for r in rows:
            emb_raw = r["embedding"]
            if not emb_raw or emb_raw == "[]":
                continue
            vec = np.array(json.loads(emb_raw), dtype=np.float32)
            norm = float(np.linalg.norm(vec))
            if norm > 0:
                vec /= norm
            thresh = 0.50 if len(vec) >= 256 else 0.84

            matched_idx = None
            for idx, (dim, rvec) in enumerate(rep_vecs):
                if dim == len(vec) and float(np.dot(vec, rvec)) >= thresh:
                    matched_idx = idx
                    break
            if matched_idx is not None:
                unique_unlabeled[matched_idx]["match_count"] += 1
            else:
                # Find closest named person centroid for auto-suggestion
                s_name = None
                s_rel = "Other"
                s_score = 0.0
                for c in centroids:
                    if len(c["centroid"]) == len(vec):
                        sim = float(np.dot(vec, c["centroid"]))
                        if sim > s_score:
                            s_score = sim
                            s_name = c["name"]
                            s_rel = people_rel.get(c["person_id"], "Other")
                min_suggest = 0.32 if len(vec) >= 256 else 0.72
                if s_score < min_suggest:
                    s_name = None

                rep_vecs.append((len(vec), vec))
                unique_unlabeled.append({
                    "id": r["id"],
                    "media_id": r["media_id"],
                    "person_id": None,
                    "thumb_path": r["thumb_path"],
                    "media_thumb": r["media_thumb"],
                    "file_name": r["file_name"],
                    "person_name": "Unlabeled",
                    "relationship": "Other",
                    "match_count": 1,
                    "suggested_name": s_name,
                    "suggested_relationship": s_rel if s_name else "Other",
                    "suggested_confidence": round(s_score * 100, 0) if s_name else 0,
                })

        unique_unlabeled.sort(key=lambda x: x["match_count"], reverse=True)
        unique_unlabeled = unique_unlabeled[:limit]
        return {"count": len(unique_unlabeled), "faces": unique_unlabeled, "people": people}

    @app.get("/api/people")
    def list_people() -> dict[str, Any]:
        people = db.list_people()
        return {"people": [p.model_dump() for p in people]}

    @app.patch("/api/people/{person_id}")
    def update_person(person_id: int, req: PersonUpdateRequest) -> dict[str, Any]:
        ok = db.update_person(person_id, req.name, req.relationship, req.notes)
        if not ok:
            raise HTTPException(status_code=404, detail="Person not found")
        reindex_stats = db.reindex_person_across_library(person_id)
        return {"updated": True, **reindex_stats}

    @app.post("/api/people/merge")
    def merge_people(req: PeopleMergeRequest) -> dict[str, Any]:
        ok = db.merge_people(req.source_person_id, req.target_person_id)
        if not ok:
            raise HTTPException(status_code=400, detail="Cannot merge people")
        reindex_stats = db.reindex_person_across_library(req.target_person_id)
        return {"merged": True, **reindex_stats}

    @app.get("/api/people/couples")
    def list_couples() -> dict[str, Any]:
        return {"couples": db.get_frequent_couples()}

    @app.get("/api/albums")
    def list_albums() -> dict[str, Any]:
        return {"albums": [a.model_dump() for a in db.list_albums()]}

    @app.post("/api/albums")
    def create_album(req: AlbumCreateRequest) -> dict[str, Any]:
        album = db.create_album(req.name, req.description)
        return {"album": album.model_dump()}

    @app.delete("/api/albums/{album_id}")
    def delete_album(album_id: int) -> dict[str, Any]:
        ok = db.delete_album(album_id)
        if not ok:
            raise HTTPException(status_code=404, detail="Album not found")
        return {"deleted": True}

    @app.post("/api/albums/{album_id}/items")
    def add_album_items(album_id: int, req: AlbumItemsRequest) -> dict[str, Any]:
        if not db.get_album(album_id):
            raise HTTPException(status_code=404, detail="Album not found")
        added = db.add_items_to_album(album_id, req.media_ids)
        return {"added": added}

    @app.delete("/api/albums/{album_id}/items/{media_id}")
    def remove_album_item(album_id: int, media_id: int) -> dict[str, Any]:
        ok = db.remove_item_from_album(album_id, media_id)
        return {"removed": ok}

    @app.get("/api/map/points")
    def get_map_points() -> dict[str, Any]:
        items = db.query_media(limit=2000)
        points = [
            {
                "id": it.id,
                "file_name": it.file_name,
                "lat": it.gps_lat,
                "lon": it.gps_lon,
                "location_label": it.location_label,
                "event_name": it.event_name,
                "thumb_path": it.thumb_path,
            }
            for it in items
            if it.gps_lat is not None and it.gps_lon is not None
        ]
        return {"count": len(points), "points": points}

    @app.get("/api/watch/status")
    def get_watch_status() -> dict[str, Any]:
        return dict(watch_state)

    @app.post("/api/watch/start")
    def start_watch(req: ScanRequest) -> dict[str, Any]:
        folder = Path(req.folder_path)
        if not folder.exists() or not folder.is_dir():
            raise HTTPException(status_code=400, detail=f"Folder not found: {req.folder_path}")
        if watch_state["watching"]:
            watch_stop_event.set()
        watch_stop_event.clear()
        watch_state.update({"watching": True, "folder": req.folder_path, "last_event": "Watching for new media..."})

        def _watch_loop() -> None:
            try:
                from watchfiles import watch  # type: ignore
                for changes in watch(req.folder_path, stop_event=watch_stop_event):
                    if watch_stop_event.is_set():
                        break
                    watch_state["last_event"] = f"Detected {len(changes)} change(s), re-indexing..."
                    try:
                        run_organization_pipeline(
                            req.folder_path,
                            config=cfg,
                            recursive=req.recursive,
                            use_vlm=req.use_vlm,
                        )
                        watch_state["last_event"] = "Auto-indexed new media."
                    except Exception as exc:
                        watch_state["last_event"] = f"Auto-index error: {exc}"
            except Exception as exc:
                watch_state["last_event"] = f"Watcher stopped: {exc}"
            finally:
                watch_state["watching"] = False

        threading.Thread(target=_watch_loop, daemon=True).start()
        return {"watching": True, "folder": req.folder_path}

    @app.post("/api/watch/stop")
    def stop_watch() -> dict[str, Any]:
        watch_stop_event.set()
        watch_state.update({"watching": False, "last_event": "Stopped."})
        return {"watching": False}

    @app.get("/api/media/{media_id}/similar")
    def find_similar_media(media_id: int, limit: int = Query(default=24, le=100)) -> dict[str, Any]:
        target = db.get_media_by_id(media_id)
        if not target:
            raise HTTPException(status_code=404, detail="Media item not found")
        candidates = db.query_media(limit=2000)
        scored: list[tuple[int, Any]] = []
        for it in candidates:
            if it.id == target.id:
                continue
            dist = hamming_distance_hex(target.phash, it.phash) if (target.phash and it.phash) else 32
            if it.event_name == target.event_name:
                dist = max(0, dist - 4)
            scored.append((dist, it))
        scored.sort(key=lambda pair: pair[0])
        return {"items": [it.model_dump() for _, it in scored[:limit]]}

    @app.get("/api/duplicates/{group_id}")
    def get_duplicate_group(group_id: int) -> dict[str, Any]:
        all_dups = db.query_media(only_duplicates=True, sort_by="quality", limit=2000)
        group_items = [it.model_dump() for it in all_dups if it.duplicate_group_id == group_id]
        return {"group_id": group_id, "items": group_items}

    @app.get("/api/media/{media_id}/faces")
    def get_media_faces(media_id: int) -> dict[str, Any]:
        return {"faces": db.get_faces_for_media(media_id)}

    @app.delete("/api/media/{media_id}/faces/{face_id}")
    def untag_media_face(media_id: int, face_id: int) -> dict[str, Any]:
        ok = db.untag_face_from_media(media_id, face_id)
        if not ok:
            raise HTTPException(status_code=404, detail="Face/tag not found on this media item")
        return {"removed": True}

    @app.post("/api/faces/{face_id}/tag")
    def tag_face_endpoint(face_id: int, req: TagPersonRequest) -> dict[str, Any]:
        person_id = db.tag_face(face_id, req.name, req.relationship)
        if person_id is None:
            raise HTTPException(status_code=404, detail="Face not found")
        reindex_stats = db.reindex_person_across_library(person_id)
        return {"tagged": True, "person_id": person_id, **reindex_stats}

    @app.post("/api/media/{media_id}/tag")
    def tag_media_endpoint(media_id: int, req: TagPersonRequest) -> dict[str, Any]:
        person_id = db.tag_media_person(media_id, req.name, req.relationship)
        if person_id is None:
            raise HTTPException(status_code=404, detail="Media item not found")

        # If a face backend is available and this person has no embedding yet, extract it from this photo
        from organizer.agents.face_agent import FaceAgent
        face_agent = FaceAgent()
        backend_active = face_agent._backend != "none"
        if backend_active:
            item = db.get_media_by_id(media_id)
            if item and Path(item.file_path).exists():
                detected = face_agent._detect_faces(Path(item.file_path))
                if detected:
                    # Save the primary (largest) detected face embedding for this person
                    primary = max(detected, key=lambda d: (d["bbox"][2] - d["bbox"][0]) * (d["bbox"][3] - d["bbox"][1]))
                    with db.connect() as conn:
                        conn.execute(
                            "UPDATE faces SET bbox = ?, embedding = ?, confidence = ? WHERE media_id = ? AND person_id = ? AND embedding = '[]'",
                            (
                                json.dumps(primary["bbox"]),
                                json.dumps(primary["embedding"]),
                                float(primary.get("confidence", 0.9)),
                                media_id,
                                person_id,
                            ),
                        )

        reindex_stats = db.reindex_person_across_library(person_id)
        return {
            "tagged": True,
            "person_id": person_id,
            "face_backend": face_agent._backend,
            "face_backend_active": backend_active,
            **reindex_stats,
        }

    @app.post("/api/curator/ask")
    def curator_ask(req: CuratorQueryRequest) -> dict[str, Any]:
        return answer_curator_query(req.query, db, cfg)

    @app.get("/api/cleanup/preview")
    def cleanup_preview(target: str = Query(..., pattern="^(duplicates|blurry|needs_review)$")) -> dict[str, Any]:
        """Return all redundant duplicate, blurry, or needs-review media IDs across the whole library."""
        if target == "duplicates":
            items = [
                it for it in db.query_media(only_duplicates=True, limit=50000)
                if not it.is_duplicate_best
            ]
        elif target == "needs_review":
            items = db.query_media(only_needs_review=True, limit=50000)
        else:
            items = db.query_media(only_blurry=True, limit=50000)
        ids = [it.id for it in items if it.id is not None]
        total_bytes = sum(it.file_size for it in items)
        return {
            "target": target,
            "count": len(ids),
            "media_ids": ids,
            "total_mb": round(total_bytes / (1024 * 1024), 1),
        }

    @app.post("/api/media/delete")
    def delete_media(req: DeleteMediaRequest) -> dict[str, Any]:
        if req.delete_mode not in ("trash", "permanent", "index_only"):
            raise HTTPException(status_code=400, detail="Invalid delete_mode.")
        deleted_items = db.delete_media_items(req.media_ids)
        trash_dir = cfg.data_dir / "Trash_Bin"
        if req.delete_mode == "trash":
            trash_dir.mkdir(parents=True, exist_ok=True)

        removed_files = 0
        errors: list[str] = []
        for it in deleted_items:
            src = Path(it.file_path)
            if req.delete_mode != "index_only" and src.exists():
                try:
                    if req.delete_mode == "trash":
                        dst = trash_dir / src.name
                        if dst.exists():
                            dst = trash_dir / f"{src.stem}_{it.id}{src.suffix}"
                        shutil.move(str(src), str(dst))
                    else:
                        src.unlink()
                    removed_files += 1
                except Exception as exc:
                    errors.append(f"{src.name}: {exc}")
        return {
            "deleted_from_index": len(deleted_items),
            "files_affected": removed_files,
            "mode": req.delete_mode,
            "trash_dir": str(trash_dir) if req.delete_mode == "trash" else None,
            "errors": errors,
        }

    @app.post("/api/export")
    def export_media(req: ExportRequest) -> dict[str, Any]:
        if not req.destination_dir.strip():
            raise HTTPException(status_code=400, detail="Destination directory cannot be empty.")
        if req.mode not in ("copy", "hardlink", "move"):
            raise HTTPException(status_code=400, detail="Invalid export mode.")
        return execute_export(db, req)

    return app
