from __future__ import annotations

import json
import re
from typing import Any, Optional

import requests
import time

from config import settings


def _strip_think(text: str) -> str:
    """
    deepseek-r1 often emits <think>...</think> reasoning blocks.
    Strip them before downstream JSON parsing / numeric parsing.
    """
    if not text:
        return text
    text = re.sub(r"<think>.*?</think>", "", text, flags=re.DOTALL | re.IGNORECASE)
    return text.strip()


def _strip_code_fences(text: str) -> str:
    if not text:
        return text
    cleaned = text.strip()
    if cleaned.startswith("```"):
        lines = cleaned.splitlines()
        if lines and lines[0].startswith("```"):
            lines = lines[1:]
        if lines and lines[-1].startswith("```"):
            lines = lines[:-1]
        cleaned = "\n".join(lines).strip()
    return cleaned


def _try_parse_json_object(text: str) -> Optional[dict]:
    if not text:
        return None
    cleaned = _strip_code_fences(_strip_think(text))
    try:
        obj = json.loads(cleaned)
        return obj if isinstance(obj, dict) else None
    except json.JSONDecodeError:
        pass

    # Try extracting the first {...} block.
    start = cleaned.find("{")
    end = cleaned.rfind("}")
    if start == -1 or end == -1 or end <= start:
        return None
    snippet = cleaned[start : end + 1]
    try:
        obj = json.loads(snippet)
        return obj if isinstance(obj, dict) else None
    except json.JSONDecodeError:
        return None


def _parse_float(text: str) -> Optional[float]:
    if not text:
        return None
    cleaned = _strip_code_fences(_strip_think(text))
    try:
        return float(cleaned)
    except ValueError:
        m = re.search(r"([-+]?\d+(\.\d+)?)", cleaned)
        if not m:
            return None
        try:
            return float(m.group(1))
        except ValueError:
            return None


def _fit_embedding_dim(vec: list[float], dim: int) -> list[float]:
    # The DB schema is VECTOR(EMBEDDING_DIM). If the embedding model returns a different
    # dimension (common with Ollama), pad/truncate so inserts don't fail.
    if dim <= 0:
        return vec
    if len(vec) == dim:
        return vec
    if len(vec) > dim:
        return vec[:dim]
    return vec + [0.0] * (dim - len(vec))


def _http_json_post(
    url: str,
    *,
    headers: dict[str, str],
    payload: dict[str, Any],
    timeout: float,
    provider_name: str,
    max_attempts: int = 3,
) -> dict[str, Any]:
    last_err: Optional[Exception] = None
    for attempt in range(1, max_attempts + 1):
        try:
            resp = requests.post(url, headers=headers, json=payload, timeout=timeout)
        except (requests.Timeout, requests.ConnectionError) as e:
            last_err = e
            if attempt < max_attempts:
                time.sleep(min(2.0 * attempt, 6.0))
                continue
            break
        except requests.RequestException as e:
            last_err = e
            break

        if resp.status_code == 429 and attempt < max_attempts:
            delay_s = 2.0
            try:
                retry_after = resp.headers.get("Retry-After")
                if retry_after:
                    delay_s = float(retry_after)
            except Exception:
                delay_s = 2.0
            time.sleep(min(max(1.0, delay_s), 30.0))
            continue

        try:
            resp.raise_for_status()
        except requests.HTTPError as e:
            raise RuntimeError(f"{provider_name} error ({resp.status_code}): {resp.text}") from e

        try:
            return resp.json()
        except ValueError as e:
            raise RuntimeError(f"{provider_name} returned non-JSON response") from e

    raise RuntimeError(f"Failed to reach {provider_name}: {last_err}") from last_err


# -----------------------
# Azure OpenAI (prod)
# -----------------------

_azure_client = None


