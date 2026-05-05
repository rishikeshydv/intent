from __future__ import annotations

import difflib
import json
import re
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, List, Optional


@dataclass
class PlannedRegion:
    path: str
    start_line: int
    end_line: int
    anchor_text: str
    score: float
    reason: str


_LITERAL_REPLACE_PATTERNS = [
    re.compile(r'replace\s+the\s+"([^"]{2,300})"\s+.*?\s+with\s+"([^"]{2,300})"', re.IGNORECASE | re.DOTALL),
    re.compile(r"replace\s+the\s+'([^']{2,300})'\s+.*?\s+with\s+'([^']{2,300})'", re.IGNORECASE | re.DOTALL),
    re.compile(r'from\s+"([^"]{2,300})"\s+to\s+"([^"]{2,300})"', re.IGNORECASE | re.DOTALL),
    re.compile(r"from\s+'([^']{2,300})'\s+to\s+'([^']{2,300})'", re.IGNORECASE | re.DOTALL),
    re.compile(r'change\s+"([^"]{2,300})"\s+to\s+"([^"]{2,300})"', re.IGNORECASE | re.DOTALL),
    re.compile(r"change\s+'([^']{2,300})'\s+to\s+'([^']{2,300})'", re.IGNORECASE | re.DOTALL),
]

_COMMON_FIELD_CANONICAL_NAMES = {
    "phone number": ("phone", "Phone number"),
    "phone": ("phone", "Phone number"),
    "mobile number": ("phone", "Phone number"),
    "telephone number": ("phone", "Phone number"),
    "company phone number": ("phone", "Company phone number"),
    "contact number": ("phone", "Contact number"),
    "website": ("website", "Website"),
    "company website": ("website", "Company website"),
    "linkedin": ("linkedin_url", "LinkedIn"),
    "linkedin url": ("linkedin_url", "LinkedIn URL"),
}


def _clean(s: Any, max_len: int = 400) -> str:
    x = str(s or "").strip()
    x = re.sub(r"\s+", " ", x)
    return x[:max_len]


def _feature_text_parts(feature: dict) -> list[str]:
    parts = [str(feature.get("title") or ""), str(feature.get("rationale") or "")]
    tasks = feature.get("tasks") or []
    if isinstance(tasks, list):
        parts.extend(str(t or "") for t in tasks[:20])
    evidence = feature.get("evidence") or []
    if isinstance(evidence, list):
        for e in evidence[:8]:
            if isinstance(e, dict):
                parts.append(str(e.get("snippet") or ""))
            else:
                parts.append(str(e or ""))
    return [p for p in parts if p]


def extract_literal_replacements(feature: dict) -> list[dict[str, str]]:
    matches: list[dict[str, str]] = []
    seen: set[tuple[str, str]] = set()
    for text in _feature_text_parts(feature):
        for rx in _LITERAL_REPLACE_PATTERNS:
            for m in rx.finditer(text):
                old = _clean(m.group(1), max_len=400)
                new = _clean(m.group(2), max_len=400)
                if not old or not new or old == new:
                    continue
                key = (old.lower(), new.lower())
                if key in seen:
                    continue
                seen.add(key)
                matches.append({"old": old, "new": new})
                if len(matches) >= 4:
                    return matches
    return matches


def _field_key_from_phrase(raw: str) -> tuple[str, str] | None:
    phrase = _clean(raw, 120)
    if not phrase:
        return None
    low = phrase.lower()
    if low in _COMMON_FIELD_CANONICAL_NAMES:
        key, label = _COMMON_FIELD_CANONICAL_NAMES[low]
        return key, label
    low = re.sub(r"\b(the|a|an)\b", " ", low)
    low = re.sub(r"\b(field|input)\b", " ", low)
    low = re.sub(r"[^a-z0-9 ]+", " ", low)
    low = re.sub(r"\s+", " ", low).strip()
    if not low:
        return None
    # Reduce "phone number" -> "phone", preserve meaningful suffixes otherwise.
    key_parts = [p for p in low.split(" ") if p]
    if key_parts[-1] == "number" and len(key_parts) >= 2:
        key_parts = key_parts[:-1]
    key = "_".join(key_parts)
    if len(key) < 2:
        return None
    label = " ".join(p.capitalize() for p in key_parts)
    return key, label


def extract_field_addition_invariants(feature: dict) -> list[dict[str, Any]]:
    text_parts = _feature_text_parts(feature)
    text = " ".join(text_parts)
    text_low = text.lower()
    if "form" not in text_low:
        return []

    patterns = [
        re.compile(
            r"\badd\s+(?:a|an|the)?\s*([a-z0-9][a-z0-9 _/-]{1,60}?)\s+field\b",
            re.IGNORECASE,
        ),
        re.compile(
            r"\bcollects?\s+the\s+([a-z0-9][a-z0-9 _/-]{1,60}?)(?:\b|[.,])",
            re.IGNORECASE,
        ),
        re.compile(
            r"\binclude\s+(?:the\s+)?([a-z0-9][a-z0-9 _/-]{1,60}?)\s+(?:field|in the form|on the form)\b",
            re.IGNORECASE,
        ),
    ]

    out: list[dict[str, Any]] = []
    seen_keys: set[str] = set()
    for rx in patterns:
        for m in rx.finditer(text):
            raw_field = _clean(m.group(1), 80)
            parsed = _field_key_from_phrase(raw_field)
            if not parsed:
                continue
            key, label = parsed
            if key in seen_keys:
                continue
            seen_keys.add(key)
            surfaces = ["ui_input", "submit_payload"]
            # Contract/type changes are expected in typed apps when adding a collected form field.
            if any(tok in text_low for tok in ["payload", "type", "interface", "schema", "collect"]):
                surfaces.append("payload_type")
            aliases = [raw_field, label, key]
            if key == "phone":
                aliases.extend(["phone number", "phone"])
            out.append(
                {
                    "field_key": key,
                    "display_label": label,
                    "aliases": [a for a in aliases if a][:8],
                    "required_surfaces": list(dict.fromkeys(surfaces)),
                    "reason": "Feedback requests adding a form field / collected input",
                }
            )
            if len(out) >= 4:
                return out
    return out


def classify_task_topology(feature: dict) -> dict[str, Any]:
    deliberation = feature.get("deliberation") if isinstance(feature.get("deliberation"), dict) else {}
    scope = (deliberation.get("scope") or {}) if isinstance(deliberation.get("scope"), dict) else {}
    scope_class = str(scope.get("class") or "").strip().lower()
    text = " ".join(_feature_text_parts(feature)).lower()

    literal_replacements = extract_literal_replacements(feature)
    field_additions = extract_field_addition_invariants(feature)
    reasons: list[str] = []
    if literal_replacements:
        reasons.append("explicit before/after text replacement found in feedback/evidence")
    if field_additions:
        reasons.append("form field addition intent detected with required data-flow surfaces")

    if field_additions:
        topology = "form_data_flow_field_addition"
    elif scope_class == "copy" or literal_replacements:
        topology = "literal_text_change" if literal_replacements else "content_messaging_change"
    elif scope_class == "small_ui":
        if any(k in text for k in ["click", "button", "toggle", "form", "modal", "layout", "render"]):
            topology = "localized_ui_behavior_change"
        else:
            topology = "localized_ui_change"
    elif scope_class == "workflow":
        topology = "workflow_orchestration_change"
    elif scope_class == "system":
        if any(k in text for k in ["api", "endpoint", "route", "oauth", "auth"]):
            topology = "backend_api_or_integration_change"
        else:
            topology = "cross_cutting_system_change"
    else:
        topology = "general_code_change"

    if scope_class:
        reasons.append(f"deliberation scope class: {scope_class}")
    conf = 0.7
    if literal_replacements:
        conf = 0.95
    elif field_additions:
        conf = 0.9
    elif scope_class in {"workflow", "system"}:
        conf = 0.8
    elif scope_class in {"copy", "small_ui"}:
        conf = 0.85

    return {
        "version": 1,
        "topology": topology,
        "confidence_0_1": round(conf, 2),
        "reasons": reasons[:6],
        "literal_replacements": literal_replacements,
        "field_additions": field_additions,
    }


def _resolve_page_surface(feature: dict) -> dict[str, Any]:
    text_parts = _feature_text_parts(feature)
    text = " ".join(text_parts).lower()
    title = str(feature.get("title") or "").lower()

    surface = {
        "label": None,
        "confidence_0_1": 0.0,
        "preferred_path_patterns": [],
        "avoid_path_patterns": [],
        "reasons": [],
    }

    def _set(label: str, conf: float, preferred: list[str], avoid: list[str], reason: str) -> None:
        surface["label"] = label
        surface["confidence_0_1"] = round(conf, 2)
        surface["preferred_path_patterns"] = preferred
        surface["avoid_path_patterns"] = avoid
        surface["reasons"] = [reason]

    if any(k in text for k in ["landing page", "homepage", "home page"]) or ("landing" in title and "page" in title):
        _set(
            "landing_page",
            0.95,
            [r"(^|/)app/page\.tsx$", r"(^|/)pages/index\.(tsx|jsx|ts|js)$"],
            [
                r"/app/pilot/",
                r"/app/auth/",
                r"/app/security/",
                r"/app/cases/",
                r"/app/law_search/",
                r"/app/playground/",
                r"/app/login/",
            ],
            "Feedback explicitly references landing/home page",
        )
    elif "pilot page" in text:
        _set(
            "pilot_page",
            0.9,
            [r"/app/pilot/page\.tsx$"],
            [r"(^|/)app/page\.tsx$"],
            "Feedback explicitly references pilot page",
        )
    elif "auth page" in text or "login page" in text:
        _set(
            "auth_page",
            0.9,
            [r"/app/(auth|login)/page\.tsx$"],
            [r"(^|/)app/page\.tsx$"],
            "Feedback references auth/login page",
        )
    return surface


