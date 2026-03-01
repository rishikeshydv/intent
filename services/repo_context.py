from __future__ import annotations

import ast
import hashlib
import json
import math
import os
import re
import subprocess
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

from config import settings


INDEX_VERSION = 3

_STOPWORDS = {
    "the",
    "and",
    "or",
    "to",
    "for",
    "of",
    "in",
    "on",
    "a",
    "an",
    "is",
    "are",
    "be",
    "with",
    "as",
    "by",
    "at",
    "from",
    "it",
    "this",
    "that",
    "into",
    "add",
    "update",
    "fix",
    "support",
    "use",
    "used",
    "using",
    "file",
    "files",
    "code",
    "data",
    "test",
    "tests",
}

_PATH_TAGS = {
    "auth": "auth",
    "login": "auth",
    "oauth": "auth",
    "gmail": "email",
    "outlook": "email",
    "email": "email",
    "github": "github",
    "repo": "repo",
    "db": "database",
    "sql": "database",
    "model": "models",
    "schema": "schema",
    "api": "api",
    "route": "api",
    "endpoint": "api",
    "ui": "ui",
    "page": "ui",
    "component": "ui",
    "test": "tests",
    "spec": "tests",
    "config": "config",
    "settings": "config",
    "docker": "ops",
    "deploy": "ops",
    "railway": "ops",
    "script": "scripts",
}


@dataclass
class IndexedSymbol:
    name: str
    kind: str
    line_start: int
    line_end: int


@dataclass
class IndexedFile:
    path: str
    language: str
    size_bytes: int
    line_count: int
    summary: str
    tags: list[str] = field(default_factory=list)
    imports: list[str] = field(default_factory=list)
    symbols: list[IndexedSymbol] = field(default_factory=list)
    likely_used_by: list[str] = field(default_factory=list)
    top_terms: list[str] = field(default_factory=list)


@dataclass
class IndexedChunk:
    id: str
    file_path: str
    label: str
    line_start: int
    line_end: int
    text_preview: str
    top_terms: list[str] = field(default_factory=list)
    embedding: list[float] = field(default_factory=list)


@dataclass
class RepoIndex:
    version: int
    repo_fingerprint: str
    commit_sha: str
    built_at: str
    cache_hit: bool
    files: list[IndexedFile]
    chunks: list[IndexedChunk] = field(default_factory=list)
    repo_map: dict[str, Any] = field(default_factory=dict)


@dataclass
class ContextFile:
    path: str
    reason: str
    content: str
    summary: str = ""
    tags: list[str] = field(default_factory=list)
    imports: list[str] = field(default_factory=list)
    symbols: list[str] = field(default_factory=list)
    likely_used_by: list[str] = field(default_factory=list)


@dataclass
class RepoContextPack:
    terms: list[str]
    files: list[ContextFile]
    project_rules: dict[str, Any] = field(default_factory=dict)
    repo_map: dict[str, Any] = field(default_factory=dict)
    diagnostics: dict[str, Any] = field(default_factory=dict)


def _run_text(cmd: list[str], cwd: Path, timeout: int = 20) -> str:
    out = subprocess.check_output(cmd, cwd=str(cwd), stderr=subprocess.STDOUT, timeout=timeout)
    return out.decode("utf-8", errors="replace")


def _git_ls_files(repo_dir: Path) -> list[str]:
    try:
        txt = _run_text(["git", "ls-files"], cwd=repo_dir, timeout=30)
    except Exception:
        return []
    return [line.strip() for line in txt.splitlines() if line.strip()]


def _git_commit_sha(repo_dir: Path) -> str:
    try:
        return _run_text(["git", "rev-parse", "HEAD"], cwd=repo_dir, timeout=10).strip()
    except Exception:
        # Fall back to a synthetic id based on tracked file names. This keeps behavior
        # deterministic even for non-git local folders.
        tracked = "\n".join(_git_ls_files(repo_dir))
        return hashlib.sha1(tracked.encode("utf-8")).hexdigest()


def _git_remote_fingerprint(repo_dir: Path) -> str:
    try:
        remote = _run_text(["git", "remote", "get-url", "origin"], cwd=repo_dir, timeout=10).strip()
    except Exception:
        remote = str(repo_dir.resolve())
    # Normalize common https auth variants.
    remote = re.sub(r"https://[^@/]+@", "https://", remote)
    remote = remote.rstrip("/")
    return remote


def _cache_root() -> Path:
    base = getattr(settings, "REPO_INDEX_CACHE_DIR", None) or "storage/repo_indexes"
    return Path(base).resolve()


def _cache_path(repo_fingerprint: str, commit_sha: str) -> Path:
    repo_hash = hashlib.sha1(repo_fingerprint.encode("utf-8")).hexdigest()[:16]
    return _cache_root() / repo_hash / f"{commit_sha}.json"


def _read_text(path: Path, max_chars: Optional[int] = None) -> str:
    try:
        txt = path.read_text(encoding="utf-8", errors="replace")
    except Exception:
        return ""
    if max_chars is not None and len(txt) > max_chars:
        return txt[:max_chars] + "\n...[truncated]\n"
    return txt


def _embed_texts(texts: list[str]) -> list[list[float]]:
    # Local import to avoid heavy dependency/cycle cost at module import time.
    from services.llm import embed

    return embed(texts)


def _tokenize(text: str) -> list[str]:
    words = re.findall(r"[A-Za-z_][A-Za-z0-9_\-]{2,}", text or "")
    out: list[str] = []
    for w in words:
        lw = w.lower().replace("-", "_")
        if lw in _STOPWORDS or len(lw) < 3:
            continue
        out.append(lw)
    return out


def _project_rule_candidates() -> list[str]:
    raw = getattr(settings, "REPO_PROJECT_RULE_FILES", "") or ""
    return [x.strip() for x in raw.split(",") if x.strip()]


def load_project_rules(repo_dir: Path) -> dict[str, Any]:
    repo_dir = repo_dir.resolve()
    max_chars = int(getattr(settings, "REPO_PROJECT_RULES_MAX_CHARS", 8000) or 8000)
    chunks: list[str] = []
    sources: list[str] = []
    for rel in _project_rule_candidates():
        p = (repo_dir / rel).resolve()
        try:
            p.relative_to(repo_dir)
        except Exception:
            continue
        if not p.exists() or not p.is_file():
            continue
        txt = _read_text(p, max_chars=max_chars)
        if not txt.strip():
            continue
        sources.append(rel)
        chunks.append(f"### {rel}\n{txt.strip()}")
        if sum(len(c) for c in chunks) >= max_chars:
            break
    content = "\n\n".join(chunks)
    if len(content) > max_chars:
        content = content[:max_chars] + "\n...[rules truncated]\n"
    return {
        "sources": sources,
        "content": content,
        "present": bool(sources and content.strip()),
    }


def _unique_keep_order(items: list[str], limit: Optional[int] = None) -> list[str]:
    out: list[str] = []
    seen = set()
    for item in items:
        if not item or item in seen:
            continue
        seen.add(item)
        out.append(item)
        if limit and len(out) >= limit:
            break
    return out


def _is_probably_binary(path: Path) -> bool:
    try:
        b = path.read_bytes()[:2048]
    except Exception:
        return True
    return b"\x00" in b


