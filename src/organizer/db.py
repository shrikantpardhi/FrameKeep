"""SQLite persistence layer for media, faces, people, and duplicate groups."""

from __future__ import annotations

import json
import sqlite3
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterator, Optional

from organizer.models import Album, FaceRecord, MediaItem, PersonCluster


SCHEMA_SQL = """
PRAGMA journal_mode=WAL;
PRAGMA foreign_keys=ON;

CREATE TABLE IF NOT EXISTS media (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    file_path TEXT UNIQUE NOT NULL,
    file_name TEXT NOT NULL,
    media_type TEXT NOT NULL,
    file_size INTEGER DEFAULT 0,
    sha256 TEXT DEFAULT '',
    phash TEXT DEFAULT '',
    width INTEGER DEFAULT 0,
    height INTEGER DEFAULT 0,
    duration_sec REAL DEFAULT 0.0,
    taken_at TEXT,
    camera_model TEXT,
    location_label TEXT DEFAULT 'Unknown Location',
    gps_lat REAL,
    gps_lon REAL,
    orientation TEXT DEFAULT 'landscape',
    thumb_path TEXT,
    sharpness_score REAL DEFAULT 0.0,
    exposure_score REAL DEFAULT 0.0,
    color_score REAL DEFAULT 0.0,
    quality_score REAL DEFAULT 0.0,
    social_score REAL DEFAULT 0.0,
    is_blurry INTEGER DEFAULT 0,
    has_closed_eyes INTEGER DEFAULT 0,
    is_best_pick INTEGER DEFAULT 0,
    is_social_pick INTEGER DEFAULT 0,
    duplicate_group_id INTEGER,
    is_duplicate_best INTEGER DEFAULT 1,
    event_name TEXT DEFAULT 'Other / Uncategorized',
    event_confidence REAL DEFAULT 0.0,
    ai_caption TEXT DEFAULT '',
    ai_tags TEXT DEFAULT '[]',
    social_caption_suggestion TEXT DEFAULT '',
    mood TEXT DEFAULT '',
    face_count INTEGER DEFAULT 0,
    transcript TEXT DEFAULT '',
    scenes_json TEXT DEFAULT '[]',
    raw_pair_path TEXT,
    created_at TEXT DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS albums (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT UNIQUE NOT NULL,
    description TEXT DEFAULT '',
    created_at TEXT DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS album_items (
    album_id INTEGER NOT NULL,
    media_id INTEGER NOT NULL,
    added_at TEXT DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (album_id, media_id),
    FOREIGN KEY (album_id) REFERENCES albums(id) ON DELETE CASCADE,
    FOREIGN KEY (media_id) REFERENCES media(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS people (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    relationship TEXT DEFAULT 'Other',
    cover_thumb TEXT,
    notes TEXT DEFAULT ''
);

CREATE TABLE IF NOT EXISTS faces (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    media_id INTEGER NOT NULL,
    person_id INTEGER,
    bbox TEXT NOT NULL,
    confidence REAL DEFAULT 0.0,
    embedding TEXT NOT NULL,
    thumb_path TEXT,
    eyes_open_score REAL DEFAULT 1.0,
    smile_score REAL DEFAULT 0.5,
    FOREIGN KEY (media_id) REFERENCES media(id) ON DELETE CASCADE,
    FOREIGN KEY (person_id) REFERENCES people(id) ON DELETE SET NULL
);

CREATE INDEX IF NOT EXISTS idx_media_event ON media(event_name);
CREATE INDEX IF NOT EXISTS idx_media_dup ON media(duplicate_group_id);
CREATE INDEX IF NOT EXISTS idx_media_social ON media(social_score DESC);
CREATE INDEX IF NOT EXISTS idx_faces_media ON faces(media_id);
CREATE INDEX IF NOT EXISTS idx_faces_person ON faces(person_id);

CREATE VIRTUAL TABLE IF NOT EXISTS media_fts USING fts5(
    media_id UNINDEXED,
    content_text
);
"""