def _resolve_section_identity(feature: dict) -> dict[str, Any]:
    text = " ".join(_feature_text_parts(feature))
    text_low = text.lower()
    quoted: list[str] = []
    for rx in [r'"([^"]{2,100})"', r"'([^']{2,100})'"]:
        for m in re.finditer(rx, text):
            q = _clean(m.group(1), 120)
            if q and q.lower() not in [x.lower() for x in quoted]:
                quoted.append(q)

    section_name = ""
    reasons: list[str] = []
    for q in quoted:
        if f'"{q}" section'.lower() in text_low or f"'{q}' section".lower() in text_low or q.lower() in text_low:
            section_name = q
            reasons.append("Quoted section name referenced in feedback")
            break
    if not section_name:
        for marker in ["how it works", "platform", "what you get", "hero"]:
            if marker in text_low:
                section_name = marker
                reasons.append("Named section marker inferred from feedback")
                break

    terms: list[str] = []
    if section_name:
        terms.append(section_name)
        if "platform" in section_name.lower():
            terms.extend(["platform", "features"])
        if "how it works" in section_name.lower():
            terms.extend(["how it works", "step", "steps"])
        if "hero" in section_name.lower():
            terms.extend(["hero", "headline", "subheadline"])
    for t in re.findall(r"[A-Za-z][A-Za-z0-9_-]{2,}", text):
        tl = t.lower()
        if tl in {"section", "landing", "page", "content", "contents", "product", "features"}:
            continue
        if tl in [x.lower() for x in terms]:
            continue
        if len(terms) >= 8:
            break
        terms.append(t)

    return {
        "name": section_name or None,
        "terms": terms[:8],
        "confidence_0_1": 0.85 if section_name else 0.0,
        "reasons": reasons[:4],
    }


def build_patch_contract(feature: dict) -> dict[str, Any]:
    topology = classify_task_topology(feature)
    deliberation = feature.get("deliberation") if isinstance(feature.get("deliberation"), dict) else {}
    scope = (deliberation.get("scope") or {}) if isinstance(deliberation.get("scope"), dict) else {}
    expected_range = scope.get("expected_file_change_count") if isinstance(scope.get("expected_file_change_count"), dict) else {}
    expected_min = int(expected_range.get("min") or 1) if expected_range else 1
    expected_max = int(expected_range.get("max") or 8) if expected_range else 8
    avoid = [str(x) for x in (deliberation.get("avoid_changes") or []) if str(x).strip()][:8]
    smallest_safe_change = _clean(deliberation.get("smallest_safe_change") or "", max_len=240)
    literal_replacements = topology.get("literal_replacements") or []
    field_additions = [x for x in (topology.get("field_additions") or []) if isinstance(x, dict)]
    page_surface = _resolve_page_surface(feature)
    section_identity = _resolve_section_identity(feature)

    must_validate: list[dict[str, Any]] = []
    for repl in literal_replacements[:4]:
        if not isinstance(repl, dict):
            continue
        old = _clean(repl.get("old") or "", max_len=500)
        new = _clean(repl.get("new") or "", max_len=500)
        if old and new:
            must_validate.append({"type": "literal_replacement", "old": old, "new": new})

    required_field_additions = []
    for fld in field_additions[:6]:
        key = _clean(fld.get("field_key") or "", 80).lower().replace("-", "_")
        if not key:
            continue
        aliases = []
        for a in (fld.get("aliases") or []):
            s = _clean(a, 80)
            if s and s.lower() not in [x.lower() for x in aliases]:
                aliases.append(s)
        required_field_additions.append(
            {
                "field_key": key,
                "display_label": _clean(fld.get("display_label") or key, 80),
                "aliases": aliases[:8],
                "required_surfaces": [str(x) for x in (fld.get("required_surfaces") or []) if str(x).strip()][:6],
            }
        )

    operator_preferences = ["llm_patch"]
    if str(topology.get("topology") or "") == "literal_text_change" and must_validate:
        operator_preferences = ["literal_text_replace", "llm_patch"]
    elif str(topology.get("topology") or "") == "form_data_flow_field_addition":
        operator_preferences = ["localized_region_llm_patch", "llm_patch"]

    return {
        "version": 1,
        "task_topology": topology,
        "objective": {
            "title": _clean(feature.get("title") or "Feature proposal", max_len=180),
            "rationale": _clean(feature.get("rationale") or "", max_len=500),
            "smallest_safe_change": smallest_safe_change,
        },
        "invariants": {
            "expected_file_change_count": {"min": max(1, expected_min), "max": max(expected_min, expected_max)},
            "must_validate": must_validate,
            "required_field_additions": required_field_additions,
            "avoid_changes": avoid,
            "scope_class": str(scope.get("class") or "").strip() or None,
        },
        "repo_constraints": {
            "likely_edit_files": [],
            "context_supporting_files": [],
            "page_surface": page_surface,
            "section_identity": section_identity,
        },
        "operator_preferences": operator_preferences,
        "validator_thresholds": {
            "max_line_delta_soft": 40 if str(scope.get("class") or "") == "copy" else 300,
            "require_likely_file_overlap_for_low_scope": str(scope.get("class") or "") in {"copy", "small_ui"},
            "require_form_field_completeness": bool(required_field_additions),
        },
    }


def enrich_patch_contract_with_repo_impact(contract: dict, repo_impact_hypothesis: Optional[dict]) -> dict:
    out = dict(contract or {})
    repo_constraints = dict(out.get("repo_constraints") or {})
    hypothesis = repo_impact_hypothesis if isinstance(repo_impact_hypothesis, dict) else {}
    likely = []
    for row in (hypothesis.get("likely_files") or [])[:12]:
        if not isinstance(row, dict):
            continue
        p = str(row.get("path") or "").strip()
        if not p:
            continue
        likely.append({"path": p, "why": _clean(row.get("why") or "", 180), "confidence_0_1": row.get("confidence_0_1")})
    repo_constraints["likely_edit_files"] = likely
    supporting = []
    for row in (hypothesis.get("supporting_files") or [])[:12]:
        if not isinstance(row, dict):
            continue
        p = str(row.get("path") or "").strip()
        if not p:
            continue
        supporting.append({"path": p, "why": _clean(row.get("why") or "", 180)})
    if supporting:
        repo_constraints["context_supporting_files"] = supporting
    out["repo_constraints"] = repo_constraints
    return out


def _all_candidate_paths_from_contract_and_context(patch_contract: dict, context_pack: Any) -> list[str]:
    out: list[str] = []
    seen: set[str] = set()
    repo_constraints = (patch_contract or {}).get("repo_constraints") or {}
    for row in (repo_constraints.get("likely_edit_files") or [])[:40]:
        if not isinstance(row, dict):
            continue
        p = str(row.get("path") or "").strip().lstrip("./")
        if p and p not in seen:
            seen.add(p)
            out.append(p)
    for row in (repo_constraints.get("context_supporting_files") or [])[:40]:
        if not isinstance(row, dict):
            continue
        p = str(row.get("path") or "").strip().lstrip("./")
        if p and p not in seen:
            seen.add(p)
            out.append(p)
    if hasattr(context_pack, "files"):
        for f in (getattr(context_pack, "files", None) or [])[:40]:
            p = str(getattr(f, "path", "") or "").strip().lstrip("./")
            if p and p not in seen:
                seen.add(p)
                out.append(p)
    page_surface = repo_constraints.get("page_surface") if isinstance(repo_constraints.get("page_surface"), dict) else {}
    if page_surface:
        scored: list[tuple[float, str]] = []
        for p in out:
            scored.append((_page_surface_path_score(page_surface, p), p))
        scored.sort(key=lambda t: t[0], reverse=True)
        out = [p for _, p in scored]
    return out


def _anchor_terms_from_feature(feature: dict, patch_contract: dict) -> list[str]:
    terms: list[str] = []
    seen: set[str] = set()
    for repl in extract_literal_replacements(feature):
        old = str(repl.get("old") or "").strip()
        new = str(repl.get("new") or "").strip()
        for t in (old, new):
            if t and t.lower() not in seen:
                seen.add(t.lower())
                terms.append(t)
    text = " ".join(_feature_text_parts(feature))
    for m in re.finditer(r'"([^"]{3,120})"', text):
        q = _clean(m.group(1), 120)
        if q and q.lower() not in seen:
            seen.add(q.lower())
            terms.append(q)
    for m in re.finditer(r"'([^']{3,120})'", text):
        q = _clean(m.group(1), 120)
        if q and q.lower() not in seen:
            seen.add(q.lower())
            terms.append(q)
    topo = str((((patch_contract or {}).get("task_topology") or {}).get("topology")) or "")
    if topo in {"content_messaging_change", "localized_ui_change", "localized_ui_behavior_change"}:
        for t in ("how it works", "hero", "landing page"):
            if t not in seen and t in text.lower():
                seen.add(t)
                terms.append(t)
    for token in re.findall(r"[A-Za-z][A-Za-z0-9_-]{2,}", text):
        low = token.lower()
        if low in seen:
            continue
        if low in {"change", "section", "page", "users", "would", "could", "should", "please"}:
            continue
        if len(terms) >= 12:
            break
        seen.add(low)
        terms.append(token)
    return terms[:12]


