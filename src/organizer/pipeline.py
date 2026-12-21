"""High-level pipeline runner wiring all 5 AI agents together."""

from __future__ import annotations

import threading
from typing import Any, Optional

from organizer.agents import (
    AgentContext,
    AgentOrchestrator,
    CuratorAgent,
    FaceAgent,
    MediaAgent,
    ProgressCallback,
    QualityAgent,
    VisionAgent,
)
from organizer.config import OrganizerConfig
from organizer.db import Database


def run_organization_pipeline(
    source_folder: str,
    config: Optional[OrganizerConfig] = None,
    *,
    recursive: bool = True,
    include_photos: bool = True,
    include_videos: bool = True,
    use_vlm: bool = True,
    selected_agents: Optional[list[str]] = None,
    stop_event: Optional[threading.Event] = None,
    progress_cb: Optional[ProgressCallback] = None,
) -> dict[str, Any]:
    """Run selected agents from Media -> Face -> Quality -> Vision -> Curator on a local folder."""
    cfg = config or OrganizerConfig()
    db = Database(cfg.db_path)
    ctx = AgentContext(
        config=cfg,
        db=db,
        source_folder=source_folder,
        recursive=recursive,
        include_photos=include_photos,
        include_videos=include_videos,
        use_vlm=use_vlm,
        stop_event=stop_event,
        progress_cb=progress_cb,
    )
    registry = [
        ("MediaAgent", MediaAgent),
        ("FaceAgent", FaceAgent),
        ("QualityAgent", QualityAgent),
        ("VisionAgent", VisionAgent),
        ("CuratorAgent", CuratorAgent),
    ]
    allowed = set(selected_agents) if selected_agents is not None else {name for name, _ in registry}
    agents = [cls() for name, cls in registry if name in allowed]
    return AgentOrchestrator(agents).execute(ctx)
