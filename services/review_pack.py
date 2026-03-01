from __future__ import annotations

import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, Optional


@dataclass
class RepoChangeFacts:
    diff_stat: str
    changed_files: list[str]
    git_status: str
    diff_snippet: str
    numstat_rows: list[dict]
    total_added: int
    total_deleted: int
    added_lines_sample: list[str]
    removed_lines_sample: list[str]


def _run(cmd: list[str], cwd: Path, timeout_seconds: int = 20) -> str:
    try:
        p = subprocess.run(
            cmd,
            cwd=str(cwd),
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            timeout=timeout_seconds,
        )
        return (p.stdout or "").strip()
    except Exception as e:
        return f"[command failed: {cmd[0]}] {e}"


def _truncate(s: str, max_chars: int) -> str:
    if not s:
        return ""
    if len(s) <= max_chars:
        return s
    return s[:max_chars] + "\n...[truncated]\n"


def collect_change_facts(repo_dir: Path) -> RepoChangeFacts:
    repo_dir = repo_dir.resolve()
    diff_stat = _run(["git", "diff", "--stat"], cwd=repo_dir, timeout_seconds=20)
    changed_files_raw = _run(["git", "diff", "--name-only"], cwd=repo_dir, timeout_seconds=20)
    diff_numstat = _run(["git", "diff", "--numstat"], cwd=repo_dir, timeout_seconds=20)
    git_status = _run(["git", "status", "--porcelain"], cwd=repo_dir, timeout_seconds=20)

    # This is for explanation only, so aggressively truncate.
    diff = _run(["git", "diff"], cwd=repo_dir, timeout_seconds=30)
    diff_snippet = _truncate(diff, 12000)

    changed_files = [l.strip() for l in changed_files_raw.splitlines() if l.strip()]
    numstat_rows: list[dict] = []
    total_added = 0
    total_deleted = 0
    for line in diff_numstat.splitlines():
        parts = line.split("\t")
        if len(parts) != 3:
            continue
        add_s, del_s, path = parts
        try:
            add_n = int(add_s)
        except Exception:
            add_n = 0
        try:
            del_n = int(del_s)
        except Exception:
            del_n = 0
        numstat_rows.append({"path": path.strip(), "added": add_n, "deleted": del_n})
        total_added += add_n
        total_deleted += del_n

    added_lines_sample: list[str] = []
    removed_lines_sample: list[str] = []
    for line in diff.splitlines():
        if line.startswith("+++ ") or line.startswith("--- "):
            continue
        if line.startswith("+") and len(added_lines_sample) < 12:
            added_lines_sample.append(line[1:].strip())
        elif line.startswith("-") and len(removed_lines_sample) < 12:
            removed_lines_sample.append(line[1:].strip())
    return RepoChangeFacts(
        diff_stat=diff_stat,
        changed_files=changed_files[:200],
        git_status=_truncate(git_status, 4000),
        diff_snippet=diff_snippet,
        numstat_rows=numstat_rows[:200],
        total_added=total_added,
        total_deleted=total_deleted,
        added_lines_sample=added_lines_sample,
        removed_lines_sample=removed_lines_sample,
    )


def _looks_like_copy_change(feature: dict) -> bool:
    hay = " ".join(
        [
            str(feature.get("title") or ""),
            str(feature.get("rationale") or ""),
            " ".join(str(t or "") for t in (feature.get("tasks") or [])),
        ]
    ).lower()
    markers = ["copy", "text", "wording", "messaging", "headline", "hero", "label", "string"]
    return any(m in hay for m in markers)


def _extract_text_replacement(facts: RepoChangeFacts) -> Optional[dict[str, str]]:
    # Simple heuristic: one removed + one added line that are both short, human-readable text.
    candidates_removed = [x for x in facts.removed_lines_sample if x and len(x) <= 220]
    candidates_added = [x for x in facts.added_lines_sample if x and len(x) <= 220]
    if not candidates_removed or not candidates_added:
        return None

    def _looks_human_text(s: str) -> bool:
        lower = s.lower()
        if any(tok in lower for tok in ["import ", "export ", "function ", "const ", "class ", "return ", "{", "}", "=>"]):
            return False
        alpha = sum(ch.isalpha() for ch in s)
        return alpha >= 6

    removed = next((s for s in candidates_removed if _looks_human_text(s)), "")
    added = next((s for s in candidates_added if _looks_human_text(s)), "")
    if removed and added and removed != added:
        return {"from": removed, "to": added}
    return None


