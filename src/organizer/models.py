"""Pydantic data models for media items, faces, people, events, and jobs."""

from __future__ import annotations

from typing import Optional
from pydantic import BaseModel, Field


class MediaItem(BaseModel):
    id: Optional[int] = None
    file_path: str
    file_name: str
    media_type: str  # "photo" or "video"
    file_size: int = 0
    sha256: str = ""
    phash: str = ""
    width: int = 0
    height: int = 0
    duration_sec: float = 0.0
    taken_at: Optional[str] = None
    camera_model: Optional[str] = None
    camera_settings: Optional[str] = None
    location_label: Optional[str] = None
    gps_lat: Optional[float] = None
    gps_lon: Optional[float] = None
    orientation: str = "landscape"  # "portrait" | "landscape" | "square"
    thumb_path: Optional[str] = None

    # Quality & Social Media Scores (0 - 100)
    sharpness_score: float = 0.0
    exposure_score: float = 0.0
    color_score: float = 0.0
    quality_score: float = 0.0
    social_score: float = 0.0
    is_blurry: bool = False
    has_closed_eyes: bool = False
    is_best_pick: bool = False
    is_social_pick: bool = False

    # Duplicate / Burst Grouping
    duplicate_group_id: Optional[int] = None
    is_duplicate_best: bool = True

    # AI Understanding (Vision + Curator)
    event_name: str = "Other / Uncategorized"
    event_confidence: float = 0.0
    ai_caption: str = ""
    ai_tags: list[str] = Field(default_factory=list)
    social_caption_suggestion: str = ""
    mood: str = ""

    # Face Summary
    face_count: int = 0
    person_ids: list[int] = Field(default_factory=list)
    person_names: list[str] = Field(default_factory=list)
    relationship_groups: list[str] = Field(default_factory=list)

    # Creator & Video Intelligence
    transcript: str = ""
    scenes_json: list[dict] = Field(default_factory=list)
    raw_pair_path: Optional[str] = None
    album_ids: list[int] = Field(default_factory=list)
    group_tags: list[str] = Field(default_factory=list)


class GroupTagsRequest(BaseModel):
    tags: list[str] = Field(default_factory=list)


class Album(BaseModel):
    id: Optional[int] = None
    name: str
    description: str = ""
    item_count: int = 0
    cover_thumb: Optional[str] = None


class AlbumCreateRequest(BaseModel):
    name: str
    description: str = ""


class AlbumItemsRequest(BaseModel):
    media_ids: list[int] = Field(default_factory=list)


class PeopleMergeRequest(BaseModel):
    source_person_id: int
    target_person_id: int


class FaceRecord(BaseModel):
    id: Optional[int] = None
    media_id: int
    person_id: Optional[int] = None
    bbox: list[int] = Field(default_factory=list)  # [x1, y1, x2, y2]
    confidence: float = 0.0
    embedding: list[float] = Field(default_factory=list)
    thumb_path: Optional[str] = None
    eyes_open_score: float = 1.0
    smile_score: float = 0.5


class PersonCluster(BaseModel):
    id: Optional[int] = None
    name: str
    relationship: str = "Other"
    face_count: int = 0
    cover_thumb: Optional[str] = None
    notes: str = ""


class ScanRequest(BaseModel):
    folder_path: str
    use_vlm: bool = True
    recursive: bool = True
    include_photos: bool = True
    include_videos: bool = True
    agents: Optional[list[str]] = None


class ReindexRequest(BaseModel):
    agents: Optional[list[str]] = None


class PersonUpdateRequest(BaseModel):
    name: str
    relationship: str = "Other"
    notes: str = ""


class ExportRequest(BaseModel):
    destination_dir: str
    mode: str = "copy"  # "copy", "hardlink", "move"
    structure: str = "event_and_picks"  # "event_and_picks", "person", "social_only", "album"
    album_id: Optional[int] = None
    only_best_non_duplicates: bool = True
    include_xmp: bool = False
    dry_run: bool = True


class CuratorQueryRequest(BaseModel):
    query: str


class DeleteMediaRequest(BaseModel):
    media_ids: list[int] = Field(default_factory=list)
    delete_mode: str = "trash"  # "trash" | "permanent" | "index_only"


class TagPersonRequest(BaseModel):
    name: str
    relationship: str = "Other"
    notes: str = ""


