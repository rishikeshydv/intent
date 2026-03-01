from __future__ import annotations

import argparse
import json
import time
from datetime import datetime, timedelta, timezone
from uuid import uuid4

import requests


def _iso(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).replace(microsecond=0).isoformat()


def _seed_items() -> list[dict]:
    now = datetime.now(timezone.utc)
    t0 = now - timedelta(days=7)

    # 3 themes (perf, exports, permissions) with a couple stragglers.
    texts = [
        ("slack", "perf-1", "Dashboards take 30+ seconds to load for large customers."),
        ("slack", "perf-2", "The analytics page often times out when filtering by date range."),
        ("gdrive", "perf-3", "Performance is the #1 complaint in onboarding calls."),
        ("slack", "export-1", "Need CSV export for reports; PDF export isn't enough."),
        ("slack", "export-2", "Scheduled exports would save me hours every week."),
        ("gdrive", "export-3", "Export formatting breaks in Excel for long text fields."),
        ("slack", "perm-1", "We need role-based access so contractors can't see everything."),
        ("slack", "perm-2", "Audit log: who changed what and when."),
        ("gdrive", "perm-3", "SSO + SCIM provisioning is required for enterprise buyers."),
        ("slack", "misc-1", "Mobile UI feels cramped on smaller screens."),
        ("slack", "misc-2", "Search doesn't find partial matches; feels too strict."),
        ("gdrive", "misc-3", "Email notifications are too noisy; need better controls."),
    ]

    items = []
    for idx, (source, source_id, text) in enumerate(texts):
        items.append(
            {
                "source": source,
                "source_id": source_id,
                "text": text,
                "author": "demo-user",
                "timestamp": _iso(t0 + timedelta(hours=idx * 4)),
                "metadata": {"demo": True},
            }
        )
    return items


def main() -> int:
    ap = argparse.ArgumentParser(description="Seed + analyze + print top features (demo).")
    ap.add_argument("--base-url", default="http://localhost:8000")
    ap.add_argument("--api-key", default="")
    ap.add_argument("--min-cluster-size", type=int, default=2)
    ap.add_argument("--timeout-seconds", type=int, default=180)
    args = ap.parse_args()

    base = args.base_url.rstrip("/")
    headers = {"Content-Type": "application/json"}
    if args.api_key:
        headers["X-API-Key"] = args.api_key

    # Health
    r = requests.get(f"{base}/health", timeout=10)
    r.raise_for_status()

    # Seed
    items = _seed_items()
    r = requests.post(
        f"{base}/ingest/batch",
        headers=headers,
        data=json.dumps({"items": items}),
        timeout=30,
    )
    r.raise_for_status()
    print("ingested:", r.json().get("ingested"), flush=True)

    # Analyze
    payload = {"sources": None, "since": None, "params": {"min_cluster_size": args.min_cluster_size}}
    r = requests.post(f"{base}/analyze", headers=headers, data=json.dumps(payload), timeout=30)
    r.raise_for_status()
    run_id = r.json()["run_id"]
    print("run_id:", run_id, flush=True)

    # Poll status
    deadline = time.time() + args.timeout_seconds
    status = "running"
    while time.time() < deadline:
        r = requests.get(f"{base}/runs/{run_id}", headers=headers, timeout=10)
        r.raise_for_status()
        status = (r.json() or {}).get("status") or "unknown"
        if status in {"completed", "failed"}:
            break
        time.sleep(1)
    print("status:", status, flush=True)
    if status != "completed":
        return 2

    # Fetch features
    r = requests.get(f"{base}/features?run_id={run_id}", headers=headers, timeout=30)
    r.raise_for_status()
    feats = (r.json() or {}).get("features") or []

    print("\nTop features:", flush=True)
    for i, f in enumerate(feats[:5], start=1):
        title = f.get("title")
        score = f.get("score")
        evidence = f.get("evidence") or []
        print(f"{i}. {title} (score={score})", flush=True)
        for ev in evidence[:2]:
            snippet = (ev.get("snippet") or "").strip()
            print(f"   - {snippet[:120]}", flush=True)

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
