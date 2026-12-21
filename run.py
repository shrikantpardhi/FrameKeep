"""All-in-one launcher & runner for FrameKeep Local AI Photo & Video Organizer.

Examples:
    python run.py                              # Start Web UI (auto-uses .venv if present)
    python run.py --check                      # Check installed AI/CV libraries, GPU & Ollama
    python run.py --setup --gpu                # Set up Python 3.12 GPU venv + InsightFace + Ollama
    python run.py --scan "E:\\prewed"          # Scan folder & then launch Web UI
    python run.py --scan "E:\\prewed" --no-ui  # Scan folder only (no web server)
    python run.py --reindex --no-ui            # Extract faces, re-score & rebuild albums
    python run.py --export "E:\\Out" --apply   # Export organized media/albums
"""

from __future__ import annotations

import argparse
import importlib
import os
import shutil
import subprocess
import sys
from pathlib import Path

ROOT_DIR = Path(__file__).parent.resolve()
SRC_DIR = ROOT_DIR / "src"
VENV_PY = ROOT_DIR / ".venv" / ("Scripts/python.exe" if os.name == "nt" else "bin/python")


def _maybe_reexec_venv(args: argparse.Namespace) -> None:
    """Automatically re-exec inside .venv if it exists and --system-python isn't set."""
    if args.system_python or args.setup:
        return
    if VENV_PY.exists() and Path(sys.executable).resolve() != VENV_PY.resolve():
        print(f"[FrameKeep] Switching to project venv: {VENV_PY}")
        rc = subprocess.call([str(VENV_PY), str(Path(__file__).resolve()), *sys.argv[1:]])
        sys.exit(rc)


def _check_environment() -> None:
    """Print diagnostic status for Python, GPU, Ollama, and optional AI libraries."""
    print("=== FrameKeep Environment Check ===")
    print(f"Python:   {sys.version.split()[0]} ({sys.executable})")
    print(f"Venv:     {'FOUND' if VENV_PY.exists() else 'Not created'} ({VENV_PY})")

    checks = [
        ("fastapi", "Core Web API"),
        ("uvicorn", "Web Server"),
        ("PIL", "Pillow Image Processing"),
        ("numpy", "NumPy"),
        ("scipy", "SciPy"),
        ("imageio", "Video Keyframes"),
        ("watchfiles", "Watch-Folder Auto-Indexer"),
        ("cv2", "OpenCV (Face Haar fallback)"),
        ("sklearn", "scikit-learn (DBSCAN clustering)"),
        ("imagehash", "imagehash (pHash)"),
        ("insightface", "InsightFace (ArcFace 99.8% face recognition)"),
        ("facenet_pytorch", "FaceNet-PyTorch (MTCNN + InceptionResnetV1 CUDA)"),
        ("onnxruntime", "ONNX Runtime (InsightFace backend)"),
        ("torch", "PyTorch"),
        ("transformers", "Transformers (CLIP/SigLIP)"),
        ("reverse_geocoder", "Offline Reverse Geocoding"),
        ("rawpy", "Standalone RAW Decoding"),
        ("faster_whisper", "Video Speech Transcription"),
        ("scenedetect", "Video Scene/Shot Detection"),
    ]
    for mod, desc in checks:
        try:
            m = importlib.import_module(mod)
            extra = ""
            if mod == "torch":
                cuda_ok = getattr(m.cuda, "is_available", lambda: False)()
                extra = f" (CUDA: {cuda_ok})"
            print(f"  [OK]      {mod:<18} - {desc}{extra}")
        except Exception as exc:
            err_text = str(exc)
            if mod == "insightface" and "Application Control" in err_text:
                print(f"  [BLOCKED] {mod:<18} - Blocked by Windows App Control (using facenet_pytorch CUDA)")
            else:
                print(f"  [MISSING] {mod:<18} - {desc} ({type(exc).__name__})")

    ollama_bin = shutil.which("ollama")
    print(f"Ollama:   {ollama_bin if ollama_bin else 'Not found on PATH'}")
    if shutil.which("nvidia-smi"):
        try:
            out = subprocess.check_output(
                ["nvidia-smi", "--query-gpu=name,memory.total", "--format=csv,noheader"],
                text=True,
                timeout=3,
            ).strip()
            print(f"GPU:      {out}")
        except Exception:
            pass


def _run_setup(gpu: bool, ollama_model: str) -> None:
    """Install required core and AI/GPU libraries via uv/pip and optionally pull Ollama model."""
    uv_bin = shutil.which("uv")
    target_py = sys.executable

    if gpu and uv_bin:
        if not VENV_PY.exists():
            print("[Setup] Creating Python 3.12 virtual environment with uv...")
            subprocess.check_call([uv_bin, "venv", "--python", "3.12", str(ROOT_DIR / ".venv")])
        else:
            print(f"[Setup] Reusing existing virtual environment: {VENV_PY}")
        target_py = str(VENV_PY)
        print("[Setup] Installing PyTorch CUDA 12.8 for RTX 50-series...")
        subprocess.check_call([
            uv_bin, "pip", "install", "--python", target_py,
            "torch", "torchvision", "--index-url", "https://download.pytorch.org/whl/cu128",
        ])
        print("[Setup] Installing core + AI + face recognition packages...")
        subprocess.check_call([uv_bin, "pip", "install", "--python", target_py, "-r", str(ROOT_DIR / "requirements.txt")])
        subprocess.check_call([
            uv_bin, "pip", "install", "--python", target_py,
            "insightface", "onnxruntime-gpu", "transformers", "reverse_geocoder",
            "rawpy", "watchfiles", "faster-whisper", "scenedetect",
        ])
    else:
        installer = [uv_bin, "pip", "install", "--python", target_py] if uv_bin else [target_py, "-m", "pip", "install"]
        print("[Setup] Installing core requirements...")
        subprocess.check_call([*installer, "-r", str(ROOT_DIR / "requirements.txt")])
        print("[Setup] Installing optional creator packages...")
        subprocess.call([
            *installer, "reverse_geocoder", "watchfiles", "faster-whisper", "scenedetect",
        ])

    if shutil.which("ollama") and ollama_model:
        print(f"[Setup] Pulling Ollama vision model: {ollama_model}")
        subprocess.call(["ollama", "pull", ollama_model])
    print("[Setup] Complete!")


