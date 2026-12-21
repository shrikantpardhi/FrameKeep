"""API tests for the FastAPI web backend."""

from __future__ import annotations

import shutil
import tempfile
import unittest
from pathlib import Path

from fastapi.testclient import TestClient

from organizer.config import OrganizerConfig
from organizer.web.app import create_app


class ApiTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp(prefix="organizer_api_test_"))
        self.cfg = OrganizerConfig(data_dir=self.tmp / "data", use_vlm=False)
        self.app = create_app(self.cfg)
        self.client = TestClient(self.app)

    def tearDown(self) -> None:
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_root_and_meta_endpoints(self) -> None:
        r_root = self.client.get("/")
        self.assertEqual(r_root.status_code, 200)
        self.assertIn("FrameKeep", r_root.text)

        r_meta = self.client.get("/api/config/meta")
        self.assertEqual(r_meta.status_code, 200)
        data = r_meta.json()
        self.assertIn("Travel & Vacation", data["events"])
        self.assertIn("Couple", data["relationships"])

        r_stats = self.client.get("/api/stats")
        self.assertEqual(r_stats.status_code, 200)
        self.assertEqual(r_stats.json()["total"], 0)

        r_ask = self.client.post("/api/curator/ask", json={"query": "Best Haldi photos for Instagram"})
        self.assertEqual(r_ask.status_code, 200)
        self.assertIn("answer", r_ask.json())

        r_blurry = self.client.get("/api/media?only_blurry=true&orientation=portrait&location=Unknown%20Location")
        self.assertEqual(r_blurry.status_code, 200)

        r_del = self.client.post("/api/media/delete", json={"media_ids": [], "delete_mode": "trash"})
        self.assertEqual(r_del.status_code, 200)
        self.assertEqual(r_del.json()["deleted_from_index"], 0)

        r_fs = self.client.get("/api/fs/list")
        self.assertEqual(r_fs.status_code, 200)
        self.assertIn("folders", r_fs.json())

        r_reset = self.client.post("/api/reset")
        self.assertEqual(r_reset.status_code, 200)
        self.assertTrue(r_reset.json()["reset"])

        # Albums CRUD
        r_alb = self.client.post("/api/albums", json={"name": "Reels Picks", "description": "Best 9:16"})
        self.assertEqual(r_alb.status_code, 200)
        album_id = r_alb.json()["album"]["id"]
        self.assertEqual(self.client.get("/api/albums").json()["albums"][0]["name"], "Reels Picks")
        self.assertEqual(self.client.delete(f"/api/albums/{album_id}").status_code, 200)

        # Couples, Map & Watch status endpoints
        r_couples = self.client.get("/api/people/couples")
        self.assertEqual(r_couples.status_code, 200)
        self.assertIn("couples", r_couples.json())

        r_map = self.client.get("/api/map/points")
        self.assertEqual(r_map.status_code, 200)
        self.assertIn("points", r_map.json())

        r_watch = self.client.get("/api/watch/status")
        self.assertEqual(r_watch.status_code, 200)
        self.assertFalse(r_watch.json()["watching"])

        r_faces = self.client.get("/api/faces/overview")
        self.assertEqual(r_faces.status_code, 200)
        self.assertIn("faces", r_faces.json())

        r_cd = self.client.get("/api/cleanup/preview?target=duplicates")
        self.assertEqual(r_cd.status_code, 200)
        self.assertIn("total_mb", r_cd.json())

        r_cb = self.client.get("/api/cleanup/preview?target=blurry")
        self.assertEqual(r_cb.status_code, 200)
        self.assertIn("count", r_cb.json())

        # Settings API (including masked API key handling)
        r_set = self.client.post(
            "/api/settings",
            json={"llm_provider": "openai", "api_key": "sk-test-1234567890", "api_vision_model": "gpt-4o-mini"},
        )
        self.assertEqual(r_set.status_code, 200)
        self.assertTrue(r_set.json()["settings"]["api_key_set"])
        self.assertNotIn("123456", r_set.json()["settings"]["api_key_masked"])


if __name__ == "__main__":
    unittest.main()
