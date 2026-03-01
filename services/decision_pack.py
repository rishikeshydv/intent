from __future__ import annotations

import re
from typing import Any, Dict, List


_COPY_SCOPE_MARKERS = [
    "copy",
    "text",
    "messaging",
    "hero section",
    "hero",
    "wording",
    "headline",
    "label",
    "cta text",
    "replace",
]

_NOISY_TASK_MARKERS = [
    "notify marketing",
    "content team",
    "marketing team",
    "deploy updated website to staging",
    "deploy the change to production",
    "monitor user engagement metrics",
    "analytics event",
    "logging or analytics",
]


def _dedupe_tasks(tasks: List[str]) -> List[str]:
    out: List[str] = []
    seen: set[str] = set()
    for t in tasks:
        s = str(t or "").strip()
        if not s:
            continue
        key = re.sub(r"\s+", " ", s).strip().lower()
        if key in seen:
            continue
        seen.add(key)
        out.append(s)
    return out


def _looks_like_copy_change(top_feature: dict) -> bool:
    title = str(top_feature.get("title") or "").lower()
    rationale = str(top_feature.get("rationale") or "").lower()
    tasks = " ".join(str(t or "") for t in (top_feature.get("tasks") or []))
    evidence = " ".join(str((e or {}).get("snippet") or "") for e in (top_feature.get("evidence") or []) if isinstance(e, dict))
    hay = " ".join([title, rationale, tasks.lower(), evidence.lower()])
    return any(m in hay for m in _COPY_SCOPE_MARKERS)


def _compact_copy_tasks(tasks: List[str], title: str) -> List[str]:
    # Keep any concrete "replace text" task if present, but drop deployment/marketing/analytics noise.
    filtered: List[str] = []
    for t in tasks:
        low = t.lower()
        if any(m in low for m in _NOISY_TASK_MARKERS):
            continue
        filtered.append(t)
    filtered = _dedupe_tasks(filtered)

    concrete = []
    for t in filtered:
        low = t.lower()
        if any(k in low for k in ["replace", "update", "change"]) and any(k in low for k in ["text", "copy", "messag", "hero", "headline", "label"]):
            concrete.append(t)
    if concrete:
        base_first = concrete[0]
    else:
        base_first = f"Update the hero copy/text to match the requested wording for: {title or 'the requested change'}."

    compact = [
        base_first,
        "Verify the updated text appears in the correct hero section and remains unchanged across desktop and mobile breakpoints.",
        "Confirm no layout or styling regressions were introduced by the text change.",
    ]
    return _dedupe_tasks(compact)


def _normalize_decision_tasks(top_feature: dict) -> List[str]:
    tasks_raw = top_feature.get("tasks")
    tasks: List[str] = []
    if isinstance(tasks_raw, list):
        for t in tasks_raw[:20]:
            s = str(t or "").strip()
            if s:
                tasks.append(s)
    tasks = _dedupe_tasks(tasks)
    if _looks_like_copy_change(top_feature):
        return _compact_copy_tasks(tasks, str(top_feature.get("title") or "").strip())
    return tasks


def build_decision_pack(top_feature: dict, analysis_run_id: str, security_mode: str) -> Dict[str, Any]:
    title = str(top_feature.get("title") or "Feature proposal").strip()
    rationale = str(top_feature.get("rationale") or "").strip()
    tasks = _normalize_decision_tasks(top_feature)

    score = top_feature.get("score")
    judge = top_feature.get("judge") if isinstance(top_feature.get("judge"), dict) else {}
    deliberation = top_feature.get("deliberation") if isinstance(top_feature.get("deliberation"), dict) else {}
    repo_impact_hypothesis = (
        top_feature.get("repo_impact_hypothesis")
        if isinstance(top_feature.get("repo_impact_hypothesis"), dict)
        else {}
    )
    patch_contract = top_feature.get("patch_contract") if isinstance(top_feature.get("patch_contract"), dict) else {}

    spec = {
        "problem": rationale,
        "proposed_outcome": title,
        "acceptance_criteria": tasks[:8],
    }

    jira_issues = [{"summary": title, "description": rationale}] + [
        {"summary": f"Task: {t[:120]}", "description": t} for t in tasks[:10]
    ]
    linear_issues = [{"title": title, "description": rationale}] + [
        {"title": t[:120], "description": t} for t in tasks[:10]
    ]

    return {
        "analysis_run_id": analysis_run_id,
        "security_mode": security_mode,
        "title": title,
        "rationale": rationale,
        "score": score,
        "judge": {
            "why": judge.get("why"),
            "confidence": judge.get("confidence"),
        },
        "deliberation": deliberation,
        "repo_impact_hypothesis": repo_impact_hypothesis,
        "patch_contract": patch_contract,
        "spec": spec,
        "tasks": tasks,
        "exports": {
            "jira": jira_issues,
            "linear": linear_issues,
        },
    }


