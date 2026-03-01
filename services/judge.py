from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any, Dict, List, Optional, Tuple

from config import settings
from services.llm import judge_chat


@dataclass
class JudgeCandidate:
    id: str
    title: str
    pain_point: str
    rationale: str
    tasks: list[str]
    frequency_ratio: float  # 0..1 (relative within this run)
    recency_score: float  # 0..1 (higher means more recent)
    evidence: list[dict]


def _clamp(x: float, lo: float, hi: float) -> float:
    return max(lo, min(hi, x))


def _try_parse_json_object(raw: str) -> dict:
    raw = (raw or "").strip()
    if not raw:
        return {}
    try:
        return json.loads(raw)
    except Exception:
        start = raw.find("{")
        end = raw.rfind("}")
        if start != -1 and end != -1 and end > start:
            try:
                return json.loads(raw[start : end + 1])
            except Exception:
                return {}
        return {}


def judge_rank_candidates(
    candidates: list[JudgeCandidate],
    *,
    temperature: float = 0.0,
    passes: int = 1,
) -> dict[str, Any]:
    """
    Robust "LLM-as-judge" ranker.

    Returns:
      {
        "ranked": [{"id": "...", "score_0_100": 0..100, "confidence_0_1": 0..1, "why": "...", "how_to_test": "..."}],
        "notes": "..."
      }
    """
    if not candidates:
        return {"ranked": [], "notes": "no candidates"}

    # Bound prompt size.
    cand_payload = []
    for c in candidates:
        cand_payload.append(
            {
                "id": c.id,
                "title": c.title,
                "pain_point": c.pain_point,
                "rationale": c.rationale,
                "tasks": c.tasks[:12],
                "signals": {
                    "frequency_ratio_0_1": round(float(c.frequency_ratio), 4),
                    "recency_score_0_1": round(float(c.recency_score), 4),
                },
                "evidence": (c.evidence or [])[:4],
            }
        )

    prompt = f"""
You are INTENT JUDGE.

Your job:
Rank product proposals for "what to build next" and assign CALIBRATED scores.

Calibration requirement:
- Scores are RELATIVE within this candidate set.
- Use the full range: best should be near 90-100, worst near 0-25 unless they are truly all similar.
- Prefer durable system-level improvements over shallow request-following.

Use only the provided info. Do not invent external metrics.

Rubric (weight it implicitly):
- Severity of pain
- Frequency/volume (use frequency_ratio)
- Business value / leverage
- Feasibility now (tasks complexity, unknowns)
- Recency / trend (use recency_score)
- Clarity of evidence (quotes/snippets)

Return STRICT JSON only with this schema:
{{
  "ranked": [
    {{
      "id": "must match a candidate id",
      "score_0_100": 0-100,
      "confidence_0_1": 0-1,
      "why": "1-3 sentences",
      "how_to_test": "1-2 sentences; focus on verification/observability"
    }}
  ],
  "notes": "optional short note about calibration assumptions"
}}

Candidates (JSON):
{json.dumps(cand_payload, indent=2)[:20000]}
""".strip()

    passes = max(1, int(passes or 1))
    objs: list[dict] = []
    for _ in range(passes):
        raw = judge_chat(prompt, temperature=temperature) or ""
        o = _try_parse_json_object(raw)
        if isinstance(o, dict) and o:
            objs.append(o)

    if not objs:
        return {"ranked": [], "notes": "judge returned invalid output"}

    # Aggregate multiple passes to reduce randomness.
    # If only one pass, this is just the single result.
    by_id: dict[str, list[dict]] = {}
    for obj in objs:
        ranked = obj.get("ranked")
        if not isinstance(ranked, list):
            continue
        for r in ranked:
            if not isinstance(r, dict):
                continue
            rid = str(r.get("id") or "").strip()
            if not rid:
                continue
            by_id.setdefault(rid, []).append(r)

    agg_ranked: list[dict] = []
    for cid in {c.id for c in candidates}:
        rows = by_id.get(cid) or []
        if not rows:
            agg_ranked.append({"id": cid, "score_0_100": 50.0, "confidence_0_1": 0.3, "why": "", "how_to_test": ""})
            continue
        scores = []
        confs = []
        why = ""
        how = ""
        for r in rows:
            try:
                scores.append(float(r.get("score_0_100")))
            except Exception:
                pass
            try:
                confs.append(float(r.get("confidence_0_1")))
            except Exception:
                pass
            if not why and str(r.get("why") or "").strip():
                why = str(r.get("why") or "").strip()
            if not how and str(r.get("how_to_test") or "").strip():
                how = str(r.get("how_to_test") or "").strip()
        s_f = sum(scores) / len(scores) if scores else 50.0
        c_f = sum(confs) / len(confs) if confs else 0.6
        agg_ranked.append(
            {
                "id": cid,
                "score_0_100": _clamp(s_f, 0.0, 100.0),
                "confidence_0_1": _clamp(c_f, 0.0, 1.0),
                "why": why,
                "how_to_test": how,
            }
        )

    # Re-wrap as the normal output shape for downstream validation/normalization.
    obj = {"ranked": agg_ranked, "notes": str(objs[0].get("notes") or "").strip()}
    ranked = obj.get("ranked")
    if not isinstance(ranked, list):
        return {"ranked": [], "notes": "judge returned invalid output"}

    # Validate + normalize.
    ids = {c.id for c in candidates}
    seen: set[str] = set()
    out: list[dict] = []
    for r in ranked[: len(ids)]:
        if not isinstance(r, dict):
            continue
        rid = str(r.get("id") or "").strip()
        if not rid or rid not in ids or rid in seen:
            continue
        seen.add(rid)

        s = r.get("score_0_100")
        try:
            s_f = float(s)
        except Exception:
            s_f = 50.0
        s_f = _clamp(s_f, 0.0, 100.0)

        conf = r.get("confidence_0_1")
        try:
            conf_f = float(conf)
        except Exception:
            conf_f = 0.6
        conf_f = _clamp(conf_f, 0.0, 1.0)

        out.append(
            {
                "id": rid,
                "score_0_100": s_f,
                "confidence_0_1": conf_f,
                "why": str(r.get("why") or "").strip(),
                "how_to_test": str(r.get("how_to_test") or "").strip(),
            }
        )

    # Ensure every candidate has some score (fallback to middle).
    missing = [cid for cid in ids if cid not in seen]
    for cid in missing:
        out.append({"id": cid, "score_0_100": 50.0, "confidence_0_1": 0.3, "why": "", "how_to_test": ""})

    # Sort descending score.
    out.sort(key=lambda x: float(x.get("score_0_100") or 0.0), reverse=True)
    return {"ranked": out, "notes": str(obj.get("notes") or "").strip() if isinstance(obj, dict) else ""}


