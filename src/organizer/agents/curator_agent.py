"""Curator Agent: timeline event smoothing, relationship enrichment, and natural-language Q&A."""

from __future__ import annotations

from typing import Any

import httpx

from organizer.agents.base import AgentContext, BaseAgent
from organizer.config import OrganizerConfig
from organizer.db import Database
from organizer.models import MediaItem


class CuratorAgent(BaseAgent):
    """Synthesizes multi-agent signals (timeline + faces + vision) into cohesive albums."""

    name = "CuratorAgent"

    def run(self, ctx: AgentContext) -> None:
        items = ctx.media_items
        total = len(items)
        if total == 0:
            return

        # Propagate event labels across duplicate/burst groups to keep bursts consistent
        by_dup: dict[int, list[MediaItem]] = {}
        for item in items:
            if item.duplicate_group_id is not None:
                by_dup.setdefault(item.duplicate_group_id, []).append(item)

        updated_members: list[MediaItem] = []
        for _, group in by_dup.items():
            best = max(group, key=lambda it: it.event_confidence)
            if best.event_name != "Other / Uncategorized":
                for member in group:
                    member.event_name = best.event_name
                    if member.id is not None:
                        updated_members.append(member)
        if updated_members:
            ctx.db.upsert_media_batch(updated_members)

        # Auto-generate default albums from scanned resources
        self._generate_default_albums(items, ctx)

        ctx.report(self.name, total, total, "Curated albums, duplicate picks, and social media highlights")

    @staticmethod
    def _generate_default_albums(items: list[MediaItem], ctx: AgentContext) -> None:
        by_event: dict[str, list[int]] = {}
        by_location: dict[str, list[int]] = {}
        social_ids: list[int] = []
        best_ids: list[int] = []
        portrait_ids: list[int] = []
        lightroom_ids: list[int] = []
        review_ids: list[int] = []

        for it in items:
            if it.id is None:
                continue
            if it.event_name and it.event_name != "Other / Uncategorized":
                by_event.setdefault(it.event_name, []).append(it.id)
            if it.location_label and it.location_label != "Unknown Location":
                by_location.setdefault(it.location_label, []).append(it.id)
            if it.is_social_pick:
                social_ids.append(it.id)
            if it.is_best_pick:
                best_ids.append(it.id)
            if it.orientation == "portrait" and it.is_duplicate_best:
                portrait_ids.append(it.id)
            if "ready_for_lightroom" in it.ai_tags and it.is_duplicate_best and not it.is_blurry:
                lightroom_ids.append(it.id)
            if it.has_closed_eyes or it.is_blurry or (0.0 < it.exposure_score < 42.0):
                review_ids.append(it.id)

        for ev_name, ids in by_event.items():
            alb = ctx.db.create_album(ev_name, f"Auto-generated album for {ev_name}")
            if alb.id is not None:
                ctx.db.add_items_to_album(alb.id, ids)

        for loc_name, ids in by_location.items():
            alb = ctx.db.create_album(f"📍 {loc_name}", f"Captured at {loc_name}")
            if alb.id is not None:
                ctx.db.add_items_to_album(alb.id, ids)

        if social_ids:
            alb = ctx.db.create_album("★ Best for Social Media", "Top vibrant & sharp picks for Instagram/Reels")
            if alb.id is not None:
                ctx.db.add_items_to_album(alb.id, social_ids)

        if best_ids:
            alb = ctx.db.create_album("✓ Best Picks", "Sharpest non-duplicate highlights")
            if alb.id is not None:
                ctx.db.add_items_to_album(alb.id, best_ids)

        if portrait_ids:
            alb = ctx.db.create_album("📱 Portrait & Reels", "Vertical 9:16 / 4:5 creator assets")
            if alb.id is not None:
                ctx.db.add_items_to_album(alb.id, portrait_ids)

        if lightroom_ids:
            alb = ctx.db.create_album(
                "🎨 Ready for Lightroom (RAW / Flat)",
                "Sharp, well-exposed RAW/LOG/flat assets ready for color grading",
            )
            if alb.id is not None:
                ctx.db.add_items_to_album(alb.id, lightroom_ids)

        if review_ids:
            alb = ctx.db.create_album(
                "⚠️ Needs Review / Closed Eyes",
                "Closed eyes, blurry, or poorly visible images to review and delete",
            )
            if alb.id is not None:
                ctx.db.add_items_to_album(alb.id, review_ids)