def _allowed_file(path: str) -> bool:
    p = path.lower()
    if any(
        p.endswith(ext)
        for ext in (
            ".png",
            ".jpg",
            ".jpeg",
            ".gif",
            ".pdf",
            ".zip",
            ".tar",
            ".gz",
            ".ico",
            ".lock",
            ".min.js",
            ".min.css",
            ".svg",
            ".mp4",
            ".mov",
            ".mp3",
        )
    ):
        return False
    if p.startswith("node_modules/") or p.startswith(".git/"):
        return False
    return True


def _detect_language(rel_path: str) -> str:
    p = rel_path.lower()
    if p.endswith(".py"):
        return "python"
    if p.endswith((".ts", ".tsx")):
        return "typescript"
    if p.endswith((".js", ".jsx", ".mjs", ".cjs")):
        return "javascript"
    if p.endswith(".json"):
        return "json"
    if p.endswith((".yml", ".yaml")):
        return "yaml"
    if p.endswith(".toml"):
        return "toml"
    if p.endswith(".md"):
        return "markdown"
    if p.endswith(".sql"):
        return "sql"
    if p.endswith(".go"):
        return "go"
    if p.endswith(".rs"):
        return "rust"
    if p.endswith(".java"):
        return "java"
    if p.endswith(".sh"):
        return "shell"
    return "text"


def _extract_imports(language: str, text: str) -> list[str]:
    imports: list[str] = []
    if language == "python":
        for line in (text or "").splitlines()[:400]:
            m = re.match(r"\s*from\s+([A-Za-z0-9_\.]+)\s+import\s+", line)
            if m:
                imports.append(m.group(1))
                continue
            m = re.match(r"\s*import\s+(.+)$", line)
            if m:
                raw = m.group(1).split("#", 1)[0]
                for part in raw.split(","):
                    tok = part.strip().split(" as ")[0].strip()
                    if tok:
                        imports.append(tok)
    elif language in {"javascript", "typescript"}:
        for line in (text or "").splitlines()[:500]:
            m = re.search(r"from\s+['\"]([^'\"]+)['\"]", line)
            if m:
                imports.append(m.group(1))
            m = re.search(r"require\(\s*['\"]([^'\"]+)['\"]\s*\)", line)
            if m:
                imports.append(m.group(1))
    return _unique_keep_order(imports, limit=20)


def _extract_python_symbols(text: str) -> list[IndexedSymbol]:
    try:
        tree = ast.parse(text or "")
    except Exception:
        return []
    out: list[IndexedSymbol] = []
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            out.append(
                IndexedSymbol(
                    name=node.name,
                    kind="function",
                    line_start=int(getattr(node, "lineno", 1)),
                    line_end=int(getattr(node, "end_lineno", getattr(node, "lineno", 1))),
                )
            )
        elif isinstance(node, ast.ClassDef):
            out.append(
                IndexedSymbol(
                    name=node.name,
                    kind="class",
                    line_start=int(getattr(node, "lineno", 1)),
                    line_end=int(getattr(node, "end_lineno", getattr(node, "lineno", 1))),
                )
            )
            for child in node.body:
                if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    out.append(
                        IndexedSymbol(
                            name=f"{node.name}.{child.name}",
                            kind="method",
                            line_start=int(getattr(child, "lineno", 1)),
                            line_end=int(getattr(child, "end_lineno", getattr(child, "lineno", 1))),
                        )
                    )
    return out[:80]


def _extract_js_symbols(text: str) -> list[IndexedSymbol]:
    out: list[IndexedSymbol] = []
    lines = (text or "").splitlines()
    patterns = [
        (re.compile(r"^\s*export\s+class\s+([A-Za-z_][A-Za-z0-9_]*)"), "class"),
        (re.compile(r"^\s*class\s+([A-Za-z_][A-Za-z0-9_]*)"), "class"),
        (re.compile(r"^\s*export\s+function\s+([A-Za-z_][A-Za-z0-9_]*)"), "function"),
        (re.compile(r"^\s*function\s+([A-Za-z_][A-Za-z0-9_]*)"), "function"),
        (re.compile(r"^\s*(?:export\s+)?const\s+([A-Za-z_][A-Za-z0-9_]*)\s*=\s*(?:async\s*)?\("), "function"),
        (re.compile(r"^\s*(?:export\s+)?const\s+([A-Za-z_][A-Za-z0-9_]*)\s*=\s*(?:async\s*)?[^=]+=>"), "function"),
    ]
    for idx, line in enumerate(lines[:1200], start=1):
        for rx, kind in patterns:
            m = rx.search(line)
            if m:
                out.append(IndexedSymbol(name=m.group(1), kind=kind, line_start=idx, line_end=idx))
                break
        if len(out) >= 80:
            break
    return out


def _extract_symbols(language: str, text: str) -> list[IndexedSymbol]:
    if language == "python":
        return _extract_python_symbols(text)
    if language in {"javascript", "typescript"}:
        return _extract_js_symbols(text)
    return []


def _path_tags(rel_path: str, language: str) -> list[str]:
    tags = [language]
    lower = rel_path.lower()
    parts = re.split(r"[/._\-]+", lower)
    for part in parts:
        tag = _PATH_TAGS.get(part)
        if tag:
            tags.append(tag)
    if "/tests/" in f"/{lower}/" or lower.startswith("tests/") or lower.endswith("_test.py") or lower.endswith(".spec.ts"):
        tags.append("tests")
    if lower.endswith((".md", ".mdx")):
        tags.append("docs")
    if lower in {"readme.md", "package.json", "requirements.txt", "pyproject.toml"}:
        tags.append("entrypoint")
    return _unique_keep_order(tags, limit=12)


def _short_summary(rel_path: str, language: str, symbols: list[IndexedSymbol], imports: list[str], text: str) -> str:
    name = Path(rel_path).name
    parts = [f"{name} ({language})"]
    if symbols:
        preview = ", ".join(s.name for s in symbols[:4])
        if len(symbols) > 4:
            preview += f", +{len(symbols) - 4} more"
        parts.append(f"defines {preview}")
    if imports:
        preview = ", ".join(imports[:3])
        if len(imports) > 3:
            preview += f", +{len(imports) - 3} more"
        parts.append(f"imports {preview}")
    # Pull first comment/docstring-ish line as extra clue.
    for line in (text or "").splitlines()[:30]:
        stripped = line.strip().strip("#/ *")
        if not stripped:
            continue
        if stripped.startswith(("import ", "from ", "const ", "function ", "class ")):
            continue
        if len(stripped) > 8:
            parts.append(stripped[:120])
            break
    return ". ".join(parts)[:320]


def _top_terms_for_file(rel_path: str, text: str, symbols: list[IndexedSymbol], imports: list[str], summary: str) -> list[str]:
    seed = " ".join(
        [rel_path, summary]
        + [s.name.replace(".", " ") for s in symbols]
        + imports
        + [" ".join((text or "").splitlines()[:120])]
    )
    counts = Counter(_tokenize(seed))
    return [w for w, _ in counts.most_common(80)]


