from __future__ import annotations

import difflib
import json
import subprocess
from pathlib import Path
from typing import Any, Optional

from config import settings
from services.llm import verification_chat, verification_model_info


def _safe_json_loads(raw: str) -> dict[str, Any]:
    s = str(raw or "").strip()
    if not s:
        return {}
    try:
        obj = json.loads(s)
        return obj if isinstance(obj, dict) else {}
    except Exception:
        pass
    start = s.find("{")
    end = s.rfind("}")
    if start != -1 and end != -1 and end > start:
        try:
            obj = json.loads(s[start : end + 1])
            return obj if isinstance(obj, dict) else {}
        except Exception:
            return {}
    return {}


def _trim(text: str, max_chars: int) -> str:
    t = str(text or "")
    if len(t) <= max_chars:
        return t
    return t[:max_chars] + "\n...[truncated]\n"


def _collect_patch_diff_summary(repo_dir: Path, patch: dict, max_chars: int) -> dict[str, Any]:
    files = patch.get("files") if isinstance(patch, dict) else []
    if not isinstance(files, list):
        files = []
    changed_files: list[dict[str, Any]] = []
    total_added = 0
    total_deleted = 0
    chunks: list[str] = []
    for row in files[:30]:
        if not isinstance(row, dict):
            continue
        path = str(row.get("path") or "").strip().lstrip("/")
        content = row.get("content")
        if not path or not isinstance(content, str):
            continue
        # write_files() has already applied the patch to disk, so reading the
        # file directly would give us base == content and an empty diff.
        # Use git to recover the pre-patch content from HEAD instead.
        try:
            git_out = subprocess.check_output(
                ["git", "show", f"HEAD:{path}"],
                cwd=str(repo_dir),
                stderr=subprocess.DEVNULL,
            )
            base = git_out.decode("utf-8", errors="replace")
        except Exception:
            base = ""  # new file — diff will show all lines as additions
        diff = list(
            difflib.unified_diff(
                base.splitlines(),
                content.splitlines(),
                fromfile=f"a/{path}",
                tofile=f"b/{path}",
                lineterm="",
            )
        )
        added = 0
        deleted = 0
        for line in diff:
            if line.startswith("+++") or line.startswith("---") or line.startswith("@@"):
                continue
            if line.startswith("+"):
                added += 1
            elif line.startswith("-"):
                deleted += 1
        total_added += added
        total_deleted += deleted
        changed_files.append({"path": path, "added": added, "deleted": deleted})
        if diff:
            chunks.append(_trim("\n".join(diff[:220]), 5000))
    combined = _trim("\n\n".join(chunks), max_chars=max_chars)
    return {
        "changed_files": changed_files,
        "total_added": total_added,
        "total_deleted": total_deleted,
        "unified_diff_excerpt": combined,
    }


def _current_code_model() -> str:
    provider = settings.LLM_PROVIDER
    if provider == "openrouter":
        return getattr(settings, "OPENROUTER_CODE_MODEL", None) or getattr(settings, "OPENROUTER_CHAT_MODEL", None) or ""
    if provider == "azure":
        return (getattr(settings, "AZURE_OPENAI_CODE_DEPLOYMENT", "") or "").strip() or settings.AZURE_OPENAI_DEFAULT_DEPLOYMENT
    if provider == "gemini":
        return getattr(settings, "GEMINI_CODE_MODEL", None) or getattr(settings, "GEMINI_CHAT_MODEL", None) or ""
    if provider == "ollama":
        return getattr(settings, "OLLAMA_CODE_MODEL", None) or settings.OLLAMA_CHAT_MODEL
    return ""


def _deterministic_baseline(verify_result: dict) -> dict[str, Any]:
    ok = bool(verify_result.get("ok"))
    blocked = bool(verify_result.get("blocked"))
    summary = str(verify_result.get("summary") or "")
    if ok:
        status = "pass"
        conf = 0.8
    elif blocked:
        status = "needs_manual_review"
        conf = 0.75
    else:
        status = "fail"
        conf = 0.95
    return {"status": status, "confidence_0_1": conf, "summary": summary}


