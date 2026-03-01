from __future__ import annotations

import re
from typing import Any, Dict, List, Optional

from services.repo_context import RepoContextPack


_SCOPE_COPY_MARKERS = [
    "copy",
    "text",
    "wording",
    "messaging",
    "headline",
    "hero",
    "label",
    "button text",
    "cta",
    "rename text",
]

_SCOPE_UI_MARKERS = [
    "ui",
    "layout",
    "screen",
    "page",
    "component",
    "button",
    "form",
    "dashboard",
    "modal",
]

_SCOPE_SYSTEM_MARKERS = [
    "pipeline",
    "integration",
    "oauth",
    "sync",
    "scheduler",
    "autopilot",
    "database",
    "index",
    "retrieval",
    "queue",
    "worker",
    "api",
    "security",
    "auth",
    "permissions",
    "access control",
]


def _clean_text(v: Any, max_len: int = 400) -> str:
    s = str(v or "").strip()
    s = re.sub(r"\s+", " ", s)
    return s[:max_len]


def _list_of_str(v: Any, max_items: int = 8, max_len: int = 220) -> List[str]:
    out: List[str] = []
    seen: set[str] = set()
    if isinstance(v, str):
        candidates = [x.strip("- ").strip() for x in v.splitlines() if x.strip()]
    elif isinstance(v, list):
        candidates = [str(x or "").strip() for x in v]
    else:
        candidates = []
    for item in candidates:
        item = _clean_text(item, max_len=max_len)
        if not item:
            continue
        key = item.lower()
        if key in seen:
            continue
        seen.add(key)
        out.append(item)
        if len(out) >= max_items:
            break
    return out


def _clamp01(v: Any, default: float) -> float:
    try:
        f = float(v)
    except Exception:
        return default
    return max(0.0, min(1.0, f))


def _level_from_score(score_0_1: float, *, low: float = 0.34, high: float = 0.67) -> str:
    if score_0_1 >= high:
        return "high"
    if score_0_1 >= low:
        return "medium"
    return "low"


def _feature_haystack(feature: dict) -> str:
    parts: List[str] = []
    parts.append(str(feature.get("title") or ""))
    parts.append(str(feature.get("rationale") or ""))
    tasks = feature.get("tasks") or []
    if isinstance(tasks, list):
        parts.extend(str(t or "") for t in tasks[:16])
    evidence = feature.get("evidence") or []
    if isinstance(evidence, list):
        for e in evidence[:6]:
            if isinstance(e, dict):
                parts.append(str(e.get("snippet") or ""))
            else:
                parts.append(str(e or ""))
    return " ".join(parts).lower()


def _path_kind(path: str) -> str:
    p = str(path or "").strip().lower()
    if not p:
        return "other"
    name = p.rsplit("/", 1)[-1]
    if name in {"readme.md", "license", "changelog.md"} or p.endswith((".md", ".rst", ".txt")):
        return "docs"
    if any(p.endswith(ext) for ext in (".json", ".yaml", ".yml", ".toml", ".ini", ".cfg", ".env", ".env.example", ".lock")):
        return "config"
    if any(seg in p for seg in ("/infra/", "/scripts/")):
        return "ops"
    if any(p.endswith(ext) for ext in (".tsx", ".ts", ".jsx", ".js", ".py", ".go", ".rs", ".java")):
        return "source"
    return "other"


def _looks_ui_source_path(path: str) -> bool:
    p = str(path or "").lower()
    return _path_kind(p) == "source" and any(seg in p for seg in ("/app/", "/pages/", "/components/", "/ui/", "/web/"))


def _literal_replacements(feature: dict) -> List[Dict[str, str]]:
    topo = feature.get("task_topology") if isinstance(feature.get("task_topology"), dict) else {}
    rows = topo.get("literal_replacements") if isinstance(topo.get("literal_replacements"), list) else []
    out: List[Dict[str, str]] = []
    for row in rows[:6]:
        if not isinstance(row, dict):
            continue
        old = str(row.get("old") or "").strip()
        new = str(row.get("new") or "").strip()
        if old and new and old != new:
            out.append({"old": old, "new": new})
    return out