def decision_pack_markdown(pack: Dict[str, Any]) -> str:
    title = str(pack.get("title") or "Feature proposal").strip()
    rationale = str(pack.get("rationale") or "").strip()
    mode = str(pack.get("security_mode") or "mode0").strip()
    analysis_run_id = str(pack.get("analysis_run_id") or "").strip()
    score = pack.get("score")
    judge = pack.get("judge") if isinstance(pack.get("judge"), dict) else {}
    tasks = pack.get("tasks") if isinstance(pack.get("tasks"), list) else []
    deliberation = pack.get("deliberation") if isinstance(pack.get("deliberation"), dict) else {}
    repo_impact = pack.get("repo_impact_hypothesis") if isinstance(pack.get("repo_impact_hypothesis"), dict) else {}

    lines = []
    lines.append(f"# Decision Pack: {title}")
    lines.append("")
    lines.append(f"- Analysis run: `{analysis_run_id}`")
    lines.append(f"- Security mode: `{mode}`")
    if isinstance(score, (int, float)):
        lines.append(f"- Score: `{float(score):.4f}`")
    conf = judge.get("confidence")
    if isinstance(conf, (int, float)):
        lines.append(f"- Judge confidence: `{float(conf):.2f}`")
    lines.append("")
    lines.append("## Why this")
    lines.append("")
    lines.append(rationale or "(no rationale provided)")
    lines.append("")
    lines.append("## Tasks")
    lines.append("")
    if tasks:
        for t in tasks[:20]:
            lines.append(f"- {str(t)}")
    else:
        lines.append("- (no tasks generated)")
    if deliberation:
        lines.append("")
        lines.append("## Structured Deliberation")
        lines.append("")
        problem = str(deliberation.get("problem_statement") or "").strip()
        if problem:
            lines.append(f"- Problem: {problem}")
        affected = str(deliberation.get("who_is_affected") or "").strip()
        if affected:
            lines.append(f"- Affected users: {affected}")
        scope = (deliberation.get("scope") or {}) if isinstance(deliberation.get("scope"), dict) else {}
        scope_class = str(scope.get("class") or "").strip()
        if scope_class:
            lines.append(f"- Scope class: `{scope_class}`")
        blast = (deliberation.get("blast_radius") or {}) if isinstance(deliberation.get("blast_radius"), dict) else {}
        blast_level = str(blast.get("level") or "").strip()
        if blast_level:
            lines.append(f"- Blast radius: `{blast_level}`")
        for label, key in [("Why build", "why_build"), ("Why not now / risks", "why_not_now"), ("Unknowns", "unknowns")]:
            vals = deliberation.get(key)
            if isinstance(vals, list) and vals:
                lines.append(f"- {label}:")
                for v in vals[:4]:
                    lines.append(f"  - {str(v)}")
        areas = deliberation.get("codebase_areas")
        if isinstance(areas, list) and areas:
            lines.append("- Codebase areas:")
            for a in areas[:6]:
                lines.append(f"  - {str(a)}")
    if repo_impact:
        lines.append("")
        lines.append("## Repo Impact Hypothesis")
        lines.append("")
        areas = repo_impact.get("areas")
        if isinstance(areas, list) and areas:
            lines.append(f"- Likely areas: {', '.join(str(a) for a in areas[:6])}")
        likely_files = repo_impact.get("likely_files")
        if isinstance(likely_files, list) and likely_files:
            lines.append("- Likely files:")
            for f in likely_files[:8]:
                if not isinstance(f, dict):
                    continue
                path = str(f.get("path") or "").strip()
                why = str(f.get("why") or "").strip()
                if path:
                    lines.append(f"  - `{path}`" + (f" — {why}" if why else ""))
    lines.append("")
    lines.append("## Built with Intent")
    lines.append("")
    lines.append("Built with Intent -> https://tryintent.dev")

    return "\n".join(lines).strip() + "\n"
