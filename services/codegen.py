from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Optional

from services.llm import code_chat
from services.repo_context import RepoContextPack, build_context_pack, render_context_pack


def _read_text(path: Path, max_chars: int) -> str:
    try:
        txt = path.read_text(encoding="utf-8", errors="replace")
    except Exception:
        return ""
    if len(txt) > max_chars:
        return txt[:max_chars] + "\n...[truncated]\n"
    return txt


def _deliberation_prompt_block(feature: dict) -> str:
    deliberation = feature.get("deliberation") if isinstance(feature.get("deliberation"), dict) else {}
    repo_impact = feature.get("repo_impact_hypothesis") if isinstance(feature.get("repo_impact_hypothesis"), dict) else {}
    patch_contract = feature.get("patch_contract") if isinstance(feature.get("patch_contract"), dict) else {}
    selected_operator = feature.get("selected_operator_plan") if isinstance(feature.get("selected_operator_plan"), dict) else {}
    if not deliberation and not repo_impact and not patch_contract and not selected_operator:
        return "Structured deliberation: (not available)"

    payload: dict[str, Any] = {}
    if deliberation:
        payload["deliberation"] = {
            "problem_statement": deliberation.get("problem_statement"),
            "why_build": (deliberation.get("why_build") or [])[:4],
            "why_not_now": (deliberation.get("why_not_now") or [])[:4],
            "scope": deliberation.get("scope") or {},
            "blast_radius": deliberation.get("blast_radius") or {},
            "codebase_areas": (deliberation.get("codebase_areas") or [])[:6],
            "smallest_safe_change": deliberation.get("smallest_safe_change"),
            "avoid_changes": (deliberation.get("avoid_changes") or [])[:4],
            "unknowns": (deliberation.get("unknowns") or [])[:4],
        }
    if repo_impact:
        payload["repo_impact_hypothesis"] = {
            "areas": (repo_impact.get("areas") or [])[:6],
            "likely_files": [
                {
                    "path": f.get("path"),
                    "why": f.get("why"),
                    "confidence_0_1": f.get("confidence_0_1"),
                }
                for f in (repo_impact.get("likely_files") or [])[:8]
                if isinstance(f, dict)
            ],
            "notes": repo_impact.get("notes"),
        }
    if patch_contract:
        payload["patch_contract"] = {
            "task_topology": patch_contract.get("task_topology") or {},
            "invariants": patch_contract.get("invariants") or {},
            "repo_constraints": {
                "likely_edit_files": [
                    {"path": f.get("path"), "why": f.get("why")}
                    for f in (((patch_contract.get("repo_constraints") or {}).get("likely_edit_files") or [])[:10])
                    if isinstance(f, dict)
                ],
            },
            "validator_thresholds": patch_contract.get("validator_thresholds") or {},
            "operator_preferences": patch_contract.get("operator_preferences") or [],
        }
    if selected_operator:
        payload["selected_operator"] = {
            "operator": selected_operator.get("operator"),
            "reason": selected_operator.get("reason"),
            "target_path": selected_operator.get("target_path"),
            "candidate_paths": (selected_operator.get("candidate_paths") or [])[:10],
            "avoid_paths": (selected_operator.get("avoid_paths") or [])[:10],
        }
    return "Structured deliberation + impact hypothesis (JSON):\n" + json.dumps(payload, indent=2)


def _file_local_plan_prompt_block(feature: dict) -> str:
    plan = feature.get("file_local_edit_plan") if isinstance(feature.get("file_local_edit_plan"), dict) else {}
    if not plan:
        return ""
    payload = {
        "edit_shape": plan.get("edit_shape"),
        "anchor_terms": (plan.get("anchor_terms") or [])[:8],
        "primary_target": plan.get("primary_target") or None,
        "regions": (plan.get("regions") or [])[:4],
        "confidence_0_1": plan.get("confidence_0_1"),
    }
    return "File-local edit plan (JSON):\n" + json.dumps(payload, indent=2)


def _patch_ir_prompt_block(feature: dict) -> str:
    patch_ir = feature.get("patch_ir") if isinstance(feature.get("patch_ir"), dict) else {}
    if not patch_ir:
        return ""
    payload = {
        "strategy": patch_ir.get("strategy") or {},
        "operations": (patch_ir.get("operations") or [])[:4],
    }
    return "Patch IR (JSON):\n" + json.dumps(payload, indent=2)


