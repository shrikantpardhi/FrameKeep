"""Safe file organization & export service (copy, hardlink, move, dry-run)."""

from __future__ import annotations

import os
import re
import shutil
from pathlib import Path
from typing import Any

from organizer.db import Database
from organizer.models import ExportRequest, MediaItem


def _safe_name(name: str) -> str:
    return re.sub(r'[<>:"/\\|?*]+', "_", name).strip() or "Uncategorized"


def _xml_escape(text: str) -> str:
    return (
        text.replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
        .replace('"', "&quot;")
    )


def _write_xmp_sidecar(db: Database, item: MediaItem, dest_media_path: Path) -> None:
    """Write an Adobe Lightroom & MWG-RS / IPTC-compliant .xmp sidecar with ratings, tags, and face regions."""
    rating = max(1, min(5, round(item.quality_score / 20.0)))
    subjects = "".join(f"<rdf:li>{_xml_escape(t)}</rdf:li>" for t in item.ai_tags)
    desc = _xml_escape(item.ai_caption or item.event_name or "")

    persons_shown = "".join(
        f"<rdf:li>{_xml_escape(name)}</rdf:li>" for name in item.person_names
    )
    person_block = (
        f"   <Iptc4xmpExt:PersonInImage><rdf:Bag>{persons_shown}</rdf:Bag></Iptc4xmpExt:PersonInImage>\n"
        if persons_shown
        else ""
    )

    regions_block = ""
    if item.id is not None and item.width > 0 and item.height > 0:
        faces = [f for f in db.get_faces_for_media(item.id) if len(f.get("bbox", [])) == 4]
        if faces:
            region_items = []
            for f in faces:
                x1, y1, x2, y2 = f["bbox"]
                cx = max(0.0, min(1.0, ((x1 + x2) / 2.0) / item.width))
                cy = max(0.0, min(1.0, ((y1 + y2) / 2.0) / item.height))
                rw = max(0.01, min(1.0, (x2 - x1) / item.width))
                rh = max(0.01, min(1.0, (y2 - y1) / item.height))
                fname = _xml_escape(f.get("person_name", "Person"))
                region_items.append(
                    f'     <rdf:li><rdf:Description mwg-rs:Type="Face" mwg-rs:Name="{fname}">'
                    f'<mwg-rs:Area stArea:x="{cx:.4f}" stArea:y="{cy:.4f}" '
                    f'stArea:w="{rw:.4f}" stArea:h="{rh:.4f}" stArea:unit="normalized"/>'
                    f"</rdf:Description></rdf:li>\n"
                )
            regions_block = (
                '   <mwg-rs:Regions rdf:parseType="Resource">\n'
                f'    <mwg-rs:AppliedToDimensions stDim:w="{item.width}" stDim:h="{item.height}" stDim:unit="pixel"/>\n'
                '    <mwg-rs:RegionList><rdf:Bag>\n'
                + "".join(region_items)
                + "    </rdf:Bag></mwg-rs:RegionList>\n"
                "   </mwg-rs:Regions>\n"
            )

    xmp = (
        '<?xpacket begin="" id="W5M0MpCehiHzreSzNTczkc9d"?>\n'
        '<x:xmpmeta xmlns:x="adobe:ns:meta/">\n'
        ' <rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#">\n'
        '  <rdf:Description rdf:about=""\n'
        '    xmlns:xmp="http://ns.adobe.com/xap/1.0/"\n'
        '    xmlns:dc="http://purl.org/dc/elements/1.1/"\n'
        '    xmlns:Iptc4xmpExt="http://iptc.org/std/Iptc4xmpExt/2008-02-29/"\n'
        '    xmlns:mwg-rs="http://www.metadataworkinggroup.com/schemas/regions/"\n'
        '    xmlns:stDim="http://ns.adobe.com/xap/1.0/sType/Dimensions#"\n'
        '    xmlns:stArea="http://ns.adobe.com/xap/1.0/sType/Area#"\n'
        f'    xmp:Rating="{rating}">\n'
        f'   <dc:description><rdf:Alt><rdf:li xml:lang="x-default">{desc}</rdf:li></rdf:Alt></dc:description>\n'
        f'   <dc:subject><rdf:Bag>{subjects}</rdf:Bag></dc:subject>\n'
        f"{person_block}"
        f"{regions_block}"
        '  </rdf:Description>\n'
        ' </rdf:RDF>\n'
        '</x:xmpmeta>\n'
        '<?xpacket end="w"?>\n'
    )
    xmp_path = dest_media_path.with_suffix(".xmp")
    xmp_path.write_text(xmp, encoding="utf-8")