def _scan_anchor_regions(path: str, text: str, anchor_terms: list[str], patch_contract: dict) -> list[PlannedRegion]:
    if not text:
        return []
    lines = text.splitlines()
    low_lines = [ln.lower() for ln in lines]
    normalized_lines = [_normalize_for_match(ln) for ln in lines]
    low_scope = _is_low_scope_content_change(patch_contract)
    page_surface = (((patch_contract or {}).get("repo_constraints") or {}).get("page_surface") or {})
    section_terms = _section_identity_terms(patch_contract)
    regions: list[PlannedRegion] = []
    for idx, line in enumerate(lines):
        line_low = low_lines[idx]
        line_norm = normalized_lines[idx]
        if not line_low.strip():
            continue
        score = 0.0
        matched_terms: list[str] = []
        for term in anchor_terms:
            t = str(term or "").strip()
            if not t:
                continue
            t_low = t.lower()
            t_norm = _normalize_for_match(t)
            matched = False
            if t_low and t_low in line_low:
                score += 7.0 if " " in t_low else 2.0
                matched = True
            elif t_norm and t_norm in line_norm:
                score += 5.0 if " " in t_norm else 1.5
                matched = True
            if matched:
                matched_terms.append(t)
        if not matched_terms:
            continue
        # Promote heading-like lines and list containers for section edits.
        if re.search(r"(?i)how it works|hero|steps?", line):
            score += 8.0
        if re.search(r"<h[1-6]|title|heading|steps?|timeline|list", line, re.IGNORECASE):
            score += 3.0
        if _looks_ui_path(path):
            score += 4.0
        if low_scope and _path_kind(path) == "source":
            score += 2.0
        score += _page_surface_path_score(page_surface, path)
        for st in section_terms[:6]:
            st_low = str(st).lower()
            st_norm = _normalize_for_match(st)
            if st_low and st_low in line_low:
                score += 6.0
            elif st_norm and st_norm in line_norm:
                score += 4.0
        span_radius = 30 if low_scope else 60
        start = max(1, idx + 1 - span_radius)
        end = min(len(lines), idx + 1 + span_radius)
        regions.append(
            PlannedRegion(
                path=path,
                start_line=start,
                end_line=end,
                anchor_text=_clean(line, 220),
                score=round(score, 2),
                reason=f"Matched anchor terms: {', '.join(matched_terms[:4])}",
            )
        )
    # Deduplicate near-identical regions within same file.
    regions.sort(key=lambda r: r.score, reverse=True)
    kept: list[PlannedRegion] = []
    for r in regions:
        too_close = False
        for k in kept:
            if k.path != r.path:
                continue
            if abs(k.start_line - r.start_line) <= 15:
                too_close = True
                break
        if not too_close:
            kept.append(r)
        if len(kept) >= 12:
            break
    return kept


def build_file_local_edit_plan(
    repo_dir: Path,
    feature: dict,
    patch_contract: dict,
    context_pack: Any,
    guidance: Optional[dict] = None,
) -> dict[str, Any]:
    guidance = guidance or {}
    low_scope = _is_low_scope_content_change(patch_contract)
    topology = str((((patch_contract or {}).get("task_topology") or {}).get("topology")) or "")
    anchor_terms = _anchor_terms_from_feature(feature, patch_contract)
    section_terms = _section_identity_terms(patch_contract)
    page_surface = (((patch_contract or {}).get("repo_constraints") or {}).get("page_surface") or {})
    candidate_paths = _all_candidate_paths_from_contract_and_context(patch_contract, context_pack)
    prefer_paths = [str(x).strip().lstrip("./") for x in (guidance.get("prefer_paths") or []) if str(x).strip()]
    avoid_paths = {str(x).strip().lstrip("./") for x in (guidance.get("avoid_paths") or []) if str(x).strip()}
    ordered = []
    seen: set[str] = set()
    for p in prefer_paths + candidate_paths:
        if not p or p in seen or p in avoid_paths:
            continue
        seen.add(p)
        ordered.append(p)

    regions: list[PlannedRegion] = []
    for p in ordered[:20]:
        if _path_kind(p) != "source":
            continue
        if low_scope and not _looks_ui_path(p):
            continue
        abs_path = (Path(repo_dir) / p).resolve()
        try:
            txt = abs_path.read_text(encoding="utf-8", errors="replace")
        except Exception:
            continue
        regions.extend(_scan_anchor_regions(p, txt, anchor_terms, patch_contract))
        if len(regions) >= 20:
            break

    regions.sort(key=lambda r: r.score, reverse=True)
    top_regions = regions[:8]
    primary = top_regions[0] if top_regions else None
    edit_shape = "general"
    feature_text = " ".join(_feature_text_parts(feature)).lower()
    if topology == "form_data_flow_field_addition":
        edit_shape = "form_field_addition"
    elif any(x in feature_text for x in ["add the 5th step", "add 5th step", "add a 5th step", "how it works"]):
        edit_shape = "section_list_item_insertion"
    elif topology in {"content_messaging_change", "literal_text_change"}:
        edit_shape = "copy_change"

    confidence = 0.0
    if primary:
        confidence = min(0.98, 0.45 + (primary.score / 25.0))
        if low_scope and _looks_ui_path(primary.path):
            confidence = min(0.99, confidence + 0.1)

    return {
        "version": 1,
        "low_scope": low_scope,
        "topology": topology,
        "edit_shape": edit_shape,
        "anchor_terms": anchor_terms[:12],
        "section_terms": section_terms[:10],
        "page_surface": page_surface if isinstance(page_surface, dict) else {},
        "candidate_files": ordered[:20],
        "primary_target": (
            {
                "path": primary.path,
                "start_line": primary.start_line,
                "end_line": primary.end_line,
                "anchor_text": primary.anchor_text,
                "score": primary.score,
                "reason": primary.reason,
            }
            if primary
            else None
        ),
        "regions": [
            {
                "path": r.path,
                "start_line": r.start_line,
                "end_line": r.end_line,
                "anchor_text": r.anchor_text,
                "score": r.score,
                "reason": r.reason,
            }
            for r in top_regions
        ],
        "confidence_0_1": round(confidence, 2),
    }


def build_patch_ir(feature: dict, patch_contract: dict, file_local_plan: Optional[dict], operator_plan: Optional[dict]) -> dict[str, Any]:
    topology = ((patch_contract or {}).get("task_topology") or {})
    invariants = (patch_contract or {}).get("invariants") or {}
    flp = file_local_plan if isinstance(file_local_plan, dict) else {}
    op = operator_plan if isinstance(operator_plan, dict) else {}
    ops: list[dict[str, Any]] = []
    target_path = str(op.get("target_path") or "").strip() or str(((flp.get("primary_target") or {}).get("path")) or "").strip()
    if op.get("operator") == "literal_text_replace":
        ops.append(
            {
                "type": "literal_text_replace",
                "target_file": target_path or None,
                "replacements": [x for x in (((topology or {}).get("literal_replacements") or [])) if isinstance(x, dict)][:6],
                "constraints": {"preserve_structure": True, "max_file_changes": 1},
            }
        )
    elif op.get("operator") == "localized_region_llm_patch":
        region = op.get("target_region") if isinstance(op.get("target_region"), dict) else {}
        ops.append(
            {
                "type": "localized_region_edit",
                "target_file": target_path or None,
                "region": {
                    "start_line": region.get("start_line"),
                    "end_line": region.get("end_line"),
                    "anchor_text": region.get("anchor_text"),
                    "anchor_terms": (flp.get("anchor_terms") or [])[:8],
                },
                "edit_shape": flp.get("edit_shape"),
                "constraints": {
                    "preserve_outside_region": True,
                    "smallest_safe_change": ((patch_contract or {}).get("objective") or {}).get("smallest_safe_change"),
                    "max_line_delta_soft": ((patch_contract or {}).get("validator_thresholds") or {}).get("max_line_delta_soft"),
                },
            }
        )
    else:
        ops.append(
            {
                "type": "llm_file_patch",
                "candidate_files": (op.get("candidate_paths") or [])[:12],
                "avoid_files": (op.get("avoid_paths") or [])[:12],
                "constraints": {
                    "max_file_changes": ((invariants.get("expected_file_change_count") or {}).get("max")),
                    "max_line_delta_soft": ((patch_contract or {}).get("validator_thresholds") or {}).get("max_line_delta_soft"),
                },
            }
        )
    return {
        "version": 1,
        "strategy": {
            "topology": topology.get("topology"),
            "scope_class": invariants.get("scope_class"),
            "operator": op.get("operator"),
            "operator_reason": op.get("reason"),
            "file_local_planning_confidence_0_1": (flp.get("confidence_0_1") if isinstance(flp, dict) else None),
        },
        "operations": ops,
    }


def _git_ls_files(repo_dir: Path) -> list[str]:
    try:
        out = subprocess.check_output(["git", "ls-files"], cwd=str(repo_dir), stderr=subprocess.STDOUT)
        return [line.strip() for line in out.decode("utf-8", errors="replace").splitlines() if line.strip()]
    except Exception:
        return []


