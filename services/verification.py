from __future__ import annotations

import json
import re
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

from config import settings


@dataclass
class VerifyCommand:
    label: str
    cmd: list[str]
    timeout_seconds: int = 300


@dataclass
class VerifyResult:
    ok: bool
    blocked: bool
    summary: str
    outputs: list[dict]


def _run(cmd: list[str], cwd: Path, timeout_seconds: int) -> tuple[int, str]:
    try:
        p = subprocess.run(
            cmd,
            cwd=str(cwd),
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            timeout=timeout_seconds,
        )
        return int(p.returncode), (p.stdout or "")
    except subprocess.TimeoutExpired as e:
        out = (e.stdout or "") if isinstance(e.stdout, str) else ""
        return 124, (out + "\n[timeout]\n")


def _extract_missing_modules(output: str) -> list[str]:
    # Example:
    # ModuleNotFoundError: No module named 'PyPDF2'
    found = re.findall(r"No module named ['\"]([^'\"]+)['\"]", output or "")
    out: list[str] = []
    seen: set[str] = set()
    for name in found:
        mod = str(name or "").strip()
        if not mod or mod in seen:
            continue
        seen.add(mod)
        out.append(mod)
    return out


def _run_install(cmd: list[str], cwd: Path, timeout_seconds: int = 900) -> dict:
    code, out = _run(cmd, cwd=cwd, timeout_seconds=timeout_seconds)
    out_trim = out if len(out) <= 16000 else (out[:16000] + "\n...[truncated]\n")
    return {"label": "python:deps-install", "cmd": cmd, "code": code, "output": out_trim}


def _attempt_python_dependency_repair(repo_dir: Path, pytest_output: str) -> tuple[bool, list[dict]]:
    """
    Best-effort repair for missing Python modules during pytest collection:
    1) install from requirements files if present
    2) install explicitly missing module names from traceback
    """
    outputs: list[dict] = []
    ran_any = False

    # Project dependency files first.
    for req_name in ("requirements.txt", "requirements-dev.txt"):
        req_path = repo_dir / req_name
        if req_path.exists():
            ran_any = True
            outputs.append(_run_install(["python3", "-m", "pip", "install", "-r", req_name], cwd=repo_dir))

    # Explicit missing modules from traceback.
    missing = _extract_missing_modules(pytest_output)
    for mod in missing[:5]:
        ran_any = True
        outputs.append(_run_install(["python3", "-m", "pip", "install", mod], cwd=repo_dir))

    if not ran_any:
        return False, outputs

    ok = all(int(o.get("code", 1)) == 0 for o in outputs)
    return ok, outputs


def _detect_environment_blocker(output: str) -> Optional[str]:
    """
    Detect failures caused by missing local infrastructure/services rather than code bugs.
    These should be surfaced as "blocked" so the agent doesn't endlessly self-fix code.
    """
    s = (output or "").lower()
    if not s:
        return None

    patterns: list[tuple[str, list[str]]] = [
        (
            "postgres_unreachable",
            [
                "psycopg2.operationalerror",
                "connection to server on socket",
                "is the server running locally",
            ],
        ),
        (
            "database_connection_refused",
            [
                "connection refused",
                "could not connect to server",
            ],
        ),
        (
            "redis_unreachable",
            [
                "redis.exceptions.connectionerror",
                "error 111 connecting to",
            ],
        ),
        (
            "dns_resolution_failure",
            [
                "temporary failure in name resolution",
                "name or service not known",
                "failed to lookup address information",
            ],
        ),
        (
            "docker_unavailable",
            [
                "cannot connect to the docker daemon",
                "is the docker daemon running",
                "docker: command not found",
            ],
        ),
    ]
    for reason, terms in patterns:
        if all(t in s for t in terms):
            return reason
    return None


def _has_tests(repo_dir: Path) -> bool:
    return (repo_dir / "tests").exists() or (repo_dir / "test").exists()