def infer_scope_class(feature: dict) -> str:
    hay = _feature_haystack(feature)
    if any(m in hay for m in _SCOPE_COPY_MARKERS):
        return "copy"
    if any(m in hay for m in _SCOPE_SYSTEM_MARKERS):
        return "system"
    if any(m in hay for m in _SCOPE_UI_MARKERS):
        return "small_ui"
    if any(m in hay for m in ["workflow", "process", "approval", "review queue", "handoff"]):
        return "workflow"
    return "small_ui"


def _blast_radius_for_scope(scope_class: str) -> dict:
    if scope_class == "copy":
        return {"level": "low", "description": "Likely limited to visible text/content in one or a few UI files."}
    if scope_class == "small_ui":
        return {"level": "low", "description": "Likely limited to UI components/pages with minor behavior or layout changes."}
    if scope_class == "workflow":
        return {"level": "medium", "description": "May span API, orchestration logic, and UI flow/state for one workflow."}
    if scope_class == "system":
        return {"level": "high", "description": "Can affect multiple modules/services and requires careful compatibility checks."}
    return {"level": "medium", "description": "Unknown scope; inspect affected modules before implementing."}


def _expected_file_range(scope_class: str) -> dict:
    if scope_class == "copy":
        return {"min": 1, "max": 3}
    if scope_class == "small_ui":
        return {"min": 1, "max": 6}
    if scope_class == "workflow":
        return {"min": 2, "max": 10}
    if scope_class == "system":
        return {"min": 4, "max": 20}
    return {"min": 1, "max": 8}


def _default_why_build(feature: dict) -> List[str]:
    rationale = _clean_text(feature.get("rationale") or "", max_len=800)
    out: List[str] = []
    if rationale:
        # Split on sentence boundaries and keep short, useful chunks.
        for sent in re.split(r"(?<=[.!?])\s+", rationale):
            s = _clean_text(sent, max_len=220)
            if s:
                out.append(s)
            if len(out) >= 3:
                break
    if not out:
        out.append("Addresses a user-reported pain point captured in fresh feedback.")
    return out[:3]


def _default_why_not_now(scope_class: str) -> List[str]:
    if scope_class == "copy":
        return [
            "If the wording is still being debated, finalize the exact approved copy before editing code.",
            "Avoid broad landing-page refactors for a copy-only change.",
        ]
    if scope_class == "small_ui":
        return [
            "Confirm the request is not masking a deeper workflow problem before widening scope.",
            "Keep changes localized unless evidence clearly points to a broader redesign.",
        ]
    if scope_class in {"workflow", "system"}:
        return [
            "Validate dependencies and integration constraints before committing to a large implementation.",
            "Split into a smaller first milestone if required systems are not ready yet.",
        ]
    return ["Clarify scope and success criteria before expanding implementation."]


def _default_codebase_areas(scope_class: str) -> List[str]:
    if scope_class == "copy":
        return ["UI copy / landing page content"]
    if scope_class == "small_ui":
        return ["Frontend page/component", "UI state/interaction logic"]
    if scope_class == "workflow":
        return ["Workflow orchestration", "API/backend route", "Frontend flow state"]
    if scope_class == "system":
        return ["Backend services", "Data/storage layer", "Integrations/API", "Frontend surfaces"]
    return ["Application code"]