def _ensure_azure_client():
    # Lazily import/init so local Ollama dev doesn't depend on a working OpenAI/Azure stack.
    # This also prevents crashes on import when Azure env vars exist but the runtime deps differ.
    global _azure_client
    if not _azure_client:
        if not (settings.AZURE_OPENAI_API_KEY and settings.AZURE_OPENAI_ENDPOINT):
            raise RuntimeError("Azure OpenAI is not configured.")
        try:
            from openai import AzureOpenAI  # local import by design
        except Exception as e:  # pragma: no cover
            raise RuntimeError(f"Failed to import AzureOpenAI SDK: {e}") from e

        _azure_client = AzureOpenAI(
            api_key=settings.AZURE_OPENAI_API_KEY,
            azure_endpoint=settings.AZURE_OPENAI_ENDPOINT,
            api_version=settings.AZURE_OPENAI_API_VERSION,
        )
    return _azure_client


def _azure_chat(model: str, prompt: str, temperature: float) -> str:
    client = _ensure_azure_client()
    resp = client.chat.completions.create(
        model=model,
        messages=[{"role": "user", "content": prompt}],
        temperature=temperature,
    )
    return (resp.choices[0].message.content or "").strip()


# -----------------------
# OpenRouter (chat/code/judge)
# -----------------------


def _openrouter_url(path: str) -> str:
    base = (getattr(settings, "OPENROUTER_BASE_URL", None) or "https://openrouter.ai/api/v1").rstrip("/")
    if not path.startswith("/"):
        path = "/" + path
    return f"{base}{path}"


def _openrouter_headers() -> dict[str, str]:
    key = (getattr(settings, "OPENROUTER_API_KEY", None) or "").strip()
    if not key:
        raise RuntimeError("OPENROUTER_API_KEY is not set.")
    headers = {
        "Authorization": f"Bearer {key}",
        "Content-Type": "application/json",
    }
    site = (getattr(settings, "OPENROUTER_SITE_URL", None) or "").strip()
    title = (getattr(settings, "OPENROUTER_SITE_NAME", None) or "").strip()
    if site:
        headers["HTTP-Referer"] = site
    if title:
        headers["X-Title"] = title
    return headers


def _openrouter_chat(model: str, prompt: str, temperature: float) -> str:
    data = _http_json_post(
        _openrouter_url("/chat/completions"),
        headers=_openrouter_headers(),
        payload={
            "model": model,
            "messages": [{"role": "user", "content": prompt}],
            "temperature": temperature,
        },
        timeout=float(getattr(settings, "OPENROUTER_TIMEOUT_SECONDS", 180)),
        provider_name="OpenRouter",
    )
    choices = data.get("choices") or []
    if not choices:
        raise RuntimeError(f"OpenRouter returned no choices: {data}")
    msg = (choices[0].get("message") or {}) if isinstance(choices[0], dict) else {}
    content = msg.get("content")
    if isinstance(content, str):
        out = content.strip()
    elif isinstance(content, list):
        texts: list[str] = []
        for part in content:
            if isinstance(part, dict):
                t = part.get("text")
                if isinstance(t, str) and t:
                    texts.append(t)
        out = "".join(texts).strip()
    else:
        out = ""
    if not out:
        raise RuntimeError(f"OpenRouter returned empty content: {data}")
    return out


def _openrouter_embed(texts: list[str]) -> list[list[float]]:
    if not texts:
        return []
    model = (getattr(settings, "OPENROUTER_EMBED_MODEL", None) or "openai/text-embedding-3-small").strip()
    data = _http_json_post(
        _openrouter_url("/embeddings"),
        headers=_openrouter_headers(),
        payload={
            "model": model,
            "input": texts,
        },
        timeout=float(getattr(settings, "OPENROUTER_TIMEOUT_SECONDS", 180)),
        provider_name="OpenRouter",
    )
    rows = data.get("data") or []
    if not isinstance(rows, list) or not rows:
        raise RuntimeError(f"OpenRouter embeddings returned no data: {data}")
    by_index: dict[int, list[float]] = {}
    for row in rows:
        if not isinstance(row, dict):
            continue
        emb = row.get("embedding")
        if not isinstance(emb, list):
            continue
        idx = row.get("index")
        try:
            i = int(idx) if idx is not None else len(by_index)
        except Exception:
            i = len(by_index)
        by_index[i] = _fit_embedding_dim([float(x) for x in emb], settings.EMBEDDING_DIM)
    out: list[list[float]] = []
    for i, _t in enumerate(texts):
        vec = by_index.get(i)
        if vec is None:
            vec = [0.0] * int(getattr(settings, "EMBEDDING_DIM", 1536) or 1536)
        out.append(vec)
    return out