def run_verification_agent(
    repo_dir: Path,
    *,
    feature: Optional[dict],
    patch: dict,
    patch_contract: Optional[dict],
    verify_result: dict,
    context_quality: Optional[dict] = None,
    intra_file_locality: Optional[dict] = None,
    operator_plan: Optional[dict] = None,
) -> dict[str, Any]:
    """
    Robust verification layer:
    - deterministic baseline from command checks
    - independent LLM verification judge (separate model selector from codegen path)
    """
    baseline = _deterministic_baseline(verify_result if isinstance(verify_result, dict) else {})
    model_info = verification_model_info()
    code_model = _current_code_model()
    verification_model = str(model_info.get("model") or "")
    model_conflict = bool(code_model and verification_model and code_model == verification_model)

    result: dict[str, Any] = {
        "enabled": bool(getattr(settings, "VERIFICATION_AGENT_ENABLED", True)),
        "provider": model_info.get("provider"),
        "model": verification_model,
        "code_model": code_model,
        "code_model_conflict": model_conflict,
        "status": baseline["status"],
        "confidence_0_1": baseline["confidence_0_1"],
        "summary": baseline["summary"] or "verification baseline",
        "findings": [],
        "missing_checks": [],
        "risk_level": "medium" if baseline["status"] != "pass" else "low",
        "enforced_fail": False,
        "enforced_blocked": False,
    }
    if not result["enabled"]:
        return result

    # If deterministic checks already failed hard, keep fail and avoid LLM churn.
    if baseline["status"] == "fail":
        result["enforced_fail"] = True
        result["findings"] = ["Deterministic verification checks failed."]
        result["risk_level"] = "high"
        return result

    diff_summary = _collect_patch_diff_summary(
        repo_dir,
        patch,
        max_chars=max(4000, int(getattr(settings, "VERIFICATION_AGENT_MAX_DIFF_CHARS", 16000))),
    )
    feature = feature if isinstance(feature, dict) else {}
    patch_contract = patch_contract if isinstance(patch_contract, dict) else {}
    context_quality = context_quality if isinstance(context_quality, dict) else {}
    intra_file_locality = intra_file_locality if isinstance(intra_file_locality, dict) else {}
    operator_plan = operator_plan if isinstance(operator_plan, dict) else {}

    prompt = f"""
You are an independent verification agent.
Your job is to audit whether a generated patch is complete, safe, and aligned with the requested intent.
Do NOT rewrite code. Do NOT produce patches. Only return a verification verdict JSON.

Return strict JSON with keys:
- status: one of ["pass","fail","needs_manual_review"]
- confidence_0_1: number 0..1
- summary: short sentence
- findings: list of concrete findings
- missing_checks: list of tests/checks still needed
- risk_level: one of ["low","medium","high"]

Rules:
- If deterministic verification failed, status must be "fail".
- If deterministic verification is blocked by environment, status may be "needs_manual_review".
- For low-scope requests, fail if the patch appears over-broad or misses required invariants.
- Prefer precision over optimism.

Feature:
{json.dumps({"title": feature.get("title"), "rationale": feature.get("rationale"), "tasks": (feature.get("tasks") or [])[:8]}, indent=2)}

Patch contract:
{json.dumps({"task_topology": patch_contract.get("task_topology"), "invariants": patch_contract.get("invariants"), "validator_thresholds": patch_contract.get("validator_thresholds")}, indent=2)}

Deterministic verification result:
{json.dumps(verify_result, indent=2)[:12000]}

Patch diff summary:
{json.dumps(diff_summary, indent=2)[:12000]}

Context telemetry:
{json.dumps(context_quality, indent=2)[:5000]}

Intra-file locality telemetry:
{json.dumps(intra_file_locality, indent=2)[:5000]}

Operator plan:
{json.dumps(operator_plan, indent=2)[:4000]}
""".strip()

    try:
        raw = verification_chat(prompt, temperature=0.0)
        obj = _safe_json_loads(raw)
    except Exception as e:
        result["findings"] = [f"Verification agent unavailable: {str(e)}"]
        # Keep deterministic result if verifier model errors.
        return result

    status = str(obj.get("status") or "").strip().lower()
    if status not in {"pass", "fail", "needs_manual_review"}:
        status = baseline["status"]
    conf = obj.get("confidence_0_1")
    try:
        conf_val = float(conf)
    except Exception:
        conf_val = float(baseline["confidence_0_1"])
    conf_val = max(0.0, min(1.0, conf_val))
    summary = str(obj.get("summary") or baseline["summary"] or "verification complete").strip()
    findings = obj.get("findings") if isinstance(obj.get("findings"), list) else []
    missing_checks = obj.get("missing_checks") if isinstance(obj.get("missing_checks"), list) else []
    risk_level = str(obj.get("risk_level") or "").strip().lower()
    if risk_level not in {"low", "medium", "high"}:
        risk_level = "medium" if status != "pass" else "low"

    result.update(
        {
            "status": status,
            "confidence_0_1": round(conf_val, 2),
            "summary": summary,
            "findings": [str(x) for x in findings[:8]],
            "missing_checks": [str(x) for x in missing_checks[:8]],
            "risk_level": risk_level,
        }
    )

    strict = bool(getattr(settings, "VERIFICATION_AGENT_STRICT_MODE", True))
    fail_conf = float(getattr(settings, "VERIFICATION_AGENT_FAIL_CONFIDENCE", 0.75))
    if strict and status == "fail" and conf_val >= fail_conf:
        result["enforced_fail"] = True
    if strict and status == "needs_manual_review" and baseline["status"] == "pass":
        result["enforced_blocked"] = True
    return result