def _is_text_candidate(path: str) -> bool:
    low = path.lower()
    if any(low.endswith(ext) for ext in [".png", ".jpg", ".jpeg", ".gif", ".svg", ".ico", ".pdf", ".zip", ".lock"]):
        return False
    return True


def _path_kind(path: str) -> str:
    p = str(path or "").strip().lower()
    name = p.rsplit("/", 1)[-1]
    if not p:
        return "other"
    if name in {"readme.md", "license", "changelog.md"}:
        return "docs"
    if any(p.endswith(ext) for ext in (".md", ".txt", ".rst")):
        return "docs"
    if any(
        p.endswith(ext)
        for ext in (
            ".json",
            ".yaml",
            ".yml",
            ".toml",
            ".ini",
            ".env",
            ".env.example",
            ".lock",
            ".cfg",
            ".sql",
        )
    ):
        return "config"
    if any(seg in p for seg in ("/docs/", "/infra/", "/scripts/")):
        return "ops_or_docs"
    if any(
        p.endswith(ext)
        for ext in (
            ".tsx",
            ".ts",
            ".jsx",
            ".js",
            ".py",
            ".go",
            ".rs",
            ".java",
            ".kt",
            ".swift",
            ".rb",
            ".php",
        )
    ):
        return "source"
    return "other"


def _path_matches_any(path: str, patterns: list[str]) -> bool:
    p = str(path or "").replace("\\", "/")
    for pat in patterns or []:
        try:
            if re.search(str(pat), p):
                return True
        except re.error:
            if str(pat) and str(pat) in p:
                return True
    return False


def _page_surface_path_score(page_surface: dict, path: str) -> float:
    if not isinstance(page_surface, dict) or not page_surface:
        return 0.0
    score = 0.0
    p = str(path or "")
    preferred = [str(x) for x in (page_surface.get("preferred_path_patterns") or []) if str(x).strip()]
    avoid = [str(x) for x in (page_surface.get("avoid_path_patterns") or []) if str(x).strip()]
    if preferred and _path_matches_any(p, preferred):
        score += 50.0
    if avoid and _path_matches_any(p, avoid):
        score -= 40.0
    label = str(page_surface.get("label") or "")
    if label == "landing_page" and _looks_ui_path(p):
        score += 8.0
    return score


def _section_identity_terms(patch_contract: dict) -> list[str]:
    repo_constraints = (patch_contract or {}).get("repo_constraints") or {}
    section = repo_constraints.get("section_identity") if isinstance(repo_constraints.get("section_identity"), dict) else {}
    return [str(x) for x in (section.get("terms") or []) if str(x).strip()][:10]


def _is_low_scope_content_change(patch_contract: dict) -> bool:
    invariants = (patch_contract or {}).get("invariants") or {}
    scope_class = str(invariants.get("scope_class") or "").strip().lower()
    topology = str((((patch_contract or {}).get("task_topology") or {}).get("topology")) or "").strip().lower()
    return scope_class in {"copy", "small_ui"} or topology in {"literal_text_change", "content_messaging_change"}


def _looks_ui_path(path: str) -> bool:
    p = str(path or "").lower()
    return any(seg in p for seg in ("/app/", "/pages/", "/components/", "/ui/", "/web/")) and any(
        p.endswith(ext) for ext in (".tsx", ".jsx", ".ts", ".js")
    )


def _normalize_for_match(s: str) -> str:
    s = str(s or "").lower()
    s = re.sub(r"\s+", " ", s)
    s = re.sub(r"[^a-z0-9 ]+", "", s)
    return s.strip()


def _normalized_count(haystack: str, needle: str) -> int:
    n_h = _normalize_for_match(haystack or "")
    n_n = _normalize_for_match(needle or "")
    if not n_h or not n_n:
        return 0
    return n_h.count(n_n)


def _search_literal_replacement_candidates(repo_dir: Path, replacements: list[dict], preferred_paths: list[str]) -> list[dict[str, Any]]:
    if not replacements:
        return []
    ordered_paths: list[str] = []
    seen: set[str] = set()
    for p in preferred_paths + _git_ls_files(repo_dir):
        p = str(p or "").strip().lstrip("./")
        if not p or p in seen or not _is_text_candidate(p):
            continue
        seen.add(p)
        ordered_paths.append(p)

    candidates: list[dict[str, Any]] = []
    for p in ordered_paths:
        abs_path = (repo_dir / p).resolve()
        try:
            txt = abs_path.read_text(encoding="utf-8", errors="replace")
        except Exception:
            continue
        found = []
        norm_txt = _normalize_for_match(txt) if txt else ""
        for repl in replacements:
            old = str(repl.get("old") or "")
            new = str(repl.get("new") or "")
            if not old:
                continue
            if old in txt:
                found.append({"old": old, "new": new, "occurrences": txt.count(old), "match_mode": "exact", "score": 1.0})
                continue
            old_norm = _normalize_for_match(old)
            if old_norm and old.lower() in txt.lower():
                # Case-insensitive literal present.
                found.append({"old": old, "new": new, "occurrences": txt.lower().count(old.lower()), "match_mode": "case_insensitive", "score": 0.9})
                continue
            if old_norm and old_norm in norm_txt:
                # Phrase exists after normalization (helpful for punctuation/case variance).
                found.append({"old": old, "new": new, "occurrences": 1, "match_mode": "normalized_phrase", "score": 0.75})
        if found:
            candidates.append({"path": p, "matches": found})
    return candidates


def select_patch_operator(
    repo_dir: Path,
    feature: dict,
    patch_contract: dict,
    context_pack: Any,
    file_local_plan: Optional[dict] = None,
    guidance: Optional[dict] = None,
) -> dict[str, Any]:
    topology = ((patch_contract or {}).get("task_topology") or {})
    topology_name = str(topology.get("topology") or "")
    prefs = [str(x) for x in ((patch_contract or {}).get("operator_preferences") or []) if str(x).strip()]
    replacements = [x for x in (topology.get("literal_replacements") or []) if isinstance(x, dict)]

    likely_entries = []
    likely_paths: list[str] = []
    for row in ((((patch_contract or {}).get("repo_constraints") or {}).get("likely_edit_files") or [])[:20]):
        if isinstance(row, dict):
            p = str(row.get("path") or "").strip()
            if p:
                likely_entries.append(row)
                likely_paths.append(p)
    if hasattr(context_pack, "files"):
        likely_paths.extend(str(getattr(f, "path", "") or "") for f in (context_pack.files or [])[:12])
    prefer_paths = []
    avoid_paths = []
    if isinstance(guidance, dict):
        prefer_paths = [str(x).strip() for x in (guidance.get("prefer_paths") or []) if str(x).strip()][:20]
        avoid_paths = [str(x).strip() for x in (guidance.get("avoid_paths") or []) if str(x).strip()][:20]
        likely_paths = prefer_paths + likely_paths
    avoid_set = {p.lstrip("./") for p in avoid_paths}
    likely_conf_by_path = {
        str(row.get("path") or "").strip(): float(row.get("confidence_0_1") or 0.0)
        for row in likely_entries
        if isinstance(row, dict) and str(row.get("path") or "").strip()
    }

    if "literal_text_replace" in prefs and topology_name == "literal_text_change" and replacements:
        cands = _search_literal_replacement_candidates(Path(repo_dir), replacements, likely_paths)
        ranked = []
        low_scope = _is_low_scope_content_change(patch_contract)
        for c in cands:
            path = str(c.get("path") or "").strip()
            if not path or path in avoid_set:
                continue
            matches = [m for m in (c.get("matches") or []) if isinstance(m, dict)]
            if not matches:
                continue
            best_match_score = max(float(m.get("score") or 0.0) for m in matches)
            kind = _path_kind(path)
            score = best_match_score * 100.0
            if low_scope:
                if _looks_ui_path(path):
                    score += 25.0
                if kind in {"docs", "config", "ops_or_docs"}:
                    score -= 25.0
            score += likely_conf_by_path.get(path, 0.0) * 10.0
            if path in prefer_paths:
                score += 18.0
            ranked.append((score, c))
        ranked.sort(key=lambda t: t[0], reverse=True)

        if len(ranked) == 1:
            only = ranked[0][1]
            return {
                "operator": "literal_text_replace",
                "confidence_0_1": 0.98,
                "target_path": only["path"],
                "matches": only["matches"],
                "reason": "Unique literal replacement target found in repo",
            }
        if ranked:
            # If a single source/UI candidate strongly outranks docs/config alternatives, use deterministic replace.
            top_score, top_cand = ranked[0]
            runner_up_score = ranked[1][0] if len(ranked) > 1 else -999.0
            top_path = str(top_cand.get("path") or "")
            if (
                _is_low_scope_content_change(patch_contract)
                and _path_kind(top_path) == "source"
                and (top_score - runner_up_score) >= 12.0
            ):
                return {
                    "operator": "literal_text_replace",
                    "confidence_0_1": 0.9,
                    "target_path": top_path,
                    "matches": top_cand["matches"],
                    "reason": "Top literal replacement candidate is a clear source-file winner",
                }
            ranked_paths = [str(c.get("path") or "") for _, c in ranked[:10]]
            extra_avoid = []
            if _is_low_scope_content_change(patch_contract):
                for p in ranked_paths:
                    if _path_kind(p) in {"docs", "config", "ops_or_docs"} and p not in extra_avoid:
                        extra_avoid.append(p)
            return {
                "operator": "llm_patch",
                "confidence_0_1": 0.7,
                "reason": f"Multiple literal replacement candidates found ({len(ranked)} files); use constrained LLM patch",
                "candidate_paths": ranked_paths[:8],
                "avoid_paths": extra_avoid[:8],
            }

    flp = file_local_plan if isinstance(file_local_plan, dict) else {}
    primary_target = (flp.get("primary_target") or {}) if isinstance(flp.get("primary_target"), dict) else {}
    flp_conf = float(flp.get("confidence_0_1") or 0.0) if isinstance(flp.get("confidence_0_1"), (int, float)) else 0.0
    low_scope = _is_low_scope_content_change(patch_contract)
    if low_scope and primary_target and flp_conf >= 0.55:
        p = str(primary_target.get("path") or "").strip()
        if p and p not in avoid_set and _path_kind(p) == "source":
            return {
                "operator": "localized_region_llm_patch",
                "confidence_0_1": round(min(0.95, max(0.7, flp_conf)), 2),
                "reason": "Low-scope request with strong file-local anchor; use localized region patching",
                "target_path": p,
                "target_region": {
                    "start_line": int(primary_target.get("start_line") or 1),
                    "end_line": int(primary_target.get("end_line") or max(1, int(primary_target.get("start_line") or 1))),
                    "anchor_text": str(primary_target.get("anchor_text") or "")[:240],
                    "anchor_terms": [str(x) for x in (flp.get("anchor_terms") or [])[:8]],
                },
                "candidate_paths": [p] + [x for x in (flp.get("candidate_files") or [])[:7] if str(x) != p],
                "avoid_paths": [x for x in (guidance or {}).get("avoid_paths", []) if str(x).strip()][:8],
            }

    fallback: dict[str, Any] = {"operator": "llm_patch", "confidence_0_1": 0.75, "reason": "General patch generation via LLM"}
    if _is_low_scope_content_change(patch_contract):
        # Constrain low-scope fallbacks to likely source/UI files when possible.
        cands = []
        for p in likely_paths:
            p = str(p or "").strip().lstrip("./")
            if not p or p in cands or p in avoid_set:
                continue
            if _path_kind(p) == "source":
                cands.append(p)
        if cands:
            fallback["candidate_paths"] = cands[:8]
        docs = []
        for p in likely_paths:
            p = str(p or "").strip().lstrip("./")
            if p and _path_kind(p) in {"docs", "config", "ops_or_docs"} and p not in docs:
                docs.append(p)
        if docs:
            fallback["avoid_paths"] = docs[:8]
    return fallback