# -----------------------
# Ollama (dev/local)
# -----------------------

def _ollama_url(path: str) -> str:
    base = (settings.OLLAMA_HOST or "http://localhost:11434").rstrip("/")
    return f"{base}{path}"


def _ollama_post(path: str, payload: dict[str, Any]) -> dict[str, Any]:
    try:
        resp = requests.post(
            _ollama_url(path),
            json=payload,
            timeout=settings.OLLAMA_TIMEOUT_SECONDS,
        )
    except requests.RequestException as e:
        raise RuntimeError(f"Failed to reach Ollama at {settings.OLLAMA_HOST}: {e}") from e
    try:
        resp.raise_for_status()
    except requests.HTTPError as e:
        raise RuntimeError(f"Ollama error ({resp.status_code}): {resp.text}") from e
    return resp.json()


def _ollama_chat(messages: list[dict[str, str]], temperature: float) -> str:
    return _ollama_chat_with_model(settings.OLLAMA_CHAT_MODEL, messages, temperature)


def _ollama_chat_with_model(model: str, messages: list[dict[str, str]], temperature: float) -> str:
    data = _ollama_post(
        "/api/chat",
        {
            "model": model,
            "messages": messages,
            "stream": False,
            "options": {"temperature": temperature},
        },
    )
    msg = data.get("message") or {}
    content = msg.get("content") or ""
    return str(content)


def _ollama_embedding(text: str) -> list[float]:
    data = _ollama_post(
        "/api/embeddings",
        {
            "model": settings.OLLAMA_EMBED_MODEL,
            "prompt": text,
        },
    )
    emb = data.get("embedding")
    if not isinstance(emb, list) or not emb:
        raise RuntimeError("Ollama embeddings response missing 'embedding'.")
    return [float(x) for x in emb]

def _gemini_url(path: str) -> str:
    base = (getattr(settings, "GEMINI_HOST", None) or "https://generativelanguage.googleapis.com").rstrip("/")
    ver = (getattr(settings, "GEMINI_API_VERSION", None) or "v1beta").strip("/")
    if not path.startswith("/"):
        path = "/" + path
    return f"{base}/{ver}{path}"


def _gemini_headers() -> dict[str, str]:
    if not getattr(settings, "GEMINI_API_KEY", None):
        raise RuntimeError("GEMINI_API_KEY is not set.")
    # Generative Language API accepts either query param key=... or x-goog-api-key header.
    return {
        "x-goog-api-key": str(settings.GEMINI_API_KEY),
        "Content-Type": "application/json",
    }


