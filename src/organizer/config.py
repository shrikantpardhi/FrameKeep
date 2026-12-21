"""Configuration, wedding event taxonomy, and runtime defaults."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path


IMAGE_EXTENSIONS = {
    ".jpg", ".jpeg", ".png", ".webp", ".heic", ".heif",
    ".bmp", ".tiff", ".tif",
}

RAW_EXTENSIONS = {
    ".cr2", ".cr3", ".nef", ".arw", ".dng", ".raf", ".orf", ".rw2",
}

VIDEO_EXTENSIONS = {
    ".mp4", ".mov", ".avi", ".mkv", ".webm", ".m4v", ".3gp", ".mts",
}

EVENT_CATEGORIES = [
    "Couple & Romance",
    "Family & Group",
    "Friends & Hangout",
    "Travel & Vacation",
    "Birthday & Celebration",
    "Wedding & Ceremony",
    "Haldi",
    "Mehendi",
    "Sangeet & Dance",
    "Reception & Party",
    "Pre-Wedding",
    "Portraits & Selfies",
    "Nature & Scenic",
    "Food & Dining",
    "Pets & Animals",
    "Other / Uncategorized",
]

# Backwards-compatible alias
WEDDING_EVENTS = EVENT_CATEGORIES

RELATIONSHIP_ROLES = [
    "Couple",
    "Partner / Spouse",
    "Self",
    "Family",
    "Close Family",
    "Friend",
    "Child",
    "Elder",
    "Colleague",
    "Bride",
    "Groom",
    "Other",
]


@dataclass
class OrganizerConfig:
    """Central configuration for the local media organizer."""

    data_dir: Path = field(default_factory=lambda: Path("e:/organizer/.organizer_data"))
    db_path: Path = field(default=None)  # type: ignore[assignment]
    thumbs_dir: Path = field(default=None)  # type: ignore[assignment]

    # Ollama VLM settings
    ollama_url: str = "http://localhost:11434"
    ollama_vision_model: str = field(default_factory=lambda: os.environ.get("OLLAMA_VISION_MODEL", "qwen2.5vl:3b"))
    ollama_text_model: str = "qwen2.5:7b"
    use_vlm: bool = True

    # CLIP fallback settings
    clip_model_name: str = "openai/clip-vit-base-patch32"
    use_clip_fallback: bool = True

    # Face clustering thresholds
    face_cosine_eps: float = 0.50
    face_min_samples: int = 1

    # Duplicate & burst detection
    phash_duplicate_threshold: int = 6
    burst_time_window_seconds: int = 8

    # Video processing
    video_keyframes_count: int = 3

    # Thumbnail size
    thumb_max_size: tuple[int, int] = (480, 480)

    def __post_init__(self) -> None:
        self.data_dir = Path(self.data_dir)
        if self.db_path is None:
            self.db_path = self.data_dir / "organizer.db"
        if self.thumbs_dir is None:
            self.thumbs_dir = self.data_dir / "thumbs"
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self.thumbs_dir.mkdir(parents=True, exist_ok=True)
