"""Quality & Duplicate Culling Agent: sharpness, exposure, color, bursts, and social media scoring."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime
from pathlib import Path

import numpy as np
from PIL import Image, ImageOps
from scipy.ndimage import laplace

from organizer.agents.base import AgentContext, BaseAgent
from organizer.agents.media_agent import hamming_distance_hex
from organizer.config import RAW_EXTENSIONS
from organizer.models import MediaItem

try:
    import torch  # type: ignore
    from transformers import CLIPModel, CLIPProcessor  # type: ignore
except Exception:
    torch = None  # type: ignore
    CLIPModel = None  # type: ignore
    CLIPProcessor = None  # type: ignore


_AI_POSITIVE_PROMPTS = [
    "a stunning professional well-composed photograph",
    "beautiful natural lighting and cinematic colors",
    "a joyful flattering candid portrait with sharp focus",
    "an aesthetic magazine-worthy Instagram photo",
]
_AI_NEGATIVE_PROMPTS = [
    "a blurry out-of-focus accidental snapshot",
    "poorly framed cluttered photo with harsh bad lighting",
    "a boring dark grainy low quality photo",
    "an unflattering awkward motion-blurred image",
]


def _load_clip_scorer(model_name: str = "openai/clip-vit-base-patch32"):
    """Load local CLIP model on CUDA (RTX 5060) or CPU for AI aesthetic scoring."""
    if torch is None or CLIPModel is None or CLIPProcessor is None:
        return None, None, "cpu"
    try:
        device = "cuda" if torch.cuda.is_available() else "cpu"
        processor = CLIPProcessor.from_pretrained(model_name)
        model = CLIPModel.from_pretrained(model_name).to(device).eval()
        return model, processor, device
    except Exception:
        return None, None, "cpu"


def _compute_clip_aesthetic_scores(
    image_paths: list[Path], model, processor, device: str, batch_size: int = 32
) -> dict[Path, float]:
    """Return {path: ai_aesthetic_score (0-100)} using CLIP positive vs negative prompt similarity."""
    all_prompts = _AI_POSITIVE_PROMPTS + _AI_NEGATIVE_PROMPTS
    n_pos = len(_AI_POSITIVE_PROMPTS)
    scores: dict[Path, float] = {}

    for start in range(0, len(image_paths), batch_size):
        chunk = image_paths[start:start + batch_size]
        pil_imgs = []
        valid_paths = []
        for p in chunk:
            try:
                with Image.open(p) as raw:
                    pil_imgs.append(ImageOps.exif_transpose(raw).convert("RGB"))
                valid_paths.append(p)
            except Exception:
                continue
        if not pil_imgs:
            continue

        try:
            inputs = processor(text=all_prompts, images=pil_imgs, return_tensors="pt", padding=True)
            inputs = {k: v.to(device) for k, v in inputs.items()}
            with torch.no_grad():
                outputs = model(**inputs)
                probs = outputs.logits_per_image.softmax(dim=1).cpu().numpy()
            for p, row in zip(valid_paths, probs):
                pos_prob = float(np.sum(row[:n_pos]))
                # Scale smoothly into 20 - 99 range
                scores[p] = float(np.clip(20.0 + pos_prob * 79.0, 20.0, 99.0))
        except Exception:
            continue
    return scores


def _parse_dt(dt_str: str | None) -> float:
    if not dt_str:
        return 0.0
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%dT%H:%M:%S"):
        try:
            return datetime.strptime(dt_str[:19], fmt).timestamp()
        except ValueError:
            continue
    return 0.0


def score_image_metrics(
    image_path: Path, face_bboxes: list[list[int]] | None = None
) -> tuple[float, float, float, bool]:
    """
    Returns (sharpness_score 0-100, exposure_score 0-100, color_score 0-100, is_blurry).
    Uses face-weighted Laplacian variance when face bounding boxes are provided so
    shallow-depth-of-field portraits with blurred backgrounds aren't misflagged as blurry.
    """
    with Image.open(image_path) as raw:
        img = ImageOps.exif_transpose(raw).convert("RGB")
        orig_w, orig_h = img.size
        img.thumbnail((640, 640), Image.Resampling.LANCZOS)
        arr = np.asarray(img, dtype=np.float32)

    gray = 0.299 * arr[:, :, 0] + 0.587 * arr[:, :, 1] + 0.114 * arr[:, :, 2]

    # 1. Sharpness via variance of Laplacian (face-weighted or center-weighted for bokeh portraits)
    global_lap = float(np.var(laplace(gray)))
    cur_h, cur_w = gray.shape
    lap_var = global_lap
    if face_bboxes and orig_w > 0 and orig_h > 0:
        sx, sy = cur_w / orig_w, cur_h / orig_h
        face_laps: list[float] = []
        for bb in face_bboxes:
            if len(bb) != 4:
                continue
            x1 = max(0, int(bb[0] * sx))
            y1 = max(0, int(bb[1] * sy))
            x2 = min(cur_w, int(bb[2] * sx))
            y2 = min(cur_h, int(bb[3] * sy))
            if (x2 - x1) >= 12 and (y2 - y1) >= 12:
                face_laps.append(float(np.var(laplace(gray[y1:y2, x1:x2]))))
        if face_laps:
            lap_var = 0.75 * max(face_laps) + 0.25 * global_lap
    else:
        # Center-weighted fallback protects shallow-depth-of-field portraits with blurred backgrounds
        cy1, cy2 = cur_h // 5, (cur_h * 4) // 5
        cx1, cx2 = cur_w // 5, (cur_w * 4) // 5
        center_lap = float(np.var(laplace(gray[cy1:cy2, cx1:cx2])))
        lap_var = max(global_lap, 0.70 * center_lap + 0.30 * global_lap)

    # Smooth non-saturating curve: differentiates crisp DSLR shots from average & soft shots
    sharpness_score = float(np.clip(100.0 * (lap_var / (lap_var + 450.0)), 5.0, 99.0))
    is_blurry = lap_var < 45.0

    # 2. Exposure & Recoverability:
    #    - Dark shadows are largely recoverable in Lightroom (light penalty).
    #    - All-3-channel RGB white blowouts (R>250 & G>250 & B>250) are unrecoverable (heavier penalty).
    mean_lum = float(np.mean(gray))
    clip_dark = float(np.mean(gray < 10))
    r, g, b = arr[:, :, 0], arr[:, :, 1], arr[:, :, 2]
    all_ch_blown = float(np.mean((r > 250) & (g > 250) & (b > 250)))
    lum_penalty = abs(mean_lum - 122.0) / 128.0 * 30.0
    shadow_penalty = clip_dark * 15.0  # Recoverable in Lightroom
    blowout_penalty = all_ch_blown * 95.0  # Unrecoverable sensor clipping
    exposure_score = float(np.clip(100.0 - lum_penalty - shadow_penalty - blowout_penalty, 10.0, 100.0))

    # 3. Colorfulness (Hasler & Süsstrunk metric)
    rg = r - g
    yb = 0.5 * (r + g) - b
    std_root = float(np.sqrt(np.std(rg) ** 2 + np.std(yb) ** 2))
    mean_root = float(np.sqrt(np.mean(rg) ** 2 + np.mean(yb) ** 2))
    colorfulness = std_root + 0.3 * mean_root
    color_score = float(np.clip((colorfulness / 75.0) * 100.0, 15.0, 100.0))

    return sharpness_score, exposure_score, color_score, is_blurry


class QualityAgent(BaseAgent):
    """Evaluates technical quality, social media readiness, and groups duplicates/bursts."""

    name = "QualityAgent"

    def run(self, ctx: AgentContext) -> None:
        items = ctx.media_items
        total = len(items)
        if total == 0:
            return

        # Step 1: Score each item in parallel (prefer fast cached thumbnail when available)
        def _score_one(item: MediaItem) -> tuple[MediaItem, float, float, float, bool]:
            target_img: Path | None = None
            if item.thumb_path and Path(item.thumb_path).exists():
                target_img = Path(item.thumb_path)
            elif item.media_type == "photo" and Path(item.file_path).exists():
                target_img = Path(item.file_path)

            if target_img is None:
                return item, 50.0, 50.0, 50.0, False
            try:
                face_bboxes = None
                if item.face_count > 0 and item.id is not None:
                    face_bboxes = [
                        f["bbox"] for f in ctx.db.get_faces_for_media(item.id)
                        if len(f.get("bbox", [])) == 4
                    ]
                sharp, exp, col, blurry = score_image_metrics(target_img, face_bboxes=face_bboxes)
                return item, sharp, exp, col, blurry
            except Exception:
                return item, 50.0, 50.0, 50.0, False

        # Step 1b: Optional GPU CLIP AI Aesthetic Scoring (composition, lighting, mood, shareability)
        ai_scores: dict[Path, float] = {}
        if ctx.config.use_clip_fallback:
            clip_model, clip_proc, clip_dev = _load_clip_scorer(ctx.config.clip_model_name)
            if clip_model is not None and clip_proc is not None:
                ctx.report(self.name, 0, total, f"Running AI aesthetic scorer (CLIP) on {clip_dev.upper()}...")
                candidate_paths: list[Path] = []
                for it in items:
                    p = Path(it.thumb_path) if (it.thumb_path and Path(it.thumb_path).exists()) else Path(it.file_path)
                    if p.exists() and (it.thumb_path or it.media_type == "photo"):
                        candidate_paths.append(p)
                ai_scores = _compute_clip_aesthetic_scores(candidate_paths, clip_model, clip_proc, clip_dev)
                if ai_scores:
                    ctx.report(self.name, total, total, f"AI aesthetic scoring complete for {len(ai_scores)} items")

        done = 0
        with ThreadPoolExecutor(max_workers=6) as pool:
            futures = [pool.submit(_score_one, it) for it in items]
            for fut in as_completed(futures):
                if ctx.should_stop():
                    ctx.report(self.name, done, total, "Stopped by user")
                    pool.shutdown(wait=False, cancel_futures=True)
                    return
                item, sharp, exp, col, blurry = fut.result()
                done += 1
                item.sharpness_score = round(sharp, 1)
                item.exposure_score = round(exp, 1)
                item.color_score = round(col, 1)
                item.is_blurry = blurry

                # Detect RAW / flat LOG assets whose colors are recoverable in Lightroom / DaVinci
                ext = Path(item.file_path).suffix.lower()
                is_raw_or_log = bool(
                    item.raw_pair_path
                    or ext in RAW_EXTENSIONS
                    or (item.camera_model and "DJI" in item.camera_model.upper())
                    or (sharp >= 62.0 and col < 48.0 and not blurry)
                )

                res_bonus = 4.0 if min(item.width, item.height) >= 1080 else 0.0
                eye_penalty = 22.0 if item.has_closed_eyes else 0.0
                blur_penalty = 25.0 if blurry else 0.0

                if is_raw_or_log and not blurry:
                    # Don't penalize flat/ungraded color on sharp RAW or LOG footage
                    tech_q = float(np.clip(0.65 * sharp + 0.30 * exp + 0.05 * max(col, 60.0) + res_bonus - eye_penalty, 0.0, 99.5))
                    if exp >= 55.0 and "ready_for_lightroom" not in item.ai_tags:
                        item.ai_tags = list(dict.fromkeys([*item.ai_tags, "ready_for_lightroom"]))[:12]
                else:
                    tech_q = float(np.clip(0.45 * sharp + 0.35 * exp + 0.20 * col + res_bonus - eye_penalty - blur_penalty, 0.0, 99.5))

                aspect_bonus = 4.0 if (item.width > 0 and item.height > 0 and 0.5 <= (item.width / item.height) <= 1.85) else 0.0
                people_bonus = 6.0 if item.face_count >= 1 else 0.0
                tech_s = float(np.clip(0.35 * sharp + 0.25 * exp + 0.40 * col + aspect_bonus + people_bonus - eye_penalty - blur_penalty, 0.0, 99.5))

                # Blend AI aesthetic score when CLIP is active
                ai_key = Path(item.thumb_path) if (item.thumb_path and Path(item.thumb_path).exists()) else Path(item.file_path)
                ai_val = ai_scores.get(ai_key)
                if ai_val is not None:
                    item.quality_score = round(float(np.clip(0.45 * tech_q + 0.55 * ai_val, 0.0, 99.5)), 1)
                    item.social_score = round(float(np.clip(0.40 * tech_s + 0.60 * ai_val, 0.0, 99.5)), 1)
                    if ai_val >= 72.0 and "ai_best" not in item.ai_tags:
                        item.ai_tags = list(dict.fromkeys([*item.ai_tags, "ai_best"]))[:12]
                else:
                    item.quality_score = round(tech_q, 1)
                    item.social_score = round(tech_s, 1)

                if done % 100 == 0 or done == total:
                    ctx.report(self.name, done, total, f"Scored quality for {done}/{total} items")

        # Step 2: Detect exact duplicates + near-duplicate / burst groups
        self._group_duplicates(items, ctx)

        # Step 3: Adaptive thresholds so real libraries get meaningful Best & Social picks
        valid_q = [it.quality_score for it in items if not it.is_blurry and it.is_duplicate_best]
        valid_s = [it.social_score for it in items if not it.is_blurry and it.is_duplicate_best]
        best_thresh = max(55.0, float(np.percentile(valid_q, 65))) if len(valid_q) >= 10 else 60.0
        social_thresh = max(58.0, float(np.percentile(valid_s, 80))) if len(valid_s) >= 10 else 65.0

        for item in items:
            item.is_best_pick = (
                item.quality_score >= best_thresh
                and not item.is_blurry
                and not item.has_closed_eyes
                and item.is_duplicate_best
            )
            item.is_social_pick = (
                item.social_score >= social_thresh
                and not item.is_blurry
                and not item.has_closed_eyes
                and item.is_duplicate_best
            )
        ctx.db.upsert_media_batch(items)

        ctx.report(
            self.name,
            total,
            total,
            f"Quality scoring & duplicate grouping complete (best >= {best_thresh:.1f}, social >= {social_thresh:.1f})",
        )

    def _group_duplicates(self, items: list[MediaItem], ctx: AgentContext) -> None:
        n = len(items)
        parent = list(range(n))

        def find(x: int) -> int:
            while parent[x] != x:
                parent[x] = parent[parent[x]]
                x = parent[x]
            return x

        def union(a: int, b: int) -> None:
            ra, rb = find(a), find(b)
            if ra != rb:
                parent[rb] = ra

        timestamps = [_parse_dt(it.taken_at) for it in items]

        # O(n) exact SHA-256 duplicate grouping
        sha_first: dict[str, int] = {}
        for i, it in enumerate(items):
            if it.sha256:
                if it.sha256 in sha_first:
                    union(sha_first[it.sha256], i)
                else:
                    sha_first[it.sha256] = i

        # Multi-Index Hashing (MIH) across 4 x 16-bit chunks of 64-bit phash
        # Guarantees finding all near-duplicates within Hamming distance <= 3 without O(n^2)
        buckets: dict[tuple[int, str], list[int]] = {}
        for i, it in enumerate(items):
            if it.phash and len(it.phash) == 16:
                for chunk_idx in range(4):
                    chunk = it.phash[chunk_idx * 4:(chunk_idx + 1) * 4]
                    buckets.setdefault((chunk_idx, chunk), []).append(i)

        # Sort indices by timestamp for O(n * window) burst check
        time_order = sorted(range(n), key=lambda idx: timestamps[idx])
        for pos, i in enumerate(time_order):
            if not items[i].phash:
                continue
            for pos2 in range(pos + 1, len(time_order)):
                j = time_order[pos2]
                if abs(timestamps[j] - timestamps[i]) > ctx.config.burst_time_window_seconds:
                    break
                if find(i) == find(j) or not items[j].phash:
                    continue
                if hamming_distance_hex(items[i].phash, items[j].phash) <= 10:
                    union(i, j)

        for _, idxs in buckets.items():
            if len(idxs) <= 1:
                continue
            for a_i in range(len(idxs)):
                i = idxs[a_i]
                for b_i in range(a_i + 1, len(idxs)):
                    j = idxs[b_i]
                    if find(i) == find(j):
                        continue
                    if hamming_distance_hex(items[i].phash, items[j].phash) <= ctx.config.phash_duplicate_threshold:
                        union(i, j)

        groups: dict[int, list[int]] = {}
        for i in range(n):
            root = find(i)
            groups.setdefault(root, []).append(i)

        dup_group_id = 1
        for _, member_indices in groups.items():
            if len(member_indices) <= 1:
                items[member_indices[0]].duplicate_group_id = None
                items[member_indices[0]].is_duplicate_best = True
                continue

            # Pick the highest quality_score member as the keeper
            best_idx = max(member_indices, key=lambda idx: (items[idx].quality_score, items[idx].sharpness_score))
            for idx in member_indices:
                items[idx].duplicate_group_id = dup_group_id
                items[idx].is_duplicate_best = (idx == best_idx)
            dup_group_id += 1
