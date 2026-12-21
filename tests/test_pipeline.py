"""End-to-end tests for the 5-agent local wedding media organizer pipeline."""

from __future__ import annotations

import shutil
import tempfile
import unittest
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw

from organizer.config import OrganizerConfig
from organizer.db import Database
from organizer.models import ExportRequest
from organizer.pipeline import run_organization_pipeline
from organizer.services.exporter import execute_export


def _make_sharp_image(path: Path, color: tuple[int, int, int]) -> None:
    img = Image.new("RGB", (600, 750), color)
    draw = ImageDraw.Draw(img)
    for i in range(0, 600, 30):
        draw.line([(i, 0), (i, 750)], fill=(255, 255, 255), width=2)
    draw.rectangle([150, 200, 450, 500], fill=(240, 200, 60), outline=(20, 20, 20), width=4)
    img.save(path, "JPEG", quality=95)


def _make_blurry_image(path: Path, color: tuple[int, int, int]) -> None:
    arr = np.full((300, 300, 3), color, dtype=np.uint8)
    Image.fromarray(arr).save(path, "JPEG", quality=90)


class PipelineTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp(prefix="organizer_test_"))
        self.photos_dir = self.tmp / "wedding_raw"
        self.haldi_dir = self.photos_dir / "Haldi_Ceremony"
        self.sangeet_dir = self.photos_dir / "Sangeet_Night"
        self.haldi_dir.mkdir(parents=True)
        self.sangeet_dir.mkdir(parents=True)

        # Sharp Haldi photo + exact duplicate
        _make_sharp_image(self.haldi_dir / "haldi_01.jpg", (230, 180, 30))
        shutil.copy2(self.haldi_dir / "haldi_01.jpg", self.haldi_dir / "haldi_01_copy.jpg")

        # Blurry Sangeet photo
        _make_blurry_image(self.sangeet_dir / "sangeet_blurry.jpg", (40, 40, 70))

        # Sharp Sangeet photo
        _make_sharp_image(self.sangeet_dir / "sangeet_best.jpg", (180, 50, 160))

        self.cfg = OrganizerConfig(data_dir=self.tmp / "data", use_vlm=False, use_clip_fallback=False)

    def tearDown(self) -> None:
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_full_pipeline_duplicates_events_and_export(self) -> None:
        result = run_organization_pipeline(
            str(self.photos_dir),
            config=self.cfg,
            use_vlm=False,
        )
        stats = result["stats"]
        self.assertEqual(stats["total"], 4)
        self.assertEqual(stats["photos"], 4)
        self.assertGreaterEqual(stats["duplicate_groups"], 1)
        self.assertGreaterEqual(stats["redundant_duplicates"], 1)

        db = Database(self.cfg.db_path)
        haldi_items = db.query_media(event="Haldi Ceremony")
        self.assertEqual(len(haldi_items), 2)

        # Verify default albums were auto-generated
        albums = db.list_albums()
        album_names = {a.name for a in albums}
        self.assertIn("Haldi Ceremony", album_names)
        self.assertIn("★ Best for Social Media", album_names)

        social_items = db.query_media(only_social=True)
        self.assertGreaterEqual(len(social_items), 1)
        for it in social_items:
            self.assertFalse(it.is_blurry)
            self.assertTrue(it.is_duplicate_best)

        # Dry-run export
        export_dir = self.tmp / "organized_out"
        dry = execute_export(
            db,
            ExportRequest(destination_dir=str(export_dir), dry_run=True, only_best_non_duplicates=True),
        )
        self.assertTrue(dry["dry_run"])
        self.assertEqual(dry["planned_count"], 3)  # 4 minus 1 redundant duplicate

        # Verify FTS5 search
        fts_hits = db.query_media(search="Haldi")
        self.assertGreaterEqual(len(fts_hits), 2)

        # Real copy export with XMP sidecars
        real = execute_export(
            db,
            ExportRequest(
                destination_dir=str(export_dir),
                dry_run=False,
                only_best_non_duplicates=True,
                include_xmp=True,
            ),
        )
        self.assertEqual(real["executed_count"], 3)
        self.assertTrue(export_dir.exists())
        xmp_files = list(export_dir.rglob("*.xmp"))
        self.assertEqual(len(xmp_files), 3)
        xmp_text = xmp_files[0].read_text(encoding="utf-8")
        self.assertIn("xmp:Rating", xmp_text)
        self.assertIn("xmlns:mwg-rs", xmp_text)

    def test_reindex_named_face_across_library(self) -> None:
        from organizer.models import FaceRecord, MediaItem
        db = Database(self.cfg.db_path)
        m1 = db.upsert_media(MediaItem(file_path=str(self.tmp / "p1.jpg"), file_name="p1.jpg", media_type="photo"))
        m2 = db.upsert_media(MediaItem(file_path=str(self.tmp / "p2.jpg"), file_name="p2.jpg", media_type="photo"))
        vec = [0.1] * 64
        vec[0] = 0.9
        f1 = db.insert_face(FaceRecord(media_id=m1, bbox=[10, 10, 50, 50], embedding=vec))
        db.insert_face(FaceRecord(media_id=m2, bbox=[12, 12, 52, 52], embedding=vec))

        pid = db.tag_face(f1, "Rahul", "Couple")
        self.assertIsNotNone(pid)
        res = db.reindex_person_across_library(pid)
        self.assertEqual(res["matched_faces"], 1)
        self.assertEqual(res["media_count"], 2)

        fts_hits = db.query_media(search="Rahul")
        self.assertEqual(len(fts_hits), 2)
        album_names = {a.name for a in db.list_albums()}
        self.assertIn("👤 Rahul", album_names)


if __name__ == "__main__":
    unittest.main()