def _gemini_post(path: str, payload: dict[str, Any]) -> dict[str, Any]:
    timeout = float(getattr(settings, "GEMINI_TIMEOUT_SECONDS", 60))
    last_err: Optional[Exception] = None

    for attempt in range(1, 4):
        try:
            resp = requests.post(
                _gemini_url(path),
                headers=_gemini_headers(),
                json=payload,
                timeout=timeout,
            )
        except (requests.Timeout, requests.ConnectionError) as e:
            last_err = e
            if attempt < 3:
                time.sleep(min(2.0 * attempt, 6.0))
                continue
            break
        except requests.RequestException as e:
            last_err = e
            break

        if resp.status_code == 429 and attempt < 2:
            delay_s = None
            try:
                data = resp.json()
                details = ((data.get("error") or {}).get("details") or [])
                for d in details:
                    if (d.get("@type") or "").endswith("RetryInfo"):
                        rd = d.get("retryDelay")
                        if isinstance(rd, str) and rd.endswith("s"):
                            delay_s = float(rd[:-1])
                            break
            except Exception:
                delay_s = None
            if delay_s is None:
                delay_s = 2.0
            time.sleep(min(max(1.0, delay_s), 35.0))
            continue

        try:
            resp.raise_for_status()
        except requests.HTTPError as e:
            raise RuntimeError(f"Gemini error ({resp.status_code}): {resp.text}") from e
        return resp.json()

    raise RuntimeError(f"Failed to reach Gemini at {getattr(settings, 'GEMINI_HOST', '')}: {last_err}") from last_err


def _gemini_model_id(model: str) -> str:
    # Accept either "gemini-2.5-flash" or "models/gemini-2.5-flash"
    s = (model or "").strip()
    if s.startswith("models/"):
        return s[len("models/") :]
    return s


def _gemini_generate(model: str, prompt: str, temperature: float) -> str:
    model = _gemini_model_id(model)
    data = _gemini_post(
        f"/models/{model}:generateContent",
        {
            "contents": [{"role": "user", "parts": [{"text": prompt}]}],
            "generationConfig": {"temperature": temperature},
        },
    )
    cands = data.get("candidates") or []
    if not cands:
        raise RuntimeError(f"Gemini returned no candidates: {data}")
    content = (cands[0].get("content") or {})
    parts = content.get("parts") or []
    texts: list[str] = []
    for p in parts:
        t = p.get("text")
        if isinstance(t, str) and t:
            texts.append(t)
    out = "".join(texts).strip()
    if not out:
        # Sometimes content is blocked; surface details.
        raise RuntimeError(f"Gemini returned empty content: {data}")
    return out


def _gemini_batch_embed(texts: list[str]) -> list[list[float]]:
    model = _gemini_model_id(getattr(settings, "GEMINI_EMBED_MODEL", None) or "gemini-embedding-001")
    dim = int(getattr(settings, "EMBEDDING_DIM", 1536) or 1536)
    reqs = []
    for t in texts:
        reqs.append(
            {
                "model": f"models/{model}",
                "content": {"parts": [{"text": t}]},
                "outputDimensionality": dim,
            }
        )
    data = _gemini_post(f"/models/{model}:batchEmbedContents", {"requests": reqs})
    embs = data.get("embeddings") or []
    out: list[list[float]] = []
    for e in embs:
        # API sometimes returns {"values":[...]} or {"embedding":{"values":[...]}}
        vals = e.get("values")
        if vals is None and isinstance(e.get("embedding"), dict):
            vals = e["embedding"].get("values")
        if not isinstance(vals, list) or not vals:
            out.append([0.0] * dim)
            continue
        vec = [float(x) for x in vals]
        out.append(_fit_embedding_dim(vec, dim))
    # If lengths mismatch, fall back per-text to keep behavior deterministic.
    if len(out) != len(texts):
        fixed: list[list[float]] = []
        for t in texts:
            d = _gemini_post(
                f"/models/{model}:embedContent",
                {
                    "model": f"models/{model}",
                    "content": {"parts": [{"text": t}]},
                    "outputDimensionality": dim,
                },
            )
            emb = d.get("embedding") or {}
            vals = emb.get("values") if isinstance(emb, dict) else None
            if not isinstance(vals, list) or not vals:
                fixed.append([0.0] * dim)
            else:
                fixed.append(_fit_embedding_dim([float(x) for x in vals], dim))
        return fixed
    return out


# -----------------------
# Public API
# -----------------------

