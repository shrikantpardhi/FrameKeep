# FrameKeep — Local AI Photo & Video Organizer

A **100% local, privacy-first, multi-agent AI** tool to organize, cull, search, and export personal, family, travel, creator, and event photo & video libraries on your machine. No cloud uploads, no subscriptions.

## Features

- **5-Agent Local AI Pipeline**
  1. **MediaAgent**: Parallel + incremental scanning of photos & videos, EXIF extraction (`taken_at`, camera model, GPS), offline reverse geocoding, RAW+JPEG pairing (`CR2`, `CR3`, `NEF`, `ARW`, `DNG`, `RAF`, `ORF`, `RW2`), optional standalone RAW preview (`rawpy`), video keyframe extraction (`FFmpeg`), perceptual hashing (`pHash`), and fast thumbnail caching.
  2. **FaceAgent**: Face detection & embeddings (InsightFace `buffalo_l` CUDA/CPU or OpenCV Haar fallback), incremental centroid matching against user-named people, DBSCAN clustering, relationship tagging (`Couple`, `Family`, `Friend`, `Partner / Spouse`, `Child`, `Elder`, `Colleague`, etc.), and people merge/co-occurrence detection.
  3. **QualityAgent**: Parallel face-weighted / center-weighted sharpness scoring (protects bokeh portraits), smooth non-saturating quality & social media readiness scoring, adaptive percentile thresholds, and Multi-Index Hashing (MIH) duplicate/burst grouping.
  4. **VisionAgent**: Connects to your local **Ollama** vision model (auto-detects `qwen2.5vl:3b`, `qwen2.5vl:7b`, `llama3.2-vision`, `llava`, etc.) for dynamic event/album discovery, captions, mood, tags, and social caption suggestions—with fast dynamic folder/date heuristics when Ollama isn't active.
  5. **CuratorAgent**: Smooths event labels across duplicate bursts, **auto-generates default albums** (`Event`, `★ Best for Social Media`, `✓ Best Picks`, `📱 Portrait & Reels`, `📍 Location`), and powers natural-language library queries via SQLite **FTS5**.
- **Interactive Local Web UI**
  - Views: **Grid**, **Compact**, **Large**, **List**, and **Map / Locations**.
  - **Creator Filters & Grouping**: Filter and group by **Date**, **Location**, **Event**, **Camera / Device**, **Orientation** (`Portrait / Reels`, `Landscape`, `Square`), **People**, and **Albums**.
  - **12x Scroll-Zoom Lightbox**: Pan, double-click zoom, keyboard culling (`←` / `→` navigate, `X` / `Del` select for deletion, `Esc` close), in-lightbox **Face / Couple Tagging**, **🔍 Find Similar**, and **⚖ Side-by-Side Burst Comparison**.
  - **Dedicated `🧑 Faces` View & Auto-Reindex**: Click **🔄 Reindex** to extract faces across all indexed media and switch to the Faces board. Naming a face (e.g. `"Pooja"`) automatically matches similar faces across the entire library, updates **FTS5** search, and creates/syncs a **`👤 <Name>`** album.
  - **Custom Albums & Safe Export**: Create custom albums, add selected media via checkboxes, delete albums without touching originals, and export (`copy`, `hardlink`, or `move`) to any device folder using the native OS folder picker.
  - **Safe Cleanup & Reset**: Move blurry/unwanted files to a recoverable `Trash_Bin` (or permanent delete / index-only removal), and **↺ Reset** the index anytime without touching original files.
  - **Watch-Folder Auto-Indexer**: Monitor a folder in the background (`watchfiles`) to auto-index new media.
- **Open DAM Standards**
  - Exports **Adobe Lightroom `.xmp` sidecars** with `xmp:Rating`, `dc:description`, `dc:subject`, **IPTC `Iptc4xmpExt:PersonInImage`**, and **MWG-RS (`mwg-rs:Regions`)** normalized face bounding boxes.
  - Built-in **SQLite WAL + FTS5** full-text search index with batch query loading.

## Quick Start (`run.py` All-in-One Launcher)

> **Always use a virtual environment (`.venv`).** Do not install FrameKeep dependencies into your global/system Python. `run.py` automatically switches into `.venv` when it exists (pass `--system-python` only if you intentionally manage another environment).

Create and activate `.venv` (or let `python run.py --setup --gpu` create it for you):

```powershell
# Create & activate .venv (Windows PowerShell)
python -m venv .venv
.\.venv\Scripts\Activate.ps1

# Linux / macOS
python3 -m venv .venv
source .venv/bin/activate
```

`run.py` manages environment checks, `.venv` auto-switching, Ollama models, scanning, reindexing, exporting, and the Web UI through command-line arguments:

```powershell
# 1. Check Python, GPU, Ollama, and installed AI/CV libraries
python run.py --check

# 2. One-time GPU setup (Python 3.12 venv + PyTorch cu128 + InsightFace + Ollama qwen2.5vl:3b)
python run.py --setup --gpu

# 3. Launch Web UI (auto-switches into .venv if present)
python run.py

# 4. Scan a folder & open Web UI (or add --no-ui to run headless)
python run.py --scan "E:\Photos"
python run.py --scan "E:\Photos" --no-ui --no-vlm

# 5. Full reindex (extract faces, re-score quality/social/duplicates, rebuild albums & FTS5)
python run.py --reindex --no-ui

# 6. Export organized albums with Lightroom/MWG-RS .xmp sidecars (dry-run by default; add --apply)
python run.py --export "E:\Organized" --structure album --mode hardlink --xmp --apply

# 7. Pull or override the local Ollama vision model
python run.py --ollama-model qwen2.5vl:3b --pull-model --port 8765
```

Open `http://127.0.0.1:8765`, click **📁 Browse** to choose a local folder (recursive subfolder scanning enabled by default), and click **Run AI Agents** or **🔄 Reindex**.

*(You can also run `.\setup_gpu.ps1` directly on Windows for the RTX 5060 GPU setup.)*

### Legacy Typer CLI (`organizer.cli`)
```powershell
python -m organizer.cli scan "E:\Photos"
python -m organizer.cli ui
python -m organizer.cli export "E:\Organized" --structure event_and_picks
python -m organizer.cli export "E:\Organized" --mode hardlink --apply
```

## Project Structure

```text
src/organizer/
  config.py               # Taxonomy, extensions, thresholds
  models.py               # Pydantic schemas
  db.py                   # SQLite WAL + FTS5 + albums + incremental face centroids
  pipeline.py             # 5-agent orchestrator entrypoint
  cli.py                  # Typer + Rich CLI
  agents/                 # MediaAgent, FaceAgent, QualityAgent, VisionAgent, CuratorAgent
  services/               # exporter (XMP/MWG-RS), geocoder (offline), video_intel
  web/                    # FastAPI server + static HTML/CSS/JS UI
tests/                    # Unit & API tests
```

## Running Tests

Make sure `.venv` is active first (or invoke `.venv\Scripts\python.exe` directly on Windows):

```powershell
$env:PYTHONPATH="src"
python -m unittest discover -s tests -v
```

## Contributing & Security

- See [CONTRIBUTING.md](CONTRIBUTING.md) for development setup and PR guidelines.
- See [SECURITY.md](SECURITY.md) for privacy architecture and vulnerability reporting.