def _index_file(repo_dir: Path, rel_path: str) -> Optional[IndexedFile]:
    abs_path = repo_dir / rel_path
    if not abs_path.exists() or abs_path.is_dir():
        return None
    if _is_probably_binary(abs_path):
        return None
    text = _read_text(abs_path)
    if not text:
        # Keep empty files out; they add no retrieval value.
        return None
    language = _detect_language(rel_path)
    imports = _extract_imports(language, text)
    symbols = _extract_symbols(language, text)
    summary = _short_summary(rel_path, language, symbols, imports, text)
    top_terms = _top_terms_for_file(rel_path, text, symbols, imports, summary)
    try:
        stat = abs_path.stat()
        size_bytes = int(stat.st_size)
    except Exception:
        size_bytes = len(text.encode("utf-8", errors="ignore"))
    line_count = len(text.splitlines()) or 1
    return IndexedFile(
        path=rel_path,
        language=language,
        size_bytes=size_bytes,
        line_count=line_count,
        summary=summary,
        tags=_path_tags(rel_path, language),
        imports=imports,
        symbols=symbols,
        top_terms=top_terms,
    )


def _to_jsonable_index(idx: RepoIndex) -> dict[str, Any]:
    return {
        "version": idx.version,
        "repo_fingerprint": idx.repo_fingerprint,
        "commit_sha": idx.commit_sha,
        "built_at": idx.built_at,
        "repo_map": idx.repo_map or {},
        "files": [
            {
                "path": f.path,
                "language": f.language,
                "size_bytes": f.size_bytes,
                "line_count": f.line_count,
                "summary": f.summary,
                "tags": f.tags,
                "imports": f.imports,
                "likely_used_by": f.likely_used_by,
                "top_terms": f.top_terms,
                "symbols": [
                    {
                        "name": s.name,
                        "kind": s.kind,
                        "line_start": s.line_start,
                        "line_end": s.line_end,
                    }
                    for s in f.symbols
                ],
            }
            for f in idx.files
        ],
        "chunks": [
            {
                "id": c.id,
                "file_path": c.file_path,
                "label": c.label,
                "line_start": c.line_start,
                "line_end": c.line_end,
                "text_preview": c.text_preview,
                "top_terms": c.top_terms,
                "embedding": c.embedding,
            }
            for c in idx.chunks
        ],
    }


def _from_jsonable_index(obj: dict[str, Any]) -> Optional[RepoIndex]:
    try:
        version = int(obj.get("version"))
    except Exception:
        return None
    if version != INDEX_VERSION:
        return None
    try:
        files_in = obj.get("files") or []
        chunks_in = obj.get("chunks") or []
        files: list[IndexedFile] = []
        chunks: list[IndexedChunk] = []
        for f in files_in:
            if not isinstance(f, dict):
                continue
            syms: list[IndexedSymbol] = []
            for s in (f.get("symbols") or []):
                if not isinstance(s, dict):
                    continue
                name = str(s.get("name") or "").strip()
                if not name:
                    continue
                syms.append(
                    IndexedSymbol(
                        name=name,
                        kind=str(s.get("kind") or "symbol"),
                        line_start=int(s.get("line_start") or 1),
                        line_end=int(s.get("line_end") or s.get("line_start") or 1),
                    )
                )
            files.append(
                IndexedFile(
                    path=str(f.get("path") or ""),
                    language=str(f.get("language") or "text"),
                    size_bytes=int(f.get("size_bytes") or 0),
                    line_count=int(f.get("line_count") or 1),
                    summary=str(f.get("summary") or ""),
                    tags=[str(x) for x in (f.get("tags") or [])][:20],
                    imports=[str(x) for x in (f.get("imports") or [])][:40],
                    symbols=syms[:120],
                    likely_used_by=[str(x) for x in (f.get("likely_used_by") or [])][:20],
                    top_terms=[str(x) for x in (f.get("top_terms") or [])][:120],
                )
            )
        for c in chunks_in:
            if not isinstance(c, dict):
                continue
            cid = str(c.get("id") or "").strip()
            file_path = str(c.get("file_path") or "").strip()
            if not cid or not file_path:
                continue
            emb_raw = c.get("embedding") or []
            emb = [float(x) for x in emb_raw[:4096] if isinstance(x, (int, float))]
            chunks.append(
                IndexedChunk(
                    id=cid,
                    file_path=file_path,
                    label=str(c.get("label") or "chunk"),
                    line_start=int(c.get("line_start") or 1),
                    line_end=int(c.get("line_end") or c.get("line_start") or 1),
                    text_preview=str(c.get("text_preview") or ""),
                    top_terms=[str(x) for x in (c.get("top_terms") or [])][:80],
                    embedding=emb,
                )
            )
        return RepoIndex(
            version=version,
            repo_fingerprint=str(obj.get("repo_fingerprint") or ""),
            commit_sha=str(obj.get("commit_sha") or ""),
            built_at=str(obj.get("built_at") or ""),
            cache_hit=True,
            files=[f for f in files if f.path],
            chunks=chunks,
            repo_map=obj.get("repo_map") if isinstance(obj.get("repo_map"), dict) else {},
        )
    except Exception:
        return None


def _load_cached_index(repo_dir: Path) -> tuple[Optional[RepoIndex], str, str, Path]:
    repo_fingerprint = _git_remote_fingerprint(repo_dir)
    commit_sha = _git_commit_sha(repo_dir)
    cache_file = _cache_path(repo_fingerprint, commit_sha)
    if not cache_file.exists():
        return None, repo_fingerprint, commit_sha, cache_file
    try:
        obj = json.loads(cache_file.read_text(encoding="utf-8"))
    except Exception:
        return None, repo_fingerprint, commit_sha, cache_file
    idx = _from_jsonable_index(obj)
    if not idx:
        return None, repo_fingerprint, commit_sha, cache_file
    if idx.commit_sha != commit_sha or idx.repo_fingerprint != repo_fingerprint:
        return None, repo_fingerprint, commit_sha, cache_file
    idx.cache_hit = True
    return idx, repo_fingerprint, commit_sha, cache_file


