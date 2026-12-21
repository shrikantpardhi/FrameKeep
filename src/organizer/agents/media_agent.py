"""Media & Metadata Agent: scans photos/videos, extracts EXIF, keyframes, hashes, and thumbnails."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor, as_completed
import hashlib
from pathlib import Path
from typing import Optional

import numpy as np
from PIL import ExifTags, Image, ImageOps

from organizer.agents.base import AgentContext, BaseAgent
from organizer.config import IMAGE_EXTENSIONS, RAW_EXTENSIONS, VIDEO_EXTENSIONS
from organizer.models import MediaItem
from organizer.services.geocoder import reverse_geocode_point

try:
    import imagehash  # type: ignore
except ImportError:
    imagehash = None  # type: ignore

try:
    import imageio.v3 as iio  # type: ignore
except ImportError:
    iio = None  # type: ignore

try:
    import rawpy  # type: ignore
except ImportError:
    rawpy = None  # type: ignore


_EXIF_TAGS = {v: k for k, v in ExifTags.TAGS.items()}


def compute_sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def compute_phash(img: Image.Image) -> str:
    """Compute a 64-bit perceptual hash (uses imagehash if available, else dHash fallback)."""
    if imagehash is not None:
        return str(imagehash.phash(img))
    gray = img.convert("L").resize((9, 8), Image.Resampling.LANCZOS)
    arr = np.asarray(gray, dtype=np.int16)
    diff = arr[:, 1:] > arr[:, :-1]
    bits = "".join("1" if b else "0" for b in diff.flatten())
    return f"{int(bits, 2):016x}"


def hamming_distance_hex(h1: str, h2: str) -> int:
    if not h1 or not h2 or len(h1) != len(h2):
        return 64
    return (int(h1, 16) ^ int(h2, 16)).bit_count()


def _dms_to_deg(dms: Any, ref: str) -> Optional[float]:
    try:
        d, m, s = [float(x) for x in dms]
        val = d + m / 60.0 + s / 3600.0
        if ref in ("S", "W"):
            val = -val
        return round(val, 4)
    except Exception:
        return None


def compute_orientation(width: int, height: int) -> str:
    if width <= 0 or height <= 0:
        return "landscape"
    ratio = width / height
    if ratio < 0.92:
        return "portrait"
    if ratio > 1.08:
        return "landscape"
    return "square"


def extract_exif(img: Image.Image) -> tuple[Optional[str], Optional[str], Optional[float], Optional[float], Optional[str]]:
    taken_at: Optional[str] = None
    camera: Optional[str] = None
    lat: Optional[float] = None
    lon: Optional[float] = None
    loc_label: Optional[str] = None
    try:
        exif = img.getexif()
        if exif:
            dt_tag = _EXIF_TAGS.get("DateTimeOriginal") or _EXIF_TAGS.get("DateTime")
            if dt_tag and dt_tag in exif:
                taken_at = str(exif[dt_tag]).replace(":", "-", 2)
            model_tag = _EXIF_TAGS.get("Model")
            if model_tag and model_tag in exif:
                camera = str(exif[model_tag]).strip()
            gps_ifd = exif.get_ifd(0x8825)
            if gps_ifd:
                lat_dms = gps_ifd.get(2)
                lat_ref = gps_ifd.get(1, "N")
                lon_dms = gps_ifd.get(4)
                lon_ref = gps_ifd.get(3, "E")
                if lat_dms and lon_dms:
                    lat = _dms_to_deg(lat_dms, str(lat_ref))
                    lon = _dms_to_deg(lon_dms, str(lon_ref))
                    if lat is not None and lon is not None:
                        loc_label = reverse_geocode_point(lat, lon)
    except Exception:
        pass
    return taken_at, camera, lat, lon, loc_label


class MediaAgent(BaseAgent):
    """Discovers photos and videos, extracts metadata, thumbnails, keyframes, and hashes."""

    name = "MediaAgent"

    def run(self, ctx: AgentContext) -> None:
        root = Path(ctx.source_folder)
        if not root.exists():
            raise FileNotFoundError(f"Source folder does not exist: {root}")

        skip_dirs = {"adobe premiere pro video previews", "adobe premiere pro auto-save", ".organizer_data", "__macosx"}
        iterator = root.rglob("*") if ctx.recursive else root.glob("*")
        all_entries = [
            p for p in iterator
            if p.is_file() and not any(part.lower() in skip_dirs for part in p.parts)
        ]
        # Index RAW files by (parent_dir, stem) for RAW+JPEG pairing
        raw_lookup: dict[tuple[Path, str], Path] = (
            {
                (p.parent, p.stem.lower()): p
                for p in all_entries
                if p.suffix.lower() in RAW_EXTENSIONS
            }
            if ctx.include_photos
            else {}
        )
        allowed_exts: set[str] = set()
        if ctx.include_photos:
            allowed_exts |= IMAGE_EXTENSIONS
        if ctx.include_videos:
            allowed_exts |= VIDEO_EXTENSIONS

        files = [p for p in all_entries if p.suffix.lower() in allowed_exts]
        # Also include standalone RAW files (without a matching JPEG) if rawpy is installed
        if ctx.include_photos and rawpy is not None:
            image_stems = {(p.parent, p.stem.lower()) for p in files if p.suffix.lower() in IMAGE_EXTENSIONS}
            for (parent, stem), raw_p in raw_lookup.items():
                if (parent, stem) not in image_stems:
                    files.append(raw_p)
        files.sort()
        total = len(files)
        ctx.report(self.name, 0, max(total, 1), f"Found {total} media files in {root}")

        existing = ctx.db.get_existing_media_index()
        to_process: list[Path] = []
        skipped_unchanged = 0
        for path in files:
            resolved = str(path.resolve())
            try:
                fsize = path.stat().st_size
            except OSError:
                continue
            prev = existing.get(resolved)
            if prev and prev[1] == fsize:
                cached = ctx.db.get_media_by_id(prev[0])
                if cached and (cached.thumb_path is None or Path(cached.thumb_path).exists()):
                    ctx.media_items.append(cached)
                    skipped_unchanged += 1
                    continue
            to_process.append(path)

        if skipped_unchanged:
            ctx.report(self.name, skipped_unchanged, total, f"Skipped {skipped_unchanged} unchanged file(s)")

        def _worker(path: Path) -> MediaItem:
            ext = path.suffix.lower()
            if ext in VIDEO_EXTENSIONS:
                return self._process_video(path, ctx)
            item = self._process_photo(path, ctx)
            raw_match = raw_lookup.get((path.parent, path.stem.lower()))
            if raw_match:
                item.raw_pair_path = str(raw_match.resolve())
            return item

        done_count = skipped_unchanged
        if to_process:
            import os
            workers = min(8, max(4, os.cpu_count() or 4))
            with ThreadPoolExecutor(max_workers=workers) as pool:
                future_map = {pool.submit(_worker, p): p for p in to_process}
                for fut in as_completed(future_map):
                    if ctx.should_stop():
                        ctx.report(self.name, done_count, total, "Stopped by user (progress saved)")
                        pool.shutdown(wait=False, cancel_futures=True)
                        return
                    path = future_map[fut]
                    done_count += 1
                    try:
                        item = fut.result()
                        media_id = ctx.db.upsert_media(item)
                        item.id = media_id
                        ctx.media_items.append(item)
                    except Exception as exc:
                        ctx.report(self.name, done_count, total, f"Skipped {path.name}: {exc}")
                        continue
                    if done_count % 10 == 0 or done_count == total:
                        ctx.report(self.name, done_count, total, f"Indexed {done_count}/{total}: {path.name}")

    def _save_thumbnail(self, img: Image.Image, sha: str, ctx: AgentContext) -> str:
        thumb = ImageOps.exif_transpose(img).convert("RGB")
        thumb.thumbnail(ctx.config.thumb_max_size, Image.Resampling.LANCZOS)
        thumb_file = ctx.config.thumbs_dir / f"{sha[:20]}.jpg"
        thumb.save(thumb_file, "JPEG", quality=85)
        return str(thumb_file)

    def _process_photo(self, path: Path, ctx: AgentContext) -> MediaItem:
        sha = compute_sha256(path)
        taken_at: Optional[str] = None
        camera: Optional[str] = None
        lat: Optional[float] = None
        lon: Optional[float] = None
        loc_label: Optional[str] = None

        if path.suffix.lower() in RAW_EXTENSIONS and rawpy is not None:
            with rawpy.imread(str(path)) as raw:
                rgb = raw.postprocess(use_camera_wb=True, half_size=True)
            img = Image.fromarray(rgb)
            width, height = img.size
            phash = compute_phash(img)
            thumb_path = self._save_thumbnail(img, sha, ctx)
        else:
            with Image.open(path) as raw_img:
                img = ImageOps.exif_transpose(raw_img)
                width, height = img.size
                taken_at, camera, lat, lon, loc_label = extract_exif(raw_img)
                phash = compute_phash(img)
                thumb_path = self._save_thumbnail(img, sha, ctx)

        if not taken_at:
            from datetime import datetime
            taken_at = datetime.fromtimestamp(path.stat().st_mtime).strftime("%Y-%m-%d %H:%M:%S")
        if not camera and path.name.upper().startswith("DJI_"):
            camera = "DJI Drone"

        return MediaItem(
            file_path=str(path.resolve()),
            file_name=path.name,
            media_type="photo",
            file_size=path.stat().st_size,
            sha256=sha,
            phash=phash,
            width=width,
            height=height,
            taken_at=taken_at,
            camera_model=camera,
            location_label=loc_label or "Unknown Location",
            gps_lat=lat,
            gps_lon=lon,
            orientation=compute_orientation(width, height),
            thumb_path=thumb_path,
        )

    def _process_video(self, path: Path, ctx: AgentContext) -> MediaItem:
        sha = compute_sha256(path)
        width, height, duration = 0, 0, 0.0
        phash = ""
        thumb_path: Optional[str] = None
        keyframes: list[str] = []

        if iio is not None:
            try:
                meta = iio.immeta(path, plugin="FFMPEG")
                if isinstance(meta, dict) and "duration" in meta:
                    duration = float(meta["duration"])
            except Exception:
                pass

            try:
                frame0 = iio.imread(path, index=0, plugin="FFMPEG")
                height, width = int(frame0.shape[0]), int(frame0.shape[1])
                img = Image.fromarray(frame0).convert("RGB")
                kf_path = ctx.config.thumbs_dir / f"{sha[:20]}_kf0.jpg"
                img.thumbnail((720, 720), Image.Resampling.LANCZOS)
                img.save(kf_path, "JPEG", quality=85)
                keyframes.append(str(kf_path))
                phash = compute_phash(img)
                thumb_path = self._save_thumbnail(img, sha, ctx)
            except Exception:
                pass

        from datetime import datetime
        taken_at = datetime.fromtimestamp(path.stat().st_mtime).strftime("%Y-%m-%d %H:%M:%S")
        camera = "DJI Drone" if path.name.upper().startswith("DJI_") else None
        ctx.keyframes_map[str(path.resolve())] = keyframes

        return MediaItem(
            file_path=str(path.resolve()),
            file_name=path.name,
            media_type="video",
            file_size=path.stat().st_size,
            sha256=sha,
            phash=phash,
            width=width,
            height=height,
            duration_sec=duration,
            taken_at=taken_at,
            camera_model=camera,
            location_label="Unknown Location",
            orientation=compute_orientation(width, height),
            thumb_path=thumb_path,
        )
