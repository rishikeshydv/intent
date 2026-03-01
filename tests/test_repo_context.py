from __future__ import annotations

import subprocess
from pathlib import Path

from config import settings
from services import repo_context
from services.repo_context import build_context_pack, build_or_load_repo_index, compute_context_quality_telemetry


def _run(cmd: list[str], cwd: Path) -> None:
    subprocess.run(cmd, cwd=str(cwd), check=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE)


def _write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def _init_repo(repo_dir: Path) -> None:
    _run(["git", "init"], repo_dir)
    _run(["git", "config", "user.name", "Test"], repo_dir)
    _run(["git", "config", "user.email", "test@example.com"], repo_dir)


def _commit_all(repo_dir: Path, message: str) -> None:
    _run(["git", "add", "-A"], repo_dir)
    _run(["git", "commit", "-m", message], repo_dir)


def test_repo_index_cache_keyed_by_commit_sha(tmp_path, monkeypatch):
    repo_dir = tmp_path / "repo"
    repo_dir.mkdir()
    cache_dir = tmp_path / "cache"
    monkeypatch.setattr(settings, "REPO_INDEX_CACHE_DIR", str(cache_dir))
    monkeypatch.setattr(settings, "REPO_SEMANTIC_INDEX_ENABLED", False)

    _init_repo(repo_dir)
    _write(repo_dir / "README.md", "# Demo repo\n")
    _write(
        repo_dir / "src" / "auth.py",
        "def login_user(email, password):\n"
        "    return {'ok': True}\n",
    )
    _commit_all(repo_dir, "init")

    idx1 = build_or_load_repo_index(repo_dir)
    assert idx1.cache_hit is False
    sha1 = idx1.commit_sha
    assert len(idx1.files) >= 1

    idx2 = build_or_load_repo_index(repo_dir)
    assert idx2.cache_hit is True
    assert idx2.commit_sha == sha1

    _write(
        repo_dir / "src" / "auth.py",
        "def login_user(email, password):\n"
        "    return {'ok': True}\n\n"
        "def refresh_token(token):\n"
        "    return token\n",
    )
    _commit_all(repo_dir, "add refresh")

    idx3 = build_or_load_repo_index(repo_dir)
    assert idx3.cache_hit is False
    assert idx3.commit_sha != sha1


def test_retrieval_pack_selects_relevant_files(tmp_path, monkeypatch):
    repo_dir = tmp_path / "repo"
    repo_dir.mkdir()
    cache_dir = tmp_path / "cache"
    monkeypatch.setattr(settings, "REPO_INDEX_CACHE_DIR", str(cache_dir))
    monkeypatch.setattr(settings, "REPO_SEMANTIC_INDEX_ENABLED", False)

    _init_repo(repo_dir)
    _write(repo_dir / "README.md", "# Product\n")
    _write(
        repo_dir / "src" / "auth.py",
        "def login_user(email, password):\n"
        "    return True\n\n"
        "def refresh_token(token):\n"
        "    return token\n",
    )
    _write(
        repo_dir / "src" / "billing.py",
        "def charge_customer(amount_cents):\n"
        "    return {'charged': amount_cents}\n",
    )
    _commit_all(repo_dir, "init")

    pack = build_context_pack(
        repo_dir,
        {
            "title": "Add OAuth login refresh token support",
            "rationale": "Users need authentication flow improvements",
            "tasks": ["Update login flow", "handle refresh token storage"],
        },
    )

    picked_paths = [f.path for f in pack.files]
    assert "src/auth.py" in picked_paths
    assert pack.diagnostics["repo_index"]["commit_sha"]
    assert pack.diagnostics["retrieval"]["selected_count"] >= 1


def test_project_rules_and_repo_map_are_in_context_pack(tmp_path, monkeypatch):
    repo_dir = tmp_path / "repo"
    repo_dir.mkdir()
    cache_dir = tmp_path / "cache"
    monkeypatch.setattr(settings, "REPO_INDEX_CACHE_DIR", str(cache_dir))
    monkeypatch.setattr(settings, "REPO_SEMANTIC_INDEX_ENABLED", False)

    _init_repo(repo_dir)
    _write(repo_dir / ".intent" / "rules.md", "Always keep landing page copy changes scoped to copy only.")
    _write(repo_dir / "ui" / "app" / "page.tsx", "export default function Page(){return <div>Hero</div>}\n")
    _write(repo_dir / "README.md", "# Demo\n")
    _commit_all(repo_dir, "init")

    pack = build_context_pack(
        repo_dir,
        {"title": "Update hero wording", "rationale": "copy tweak", "tasks": ["Update hero text"]},
    )

    assert pack.project_rules.get("present") is True
    assert ".intent/rules.md" in (pack.project_rules.get("sources") or [])
    assert "copy changes scoped" in str(pack.project_rules.get("content") or "")
    assert isinstance(pack.repo_map, dict)
    assert pack.repo_map.get("languages")
    assert pack.diagnostics.get("repo_map")