def _replace_region_by_lines(original: str, updated_region: str, start_line: int, end_line: int) -> str:
    lines = original.splitlines(keepends=True)
    newline = "\n"
    for ln in lines:
        if ln.endswith("\r\n"):
            newline = "\r\n"
            break
        if ln.endswith("\n"):
            newline = "\n"
            break
    new_region = updated_region
    if new_region and not new_region.endswith(("\n", "\r\n")):
        new_region = new_region + newline
    repl_lines = new_region.splitlines(keepends=True) if new_region else []
    s = max(1, int(start_line or 1))
    e = max(s, int(end_line or s))
    return "".join(lines[: s - 1] + repl_lines + lines[e:])


def generate_localized_region_patch(
    repo_dir: Path,
    feature: dict,
    operator_plan: dict,
    patch_ir: Optional[dict] = None,
) -> dict[str, Any]:
    target_path = str((operator_plan or {}).get("target_path") or "").strip()
    region = (operator_plan or {}).get("target_region") if isinstance((operator_plan or {}).get("target_region"), dict) else {}
    if not target_path or not region:
        raise RuntimeError("localized_region_llm_patch operator requires target_path and target_region")
    start_line = int(region.get("start_line") or 1)
    end_line = int(region.get("end_line") or start_line)
    if end_line < start_line:
        end_line = start_line
    abs_path = (Path(repo_dir) / target_path).resolve()
    original = abs_path.read_text(encoding="utf-8", errors="replace")
    lines = original.splitlines()
    total_lines = len(lines)
    if total_lines <= 0:
        raise RuntimeError(f"Target file is empty or unreadable: {target_path}")
    start_line = max(1, min(start_line, total_lines))
    end_line = max(start_line, min(end_line, total_lines))
    region_lines = lines[start_line - 1 : end_line]
    before_lines = lines[max(0, start_line - 1 - 18) : start_line - 1]
    after_lines = lines[end_line : min(total_lines, end_line + 18)]

    title = (feature.get("title") or "Feature proposal").strip()
    rationale = (feature.get("rationale") or "").strip()
    tasks = feature.get("tasks") or []

    prompt = f"""
You are a senior software engineer performing a LOCALIZED REGION EDIT in a single file.

Rules:
- Edit ONLY the target region.
- Preserve code/file structure outside the region.
- Return STRICT JSON only.
- Do not rewrite the full file.
- Keep the change minimal and scoped to the requested feature.
- If the region must grow slightly to maintain valid JSX/TSX syntax, do the smallest possible adjustment.

Target file: {target_path}
Target region lines: {start_line}-{end_line}
Anchor text: {region.get("anchor_text") or ""}
Anchor terms: {(region.get("anchor_terms") or [])[:8]}

Feature:
Title: {title}
Rationale: {rationale}
Tasks: {tasks}
{_deliberation_prompt_block(feature)}
{_file_local_plan_prompt_block(feature)}
{_patch_ir_prompt_block(feature)}

Context before region (for orientation only; do not rewrite unless the region edit requires syntax balancing):
{chr(10).join(before_lines[-18:])}

CURRENT TARGET REGION (edit this):
{chr(10).join(region_lines)}

Context after region (for orientation only):
{chr(10).join(after_lines[:18])}

Output JSON schema:
{{
  "updated_region": "full replacement text for the target region only",
  "commit_message": "short",
  "pr_title": "short",
  "pr_body": "markdown"
}}
""".strip()

    raw = code_chat(prompt, temperature=0.1) or ""
    try:
        obj = json.loads(raw)
    except json.JSONDecodeError:
        start = raw.find("{")
        end = raw.rfind("}")
        if start != -1 and end != -1 and end > start:
            obj = json.loads(raw[start : end + 1])
        else:
            obj = {}
    updated_region = obj.get("updated_region")
    if not isinstance(updated_region, str):
        raise RuntimeError("localized_region_llm_patch did not return 'updated_region'")
    new_file = _replace_region_by_lines(original, updated_region, start_line, end_line)
    if new_file == original:
        raise RuntimeError("localized_region_llm_patch produced no changes")
    commit_message = (obj.get("commit_message") or f"Update section in {Path(target_path).name}").strip()
    pr_title = (obj.get("pr_title") or title).strip()
    pr_body = (obj.get("pr_body") or rationale or "Localized UI/content update.").strip()
    return {
        "files": [{"path": target_path, "action": "modify", "content": new_file}],
        "commit_message": commit_message[:120],
        "pr_title": pr_title[:120],
        "pr_body": pr_body,
    }