def embed(texts: list[str]) -> list[list[float]]:
    provider = getattr(settings, "EMBEDDING_PROVIDER", settings.LLM_PROVIDER)
    if provider == "gemini":
        return _gemini_batch_embed(texts)
    if provider == "azure":
        client = _ensure_azure_client()
        if not settings.AZURE_OPENAI_EMBEDDING_DEPLOYMENT:
            raise RuntimeError("AZURE_OPENAI_EMBEDDING_DEPLOYMENT not set")
        resp = client.embeddings.create(
            model=settings.AZURE_OPENAI_EMBEDDING_DEPLOYMENT,
            input=texts,
        )
        return [_fit_embedding_dim(d.embedding, settings.EMBEDDING_DIM) for d in resp.data]

    if provider == "ollama":
        out: list[list[float]] = []
        for t in texts:
            vec = _ollama_embedding(t)
            out.append(_fit_embedding_dim(vec, settings.EMBEDDING_DIM))
        return out
    if provider == "openrouter":
        return _openrouter_embed(texts)

    raise RuntimeError(f"Unknown EMBEDDING_PROVIDER: {provider}")


def chat(prompt: str, temperature: float = 0.2) -> str:
    """
    Generic chat completion for "agentic" flows (classification/extraction/etc.).
    """
    provider = settings.LLM_PROVIDER
    if provider == "gemini":
        model = getattr(settings, "GEMINI_CHAT_MODEL", None) or "gemini-2.5-flash"
        return _gemini_generate(model, prompt, temperature=temperature)
    if provider == "openrouter":
        model = getattr(settings, "OPENROUTER_CHAT_MODEL", None) or "openai/gpt-4.1"
        return _openrouter_chat(model, prompt, temperature=temperature)
    if provider == "azure":
        return _azure_chat(settings.AZURE_OPENAI_DEFAULT_DEPLOYMENT, prompt, temperature=temperature)

    if provider == "ollama":
        return _strip_think(
            _ollama_chat([{"role": "user", "content": prompt}], temperature=temperature)
        )

    raise RuntimeError(f"Unknown LLM_PROVIDER: {provider}")


def judge_chat(prompt: str, temperature: float = 0.0) -> str:
    """
    LLM-as-judge completion for scoring/ranking.
    Uses a stronger model when available to improve calibration.
    """
    provider = settings.LLM_PROVIDER
    if provider == "gemini":
        model = (
            getattr(settings, "GEMINI_JUDGE_MODEL", None)
            or getattr(settings, "GEMINI_CHAT_MODEL", None)
            or "gemini-2.5-flash"
        )
        try:
            return _gemini_generate(model, prompt, temperature=temperature)
        except RuntimeError as e:
            msg = str(e)
            if "Gemini error (429)" in msg or "RESOURCE_EXHAUSTED" in msg:
                fallback = getattr(settings, "GEMINI_CHAT_MODEL", None) or "gemini-2.5-flash"
                if _gemini_model_id(fallback) != _gemini_model_id(model):
                    return _gemini_generate(fallback, prompt, temperature=temperature)
            raise
    if provider == "openrouter":
        model = (
            getattr(settings, "OPENROUTER_JUDGE_MODEL", None)
            or getattr(settings, "OPENROUTER_CHAT_MODEL", None)
            or "openai/gpt-4.1"
        )
        return _openrouter_chat(model, prompt, temperature=temperature)
    if provider == "azure":
        model = (getattr(settings, "AZURE_OPENAI_JUDGE_DEPLOYMENT", "") or "").strip() or settings.AZURE_OPENAI_DEFAULT_DEPLOYMENT
        return _azure_chat(model, prompt, temperature=temperature)

    if provider == "ollama":
        return _strip_think(
            _ollama_chat([{"role": "user", "content": prompt}], temperature=temperature)
        )

    raise RuntimeError(f"Unknown LLM_PROVIDER: {provider}")


