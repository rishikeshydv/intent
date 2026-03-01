from __future__ import annotations

import os
import subprocess
from pathlib import Path
from typing import Optional, Dict


def _ensure_askpass(workspace_dir: Path) -> Path:
    """
    Create a small askpass helper so git can authenticate over HTTPS without embedding
    secrets in the remote URL. The token is supplied via env var at runtime.
    """
    workspace_dir.mkdir(parents=True, exist_ok=True)
    p = workspace_dir / ".git_askpass.sh"
    if not p.exists():
        p.write_text(
            "#!/bin/sh\n"
            "case \"$1\" in\n"
            "  *Username*) echo \"x-access-token\" ;;\n"
            "  *Password*) echo \"$GITHUB_TOKEN\" ;;\n"
            "  *) echo \"\" ;;\n"
            "esac\n",
            encoding="utf-8",
        )
        os.chmod(p, 0o700)
    return p


def _git_env(token: str, workspace_dir: Path) -> Dict[str, str]:
    askpass = _ensure_askpass(workspace_dir)
    env = dict(os.environ)
    env["GITHUB_TOKEN"] = token
    env["GIT_ASKPASS"] = str(askpass)
    # Never block waiting for interactive prompts.
    env["GIT_TERMINAL_PROMPT"] = "0"
    return env


def _run(cmd: list[str], cwd: Path, env: Optional[Dict[str, str]] = None) -> str:
    """
    Run a command and return its combined stdout/stderr.
    We capture output so failures are debuggable from agent logs.
    """
    try:
        p = subprocess.run(
            cmd,
            cwd=str(cwd.resolve()),
            env=env,
            check=True,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
        )
        return p.stdout or ""
    except subprocess.CalledProcessError as e:
        out = ""
        try:
            out = (e.stdout or "").strip()
        except Exception:
            out = ""
        # Avoid printing secrets that may appear in URLs.
        safe_cmd = " ".join(_redact_arg(a) for a in cmd)
        raise RuntimeError(f"command failed: {safe_cmd}\n{out}") from e
    except FileNotFoundError as e:
        raise RuntimeError(f"command failed (not found): {cmd[0]}") from e


def _redact_arg(arg: str) -> str:
    # Redact https://user:pass@host/... style URLs.
    if arg.startswith("https://") and "@" in arg and "://" in arg:
        # Keep scheme + host but remove credentials.
        try:
            scheme, rest = arg.split("://", 1)
            creds_host, path = rest.split("@", 1)
            return f"{scheme}://***@{path}"
        except Exception:
            return "https://***"
    return arg


def prepare_repo(
    workspace_dir: Path,
    clone_url: str,
    branch: str,
    github_token: Optional[str] = None,
) -> Path:
    """
    Clones into workspace_dir/repo (or reuses if exists), creates/checkout branch.
    """
    workspace_dir = workspace_dir.resolve()
    workspace_dir.mkdir(parents=True, exist_ok=True)
    repo_dir = (workspace_dir / "repo").resolve()

    env = _git_env(github_token, workspace_dir) if github_token else None
    if not repo_dir.exists():
        # Clone to a path under workspace_dir (absolute) to avoid cwd-relative nesting bugs.
        # Disable credential helpers so we don't accidentally use cached credentials
        # from the developer machine when a PAT was provided.
        _run(["git", "-c", "credential.helper=", "clone", clone_url, str(repo_dir)], cwd=workspace_dir, env=env)
    if not repo_dir.exists():
        raise RuntimeError("git clone did not create the repo directory. Is the repo private, missing, or is the URL invalid?")
    # Ensure origin URL is set (for authenticated push flows).
    _run(["git", "remote", "set-url", "origin", clone_url], cwd=repo_dir)
    _run(["git", "-c", "credential.helper=", "fetch", "origin"], cwd=repo_dir, env=env)
    _run(["git", "checkout", "-B", branch], cwd=repo_dir)
    return repo_dir


def reset_repo(repo_dir: Path) -> None:
    """
    Reset the working tree to a clean state.
    This operates only on the agent's ephemeral workspace clone.
    """
    repo_dir = repo_dir.resolve()
    _run(["git", "reset", "--hard"], cwd=repo_dir)
    _run(["git", "clean", "-fd"], cwd=repo_dir)


def write_files(repo_dir: Path, files: list[dict]) -> None:
    for f in files:
        path = (f.get("path") or "").lstrip("/").strip()
        if not path or ".." in Path(path).parts:
            raise ValueError(f"invalid path: {path}")
        action = (f.get("action") or "modify").strip()
        content = f.get("content")
        if content is None:
            raise ValueError(f"missing content for {path}")
        out_path = repo_dir / path
        out_path.parent.mkdir(parents=True, exist_ok=True)
        if action not in {"add", "modify"}:
            raise ValueError(f"unsupported action: {action}")
        out_path.write_text(str(content), encoding="utf-8")


def commit_and_push(repo_dir: Path, message: str, github_token: Optional[str] = None) -> None:
    # Ensure commits don't fail due to missing local git identity.
    try:
        _run(["git", "config", "user.name", "Intent Agent"], cwd=repo_dir)
        _run(["git", "config", "user.email", "intent-agent@localhost"], cwd=repo_dir)
    except Exception:
        pass

    _run(["git", "add", "-A"], cwd=repo_dir)
    # Allow empty commit? no.
    _run(["git", "commit", "-m", message], cwd=repo_dir)
    env = _git_env(github_token, repo_dir.parent.resolve()) if github_token else None
    _run(["git", "-c", "credential.helper=", "push", "-u", "origin", "HEAD"], cwd=repo_dir, env=env)