class Database:
    """Thread-safe SQLite wrapper for the organizer."""

    def __init__(self, db_path: Path | str) -> None:
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_db()

    @contextmanager
    def connect(self) -> Iterator[sqlite3.Connection]:
        conn = sqlite3.connect(str(self.db_path), timeout=30.0)
        conn.row_factory = sqlite3.Row
        try:
            yield conn
            conn.commit()
        finally:
            conn.close()

    def _init_db(self) -> None:
        with self.connect() as conn:
            conn.executescript(SCHEMA_SQL)
            existing_cols = {
                r["name"] for r in conn.execute("PRAGMA table_info(media)").fetchall()
            }
            migrations = {
                "location_label": "ALTER TABLE media ADD COLUMN location_label TEXT DEFAULT 'Unknown Location'",
                "gps_lat": "ALTER TABLE media ADD COLUMN gps_lat REAL",
                "gps_lon": "ALTER TABLE media ADD COLUMN gps_lon REAL",
                "orientation": "ALTER TABLE media ADD COLUMN orientation TEXT DEFAULT 'landscape'",
                "camera_settings": "ALTER TABLE media ADD COLUMN camera_settings TEXT",
                "transcript": "ALTER TABLE media ADD COLUMN transcript TEXT DEFAULT ''",
                "scenes_json": "ALTER TABLE media ADD COLUMN scenes_json TEXT DEFAULT '[]'",
                "raw_pair_path": "ALTER TABLE media ADD COLUMN raw_pair_path TEXT",
                "group_tags": "ALTER TABLE media ADD COLUMN group_tags TEXT DEFAULT '[]'",
            }
            for col, sql in migrations.items():
                if col not in existing_cols:
                    conn.execute(sql)

    def upsert_media(self, item: MediaItem) -> int:
        with self.connect() as conn:
            cur = conn.execute(
                """
                INSERT INTO media (
                    file_path, file_name, media_type, file_size, sha256, phash,
                    width, height, duration_sec, taken_at, camera_model,
                    location_label, gps_lat, gps_lon, orientation, thumb_path,
                    sharpness_score, exposure_score, color_score, quality_score,
                    social_score, is_blurry, has_closed_eyes, is_best_pick,
                    is_social_pick, duplicate_group_id, is_duplicate_best,
                    event_name, event_confidence, ai_caption, ai_tags,
                    social_caption_suggestion, mood, face_count,
                    transcript, scenes_json, raw_pair_path
                ) VALUES (
                    ?, ?, ?, ?, ?, ?,
                    ?, ?, ?, ?, ?,
                    ?, ?, ?, ?, ?,
                    ?, ?, ?, ?,
                    ?, ?, ?, ?,
                    ?, ?, ?,
                    ?, ?, ?, ?,
                    ?, ?, ?,
                    ?, ?, ?
                )
                ON CONFLICT(file_path) DO UPDATE SET
                    file_size=excluded.file_size,
                    sha256=excluded.sha256,
                    phash=excluded.phash,
                    width=excluded.width,
                    height=excluded.height,
                    duration_sec=excluded.duration_sec,
                    taken_at=excluded.taken_at,
                    camera_model=excluded.camera_model,
                    location_label=excluded.location_label,
                    gps_lat=excluded.gps_lat,
                    gps_lon=excluded.gps_lon,
                    orientation=excluded.orientation,
                    thumb_path=excluded.thumb_path,
                    sharpness_score=excluded.sharpness_score,
                    exposure_score=excluded.exposure_score,
                    color_score=excluded.color_score,
                    quality_score=excluded.quality_score,
                    social_score=excluded.social_score,
                    is_blurry=excluded.is_blurry,
                    has_closed_eyes=excluded.has_closed_eyes,
                    is_best_pick=excluded.is_best_pick,
                    is_social_pick=excluded.is_social_pick,
                    duplicate_group_id=excluded.duplicate_group_id,
                    is_duplicate_best=excluded.is_duplicate_best,
                    event_name=excluded.event_name,
                    event_confidence=excluded.event_confidence,
                    ai_caption=excluded.ai_caption,
                    ai_tags=excluded.ai_tags,
                    social_caption_suggestion=excluded.social_caption_suggestion,
                    mood=excluded.mood,
                    face_count=excluded.face_count,
                    transcript=excluded.transcript,
                    scenes_json=excluded.scenes_json,
                    raw_pair_path=excluded.raw_pair_path
                """,
                (
                    item.file_path, item.file_name, item.media_type, item.file_size,
                    item.sha256, item.phash, item.width, item.height,
                    item.duration_sec, item.taken_at, item.camera_model,
                    item.location_label or "Unknown Location", item.gps_lat, item.gps_lon,
                    item.orientation, item.thumb_path,
                    item.sharpness_score, item.exposure_score, item.color_score,
                    item.quality_score, item.social_score, int(item.is_blurry),
                    int(item.has_closed_eyes), int(item.is_best_pick),
                    int(item.is_social_pick), item.duplicate_group_id,
                    int(item.is_duplicate_best), item.event_name, item.event_confidence,
                    item.ai_caption, json.dumps(item.ai_tags),
                    item.social_caption_suggestion, item.mood, item.face_count,
                    item.transcript, json.dumps(item.scenes_json), item.raw_pair_path,
                ),
            )
            row = conn.execute(
                "SELECT id FROM media WHERE file_path = ?", (item.file_path,)
            ).fetchone()
            media_id = int(row["id"]) if row else int(cur.lastrowid)
            fts_text = " ".join([
                item.file_name,
                item.event_name,
                item.ai_caption,
                " ".join(item.ai_tags),
                item.location_label or "",
                item.camera_model or "",
                item.transcript or "",
            ])
            conn.execute("DELETE FROM media_fts WHERE media_id = ?", (media_id,))
            conn.execute("INSERT INTO media_fts (media_id, content_text) VALUES (?, ?)", (media_id, fts_text))
            return media_id

    def upsert_media_batch(self, items: list[MediaItem]) -> None:
        """Update scores, duplicates, events, and FTS5 for many items in ONE SQLite transaction."""
        if not items:
            return
        with self.connect() as conn:
            for item in items:
                if item.id is None:
                    continue
                conn.execute(
                    """
                    UPDATE media SET
                        sharpness_score=?, exposure_score=?, color_score=?, quality_score=?,
                        social_score=?, is_blurry=?, has_closed_eyes=?, is_best_pick=?,
                        is_social_pick=?, duplicate_group_id=?, is_duplicate_best=?,
                        event_name=?, event_confidence=?, ai_caption=?, ai_tags=?,
                        social_caption_suggestion=?, mood=?, face_count=?
                    WHERE id=?
                    """,
                    (
                        item.sharpness_score, item.exposure_score, item.color_score,
                        item.quality_score, item.social_score, int(item.is_blurry),
                        int(item.has_closed_eyes), int(item.is_best_pick),
                        int(item.is_social_pick), item.duplicate_group_id,
                        int(item.is_duplicate_best), item.event_name, item.event_confidence,
                        item.ai_caption, json.dumps(item.ai_tags),
                        item.social_caption_suggestion, item.mood, item.face_count,
                        item.id,
                    ),
                )
            mids = [it.id for it in items if it.id is not None]
            self._refresh_fts_for_media_ids(conn, mids)

    def get_media_ids_with_faces(self) -> set[int]:
        """Return set of media IDs that already have extracted faces in DB."""
        with self.connect() as conn:
            rows = conn.execute("SELECT DISTINCT media_id FROM faces").fetchall()
            return {int(r["media_id"]) for r in rows}

    def clear_faces_for_media(self, media_id: int) -> None:
        with self.connect() as conn:
            conn.execute("DELETE FROM faces WHERE media_id = ?", (media_id,))

    def insert_faces_batch(self, faces: list[FaceRecord]) -> None:
        if not faces:
            return
        with self.connect() as conn:
            conn.executemany(
                """
                INSERT INTO faces (
                    media_id, person_id, bbox, confidence, embedding,
                    thumb_path, eyes_open_score, smile_score
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                [
                    (
                        f.media_id,
                        f.person_id,
                        json.dumps(f.bbox),
                        f.confidence,
                        json.dumps(f.embedding),
                        f.thumb_path,
                        f.eyes_open_score,
                        f.smile_score,
                    )
                    for f in faces
                ],
            )

    def insert_face(self, face: FaceRecord) -> int:
        with self.connect() as conn:
            cur = conn.execute(
                """
                INSERT INTO faces (
                    media_id, person_id, bbox, confidence, embedding,
                    thumb_path, eyes_open_score, smile_score
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    face.media_id,
                    face.person_id,
                    json.dumps(face.bbox),
                    face.confidence,
                    json.dumps(face.embedding),
                    face.thumb_path,
                    face.eyes_open_score,
                    face.smile_score,
                ),
            )
            return int(cur.lastrowid)

    def get_all_faces(self) -> list[FaceRecord]:
        with self.connect() as conn:
            rows = conn.execute("SELECT * FROM faces ORDER BY id").fetchall()
            return [
                FaceRecord(
                    id=r["id"],
                    media_id=r["media_id"],
                    person_id=r["person_id"],
                    bbox=json.loads(r["bbox"]),
                    confidence=r["confidence"],
                    embedding=json.loads(r["embedding"]),
                    thumb_path=r["thumb_path"],
                    eyes_open_score=r["eyes_open_score"],
                    smile_score=r["smile_score"],
                )
                for r in rows
            ]

    def get_named_person_centroids(self) -> list[dict[str, Any]]:
        """Return average embedding centroids for all user-named people (not auto 'Person N')."""
        import numpy as np
        with self.connect() as conn:
            rows = conn.execute(
                """
                SELECT p.id, p.name, f.embedding
                FROM people p
                JOIN faces f ON f.person_id = p.id
                WHERE p.name NOT LIKE 'Person %' AND f.embedding != '[]'
                """
            ).fetchall()
        grouped: dict[int, list[list[float]]] = {}
        names: dict[int, str] = {}
        for r in rows:
            emb = json.loads(r["embedding"])
            if emb:
                grouped.setdefault(r["id"], []).append(emb)
                names[r["id"]] = r["name"]
        centroids = []
        for pid, vecs in grouped.items():
            dims = {len(v) for v in vecs}
            if len(dims) != 1:
                continue
            arr = np.mean(np.array(vecs, dtype=np.float32), axis=0)
            norm = float(np.linalg.norm(arr))
            if norm > 0:
                arr /= norm
            centroids.append({"person_id": pid, "name": names[pid], "centroid": arr})
        return centroids

    def reindex_person_across_library(self, person_id: int) -> dict[str, int]:
        """
        Match all unlabeled or auto-clustered ('Person N') faces across the entire library
        against this named person's face centroid, refresh FTS5, and sync their Album.
        """
        import numpy as np
        with self.connect() as conn:
            p_row = conn.execute("SELECT id, name FROM people WHERE id = ?", (person_id,)).fetchone()
            if not p_row:
                return {"matched_faces": 0, "media_count": 0}
            person_name = str(p_row["name"])

            # Gather embeddings for this person
            seed_rows = conn.execute(
                "SELECT embedding FROM faces WHERE person_id = ? AND embedding != '[]'",
                (person_id,),
            ).fetchall()
            seed_vecs = [json.loads(r["embedding"]) for r in seed_rows if r["embedding"]]
            seed_vecs = [v for v in seed_vecs if v]

            matched_faces = 0
            affected_media: set[int] = set()

            if seed_vecs:
                # Pick dominant embedding dimension
                dim_counts: dict[int, int] = {}
                for v in seed_vecs:
                    dim_counts[len(v)] = dim_counts.get(len(v), 0) + 1
                target_dim = max(dim_counts, key=lambda d: dim_counts[d])
                compat_seeds = [v for v in seed_vecs if len(v) == target_dim]

                centroid = np.mean(np.array(compat_seeds, dtype=np.float32), axis=0)
                c_norm = float(np.linalg.norm(centroid))
                if c_norm > 0:
                    centroid /= c_norm

                # Threshold based on backend embedding dimension (512 = InsightFace, 64 = Haar)
                threshold = 0.58 if target_dim >= 256 else 0.84

                candidates = conn.execute(
                    """
                    SELECT f.id, f.media_id, f.embedding
                    FROM faces f
                    LEFT JOIN people p ON p.id = f.person_id
                    WHERE f.embedding != '[]'
                      AND (f.person_id IS NULL OR p.name LIKE 'Person %')
                    """
                ).fetchall()

                for r in candidates:
                    vec_list = json.loads(r["embedding"])
                    if len(vec_list) != target_dim:
                        continue
                    vec = np.array(vec_list, dtype=np.float32)
                    v_norm = float(np.linalg.norm(vec))
                    if v_norm > 0:
                        vec /= v_norm
                    sim = float(np.dot(centroid, vec))
                    if sim >= threshold:
                        conn.execute(
                            "UPDATE faces SET person_id = ? WHERE id = ?",
                            (person_id, r["id"]),
                        )
                        affected_media.add(int(r["media_id"]))
                        matched_faces += 1

                # Clean up any empty auto-generated 'Person %' clusters
                conn.execute(
                    """
                    DELETE FROM people
                    WHERE name LIKE 'Person %'
                      AND NOT EXISTS (SELECT 1 FROM faces f WHERE f.person_id = people.id)
                    """
                )

            # Collect all media where this person appears
            all_person_media = [
                int(r["media_id"])
                for r in conn.execute(
                    "SELECT DISTINCT media_id FROM faces WHERE person_id = ?",
                    (person_id,),
                ).fetchall()
            ]
            affected_media.update(all_person_media)
            if affected_media:
                self._refresh_fts_for_media_ids(conn, list(affected_media))

            # Auto-create/sync a person album for easy grouping & export
            if all_person_media and not person_name.startswith("Person "):
                album_name = f"👤 {person_name}"
                existing_alb = conn.execute(
                    "SELECT id FROM albums WHERE LOWER(name) = LOWER(?)",
                    (album_name,),
                ).fetchone()
                if existing_alb:
                    alb_id = int(existing_alb["id"])
                else:
                    cur = conn.execute(
                        "INSERT INTO albums (name, description) VALUES (?, ?)",
                        (album_name, f"All photos & videos featuring {person_name}"),
                    )
                    alb_id = int(cur.lastrowid)
                for mid in all_person_media:
                    conn.execute(
                        "INSERT OR IGNORE INTO album_items (album_id, media_id) VALUES (?, ?)",
                        (alb_id, mid),
                    )

            return {"matched_faces": matched_faces, "media_count": len(all_person_media)}

    def assign_face_person(self, face_id: int, person_id: int) -> None:
        with self.connect() as conn:
            conn.execute("UPDATE faces SET person_id = ? WHERE id = ?", (person_id, face_id))

    def clear_auto_people_and_reassign(self, assignments: dict[int, int]) -> None:
        """
        Assigns unmatched faces into 'Person #...' clusters while preserving user-named people.
        """
        with self.connect() as conn:
            # Only reset auto-generated 'Person %' assignments; keep user-named faces intact
            conn.execute(
                "UPDATE faces SET person_id = NULL WHERE person_id IN (SELECT id FROM people WHERE name LIKE 'Person %')"
            )
            conn.execute("DELETE FROM people WHERE name LIKE 'Person %'")

            cluster_to_person_id: dict[int, int] = {}
            for face_id, cluster_label in assignments.items():
                if cluster_label < 0:
                    continue
                if cluster_label not in cluster_to_person_id:
                    face_row = conn.execute(
                        "SELECT thumb_path FROM faces WHERE id = ?", (face_id,)
                    ).fetchone()
                    thumb = face_row["thumb_path"] if face_row else None
                    cur = conn.execute(
                        "INSERT INTO people (name, relationship, cover_thumb) VALUES (?, ?, ?)",
                        (f"Person {cluster_label + 1}", "Other", thumb),
                    )
                    cluster_to_person_id[cluster_label] = int(cur.lastrowid)
                conn.execute(
                    "UPDATE faces SET person_id = ? WHERE id = ?",
                    (cluster_to_person_id[cluster_label], face_id),
                )

    def list_people(self) -> list[PersonCluster]:
        with self.connect() as conn:
            rows = conn.execute(
                """
                SELECT p.id, p.name, p.relationship, p.cover_thumb, p.notes,
                       COUNT(f.id) AS face_count
                FROM people p
                LEFT JOIN faces f ON f.person_id = p.id
                GROUP BY p.id
                ORDER BY face_count DESC, p.name ASC
                """
            ).fetchall()
            return [
                PersonCluster(
                    id=r["id"],
                    name=r["name"],
                    relationship=r["relationship"],
                    face_count=r["face_count"],
                    cover_thumb=r["cover_thumb"],
                    notes=r["notes"] or "",
                )
                for r in rows
            ]

    def _refresh_fts_for_media_ids(self, conn: sqlite3.Connection, media_ids: list[int]) -> None:
        if not media_ids:
            return
        unique_ids = sorted(set(media_ids))
        placeholders = ",".join("?" for _ in unique_ids)
        rows = conn.execute(
            f"SELECT id, file_name, event_name, ai_caption, ai_tags, location_label, camera_model, transcript, group_tags FROM media WHERE id IN ({placeholders})",
            unique_ids,
        ).fetchall()
        face_rows = conn.execute(
            f"""
            SELECT f.media_id, p.name, p.relationship
            FROM faces f JOIN people p ON p.id = f.person_id
            WHERE f.media_id IN ({placeholders})
            """,
            unique_ids,
        ).fetchall()
        people_by_media: dict[int, list[str]] = {}
        for fr in face_rows:
            people_by_media.setdefault(fr["media_id"], []).extend([fr["name"], fr["relationship"]])

        conn.execute(f"DELETE FROM media_fts WHERE media_id IN ({placeholders})", unique_ids)
        for r in rows:
            tags_str = " ".join(json.loads(r["ai_tags"] or "[]"))
            grp_str = " ".join(json.loads(r["group_tags"] or "[]"))
            people_str = " ".join(people_by_media.get(r["id"], []))
            fts_text = " ".join([
                r["file_name"] or "",
                r["event_name"] or "",
                r["ai_caption"] or "",
                tags_str,
                grp_str,
                r["location_label"] or "",
                r["camera_model"] or "",
                r["transcript"] or "",
                people_str,
            ])
            conn.execute("INSERT INTO media_fts (media_id, content_text) VALUES (?, ?)", (r["id"], fts_text))

    def get_existing_media_index(self) -> dict[str, tuple[int, int]]:
        """Return {file_path: (id, file_size)} for fast incremental re-scans."""
        with self.connect() as conn:
            rows = conn.execute("SELECT id, file_path, file_size FROM media").fetchall()
            return {r["file_path"]: (int(r["id"]), int(r["file_size"])) for r in rows}

    def _sync_person_album_exact(self, conn: sqlite3.Connection, person_id: int) -> list[int]:
        """Rebuild a person's '👤 <Name>' album to match ONLY media where they currently appear."""
        p_row = conn.execute("SELECT id, name FROM people WHERE id = ?", (person_id,)).fetchone()
        if not p_row:
            return []
        pname = str(p_row["name"])
        media_ids = [
            int(r["media_id"])
            for r in conn.execute(
                "SELECT DISTINCT media_id FROM faces WHERE person_id = ?",
                (person_id,),
            ).fetchall()
        ]
        if pname.startswith("Person "):
            return media_ids

        alb_name = f"👤 {pname}"
        existing_alb = conn.execute(
            "SELECT id FROM albums WHERE LOWER(name) = LOWER(?)",
            (alb_name,),
        ).fetchone()
        if not media_ids:
            if existing_alb:
                conn.execute("DELETE FROM albums WHERE id = ?", (existing_alb["id"],))
            return []
        if existing_alb:
            alb_id = int(existing_alb["id"])
        else:
            cur = conn.execute(
                "INSERT INTO albums (name, description) VALUES (?, ?)",
                (alb_name, f"All photos & videos featuring {pname}"),
            )
            alb_id = int(cur.lastrowid)
        conn.execute("DELETE FROM album_items WHERE album_id = ?", (alb_id,))
        for mid in media_ids:
            conn.execute(
                "INSERT OR IGNORE INTO album_items (album_id, media_id) VALUES (?, ?)",
                (alb_id, mid),
            )
        return media_ids

    def update_person(self, person_id: int, name: str, relationship: str, notes: str = "") -> bool:
        with self.connect() as conn:
            old_row = conn.execute("SELECT name FROM people WHERE id = ?", (person_id,)).fetchone()
            old_name = str(old_row["name"]) if old_row else ""
            new_name = name.strip() or "Unnamed"
            cur = conn.execute(
                "UPDATE people SET name = ?, relationship = ?, notes = ? WHERE id = ?",
                (new_name, relationship, notes, person_id),
            )
            if cur.rowcount > 0:
                if old_name and old_name.lower() != new_name.lower() and not old_name.startswith("Person "):
                    conn.execute(
                        "DELETE FROM albums WHERE LOWER(name) = LOWER(?)",
                        (f"👤 {old_name}",),
                    )
                mids = self._sync_person_album_exact(conn, person_id)
                self._refresh_fts_for_media_ids(conn, mids)
            return cur.rowcount > 0

    def get_faces_for_media(self, media_id: int) -> list[dict[str, Any]]:
        with self.connect() as conn:
            rows = conn.execute(
                """
                SELECT f.id, f.media_id, f.person_id, f.bbox, f.thumb_path,
                       p.name AS person_name, p.relationship AS relationship
                FROM faces f
                LEFT JOIN people p ON p.id = f.person_id
                WHERE f.media_id = ?
                ORDER BY f.id
                """,
                (media_id,),
            ).fetchall()
            return [
                {
                    "id": r["id"],
                    "media_id": r["media_id"],
                    "person_id": r["person_id"],
                    "bbox": json.loads(r["bbox"]),
                    "thumb_path": r["thumb_path"],
                    "person_name": r["person_name"] or "Unlabeled Face",
                    "relationship": r["relationship"] or "Other",
                }
                for r in rows
            ]

    def _get_or_create_person(
        self, conn: sqlite3.Connection, name: str, relationship: str, cover_thumb: Optional[str] = None
    ) -> int:
        clean_name = name.strip() or "Unnamed"
        existing = conn.execute(
            "SELECT id FROM people WHERE LOWER(name) = LOWER(?) LIMIT 1",
            (clean_name,),
        ).fetchone()
        if existing:
            conn.execute(
                "UPDATE people SET relationship = ? WHERE id = ?",
                (relationship, existing["id"]),
            )
            return int(existing["id"])
        cur = conn.execute(
            "INSERT INTO people (name, relationship, cover_thumb) VALUES (?, ?, ?)",
            (clean_name, relationship, cover_thumb),
        )
        return int(cur.lastrowid)

    def tag_face(self, face_id: int, name: str, relationship: str) -> Optional[int]:
        with self.connect() as conn:
            row = conn.execute(
                "SELECT media_id, person_id, thumb_path FROM faces WHERE id = ?",
                (face_id,),
            ).fetchone()
            if not row:
                return None
            old_pid = row["person_id"]
            media_id = int(row["media_id"])
            person_id = self._get_or_create_person(conn, name, relationship, row["thumb_path"])
            conn.execute("UPDATE faces SET person_id = ? WHERE id = ?", (person_id, face_id))
            if old_pid is not None and old_pid != person_id:
                self._sync_person_album_exact(conn, int(old_pid))
            self._sync_person_album_exact(conn, person_id)
            self._refresh_fts_for_media_ids(conn, [media_id])
            return person_id

    def untag_face_from_media(self, media_id: int, face_id: int) -> bool:
        """Remove an invalid person assignment from a media item (deletes manual tag rows, unlinks auto faces)."""
        with self.connect() as conn:
            row = conn.execute(
                "SELECT id, media_id, person_id, bbox, embedding FROM faces WHERE id = ? AND media_id = ?",
                (face_id, media_id),
            ).fetchone()
            if not row:
                return False
            old_pid = row["person_id"]
            if row["bbox"] == "[]" and row["embedding"] == "[]":
                conn.execute("DELETE FROM faces WHERE id = ?", (face_id,))
            else:
                conn.execute("UPDATE faces SET person_id = NULL WHERE id = ?", (face_id,))
            if old_pid is not None:
                # Also remove from that person's auto-album if they no longer appear in this media
                still_present = conn.execute(
                    "SELECT 1 FROM faces WHERE media_id = ? AND person_id = ? LIMIT 1",
                    (media_id, old_pid),
                ).fetchone()
                if not still_present:
                    p_row = conn.execute("SELECT name FROM people WHERE id = ?", (old_pid,)).fetchone()
                    if p_row:
                        alb_name = f"👤 {p_row['name']}"
                        conn.execute(
                            """
                            DELETE FROM album_items
                            WHERE media_id = ? AND album_id IN (SELECT id FROM albums WHERE LOWER(name) = LOWER(?))
                            """,
                            (media_id, alb_name),
                        )
            self._refresh_fts_for_media_ids(conn, [media_id])
            return True

    def tag_media_person(self, media_id: int, name: str, relationship: str) -> Optional[int]:
        """Tag a person/couple on a media item even if no face crop was auto-detected."""
        with self.connect() as conn:
            media_row = conn.execute("SELECT thumb_path, face_count FROM media WHERE id = ?", (media_id,)).fetchone()
            if not media_row:
                return None
            person_id = self._get_or_create_person(conn, name, relationship, media_row["thumb_path"])
            conn.execute(
                """
                INSERT INTO faces (media_id, person_id, bbox, confidence, embedding, thumb_path)
                VALUES (?, ?, '[]', 1.0, '[]', ?)
                """,
                (media_id, person_id, media_row["thumb_path"]),
            )
            conn.execute(
                "UPDATE media SET face_count = MAX(face_count, 1) WHERE id = ?",
                (media_id,),
            )
            self._refresh_fts_for_media_ids(conn, [media_id])
            return person_id

    def _row_to_media(self, conn: sqlite3.Connection, r: sqlite3.Row) -> MediaItem:
        face_rows = conn.execute(
            """
            SELECT DISTINCT p.id, p.name, p.relationship
            FROM faces f
            JOIN people p ON p.id = f.person_id
            WHERE f.media_id = ?
            """,
            (r["id"],),
        ).fetchall()
        album_rows = conn.execute(
            "SELECT album_id FROM album_items WHERE media_id = ?",
            (r["id"],),
        ).fetchall()
        return MediaItem(
            id=r["id"],
            file_path=r["file_path"],
            file_name=r["file_name"],
            media_type=r["media_type"],
            file_size=r["file_size"],
            sha256=r["sha256"],
            phash=r["phash"],
            width=r["width"],
            height=r["height"],
            duration_sec=r["duration_sec"],
            taken_at=r["taken_at"],
            camera_model=r["camera_model"],
            location_label=r["location_label"] or "Unknown Location",
            gps_lat=r["gps_lat"],
            gps_lon=r["gps_lon"],
            orientation=r["orientation"] or "landscape",
            thumb_path=r["thumb_path"],
            sharpness_score=r["sharpness_score"],
            exposure_score=r["exposure_score"],
            color_score=r["color_score"],
            quality_score=r["quality_score"],
            social_score=r["social_score"],
            is_blurry=bool(r["is_blurry"]),
            has_closed_eyes=bool(r["has_closed_eyes"]),
            is_best_pick=bool(r["is_best_pick"]),
            is_social_pick=bool(r["is_social_pick"]),
            duplicate_group_id=r["duplicate_group_id"],
            is_duplicate_best=bool(r["is_duplicate_best"]),
            event_name=r["event_name"],
            event_confidence=r["event_confidence"],
            ai_caption=r["ai_caption"] or "",
            ai_tags=json.loads(r["ai_tags"] or "[]"),
            social_caption_suggestion=r["social_caption_suggestion"] or "",
            mood=r["mood"] or "",
            face_count=r["face_count"],
            person_ids=[fr["id"] for fr in face_rows],
            person_names=[fr["name"] for fr in face_rows],
            relationship_groups=sorted({fr["relationship"] for fr in face_rows}),
            transcript=r["transcript"] or "",
            scenes_json=json.loads(r["scenes_json"] or "[]"),
            raw_pair_path=r["raw_pair_path"],
            album_ids=[ar["album_id"] for ar in album_rows],
            group_tags=json.loads(r["group_tags"] or "[]") if "group_tags" in r.keys() else [],
        )

    def query_media(
        self,
        *,
        event: Optional[str] = None,
        person_id: Optional[int] = None,
        relationship: Optional[str] = None,
        media_type: Optional[str] = None,
        date: Optional[str] = None,
        location: Optional[str] = None,
        orientation: Optional[str] = None,
        camera: Optional[str] = None,
        album_id: Optional[int] = None,
        only_best: bool = False,
        only_social: bool = False,
        only_duplicates: bool = False,
        only_blurry: bool = False,
        only_needs_review: bool = False,
        search: Optional[str] = None,
        sort_by: str = "taken_at",
        limit: int = 500,
        offset: int = 0,
    ) -> list[MediaItem]:
        clauses: list[str] = []
        params: list[Any] = []

        if event and event != "ALL":
            clauses.append("m.event_name = ?")
            params.append(event)
        if media_type and media_type != "ALL":
            clauses.append("m.media_type = ?")
            params.append(media_type)
        if date and date != "ALL":
            clauses.append("substr(COALESCE(m.taken_at, m.created_at), 1, 10) = ?")
            params.append(date)
        if location and location != "ALL":
            clauses.append("COALESCE(m.location_label, 'Unknown Location') = ?")
            params.append(location)
        if orientation and orientation != "ALL":
            clauses.append("COALESCE(m.orientation, 'landscape') = ?")
            params.append(orientation)
        if camera and camera != "ALL":
            clauses.append("COALESCE(m.camera_model, 'Unknown Camera') = ?")
            params.append(camera)
        if album_id is not None:
            clauses.append("EXISTS (SELECT 1 FROM album_items ai WHERE ai.media_id = m.id AND ai.album_id = ?)")
            params.append(album_id)
        if only_best:
            clauses.append("m.is_best_pick = 1")
        if only_social:
            clauses.append("m.is_social_pick = 1")
        if only_duplicates:
            clauses.append("m.duplicate_group_id IS NOT NULL")
        if only_blurry:
            clauses.append("(m.is_blurry = 1 OR m.has_closed_eyes = 1 OR (m.quality_score > 0 AND m.quality_score < 45.0))")
        if only_needs_review:
            clauses.append("(m.has_closed_eyes = 1 OR m.is_blurry = 1 OR (m.exposure_score > 0 AND m.exposure_score < 42.0))")
        if person_id is not None:
            clauses.append("EXISTS (SELECT 1 FROM faces f WHERE f.media_id = m.id AND f.person_id = ?)")
            params.append(person_id)
        if relationship and relationship != "ALL":
            clauses.append(
                "EXISTS (SELECT 1 FROM faces f JOIN people p ON p.id = f.person_id "
                "WHERE f.media_id = m.id AND p.relationship = ?)"
            )
            params.append(relationship)
        if search:
            tokens = [t.strip().replace('"', '') for t in search.strip().split() if t.strip()]
            if tokens:
                fts_q = " ".join(f'"{t}"*' for t in tokens)
                clauses.append(
                    "m.id IN (SELECT media_id FROM media_fts WHERE media_fts MATCH ?)"
                )
                params.append(fts_q)

        where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        order_map = {
            "taken_at": "COALESCE(m.taken_at, m.created_at) ASC",
            "quality": "m.quality_score DESC",
            "social": "m.social_score DESC",
            "duplicates": "m.duplicate_group_id ASC, m.quality_score DESC",
        }
        order_sql = order_map.get(sort_by, order_map["taken_at"])
        params.extend([limit, max(0, offset)])

        with self.connect() as conn:
            rows = conn.execute(
                f"SELECT m.* FROM media m {where_sql} ORDER BY {order_sql} LIMIT ? OFFSET ?",
                params,
            ).fetchall()
            return self._rows_to_media_batch(conn, rows)

    def get_media_by_id(self, media_id: int) -> Optional[MediaItem]:
        with self.connect() as conn:
            r = conn.execute("SELECT * FROM media WHERE id = ?", (media_id,)).fetchone()
            return self._row_to_media(conn, r) if r else None

    def _rows_to_media_batch(self, conn: sqlite3.Connection, rows: list[sqlite3.Row]) -> list[MediaItem]:
        if not rows:
            return []
        media_ids = [r["id"] for r in rows]
        placeholders = ",".join("?" for _ in media_ids)

        faces_by_media: dict[int, list[sqlite3.Row]] = {}
        for fr in conn.execute(
            f"""
            SELECT DISTINCT f.media_id, p.id, p.name, p.relationship
            FROM faces f
            JOIN people p ON p.id = f.person_id
            WHERE f.media_id IN ({placeholders})
            """,
            media_ids,
        ).fetchall():
            faces_by_media.setdefault(fr["media_id"], []).append(fr)

        albums_by_media: dict[int, list[int]] = {}
        for ar in conn.execute(
            f"SELECT media_id, album_id FROM album_items WHERE media_id IN ({placeholders})",
            media_ids,
        ).fetchall():
            albums_by_media.setdefault(ar["media_id"], []).append(ar["album_id"])

        items: list[MediaItem] = []
        for r in rows:
            face_rows = faces_by_media.get(r["id"], [])
            items.append(MediaItem(
                id=r["id"],
                file_path=r["file_path"],
                file_name=r["file_name"],
                media_type=r["media_type"],
                file_size=r["file_size"],
                sha256=r["sha256"],
                phash=r["phash"],
                width=r["width"],
                height=r["height"],
                duration_sec=r["duration_sec"],
                taken_at=r["taken_at"],
                camera_model=r["camera_model"],
                location_label=r["location_label"] or "Unknown Location",
                gps_lat=r["gps_lat"],
                gps_lon=r["gps_lon"],
                orientation=r["orientation"] or "landscape",
                thumb_path=r["thumb_path"],
                sharpness_score=r["sharpness_score"],
                exposure_score=r["exposure_score"],
                color_score=r["color_score"],
                quality_score=r["quality_score"],
                social_score=r["social_score"],
                is_blurry=bool(r["is_blurry"]),
                has_closed_eyes=bool(r["has_closed_eyes"]),
                is_best_pick=bool(r["is_best_pick"]),
                is_social_pick=bool(r["is_social_pick"]),
                duplicate_group_id=r["duplicate_group_id"],
                is_duplicate_best=bool(r["is_duplicate_best"]),
                event_name=r["event_name"],
                event_confidence=r["event_confidence"],
                ai_caption=r["ai_caption"] or "",
                ai_tags=json.loads(r["ai_tags"] or "[]"),
                social_caption_suggestion=r["social_caption_suggestion"] or "",
                mood=r["mood"] or "",
                face_count=r["face_count"],
                person_ids=[fr["id"] for fr in face_rows],
                person_names=[fr["name"] for fr in face_rows],
                relationship_groups=sorted({fr["relationship"] for fr in face_rows}),
                transcript=r["transcript"] or "",
                scenes_json=json.loads(r["scenes_json"] or "[]"),
                raw_pair_path=r["raw_pair_path"],
                album_ids=albums_by_media.get(r["id"], []),
                group_tags=json.loads(r["group_tags"] or "[]") if "group_tags" in r.keys() else [],
            ))
        return items

    def delete_media_items(self, media_ids: list[int]) -> list[MediaItem]:
        if not media_ids:
            return []
        placeholders = ",".join("?" for _ in media_ids)
        with self.connect() as conn:
            rows = conn.execute(
                f"SELECT * FROM media WHERE id IN ({placeholders})",
                media_ids,
            ).fetchall()
            items = self._rows_to_media_batch(conn, rows)
            conn.execute(f"DELETE FROM media_fts WHERE media_id IN ({placeholders})", media_ids)
            conn.execute(f"DELETE FROM media WHERE id IN ({placeholders})", media_ids)
            return items

    def set_media_group_tags(self, media_id: int, tags: list[str]) -> bool:
        clean = list(dict.fromkeys(t.strip() for t in tags if t.strip()))
        with self.connect() as conn:
            cur = conn.execute(
                "UPDATE media SET group_tags = ? WHERE id = ?",
                (json.dumps(clean), media_id),
            )
            if cur.rowcount > 0:
                self._refresh_fts_for_media_ids(conn, [media_id])
            return cur.rowcount > 0

    def reset_index(self, keep_faces: bool = False) -> dict[str, int]:
        """Clear indexed data without touching files on disk. Optionally preserves face & person name details."""
        with self.connect() as conn:
            faces = conn.execute("SELECT COUNT(*) FROM faces").fetchone()[0]
            people = conn.execute("SELECT COUNT(*) FROM people").fetchone()[0]
            media = conn.execute("SELECT COUNT(*) FROM media").fetchone()[0]
            conn.execute("DELETE FROM media_fts")
            conn.execute("DELETE FROM album_items")
            conn.execute("DELETE FROM albums")
            if keep_faces:
                # Reset scoring/duplicate/event state while keeping media IDs, faces, and named people
                conn.execute(
                    """
                    UPDATE media SET
                        sharpness_score = 0.0, exposure_score = 0.0, color_score = 0.0,
                        quality_score = 0.0, social_score = 0.0,
                        is_blurry = 0, has_closed_eyes = 0, is_best_pick = 0, is_social_pick = 0,
                        duplicate_group_id = NULL, is_duplicate_best = 1
                    """
                )
                return {"media_cleared": 0, "faces_cleared": 0, "people_cleared": 0, "faces_kept": faces, "people_kept": people}
            conn.execute("DELETE FROM faces")
            conn.execute("DELETE FROM people")
            conn.execute("DELETE FROM media")
            return {"media_cleared": media, "faces_cleared": faces, "people_cleared": people}

    # --- Custom Albums ---
    def create_album(self, name: str, description: str = "") -> Album:
        clean = name.strip() or "Untitled Album"
        with self.connect() as conn:
            existing = conn.execute(
                "SELECT id, name, description FROM albums WHERE LOWER(name) = LOWER(?)",
                (clean,),
            ).fetchone()
            if existing:
                return Album(id=existing["id"], name=existing["name"], description=existing["description"] or "")
            cur = conn.execute(
                "INSERT INTO albums (name, description) VALUES (?, ?)",
                (clean, description),
            )
            return Album(id=int(cur.lastrowid), name=clean, description=description)

    def list_albums(self) -> list[Album]:
        with self.connect() as conn:
            rows = conn.execute(
                """
                SELECT a.id, a.name, a.description,
                       COUNT(ai.media_id) AS item_count,
                       (SELECT m.thumb_path FROM album_items ai2
                        JOIN media m ON m.id = ai2.media_id
                        WHERE ai2.album_id = a.id LIMIT 1) AS cover_thumb
                FROM albums a
                LEFT JOIN album_items ai ON ai.album_id = a.id
                GROUP BY a.id
                ORDER BY a.id DESC
                """
            ).fetchall()
            return [
                Album(
                    id=r["id"],
                    name=r["name"],
                    description=r["description"] or "",
                    item_count=r["item_count"],
                    cover_thumb=r["cover_thumb"],
                )
                for r in rows
            ]

    def get_album(self, album_id: int) -> Optional[Album]:
        with self.connect() as conn:
            r = conn.execute("SELECT id, name, description FROM albums WHERE id = ?", (album_id,)).fetchone()
            if not r:
                return None
            cnt = conn.execute("SELECT COUNT(*) FROM album_items WHERE album_id = ?", (album_id,)).fetchone()[0]
            return Album(id=r["id"], name=r["name"], description=r["description"] or "", item_count=cnt)

    def delete_album(self, album_id: int) -> bool:
        with self.connect() as conn:
            cur = conn.execute("DELETE FROM albums WHERE id = ?", (album_id,))
            return cur.rowcount > 0

    def add_items_to_album(self, album_id: int, media_ids: list[int]) -> int:
        if not media_ids:
            return 0
        with self.connect() as conn:
            added = 0
            for mid in media_ids:
                cur = conn.execute(
                    "INSERT OR IGNORE INTO album_items (album_id, media_id) VALUES (?, ?)",
                    (album_id, mid),
                )
                added += cur.rowcount
            return added

    def remove_item_from_album(self, album_id: int, media_id: int) -> bool:
        with self.connect() as conn:
            cur = conn.execute(
                "DELETE FROM album_items WHERE album_id = ? AND media_id = ?",
                (album_id, media_id),
            )
            return cur.rowcount > 0

    # --- People Merge & Couple Co-occurrence ---
    def merge_people(self, source_person_id: int, target_person_id: int) -> bool:
        if source_person_id == target_person_id:
            return False
        with self.connect() as conn:
            src_row = conn.execute("SELECT name FROM people WHERE id = ?", (source_person_id,)).fetchone()
            mids = [
                r["media_id"]
                for r in conn.execute("SELECT DISTINCT media_id FROM faces WHERE person_id = ?", (source_person_id,)).fetchall()
            ]
            conn.execute(
                "UPDATE faces SET person_id = ? WHERE person_id = ?",
                (target_person_id, source_person_id),
            )
            cur = conn.execute("DELETE FROM people WHERE id = ?", (source_person_id,))
            if src_row and not str(src_row["name"]).startswith("Person "):
                conn.execute(
                    "DELETE FROM albums WHERE LOWER(name) = LOWER(?)",
                    (f"👤 {src_row['name']}",),
                )
            self._sync_person_album_exact(conn, target_person_id)
            if mids:
                self._refresh_fts_for_media_ids(conn, mids)
            return cur.rowcount > 0

    def get_frequent_couples(self, min_shared: int = 2) -> list[dict[str, Any]]:
        with self.connect() as conn:
            rows = conn.execute(
                """
                SELECT f1.person_id AS p1_id, p1.name AS p1_name,
                       f2.person_id AS p2_id, p2.name AS p2_name,
                       COUNT(DISTINCT f1.media_id) AS shared_count
                FROM faces f1
                JOIN faces f2 ON f1.media_id = f2.media_id AND f1.person_id < f2.person_id
                JOIN people p1 ON p1.id = f1.person_id
                JOIN people p2 ON p2.id = f2.person_id
                WHERE f1.person_id IS NOT NULL AND f2.person_id IS NOT NULL
                GROUP BY f1.person_id, f2.person_id
                HAVING shared_count >= ?
                ORDER BY shared_count DESC
                LIMIT 20
                """,
                (min_shared,),
            ).fetchall()
            return [
                {
                    "person_1_id": r["p1_id"],
                    "person_1_name": r["p1_name"],
                    "person_2_id": r["p2_id"],
                    "person_2_name": r["p2_name"],
                    "shared_count": r["shared_count"],
                }
                for r in rows
            ]

    def get_stats(self) -> dict[str, Any]:
        with self.connect() as conn:
            total = conn.execute("SELECT COUNT(*) FROM media").fetchone()[0]
            photos = conn.execute("SELECT COUNT(*) FROM media WHERE media_type='photo'").fetchone()[0]
            videos = conn.execute("SELECT COUNT(*) FROM media WHERE media_type='video'").fetchone()[0]
            best_picks = conn.execute("SELECT COUNT(*) FROM media WHERE is_best_pick=1").fetchone()[0]
            social_picks = conn.execute("SELECT COUNT(*) FROM media WHERE is_social_pick=1").fetchone()[0]
            blurry_count = conn.execute(
                "SELECT COUNT(*) FROM media WHERE is_blurry=1 OR has_closed_eyes=1 OR (quality_score > 0 AND quality_score < 45.0)"
            ).fetchone()[0]
            needs_review_count = conn.execute(
                "SELECT COUNT(*) FROM media WHERE has_closed_eyes=1 OR is_blurry=1 OR (exposure_score > 0 AND exposure_score < 42.0)"
            ).fetchone()[0]
            duplicates = conn.execute(
                "SELECT COUNT(*) FROM media WHERE duplicate_group_id IS NOT NULL AND is_duplicate_best=0"
            ).fetchone()[0]
            dup_groups = conn.execute(
                "SELECT COUNT(DISTINCT duplicate_group_id) FROM media WHERE duplicate_group_id IS NOT NULL"
            ).fetchone()[0]
            people_count = conn.execute("SELECT COUNT(*) FROM people").fetchone()[0]
            events = conn.execute(
                "SELECT event_name, COUNT(*) as cnt FROM media GROUP BY event_name ORDER BY cnt DESC"
            ).fetchall()
            dates = conn.execute(
                "SELECT substr(COALESCE(taken_at, created_at), 1, 10) as d, COUNT(*) as cnt "
                "FROM media GROUP BY d ORDER BY d DESC"
            ).fetchall()
            locations = conn.execute(
                "SELECT COALESCE(location_label, 'Unknown Location') as loc, COUNT(*) as cnt "
                "FROM media GROUP BY loc ORDER BY cnt DESC"
            ).fetchall()
            cameras = conn.execute(
                "SELECT COALESCE(camera_model, 'Unknown Camera') as cam, COUNT(*) as cnt "
                "FROM media GROUP BY cam ORDER BY cnt DESC"
            ).fetchall()
            orientations = conn.execute(
                "SELECT COALESCE(orientation, 'landscape') as ori, COUNT(*) as cnt "
                "FROM media GROUP BY ori ORDER BY cnt DESC"
            ).fetchall()
            return {
                "total": total,
                "photos": photos,
                "videos": videos,
                "best_picks": best_picks,
                "social_picks": social_picks,
                "blurry_count": blurry_count,
                "needs_review_count": needs_review_count,
                "redundant_duplicates": duplicates,
                "duplicate_groups": dup_groups,
                "people_count": people_count,
                "events": [{"name": r["event_name"], "count": r["cnt"]} for r in events],
                "dates": [{"name": r["d"], "count": r["cnt"]} for r in dates if r["d"]],
                "locations": [{"name": r["loc"], "count": r["cnt"]} for r in locations],
                "cameras": [{"name": r["cam"], "count": r["cnt"]} for r in cameras],
                "orientations": [{"name": r["ori"], "count": r["cnt"]} for r in orientations],
            }
