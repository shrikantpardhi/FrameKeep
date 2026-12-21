"""Typer + Rich CLI for FrameKeep Local AI Photo & Video Organizer."""

from __future__ import annotations

import typer
import uvicorn
from rich.console import Console
from rich.table import Table

from organizer.config import OrganizerConfig
from organizer.db import Database
from organizer.models import ExportRequest
from organizer.pipeline import run_organization_pipeline
from organizer.services.exporter import execute_export
from organizer.web.app import create_app

app = typer.Typer(help="FrameKeep — Local AI Photo & Video Organizer")
console = Console()


@app.command()
def scan(
    folder: str = typer.Argument(..., help="Path to local photos/videos folder"),
    no_vlm: bool = typer.Option(False, "--no-vlm", help="Skip Ollama Vision model and use fast heuristics"),
    non_recursive: bool = typer.Option(False, "--non-recursive", help="Only scan top-level folder"),
) -> None:
    """Scan a local folder using the 5-agent AI pipeline."""
    cfg = OrganizerConfig()
    console.print(f"[bold cyan]Starting AI Agents on:[/bold cyan] {folder}")

    def _on_progress(stage: str, current: int, total: int, message: str) -> None:
        if current == total or current % 10 == 0 or current == 0:
            console.print(f"[dim][{stage}][/dim] {message}")

    result = run_organization_pipeline(
        folder,
        config=cfg,
        recursive=not non_recursive,
        use_vlm=not no_vlm,
        progress_cb=_on_progress,
    )
    stats = result["stats"]
    table = Table(title="Scan Summary")
    table.add_column("Metric", style="cyan")
    table.add_column("Count", style="green")
    table.add_row("Total Media", str(stats["total"]))
    table.add_row("Photos", str(stats["photos"]))
    table.add_row("Videos", str(stats["videos"]))
    table.add_row("Best Picks", str(stats["best_picks"]))
    table.add_row("Social Media Picks", str(stats["social_picks"]))
    table.add_row("Redundant Duplicates", str(stats["redundant_duplicates"]))
    table.add_row("People Clusters", str(stats["people_count"]))
    console.print(table)


@app.command()
def ui(
    host: str = typer.Option("127.0.0.1", help="Host to bind"),
    port: int = typer.Option(8765, help="Port to bind"),
) -> None:
    """Launch the local Web Gallery & AI Curator UI."""
    console.print(f"[bold green]Launching FrameKeep Web UI at[/bold green] http://{host}:{port}")
    uvicorn.run(create_app(), host=host, port=port, log_level="info")


@app.command()
def export(
    destination: str = typer.Argument(..., help="Destination folder for organized media"),
    structure: str = typer.Option("event_and_picks", help="event_and_picks | person | social_only"),
    mode: str = typer.Option("copy", help="copy | hardlink | move"),
    apply: bool = typer.Option(False, "--apply", help="Actually copy/move/link files (default is dry-run)"),
) -> None:
    """Organize scanned media into clean folders on disk."""
    cfg = OrganizerConfig()
    db = Database(cfg.db_path)
    res = execute_export(
        db,
        ExportRequest(
            destination_dir=destination,
            structure=structure,
            mode=mode,
            dry_run=not apply,
        ),
    )
    console.print(res)


if __name__ == "__main__":
    app()
