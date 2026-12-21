"""Vision-Language Understanding Agent: Ollama VLM (Qwen2.5-VL / LLaVA) + CLIP/Heuristic fallback."""

from __future__ import annotations

import base64
from concurrent.futures import ThreadPoolExecutor, as_completed
import json
import re
from pathlib import Path
from typing import Any, Optional

import httpx

from organizer.agents.base import AgentContext, BaseAgent
from organizer.models import MediaItem


class VisionAgent(BaseAgent):
    """Understands events, scenes, mood, tags, and generates social media captions locally."""

    name = "VisionAgent"

    def __init__(self) -> None:
        self._ollama_model: Optional[str] = None
        self._clip_model: Any = None
        self._clip_processor: Any = None

    def _detect_ollama_vision_model(self, base_url: str, preferred: str) -> Optional[str]:
        try:
            resp = httpx.get(f"{base_url}/api/tags", timeout=3.0)
            if resp.status_code != 200:
                return None
            models = [m.get("name", "") for m in resp.json().get("models", [])]
            if preferred in models:
                return preferred
            for candidate in models:
                low = candidate.lower()
                if any(k in low for k in ("vl", "vision", "llava", "minicpm-v", "moondream")):
                    return candidate
        except Exception:
            return None
        return None

    def run(self, ctx: AgentContext) -> None:
        items = ctx.media_items
        total = len(items)
        if total == 0:
            return

        provider = (ctx.config.llm_provider or "ollama").lower()
        use_api_llm = bool(ctx.use_vlm and provider in ("openai", "gemini", "custom") and ctx.config.api_key)

        if ctx.use_vlm and provider == "ollama":
            self._ollama_model = self._detect_ollama_vision_model(
                ctx.config.ollama_url, ctx.config.ollama_vision_model
            )

        if use_api_llm:
            ctx.report(self.name, 0, total, f"Using API VLM: {provider} ({ctx.config.api_vision_model})")
        elif self._ollama_model:
            ctx.report(self.name, 0, total, f"Using local Ollama VLM: {self._ollama_model}")
        else:
            ctx.report(
                self.name,
                0,
                total,
                "Vision LLM not active; using dynamic folder, date & metadata heuristics",
            )

        # Only call the heavy VLM on duplicate keepers (CuratorAgent propagates to burst members)
        def _process_one(item: MediaItem) -> MediaItem:
            img_for_vision = self._pick_image_for_vision(item, ctx)
            if use_api_llm and item.is_duplicate_best and img_for_vision and img_for_vision.exists():
                self._analyze_with_openai_compat(item, img_for_vision, ctx)
            elif self._ollama_model and item.is_duplicate_best and img_for_vision and img_for_vision.exists():
                self._analyze_with_ollama(item, img_for_vision, ctx)
            else:
                self._analyze_with_dynamic_context(item, ctx)
            return item

        workers = 3 if self._ollama_model else 8
        done = 0
        with ThreadPoolExecutor(max_workers=workers) as pool:
            futures = [pool.submit(_process_one, it) for it in items]
            for fut in as_completed(futures):
                if ctx.should_stop():
                    ctx.report(self.name, done, total, "Stopped by user")
                    pool.shutdown(wait=False, cancel_futures=True)
                    ctx.db.upsert_media_batch(items)
                    return
                it = fut.result()
                done += 1
                if done % 25 == 0 or done == total:
                    ctx.report(self.name, done, total, f"Understood {done}/{total}: {it.event_name}")

        ctx.db.upsert_media_batch(items)

    @staticmethod
    def _pick_image_for_vision(item: MediaItem, ctx: AgentContext) -> Optional[Path]:
        if item.thumb_path and Path(item.thumb_path).exists():
            return Path(item.thumb_path)
        kfs = ctx.keyframes_map.get(item.file_path, [])
        if kfs and Path(kfs[0]).exists():
            return Path(kfs[0])
        p = Path(item.file_path)
        return p if item.media_type == "photo" and p.exists() else None

    def _analyze_with_ollama(self, item: MediaItem, img_path: Path, ctx: AgentContext) -> None:
        folder_hint = self._extract_folder_event(item, ctx)
        prompt = (
            "You are an expert personal, family, travel, and event media archivist. Analyze this image.\n"
            f"Folder/input context hint: '{folder_hint}'.\n"
            "Infer a concise, natural event or album name dynamically from what you see and the context "
            "(2-4 words, e.g., 'Goa Beach Trip', 'Birthday Party', 'Haldi Ceremony', 'Mountain Hike', 'Couple Portrait', 'Family Dinner').\n"
            "Return ONLY valid JSON with keys:\n"
            '{"event_name": str, "confidence": float (0-1), "caption": str, '
            '"tags": [str], "mood": str, "social_caption": str}'
        )
        try:
            img_b64 = base64.b64encode(img_path.read_bytes()).decode("utf-8")
            payload = {
                "model": self._ollama_model,
                "messages": [{"role": "user", "content": prompt, "images": [img_b64]}],
                "stream": False,
                "options": {"temperature": 0.2},
            }
            resp = httpx.post(f"{ctx.config.ollama_url}/api/chat", json=payload, timeout=45.0)
            resp.raise_for_status()
            content = resp.json()["message"]["content"]
            cleaned = content.replace("```json", "").replace("```", "").strip()
            data = json.loads(cleaned)

            ev = str(data.get("event_name", "")).strip()
            item.event_name = ev[:48] if ev else folder_hint
            item.event_confidence = float(data.get("confidence", 0.85))
            item.ai_caption = str(data.get("caption", "")).strip()
            item.ai_tags = [str(t) for t in data.get("tags", [])][:10]
            item.mood = str(data.get("mood", "")).strip()
            item.social_caption_suggestion = str(data.get("social_caption", "")).strip()
            return
        except Exception:
            self._analyze_with_dynamic_context(item, ctx)

    def _analyze_with_openai_compat(self, item: MediaItem, img_path: Path, ctx: AgentContext) -> None:
        """Analyze image using OpenAI, Gemini (OpenAI-compat endpoint), or custom base URL."""
        folder_hint = self._extract_folder_event(item, ctx)
        prompt = (
            "Analyze this photo/video frame for a local media organizer. "
            f"Folder context hint: '{folder_hint}'. "
            "Return ONLY valid JSON with keys: "
            '{"event_name": str, "confidence": float, "caption": str, '
            '"tags": [str], "mood": str, "social_caption": str}'
        )
        provider = ctx.config.llm_provider.lower()
        base_url = ctx.config.api_base_url.strip().rstrip("/")
        if not base_url:
            if provider == "gemini":
                base_url = "https://generativelanguage.googleapis.com/v1beta/openai"
            else:
                base_url = "https://api.openai.com/v1"
        try:
            img_b64 = base64.b64encode(img_path.read_bytes()).decode("utf-8")
            payload = {
                "model": ctx.config.api_vision_model or "gpt-4o-mini",
                "messages": [{
                    "role": "user",
                    "content": [
                        {"type": "text", "text": prompt},
                        {"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{img_b64}"}},
                    ],
                }],
                "temperature": 0.2,
            }
            headers = {"Authorization": f"Bearer {ctx.config.api_key}", "Content-Type": "application/json"}
            resp = httpx.post(f"{base_url}/chat/completions", json=payload, headers=headers, timeout=45.0)
            resp.raise_for_status()
            content = resp.json()["choices"][0]["message"]["content"]
            cleaned = content.replace("```json", "").replace("```", "").strip()
            data = json.loads(cleaned)
            ev = str(data.get("event_name", "")).strip()
            item.event_name = ev[:48] if ev else folder_hint
            item.event_confidence = float(data.get("confidence", 0.9))
            item.ai_caption = str(data.get("caption", "")).strip()
            item.ai_tags = [str(t) for t in data.get("tags", [])][:10]
            item.mood = str(data.get("mood", "")).strip()
            item.social_caption_suggestion = str(data.get("social_caption", "")).strip()
        except Exception:
            self._analyze_with_dynamic_context(item, ctx)

    @staticmethod
    def _extract_folder_event(item: MediaItem, ctx: AgentContext) -> str:
        """Derive a clean, dynamic event name from the input folder hierarchy or date."""
        generic_dirs = {
            "dcim", "camera", "photos", "videos", "pictures", "media", "raw",
            "jpg", "jpeg", "png", "mp4", "edited", "final", "export", "all",
            "100apple", "100andro", "new folder", "untitled folder",
        }
        src_root = Path(ctx.source_folder).resolve()
        file_p = Path(item.file_path).resolve()
        try:
            rel_parts = list(file_p.relative_to(src_root).parts[:-1])
        except ValueError:
            rel_parts = []

        # Pick the most specific non-generic subfolder name, else the root folder name
        candidates = [p for p in rel_parts if p.lower() not in generic_dirs]
        raw_label = candidates[-1] if candidates else src_root.name
        if raw_label.lower() in generic_dirs or not raw_label:
            if item.taken_at and len(item.taken_at) >= 10:
                return f"Event {item.taken_at[:10]}"
            return "General Media"

        cleaned = re.sub(r"[_\-]+", " ", raw_label).strip()
        return " ".join(w.capitalize() if w.islower() else w for w in cleaned.split())[:48]

    def _analyze_with_dynamic_context(self, item: MediaItem, ctx: AgentContext) -> None:
        """Dynamic event & tag inference from input folder structure, faces, and metadata."""
        event_name = self._extract_folder_event(item, ctx)
        item.event_name = event_name
        item.event_confidence = 0.7

        tags = [w.lower() for w in event_name.split()[:3]] + [item.media_type]
        if item.face_count > 0:
            tags.append(f"{item.face_count}_faces")
        if item.is_social_pick:
            tags.append("social_ready")
        item.ai_tags = list(dict.fromkeys(tags))[:8]
        if not item.ai_caption:
            item.ai_caption = f"{event_name} {item.media_type} ({item.face_count} face(s) detected)"
        if not item.social_caption_suggestion and item.is_social_pick:
            item.social_caption_suggestion = f"Great moment from {event_name} ✨"
        if not item.mood:
            item.mood = "Joyful" if item.face_count > 0 else "Scenic / Candid"
