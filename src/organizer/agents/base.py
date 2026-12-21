"""Multi-agent orchestration primitives."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass, field
import threading
from typing import Any, Callable, Optional

from organizer.config import OrganizerConfig
from organizer.db import Database
from organizer.models import MediaItem


ProgressCallback = Callable[[str, int, int, str], None]


@dataclass
class AgentContext:
    """Shared state passed across all AI agents in a pipeline run."""

    config: OrganizerConfig
    db: Database
    source_folder: str
    recursive: bool = True
    include_photos: bool = True
    include_videos: bool = True
    use_vlm: bool = True
    media_items: list[MediaItem] = field(default_factory=list)
    keyframes_map: dict[str, list[str]] = field(default_factory=dict)
    logs: list[str] = field(default_factory=list)
    progress_cb: Optional[ProgressCallback] = None
    stop_event: Optional[threading.Event] = None
    _lock: threading.Lock = field(default_factory=threading.Lock, repr=False)

    def should_stop(self) -> bool:
        return bool(self.stop_event and self.stop_event.is_set())

    def report(self, stage: str, current: int, total: int, message: str) -> None:
        with self._lock:
            self.logs.append(f"[{stage}] {message}")
            if self.progress_cb:
                self.progress_cb(stage, current, total, message)


class BaseAgent:
    """Base class for specialized local AI agents."""

    name: str = "BaseAgent"

    def run(self, ctx: AgentContext) -> None:
        raise NotImplementedError


class AgentOrchestrator:
    """Runs a sequence of specialized agents and collects telemetry."""

    def __init__(self, agents: list[BaseAgent]) -> None:
        self.agents = agents

    def execute(self, ctx: AgentContext, parallel_stage2: bool = True) -> dict[str, Any]:
        """
        Execute Stage 1 (MediaAgent) sequentially, Stage 2 (Face/Quality/Vision) in parallel,
        and Stage 3 (CuratorAgent) sequentially.
        """
        stage1 = [a for a in self.agents if a.name == "MediaAgent"]
        stage2 = [a for a in self.agents if a.name in ("FaceAgent", "QualityAgent", "VisionAgent")]
        stage3 = [a for a in self.agents if a.name not in ("MediaAgent", "FaceAgent", "QualityAgent", "VisionAgent")]

        for agent in stage1:
            if ctx.should_stop():
                break
            ctx.report(agent.name, 0, max(len(ctx.media_items), 1), f"Starting {agent.name}...")
            agent.run(ctx)

        if not ctx.should_stop():
            if parallel_stage2 and len(stage2) > 1:
                with ThreadPoolExecutor(max_workers=len(stage2)) as pool:
                    futs = []
                    for agent in stage2:
                        ctx.report(agent.name, 0, max(len(ctx.media_items), 1), f"Starting {agent.name} (parallel)...")
                        futs.append(pool.submit(agent.run, ctx))
                    for fut in as_completed(futs):
                        fut.result()
            else:
                for agent in stage2:
                    if ctx.should_stop():
                        break
                    ctx.report(agent.name, 0, max(len(ctx.media_items), 1), f"Starting {agent.name}...")
                    agent.run(ctx)

        if not ctx.should_stop():
            for agent in stage3:
                if ctx.should_stop():
                    break
                ctx.report(agent.name, 0, max(len(ctx.media_items), 1), f"Starting {agent.name}...")
                agent.run(ctx)

        return {
            "processed": len(ctx.media_items),
            "stats": ctx.db.get_stats(),
            "logs": ctx.logs[-50:],
        }
