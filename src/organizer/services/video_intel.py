"""Optional Video Intelligence: faster-whisper speech transcription & PySceneDetect scene cuts."""

from __future__ import annotations

from pathlib import Path
from typing import Any

try:
    from faster_whisper import WhisperModel  # type: ignore
except ImportError:
    WhisperModel = None  # type: ignore

try:
    from scenedetect import SceneManager, open_video  # type: ignore
    from scenedetect.detectors import ContentDetector  # type: ignore
except ImportError:
    SceneManager = None  # type: ignore
    open_video = None  # type: ignore
    ContentDetector = None  # type: ignore


_whisper_instance: Any = None


def transcribe_video(video_path: Path, model_size: str = "base") -> str:
    """Transcribe spoken audio from a video file using faster-whisper if installed."""
    global _whisper_instance
    if WhisperModel is None or not video_path.exists():
        return ""
    try:
        if _whisper_instance is None:
            _whisper_instance = WhisperModel(model_size, device="auto", compute_type="default")
        segments, _ = _whisper_instance.transcribe(str(video_path), beam_size=3)
        return " ".join(seg.text.strip() for seg in segments if seg.text.strip())[:4000]
    except Exception:
        return ""


def detect_video_scenes(video_path: Path, threshold: float = 30.0) -> list[dict[str, float]]:
    """Detect visual shot/scene boundaries using PySceneDetect if installed."""
    if SceneManager is None or open_video is None or ContentDetector is None or not video_path.exists():
        return []
    try:
        video = open_video(str(video_path))
        manager = SceneManager()
        manager.add_detector(ContentDetector(threshold=threshold))
        manager.detect_scenes(video)
        scene_list = manager.get_scene_list()
        return [
            {"start": round(s.get_seconds(), 2), "end": round(e.get_seconds(), 2)}
            for s, e in scene_list[:100]
        ]
    except Exception:
        return []