def normalize_deliberation(
    raw: Any,
    *,
    feature: dict,
    llm_score_1_10: Optional[float] = None,
) -> Dict[str, Any]:
    """
    Convert LLM/free-form deliberation into a bounded, UI-safe structured artifact.
    This is not chain-of-thought; it is an explicit decision trace for auditability.
    """
    src = raw if isinstance(raw, dict) else {}
    scope_class = str((src.get("scope_class") or src.get("scope") or "")).strip().lower()
    if scope_class not in {"copy", "small_ui", "workflow", "system"}:
        scope_class = infer_scope_class(feature)

    score_hint = 0.5
    if llm_score_1_10 is not None:
        try:
            score_hint = max(0.0, min(1.0, float(llm_score_1_10) / 10.0))
        except Exception:
            score_hint = 0.5

    severity_score = _clamp01(src.get("severity_score_0_1"), default=score_hint)
    frequency_score = _clamp01(src.get("frequency_score_0_1"), default=0.5)
    business_score = _clamp01(src.get("business_value_score_0_1"), default=score_hint)
    confidence = _clamp01(src.get("confidence_0_1"), default=0.65)

    problem_statement = _clean_text(
        src.get("problem_statement") or src.get("problem") or feature.get("pain_point") or feature.get("rationale") or "",
        max_len=260,
    ) or "User feedback indicates a product issue worth addressing."

    who_is_affected = _clean_text(src.get("who_is_affected") or src.get("audience") or "", max_len=180)
    if not who_is_affected:
        who_is_affected = "Users represented in the current feedback cluster"

    why_build = _list_of_str(src.get("why_build"), max_items=4)
    if not why_build:
        why_build = _default_why_build(feature)

    why_not_now = _list_of_str(src.get("why_not_now"), max_items=4)
    if not why_not_now:
        why_not_now = _default_why_not_now(scope_class)

    unknowns = _list_of_str(src.get("unknowns"), max_items=4)
    if not unknowns and scope_class in {"workflow", "system"}:
        unknowns = ["Exact integration or dependency constraints may need validation in the target repo."]

    smallest_safe_change = _clean_text(src.get("smallest_safe_change"), max_len=240)
    if not smallest_safe_change:
        if scope_class == "copy":
            smallest_safe_change = "Change only the requested visible text and verify layout across breakpoints."
        elif scope_class == "small_ui":
            smallest_safe_change = "Implement the smallest localized UI change that satisfies the feedback."
        else:
            smallest_safe_change = "Ship a narrow first slice with explicit validation before broadening scope."

    codebase_areas = _list_of_str(src.get("codebase_areas"), max_items=6)
    if not codebase_areas:
        codebase_areas = _default_codebase_areas(scope_class)

    avoid_changes = _list_of_str(src.get("avoid_changes"), max_items=4)
    if not avoid_changes and scope_class == "copy":
        avoid_changes = ["Avoid unrelated layout/component refactors", "Avoid analytics/deploy/process work unless explicitly requested"]

    blast = _blast_radius_for_scope(scope_class)
    expected_range = _expected_file_range(scope_class)

    return {
        "version": 1,
        "problem_statement": problem_statement,
        "who_is_affected": who_is_affected,
        "why_build": why_build,
        "why_not_now": why_not_now,
        "severity": {
            "score_0_1": severity_score,
            "level": str(src.get("severity_level") or _level_from_score(severity_score)),
        },
        "frequency": {
            "score_0_1": frequency_score,
            "level": str(src.get("frequency_level") or _level_from_score(frequency_score)),
        },
        "business_value": {
            "score_0_1": business_score,
            "level": str(src.get("business_value_level") or _level_from_score(business_score)),
        },
        "scope": {
            "class": scope_class,
            "expected_file_change_count": expected_range,
        },
        "blast_radius": blast,
        "codebase_areas": codebase_areas,
        "smallest_safe_change": smallest_safe_change,
        "avoid_changes": avoid_changes,
        "unknowns": unknowns,
        "confidence_0_1": confidence,
    }


