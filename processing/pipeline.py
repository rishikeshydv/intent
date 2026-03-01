from __future__ import annotations
from datetime import datetime
from uuid import uuid4
from typing import Optional, List

from config import settings
from storage.db import (
    fetch_feedback,
    fetch_feedback_by_ids,
    fetch_embeddings,
    insert_embeddings,
    create_run,
    update_run_status,
    insert_clusters,
    insert_cluster_members,
    insert_feature_proposals,
)
from services.llm import embed, score_feature
from services.llm import analyze_cluster_bundle
from processing.clustering import cluster_embeddings
from processing.summarization import summarize
from processing.reasoning import propose_feature
from processing.scoring import compute_scores
from services.deliberation import normalize_deliberation
from services.vectorstore import normalize_embeddings
from services.judge import apply_judge_scores


def _run_pipeline(run_id: str, sources: Optional[List[str]], since: Optional[str], params: dict) -> None:
    try:
        params = params or {}
        feedback_ids = [str(x).strip() for x in (params.get("feedback_ids") or []) if str(x).strip()]
        integration_email = str(params.get("integration_email") or "").strip().lower() or None
        repo_reasoning_context = params.get("repo_reasoning_context") if isinstance(params.get("repo_reasoning_context"), dict) else None

        if feedback_ids:
            items = fetch_feedback_by_ids(feedback_ids)
        else:
            items = fetch_feedback(sources=sources, since=since, integration_email=integration_email)
        texts = [i["text"] for i in items]
        ids = [str(i["id"]) for i in items]

        existing = fetch_embeddings(ids)
        missing = [t for i, t in zip(ids, texts) if i not in existing]
        missing_ids = [i for i in ids if i not in existing]

        if missing:
            embs = embed(missing)
            insert_embeddings(list(zip(missing_ids, embs)))

        embeddings_map = fetch_embeddings(ids)
        embeddings = [embeddings_map[i] for i in ids]

        clustering = cluster_embeddings(
            embeddings, min_cluster_size=params.get("min_cluster_size", 5)
        )
        if not clustering["clusters"] and embeddings:
            # HDBSCAN can label everything as noise for small datasets.
            # Fallback to "all-in-one" cluster so we still produce output.
            clustering = {"labels": [0] * len(embeddings), "clusters": {0: list(range(len(embeddings)))}}

        clusters: list[dict] = []
        members_rows: list[tuple[str, str, float]] = []
        proposals: list[dict] = []
        freq_ratios: dict[str, float] = {}
        recency_scores: dict[str, float] = {}

        max_size = max((len(v) for v in clustering["clusters"].values()), default=0)
        normed = normalize_embeddings(embeddings) if embeddings else []

        for label, idxs in clustering["clusters"].items():
            cluster_id = str(uuid4())
            cluster_texts = [texts[i] for i in idxs]
            cluster_items = [items[i] for i in idxs]
            size = len(idxs)

            centroid = [
                sum(e[j] for e in [embeddings[i] for i in idxs]) / size
                for j in range(len(embeddings[0]))
            ]
            # Normalize centroid for cosine similarity.
            centroid_norm = normalize_embeddings([centroid])[0]

            # Similarity per item for evidence selection / members table.
            sims = []
            for i in idxs:
                v = normed[i]
                sim = float(sum(a * b for a, b in zip(v, centroid_norm)))
                sims.append((i, sim))
            sims.sort(key=lambda t: t[1], reverse=True)

            bundle_llm = bool(params.get("bundle_llm", True))
            bundle_deliberation_raw = {}
            if bundle_llm:
                bundle = analyze_cluster_bundle([texts[i] for i, _ in sims], repo_grounding=repo_reasoning_context)
                summary = bundle.get("pain_point") or ""
                feature = {
                    "title": bundle.get("title"),
                    "rationale": bundle.get("rationale"),
                    "tasks": bundle.get("tasks") or [],
                }
                bundle_deliberation_raw = bundle.get("deliberation") if isinstance(bundle.get("deliberation"), dict) else {}
                llm_score = float(bundle.get("score") or 5.0)
            else:
                summary = summarize(cluster_texts)
                feature = propose_feature(summary, repo_grounding=repo_reasoning_context)
                llm_score = score_feature(feature)

            clusters.append(
                {
                    "id": cluster_id,
                    "label": f"cluster-{label}",
                    "summary": summary,
                    "size": size,
                    "centroid": centroid,
                }
            )

            for i, sim in sims:
                members_rows.append((cluster_id, str(items[i]["id"]), sim))

            mean_ts = None
            ts_list = [i.get("timestamp") for i in cluster_items if i.get("timestamp")]
            if ts_list:
                mean_ts = datetime.fromtimestamp(
                    sum(t.timestamp() for t in ts_list) / len(ts_list)
                )

            final_score = compute_scores(size, max_size, mean_ts, llm_score)
            # Underlying signals (0..1) for LLM-as-judge calibration within this run.
            freq_ratio = (size / max_size) if max_size > 0 else 0.0
            recency = 0.0
            if mean_ts:
                import math
                from datetime import datetime as _dt

                now = _dt.utcnow().timestamp()
                half_life = 30 * 24 * 3600
                age = max(0.0, now - mean_ts.timestamp())
                recency = math.exp(-math.log(2) * age / half_life)

            evidence = [
                {
                    "feedback_id": str(items[i]["id"]),
                    "source": items[i]["source"],
                    "snippet": items[i]["text"][:240],
                }
                for i, _ in sims[:5]
            ]

            feature_for_deliberation = {
                "title": feature.get("title", "Feature proposal"),
                "rationale": feature.get("rationale", summary),
                "tasks": feature.get("tasks", []),
                "evidence": evidence,
                "pain_point": summary,
            }
            deliberation = normalize_deliberation(
                bundle_deliberation_raw if bundle_llm else (feature.get("deliberation") or {}),
                feature=feature_for_deliberation,
                llm_score_1_10=llm_score,
            )

            proposal_id = str(uuid4())
            freq_ratios[proposal_id] = float(max(0.0, min(1.0, freq_ratio)))
            recency_scores[proposal_id] = float(max(0.0, min(1.0, recency)))

            proposals.append(
                {
                    "id": proposal_id,
                    "title": feature.get("title", "Feature proposal"),
                    "rationale": feature.get("rationale", summary),
                    "tasks": feature.get("tasks", []),
                    "score": final_score,
                    "evidence": evidence,
                    "pain_point": summary,
                    "deliberation": deliberation,
                }
            )

        judge_enabled = bool(params.get("judge_enabled", True)) and bool(getattr(settings, "JUDGE_ENABLED", True))
        if judge_enabled and proposals:
            try:
                max_cands = int(params.get("judge_max_candidates", getattr(settings, "JUDGE_MAX_CANDIDATES", 12)) or 12)
                proposals, _ = apply_judge_scores(
                    proposals,
                    frequency_ratios=freq_ratios,
                    recency_scores=recency_scores,
                    max_candidates=max(3, min(20, max_cands)),
                )
            except Exception:
                # Judge failures should not prevent analysis output.
                pass

        insert_clusters(run_id, clusters)
        insert_cluster_members(members_rows)
        insert_feature_proposals(run_id, proposals)
        update_run_status(run_id, "completed")
    except Exception:
        update_run_status(run_id, "failed")
        raise


def run_pipeline_for_run(run_id: str, sources: Optional[List[str]], since: Optional[str], params: dict) -> None:
    _run_pipeline(run_id, sources, since, params)


def run_pipeline(sources: Optional[List[str]], since: Optional[str], params: dict) -> str:
    run_id = create_run(params=params, status="running")
    _run_pipeline(run_id, sources, since, params)
    return run_id