def generate_patch(
    repo_dir: Path,
    feature: dict,
    guidance: Optional[dict] = None,
    context_pack: Optional[RepoContextPack] = None,
) -> dict[str, Any]:
    """
    Produces a structured patch:
    {
      "files": [{"path": "...", "action": "add|modify", "content": "..."}],
      "commit_message": "...",
      "pr_title": "...",
      "pr_body": "..."
    }
    """
    guidance = guidance or {}
    title = (feature.get("title") or "Feature proposal").strip()
    rationale = (feature.get("rationale") or "").strip()
    tasks = feature.get("tasks") or []

    # Retrieval-based repo context (bounded).
    pack = context_pack or build_context_pack(repo_dir, feature, guidance=guidance)
    context = render_context_pack(pack)

    # Provide limited repo context to avoid huge prompts.
    try:
        import subprocess

        out = subprocess.check_output(["git", "ls-files"], cwd=str(repo_dir))
        files = out.decode("utf-8", errors="replace").splitlines()
    except Exception:
        files = []
    file_list = "\n".join(files[:400])

    pc = feature.get("patch_contract") if isinstance(feature.get("patch_contract"), dict) else {}
    thresholds = (pc or {}).get("validator_thresholds") or {}
    max_delta = int(thresholds.get("max_line_delta_soft") or 300)
    max_files = int(((pc or {}).get("invariants") or {}).get("expected_file_change_count", {}).get("max") or 8)

    prompt = f"""
You are a senior software engineer. Generate a minimal, high-quality code change implementing the feature.

Constraints:
- Keep changes small and focused (MVP).
- Total lines changed across ALL files (additions + deletions combined) MUST stay under {max_delta}. Make surgical edits — never rewrite an entire file when only a few lines need to change.
- Change at most {max_files} files. Do not reformat, reorganise, or clean up code outside the immediate feature scope.
- Prefer adding tests when obvious and feasible.
- Do not add new dependencies unless necessary.
- Return STRICT JSON only.
- Treat the structured deliberation below as a scope boundary. Do not widen the change beyond the smallest safe implementation unless required by the codebase.
- If selected_operator.candidate_paths is present, edit only those files unless you can prove they do not contain the requested change.
- If selected_operator.avoid_paths is present, avoid changing those files unless the request explicitly targets them.

Repo context:
Search terms: {pack.terms}
{context}

Tracked files (first 400):
{file_list}

Feature to implement:
Title: {title}
Rationale: {rationale}
Tasks: {tasks}
{_deliberation_prompt_block(feature)}
{_file_local_plan_prompt_block(feature)}
{_patch_ir_prompt_block(feature)}

Output JSON schema:
{{
  "files": [
    {{"path": "relative/path.ext", "action": "add|modify", "content": "FULL FILE CONTENT"}}
  ],
  "commit_message": "short",
  "pr_title": "short",
  "pr_body": "markdown"
}}
""".strip()

    raw = code_chat(prompt, temperature=0.1) or ""
    try:
        obj = json.loads(raw)
    except json.JSONDecodeError:
        # Try extracting a JSON object from a noisy response.
        start = raw.find("{")
        end = raw.rfind("}")
        if start != -1 and end != -1 and end > start:
            obj = json.loads(raw[start : end + 1])
        else:
            obj = {}

    files_out = obj.get("files")
    if not isinstance(files_out, list):
        files_out = []

    cleaned_files = []
    for f in files_out[:30]:
        if not isinstance(f, dict):
            continue
        path = (f.get("path") or "").strip().lstrip("/")
        if not path or ".." in Path(path).parts:
            continue
        action = (f.get("action") or "modify").strip()
        if action not in {"add", "modify"}:
            continue
        content = f.get("content")
        if not isinstance(content, str):
            continue
        cleaned_files.append({"path": path, "action": action, "content": content})

    commit_message = (obj.get("commit_message") or f"Implement: {title}").strip()
    pr_title = (obj.get("pr_title") or title).strip()
    pr_body = (obj.get("pr_body") or rationale).strip()

    return {
        "files": cleaned_files,
        "commit_message": commit_message[:120],
        "pr_title": pr_title[:120],
        "pr_body": pr_body,
    }