def code_chat(prompt: str, temperature: float = 0.1) -> str:
    """
    Code-focused chat completion. Defaults to Ollama code model when using Ollama.
    """
    provider = settings.LLM_PROVIDER
    if provider == "gemini":
        code_model = getattr(settings, "GEMINI_CODE_MODEL", None) or getattr(settings, "GEMINI_CHAT_MODEL", None) or "gemini-2.5-flash"
        try:
            return _gemini_generate(code_model, prompt, temperature=temperature)
        except RuntimeError as e:
            msg = str(e)
            if "Gemini error (429)" in msg or "RESOURCE_EXHAUSTED" in msg:
                fallback = getattr(settings, "GEMINI_CHAT_MODEL", None) or "gemini-2.5-flash"
                if _gemini_model_id(fallback) != _gemini_model_id(code_model):
                    return _gemini_generate(fallback, prompt, temperature=temperature)
            raise
    if provider == "openrouter":
        model = (
            getattr(settings, "OPENROUTER_CODE_MODEL", None)
            or getattr(settings, "OPENROUTER_CHAT_MODEL", None)
            or "openai/gpt-4.1"
        )
        return _openrouter_chat(model, prompt, temperature=temperature)
    if provider == "azure":
        model = (getattr(settings, "AZURE_OPENAI_CODE_DEPLOYMENT", "") or "").strip() or settings.AZURE_OPENAI_DEFAULT_DEPLOYMENT
        return _azure_chat(model, prompt, temperature=temperature)

    if provider == "ollama":
        model = getattr(settings, "OLLAMA_CODE_MODEL", None) or settings.OLLAMA_CHAT_MODEL
        return _strip_think(
            _ollama_chat_with_model(model, [{"role": "user", "content": prompt}], temperature=temperature)
        )

    raise RuntimeError(f"Unknown LLM_PROVIDER: {provider}")


def filter_chat(prompt: str, temperature: float = 0.0) -> str:
    """
    Fast/cheap classifier completion used for email feedback filtering.
    Falls back to chat() defaults when a dedicated filter model is not configured.
    """
    provider = settings.LLM_PROVIDER
    if provider == "gemini":
        model = (
            getattr(settings, "GEMINI_FILTER_MODEL", None)
            or getattr(settings, "GEMINI_CHAT_MODEL", None)
            or "gemini-2.5-flash"
        )
        return _gemini_generate(model, prompt, temperature=temperature)
    if provider == "openrouter":
        model = (
            getattr(settings, "OPENROUTER_FILTER_MODEL", None)
            or getattr(settings, "OPENROUTER_CHAT_MODEL", None)
            or "openai/gpt-4.1"
        )
        return _openrouter_chat(model, prompt, temperature=temperature)
    if provider == "azure":
        model = (
            (getattr(settings, "AZURE_OPENAI_FILTER_DEPLOYMENT", "") or "").strip()
            or settings.AZURE_OPENAI_DEFAULT_DEPLOYMENT
        )
        return _azure_chat(model, prompt, temperature=temperature)
    if provider == "ollama":
        model = getattr(settings, "OLLAMA_FILTER_MODEL", None) or settings.OLLAMA_CHAT_MODEL
        return _strip_think(
            _ollama_chat_with_model(model, [{"role": "user", "content": prompt}], temperature=temperature)
        )
    raise RuntimeError(f"Unknown LLM_PROVIDER: {provider}")


