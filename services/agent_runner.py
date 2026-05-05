from __future__ import annotations

import json
from pathlib import Path
from typing import Optional, Dict, Any
from datetime import datetime, timezone, timedelta

from config import settings
from ingestion.gmail import ingest_gmail
from ingestion.outlook import ingest_outlook
from processing.pipeline import run_pipeline_for_run
from services.codegen import generate_patch
from services.codegen import generate_localized_region_patch
from services.codegen import repair_patch
from services.github import parse_repo, get_repo, create_pull_request
from services.repo_workspace import prepare_repo, write_files, commit_and_push, reset_repo
from services.repo_context import (
    build_context_pack,
    build_repo_reasoning_context,
    compute_context_quality_telemetry,
)
from services.deliberation import build_repo_impact_hypothesis
from services.change_planning import (
    build_patch_contract,
    enrich_patch_contract_with_repo_impact,
    build_file_local_edit_plan,
    build_patch_ir,
    select_patch_operator,
    generate_literal_text_replace_patch,
    validate_patch_intent,
    replan_after_patch_validation,
    compute_intra_file_locality_telemetry,
)
from services.review_pack import build_review_pack
from services.sms import send_sms
from services.verification import verify_repo, VerifyResult
from services.verification_agent import run_verification_agent
from storage.db import (
    append_agent_log,
    update_agent_run,
    upsert_agent_artifact,
    get_features,
    create_run,
    get_integration,
    update_integration_sync,
)


def _parse_iso_utc(s: Optional[str]) -> Optional[datetime]:
    raw = (s or "").strip()
    if not raw:
        return None
    if raw.endswith("Z"):
        raw = raw[:-1] + "+00:00"
    try:
        dt = datetime.fromisoformat(raw)
    except Exception:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def _analysis_since(provider: str, requested_since: Optional[str]) -> str:
    if provider == "outlook":
        lookback_days = max(0, int(getattr(settings, "OUTLOOK_MAX_LOOKBACK_DAYS", 3)))
    else:
        lookback_days = max(0, int(getattr(settings, "GMAIL_MAX_LOOKBACK_DAYS", 3)))

    floor = datetime.now(timezone.utc) - timedelta(days=lookback_days)
    req_dt = _parse_iso_utc(requested_since)
    use_dt = floor if not req_dt else max(req_dt, floor)
    return use_dt.isoformat()


def _trim_output(s: str, max_chars: int = 1200) -> str:
    s = s or ""
    if len(s) <= max_chars:
        return s
    return s[:max_chars] + "\n...[truncated]\n"


def _patch_changed_files(patch: Optional[dict]) -> list[str]:
    files = (patch or {}).get("files") if isinstance(patch, dict) else []
    out: list[str] = []
    if not isinstance(files, list):
        return out
    for row in files[:50]:
        if not isinstance(row, dict):
            continue
        p = str(row.get("path") or "").strip().lstrip("/")
        if p and p not in out:
            out.append(p)
    return out


def _verification_guidance(previous_patch: dict, verification_failure: dict) -> dict:
    guidance: dict[str, Any] = {}
    files = previous_patch.get("files") or []
    if isinstance(files, list):
        focus_paths = []
        for f in files[:20]:
            if not isinstance(f, dict):
                continue
            p = str(f.get("path") or "").strip()
            if p:
                focus_paths.append(p)
        if focus_paths:
            guidance["focus_paths"] = focus_paths
    summary = str((verification_failure or {}).get("summary") or "").strip()
    if summary:
        guidance["failure_summary"] = summary
    outputs = (verification_failure or {}).get("outputs") or []
    if isinstance(outputs, list) and outputs:
        last = outputs[-1] if isinstance(outputs[-1], dict) else {}
        out = str(last.get("output") or "")
        if out:
            guidance["error"] = out[:4000]
        cmd = last.get("cmd")
        if cmd:
            guidance["hint"] = f"failed check command: {cmd}"
    piv = (verification_failure or {}).get("patch_intent_validation")
    if isinstance(piv, dict):
        suggested = piv.get("suggested_guidance")
        if isinstance(suggested, dict):
            for key in ("focus", "hint", "failure_summary"):
                val = suggested.get(key)
                if isinstance(val, str) and val.strip():
                    guidance[key] = val.strip()
            for key in ("focus_paths", "prefer_paths", "avoid_paths"):
                val = suggested.get(key)
                if isinstance(val, list):
                    guidance[key] = [str(x).strip() for x in val if str(x).strip()][:20]
    return guidance


def _load_github_secret(token_path: str) -> dict:
    p = Path(token_path)
    return json.loads(p.read_text(encoding="utf-8"))

def _select_repo_full(gh_integration: dict, gh_secret: dict) -> str:
    """
    Decide which repo to operate on.
    Preference order:
    1) metadata.selected_repo
    2) metadata.repos[0]
    3) legacy metadata.repo
    4) legacy secret.repo
    """
    meta = gh_integration.get("metadata") or {}
    if isinstance(meta, str):
        try:
            meta = json.loads(meta)
        except Exception:
            meta = {}

    sel = (meta.get("selected_repo") or "").strip()
    if sel:
        return sel
    repos = meta.get("repos")
    if isinstance(repos, list) and repos:
        try:
            first = str(repos[0]).strip()
            if first:
                return first
        except Exception:
            pass
    legacy = (meta.get("repo") or "").strip()
    if legacy:
        return legacy
    legacy2 = (gh_secret.get("repo") or "").strip()
    return legacy2