def build_repo_impact_hypothesis(feature: dict, context_pack: RepoContextPack) -> Dict[str, Any]:
    deliberation = feature.get("deliberation") if isinstance(feature.get("deliberation"), dict) else {}
    scope_class = str(((deliberation.get("scope") or {}).get("class") or infer_scope_class(feature))).lower()
    scope_range = _expected_file_range(scope_class)
    max_files = scope_range.get("max", 6)
    file_cap = min(max(2, max_files), 8)

    supporting_files: List[Dict[str, Any]] = []
    likely_candidates: List[tuple[float, Dict[str, Any]]] = []
    area_votes: dict[str, int] = {}
    literal_repls = _literal_replacements(feature)
    hay = _feature_haystack(feature)

    total_files = max(1, len(context_pack.files or []))
    for idx, f in enumerate((context_pack.files or [])[:file_cap]):
        path = str(getattr(f, "path", "") or "").strip()
        if not path:
            continue
        reason = _clean_text(getattr(f, "reason", "") or "retrieval match", max_len=180)
        summary = _clean_text(getattr(f, "summary", "") or "", max_len=220)
        snippet = str(getattr(f, "content", "") or "")
        snippet_l = snippet.lower()
        # Earlier-ranked retrieval hits are good supporting context.
        rank_conf = max(0.35, 1.0 - (idx / max(total_files, 1)) * 0.7)
        if scope_class == "copy":
            rank_conf = min(0.95, rank_conf + 0.1)
        supporting_files.append(
            {
                "path": path,
                "why": reason or summary or "retrieval match",
                "summary": summary,
                "confidence_0_1": round(rank_conf, 2),
            }
        )
        edit_score = rank_conf * 10.0
        kind = _path_kind(path)
        if kind == "source":
            edit_score += 8.0
        if _looks_ui_source_path(path) and (scope_class in {"copy", "small_ui"} or any(k in hay for k in ["hero", "landing", "headline", "button", "copy"])):
            edit_score += 10.0
        if kind in {"docs", "config", "ops"} and scope_class in {"copy", "small_ui"}:
            edit_score -= 10.0
        if "repo entrypoint" in reason.lower() and scope_class in {"copy", "small_ui"}:
            edit_score -= 8.0
        literal_match_modes: List[str] = []
        for repl in literal_repls:
            old = str(repl.get("old") or "")
            if not old:
                continue
            if old in snippet:
                edit_score += 22.0
                literal_match_modes.append("snippet-exact")
            elif old.lower() in snippet_l:
                edit_score += 16.0
                literal_match_modes.append("snippet-case-insensitive")
        likely_row = {
            "path": path,
            "why": reason or summary or "retrieval match",
            "summary": summary,
            "literal_match": literal_match_modes[:2] if literal_match_modes else [],
        }
        likely_candidates.append((edit_score, likely_row))
        for part in re.split(r"[/._-]+", path.lower()):
            if part in {"ui", "app", "page", "pages", "component", "components"}:
                area_votes["frontend/ui"] = area_votes.get("frontend/ui", 0) + 1
            elif part in {"api", "backend", "services", "service", "route", "routes"}:
                area_votes["backend/api"] = area_votes.get("backend/api", 0) + 1
            elif part in {"db", "storage", "schema", "sql", "migration"}:
                area_votes["data/storage"] = area_votes.get("data/storage", 0) + 1
            elif part in {"test", "tests", "spec"}:
                area_votes["tests"] = area_votes.get("tests", 0) + 1

    areas = [k for k, _ in sorted(area_votes.items(), key=lambda kv: kv[1], reverse=True)[:4]]
    if not areas:
        # Fallback to deliberation-level areas if retrieval file paths are not informative.
        areas = [str(x) for x in (deliberation.get("codebase_areas") or []) if str(x).strip()][:4]

    likely_candidates.sort(key=lambda x: x[0], reverse=True)
    likely_files: List[Dict[str, Any]] = []
    for score, row in likely_candidates[: max(file_cap, 2)]:
        path = str(row.get("path") or "")
        conf = max(0.2, min(0.98, (score / 30.0)))
        likely_files.append(
            {
                "path": path,
                "why": row.get("why") or "retrieval/editability match",
                "summary": row.get("summary") or "",
                "literal_match": row.get("literal_match") or [],
                "confidence_0_1": round(conf, 2),
            }
        )

    notes = (
        "Likely files are an edit-target hypothesis derived from retrieval matches plus editability signals "
        "(scope, path type, and literal/snippet evidence). Supporting files are broader context only."
    )

    return {
        "version": 1,
        "areas": areas,
        "likely_files": likely_files,
        "supporting_files": supporting_files[:10],
        "retrieval_terms": [str(t) for t in (context_pack.terms or [])[:20]],
        "notes": notes,
        "confidence_0_1": round(max([f.get("confidence_0_1", 0.0) for f in likely_files] + [0.4]), 2),
    }
