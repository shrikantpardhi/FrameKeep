# Contributing to FrameKeep

Thank you for your interest in contributing to **FrameKeep**! This project is built to stay **local-first, privacy-respecting, fast, and accessible** even without expensive cloud APIs.

## Development Setup

> **Always use `.venv`.** Keep all dependencies, tests, and tooling isolated inside the project virtual environment—never install packages globally.

1. Clone the repository and create/activate a virtual environment (Python 3.10–3.12 recommended for GPU/AI wheels):
   ```bash
   python -m venv .venv
   # Windows PowerShell:
   .\.venv\Scripts\Activate.ps1
   # Linux/macOS:
   source .venv/bin/activate
   ```
2. Install dependencies inside `.venv`:
   ```bash
   pip install -r requirements.txt
   ```
   For GPU acceleration on NVIDIA RTX 50-series (CUDA 12.8), install PyTorch `cu128` first or run `python run.py --setup --gpu` / `setup_gpu.ps1`. If you want the optional `facenet-pytorch` CUDA fallback, install it with `--no-deps` so it does not downgrade `torch`, `torchvision`, `pillow`, or `numpy`:
   ```bash
   pip install --no-deps facenet-pytorch>=2.6.0
   ```

3. Check your environment and run the development server (auto-reload & `.venv` auto-switching enabled):
   ```bash
   python run.py --check
   python run.py
   ```

## Running Tests

Run the unit and API test suite before submitting a PR:

```bash
# Windows PowerShell
$env:PYTHONPATH="src"
python -m unittest discover -s tests -v

# Linux/macOS
PYTHONPATH=src python -m unittest discover -s tests -v
```

Also verify syntax across all modules:

```bash
python -m compileall -q src tests run.py
```

## Architecture & Conventions

- **Local-First & Graceful Fallbacks**: Optional heavy dependencies (`insightface`, `onnxruntime-gpu`, `cv2`, `sklearn`, `rawpy`, `faster-whisper`, `scenedetect`, `reverse_geocoder`) must be imported inside `try/except ImportError` blocks so the core app continues to run cleanly without them.
- **Data Integrity**:
  - Never modify or delete a user's original files automatically. Destructive actions must require explicit confirmation and default to non-destructive options (`Trash_Bin`, `copy`, or `hardlink`).
  - Keep SQLite `media_fts` synchronized whenever `media`, `faces`, or `people` records change (use `_refresh_fts_for_media_ids`).
  - Prefer batch SQL queries (`_rows_to_media_batch`) over per-row queries inside loops.
- **Standards Compliance**: Preserve compatibility with EXIF 2.32, XMP, IPTC `PersonInImage`, and MWG-RS (`mwg-rs:Regions`) when extending export/metadata logic.
- **UI**: Keep the frontend dependency-free (vanilla HTML/CSS/JS in `src/organizer/web/static/`) unless discussed in an issue first.

## Submitting Changes

1. Open an issue describing the bug, performance bottleneck, or feature proposal.
2. Create a focused feature branch from `main`.
3. Add or update tests in `tests/` for your changes.
4. Ensure all tests and `compileall` pass.
5. Submit a Pull Request with a concise summary and verification output.