def repair_patch(
    repo_dir: Path,
    feature: dict,
    previous_patch: dict,
    verification_failure: dict,
    guidance: Optional[dict] = None,
    context_pack: Optional[RepoContextPack] = None,
) -> dict[str, Any]:
    """
    Ask the code model to repair a failing patch given verification output.
    Returns a new structured patch JSON.
    """
    guidance = guidance or {}
    title = (feature.get("title") or "Feature proposal").strip()
    tasks = feature.get("tasks") or []

    pack = context_pack or build_context_pack(repo_dir, feature, guidance=guidance)
    context = render_context_pack(pack)

    pc = feature.get("patch_contract") if isinstance(feature.get("patch_contract"), dict) else {}
    thresholds = (pc or {}).get("validator_thresholds") or {}
    max_delta = int(thresholds.get("max_line_delta_soft") or 300)
    max_files = int(((pc or {}).get("invariants") or {}).get("expected_file_change_count", {}).get("max") or 8)

    prev_delta = 0
    prev_files_list = previous_patch.get("files") if isinstance(previous_patch, dict) else []
    if isinstance(prev_files_list, list):
        prev_delta = sum(
            len((f.get("content") or "").splitlines())
            for f in prev_files_list
            if isinstance(f, dict)
        )
    scope_note = (
        f" The previous attempt was too large (estimated ~{prev_delta} lines of output)."
        if prev_delta > max_delta
        else ""
    )

    prompt = f"""
You are a senior software engineer.
You previously generated a patch for this feature, but it FAILED verification.
Your job: return a corrected patch that passes the checks and still implements the feature.

Rules:
- Return STRICT JSON only (same schema as before).
- Total lines changed across ALL files (additions + deletions combined) MUST stay under {max_delta}. Make surgical edits — never rewrite an entire file when only a few lines need to change.{scope_note}
- Change at most {max_files} files. Do not reformat or clean up code outside the immediate feature scope.
- If the fix requires adding a test, do so.
- Do NOT add new dependencies unless necessary.
- Keep the repaired patch within the intended scope (see structured deliberation below) unless the failure proves a wider change is required.
- If selected_operator.candidate_paths is present, restrict edits to those files and satisfy the exact requested change before any refactor.

Feature:
Title: {title}
Tasks: {tasks}
{_deliberation_prompt_block(feature)}
{_file_local_plan_prompt_block(feature)}
{_patch_ir_prompt_block(feature)}

Previous patch JSON:
{json.dumps(previous_patch, indent=2)[:16000]}

Verification failure:
{json.dumps(verification_failure, indent=2)[:16000]}

Repo context:
Search terms: {pack.terms}
{context}

Output JSON schema:
{{
  "files": [
    {{"path": "relative/path.ext", "action": "add|modify", "content": "FULL FILE CONTENT"}}
  ],
  "commit_message": "short",
  "pr_title": "short",
  "pr_body": "markdown"
}}
""".strip()

    raw = code_chat(prompt, temperature=0.1) or ""
    try:
        obj = json.loads(raw)
    except json.JSONDecodeError:
        start = raw.find("{")
        end = raw.rfind("}")
        if start != -1 and end != -1 and end > start:
            obj = json.loads(raw[start : end + 1])
        else:
            obj = {}

    files_out = obj.get("files")
    if not isinstance(files_out, list):
        files_out = []

    cleaned_files = []
    for f in files_out[:30]:
        if not isinstance(f, dict):
            continue
        path = (f.get("path") or "").strip().lstrip("/")
        if not path or ".." in Path(path).parts:
            continue
        action = (f.get("action") or "modify").strip()
        if action not in {"add", "modify"}:
            continue
        content = f.get("content")
        if not isinstance(content, str):
            continue
        cleaned_files.append({"path": path, "action": action, "content": content})

    commit_message = (obj.get("commit_message") or f"Fix: {title}").strip()
    pr_title = (obj.get("pr_title") or f"{title} (fix)").strip()
    pr_body = (obj.get("pr_body") or "").strip()

    return {
        "files": cleaned_files,
        "commit_message": commit_message[:120],
        "pr_title": pr_title[:120],
        "pr_body": pr_body,
    }