def analyze_cluster_bundle(texts: list[str], repo_grounding: Optional[dict] = None) -> dict:
    """
    Single-call cluster analysis to reduce latency:
    returns a JSON-ish dict with keys:
    - pain_point
    - title
    - rationale
    - tasks (list of strings)
    - score (1-10)
    """
    # Keep the prompt bounded; we prefer a few representative quotes vs stuffing the entire cluster.
    excerpt = "\n".join(f"- {t}" for t in texts[:12])
    prompt = f"""
You are INTENT, a product reasoning engine.

Goal:
Turn messy feedback into a SYSTEM-LEVEL product need and one high-leverage proposal.

Rules:
- Base your output ONLY on the feedback provided. Do not invent facts, metrics, or customer names.
- Prefer underlying needs over literal feature requests.
- Keep it concrete: a PM should know what to build next and why.
- If repo grounding is provided, use it ONLY to improve scope classification and generic codebase area estimates.
- Do NOT let repo grounding override the user feedback intent.
- Output MUST be strict JSON (no markdown, no extra text).

Return exactly one JSON object with these required keys:
- pain_point: one sentence describing the underlying problem/need (not a solution)
- title: short, specific feature/system proposal name
- rationale: 3-6 sentences, plainspoken. Include: who it helps, why it matters, and what success looks like.
- tasks: atomic implementation tasks optimized for an AI coding agent
  - task count must be proportional to scope:
    * copy/text wording tweak: 1-4 tasks
    * small UI behavior tweak: 3-6 tasks
    * system/infra/product feature: 6-10 tasks
  - include validation only when it is relevant to the scope
  - do NOT include org/process tasks (e.g., notify marketing/content teams)
  - do NOT include deploy/production rollout/monitoring tasks unless the feedback explicitly asks for rollout planning
- score: number 1-10 where higher means "high impact and feasible now"
- deliberation: structured decision trace (NOT chain-of-thought) with keys:
  - problem_statement: one sentence
  - who_is_affected: short phrase
  - why_build: list of 1-4 reasons based on the feedback
  - why_not_now: list of 0-4 risks/deferral reasons (only if grounded)
  - severity_score_0_1: number 0..1
  - frequency_score_0_1: number 0..1
  - business_value_score_0_1: number 0..1
  - scope_class: one of ["copy","small_ui","workflow","system"]
  - codebase_areas: list of impacted areas (generic, no repo-specific file paths yet)
  - smallest_safe_change: one sentence describing the smallest implementation that satisfies the feedback
  - avoid_changes: list of things not to widen scope into
  - unknowns: list of open questions (optional)
  - confidence_0_1: number 0..1

Scoring rubric (you decide the final 1-10):
- severity (how painful), volume (how frequent), business value (retention/revenue/efficiency), feasibility (engineering effort), risk (integration / unknowns).

{_repo_grounding_prompt_block(repo_grounding)}

Feedback cluster (verbatim quotes):
Cluster size: {len(texts)} items. Below are representative quotes:
{excerpt}
""".strip()

    raw = chat(prompt, temperature=0.2) or ""
    obj = _try_parse_json_object(raw)
    if not isinstance(obj, dict):
        cleaned = _strip_code_fences(_strip_think(raw))
        return {
            "pain_point": cleaned[:240] or "Cluster pain point",
            "title": "Feature proposal",
            "rationale": cleaned or "Feature proposal",
            "tasks": [],
            "score": 5.0,
            "deliberation": {},
        }

    tasks = obj.get("tasks")
    if isinstance(tasks, str):
        tasks = [t.strip("- ").strip() for t in tasks.splitlines() if t.strip()]
    if not isinstance(tasks, list):
        tasks = []

    score = obj.get("score")
    if isinstance(score, str):
        score = _parse_float(score)
    if not isinstance(score, (int, float)):
        score = 5.0

    return {
        "pain_point": (obj.get("pain_point") or "").strip() or "Cluster pain point",
        "title": (obj.get("title") or "").strip() or "Feature proposal",
        "rationale": (obj.get("rationale") or "").strip() or "Feature proposal",
        "tasks": [str(t).strip() for t in tasks if str(t).strip()],
        "score": float(max(1.0, min(10.0, score))),
        "deliberation": obj.get("deliberation") if isinstance(obj.get("deliberation"), dict) else {},
    }