def answer_curator_query(query: str, db: Database, config: OrganizerConfig) -> dict[str, Any]:
    """
    Answers natural-language queries about the user's photo/video library.
    Matches filters (best, social, duplicates, event, person, relationship) and optionally
    summarizes with local Ollama if available.
    """
    q = query.lower().strip()
    only_best = any(k in q for k in ("best", "top", "sharpest", "highlight", "keeper"))
    only_social = any(k in q for k in ("social", "instagram", "reel", "story", "post", "insta"))
    only_dups = any(k in q for k in ("duplicate", "similar", "burst", "cleanup", "redundant"))
    media_type = "video" if "video" in q or "reel" in q else ("photo" if "photo" in q else None)

    matched_event = None
    stats = db.get_stats()
    for ev in stats.get("events", []):
        ev_name = ev["name"]
        if ev_name.lower() in q or ev_name.lower().split(" ")[0] in q:
            matched_event = ev_name
            break

    matched_location = None
    for loc in stats.get("locations", []):
        loc_name = loc["name"]
        if loc_name != "Unknown Location" and loc_name.lower().split(",")[0] in q:
            matched_location = loc_name
            break

    matched_orientation = None
    if any(k in q for k in ("portrait", "vertical", "reels", "story")):
        matched_orientation = "portrait"
    elif any(k in q for k in ("landscape", "horizontal", "youtube", "wide")):
        matched_orientation = "landscape"
    elif "square" in q:
        matched_orientation = "square"

    matched_album_id = None
    for alb in db.list_albums():
        if alb.name.lower() in q:
            matched_album_id = alb.id
            break

    matched_person_id = None
    matched_person_name = None
    for person in db.list_people():
        if person.name.lower() in q:
            matched_person_id = person.id
            matched_person_name = person.name
            break

    matched_rel = None
    for rel in ("Couple", "Partner / Spouse", "Family", "Close Family", "Friend", "Child", "Elder", "Colleague", "Bride", "Groom"):
        if rel.lower() in q or (rel == "Friend" and "friends" in q):
            matched_rel = rel
            break

    # Fall back to FTS5 keyword search if no structured filters matched
    fts_search = None
    if not any([matched_event, matched_location, matched_orientation, matched_album_id, matched_person_id, matched_rel, only_best, only_social, only_dups, media_type]):
        stop_words = {"show", "find", "me", "the", "all", "my", "photos", "videos", "for", "with", "in", "of", "from"}
        tokens = [w for w in q.split() if w not in stop_words and len(w) > 2]
        if tokens:
            fts_search = " ".join(tokens[:4])

    results = db.query_media(
        event=matched_event,
        person_id=matched_person_id,
        relationship=matched_rel,
        media_type=media_type,
        location=matched_location,
        orientation=matched_orientation,
        album_id=matched_album_id,
        only_best=only_best,
        only_social=only_social,
        only_duplicates=only_dups,
        search=fts_search,
        sort_by="social" if only_social else ("quality" if only_best else "taken_at"),
        limit=60,
    )

    summary = (
        f"Found {len(results)} matching items"
        + (f" for event '{matched_event}'" if matched_event else "")
        + (f" featuring {matched_person_name}" if matched_person_name else "")
        + (f" ({matched_rel})" if matched_rel else "")
        + (" [Social Media Ready]" if only_social else "")
        + (" [Best Picks]" if only_best else "")
        + "."
    )

    # Optional Ollama natural-language summary
    try:
        resp = httpx.post(
            f"{config.ollama_url}/api/chat",
            json={
                "model": config.ollama_text_model,
                "messages": [
                    {
                        "role": "system",
                        "content": "You are a helpful wedding photo & video curator assistant. Be concise (2 sentences).",
                    },
                    {
                        "role": "user",
                        "content": f"User asked: '{query}'. Database match summary: {summary}",
                    },
                ],
                "stream": False,
            },
            timeout=5.0,
        )
        if resp.status_code == 200:
            summary = resp.json()["message"]["content"].strip()
    except Exception:
        pass

    return {
        "answer": summary,
        "count": len(results),
        "items": [r.model_dump() for r in results],
    }