def plan_export(db: Database, req: ExportRequest) -> list[dict[str, Any]]:
    """Compute source -> destination plan for all matching media items."""
    if req.structure == "album" and req.album_id is not None:
        items = db.query_media(album_id=req.album_id, limit=50000)
        album = db.get_album(req.album_id)
        album_folder = _safe_name(album.name if album else f"Album_{req.album_id}")
    else:
        items = db.query_media(limit=50000)
        album_folder = None

    albums_by_id = {a.id: _safe_name(a.name) for a in db.list_albums() if a.id is not None}
    dest_root = Path(req.destination_dir)
    plan: list[dict[str, Any]] = []

    for item in items:
        if req.only_best_non_duplicates and item.duplicate_group_id is not None and not item.is_duplicate_best:
            continue

        if req.structure == "album":
            if album_folder:
                target_dir = dest_root / album_folder
            elif item.album_ids:
                target_dir = dest_root / "Albums" / albums_by_id.get(item.album_ids[0], "Album")
            else:
                continue
        elif req.structure == "social_only":
            if not item.is_social_pick:
                continue
            target_dir = dest_root / "Best_For_Social_Media" / _safe_name(item.event_name)
        elif req.structure == "person":
            if item.person_names:
                rel = _safe_name(item.relationship_groups[0]) if item.relationship_groups else "Other"
                person = _safe_name(item.person_names[0])
                target_dir = dest_root / "By_Person" / rel / person
            else:
                target_dir = dest_root / "By_Person" / "No_Face_Detected"
        else:
            # event_and_picks
            ev_dir = _safe_name(item.event_name)
            if item.is_social_pick:
                sub = "Best_For_Social_Media"
            elif item.is_best_pick:
                sub = "Best_Picks"
            elif item.duplicate_group_id is not None and not item.is_duplicate_best:
                sub = "Duplicates_To_Review"
            else:
                sub = "All_Media"
            target_dir = dest_root / ev_dir / sub

        dest_path = target_dir / item.file_name
        plan.append({
            "media_id": item.id,
            "source": item.file_path,
            "destination": str(dest_path),
            "event": item.event_name,
            "social_pick": item.is_social_pick,
            "item": item,
        })
    return plan


def execute_export(db: Database, req: ExportRequest) -> dict[str, Any]:
    """Execute (or dry-run) the planned organization onto disk."""
    plan = plan_export(db, req)
    if req.dry_run:
        return {
            "dry_run": True,
            "mode": req.mode,
            "planned_count": len(plan),
            "preview": [
                {k: v for k, v in entry.items() if k != "item"}
                for entry in plan[:50]
            ],
        }

    executed = 0
    errors: list[str] = []
    for entry in plan:
        src = Path(entry["source"])
        dst = Path(entry["destination"])
        if not src.exists():
            errors.append(f"Missing source: {src}")
            continue
        dst.parent.mkdir(parents=True, exist_ok=True)
        if dst.exists():
            dst = dst.with_name(f"{dst.stem}_{entry['media_id']}{dst.suffix}")
        try:
            if req.mode == "move":
                shutil.move(str(src), str(dst))
            elif req.mode == "hardlink":
                os.link(str(src), str(dst))
            else:
                shutil.copy2(str(src), str(dst))
            if req.include_xmp and "item" in entry:
                _write_xmp_sidecar(db, entry["item"], dst)
            executed += 1
        except Exception as exc:
            errors.append(f"{src.name}: {exc}")

    return {
        "dry_run": False,
        "mode": req.mode,
        "planned_count": len(plan),
        "executed_count": executed,
        "errors": errors[:20],
    }