def _ensure_ollama_model(model: str) -> None:
    if shutil.which("ollama") and model:
        print(f"[Ollama] Ensuring model is available: {model}")
        subprocess.call(["ollama", "pull", model])


def main() -> None:
    parser = argparse.ArgumentParser(description="FrameKeep — All-in-One Local AI Photo & Video Organizer")
    parser.add_argument("--check", action="store_true", help="Show environment, GPU & library status")
    parser.add_argument("--setup", action="store_true", help="Install required dependencies")
    parser.add_argument("--gpu", action="store_true", help="With --setup: create Py 3.12 CUDA 12.8 venv + InsightFace")
    parser.add_argument("--pull-model", action="store_true", help="Pull the Ollama vision model before running")
    parser.add_argument("--ollama-model", default="qwen2.5vl:3b", help="Ollama vision model name (default: qwen2.5vl:3b)")
    parser.add_argument("--scan", metavar="FOLDER", help="Scan & index a local folder")
    parser.add_argument("--reindex", action="store_true", help="Reindex all existing DB media (faces, quality, albums)")
    parser.add_argument("--export", metavar="DEST", help="Export organized media/albums to destination folder")
    parser.add_argument("--structure", default="event_and_picks", choices=["event_and_picks", "album", "person", "social_only"])
    parser.add_argument("--mode", default="copy", choices=["copy", "hardlink", "move"])
    parser.add_argument("--xmp", action="store_true", help="Write Lightroom/MWG-RS .xmp sidecars on export")
    parser.add_argument("--apply", action="store_true", help="Execute export (default is dry-run preview)")
    parser.add_argument("--no-vlm", action="store_true", help="Disable Ollama VLM during scan/reindex")
    parser.add_argument("--non-recursive", action="store_true", help="Do not scan subfolders")
    parser.add_argument("--no-ui", action="store_true", help="Do not start the Web UI after CLI tasks")
    parser.add_argument("--host", default="127.0.0.1", help="Web UI bind host")
    parser.add_argument("--port", type=int, default=8765, help="Web UI port")
    parser.add_argument("--no-reload", action="store_true", help="Disable auto-reload in Web UI server")
    parser.add_argument("--system-python", action="store_true", help="Do not auto-switch into .venv")
    args = parser.parse_args()

    _maybe_reexec_venv(args)
    sys.path.insert(0, str(SRC_DIR))

    if args.check:
        _check_environment()
        return

    if args.setup:
        _run_setup(gpu=args.gpu, ollama_model=args.ollama_model)
        if args.no_ui and not args.scan and not args.reindex and not args.export:
            return

    if args.pull_model:
        _ensure_ollama_model(args.ollama_model)

    from organizer.config import OrganizerConfig
    from organizer.db import Database

    cfg = OrganizerConfig(ollama_vision_model=args.ollama_model, use_vlm=not args.no_vlm)
    db = Database(cfg.db_path)

    if args.scan:
        from organizer.pipeline import run_organization_pipeline
        print(f"[Scan] Running 5-agent AI pipeline on: {args.scan}")
        res = run_organization_pipeline(
            args.scan,
            config=cfg,
            recursive=not args.non_recursive,
            use_vlm=not args.no_vlm,
            progress_cb=lambda s, c, t, m: print(f"  [{s}] {m}") if c == t or c % 25 == 0 or c == 0 else None,
        )
        print("[Scan] Done:", res["stats"])

    if args.reindex:
        from organizer.agents import (
            AgentContext, AgentOrchestrator, CuratorAgent, FaceAgent, QualityAgent, VisionAgent,
        )
        items = db.query_media(limit=50000)
        if items:
            ctx = AgentContext(
                config=cfg,
                db=db,
                source_folder=str(Path(items[0].file_path).parent),
                use_vlm=not args.no_vlm,
                progress_cb=lambda s, c, t, m: print(f"  [{s}] {m}") if c == t or c % 100 == 0 or c == 0 else None,
            )
            ctx.media_items = items
            AgentOrchestrator([FaceAgent(), QualityAgent(), VisionAgent(), CuratorAgent()]).execute(ctx)
            with db.connect() as conn:
                db._refresh_fts_for_media_ids(conn, [it.id for it in items if it.id is not None])
            print("[Reindex] Complete:", db.get_stats())
        else:
            print("[Reindex] No indexed media found. Use --scan <folder> first.")

    if args.export:
        from organizer.models import ExportRequest
        from organizer.services.exporter import execute_export
        res = execute_export(
            db,
            ExportRequest(
                destination_dir=args.export,
                structure=args.structure,
                mode=args.mode,
                include_xmp=args.xmp,
                dry_run=not args.apply,
            ),
        )
        print("[Export]", res)

    if args.no_ui:
        return

    import uvicorn
    os.environ["OLLAMA_VISION_MODEL"] = args.ollama_model
    print(f"Starting FrameKeep Local Media Organizer at http://{args.host}:{args.port}")
    uvicorn.run(
        "organizer.web.app:create_app",
        factory=True,
        host=args.host,
        port=args.port,
        reload=not args.no_reload,
        reload_dirs=[str(SRC_DIR)],
    )


if __name__ == "__main__":
    main()
