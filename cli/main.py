from __future__ import annotations
import json
from pathlib import Path
import typer

from ingestion.slack import ingest_slack
from ingestion.gdrive import ingest_gdrive
from ingestion.gmail import ingest_gmail
from processing.pipeline import run_pipeline
from storage.db import get_features

app = typer.Typer(help="Decision Engine CLI")


@app.command()
def ingest(source: str, channels: str = "", folder_id: str = "", since: str = ""):
    if source == "slack":
        ch_list = [c.strip() for c in channels.split(",") if c.strip()]
        items = ingest_slack(ch_list, since or None)
        typer.echo(f"Ingested {len(items)} slack items")
    elif source == "gdrive":
        if not folder_id:
            raise typer.BadParameter("--folder-id is required for gdrive")
        items = ingest_gdrive(folder_id, since or None)
        typer.echo(f"Ingested {len(items)} gdrive items")
    elif source == "gmail":
        # Use Gmail search syntax. Examples:
        #   --channels is ignored
        #   python -m cli.main ingest gmail --since 2026-02-01 --query "label:feedback"
        raise typer.BadParameter("Use: python -m cli.main gmail-ingest --help")
    else:
        raise typer.BadParameter("source must be 'slack' or 'gdrive' or 'gmail'")


@app.command("gmail-ingest")
def gmail_ingest(
    token_path: str = "storage/raw/gmail_token.json",
    query: str = "",
    since: str = "",
    max_items: int = 200,
):
    items = ingest_gmail(token_path=token_path, query=query, since=since or None, max_items=max_items)
    typer.echo(f"Ingested {len(items)} gmail items")


@app.command()
def analyze(sources: str = "", since: str = ""):
    srcs = [s.strip() for s in sources.split(",") if s.strip()] if sources else None
    run_id = run_pipeline(srcs, since or None, params={})
    typer.echo(run_id)


@app.command()
def export(run_id: str, out: str = "storage/processed/features.json"):
    features = get_features(run_id)
    out_path = Path(out)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(features, indent=2, default=str))
    typer.echo(f"Wrote {len(features)} features to {out_path}")


if __name__ == "__main__":
    app()