def generate_literal_text_replace_patch(repo_dir: Path, feature: dict, patch_contract: dict, operator_plan: dict) -> dict[str, Any]:
    target_path = str((operator_plan or {}).get("target_path") or "").strip()
    if not target_path:
        raise RuntimeError("literal_text_replace operator requires target_path")
    abs_path = (Path(repo_dir) / target_path).resolve()
    base = abs_path.read_text(encoding="utf-8", errors="replace")
    out = base
    matches = [m for m in ((operator_plan or {}).get("matches") or []) if isinstance(m, dict)]
    for m in matches:
        old = str(m.get("old") or "")
        new = str(m.get("new") or "")
        if not old:
            continue
        if old in out:
            out = out.replace(old, new)
            continue
        # Fallback: case-insensitive literal replacement when exact case differs.
        rx = re.compile(re.escape(old), re.IGNORECASE)
        if rx.search(out):
            out = rx.sub(new, out)
    if out == base:
        raise RuntimeError("literal_text_replace operator did not change file content")
    title = _clean(feature.get("title") or "Intent patch", 120)
    return {
        "files": [{"path": target_path, "action": "modify", "content": out}],
        "commit_message": f"Update copy: {title}"[:120],
        "pr_title": title[:120],
        "pr_body": str(feature.get("rationale") or "").strip() or "Targeted text update.",
    }


def _patch_diff_metrics(repo_dir: Path, patch: dict) -> dict[str, Any]:
    patch_files = patch.get("files") if isinstance(patch, dict) else []
    changed_files = []
    total_added = 0
    total_deleted = 0
    replacement_hits = []
    if not isinstance(patch_files, list):
        patch_files = []
    for row in patch_files[:50]:
        if not isinstance(row, dict):
            continue
        p = str(row.get("path") or "").strip().lstrip("/")
        content = row.get("content")
        if not p or not isinstance(content, str):
            continue
        changed_files.append(p)
        abs_path = (Path(repo_dir) / p).resolve()
        try:
            base = abs_path.read_text(encoding="utf-8", errors="replace")
        except Exception:
            base = ""
        diff = list(
            difflib.unified_diff(
                base.splitlines(),
                content.splitlines(),
                fromfile=f"a/{p}",
                tofile=f"b/{p}",
                lineterm="",
            )
        )
        for line in diff:
            if line.startswith("+++") or line.startswith("---") or line.startswith("@@"):
                continue
            if line.startswith("+"):
                total_added += 1
            elif line.startswith("-"):
                total_deleted += 1
    return {
        "changed_files": changed_files,
        "changed_file_count": len(changed_files),
        "total_added": total_added,
        "total_deleted": total_deleted,
    }


def compute_intra_file_locality_telemetry(repo_dir: Path, patch: dict, patch_ir: Optional[dict] = None) -> dict[str, Any]:
    patch_files = patch.get("files") if isinstance(patch, dict) else []
    ops = (patch_ir or {}).get("operations") if isinstance((patch_ir or {}).get("operations"), list) else []
    planned_regions_by_path: dict[str, dict[str, Any]] = {}
    for op in ops or []:
        if not isinstance(op, dict):
            continue
        if str(op.get("type") or "") != "localized_region_edit":
            continue
        p = str(op.get("target_file") or "").strip().lstrip("/")
        region = op.get("region") if isinstance(op.get("region"), dict) else {}
        if p and region:
            planned_regions_by_path[p] = region

    file_entries: list[dict[str, Any]] = []
    total_changed_lines = 0
    total_baseline_lines = 0
    files_with_locality_match = 0
    localized_targets = 0

    for row in patch_files if isinstance(patch_files, list) else []:
        if not isinstance(row, dict):
            continue
        p = str(row.get("path") or "").strip().lstrip("/")
        new_content = row.get("content")
        if not p or not isinstance(new_content, str):
            continue
        abs_path = (Path(repo_dir) / p).resolve()
        try:
            base_content = abs_path.read_text(encoding="utf-8", errors="replace")
        except Exception:
            base_content = ""
        base_lines = base_content.splitlines()
        new_lines = new_content.splitlines()
        sm = difflib.SequenceMatcher(a=base_lines, b=new_lines)
        spans: list[dict[str, Any]] = []
        changed_lines = 0
        for tag, i1, i2, j1, j2 in sm.get_opcodes():
            if tag == "equal":
                continue
            changed_lines += max(i2 - i1, j2 - j1)
            spans.append(
                {
                    "tag": tag,
                    "base_start_line": i1 + 1,
                    "base_end_line": i2,
                    "new_start_line": j1 + 1,
                    "new_end_line": j2,
                }
            )
        total_changed_lines += changed_lines
        total_baseline_lines += len(base_lines)
        changed_line_min = min([s["base_start_line"] for s in spans], default=None)
        changed_line_max = max([s["base_end_line"] for s in spans], default=None)
        touched_ratio = (changed_lines / max(1, len(base_lines))) if base_lines else (1.0 if changed_lines else 0.0)
        planned = planned_regions_by_path.get(p)
        region_overlap_ratio = None
        region_distance_lines = None
        if planned:
            localized_targets += 1
            rs = int(planned.get("start_line") or 1)
            re_ = int(planned.get("end_line") or rs)
            overlap_changed = 0
            total_changed_span_lines = 0
            min_distance = None
            for s in spans:
                cs = int(s.get("base_start_line") or 0)
                ce = int(s.get("base_end_line") or 0)
                if ce < cs:
                    ce = cs
                total_changed_span_lines += max(0, ce - cs + 1)
                ov = max(0, min(ce, re_) - max(cs, rs) + 1)
                overlap_changed += ov
                if ce < rs:
                    d = rs - ce
                elif cs > re_:
                    d = cs - re_
                else:
                    d = 0
                min_distance = d if min_distance is None else min(min_distance, d)
            if total_changed_span_lines > 0:
                region_overlap_ratio = round(overlap_changed / total_changed_span_lines, 4)
            region_distance_lines = min_distance
            if (region_overlap_ratio is not None and region_overlap_ratio >= 0.5) or (region_distance_lines == 0):
                files_with_locality_match += 1
        file_entries.append(
            {
                "path": p,
                "base_line_count": len(base_lines),
                "changed_line_count_estimate": changed_lines,
                "changed_span_count": len(spans),
                "changed_line_min": changed_line_min,
                "changed_line_max": changed_line_max,
                "touched_ratio_of_file": round(touched_ratio, 4),
                "planned_region": planned,
                "planned_region_overlap_ratio": region_overlap_ratio,
                "planned_region_min_distance_lines": region_distance_lines,
                "changed_spans": spans[:12],
            }
        )

    localized_match_rate = None
    if localized_targets > 0:
        localized_match_rate = round(files_with_locality_match / localized_targets, 4)
    return {
        "file_count": len(file_entries),
        "files": file_entries[:20],
        "total_changed_line_count_estimate": total_changed_lines,
        "total_baseline_line_count": total_baseline_lines,
        "overall_touched_ratio": round(total_changed_lines / max(1, total_baseline_lines), 4) if total_baseline_lines else None,
        "localized_targets": localized_targets,
        "localized_files_matching_planned_region": files_with_locality_match,
        "localized_match_rate": localized_match_rate,
    }