def detect_verify_commands(repo_dir: Path) -> list[VerifyCommand]:
    """
    Best-effort verification commands, intentionally conservative.
    We avoid installing deps automatically; we only run commands that are likely
    to work if deps are already present.
    """
    repo_dir = repo_dir.resolve()
    cmds: list[VerifyCommand] = []

    # Python: compile (fast), optionally pytest if enabled.
    # pytest is disabled by default because many repos require external infra
    # (e.g. Postgres/Redis) that is not available in the isolated workspace.
    py_files = list(repo_dir.rglob("*.py"))
    if py_files:
        cmds.append(VerifyCommand(label="python:compileall", cmd=["python3", "-m", "compileall", "-q", "."]))
        if (
            bool(getattr(settings, "VERIFICATION_RUN_PYTEST", False))
            and _has_tests(repo_dir)
            and shutil.which("pytest")
        ):
            cmds.append(VerifyCommand(label="python:pytest", cmd=["python3", "-m", "pytest", "-q"], timeout_seconds=600))

    pkg = repo_dir / "package.json"
    if pkg.exists():
        try:
            j = json.loads(pkg.read_text(encoding="utf-8"))
            scripts = (j.get("scripts") or {}) if isinstance(j, dict) else {}
        except Exception:
            scripts = {}

        # Only run node checks if deps appear installed.
        if (repo_dir / "node_modules").exists():
            if isinstance(scripts, dict) and "test" in scripts:
                cmds.append(VerifyCommand(label="node:test", cmd=["npm", "test", "--silent"], timeout_seconds=900))
            elif isinstance(scripts, dict) and "lint" in scripts:
                cmds.append(VerifyCommand(label="node:lint", cmd=["npm", "run", "lint", "--silent"], timeout_seconds=900))
            elif isinstance(scripts, dict) and "build" in scripts:
                cmds.append(VerifyCommand(label="node:build", cmd=["npm", "run", "build", "--silent"], timeout_seconds=1200))

    return cmds


def verify_repo(repo_dir: Path, commands: Optional[list[VerifyCommand]] = None) -> VerifyResult:
    repo_dir = repo_dir.resolve()
    commands = commands if commands is not None else detect_verify_commands(repo_dir)
    outputs: list[dict] = []

    if not commands:
        return VerifyResult(ok=True, blocked=False, summary="no verification commands detected (skipped)", outputs=outputs)

    for c in commands:
        code, out = _run(c.cmd, cwd=repo_dir, timeout_seconds=c.timeout_seconds)
        out_trim = out
        if len(out_trim) > 16000:
            out_trim = out_trim[:16000] + "\n...[truncated]\n"
        outputs.append({"label": c.label, "cmd": c.cmd, "code": code, "output": out_trim})
        if code != 0:
            blocked_reason = _detect_environment_blocker(out)
            if blocked_reason:
                return VerifyResult(
                    ok=False,
                    blocked=True,
                    summary=f"{c.label} blocked by environment ({blocked_reason})",
                    outputs=outputs,
                )
            if (
                c.label == "python:pytest"
                and bool(getattr(settings, "VERIFICATION_AUTO_INSTALL_PY_DEPS", True))
                and "No module named" in (out or "")
            ):
                repaired, repair_outputs = _attempt_python_dependency_repair(repo_dir, out)
                outputs.extend(repair_outputs)
                if repaired:
                    code2, out2 = _run(c.cmd, cwd=repo_dir, timeout_seconds=c.timeout_seconds)
                    out2_trim = out2
                    if len(out2_trim) > 16000:
                        out2_trim = out2_trim[:16000] + "\n...[truncated]\n"
                    outputs.append(
                        {
                            "label": f"{c.label}:retry",
                            "cmd": c.cmd,
                            "code": code2,
                            "output": out2_trim,
                        }
                    )
                    if code2 == 0:
                        continue
                    blocked_reason_2 = _detect_environment_blocker(out2)
                    if blocked_reason_2:
                        return VerifyResult(
                            ok=False,
                            blocked=True,
                            summary=f"{c.label} blocked by environment after retry ({blocked_reason_2})",
                            outputs=outputs,
                        )
                    return VerifyResult(ok=False, blocked=False, summary=f"{c.label} failed after retry (exit {code2})", outputs=outputs)
            return VerifyResult(ok=False, blocked=False, summary=f"{c.label} failed (exit {code})", outputs=outputs)

    return VerifyResult(ok=True, blocked=False, summary="all verification commands passed", outputs=outputs)