def _verification_how_to_test(verification: Optional[dict]) -> dict[str, Any]:
    summary = str((verification or {}).get("summary") or "").strip()
    ok = bool((verification or {}).get("ok"))
    blocked = bool((verification or {}).get("blocked"))
    notes = []
    if ok:
        notes.append(f"Automated verification passed: {summary or 'all checks passed'}.")
    elif blocked:
        notes.append(f"Automated verification was blocked by local environment: {summary or 'environment blocked'}.")
    elif summary:
        notes.append(f"Automated verification failed: {summary}.")
    return {
        "commands": [
            {
                "cmd": "git diff --stat",
                "why": "Confirm the patch scope matches the requested change.",
                "expected": "Small, targeted changes for a copy-only request.",
            }
        ],
        "manual_steps": [],
        "notes": notes,
    }


def _default_review_pack(
    feature: dict,
    facts: RepoChangeFacts,
    verification: Optional[dict],
    context_quality: Optional[dict] = None,
) -> dict[str, Any]:
    title = (feature.get("title") or "Feature").strip()
    deliberation = feature.get("deliberation") if isinstance(feature.get("deliberation"), dict) else {}
    repo_impact = feature.get("repo_impact_hypothesis") if isinstance(feature.get("repo_impact_hypothesis"), dict) else {}
    verification_block = _verification_how_to_test(verification)
    patch_intent_validation = (
        (verification or {}).get("patch_intent_validation")
        if isinstance((verification or {}).get("patch_intent_validation"), dict)
        else None
    )
    is_copy = _looks_like_copy_change(feature)
    replacement = _extract_text_replacement(facts)
    total_changed = int(facts.total_added or 0) + int(facts.total_deleted or 0)
    small_patch = len(facts.changed_files) <= 2 and total_changed <= 40
    scope = deliberation.get("scope") if isinstance(deliberation.get("scope"), dict) else {}
    scope_class = str(scope.get("class") or "").strip().lower()
    expected_range = scope.get("expected_file_change_count") if isinstance(scope.get("expected_file_change_count"), dict) else {}
    expected_min = int(expected_range.get("min") or 0) if expected_range else 0
    expected_max = int(expected_range.get("max") or 0) if expected_range else 0

    if (is_copy or scope_class == "copy") and small_patch:
        summary = (
            "This patch appears to be a targeted copy/messaging update. "
            "Review the changed text and confirm the hero section renders correctly across breakpoints before creating a PR."
        )
    else:
        summary = (
            "Review the patch scope against the requested change before creating a PR. "
            "Confirm the changed files and verification status match the intended feature."
        )

    what_changed = []
    if replacement:
        what_changed.append(f"Replaced visible text content: '{replacement['from'][:120]}' -> '{replacement['to'][:120]}'.")
    what_changed.append(f"Changed file count: {len(facts.changed_files)}")
    if facts.changed_files:
        preview_files = ", ".join(facts.changed_files[:5])
        what_changed.append(f"Files touched: {preview_files}" + (" ..." if len(facts.changed_files) > 5 else ""))
    what_changed.append(f"Diff size: +{facts.total_added} / -{facts.total_deleted} lines")
    if scope_class:
        what_changed.append(f"Requested scope class: {scope_class}")
    if expected_max > 0:
        what_changed.append(f"Requested file-change range: {expected_min}-{expected_max}")
    likely_files = repo_impact.get("likely_files") if isinstance(repo_impact.get("likely_files"), list) else []
    if likely_files:
        preview = []
        for f in likely_files[:5]:
            if not isinstance(f, dict):
                continue
            p = str(f.get("path") or "").strip()
            if p:
                preview.append(p)
        if preview:
            what_changed.append("Expected likely files: " + ", ".join(preview) + (" ..." if len(likely_files) > 5 else ""))

    if (is_copy or scope_class == "copy") and not small_patch:
        what_changed.append("Patch scope looks larger than a simple copy change; inspect for unintended refactors before PR.")

    manual_steps = verification_block.get("manual_steps") or []
    if replacement:
        manual_steps.append("Open the hero section in the UI and confirm the old text is gone and the new wording is displayed exactly as requested.")
    elif is_copy:
        manual_steps.append("Open the affected page and verify the messaging/copy update appears in the intended section.")
    manual_steps.append("Check desktop and mobile layouts for wrapping/spacing regressions around the updated text.")
    verification_block["manual_steps"] = manual_steps

    risks = []
    if (is_copy or scope_class == "copy") and not small_patch:
        risks.append("Patch appears broader than the requested copy-only change and may include unrelated layout/component edits.")
    if expected_max > 0 and len(facts.changed_files) > expected_max:
        risks.append(
            f"Patch exceeds the deliberation scope estimate ({len(facts.changed_files)} files touched vs expected {expected_min}-{expected_max})."
        )
    if len(facts.changed_files) > 8:
        risks.append("Many files changed for a small request; review for accidental edits.")

    scope_check = {
        "requested_scope_class": scope_class or None,
        "requested_file_change_range": {"min": expected_min, "max": expected_max} if expected_max > 0 else None,
        "actual_changed_files": len(facts.changed_files),
        "actual_line_delta": {"added": facts.total_added, "deleted": facts.total_deleted},
        "within_requested_scope": (len(facts.changed_files) <= expected_max) if expected_max > 0 else None,
        "repo_impact_hypothesis": repo_impact or None,
    }
    if isinstance(context_quality, dict) and context_quality:
        scope_check["context_quality"] = context_quality
    if isinstance(patch_intent_validation, dict) and patch_intent_validation:
        scope_check["patch_intent_validation"] = patch_intent_validation

    if isinstance(context_quality, dict) and context_quality:
        hit_rate = context_quality.get("retrieval_hit_rate_on_patch_files")
        if isinstance(hit_rate, (int, float)) and float(hit_rate) < 0.5 and len(facts.changed_files) >= 2:
            risks.append(
                "Low retrieval-to-patch overlap: the code model modified many files that were not in the retrieved context. Review for hallucinated scope."
            )
    if isinstance(patch_intent_validation, dict):
        if not bool(patch_intent_validation.get("ok")):
            risks.append("Patch intent validator reported scope/intent violations before or during verification.")
        else:
            warnings = patch_intent_validation.get("warnings")
            if isinstance(warnings, list):
                for w in warnings[:3]:
                    risks.append(str(w))

    return {
        "feature_title": title,
        "summary": summary,
        "what_changed": what_changed,
        "how_to_test": verification_block,
        "risks": risks,
        "scope_check": scope_check,
        "rollback": "Revert the PR or reset the branch to the default branch if needed.",
        "facts": {
            "diff_stat": facts.diff_stat,
            "changed_files": facts.changed_files,
            "numstat": facts.numstat_rows,
            "total_added": facts.total_added,
            "total_deleted": facts.total_deleted,
            "git_status": facts.git_status,
            "verification": verification or {},
            "patch_intent_validation": patch_intent_validation or {},
        },
    }


def build_review_pack(
    repo_dir: Path,
    feature: dict,
    verification: Optional[dict] = None,
    context_quality: Optional[dict] = None,
) -> dict[str, Any]:
    """
    Produces a UI-facing "review pack" so the user can understand:
    - what changed
    - how to test
    before creating a PR.

    We intentionally use deterministic summaries (grounded in the actual diff)
    to avoid speculative/hallucinated change descriptions in the review UI.
    """
    facts = collect_change_facts(repo_dir)
    base = _default_review_pack(feature, facts, verification=verification, context_quality=context_quality)
    return base