def _field_token_regex(field_key: str, aliases: list[str]) -> re.Pattern[str]:
    tokens = [re.escape(str(field_key or "").strip())]
    for a in aliases or []:
        s = str(a or "").strip()
        if s:
            tokens.append(re.escape(s))
    toks = [t for t in tokens if t]
    joined = "|".join(dict.fromkeys(toks))
    if not joined:
        joined = re.escape(str(field_key or "field"))
    return re.compile(joined, re.IGNORECASE)


def _line_window(lines: list[str], idx: int, radius: int = 6) -> str:
    s = max(0, idx - radius)
    e = min(len(lines), idx + radius + 1)
    return "\n".join(lines[s:e])


def _detect_field_surfaces_in_file(base_content: str, new_content: str, field_key: str, aliases: list[str]) -> dict[str, Any]:
    rx = _field_token_regex(field_key, aliases)
    base_low = (base_content or "").lower()
    new_low = (new_content or "").lower()
    token_present_in_patch = bool(rx.search(new_content or ""))
    token_present_in_base = bool(rx.search(base_content or ""))
    token_newly_introduced = token_present_in_patch and not token_present_in_base
    lines = (new_content or "").splitlines()
    line_matches = [i for i, ln in enumerate(lines) if rx.search(ln)]

    ui_input = False
    payload_type = False
    submit_payload = False
    form_state = False
    evidences: dict[str, list[str]] = {"ui_input": [], "payload_type": [], "submit_payload": [], "form_state": []}

    has_payload_type_decl = bool(re.search(r"\b(type|interface)\s+\w*Payload\b", new_content or "", re.IGNORECASE))
    payload_type_blocks_present = has_payload_type_decl or bool(re.search(r"\b(type|interface)\s+\w*Payload\b", base_content or "", re.IGNORECASE))

    for idx in line_matches:
        ln = lines[idx]
        win = _line_window(lines, idx, radius=8)
        low_win = win.lower()
        low_ln = ln.lower()

        if (
            re.search(r"<(input|textarea|select)\b", win, re.IGNORECASE)
            or re.search(r'\b(name|id|label|placeholder)\s*=\s*["\']', win, re.IGNORECASE)
            or "fieldlabel" in low_win
        ):
            ui_input = True
            evidences["ui_input"].append(_clean(ln, 180))

        if re.search(r"\b(type|interface)\s+\w*Payload\b", low_win) and re.search(rf"\b{re.escape(field_key)}\b\s*[:?]", low_win):
            payload_type = True
            evidences["payload_type"].append(_clean(ln, 180))
        elif has_payload_type_decl and re.search(rf"\b{re.escape(field_key)}\b\s*[:?]", low_ln):
            # Heuristic: property line in a file that contains a Payload type declaration.
            payload_type = True
            evidences["payload_type"].append(_clean(ln, 180))

        if re.search(rf"\b{re.escape(field_key)}\b\s*:", low_ln):
            payloadish = any(tok in low_win for tok in ["payload", "body", "json.stringify", "fetch(", "submit", "lead", "request"])
            typeish = bool(re.search(r"\b(type|interface)\s+\w*payload\b", low_win))
            if payloadish and not typeish:
                submit_payload = True
                evidences["submit_payload"].append(_clean(ln, 180))

        if re.search(rf"\b(set\w+|usestate|defaultvalues|initialvalues|formik|react-hook-form|register\()", low_win) and re.search(
            rf"\b{re.escape(field_key)}\b", low_win
        ):
            form_state = True
            evidences["form_state"].append(_clean(ln, 180))

        if re.search(rf"\.append\(\s*['\"]{re.escape(field_key)}['\"]", low_win):
            submit_payload = True
            evidences["submit_payload"].append(_clean(ln, 180))

    # Fallback submit payload detection for object literals or request body wiring outside line-level windows.
    if not submit_payload and token_present_in_patch:
        if re.search(rf"\b{re.escape(field_key)}\b\s*:", new_content or "", re.IGNORECASE) and any(
            tok in new_low for tok in ["payload", "body", "json.stringify", "fetch(", "submit", "lead", "request"]
        ):
            submit_payload = True

    return {
        "token_present_in_patch": token_present_in_patch,
        "token_present_in_base": token_present_in_base,
        "token_newly_introduced": token_newly_introduced,
        "payload_type_blocks_present": payload_type_blocks_present,
        "surfaces": {
            "ui_input": ui_input,
            "payload_type": payload_type,
            "submit_payload": submit_payload,
            "form_state": form_state,
        },
        "evidence": {k: v[:3] for k, v in evidences.items() if v},
    }


def _validate_field_addition_completeness(repo_dir: Path, patch_by_path: dict[str, str], patch_contract: dict) -> dict[str, Any]:
    invariants = (patch_contract or {}).get("invariants") or {}
    field_invariants = [
        x for x in (invariants.get("required_field_additions") or []) if isinstance(x, dict) and str(x.get("field_key") or "").strip()
    ]
    if not field_invariants:
        return {"fields": [], "ok": True}

    changed_paths = [str(p) for p in (patch_by_path or {}).keys()]
    results: list[dict[str, Any]] = []
    all_ok = True
    for fld in field_invariants[:8]:
        field_key = str(fld.get("field_key") or "").strip().lower()
        aliases = [str(a) for a in (fld.get("aliases") or []) if str(a).strip()][:8]
        required_surfaces = [str(s) for s in (fld.get("required_surfaces") or []) if str(s).strip()]
        per_file: list[dict[str, Any]] = []
        union_surfaces = {"ui_input": False, "payload_type": False, "submit_payload": False, "form_state": False}
        any_payload_type_blocks = False
        for p, new_content in (patch_by_path or {}).items():
            abs_path = (Path(repo_dir) / p).resolve()
            try:
                base_content = abs_path.read_text(encoding="utf-8", errors="replace")
            except Exception:
                base_content = ""
            det = _detect_field_surfaces_in_file(base_content, new_content, field_key, aliases)
            any_payload_type_blocks = any_payload_type_blocks or bool(det.get("payload_type_blocks_present"))
            for k, v in (det.get("surfaces") or {}).items():
                if k in union_surfaces and bool(v):
                    union_surfaces[k] = True
            per_file.append({"path": p, **det})

        effective_required = list(dict.fromkeys(required_surfaces))
        if any_payload_type_blocks and "payload_type" not in effective_required:
            effective_required.append("payload_type")

        missing = [s for s in effective_required if not union_surfaces.get(s)]
        # Count UI-only changes as incomplete for form field additions.
        partial_ui_only = bool(union_surfaces.get("ui_input")) and any(s in missing for s in ("submit_payload", "payload_type"))
        field_ok = len(missing) == 0
        all_ok = all_ok and field_ok
        results.append(
            {
                "field_key": field_key,
                "display_label": fld.get("display_label") or field_key,
                "changed_paths": changed_paths[:20],
                "required_surfaces": effective_required,
                "detected_surfaces": union_surfaces,
                "missing_surfaces": missing,
                "partial_ui_only": partial_ui_only,
                "files": per_file[:12],
            }
        )

    return {"fields": results, "ok": all_ok}