def test_semantic_chunk_retrieval_can_select_file_without_lexical_match(tmp_path, monkeypatch):
    repo_dir = tmp_path / "repo"
    repo_dir.mkdir()
    cache_dir = tmp_path / "cache"
    monkeypatch.setattr(settings, "REPO_INDEX_CACHE_DIR", str(cache_dir))
    monkeypatch.setattr(settings, "REPO_SEMANTIC_INDEX_ENABLED", True)
    monkeypatch.setattr(settings, "REPO_SEMANTIC_MAX_CHUNKS", 50)

    def fake_embed_texts(texts):
        vecs = []
        for t in texts:
            s = str(t).lower()
            if "authentication" in s or "sign in" in s or "login" in s:
                vecs.append([1.0, 0.0, 0.0])
            elif "billing" in s or "charge" in s:
                vecs.append([0.0, 1.0, 0.0])
            else:
                vecs.append([0.0, 0.0, 1.0])
        return vecs

    monkeypatch.setattr(repo_context, "_embed_texts", fake_embed_texts)

    _init_repo(repo_dir)
    _write(repo_dir / "src" / "session.py", "def login_user(email, password):\n    return True\n")
    _write(repo_dir / "src" / "billing.py", "def charge_customer(amount):\n    return amount\n")
    _commit_all(repo_dir, "init")

    pack = build_context_pack(
        repo_dir,
        {
            "title": "Improve authentication flow",
            "rationale": "Users report sign in issues",
            "tasks": ["Harden sign in flow"],
        },
    )

    picked_paths = [f.path for f in pack.files]
    assert "src/session.py" in picked_paths
    semantic_diag = ((pack.diagnostics or {}).get("retrieval") or {}).get("semantic") or {}
    assert semantic_diag.get("enabled") is True
    top_chunks = semantic_diag.get("top_chunks") or []
    assert any(isinstance(c, dict) and c.get("file_path") == "src/session.py" for c in top_chunks)


def test_context_quality_telemetry_reports_overlap():
    pack = repo_context.RepoContextPack(
        terms=["hero", "copy"],
        files=[
            repo_context.ContextFile(path="ui/app/page.tsx", reason="path matches", content=""),
            repo_context.ContextFile(path="ui/components/topbar.tsx", reason="content terms", content=""),
        ],
        diagnostics={"retrieval": {"terms": ["hero", "copy"]}},
    )
    patch = {
        "files": [
            {"path": "ui/app/page.tsx", "action": "modify", "content": "x"},
            {"path": "ui/app/other.tsx", "action": "modify", "content": "y"},
        ]
    }

    tel = compute_context_quality_telemetry(pack, patch)

    assert tel["patch_file_count"] == 2
    assert tel["retrieval_selected_count"] == 2
    assert tel["overlap_count"] == 1
    assert "ui/app/page.tsx" in tel["overlap_files"]
    assert "ui/app/other.tsx" in tel["patch_files_not_in_retrieval"]
    assert isinstance(tel["retrieval_hit_rate_on_patch_files"], float)


def test_low_scope_literal_retrieval_prefers_ui_source_over_readme(tmp_path, monkeypatch):
    repo_dir = tmp_path / "repo"
    repo_dir.mkdir()
    cache_dir = tmp_path / "cache"
    monkeypatch.setattr(settings, "REPO_INDEX_CACHE_DIR", str(cache_dir))
    monkeypatch.setattr(settings, "REPO_SEMANTIC_INDEX_ENABLED", False)

    _init_repo(repo_dir)
    _write(repo_dir / "README.md", 'Designed with BSA Leaders\n')
    _write(repo_dir / "apps" / "web" / "app" / "page.tsx", 'export default function Page(){ return <h1>Designed with BSA leaders</h1> }\n')
    _write(repo_dir / "apps" / "web" / "app" / "auth" / "page.tsx", 'export default function Auth(){ return <div>Sign in</div> }\n')
    _commit_all(repo_dir, "init")

    feature = {
        "title": "Clarify Hero Section Text",
        "rationale": 'Replace "Designed with BSA Leaders" with "Built with BSA leaders at mid-market banks".',
        "tasks": ["Update hero text on the landing page."],
        "deliberation": {"scope": {"class": "copy"}},
        "task_topology": {
            "topology": "literal_text_change",
            "literal_replacements": [
                {"old": "Designed with BSA Leaders", "new": "Built with BSA leaders at mid-market banks"}
            ],
        },
    }
    pack = build_context_pack(repo_dir, feature)
    picked = [f.path for f in pack.files]
    assert "apps/web/app/page.tsx" in picked
    # For low-scope literal changes we should not pin README by default.
    retrieval_diag = ((pack.diagnostics or {}).get("retrieval") or {})
    assert ((retrieval_diag.get("policy") or {}).get("pin_entrypoints")) is False
    if "README.md" in picked and "apps/web/app/page.tsx" in picked:
        assert picked.index("apps/web/app/page.tsx") < picked.index("README.md")