def apply_judge_scores(
    proposals: list[dict],
    *,
    frequency_ratios: dict[str, float],
    recency_scores: dict[str, float],
    max_candidates: int,
) -> Tuple[list[dict], Optional[dict]]:
    """
    Mutates proposal scores in-place (but returns list for convenience).
    Each proposal is expected to have keys:
      - id, title, rationale, tasks, evidence, (optional) pain_point
    """
    # Limit to top candidates based on existing score to keep prompt bounded.
    ordered = list(proposals)
    ordered.sort(key=lambda p: float(p.get("score") or 0.0), reverse=True)
    top = ordered[:max_candidates]

    cands: list[JudgeCandidate] = []
    for p in top:
        pid = str(p.get("id") or "").strip()
        cands.append(
            JudgeCandidate(
                id=pid,
                title=str(p.get("title") or "").strip(),
                pain_point=str(p.get("pain_point") or "").strip(),
                rationale=str(p.get("rationale") or "").strip(),
                tasks=[str(t) for t in (p.get("tasks") or []) if str(t).strip()][:12],
                frequency_ratio=float(frequency_ratios.get(pid, 0.0) or 0.0),
                recency_score=float(recency_scores.get(pid, 0.0) or 0.0),
                evidence=list(p.get("evidence") or [])[:4],
            )
        )

    passes = int(getattr(settings, "JUDGE_NUM_PASSES", 1) or 1)
    judge_out = judge_rank_candidates(cands, temperature=0.0, passes=passes)
    ranked = judge_out.get("ranked") if isinstance(judge_out, dict) else None
    if not isinstance(ranked, list) or not ranked:
        return proposals, None

    score_by_id: dict[str, dict] = {str(r.get("id")): r for r in ranked if isinstance(r, dict)}
    for p in proposals:
        pid = str(p.get("id") or "").strip()
        if pid not in score_by_id:
            continue
        r = score_by_id[pid]
        pre = float(p.get("score") or 0.0)
        judge_score = float(r.get("score_0_100") or 50.0) / 100.0
        judge_conf = float(r.get("confidence_0_1") or 0.6)

        # Use judge as primary, but keep a tiny amount of the old score as a stabilizer.
        blended = 0.9 * judge_score + 0.1 * pre
        p["score"] = _clamp(blended, 0.0, 1.0)
        p["judge"] = {
            "pre_score": pre,
            "judge_score": judge_score,
            "confidence": judge_conf,
            "why": str(r.get("why") or "").strip(),
            "how_to_test": str(r.get("how_to_test") or "").strip(),
            "notes": str(judge_out.get("notes") or "").strip(),
        }

    return proposals, judge_out