def _save_cached_index(idx: RepoIndex, cache_file: Path) -> None:
    cache_file.parent.mkdir(parents=True, exist_ok=True)
    tmp = cache_file.with_suffix(cache_file.suffix + ".tmp")
    tmp.write_text(json.dumps(_to_jsonable_index(idx), ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, cache_file)


def _build_cross_refs(files: list[IndexedFile]) -> None:
    token_to_files: dict[str, set[str]] = defaultdict(set)
    for f in files:
        source_terms = []
        source_terms.extend(_tokenize(f.path))
        source_terms.extend(_tokenize(f.summary))
        source_terms.extend(f.tags)
        source_terms.extend(_tokenize(" ".join(f.imports)))
        source_terms.extend(_tokenize(" ".join(s.name for s in f.symbols)))
        source_terms.extend(f.top_terms[:60])
        for term in set(source_terms):
            token_to_files[term].add(f.path)

    for f in files:
        refs: Counter[str] = Counter()
        for sym in f.symbols:
            base = sym.name.split(".")[-1].lower()
            if len(base) < 3:
                continue
            for other in token_to_files.get(base, set()):
                if other != f.path:
                    refs[other] += 1
        f.likely_used_by = [p for p, _ in refs.most_common(6)]


def _build_repo_map(indexed_files: list[IndexedFile]) -> dict[str, Any]:
    lang_counts: Counter[str] = Counter()
    dir_counts: Counter[str] = Counter()
    tags: Counter[str] = Counter()
    for f in indexed_files:
        lang_counts[f.language] += 1
        top_dir = f.path.split("/", 1)[0] if "/" in f.path else "."
        dir_counts[top_dir] += 1
        for t in f.tags:
            tags[t] += 1

    entrypoints = []
    for f in indexed_files:
        if "entrypoint" in f.tags:
            entrypoints.append({"path": f.path, "summary": f.summary})
    entrypoints = entrypoints[:8]

    central_files = sorted(
        indexed_files,
        key=lambda f: (len(f.likely_used_by), len(f.symbols), f.line_count),
        reverse=True,
    )[:10]

    modules = []
    for dirname, _count in dir_counts.most_common(8):
        sample = [f for f in indexed_files if (f.path.split("/", 1)[0] if "/" in f.path else ".") == dirname][:3]
        modules.append(
            {
                "name": dirname,
                "file_count": int(dir_counts.get(dirname, 0)),
                "sample_files": [{"path": f.path, "summary": f.summary} for f in sample],
            }
        )

    return {
        "languages": [{"name": k, "count": int(v)} for k, v in lang_counts.most_common(8)],
        "top_directories": [{"name": k, "count": int(v)} for k, v in dir_counts.most_common(10)],
        "tags": [{"name": k, "count": int(v)} for k, v in tags.most_common(12)],
        "entrypoints": entrypoints,
        "central_files": [{"path": f.path, "summary": f.summary} for f in central_files],
        "modules": modules,
    }


def _clip_chunk_text(text: str, max_chars: int) -> str:
    if len(text) <= max_chars:
        return text
    return text[:max_chars] + "\n...[truncated]\n"


def _chunk_preview(rel_path: str, label: str, start: int, end: int, text: str) -> str:
    header = f"{rel_path} ({label}) lines {start}-{end}\n"
    return _clip_chunk_text(header + text.strip(), max_chars=300)


def _chunk_text_for_embedding(rel_path: str, summary: str, label: str, text: str) -> str:
    payload = f"FILE: {rel_path}\nSUMMARY: {summary}\nCHUNK: {label}\n{text.strip()}"
    return _clip_chunk_text(payload, max_chars=int(getattr(settings, "REPO_SEMANTIC_MAX_CHARS_PER_CHUNK", 1200) or 1200))


def _build_semantic_chunks(repo_dir: Path, files: list[IndexedFile]) -> list[IndexedChunk]:
    if not bool(getattr(settings, "REPO_SEMANTIC_INDEX_ENABLED", True)):
        return []
    max_chunks = max(0, int(getattr(settings, "REPO_SEMANTIC_MAX_CHUNKS", 300) or 300))
    if max_chunks <= 0:
        return []

    chunk_rows: list[tuple[str, str, int, int, str, str, str]] = []
    # tuple: (chunk_id, file_path, start, end, label, preview, embed_text)
    for f in files:
        if len(chunk_rows) >= max_chunks:
            break
        if f.language not in {"python", "typescript", "javascript", "go", "rust", "java"} and "ui" not in [t.lower() for t in f.tags]:
            # Still allow docs/entrypoints later as fallback via lexical retrieval.
            continue
        text = _read_text(repo_dir / f.path)
        if not text:
            continue
        lines = text.splitlines()
        if not lines:
            continue
        per_file_added = 0
        max_per_file = 3
        for sym in f.symbols[:12]:
            if len(chunk_rows) >= max_chunks or per_file_added >= max_per_file:
                break
            start = max(1, sym.line_start - 2)
            end = min(len(lines), max(sym.line_end, sym.line_start) + 4)
            snippet = "\n".join(lines[start - 1 : end])
            if not snippet.strip():
                continue
            chunk_id = f"{f.path}:{start}-{end}:{sym.name}"
            label = f"symbol:{sym.name}"
            preview = _chunk_preview(f.path, label, start, end, snippet)
            embed_text = _chunk_text_for_embedding(f.path, f.summary, label, snippet)
            chunk_rows.append((chunk_id, f.path, start, end, label, preview, embed_text))
            per_file_added += 1
        if len(chunk_rows) >= max_chunks or per_file_added >= max_per_file:
            continue
        # Fallback file-head chunk for files without useful symbols or extra capacity.
        start = 1
        end = min(len(lines), 60)
        snippet = "\n".join(lines[start - 1 : end])
        if snippet.strip():
            chunk_id = f"{f.path}:{start}-{end}:head"
            label = "file-head"
            preview = _chunk_preview(f.path, label, start, end, snippet)
            embed_text = _chunk_text_for_embedding(f.path, f.summary, label, snippet)
            chunk_rows.append((chunk_id, f.path, start, end, label, preview, embed_text))

    if not chunk_rows:
        return []

    embeddings: list[list[float]] = []
    try:
        # Batch embedding calls to avoid oversized requests.
        batch_size = 32
        for i in range(0, len(chunk_rows), batch_size):
            batch = [r[6] for r in chunk_rows[i : i + batch_size]]
            embeddings.extend(_embed_texts(batch))
    except Exception:
        embeddings = []

    chunks: list[IndexedChunk] = []
    for idx, row in enumerate(chunk_rows):
        chunk_id, file_path, start, end, label, preview, _embed_text = row
        vec = embeddings[idx] if idx < len(embeddings) and isinstance(embeddings[idx], list) else []
        chunk_terms = _unique_keep_order(_tokenize(" ".join([file_path, label, preview])), limit=40)
        chunks.append(
            IndexedChunk(
                id=chunk_id,
                file_path=file_path,
                label=label,
                line_start=int(start),
                line_end=int(end),
                text_preview=preview,
                top_terms=chunk_terms,
                embedding=[float(x) for x in vec if isinstance(x, (int, float))],
            )
        )
    return chunks


def _cosine_similarity(a: list[float], b: list[float]) -> float:
    if not a or not b:
        return 0.0
    n = min(len(a), len(b))
    if n <= 0:
        return 0.0
    dot = 0.0
    na = 0.0
    nb = 0.0
    for i in range(n):
        ai = float(a[i])
        bi = float(b[i])
        dot += ai * bi
        na += ai * ai
        nb += bi * bi
    if na <= 0.0 or nb <= 0.0:
        return 0.0
    return dot / (math.sqrt(na) * math.sqrt(nb))


def build_or_load_repo_index(repo_dir: Path, force_rebuild: bool = False) -> RepoIndex:
    repo_dir = repo_dir.resolve()
    if not force_rebuild:
        idx, repo_fingerprint, commit_sha, cache_file = _load_cached_index(repo_dir)
        if idx:
            return idx
    else:
        repo_fingerprint = _git_remote_fingerprint(repo_dir)
        commit_sha = _git_commit_sha(repo_dir)
        cache_file = _cache_path(repo_fingerprint, commit_sha)

    tracked = [p for p in _git_ls_files(repo_dir) if _allowed_file(p)]
    indexed_files: list[IndexedFile] = []
    for rel_path in tracked:
        try:
            f = _index_file(repo_dir, rel_path)
        except Exception:
            f = None
        if f:
            indexed_files.append(f)
    _build_cross_refs(indexed_files)
    repo_map = _build_repo_map(indexed_files)
    chunks = _build_semantic_chunks(repo_dir, indexed_files)

    idx = RepoIndex(
        version=INDEX_VERSION,
        repo_fingerprint=repo_fingerprint,
        commit_sha=commit_sha,
        built_at=datetime.now(timezone.utc).isoformat(),
        cache_hit=False,
        files=indexed_files,
        chunks=chunks,
        repo_map=repo_map,
    )
    try:
        _save_cached_index(idx, cache_file)
    except Exception:
        # Non-fatal. Retrieval still works from in-memory index.
        pass
    return idx


def build_repo_reasoning_context(repo_dir: Path) -> dict[str, Any]:
    """
    Build a compact, high-level repo grounding payload for the reasoning engine.
    This intentionally excludes file snippets and focuses on architecture signals:
    repo map, top modules, entrypoints, and project rules.
    """
    repo_dir = repo_dir.resolve()
    idx = build_or_load_repo_index(repo_dir)
    rules = load_project_rules(repo_dir)
    repo_map = idx.repo_map if isinstance(idx.repo_map, dict) else {}

    def _rows(rows: Any, *, key_name: str = "name", limit: int = 8) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        if not isinstance(rows, list):
            return out
        for row in rows[:limit]:
            if not isinstance(row, dict):
                continue
            item: dict[str, Any] = {}
            if key_name in row:
                item[key_name] = row.get(key_name)
            for k in ("count", "path", "summary", "file_count"):
                if k in row:
                    item[k] = row.get(k)
            if "sample_files" in row and isinstance(row.get("sample_files"), list):
                item["sample_files"] = [
                    {
                        "path": (sf or {}).get("path"),
                        "summary": (sf or {}).get("summary"),
                    }
                    for sf in row.get("sample_files")[:3]
                    if isinstance(sf, dict)
                ]
            out.append(item)
        return out

    rules_content = str(rules.get("content") or "") if isinstance(rules, dict) else ""
    if len(rules_content) > 5000:
        rules_content = rules_content[:5000] + "\n...[truncated]\n"

    return {
        "version": 1,
        "repo_index": {
            "commit_sha": idx.commit_sha,
            "cache_hit": bool(idx.cache_hit),
            "indexed_files": len(idx.files),
            "repo_fingerprint": idx.repo_fingerprint,
        },
        "repo_map": {
            "languages": _rows(repo_map.get("languages"), key_name="name", limit=8),
            "top_directories": _rows(repo_map.get("top_directories"), key_name="name", limit=10),
            "entrypoints": _rows(repo_map.get("entrypoints"), key_name="path", limit=8),
            "central_files": _rows(repo_map.get("central_files"), key_name="path", limit=10),
            "modules": _rows(repo_map.get("modules"), key_name="name", limit=8),
        },
        "project_rules": {
            "present": bool((rules or {}).get("present")),
            "sources": list(((rules or {}).get("sources") or [])[:10]),
            "content": rules_content,
        },
    }


def _query_terms(feature: dict, guidance: Optional[dict], max_terms: int) -> list[str]:
    title = str(feature.get("title") or "")
    rationale = str(feature.get("rationale") or "")
    tasks = feature.get("tasks") or []
    if not isinstance(tasks, list):
        tasks = []
    deliberation = feature.get("deliberation") if isinstance(feature.get("deliberation"), dict) else {}
    repo_impact = feature.get("repo_impact_hypothesis") if isinstance(feature.get("repo_impact_hypothesis"), dict) else {}
    extra: list[str] = []
    if deliberation:
        extra.append(str(deliberation.get("problem_statement") or ""))
        extra.append(str(deliberation.get("smallest_safe_change") or ""))
        areas = deliberation.get("codebase_areas")
        if isinstance(areas, list):
            extra.extend(str(x) for x in areas[:8])
        avoid = deliberation.get("avoid_changes")
        if isinstance(avoid, list):
            extra.extend(str(x) for x in avoid[:4])
    if repo_impact:
        areas = repo_impact.get("areas")
        if isinstance(areas, list):
            extra.extend(str(x) for x in areas[:8])
        likely_files = repo_impact.get("likely_files")
        if isinstance(likely_files, list):
            for f in likely_files[:8]:
                if isinstance(f, dict):
                    extra.append(str(f.get("path") or ""))
                    extra.append(str(f.get("why") or ""))
    if isinstance(guidance, dict):
        for key in ("focus", "hint", "error", "failure_summary"):
            val = guidance.get(key)
            if isinstance(val, str):
                extra.append(val)
        for key in ("focus_paths", "focus_files", "symbols"):
            val = guidance.get(key)
            if isinstance(val, list):
                extra.extend(str(x) for x in val[:12])
    toks = _tokenize(" ".join([title, rationale, " ".join(str(t) for t in tasks[:16]), " ".join(extra)]))
    return _unique_keep_order(toks, limit=max_terms)


def _feature_task_topology(feature: dict) -> dict[str, Any]:
    if isinstance(feature.get("task_topology"), dict):
        return feature.get("task_topology") or {}
    patch_contract = feature.get("patch_contract")
    if isinstance(patch_contract, dict) and isinstance(patch_contract.get("task_topology"), dict):
        return patch_contract.get("task_topology") or {}
    return {}


def _feature_scope_class(feature: dict) -> str:
    deliberation = feature.get("deliberation") if isinstance(feature.get("deliberation"), dict) else {}
    scope = (deliberation.get("scope") or {}) if isinstance(deliberation.get("scope"), dict) else {}
    return str(scope.get("class") or "").strip().lower()


def _retrieval_path_kind(path: str) -> str:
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
    return _retrieval_path_kind(p) == "source" and any(seg in p for seg in ("/app/", "/pages/", "/components/", "/ui/", "/web/"))


def _normalize_text_for_match(s: str) -> str:
    s = str(s or "").lower()
    s = re.sub(r"\s+", " ", s)
    s = re.sub(r"[^a-z0-9 ]+", "", s)
    return s.strip()


def _literal_replacements_from_feature(feature: dict) -> list[dict[str, str]]:
    topo = _feature_task_topology(feature)
    rows = topo.get("literal_replacements") if isinstance(topo.get("literal_replacements"), list) else []
    out: list[dict[str, str]] = []
    for row in rows[:6]:
        if not isinstance(row, dict):
            continue
        old = str(row.get("old") or "").strip()
        new = str(row.get("new") or "").strip()
        if old and new and old != new:
            out.append({"old": old, "new": new})
    return out


def _literal_file_scores(repo_dir: Path, idx: RepoIndex, feature: dict) -> tuple[dict[str, float], dict[str, list[str]], dict[str, Any]]:
    topo = _feature_task_topology(feature)
    topo_name = str(topo.get("topology") or "").strip().lower()
    if topo_name not in {"literal_text_change", "content_messaging_change"}:
        return {}, {}, {"enabled": False, "reason": "not_literal_or_content_change"}
    replacements = _literal_replacements_from_feature(feature)
    if not replacements:
        return {}, {}, {"enabled": False, "reason": "no_literal_replacements"}

    file_scores: dict[str, float] = {}
    file_reasons: dict[str, list[str]] = {}
    matched: list[dict[str, Any]] = []
    for f in idx.files:
        kind = _retrieval_path_kind(f.path)
        if kind not in {"source", "docs", "other"}:
            continue
        if f.size_bytes > 300_000:
            continue
        txt = _read_text(repo_dir / f.path, max_chars=300_000)
        if not txt:
            continue
        txt_lower = txt.lower()
        txt_norm = _normalize_text_for_match(txt)
        best = 0.0
        reasons: list[str] = []
        for repl in replacements:
            old = str(repl.get("old") or "")
            if not old:
                continue
            if old in txt:
                best = max(best, 1.0)
                reasons.append("literal exact match")
            elif old.lower() in txt_lower:
                best = max(best, 0.92)
                reasons.append("literal case-insensitive match")
            else:
                old_norm = _normalize_text_for_match(old)
                if old_norm and old_norm in txt_norm:
                    best = max(best, 0.78)
                    reasons.append("literal normalized phrase match")
        if best <= 0:
            continue
        if _looks_ui_source_path(f.path):
            best += 0.12
            reasons.append("ui source path")
        if kind == "docs":
            best -= 0.12
            reasons.append("doc path penalty")
        best = max(0.0, min(1.25, best))
        file_scores[f.path] = best
        file_reasons[f.path] = _unique_keep_order(reasons, limit=3)
        matched.append({"path": f.path, "score": round(float(best), 4), "reasons": file_reasons[f.path]})

    matched.sort(key=lambda x: x["score"], reverse=True)
    return file_scores, file_reasons, {"enabled": True, "matches": matched[:20]}


def _score_file(
    entry: IndexedFile,
    terms: list[str],
    focus_paths: set[str],
    prefer_paths: set[str],
    avoid_paths: set[str],
    *,
    policy: Optional[dict[str, Any]] = None,
    literal_scores: Optional[dict[str, float]] = None,
    literal_reasons: Optional[dict[str, list[str]]] = None,
) -> tuple[float, list[str]]:
    score = 0.0
    reasons: list[str] = []
    policy = policy or {}
    literal_scores = literal_scores or {}
    literal_reasons = literal_reasons or {}
    path_l = entry.path.lower()
    path_terms = set(_tokenize(entry.path))
    tags_set = set(t.lower() for t in entry.tags)
    symbol_terms = set(_tokenize(" ".join(s.name for s in entry.symbols)))
    import_terms = set(_tokenize(" ".join(entry.imports)))
    top_terms = set(entry.top_terms[:80])

    if entry.path in focus_paths:
        score += 40.0
        reasons.append("previous patch file")
    if entry.path in prefer_paths:
        score += 24.0
        reasons.append("telemetry preferred path")
    if entry.path in avoid_paths:
        score -= 12.0
        reasons.append("telemetry de-prioritized path")

    if bool(policy.get("pin_entrypoints", True)) and entry.path in {"README.md", "readme.md", "package.json", "pyproject.toml", "requirements.txt"}:
        score += 8.0
        reasons.append("repo entrypoint")

    overlap_path = [t for t in terms if t in path_terms or t in path_l]
    if overlap_path:
        score += 6.0 * min(len(overlap_path), 4)
        reasons.append("path matches")

    overlap_symbols = [t for t in terms if t in symbol_terms]
    if overlap_symbols:
        score += 8.0 * min(len(overlap_symbols), 4)
        reasons.append("symbol matches")

    overlap_tags = [t for t in terms if t in tags_set]
    if overlap_tags:
        score += 5.0 * min(len(overlap_tags), 3)
        reasons.append("tag matches")

    overlap_imports = [t for t in terms if t in import_terms]
    if overlap_imports:
        score += 4.0 * min(len(overlap_imports), 4)
        reasons.append("dependency/import matches")

    overlap_content = [t for t in terms if t in top_terms]
    if overlap_content:
        score += 3.0 * min(len(overlap_content), 6)
        reasons.append("content terms")

    literal_score = float(literal_scores.get(entry.path, 0.0) or 0.0)
    if literal_score > 0:
        score += literal_score * 60.0
        reasons.extend(literal_reasons.get(entry.path, [])[:2])

    # Small preference for source files over docs/config when implementing code.
    if entry.language in {"python", "typescript", "javascript", "go", "rust", "java"}:
        score += 2.0
    if "tests" in tags_set:
        score += 1.0
    if bool(policy.get("deprioritize_docs_for_low_scope")) and _retrieval_path_kind(entry.path) in {"docs", "config", "ops"}:
        score -= 10.0
        reasons.append("low-scope doc/config penalty")
    if bool(policy.get("prefer_ui_source")) and _looks_ui_source_path(entry.path):
        score += 8.0
        reasons.append("ui source preference")

    return score, _unique_keep_order(reasons, limit=4)


def _semantic_query_file_scores(idx: RepoIndex, feature: dict, terms: list[str]) -> tuple[dict[str, float], dict[str, list[str]], dict[str, Any]]:
    chunks = [c for c in (idx.chunks or []) if c.embedding]
    if not chunks or not bool(getattr(settings, "REPO_SEMANTIC_INDEX_ENABLED", True)):
        return {}, {}, {"enabled": False, "reason": "no_chunk_embeddings"}

    # Build a semantic query from the same features used for lexical retrieval plus deliberation hints.
    delib = feature.get("deliberation") if isinstance(feature.get("deliberation"), dict) else {}
    query_parts = [
        str(feature.get("title") or ""),
        str(feature.get("rationale") or ""),
        " ".join(str(t) for t in (feature.get("tasks") or [])[:12]),
        " ".join(terms[:20]),
        str(delib.get("problem_statement") or ""),
        str(delib.get("smallest_safe_change") or ""),
    ]
    query_text = "\n".join(p for p in query_parts if p)
    if not query_text.strip():
        return {}, {}, {"enabled": False, "reason": "empty_query"}

    try:
        q_vecs = _embed_texts([query_text])
        q_vec = q_vecs[0] if q_vecs else []
    except Exception as e:
        return {}, {}, {"enabled": False, "reason": f"embed_failed:{e}"}
    if not q_vec:
        return {}, {}, {"enabled": False, "reason": "empty_query_embedding"}

    top_k = max(4, int(getattr(settings, "REPO_SEMANTIC_QUERY_TOP_K", 24) or 24))
    scored = []
    for c in chunks:
        sim = _cosine_similarity(q_vec, c.embedding)
        if sim <= 0:
            continue
        scored.append((sim, c))
    scored.sort(key=lambda x: x[0], reverse=True)
    top_scored = scored[:top_k]

    file_boosts: dict[str, float] = {}
    file_reasons: dict[str, list[str]] = {}
    top_chunks_payload: list[dict[str, Any]] = []
    for sim, c in top_scored:
        file_boosts[c.file_path] = max(file_boosts.get(c.file_path, 0.0), float(sim))
        file_reasons.setdefault(c.file_path, []).append(f"semantic chunk {c.label} ({sim:.2f})")
        top_chunks_payload.append(
            {
                "file_path": c.file_path,
                "label": c.label,
                "line_start": c.line_start,
                "line_end": c.line_end,
                "score": round(float(sim), 4),
                "preview": c.text_preview[:240],
            }
        )

    return file_boosts, file_reasons, {
        "enabled": True,
        "query_terms": terms[:20],
        "query_text_preview": query_text[:300],
        "chunk_count": len(chunks),
        "top_chunks": top_chunks_payload[:12],
    }


def _extract_snippets_for_file(
    repo_dir: Path,
    entry: IndexedFile,
    terms: list[str],
    per_file_max_chars: int,
    max_windows: int = 3,
    context_lines: int = 6,
) -> str:
    text = _read_text(repo_dir / entry.path)
    if not text:
        return ""
    lines = text.splitlines()
    if not lines:
        return ""

    # First try function/class snippets for symbol hits.
    windows: list[tuple[int, int, str]] = []
    term_set = set(terms)
    for sym in entry.symbols[:20]:
        sym_tokens = set(_tokenize(sym.name))
        if term_set and not (term_set & sym_tokens):
            continue
        start = max(1, sym.line_start - 2)
        end = min(len(lines), max(sym.line_end, sym.line_start) + 6)
        windows.append((start, end, f"symbol:{sym.name}"))
        if len(windows) >= max_windows:
            break

    # Then grep-like line matches.
    if len(windows) < max_windows and terms:
        rx = re.compile("|".join(re.escape(t) for t in terms[:20]), re.IGNORECASE)
        for i, line in enumerate(lines, start=1):
            if not rx.search(line):
                continue
            start = max(1, i - context_lines)
            end = min(len(lines), i + context_lines)
            windows.append((start, end, "term-match"))
            if len(windows) >= max_windows:
                break

    # Fallback: file head.
    if not windows:
        windows.append((1, min(len(lines), 40), "file-head"))

    parts: list[str] = []
    total = 0
    seen_ranges: list[tuple[int, int]] = []
    for start, end, why in windows:
        # Skip heavily overlapping ranges.
        overlap = False
        for a, b in seen_ranges:
            if not (end < a or start > b):
                overlap = True
                break
        if overlap:
            continue
        seen_ranges.append((start, end))
        snippet_lines = lines[start - 1 : end]
        block = [f"### snippet ({why}) lines {start}-{end}"]
        for j, ln in enumerate(snippet_lines, start=start):
            block.append(f"{j:>4}: {ln}")
        chunk = "\n".join(block) + "\n"
        if total + len(chunk) > per_file_max_chars:
            remaining = max(0, per_file_max_chars - total)
            if remaining < 400:
                break
            chunk = chunk[:remaining] + "\n...[snippet truncated]\n"
            parts.append(chunk)
            total += len(chunk)
            break
        parts.append(chunk)
        total += len(chunk)
        if len(parts) >= max_windows:
            break
    return "\n".join(parts)


def build_context_pack(
    repo_dir: Path,
    feature: dict,
    *,
    max_files: int = 16,
    per_file_max_chars: int = 4500,
    max_terms: int = 20,
    guidance: Optional[dict] = None,
) -> RepoContextPack:
    """
    Build a retrieval pack using a cached repo index keyed by repo fingerprint + commit SHA.
    The index stores file/function summaries + tags + imports + heuristic usage edges.
    """
    repo_dir = repo_dir.resolve()
    idx = build_or_load_repo_index(repo_dir)
    project_rules = load_project_rules(repo_dir)
    repo_map = idx.repo_map or {}
    terms = _query_terms(feature, guidance, max_terms=max_terms)
    topo = _feature_task_topology(feature)
    topo_name = str(topo.get("topology") or "").strip().lower()
    scope_class = _feature_scope_class(feature)
    retrieval_policy: dict[str, Any] = {
        "pin_entrypoints": True,
        "deprioritize_docs_for_low_scope": False,
        "prefer_ui_source": False,
    }
    if topo_name in {"literal_text_change", "content_messaging_change"} or scope_class in {"copy", "small_ui"}:
        retrieval_policy["pin_entrypoints"] = False
        retrieval_policy["deprioritize_docs_for_low_scope"] = True
        title_rationale = f"{feature.get('title') or ''} {feature.get('rationale') or ''}".lower()
        if any(k in title_rationale for k in ("hero", "landing", "page", "headline", "copy", "text", "button")):
            retrieval_policy["prefer_ui_source"] = True

    focus_paths = set()
    prefer_paths = set()
    avoid_paths = set()
    if isinstance(guidance, dict):
        for key in ("focus_paths", "focus_files"):
            val = guidance.get(key)
            if isinstance(val, list):
                for x in val[:30]:
                    p = str(x or "").strip().lstrip("./")
                    if p:
                        focus_paths.add(p)
        for key in ("prefer_paths",):
            val = guidance.get(key)
            if isinstance(val, list):
                for x in val[:30]:
                    p = str(x or "").strip().lstrip("./")
                    if p:
                        prefer_paths.add(p)
        for key in ("avoid_paths",):
            val = guidance.get(key)
            if isinstance(val, list):
                for x in val[:30]:
                    p = str(x or "").strip().lstrip("./")
                    if p:
                        avoid_paths.add(p)

    semantic_boosts, semantic_reasons, semantic_diag = _semantic_query_file_scores(idx, feature, terms)
    literal_boosts, literal_reasons, literal_diag = _literal_file_scores(repo_dir, idx, feature)

    scored: list[tuple[float, IndexedFile, list[str]]] = []
    for f in idx.files:
        score, reasons = _score_file(
            f,
            terms,
            focus_paths,
            prefer_paths,
            avoid_paths,
            policy=retrieval_policy,
            literal_scores=literal_boosts,
            literal_reasons=literal_reasons,
        )
        sem = float(semantic_boosts.get(f.path, 0.0) or 0.0)
        if sem > 0.0:
            # Convert cosine-like score to a moderate additive boost.
            score += max(0.0, min(1.0, sem)) * 18.0
            reasons.extend(semantic_reasons.get(f.path, [])[:2])
        if score <= 0 and not (f.path in {"README.md", "readme.md", "package.json", "pyproject.toml", "requirements.txt"}):
            continue
        scored.append((score, f, reasons))
    scored.sort(key=lambda t: (t[0], -len(t[1].path)), reverse=True)

    picked: list[ContextFile] = []
    picked_paths: set[str] = set()

    # Guarantee a small set of pinned files if present, except for low-scope requests where this pollutes edit-target ranking.
    if bool(retrieval_policy.get("pin_entrypoints", True)):
        for pinned in ("README.md", "readme.md", "package.json", "pyproject.toml", "requirements.txt"):
            if len(picked) >= max_files:
                break
            for _, f, _reasons in scored:
                if f.path == pinned and f.path not in picked_paths:
                    picked.append(
                        ContextFile(
                            path=f.path,
                            reason="repo entrypoint",
                            content=_extract_snippets_for_file(repo_dir, f, terms, per_file_max_chars),
                            summary=f.summary,
                            tags=f.tags,
                            imports=f.imports[:8],
                            symbols=[s.name for s in f.symbols[:8]],
                            likely_used_by=f.likely_used_by[:4],
                        )
                    )
                    picked_paths.add(f.path)
                    break

    for score, f, reasons in scored:
        if len(picked) >= max_files:
            break
        if f.path in picked_paths:
            continue
        picked.append(
            ContextFile(
                path=f.path,
                reason=", ".join(reasons) if reasons else f"score={score:.1f}",
                content=_extract_snippets_for_file(repo_dir, f, terms, per_file_max_chars),
                summary=f.summary,
                tags=f.tags,
                imports=f.imports[:8],
                symbols=[s.name for s in f.symbols[:10]],
                likely_used_by=f.likely_used_by[:6],
            )
        )
        picked_paths.add(f.path)

    # Fallback if the query is too vague.
    if len(picked) < min(6, max_files):
        for f in idx.files:
            if len(picked) >= min(6, max_files):
                break
            if f.path in picked_paths:
                continue
            if f.language not in {"python", "typescript", "javascript", "go", "rust", "java"}:
                continue
            picked.append(
                ContextFile(
                    path=f.path,
                    reason="fallback source sample",
                    content=_extract_snippets_for_file(repo_dir, f, terms, per_file_max_chars),
                    summary=f.summary,
                    tags=f.tags,
                    imports=f.imports[:8],
                    symbols=[s.name for s in f.symbols[:8]],
                    likely_used_by=f.likely_used_by[:4],
                )
            )
            picked_paths.add(f.path)

    diagnostics = {
        "repo_index": {
            "version": idx.version,
            "commit_sha": idx.commit_sha,
            "repo_fingerprint": idx.repo_fingerprint,
            "cache_hit": idx.cache_hit,
            "indexed_files": len(idx.files),
            "built_at": idx.built_at,
        },
        "retrieval": {
            "terms": terms,
            "focus_paths": sorted(focus_paths)[:20],
            "prefer_paths": sorted(prefer_paths)[:20],
            "avoid_paths": sorted(avoid_paths)[:20],
            "selected_files": [f.path for f in picked],
            "selected_count": len(picked),
            "candidate_count": len(scored),
            "semantic": semantic_diag,
            "literal": literal_diag,
            "policy": retrieval_policy,
            "project_rules_present": bool(project_rules.get("present")),
        },
        "repo_map": {
            "languages": (repo_map.get("languages") or [])[:8] if isinstance(repo_map, dict) else [],
            "top_directories": (repo_map.get("top_directories") or [])[:8] if isinstance(repo_map, dict) else [],
            "entrypoints": (repo_map.get("entrypoints") or [])[:8] if isinstance(repo_map, dict) else [],
        },
        "project_rules": {"sources": (project_rules.get("sources") or [])[:10], "present": bool(project_rules.get("present"))},
    }
    return RepoContextPack(
        terms=terms,
        files=picked[:max_files],
        project_rules=project_rules,
        repo_map=repo_map,
        diagnostics=diagnostics,
    )


def render_context_pack(pack: RepoContextPack, max_total_chars: int = 50000) -> str:
    """
    Render a retrieval pack into a prompt section with summaries/tags/dependency notes and snippets.
    """
    parts: list[str] = []
    total = 0
    diag = pack.diagnostics or {}
    idx_meta = (diag.get("repo_index") or {}) if isinstance(diag, dict) else {}
    if idx_meta:
        parts.append(
            "Repo retrieval pack "
            f"(index v{idx_meta.get('version')}, sha={str(idx_meta.get('commit_sha') or '')[:12]}, "
            f"cache_hit={idx_meta.get('cache_hit')}, indexed_files={idx_meta.get('indexed_files')})"
        )
    else:
        parts.append("Repo retrieval pack")

    if isinstance(pack.project_rules, dict) and pack.project_rules.get("present"):
        sources = pack.project_rules.get("sources") or []
        parts.append(
            "\nProject rules layer"
            + (f" (sources: {', '.join(str(s) for s in sources[:6])})" if isinstance(sources, list) and sources else "")
        )
        rules_content = str(pack.project_rules.get("content") or "").strip()
        if rules_content:
            rules_block = rules_content
            if len(rules_block) > 6000:
                rules_block = rules_block[:6000] + "\n...[rules truncated]\n"
            parts.append(rules_block)

    if isinstance(pack.repo_map, dict) and pack.repo_map:
        try:
            parts.append("\nRepo map (summary):")
            map_payload = {
                "languages": (pack.repo_map.get("languages") or [])[:8],
                "top_directories": (pack.repo_map.get("top_directories") or [])[:8],
                "entrypoints": (pack.repo_map.get("entrypoints") or [])[:8],
                "central_files": (pack.repo_map.get("central_files") or [])[:8],
            }
            parts.append(json.dumps(map_payload, indent=2)[:4000])
        except Exception:
            pass

    for f in pack.files:
        header_lines = [
            f"\n--- FILE: {f.path}",
            f"--- REASON: {f.reason}",
        ]
        if f.summary:
            header_lines.append(f"--- SUMMARY: {f.summary}")
        if f.tags:
            header_lines.append(f"--- TAGS: {', '.join(f.tags[:10])}")
        if f.imports:
            header_lines.append(f"--- DEPENDS ON: {', '.join(f.imports[:8])}")
        if f.symbols:
            header_lines.append(f"--- SYMBOLS: {', '.join(f.symbols[:10])}")
        if f.likely_used_by:
            header_lines.append(f"--- LIKELY USED BY: {', '.join(f.likely_used_by[:6])}")
        header = "\n".join(header_lines) + "\n"
        body = (f.content or "").strip()
        chunk = header + body + "\n"
        if total + len(chunk) > max_total_chars:
            remaining = max(0, max_total_chars - total)
            if remaining < 1200:
                break
            chunk = chunk[:remaining] + "\n...[context truncated]\n"
            parts.append(chunk)
            total += len(chunk)
            break
        parts.append(chunk)
        total += len(chunk)

    return "\n".join(parts)


def compute_context_quality_telemetry(pack: RepoContextPack, patch: dict) -> dict[str, Any]:
    selected_files = [str(f.path) for f in (pack.files or []) if getattr(f, "path", None)]
    selected_set = set(selected_files)

    patch_files_raw = patch.get("files") if isinstance(patch, dict) else []
    patch_files = []
    if isinstance(patch_files_raw, list):
        for row in patch_files_raw:
            if not isinstance(row, dict):
                continue
            p = str(row.get("path") or "").strip().lstrip("/")
            if p:
                patch_files.append(p)
    patch_set = set(patch_files)

    overlap = sorted(selected_set & patch_set)
    missed = sorted(patch_set - selected_set)
    unused = [p for p in selected_files if p not in patch_set][:20]
    patch_file_kinds = {p: _retrieval_path_kind(p) for p in patch_files[:50]}
    overlap_source_count = sum(1 for p in overlap if patch_file_kinds.get(p) == "source")
    overlap_doc_config_count = sum(1 for p in overlap if patch_file_kinds.get(p) in {"docs", "config", "ops"})

    precision = (len(overlap) / len(patch_set)) if patch_set else None  # of modified files, how many were retrieved
    coverage = (len(overlap) / len(selected_set)) if selected_set else None  # how much of retrieval was actually used
    patch_recall = (len(overlap) / len(patch_set)) if patch_set else None

    return {
        "retrieval_selected_count": len(selected_files),
        "patch_file_count": len(patch_files),
        "overlap_count": len(overlap),
        "overlap_files": overlap[:20],
        "patch_files_not_in_retrieval": missed[:20],
        "retrieval_files_not_modified": unused,
        "retrieval_hit_rate_on_patch_files": round(float(precision), 4) if precision is not None else None,
        "retrieval_coverage": round(float(coverage), 4) if coverage is not None else None,
        "overlap_source_count": overlap_source_count,
        "overlap_doc_config_count": overlap_doc_config_count,
        "patch_file_kinds": patch_file_kinds,
        "diagnostics": (pack.diagnostics or {}).get("retrieval") if isinstance(pack.diagnostics, dict) else {},
    }