def replan_after_patch_validation(
    repo_dir: Path,
    feature: dict,
    patch_contract: dict,
    patch_ir: Optional[dict],
    file_local_plan: Optional[dict],
    operator_plan: Optional[dict],
    patch_intent_validation: Optional[dict],
) -> dict[str, Any]:
    piv = patch_intent_validation if isinstance(patch_intent_validation, dict) else {}
    metrics = piv.get("metrics") if isinstance(piv.get("metrics"), dict) else {}
    violations = [v for v in (piv.get("violations") or []) if isinstance(v, dict)]
    codes = {str(v.get("code") or "") for v in violations}
    low_scope = _is_low_scope_content_change(patch_contract)
    current_op = str((operator_plan or {}).get("operator") or "")
    out: dict[str, Any] = {"replan": False, "guidance": {}, "operator_override": None, "reason": None}

    if "scope_line_delta_exceeded" in codes and current_op in {"llm_patch", "localized_region_llm_patch"}:
        flp = file_local_plan if isinstance(file_local_plan, dict) else {}
        primary = (flp.get("primary_target") or {}) if isinstance(flp.get("primary_target"), dict) else {}
        if low_scope and primary and str(primary.get("path") or "").strip():
            target_path = str(primary.get("path") or "").strip()
            out["replan"] = True
            out["reason"] = "Scope exceeded for low-scope request; downgrade to localized region operator"
            out["operator_override"] = {
                "operator": "localized_region_llm_patch",
                "confidence_0_1": 0.92,
                "reason": "Validator-triggered replan: scope_line_delta_exceeded on low-scope request",
                "target_path": target_path,
                "target_region": {
                    "start_line": int(primary.get("start_line") or 1),
                    "end_line": int(primary.get("end_line") or max(1, int(primary.get("start_line") or 1))),
                    "anchor_text": str(primary.get("anchor_text") or "")[:240],
                    "anchor_terms": [str(x) for x in (flp.get("anchor_terms") or [])[:8]],
                },
                "candidate_paths": [target_path],
                "avoid_paths": [p for p in (metrics.get("changed_files") or []) if str(p) != target_path][:8],
            }
            out["guidance"] = {
                "prefer_paths": [target_path],
                "avoid_paths": [p for p in (metrics.get("changed_files") or []) if str(p) != target_path][:8],
                "focus": "Keep the change localized to the target section/anchor region and preserve file structure outside it.",
            }
            return out
        # General-scope: constrain next attempt to files that overlapped retrieved context; forbid full-file rewrites.
        changed_files = [str(p) for p in (metrics.get("changed_files") or []) if str(p).strip()]
        in_context = [str(p) for p in (metrics.get("operator_candidate_overlap") or []) if str(p).strip()]
        if not in_context:
            in_context = [str(p) for p in (metrics.get("likely_file_overlap") or []) if str(p).strip()]
        out_of_context = [p for p in changed_files if p not in in_context]
        out["replan"] = True
        out["reason"] = "Patch too large; constraining retry to context-overlap files with surgical edits only"
        out["guidance"] = {
            "prefer_paths": (in_context or changed_files[:6]),
            "avoid_paths": out_of_context[:8],
            "focus": (
                "The previous patch was too large. Make ONLY the minimum lines needed for the feature. "
                "Do not reformat, reorganise, or rewrite whole files. "
                "Surgical targeted edits only."
            ),
        }
        return out

    if "literal_replacement_not_satisfied" in codes:
        suggested = piv.get("suggested_guidance") if isinstance(piv.get("suggested_guidance"), dict) else {}
        out["replan"] = True
        out["reason"] = "Literal replacement not satisfied; tighten candidate paths around detected targets"
        out["guidance"] = suggested
        return out

    if "field_addition_incomplete" in codes:
        suggested = piv.get("suggested_guidance") if isinstance(piv.get("suggested_guidance"), dict) else {}
        flp = file_local_plan if isinstance(file_local_plan, dict) else {}
        primary = (flp.get("primary_target") or {}) if isinstance(flp.get("primary_target"), dict) else {}
        target_path = str(primary.get("path") or (operator_plan or {}).get("target_path") or "").strip()
        out["replan"] = True
        out["reason"] = "Patch completed only part of the requested form/data-flow field addition; focus retry on missing surfaces"
        out["guidance"] = suggested
        if target_path and _path_kind(target_path) == "source":
            out["operator_override"] = {
                "operator": "localized_region_llm_patch",
                "confidence_0_1": 0.88,
                "reason": "Validator-triggered replan: form/data-flow field addition incomplete",
                "target_path": target_path,
                "target_region": (operator_plan or {}).get("target_region") or (primary if primary else None),
                "candidate_paths": [target_path] + [p for p in (suggested.get("prefer_paths") or []) if str(p).strip() and str(p) != target_path][:7],
                "avoid_paths": [p for p in (suggested.get("avoid_paths") or []) if str(p).strip()][:8],
            }
        return out
    return out