def _repo_grounding_prompt_block(repo_grounding: Optional[dict]) -> str:
    if not isinstance(repo_grounding, dict) or not repo_grounding:
        return "Repo grounding: (not provided)"
    repo_index = repo_grounding.get("repo_index") if isinstance(repo_grounding.get("repo_index"), dict) else {}
    repo_map = repo_grounding.get("repo_map") if isinstance(repo_grounding.get("repo_map"), dict) else {}
    rules = repo_grounding.get("project_rules") if isinstance(repo_grounding.get("project_rules"), dict) else {}

    payload = {
        "repo_index": {
            "commit_sha": str(repo_index.get("commit_sha") or "")[:12],
            "indexed_files": repo_index.get("indexed_files"),
        },
        "repo_map": {
            "languages": (repo_map.get("languages") or [])[:6],
            "top_directories": (repo_map.get("top_directories") or [])[:8],
            "entrypoints": (repo_map.get("entrypoints") or [])[:6],
            "modules": (repo_map.get("modules") or [])[:6],
            "central_files": (repo_map.get("central_files") or [])[:6],
        },
        "project_rules": {
            "present": bool(rules.get("present")),
            "sources": (rules.get("sources") or [])[:6],
            "content": str(rules.get("content") or "")[:3500],
        },
    }
    return "Repo grounding (high-level, no file snippets):\n" + json.dumps(payload, indent=2)


def summarize_cluster(texts: list[str]) -> str:
    prompt = "Summarize these feedback items into one concise pain point.\n\n" + "\n".join(f"- {t}" for t in texts)
    return chat(prompt, temperature=0.2)


def generate_features(cluster_summary: str, repo_grounding: Optional[dict] = None) -> dict:
    prompt = (
        "You are INTENT, a product reasoning engine.\n"
        "Generate one high-leverage feature/system proposal from the cluster summary below.\n"
        "Prefer underlying needs over literal requests.\n"
        "If repo grounding is provided, use it only to improve scope classification and generic codebase area estimates.\n"
        "Do not let repo grounding override the user intent.\n"
        "Return strictly valid JSON with keys: title, rationale, tasks, evidence.\n"
        "- tasks: list of atomic task strings with count proportional to scope:\n"
        "  * copy/text wording tweak: 1-4 tasks\n"
        "  * small UI behavior tweak: 3-6 tasks\n"
        "  * system/infra/product feature: 6-10 tasks\n"
        "  * include validation only when relevant to the scope\n"
        "  * do NOT include org/process tasks (notify teams, rollout comms, etc.)\n"
        "  * do NOT include deploy/monitoring tasks unless the summary explicitly asks for rollout planning\n"
        "- evidence: list of short supporting snippets (only from the summary)\n\n"
        "- deliberation: structured decision trace with keys "
        "[problem_statement, who_is_affected, why_build, why_not_now, severity_score_0_1, "
        "frequency_score_0_1, business_value_score_0_1, scope_class, codebase_areas, "
        "smallest_safe_change, avoid_changes, unknowns, confidence_0_1]\n\n"
        f"{_repo_grounding_prompt_block(repo_grounding)}\n\n"
        f"Cluster summary:\n{cluster_summary}"
    )

    text = chat(prompt, temperature=0.3)

    obj = _try_parse_json_object(text)
    if isinstance(obj, dict):
        if not isinstance(obj.get("deliberation"), dict):
            obj["deliberation"] = {}
        return obj
    cleaned = _strip_code_fences(_strip_think(text))
    return {"title": "Feature proposal", "rationale": cleaned, "tasks": [], "evidence": [], "deliberation": {}}


def score_feature(feature: dict) -> float:
    prompt = (
        "Score this feature from 1-10.\n"
        "Higher means: severe pain + high frequency + high business value + feasible now.\n"
        "Return ONLY the number.\n\n"
        "Feature:\n"
        f"Title: {feature.get('title')}\n"
        f"Rationale: {feature.get('rationale')}\n"
        f"Tasks: {feature.get('tasks')}"
    )

    text = chat(prompt, temperature=0.0)

    val = _parse_float(text)
    if val is None:
        val = 5.0
    return max(1.0, min(10.0, val))