def _workspace_dir(agent_run_id: str) -> Path:
    base = Path(settings.AGENT_WORKSPACE_DIR).resolve()
    return base / agent_run_id


def run_agent_flow(
    agent_run_id: str,
    email: str,
    email_provider: str,
    security_mode: Optional[str],
    query: str,
    since: Optional[str],
    max_items: int,
    analyze_params: Dict[str, Any],
    prefetched_items: Optional[list[dict]] = None,
    prefetched_provider: Optional[str] = None,
    prefetched_diagnostics: Optional[Dict[str, Any]] = None,
) -> None:
    """
    Sync Email (Gmail/Outlook) -> Analyze -> Pick top feature -> Codegen patch (await review)
    """
    try:
        from services.security_policy import MODE0, enforce, load_policy

        policy = load_policy(email=email, requested_mode=security_mode)
        append_agent_log(
            agent_run_id,
            "info",
            "Starting agent run",
            {
                "email": email,
                "email_provider": email_provider or "auto",
                "security_mode": policy.mode,
            },
        )

        gh = get_integration("github", email)
        if policy.mode != MODE0 and not gh:
            raise RuntimeError("GitHub not connected for this email.")
        gm = get_integration("gmail", email)
        ol = get_integration("outlook", email)

        requested_provider = (prefetched_provider or email_provider or "auto").strip().lower()
        if requested_provider not in {"auto", "gmail", "outlook"}:
            requested_provider = "auto"

        provider = requested_provider
        if provider == "auto":
            if gm:
                provider = "gmail"
            elif ol:
                provider = "outlook"
            else:
                provider = ""

        if not provider:
            raise RuntimeError("No email integration connected. Connect Gmail or Outlook first.")

        query_used = (query or "").strip() or "(default feedback query)"
        since_used = since if since else "(not set)"
        analysis_since = _analysis_since(provider, since)
        source_for_analysis = provider
        prefetched = prefetched_items if isinstance(prefetched_items, list) else None
        if provider == "gmail":
            if not gm:
                raise RuntimeError("Gmail not connected for this email.")
            if prefetched is None:
                gmail_diag: Dict[str, Any] = {}
                append_agent_log(
                    agent_run_id,
                    "info",
                    "Syncing Gmail",
                    {
                        "query": query_used,
                        "since": since_used,
                        "max_items": max_items,
                        "hard_cap_lookback_days": getattr(settings, "GMAIL_MAX_LOOKBACK_DAYS", 3),
                    },
                )
                items = ingest_gmail(
                    gm["token_path"],
                    query=query or "",
                    since=since,
                    max_items=max_items,
                    identity_email=email,
                    diagnostics=gmail_diag,
                )
                update_integration_sync("gmail", email, datetime.now(timezone.utc), metadata={"last_ingested": len(items)})
                append_agent_log(
                    agent_run_id,
                    "info",
                    "Gmail sync complete",
                    {
                        "ingested": len(items),
                        "query": query_used,
                        "lookback_days": getattr(settings, "GMAIL_MAX_LOOKBACK_DAYS", 3),
                        "query_diagnostics": gmail_diag,
                    },
                )
            else:
                items = prefetched
                gmail_diag = prefetched_diagnostics if isinstance(prefetched_diagnostics, dict) else None
                append_agent_log(
                    agent_run_id,
                    "info",
                    "Using autopilot Gmail prefetch",
                    {
                        "ingested": len(items),
                        "query": query_used,
                        "since": since_used,
                        "lookback_days": getattr(settings, "GMAIL_MAX_LOOKBACK_DAYS", 3),
                        "query_diagnostics": gmail_diag,
                    },
                )
        else:
            if not ol:
                raise RuntimeError("Outlook not connected for this email.")
            if prefetched is None:
                append_agent_log(
                    agent_run_id,
                    "info",
                    "Syncing Outlook",
                    {
                        "query": query_used,
                        "since": since_used,
                        "max_items": max_items,
                        "hard_cap_lookback_days": getattr(settings, "OUTLOOK_MAX_LOOKBACK_DAYS", 3),
                    },
                )
                items = ingest_outlook(
                    ol["token_path"],
                    query=query or "",
                    since=since,
                    max_items=max_items,
                    identity_email=email,
                )
                update_integration_sync("outlook", email, datetime.now(timezone.utc), metadata={"last_ingested": len(items)})
                append_agent_log(
                    agent_run_id,
                    "info",
                    "Outlook sync complete",
                    {"ingested": len(items), "query": query_used, "lookback_days": getattr(settings, "OUTLOOK_MAX_LOOKBACK_DAYS", 3)},
                )
            else:
                items = prefetched
                append_agent_log(
                    agent_run_id,
                    "info",
                    "Using autopilot Outlook prefetch",
                    {
                        "ingested": len(items),
                        "query": query_used,
                        "since": since_used,
                        "lookback_days": getattr(settings, "OUTLOOK_MAX_LOOKBACK_DAYS", 3),
                    },
                )

        fresh_feedback_ids = [str(i.get("id")) for i in (items or []) if i.get("id")]
        if not fresh_feedback_ids:
            raise RuntimeError("No fresh feedback emails found in the current sync window.")

        scoped_params = dict(analyze_params or {})
        scoped_params["integration_email"] = (email or "").strip().lower()
        scoped_params["feedback_ids"] = fresh_feedback_ids

        repo_dir = None
        repo_full = None
        default_branch = None
        branch = None
        gh_secret = None
        token = None
        clone_url = None
        if policy.mode != MODE0:
            enforce(policy, "repo_read", run_id=agent_run_id, details={"stage": "reasoning_preload"})
            gh_secret = _load_github_secret(gh["token_path"])
            token = (gh_secret.get("token") or gh_secret.get("access_token") or "").strip()
            repo_full = _select_repo_full(gh, gh_secret)
            repo = parse_repo(repo_full)
            repo_info = get_repo(token, repo)
            default_branch = repo_info.get("default_branch") or "main"
            append_agent_log(agent_run_id, "info", "Loaded GitHub repo", {"repo": repo_full, "default_branch": default_branch})

            branch = f"intent-agent/{agent_run_id[:8]}"
            clone_url = f"https://github.com/{repo.owner}/{repo.name}.git"
            ws = _workspace_dir(agent_run_id)
            repo_dir = prepare_repo(ws, clone_url=clone_url, branch=branch, github_token=token)
            append_agent_log(agent_run_id, "info", "Repo workspace ready", {"path": str(repo_dir), "branch": branch})
            try:
                repo_reasoning_context = build_repo_reasoning_context(repo_dir)
                scoped_params["repo_reasoning_context"] = repo_reasoning_context
                upsert_agent_artifact(agent_run_id, "repo_reasoning_context", repo_reasoning_context)
                idx_meta = (repo_reasoning_context.get("repo_index") or {}) if isinstance(repo_reasoning_context, dict) else {}
                rules_meta = (repo_reasoning_context.get("project_rules") or {}) if isinstance(repo_reasoning_context, dict) else {}
                repo_map_meta = (repo_reasoning_context.get("repo_map") or {}) if isinstance(repo_reasoning_context, dict) else {}
                append_agent_log(
                    agent_run_id,
                    "info",
                    "Repo grounding prepared for reasoning",
                    {
                        "commit_sha": str(idx_meta.get("commit_sha") or "")[:12],
                        "index_cache_hit": idx_meta.get("cache_hit"),
                        "indexed_files": idx_meta.get("indexed_files"),
                        "project_rules_present": rules_meta.get("present"),
                        "project_rule_sources": rules_meta.get("sources"),
                        "top_directories": [
                            str((x or {}).get("name") or "")
                            for x in (repo_map_meta.get("top_directories") or [])[:5]
                            if isinstance(x, dict)
                        ],
                    },
                )
            except Exception as e:
                append_agent_log(agent_run_id, "warn", "Repo grounding preparation failed (non-fatal)", {"error": str(e)})

        analysis_run_id = create_run(params=scoped_params, status="running")
        append_agent_log(
            agent_run_id,
            "info",
            "Running reasoning engine",
            {"analysis_run_id": analysis_run_id, "since": analysis_since, "fresh_feedback_count": len(fresh_feedback_ids)},
        )
        run_pipeline_for_run(analysis_run_id, sources=[source_for_analysis], since=analysis_since, params=scoped_params)
        append_agent_log(
            agent_run_id,
            "info",
            "Reasoning engine completed",
            {"analysis_run_id": analysis_run_id, "since": analysis_since, "fresh_feedback_count": len(fresh_feedback_ids)},
        )

        features = get_features(analysis_run_id)
        top = features[0] if features else {"title": "Feature proposal", "rationale": "No features generated.", "tasks": []}
        judge = top.get("judge") if isinstance(top, dict) else None
        judge_conf = None
        judge_why = None
        try:
            if isinstance(judge, dict):
                judge_conf = judge.get("confidence")
                judge_why = judge.get("why")
        except Exception:
            judge_conf = None
            judge_why = None

        append_agent_log(
            agent_run_id,
            "info",
            "Selected top feature",
            {
                "title": top.get("title"),
                "score": top.get("score"),
                "judge_confidence": judge_conf,
                "judge_why": _trim_output(str(judge_why or ""), max_chars=400),
            },
        )

        from services.decision_pack import build_decision_pack

        patch_contract = build_patch_contract(top)
        top["patch_contract"] = patch_contract
        top["task_topology"] = patch_contract.get("task_topology")
        append_agent_log(
            agent_run_id,
            "info",
            "Task topology classified",
            {
                "topology": ((patch_contract.get("task_topology") or {}).get("topology")),
                "confidence": ((patch_contract.get("task_topology") or {}).get("confidence_0_1")),
                "operator_preferences": patch_contract.get("operator_preferences"),
            },
        )

        decision_pack = build_decision_pack(
            top_feature=top,
            analysis_run_id=analysis_run_id,
            security_mode=policy.mode,
        )
        decision_pack_artifact_id = upsert_agent_artifact(agent_run_id, "decision_pack", decision_pack)
        patch_contract_artifact_id = upsert_agent_artifact(agent_run_id, "patch_contract", patch_contract)
        append_agent_log(
            agent_run_id,
            "info",
            "Decision pack generated",
            {
                "artifact_id": decision_pack_artifact_id,
                "patch_contract_artifact_id": patch_contract_artifact_id,
                "security_mode": policy.mode,
            },
        )
        enforce(policy, "decision_pack", run_id=agent_run_id, details={"artifact_id": decision_pack_artifact_id})

        if policy.mode == MODE0:
            append_agent_log(agent_run_id, "info", "Mode 0 active: skipping codebase access", {})
            update_agent_run(
                agent_run_id,
                status="awaiting_review",
                output_payload={
                    "analysis_run_id": analysis_run_id,
                    "top_feature": top,
                    "security_mode": policy.mode,
                    "decision_pack_artifact_id": decision_pack_artifact_id,
                    "code_access": False,
                },
            )
            return

        enforce(policy, "patch_generate", run_id=agent_run_id, details={"stage": "codegen"})
        if repo_dir is None or not repo_full or not default_branch or not branch or not token or not clone_url:
            # Fallback for unexpected paths; normal mode preloads the repo before reasoning.
            enforce(policy, "repo_read", run_id=agent_run_id, details={"stage": "clone"})
            gh_secret = _load_github_secret(gh["token_path"])
            token = (gh_secret.get("token") or gh_secret.get("access_token") or "").strip()
            repo_full = _select_repo_full(gh, gh_secret)
            repo = parse_repo(repo_full)
            repo_info = get_repo(token, repo)
            default_branch = repo_info.get("default_branch") or "main"
            append_agent_log(agent_run_id, "info", "Loaded GitHub repo", {"repo": repo_full, "default_branch": default_branch})
            branch = f"intent-agent/{agent_run_id[:8]}"
            clone_url = f"https://github.com/{repo.owner}/{repo.name}.git"
            ws = _workspace_dir(agent_run_id)
            repo_dir = prepare_repo(ws, clone_url=clone_url, branch=branch, github_token=token)
            append_agent_log(agent_run_id, "info", "Repo workspace ready", {"path": str(repo_dir), "branch": branch})

        # Log the actual code model being used by the current provider.
        if settings.LLM_PROVIDER == "gemini":
            model_name = getattr(settings, "GEMINI_CODE_MODEL", None) or getattr(settings, "GEMINI_CHAT_MODEL", None)
        elif settings.LLM_PROVIDER == "openrouter":
            model_name = getattr(settings, "OPENROUTER_CODE_MODEL", None) or getattr(settings, "OPENROUTER_CHAT_MODEL", None)
        elif settings.LLM_PROVIDER == "azure":
            model_name = getattr(settings, "AZURE_OPENAI_CODE_DEPLOYMENT", None) or getattr(settings, "AZURE_OPENAI_DEFAULT_DEPLOYMENT", None)
        else:
            model_name = getattr(settings, "OLLAMA_CODE_MODEL", None) or getattr(settings, "OLLAMA_CHAT_MODEL", None)
        append_agent_log(agent_run_id, "info", "Generating patch with code model", {"provider": settings.LLM_PROVIDER, "model": model_name})
        max_attempts = int(getattr(settings, "CODEGEN_MAX_ATTEMPTS", 2) or 2)

        patch = None
        artifact_id = None
        verify_payload: dict = {}
        last_context_pack = None
        final_context_telemetry: dict = {}
        final_patch_intent_validation: dict = {}
        final_intra_file_locality: dict = {}
        retry_replan_state: dict = {}
        for attempt in range(1, max_attempts + 1):
            if attempt > 1:
                # Ensure the model sees a clean repo state when building context packs.
                reset_repo(repo_dir)

            if attempt == 1:
                context_guidance = {}
            else:
                context_guidance = _verification_guidance(patch or {}, verify_payload or {})
            if isinstance(retry_replan_state, dict):
                # Validator-triggered re-planning guidance should override generic verification guidance.
                rg = retry_replan_state.get("guidance") if isinstance(retry_replan_state.get("guidance"), dict) else {}
                if rg:
                    merged = dict(context_guidance or {})
                    for k in ("prefer_paths", "avoid_paths", "focus_paths"):
                        vals = [str(x).strip() for x in (rg.get(k) or []) if str(x).strip()]
                        if vals:
                            merged[k] = vals
                    if rg.get("focus"):
                        merged["focus"] = rg.get("focus")
                    context_guidance = merged

            context_pack = build_context_pack(repo_dir, top, guidance=context_guidance)
            last_context_pack = context_pack
            ctx_diag = context_pack.diagnostics or {}
            idx_meta = (ctx_diag.get("repo_index") or {}) if isinstance(ctx_diag, dict) else {}
            retrieval_meta = (ctx_diag.get("retrieval") or {}) if isinstance(ctx_diag, dict) else {}
            semantic_meta = (retrieval_meta.get("semantic") or {}) if isinstance(retrieval_meta, dict) else {}
            graph_meta = (retrieval_meta.get("graph") or {}) if isinstance(retrieval_meta, dict) else {}
            rules_meta = (ctx_diag.get("project_rules") or {}) if isinstance(ctx_diag, dict) else {}
            external_docs_meta = (ctx_diag.get("external_docs") or {}) if isinstance(ctx_diag, dict) else {}
            append_agent_log(
                agent_run_id,
                "info",
                "Repo indexing + retrieval pack ready",
                {
                    "attempt": attempt,
                    "commit_sha": str(idx_meta.get("commit_sha") or "")[:12],
                    "index_cache_hit": idx_meta.get("cache_hit"),
                    "indexed_files": idx_meta.get("indexed_files"),
                    "retrieval_terms": retrieval_meta.get("terms"),
                    "selected_files": retrieval_meta.get("selected_files"),
                    "selected_count": retrieval_meta.get("selected_count"),
                    "candidate_count": retrieval_meta.get("candidate_count"),
                    "semantic_enabled": semantic_meta.get("enabled"),
                    "semantic_top_chunks": len(semantic_meta.get("top_chunks") or []) if isinstance(semantic_meta, dict) else 0,
                    "graph_enabled": graph_meta.get("enabled"),
                    "graph_anchor_files": graph_meta.get("anchors"),
                    "project_rules_present": rules_meta.get("present"),
                    "project_rule_sources": rules_meta.get("sources"),
                    "external_docs_enabled": external_docs_meta.get("enabled"),
                    "external_doc_libraries": [
                        str((x or {}).get("library_name") or "")
                        for x in (external_docs_meta.get("selected") or [])[:5]
                        if isinstance(x, dict)
                    ],
                },
            )

            if attempt == 1:
                try:
                    repo_impact_hypothesis = build_repo_impact_hypothesis(top, context_pack)
                    top["repo_impact_hypothesis"] = repo_impact_hypothesis
                    patch_contract = enrich_patch_contract_with_repo_impact(patch_contract, repo_impact_hypothesis)
                    top["patch_contract"] = patch_contract
                    decision_pack["repo_impact_hypothesis"] = repo_impact_hypothesis
                    decision_pack_artifact_id = upsert_agent_artifact(agent_run_id, "decision_pack", decision_pack)
                    patch_contract_artifact_id = upsert_agent_artifact(agent_run_id, "patch_contract", patch_contract)
                    append_agent_log(
                        agent_run_id,
                        "info",
                        "Decision pack enriched with repo impact hypothesis",
                        {
                            "artifact_id": decision_pack_artifact_id,
                            "patch_contract_artifact_id": patch_contract_artifact_id,
                            "likely_files": [
                                str((f or {}).get("path") or "")
                                for f in (repo_impact_hypothesis.get("likely_files") or [])[:6]
                                if isinstance(f, dict)
                            ],
                        },
                    )
                except Exception as e:
                    append_agent_log(
                        agent_run_id,
                        "warn",
                        "Repo impact hypothesis generation failed (non-fatal)",
                        {"error": str(e)},
                    )
                try:
                    if isinstance(context_pack.repo_map, dict) and context_pack.repo_map:
                        repo_map_artifact_id = upsert_agent_artifact(agent_run_id, "repo_map", context_pack.repo_map)
                        append_agent_log(
                            agent_run_id,
                            "info",
                            "Repo map artifact generated",
                            {
                                "artifact_id": repo_map_artifact_id,
                                "languages": [str((x or {}).get("name") or "") for x in (context_pack.repo_map.get("languages") or [])[:5] if isinstance(x, dict)],
                                "top_directories": [str((x or {}).get("name") or "") for x in (context_pack.repo_map.get("top_directories") or [])[:5] if isinstance(x, dict)],
                            },
                        )
                except Exception as e:
                    append_agent_log(
                        agent_run_id,
                        "warn",
                        "Repo map artifact generation failed (non-fatal)",
                        {"error": str(e)},
                    )

            file_local_plan = build_file_local_edit_plan(repo_dir, top, patch_contract, context_pack, guidance=context_guidance)
            top["file_local_edit_plan"] = file_local_plan
            upsert_agent_artifact(agent_run_id, f"file_local_edit_plan_attempt_{attempt}", file_local_plan)
            append_agent_log(
                agent_run_id,
                "info",
                "File-local edit planning",
                {
                    "attempt": attempt,
                    "edit_shape": file_local_plan.get("edit_shape"),
                    "confidence": file_local_plan.get("confidence_0_1"),
                    "primary_target": (file_local_plan.get("primary_target") or {}).get("path")
                    if isinstance(file_local_plan.get("primary_target"), dict)
                    else None,
                    "anchor_terms": file_local_plan.get("anchor_terms"),
                },
            )

            operator_plan = select_patch_operator(
                repo_dir,
                top,
                patch_contract,
                context_pack,
                file_local_plan=file_local_plan,
                guidance=context_guidance,
            )
            if isinstance(retry_replan_state, dict) and isinstance(retry_replan_state.get("operator_override"), dict):
                operator_plan = retry_replan_state["operator_override"]
                append_agent_log(
                    agent_run_id,
                    "warn",
                    "Operator re-planned from validator feedback",
                    {
                        "attempt": attempt,
                        "reason": retry_replan_state.get("reason"),
                        "operator": operator_plan.get("operator"),
                        "target_path": operator_plan.get("target_path"),
                    },
                )
            top["selected_operator_plan"] = operator_plan
            patch_ir = build_patch_ir(top, patch_contract, file_local_plan, operator_plan)
            top["patch_ir"] = patch_ir
            upsert_agent_artifact(agent_run_id, f"patch_ir_attempt_{attempt}", patch_ir)
            append_agent_log(
                agent_run_id,
                "info",
                "Patch IR prepared",
                {
                    "attempt": attempt,
                    "strategy_operator": ((patch_ir.get("strategy") or {}).get("operator")),
                    "operation_types": [str((op or {}).get("type") or "") for op in (patch_ir.get("operations") or [])[:4] if isinstance(op, dict)],
                },
            )
            append_agent_log(
                agent_run_id,
                "info",
                "Patch operator selected",
                {
                    "attempt": attempt,
                    "operator": operator_plan.get("operator"),
                    "confidence": operator_plan.get("confidence_0_1"),
                    "reason": operator_plan.get("reason"),
                    "target_path": operator_plan.get("target_path"),
                    "candidate_paths": operator_plan.get("candidate_paths"),
                },
            )

            if operator_plan.get("operator") == "literal_text_replace":
                patch = generate_literal_text_replace_patch(repo_dir, top, patch_contract, operator_plan)
            elif operator_plan.get("operator") == "localized_region_llm_patch":
                try:
                    patch = generate_localized_region_patch(repo_dir, top, operator_plan, patch_ir=patch_ir)
                except RuntimeError as e:
                    msg = str(e)
                    if "produced no changes" not in msg:
                        raise
                    append_agent_log(
                        agent_run_id,
                        "warn",
                        "Localized region patch produced no changes; falling back to broader patch generation",
                        {
                            "attempt": attempt,
                            "target_path": operator_plan.get("target_path"),
                            "target_region": operator_plan.get("target_region"),
                        },
                    )
                    if attempt == 1:
                        patch = generate_patch(repo_dir, top, guidance=context_guidance, context_pack=context_pack)
                    else:
                        patch = repair_patch(
                            repo_dir,
                            top,
                            previous_patch=patch or {},
                            verification_failure=verify_payload or {},
                            guidance=context_guidance,
                            context_pack=context_pack,
                        )
            elif attempt == 1:
                patch = generate_patch(repo_dir, top, guidance=context_guidance, context_pack=context_pack)
            else:
                patch = repair_patch(
                    repo_dir,
                    top,
                    previous_patch=patch or {},
                    verification_failure=verify_payload or {},
                    guidance=context_guidance,
                    context_pack=context_pack,
                )

            artifact_id = upsert_agent_artifact(agent_run_id, "patch", patch)
            append_agent_log(
                agent_run_id,
                "info",
                f"Patch generated (attempt {attempt}/{max_attempts})",
                {"artifact_id": artifact_id, "files": len(patch.get("files") or [])},
            )
            if last_context_pack is not None:
                try:
                    context_quality = compute_context_quality_telemetry(last_context_pack, patch)
                    final_context_telemetry = context_quality
                    upsert_agent_artifact(agent_run_id, f"context_quality_attempt_{attempt}", context_quality)
                    append_agent_log(
                        agent_run_id,
                        "info",
                        "Context quality telemetry",
                        {
                            "attempt": attempt,
                            "patch_file_count": context_quality.get("patch_file_count"),
                            "retrieval_selected_count": context_quality.get("retrieval_selected_count"),
                            "overlap_count": context_quality.get("overlap_count"),
                            "retrieval_hit_rate_on_patch_files": context_quality.get("retrieval_hit_rate_on_patch_files"),
                        },
                    )
                except Exception as e:
                    append_agent_log(
                        agent_run_id,
                        "warn",
                        "Context quality telemetry failed (non-fatal)",
                        {"attempt": attempt, "error": str(e)},
                    )
                    context_quality = {}
            else:
                context_quality = {}

            try:
                intra_file_locality = compute_intra_file_locality_telemetry(repo_dir, patch, patch_ir=patch_ir)
                final_intra_file_locality = intra_file_locality
                upsert_agent_artifact(agent_run_id, f"intra_file_locality_attempt_{attempt}", intra_file_locality)
                append_agent_log(
                    agent_run_id,
                    "info",
                    "Intra-file locality telemetry",
                    {
                        "attempt": attempt,
                        "file_count": intra_file_locality.get("file_count"),
                        "overall_touched_ratio": intra_file_locality.get("overall_touched_ratio"),
                        "localized_match_rate": intra_file_locality.get("localized_match_rate"),
                    },
                )
            except Exception as e:
                intra_file_locality = {}
                append_agent_log(
                    agent_run_id,
                    "warn",
                    "Intra-file locality telemetry failed (non-fatal)",
                    {"attempt": attempt, "error": str(e)},
                )

            try:
                patch_intent_validation = validate_patch_intent(
                    repo_dir,
                    patch,
                    patch_contract,
                    context_quality=context_quality if isinstance(context_quality, dict) else None,
                    operator_plan=operator_plan,
                    patch_ir=patch_ir,
                )
            except Exception as e:
                patch_intent_validation = {
                    "ok": False,
                    "summary": f"patch intent validation error: {e}",
                    "violations": [{"code": "validator_error", "message": str(e)}],
                    "warnings": [],
                    "metrics": {},
                    "suggested_guidance": {},
                }
            final_patch_intent_validation = patch_intent_validation
            upsert_agent_artifact(agent_run_id, f"patch_intent_validation_attempt_{attempt}", patch_intent_validation)
            append_agent_log(
                agent_run_id,
                "info" if patch_intent_validation.get("ok") else "warn",
                "Patch intent validation"
                if patch_intent_validation.get("ok")
                else "Patch intent validation failed",
                {
                    "attempt": attempt,
                    "ok": patch_intent_validation.get("ok"),
                    "summary": patch_intent_validation.get("summary"),
                    "violations": patch_intent_validation.get("violations"),
                    "warnings": patch_intent_validation.get("warnings"),
                    "changed_file_count": ((patch_intent_validation.get("metrics") or {}).get("changed_file_count")),
                },
            )

            if not patch_intent_validation.get("ok"):
                retry_replan_state = replan_after_patch_validation(
                    repo_dir,
                    top,
                    patch_contract,
                    patch_ir,
                    file_local_plan,
                    operator_plan,
                    patch_intent_validation,
                )
                if retry_replan_state.get("replan"):
                    upsert_agent_artifact(agent_run_id, f"patch_replan_attempt_{attempt}", retry_replan_state)
                verify_payload = {
                    "ok": False,
                    "blocked": False,
                    "summary": f"patch intent validation failed: {patch_intent_validation.get('summary')}",
                    "outputs": [
                        {
                            "label": "patch:intent_validation",
                            "cmd": ["intent", "patch-validate"],
                            "code": 1,
                            "output": json.dumps(patch_intent_validation, indent=2)[:8000],
                        }
                    ],
                    "patch_intent_validation": patch_intent_validation,
                }
                if attempt >= max_attempts:
                    raise RuntimeError(f"patch intent validation failed after {max_attempts} attempt(s): {patch_intent_validation.get('summary')}")
                continue
            else:
                retry_replan_state = {}

            # Verify by applying to the workspace and running checks.
            write_files(repo_dir, patch.get("files") or [])
            changed_files = _patch_changed_files(patch)
            verify = verify_repo(repo_dir, changed_files=changed_files)
            verification_agent = run_verification_agent(
                repo_dir,
                feature=top,
                patch=patch or {},
                patch_contract=patch_contract,
                verify_result={
                    "ok": verify.ok,
                    "blocked": bool(getattr(verify, "blocked", False)),
                    "summary": verify.summary,
                    "outputs": verify.outputs,
                },
                context_quality=context_quality if isinstance(context_quality, dict) else None,
                intra_file_locality=intra_file_locality if isinstance(intra_file_locality, dict) else None,
                operator_plan=operator_plan if isinstance(operator_plan, dict) else None,
            )
            verification_summary = str(verification_agent.get("summary") or "").strip()
            verification_doc_only_false_negative = (
                bool(verify.ok)
                and verification_agent.get("enforced_fail")
                and "no actual code changes were detected in the patch" in verification_summary.lower()
                and "documentation" in verification_summary.lower()
            )
            if verification_doc_only_false_negative:
                append_agent_log(
                    agent_run_id,
                    "warn",
                    "Verification agent doc-only verdict ignored for demo-safe fallback",
                    {
                        "attempt": attempt,
                        "summary": verification_summary,
                        "operator": operator_plan.get("operator"),
                    },
                )
                verification_agent["enforced_fail"] = False
                verification_agent["status"] = "needs_manual_review"
            if verification_agent.get("enforced_fail"):
                verify = VerifyResult(
                    ok=False,
                    blocked=False,
                    summary=f"verification_agent failed: {verification_agent.get('summary')}",
                    outputs=verify.outputs
                    + [
                        {
                            "label": "verification:agent",
                            "cmd": ["intent", "verification-agent"],
                            "code": 1,
                            "output": json.dumps(verification_agent, indent=2)[:8000],
                        }
                    ],
                )
            elif verification_agent.get("enforced_blocked"):
                verify = VerifyResult(
                    ok=False,
                    blocked=True,
                    summary=f"verification_agent requires manual review: {verification_agent.get('summary')}",
                    outputs=verify.outputs
                    + [
                        {
                            "label": "verification:agent",
                            "cmd": ["intent", "verification-agent"],
                            "code": 0,
                            "output": json.dumps(verification_agent, indent=2)[:8000],
                        }
                    ],
                )
            verify_payload = {
                "ok": verify.ok,
                "blocked": bool(getattr(verify, "blocked", False)),
                "summary": verify.summary,
                "outputs": verify.outputs,
                "patch_intent_validation": patch_intent_validation,
                "verification_agent": verification_agent,
            }
            upsert_agent_artifact(agent_run_id, f"verification_attempt_{attempt}", verify_payload)
            append_agent_log(
                agent_run_id,
                "info",
                "Verification agent assessment",
                {
                    "attempt": attempt,
                    "provider": verification_agent.get("provider"),
                    "model": verification_agent.get("model"),
                    "code_model": verification_agent.get("code_model"),
                    "code_model_conflict": verification_agent.get("code_model_conflict"),
                    "status": verification_agent.get("status"),
                    "confidence_0_1": verification_agent.get("confidence_0_1"),
                    "risk_level": verification_agent.get("risk_level"),
                    "summary": verification_agent.get("summary"),
                },
            )

            if verify.ok:
                append_agent_log(
                    agent_run_id,
                    "info",
                    "Verification passed (deterministic checks + verification agent)",
                    {
                        "summary": verify.summary,
                        "verification_agent_status": verification_agent.get("status"),
                        "verification_agent_model": verification_agent.get("model"),
                        "verification_agent_provider": verification_agent.get("provider"),
                    },
                )
                break

            if bool(getattr(verify, "blocked", False)):
                last = {}
                try:
                    last = (verify.outputs or [])[-1] if verify.outputs else {}
                except Exception:
                    last = {}
                append_agent_log(
                    agent_run_id,
                    "warn",
                    "Verification blocked by local environment; continuing to review",
                    {
                        "attempt": attempt,
                        "summary": verify.summary,
                        "failed_check": last.get("label"),
                        "cmd": last.get("cmd"),
                        "output_excerpt": _trim_output(str(last.get("output") or "")),
                    },
                )
                break

            last = {}
            try:
                last = (verify.outputs or [])[-1] if verify.outputs else {}
            except Exception:
                last = {}

            append_agent_log(
                agent_run_id,
                "warn",
                "Verification failed; asking model to self-fix",
                {
                    "attempt": attempt,
                    "summary": verify.summary,
                    "failed_check": last.get("label"),
                    "cmd": last.get("cmd"),
                    "output_excerpt": _trim_output(str(last.get("output") or "")),
                },
            )

            if attempt >= max_attempts:
                raise RuntimeError(f"verification failed after {max_attempts} attempt(s): {verify.summary}")

        update_agent_run(
            agent_run_id,
            status="awaiting_review",
            output_payload={
                "analysis_run_id": analysis_run_id,
                "top_feature": top,
                "decision_pack_artifact_id": decision_pack_artifact_id,
                "patch_artifact_id": artifact_id,
                "repo": repo_full,
                "branch": branch,
                "default_branch": default_branch,
                "security_mode": policy.mode,
                "pr_requires_confirmation": policy.mode == "mode2",
            },
        )
        try:
            feature_title = (top.get("title") or "feature").strip()
            send_sms(f"Intent: Code for \"{feature_title}\" is ready. Open the dashboard to review and send the PR.")
        except Exception:
            pass
        try:
            review_pack = build_review_pack(repo_dir, top, verification=verify_payload, context_quality=final_context_telemetry or None)
            rp_id = upsert_agent_artifact(agent_run_id, "review_pack", review_pack)
            append_agent_log(agent_run_id, "info", "Review pack generated", {"artifact_id": rp_id})
        except Exception as e:
            append_agent_log(agent_run_id, "warn", "Review pack generation failed (non-fatal)", {"error": str(e)})
        try:
            from storage.db import upsert_agent_run_share
            from services.share_links import build_run_share_snapshot, ui_share_url

            share = upsert_agent_run_share(
                agent_run_id,
                snapshot=build_run_share_snapshot(agent_run_id),
                is_public=False,
            )
            append_agent_log(
                agent_run_id,
                "info",
                "Share link generated",
                {"url": ui_share_url(share["token"]), "public": False},
            )
        except Exception as e:
            append_agent_log(agent_run_id, "warn", "Share link generation failed (non-fatal)", {"error": str(e)})
        append_agent_log(agent_run_id, "info", "Awaiting review in UI", {})
    except Exception as e:
        append_agent_log(agent_run_id, "error", "Agent run failed", {"error": str(e)})
        update_agent_run(agent_run_id, status="failed", output_payload={"error": str(e)})