def validate_patch_intent(
    repo_dir: Path,
    patch: dict,
    patch_contract: dict,
    *,
    context_quality: Optional[dict] = None,
    operator_plan: Optional[dict] = None,
    patch_ir: Optional[dict] = None,
) -> dict[str, Any]:
    metrics = _patch_diff_metrics(repo_dir, patch)
    invariants = (patch_contract or {}).get("invariants") or {}
    repo_constraints = (patch_contract or {}).get("repo_constraints") or {}
    thresholds = (patch_contract or {}).get("validator_thresholds") or {}
    topology = ((patch_contract or {}).get("task_topology") or {}).get("topology")

    violations: list[dict[str, Any]] = []
    warnings: list[str] = []

    expected = invariants.get("expected_file_change_count") if isinstance(invariants.get("expected_file_change_count"), dict) else {}
    min_files = int(expected.get("min") or 1) if expected else 1
    max_files = int(expected.get("max") or 999) if expected else 999
    file_count = int(metrics.get("changed_file_count") or 0)
    if file_count < min_files:
        violations.append({"code": "too_few_files_changed", "message": f"Patch changed {file_count} files; expected at least {min_files}."})
    if file_count > max_files:
        violations.append({"code": "scope_file_count_exceeded", "message": f"Patch changed {file_count} files; expected at most {max_files}."})

    line_delta = int(metrics.get("total_added") or 0) + int(metrics.get("total_deleted") or 0)
    max_line_delta_soft = int(thresholds.get("max_line_delta_soft") or 0)
    if max_line_delta_soft > 0 and line_delta > max_line_delta_soft:
        violations.append(
            {
                "code": "scope_line_delta_exceeded",
                "message": f"Patch delta is +{metrics.get('total_added')} / -{metrics.get('total_deleted')} ({line_delta} lines), above expected soft limit {max_line_delta_soft}.",
            }
        )

    # Validate literal replacements when explicitly provided.
    patch_files = patch.get("files") if isinstance(patch, dict) else []
    patch_by_path: dict[str, str] = {}
    if isinstance(patch_files, list):
        for row in patch_files:
            if not isinstance(row, dict):
                continue
            p = str(row.get("path") or "").strip().lstrip("/")
            c = row.get("content")
            if p and isinstance(c, str):
                patch_by_path[p] = c

    literal_checks = [x for x in (invariants.get("must_validate") or []) if isinstance(x, dict) and x.get("type") == "literal_replacement"]
    literal_results = []
    operator_target_path = str((operator_plan or {}).get("target_path") or "").strip().lstrip("/") if isinstance(operator_plan, dict) else ""
    for chk in literal_checks[:6]:
        old = str(chk.get("old") or "")
        new = str(chk.get("new") or "")
        found_old_in_base = False
        found_old_in_base_case_insensitive = False
        found_old_in_base_normalized = False
        found_new_in_patch = False
        found_new_in_patch_case_insensitive = False
        found_new_in_patch_normalized = False
        replaced_same_file = False
        target_paths = []
        for p, new_content in patch_by_path.items():
            abs_path = (Path(repo_dir) / p).resolve()
            try:
                base_content = abs_path.read_text(encoding="utf-8", errors="replace")
            except Exception:
                base_content = ""
            old_exact = bool(old and old in base_content)
            old_ci = bool(old and old.lower() in base_content.lower()) if old else False
            old_norm = bool(old and _normalized_count(base_content, old) > 0) if old else False
            if old_exact:
                found_old_in_base = True
                target_paths.append(p)
            elif old_ci or old_norm:
                # Track candidate paths even when the wording differs by case/punctuation.
                target_paths.append(p)
            new_exact = bool(new and new in new_content)
            new_ci = bool(new and new.lower() in new_content.lower()) if new else False
            new_norm = bool(new and _normalized_count(new_content, new) > 0) if new else False
            if new_exact:
                found_new_in_patch = True
            if new_ci:
                found_new_in_patch_case_insensitive = True
            if new_norm:
                found_new_in_patch_normalized = True
            if old_ci:
                found_old_in_base_case_insensitive = True
            if old_norm:
                found_old_in_base_normalized = True

            old_any = old_exact or old_ci or old_norm
            new_any = new_exact or new_ci or new_norm
            if not (old and new and old_any and new_any):
                continue
            old_norm_count_base = _normalized_count(base_content, old)
            old_norm_count_new = _normalized_count(new_content, old)
            old_norm_reduced = old_norm_count_new < old_norm_count_base
            old_exact_removed = (not old_exact) or (old not in new_content)
            old_ci_removed = (not old_ci) or (old.lower() not in new_content.lower())
            target_file_bonus = (not operator_target_path) or (p == operator_target_path)
            if (old_norm_reduced or old_exact_removed or old_ci_removed) and target_file_bonus:
                replaced_same_file = True
        literal_results.append(
            {
                "old": old,
                "new": new,
                "found_old_in_base": found_old_in_base,
                "found_old_in_base_case_insensitive": found_old_in_base_case_insensitive,
                "found_old_in_base_normalized": found_old_in_base_normalized,
                "found_new_in_patch": found_new_in_patch,
                "found_new_in_patch_case_insensitive": found_new_in_patch_case_insensitive,
                "found_new_in_patch_normalized": found_new_in_patch_normalized,
                "replaced_same_file": replaced_same_file,
                "target_paths": target_paths[:8],
            }
        )
        if not replaced_same_file:
            violations.append(
                {
                    "code": "literal_replacement_not_satisfied",
                    "message": f"Expected literal replacement not satisfied: '{old[:120]}' -> '{new[:120]}'",
                }
            )

    likely_files = [str((x or {}).get("path") or "").strip() for x in (repo_constraints.get("likely_edit_files") or []) if isinstance(x, dict)]
    likely_set = {p for p in likely_files if p}
    changed_set = set(str(x) for x in (metrics.get("changed_files") or []))
    likely_overlap = sorted(changed_set & likely_set)
    op_candidate_paths = [str(x).strip() for x in (((operator_plan or {}).get("candidate_paths") or []) if isinstance((operator_plan or {}).get("candidate_paths"), list) else []) if str(x).strip()]
    op_candidate_set = set(op_candidate_paths)
    candidate_overlap = sorted(changed_set & op_candidate_set)
    if bool(thresholds.get("require_likely_file_overlap_for_low_scope")) and changed_set and likely_set and not likely_overlap:
        warnings.append("No overlap between changed files and likely edit files for a low-scope request.")
    if _is_low_scope_content_change(patch_contract) and op_candidate_set and changed_set and not candidate_overlap:
        warnings.append("Changed file is outside the planner's candidate edit files for this low-scope request.")

    cq = context_quality if isinstance(context_quality, dict) else {}
    hit_rate = cq.get("retrieval_hit_rate_on_patch_files")
    if isinstance(hit_rate, (int, float)) and float(hit_rate) < 0.4 and file_count >= 2:
        warnings.append("Low retrieval-to-patch overlap suggests the patch may be drifting outside retrieved context.")

    intra_locality = compute_intra_file_locality_telemetry(repo_dir, patch, patch_ir=patch_ir)
    if _is_low_scope_content_change(patch_contract):
        overall_touched = intra_locality.get("overall_touched_ratio")
        if isinstance(overall_touched, (int, float)) and float(overall_touched) > 0.2:
            warnings.append("Low-scope patch touches a large fraction of file contents.")
        localized_match_rate = intra_locality.get("localized_match_rate")
        if intra_locality.get("localized_targets") and isinstance(localized_match_rate, (int, float)) and float(localized_match_rate) < 0.5:
            warnings.append("Changed lines do not sufficiently overlap the planned local region.")

    field_addition_validation = _validate_field_addition_completeness(repo_dir, patch_by_path, patch_contract)
    if bool(thresholds.get("require_form_field_completeness")) and isinstance(field_addition_validation, dict):
        for fr in (field_addition_validation.get("fields") or [])[:8]:
            if not isinstance(fr, dict):
                continue
            missing = [str(x) for x in (fr.get("missing_surfaces") or []) if str(x).strip()]
            if not missing:
                continue
            field_name = str(fr.get("display_label") or fr.get("field_key") or "field")
            violations.append(
                {
                    "code": "field_addition_incomplete",
                    "message": f"{field_name} field addition is incomplete; missing required surfaces: {', '.join(missing)}.",
                    "field_key": fr.get("field_key"),
                    "missing_surfaces": missing,
                }
            )
            if bool(fr.get("partial_ui_only")):
                warnings.append(
                    f"{field_name} appears to be added in the form UI but not fully wired into payload/type handling."
                )

    page_surface = repo_constraints.get("page_surface") if isinstance(repo_constraints.get("page_surface"), dict) else {}
    section_identity = repo_constraints.get("section_identity") if isinstance(repo_constraints.get("section_identity"), dict) else {}
    page_surface_validation = {"requested": page_surface or None, "matched_changed_files": [], "mismatched_changed_files": []}
    section_validation = {
        "requested": section_identity or None,
        "matched_files": [],
        "mismatched_files": [],
        "matched_via": [],
    }
    if _is_low_scope_content_change(patch_contract):
        preferred = [str(x) for x in (page_surface.get("preferred_path_patterns") or []) if str(x).strip()] if page_surface else []
        avoided = [str(x) for x in (page_surface.get("avoid_path_patterns") or []) if str(x).strip()] if page_surface else []
        if preferred and changed_set:
            for p in sorted(changed_set):
                if _path_matches_any(p, preferred):
                    page_surface_validation["matched_changed_files"].append(p)
                else:
                    page_surface_validation["mismatched_changed_files"].append(p)
            if not page_surface_validation["matched_changed_files"]:
                violations.append(
                    {
                        "code": "page_surface_not_satisfied",
                        "message": f"Patch did not touch the requested page surface '{page_surface.get('label') or 'target surface'}'.",
                    }
                )
            elif avoided:
                avoided_hits = [p for p in sorted(changed_set) if _path_matches_any(p, avoided)]
                if avoided_hits:
                    warnings.append("Patch touched pages that conflict with the requested page surface (possible wrong route/section).")
                    page_surface_validation["avoided_surface_hits"] = avoided_hits

        section_terms = [str(x) for x in (section_identity.get("terms") or []) if str(x).strip()] if section_identity else []
        section_name = str(section_identity.get("name") or "").strip() if section_identity else ""
        if section_terms and changed_set:
            # Validate via planned/selected localized region anchor, then actual changed-file content.
            selected_region = None
            if isinstance(operator_plan, dict) and isinstance(operator_plan.get("target_region"), dict):
                selected_region = operator_plan.get("target_region")
            if selected_region:
                anchor = str(selected_region.get("anchor_text") or "")
                if any(_normalize_for_match(t) in _normalize_for_match(anchor) for t in section_terms):
                    section_validation["matched_via"].append("selected_operator.target_region.anchor_text")
            for p in sorted(changed_set):
                abs_path = (Path(repo_dir) / p).resolve()
                try:
                    base_content = abs_path.read_text(encoding="utf-8", errors="replace")
                except Exception:
                    base_content = ""
                patch_content = patch_by_path.get(p) or ""
                combined = f"{base_content}\n{patch_content}"
                if any(_normalized_count(combined, t) > 0 for t in section_terms):
                    section_validation["matched_files"].append(p)
                else:
                    section_validation["mismatched_files"].append(p)
            if not section_validation["matched_via"] and not section_validation["matched_files"]:
                warnings.append(
                    f"Patch does not show clear evidence of targeting the requested section '{section_name or section_terms[0]}'."
                )

    # Build guidance for the next attempt (telemetry-driven ranking improvements).
    prefer_paths = []
    if candidate_overlap:
        prefer_paths.extend(candidate_overlap)
    elif op_candidate_paths:
        prefer_paths.extend(op_candidate_paths[:8])
    elif likely_overlap:
        prefer_paths.extend(likely_overlap)
    elif likely_files:
        prefer_paths.extend([p for p in likely_files[:8] if _path_kind(p) == "source"] or likely_files[:8])
    if literal_results:
        for lr in literal_results:
            for p in (lr.get("target_paths") or [])[:4]:
                if p and p not in prefer_paths:
                    prefer_paths.append(p)

    avoid_paths = []
    if topology in {"literal_text_change", "content_messaging_change"} and likely_set:
        for p in sorted(changed_set - likely_set):
            avoid_paths.append(p)
            if len(avoid_paths) >= 8:
                break
    if _is_low_scope_content_change(patch_contract):
        # Don't let docs/config overlap telemetry reinforce drift.
        for p in sorted(changed_set):
            if _path_kind(p) in {"docs", "config", "ops_or_docs"} and p not in avoid_paths:
                avoid_paths.append(p)
        for p in [str(x).strip() for x in (((operator_plan or {}).get("avoid_paths") or []) if isinstance((operator_plan or {}).get("avoid_paths"), list) else [])]:
            if p and p not in avoid_paths:
                avoid_paths.append(p)
        # If literal replacement is unsatisfied, docs/config edits are more suspicious for copy-level requests.
        if literal_results and any(not lr.get("replaced_same_file") for lr in literal_results):
            for p in sorted(changed_set):
                if _path_kind(p) in {"docs", "config", "ops_or_docs"} and p not in avoid_paths:
                    avoid_paths.append(p)

    guidance = {
        "prefer_paths": prefer_paths[:12],
        "avoid_paths": avoid_paths[:12],
        "focus_paths": prefer_paths[:12],
    }
    if literal_results and any(not lr.get("replaced_same_file") for lr in literal_results):
        wanted = [f"{lr.get('old','')} -> {lr.get('new','')}" for lr in literal_results[:4]]
        guidance["focus"] = "Satisfy the exact requested text replacement(s): " + "; ".join(wanted)
    if isinstance(field_addition_validation, dict):
        incomplete_fields = [
            fr for fr in (field_addition_validation.get("fields") or [])
            if isinstance(fr, dict) and (fr.get("missing_surfaces") or [])
        ]
        if incomplete_fields:
            if not guidance.get("focus"):
                parts = []
                for fr in incomplete_fields[:3]:
                    name = str(fr.get("display_label") or fr.get("field_key") or "field")
                    missing = ", ".join(str(x) for x in (fr.get("missing_surfaces") or [])[:4])
                    parts.append(f"{name}: add missing {missing}")
                guidance["focus"] = "Complete the requested form/data-flow field addition(s): " + "; ".join(parts)
            for fr in incomplete_fields[:3]:
                for pinfo in (fr.get("files") or [])[:12]:
                    if not isinstance(pinfo, dict):
                        continue
                    p = str(pinfo.get("path") or "").strip()
                    if p and p not in guidance["prefer_paths"]:
                        guidance["prefer_paths"].append(p)
            guidance["missing_field_additions"] = [
                {
                    "field_key": fr.get("field_key"),
                    "missing_surfaces": fr.get("missing_surfaces"),
                }
                for fr in incomplete_fields[:6]
            ]

    ok = len(violations) == 0
    if ok:
        summary = "patch intent validated"
    else:
        summary = "; ".join(v.get("message") or v.get("code") or "violation" for v in violations[:3])
        if len(violations) > 3:
            summary += f" (+{len(violations) - 3} more)"

    return {
        "ok": ok,
        "summary": summary,
        "violations": violations,
        "warnings": warnings,
        "metrics": {
            **metrics,
            "likely_file_overlap": likely_overlap[:20],
            "operator_candidate_overlap": candidate_overlap[:20],
            "literal_replacement_checks": literal_results,
            "intra_file_locality": intra_locality,
            "page_surface_validation": page_surface_validation,
            "section_identity_validation": section_validation,
            "field_addition_validation": field_addition_validation,
        },
        "suggested_guidance": guidance,
    }