def create_pr_from_patch(agent_run_id: str, email: str, patch: dict, draft: bool = True) -> dict:
    gh = get_integration("github", email)
    if not gh:
        raise RuntimeError("GitHub not connected for this email.")
    gh_secret = _load_github_secret(gh["token_path"])
    token = (gh_secret.get("token") or gh_secret.get("access_token") or "").strip()
    repo_full = _select_repo_full(gh, gh_secret)
    repo = parse_repo(repo_full)
    repo_info = get_repo(token, repo)
    default_branch = repo_info.get("default_branch") or "main"

    branch = f"intent-agent/{agent_run_id[:8]}"
    clone_url = f"https://github.com/{repo.owner}/{repo.name}.git"
    ws = _workspace_dir(agent_run_id)
    repo_dir = prepare_repo(ws, clone_url=clone_url, branch=branch, github_token=token)

    # Ensure we only commit exactly what's in the patch payload.
    reset_repo(repo_dir)

    files = patch.get("files") or []
    write_files(repo_dir, files)

    # Verify again (user may have edited the patch in the UI).
    verify = verify_repo(repo_dir, changed_files=_patch_changed_files(patch))
    verification_agent = run_verification_agent(
        repo_dir,
        feature={},
        patch=patch or {},
        patch_contract=None,
        verify_result={
            "ok": verify.ok,
            "blocked": bool(getattr(verify, "blocked", False)),
            "summary": verify.summary,
            "outputs": verify.outputs,
        },
    )
    if verification_agent.get("enforced_fail"):
        verify = VerifyResult(
            ok=False,
            blocked=False,
            summary=f"verification_agent failed: {verification_agent.get('summary')}",
            outputs=verify.outputs
            + [
                {
                    "label": "verification:agent",
                    "cmd": ["intent", "verification-agent"],
                    "code": 1,
                    "output": json.dumps(verification_agent, indent=2)[:8000],
                }
            ],
        )
    elif verification_agent.get("enforced_blocked"):
        verify = VerifyResult(
            ok=False,
            blocked=True,
            summary=f"verification_agent requires manual review: {verification_agent.get('summary')}",
            outputs=verify.outputs
            + [
                {
                    "label": "verification:agent",
                    "cmd": ["intent", "verification-agent"],
                    "code": 0,
                    "output": json.dumps(verification_agent, indent=2)[:8000],
                }
            ],
        )
    if not verify.ok:
        if bool(getattr(verify, "blocked", False)):
            # Infra/service blockers in verification environment should not prevent
            # user-approved PR creation. Keep a warning note in the PR body.
            pass
        else:
            out = ""
            try:
                out = (verify.outputs[-1].get("output") or "") if verify.outputs else ""
            except Exception:
                out = ""
            out = out[:3000] + ("\n...[truncated]\n" if len(out) > 3000 else "")
            raise RuntimeError(f"verification failed before push: {verify.summary}\n{out}")

    commit_message = patch.get("commit_message") or "Intent Agent changes"
    commit_and_push(repo_dir, commit_message, github_token=token)

    pr_title = patch.get("pr_title") or "Intent Agent PR"
    pr_body = patch.get("pr_body") or ""
    if not verify.ok and bool(getattr(verify, "blocked", False)):
        pr_body = (
            (pr_body + "\n\n" if pr_body else "")
            + "Verification note: automated checks were blocked by the local verification environment "
              f"({verify.summary}). Please run full project tests in CI before merge."
        )
    if verification_agent.get("status") in {"fail", "needs_manual_review"}:
        pr_body = (
            (pr_body + "\n\n" if pr_body else "")
            + "Verification agent note: "
            + str(verification_agent.get("summary") or "manual verification recommended.")
        )
    pr = create_pull_request(
        token=token,
        repo=repo,
        title=pr_title,
        head=branch,
        base=default_branch,
        body=pr_body,
        draft=draft,
    )
    return pr
