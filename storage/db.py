from __future__ import annotations
import ast
import json
import secrets
from datetime import datetime, timedelta, timezone
from contextlib import contextmanager
from pathlib import Path
from typing import Optional, List

from psycopg2.pool import ThreadedConnectionPool
from psycopg2.extras import execute_values

from config import settings

if getattr(settings, "DB_URL", ""):
    _POOL = ThreadedConnectionPool(
        minconn=1,
        maxconn=5,
        dsn=str(settings.DB_URL),
    )
else:
    _POOL = ThreadedConnectionPool(
        minconn=1,
        maxconn=5,
        dbname=settings.DB_NAME,
        user=settings.DB_USER,
        password=settings.DB_PASSWORD,
        host=settings.DB_HOST,
        port=settings.DB_PORT,
    )

_COL_TYPE_CACHE: dict[tuple[str, str], str] = {}


@contextmanager
def get_conn():
    conn = _POOL.getconn()
    try:
        yield conn
    finally:
        _POOL.putconn(conn)


def init_db() -> None:
    schema_path = Path(__file__).resolve().parent / "schema.sql"
    with get_conn() as conn:
        with conn.cursor() as cursor:
            cursor.execute(schema_path.read_text())
        conn.commit()


def insert_feedback(items: list[dict]) -> None:
    if not items:
        return
    query = '''
        INSERT INTO feedback_items (id, source, source_id, text, author, timestamp, metadata)
        VALUES %s
        ON CONFLICT (source, source_id) DO UPDATE SET
            text = EXCLUDED.text,
            author = EXCLUDED.author,
            timestamp = EXCLUDED.timestamp,
            metadata = EXCLUDED.metadata;
    '''
    values = [
        (
            str(i["id"]),
            i["source"],
            i["source_id"],
            i["text"],
            i.get("author"),
            i.get("timestamp"),
            json.dumps(i.get("metadata") or {}),
        )
        for i in items
    ]
    with get_conn() as conn:
        with conn.cursor() as cursor:
            execute_values(cursor, query, values)
        conn.commit()


def insert_embeddings(rows: list[tuple[str, list[float]]]) -> None:
    if not rows:
        return
    # If pgvector is available, we insert a literal string accepted by pgvector.
    # Otherwise we insert a float8[] using native psycopg2 adaptation.
    emb_kind = _column_kind("feedback_embeddings", "embedding")
    if emb_kind == "vector":
        lit_rows = [(fid, _vector_literal(vec)) for fid, vec in rows]
    else:
        lit_rows = [(fid, [float(x) for x in vec]) for fid, vec in rows]
    query = '''
        INSERT INTO feedback_embeddings (feedback_id, embedding)
        VALUES %s
        ON CONFLICT (feedback_id) DO UPDATE SET embedding = EXCLUDED.embedding;
    '''
    with get_conn() as conn:
        with conn.cursor() as cursor:
            execute_values(cursor, query, lit_rows)
        conn.commit()


def fetch_feedback(
    sources: Optional[List[str]] = None,
    since: Optional[str] = None,
    integration_email: Optional[str] = None,
) -> list[dict]:
    where = []
    params = []
    if sources:
        where.append("source = ANY(%s)")
        params.append(sources)
    if since:
        where.append("timestamp >= %s")
        params.append(since)
    if integration_email:
        where.append("(metadata->>'integration_email') = %s")
        params.append(integration_email)
    clause = (" WHERE " + " AND ".join(where)) if where else ""
    query = (
        "SELECT id, source, source_id, text, author, timestamp, metadata "
        "FROM feedback_items "
        f"{clause} "
        "ORDER BY timestamp DESC NULLS LAST;"
    )
    with get_conn() as conn:
        with conn.cursor() as cursor:
            cursor.execute(query, params)
            rows = cursor.fetchall()
    out = []
    for row in rows:
        out.append(
            {
                "id": row[0],
                "source": row[1],
                "source_id": row[2],
                "text": row[3],
                "author": row[4],
                "timestamp": row[5],
                "metadata": row[6] or {},
            }
        )
    return out


def fetch_feedback_by_ids(feedback_ids: list[str]) -> list[dict]:
    if not feedback_ids:
        return []
    query = '''
        SELECT id, source, source_id, text, author, timestamp, metadata
        FROM feedback_items
        WHERE id = ANY(%s::uuid[]);
    '''
    with get_conn() as conn:
        with conn.cursor() as cursor:
            cursor.execute(query, (feedback_ids,))
            rows = cursor.fetchall()
    by_id = {}
    for row in rows:
        by_id[str(row[0])] = {
            "id": row[0],
            "source": row[1],
            "source_id": row[2],
            "text": row[3],
            "author": row[4],
            "timestamp": row[5],
            "metadata": row[6] or {},
        }
    # Preserve caller order.
    out = []
    for fid in feedback_ids:
        item = by_id.get(str(fid))
        if item:
            out.append(item)
    return out


def _vector_literal(vec: list[float]) -> str:
    # pgvector input format: [1,2,3]
    return "[" + ",".join(str(float(x)) for x in vec) + "]"


def _parse_vector(val) -> list[float]:
    # pgvector is typically returned as a string like "[0.1,0.2,...]" unless adapters are registered.
    if val is None:
        return []
    if isinstance(val, list):
        return [float(x) for x in val]
    if isinstance(val, tuple):
        return [float(x) for x in val]
    if isinstance(val, str):
        s = val.strip()
        if not s:
            return []
        # Some drivers may return "[-0.1, 0.2]" (JSON-ish) or "{...}" (array-ish). Handle both.
        if s.startswith("[") and s.endswith("]"):
            inner = s[1:-1].strip()
            if not inner:
                return []
            return [float(x.strip()) for x in inner.split(",") if x.strip()]
        if s.startswith("{") and s.endswith("}"):
            inner = s[1:-1].strip()
            if not inner:
                return []
            return [float(x.strip()) for x in inner.split(",") if x.strip()]
        # Last resort: try to parse a Python/JSON-ish list.
        try:
            parsed = ast.literal_eval(s)
            if isinstance(parsed, (list, tuple)):
                return [float(x) for x in parsed]
        except Exception:
            pass
        raise ValueError(f"Unrecognized vector string: {s[:32]}...")
    raise TypeError(f"Unsupported vector type: {type(val)}")


def fetch_embeddings(feedback_ids: list[str]) -> dict[str, list[float]]:
    if not feedback_ids:
        return {}
    query = '''
        SELECT feedback_id, embedding
        FROM feedback_embeddings
        WHERE feedback_id = ANY(%s::uuid[]);
    '''
    with get_conn() as conn:
        with conn.cursor() as cursor:
            cursor.execute(query, (feedback_ids,))
            rows = cursor.fetchall()
    return {str(r[0]): _parse_vector(r[1]) for r in rows}


def _column_kind(table: str, column: str) -> str:
    """
    Returns a coarse type category for a column. We only care about distinguishing pgvector vs arrays.
    """
    key = (table, column)
    if key in _COL_TYPE_CACHE:
        return _COL_TYPE_CACHE[key]
    query = """
        SELECT udt_name, data_type
        FROM information_schema.columns
        WHERE table_schema='public' AND table_name=%s AND column_name=%s
        LIMIT 1;
    """
    udt = None
    dt = None
    with get_conn() as conn:
        with conn.cursor() as cursor:
            cursor.execute(query, (table, column))
            row = cursor.fetchone()
            if row:
                udt, dt = row[0], row[1]
    kind = "unknown"
    if udt == "vector":
        kind = "vector"
    elif dt == "ARRAY":
        kind = "array"
    _COL_TYPE_CACHE[key] = kind
    return kind


def create_run(params: dict, status: str) -> str:
    from uuid import uuid4

    run_id = str(uuid4())
    query = '''
        INSERT INTO analysis_runs (id, params, status)
        VALUES (%s, %s, %s);
    '''
    with get_conn() as conn:
        with conn.cursor() as cursor:
            cursor.execute(query, (run_id, json.dumps(params), status))
        conn.commit()
    return run_id


def update_run_status(run_id: str, status: str) -> None:
    query = "UPDATE analysis_runs SET status=%s WHERE id=%s;"
    with get_conn() as conn:
        with conn.cursor() as cursor:
            cursor.execute(query, (status, run_id))
        conn.commit()


def insert_clusters(run_id: str, clusters: list[dict]) -> None:
    if not clusters:
        return
    query = '''
        INSERT INTO clusters (id, run_id, label, summary, size, centroid_embedding)
        VALUES %s;
    '''
    centroid_kind = _column_kind("clusters", "centroid_embedding")
    rows = [
        (
            c["id"],
            run_id,
            c.get("label"),
            c.get("summary"),
            c.get("size"),
            _vector_literal(c.get("centroid") or []) if centroid_kind == "vector" else (c.get("centroid") or []),
        )
        for c in clusters
    ]
    with get_conn() as conn:
        with conn.cursor() as cursor:
            execute_values(cursor, query, rows)
        conn.commit()


def insert_cluster_members(rows: list[tuple[str, str, float]]) -> None:
    if not rows:
        return
    query = '''
        INSERT INTO cluster_members (cluster_id, feedback_id, similarity)
        VALUES %s;
    '''
    with get_conn() as conn:
        with conn.cursor() as cursor:
            execute_values(cursor, query, rows)
        conn.commit()


def insert_feature_proposals(run_id: str, proposals: list[dict]) -> None:
    if not proposals:
        return
    query = '''
        INSERT INTO feature_proposals (id, run_id, title, rationale, tasks, score, evidence, judge, deliberation)
        VALUES %s;
    '''
    rows = [
        (
            p["id"],
            run_id,
            p["title"],
            p["rationale"],
            json.dumps(p.get("tasks") or []),
            p.get("score"),
            json.dumps(p.get("evidence") or []),
            json.dumps(p.get("judge") or {}),
            json.dumps(p.get("deliberation") or {}),
        )
        for p in proposals
    ]
    with get_conn() as conn:
        with conn.cursor() as cursor:
            execute_values(cursor, query, rows)
        conn.commit()


def get_run(run_id: str) -> Optional[dict]:
    query = "SELECT id, created_at, params, status FROM analysis_runs WHERE id=%s;"
    with get_conn() as conn:
        with conn.cursor() as cursor:
            cursor.execute(query, (run_id,))
            row = cursor.fetchone()
    if not row:
        return None
    return {"id": str(row[0]), "created_at": row[1], "params": row[2], "status": row[3]}


def get_features(run_id: str) -> list[dict]:
    query = '''
        SELECT id, title, rationale, tasks, score, evidence, judge, deliberation
        FROM feature_proposals
        WHERE run_id=%s
        ORDER BY score DESC NULLS LAST;
    '''
    with get_conn() as conn:
        with conn.cursor() as cursor:
            cursor.execute(query, (run_id,))
            rows = cursor.fetchall()
    out = []
    for row in rows:
        out.append(
            {
                "id": str(row[0]),
                "title": row[1],
                "rationale": row[2],
                "tasks": row[3] or [],
                "score": row[4],
                "evidence": row[5] or [],
                "judge": row[6] or {},
                "deliberation": row[7] or {},
            }
        )
    return out


def create_app_user(email: str, password_hash: str, name: Optional[str] = None, status: str = "pending") -> dict:
    from uuid import uuid4

    user_id = str(uuid4())
    query = '''
        INSERT INTO app_users (id, email, password_hash, name, status)
        VALUES (%s, %s, %s, %s, %s)
        RETURNING id, email, password_hash, name, status, approved_at, approval_source, created_at, updated_at;
    '''
    with get_conn() as conn:
        with conn.cursor() as cursor:
            cursor.execute(query, (user_id, email, password_hash, name, str(status or "pending")))
            row = cursor.fetchone()
        conn.commit()
    return {
        "id": str(row[0]),
        "email": row[1],
        "password_hash": row[2],
        "name": row[3],
        "status": row[4] or "pending",
        "approved_at": row[5],
        "approval_source": row[6],
        "created_at": row[7],
        "updated_at": row[8],
    }


def get_app_user_by_email(email: str) -> Optional[dict]:
    query = '''
        SELECT id, email, password_hash, name, status, approved_at, approval_source, created_at, updated_at
        FROM app_users
        WHERE email=%s
        LIMIT 1;
    '''
    with get_conn() as conn:
        with conn.cursor() as cursor:
            cursor.execute(query, (email,))
            row = cursor.fetchone()
    if not row:
        return None
    return {
        "id": str(row[0]),
        "email": row[1],
        "password_hash": row[2],
        "name": row[3],
        "status": row[4] or "pending",
        "approved_at": row[5],
        "approval_source": row[6],
        "created_at": row[7],
        "updated_at": row[8],
    }


def set_app_user_status(email: str, status: str, approval_source: Optional[str] = None) -> Optional[dict]:
    status_s = str(status or "pending").strip().lower() or "pending"
    query = '''
        UPDATE app_users
        SET status=%s,
            approved_at=CASE WHEN %s='active' THEN COALESCE(approved_at, NOW()) ELSE NULL END,
            approval_source=CASE WHEN %s='active' THEN %s ELSE NULL END,
            updated_at=NOW()
        WHERE email=%s
        RETURNING id, email, password_hash, name, status, approved_at, approval_source, created_at, updated_at;
    '''
    with get_conn() as conn:
        with conn.cursor() as cursor:
            cursor.execute(query, (status_s, status_s, status_s, approval_source, email))
            row = cursor.fetchone()
        conn.commit()
    if not row:
        return None
    return {
        "id": str(row[0]),
        "email": row[1],
        "password_hash": row[2],
        "name": row[3],
        "status": row[4] or "pending",
        "approved_at": row[5],
        "approval_source": row[6],
        "created_at": row[7],
        "updated_at": row[8],
    }


def create_app_user_session(
    user_id: str,
    token_hash: str,
    expires_at: datetime,
    remember: bool = False,
) -> dict:
    from uuid import uuid4

    session_id = str(uuid4())
    query = '''
        INSERT INTO app_user_sessions (id, user_id, token_hash, remember, expires_at, last_seen_at)
        VALUES (%s, %s, %s, %s, %s, NOW())
        RETURNING id, user_id, token_hash, remember, created_at, expires_at, last_seen_at, revoked_at;
    '''
    with get_conn() as conn:
        with conn.cursor() as cursor:
            cursor.execute(query, (session_id, user_id, token_hash, bool(remember), expires_at))
            row = cursor.fetchone()
        conn.commit()
    return {
        "id": str(row[0]),
        "user_id": str(row[1]),
        "token_hash": row[2],
        "remember": bool(row[3]),
        "created_at": row[4],
        "expires_at": row[5],
        "last_seen_at": row[6],
        "revoked_at": row[7],
    }


def get_app_user_session_by_token_hash(token_hash: str) -> Optional[dict]:
    query = '''
        SELECT
            s.id,
            s.user_id,
            s.token_hash,
            s.remember,
            s.created_at,
            s.expires_at,
            s.last_seen_at,
            s.revoked_at,
            u.email,
            u.name,
            u.status,
            u.approved_at,
            u.approval_source
        FROM app_user_sessions s
        JOIN app_users u ON u.id = s.user_id
        WHERE s.token_hash=%s
        LIMIT 1;
    '''
    with get_conn() as conn:
        with conn.cursor() as cursor:
            cursor.execute(query, (token_hash,))
            row = cursor.fetchone()
    if not row:
        return None
    return {
        "id": str(row[0]),
        "user_id": str(row[1]),
        "token_hash": row[2],
        "remember": bool(row[3]),
        "created_at": row[4],
        "expires_at": row[5],
        "last_seen_at": row[6],
        "revoked_at": row[7],
        "email": row[8],
        "name": row[9],
        "status": (row[10] or "pending"),
        "approved_at": row[11],
        "approval_source": row[12],
    }


def touch_app_user_session(session_id: str) -> None:
    query = "UPDATE app_user_sessions SET last_seen_at=NOW() WHERE id=%s;"
    with get_conn() as conn:
        with conn.cursor() as cursor:
            cursor.execute(query, (session_id,))
        conn.commit()


def revoke_app_user_session(session_id: str) -> None:
    query = "UPDATE app_user_sessions SET revoked_at=NOW() WHERE id=%s;"
    with get_conn() as conn:
        with conn.cursor() as cursor:
            cursor.execute(query, (session_id,))
        conn.commit()


def create_oauth_state(provider: str, email: str, state: str, metadata: Optional[dict] = None) -> None:
    query = '''
        INSERT INTO oauth_states (state, provider, email, metadata)
        VALUES (%s, %s, %s, %s)
        ON CONFLICT (state) DO UPDATE SET
            provider=EXCLUDED.provider,
            email=EXCLUDED.email,
            metadata=EXCLUDED.metadata;
    '''
    with get_conn() as conn:
        with conn.cursor() as cursor:
            cursor.execute(query, (state, provider, email, json.dumps(metadata or {})))
        conn.commit()


def consume_oauth_state(state: str) -> Optional[dict]:
    query = "SELECT provider, email, metadata FROM oauth_states WHERE state=%s;"
    delete = "DELETE FROM oauth_states WHERE state=%s;"
    with get_conn() as conn:
        with conn.cursor() as cursor:
            cursor.execute(query, (state,))
            row = cursor.fetchone()
            if row:
                cursor.execute(delete, (state,))
        conn.commit()
    if not row:
        return None
    return {"provider": row[0], "email": row[1], "metadata": row[2] or {}}


def upsert_integration(provider: str, email: str, token_path: str, metadata: Optional[dict] = None) -> None:
    from uuid import uuid4

    query = '''
        INSERT INTO integrations (id, provider, email, token_path, metadata)
        VALUES (%s, %s, %s, %s, %s)
        ON CONFLICT (provider, email) DO UPDATE SET
            token_path=EXCLUDED.token_path,
            metadata=EXCLUDED.metadata,
            updated_at=NOW();
    '''
    with get_conn() as conn:
        with conn.cursor() as cursor:
            cursor.execute(query, (str(uuid4()), provider, email, token_path, json.dumps(metadata or {})))
        conn.commit()


def get_integration(provider: str, email: str) -> Optional[dict]:
    query = '''
        SELECT provider, email, token_path, created_at, updated_at, last_synced_at, metadata
        FROM integrations
        WHERE provider=%s AND email=%s;
    '''
    with get_conn() as conn:
        with conn.cursor() as cursor:
            cursor.execute(query, (provider, email))
            row = cursor.fetchone()
    if not row:
        return None
    return {
        "provider": row[0],
        "email": row[1],
        "token_path": row[2],
        "created_at": row[3],
        "updated_at": row[4],
        "last_synced_at": row[5],
        "metadata": row[6] or {},
    }


def delete_integration(provider: str, email: str) -> None:
    query = '''
        DELETE FROM integrations
        WHERE provider=%s AND email=%s;
    '''
    with get_conn() as conn:
        with conn.cursor() as cursor:
            cursor.execute(query, (provider, email))
        conn.commit()


def update_integration_sync(provider: str, email: str, last_synced_at, metadata: Optional[dict] = None) -> None:
    query = '''
        UPDATE integrations
        SET last_synced_at=%s,
            metadata=%s,
            updated_at=NOW()
        WHERE provider=%s AND email=%s;
    '''
    with get_conn() as conn:
        with conn.cursor() as cursor:
            cursor.execute(query, (last_synced_at, json.dumps(metadata or {}), provider, email))
        conn.commit()


def create_agent_run(status: str, input_payload: Optional[dict] = None) -> str:
    from uuid import uuid4

    run_id = str(uuid4())
    query = '''
        INSERT INTO agent_runs (id, status, input)
        VALUES (%s, %s, %s);
    '''
    with get_conn() as conn:
        with conn.cursor() as cursor:
            cursor.execute(query, (run_id, status, json.dumps(input_payload or {})))
        conn.commit()
    return run_id


def update_agent_run(run_id: str, status: str, output_payload: Optional[dict] = None) -> None:
    query = '''
        UPDATE agent_runs
        SET status=%s,
            output=%s
        WHERE id=%s;
    '''
    with get_conn() as conn:
        with conn.cursor() as cursor:
            cursor.execute(query, (status, json.dumps(output_payload or {}), run_id))
        conn.commit()


def append_agent_log(run_id: str, level: str, message: str, data: Optional[dict] = None) -> None:
    query = '''
        INSERT INTO agent_run_logs (run_id, level, message, data)
        VALUES (%s, %s, %s, %s);
    '''
    with get_conn() as conn:
        with conn.cursor() as cursor:
            cursor.execute(query, (run_id, level, message, json.dumps(data or {}, default=str)))
        conn.commit()


def get_agent_run(run_id: str) -> Optional[dict]:
    query = "SELECT id, created_at, status, input, output FROM agent_runs WHERE id=%s;"
    with get_conn() as conn:
        with conn.cursor() as cursor:
            cursor.execute(query, (run_id,))
            row = cursor.fetchone()
    if not row:
        return None
    return {
        "id": str(row[0]),
        "created_at": row[1],
        "status": row[2],
        "input": row[3] or {},
        "output": row[4] or {},
    }


def list_agent_runs(limit: int = 25) -> list[dict]:
    query = '''
        SELECT id, created_at, status
        FROM agent_runs
        ORDER BY created_at DESC
        LIMIT %s;
    '''
    with get_conn() as conn:
        with conn.cursor() as cursor:
            cursor.execute(query, (limit,))
            rows = cursor.fetchall()
    return [{"id": str(r[0]), "created_at": r[1], "status": r[2]} for r in rows]


def list_agent_runs_for_email(email: str, limit: int = 25) -> list[dict]:
    query = '''
        SELECT id, created_at, status
        FROM agent_runs
        WHERE (input->>'email')=%s
        ORDER BY created_at DESC
        LIMIT %s;
    '''
    with get_conn() as conn:
        with conn.cursor() as cursor:
            cursor.execute(query, (email, limit))
            rows = cursor.fetchall()
    return [{"id": str(r[0]), "created_at": r[1], "status": r[2]} for r in rows]


def list_agent_runs_detailed_for_email(email: str, limit: int = 50) -> list[dict]:
    q_limit = max(1, min(int(limit), 500))
    query = '''
        SELECT id, created_at, status, input, output
        FROM agent_runs
        WHERE (input->>'email')=%s
        ORDER BY created_at DESC
        LIMIT %s;
    '''
    with get_conn() as conn:
        with conn.cursor() as cursor:
            cursor.execute(query, (email, q_limit))
            rows = cursor.fetchall()
    out = []
    for r in rows:
        inp = r[3] or {}
        outp = r[4] or {}
        top = outp.get("top_feature") if isinstance(outp, dict) else {}
        if not isinstance(top, dict):
            top = {}
        out.append(
            {
                "id": str(r[0]),
                "created_at": r[1],
                "status": r[2],
                "email_provider": (inp.get("email_provider") if isinstance(inp, dict) else None) or "auto",
                "security_mode": (inp.get("security_mode") if isinstance(inp, dict) else None) or "mode2",
                "trigger_type": (inp.get("trigger_type") if isinstance(inp, dict) else None) or "manual",
                "trigger_reason": (inp.get("trigger_reason") if isinstance(inp, dict) else None) or "",
                "fresh_feedback_count": (inp.get("fresh_feedback_count_hint") if isinstance(inp, dict) else None),
                "top_feature_title": top.get("title"),
                "top_feature_score": top.get("score"),
                "pr_url": outp.get("pr_url") if isinstance(outp, dict) else None,
            }
        )
    return out


def count_agent_runs_for_email_by_status(email: str) -> dict[str, int]:
    query = '''
        SELECT status, COUNT(*)
        FROM agent_runs
        WHERE (input->>'email')=%s
        GROUP BY status;
    '''
    with get_conn() as conn:
        with conn.cursor() as cursor:
            cursor.execute(query, (email,))
            rows = cursor.fetchall()
    out: dict[str, int] = {}
    for status, count in rows:
        out[str(status)] = int(count)
    return out


def count_agent_runs_created_since(since: datetime) -> int:
    query = '''
        SELECT COUNT(*)
        FROM agent_runs
        WHERE created_at >= %s;
    '''
    with get_conn() as conn:
        with conn.cursor() as cursor:
            cursor.execute(query, (since,))
            row = cursor.fetchone()
    return int(row[0] if row else 0)


def has_running_agent_run_for_email(email: str) -> bool:
    reap_stale_running_agent_runs_for_email(email)
    query = '''
        SELECT 1
        FROM agent_runs
        WHERE (input->>'email')=%s AND status='running'
        LIMIT 1;
    '''
    with get_conn() as conn:
        with conn.cursor() as cursor:
            cursor.execute(query, (email,))
            row = cursor.fetchone()
    return bool(row)


def get_running_agent_run_id_for_email(email: str) -> Optional[str]:
    reap_stale_running_agent_runs_for_email(email)
    query = '''
        SELECT id
        FROM agent_runs
        WHERE (input->>'email')=%s AND status='running'
        ORDER BY created_at DESC
        LIMIT 1;
    '''
    with get_conn() as conn:
        with conn.cursor() as cursor:
            cursor.execute(query, (email,))
            row = cursor.fetchone()
    if not row:
        return None
    return str(row[0])


def reap_stale_running_agent_runs_for_email(email: str, stale_minutes: Optional[int] = None) -> list[str]:
    return reap_stale_running_agent_runs(email=email, stale_minutes=stale_minutes, limit=50)


def reap_stale_running_agent_runs(
    email: Optional[str] = None,
    stale_minutes: Optional[int] = None,
    limit: int = 200,
) -> list[str]:
    timeout_minutes = max(5, int(stale_minutes or getattr(settings, "AGENT_RUN_STALE_MINUTES", 120)))
    q_limit = max(1, min(int(limit or 200), 1000))
    where_email = "AND (r.input->>'email')=%s" if email else ""
    query = f'''
        WITH last_logs AS (
            SELECT run_id, MAX(created_at) AS last_log_at
            FROM agent_run_logs
            GROUP BY run_id
        ),
        stale AS (
            SELECT r.id
            FROM agent_runs r
            LEFT JOIN last_logs l ON l.run_id = r.id
            WHERE r.status='running'
              {where_email}
              AND COALESCE(l.last_log_at, r.created_at) < NOW() - (%s || ' minutes')::interval
            ORDER BY COALESCE(l.last_log_at, r.created_at) ASC
            LIMIT %s
        )
        UPDATE agent_runs r
        SET status='failed'
        FROM stale s
        WHERE r.id = s.id
        RETURNING r.id;
    '''
    params: list[object] = []
    if email:
        params.append(email)
    params.extend([str(timeout_minutes), q_limit])
    with get_conn() as conn:
        with conn.cursor() as cursor:
            cursor.execute(query, tuple(params))
            rows = cursor.fetchall()
        conn.commit()
    run_ids = [str(r[0]) for r in rows]
    for run_id in run_ids:
        try:
            append_agent_log(
                run_id,
                "warn",
                "Run auto-marked failed as stale",
                {"reason": "stale_timeout", "stale_timeout_minutes": timeout_minutes},
            )
        except Exception:
            pass
    return run_ids


def fetch_agent_logs(run_id: str, after_id: int = 0, limit: int = 200) -> list[dict]:
    query = '''
        SELECT id, created_at, level, message, data
        FROM agent_run_logs
        WHERE run_id=%s AND id>%s
        ORDER BY id ASC
        LIMIT %s;
    '''
    with get_conn() as conn:
        with conn.cursor() as cursor:
            cursor.execute(query, (run_id, after_id, limit))
            rows = cursor.fetchall()
    out = []
    for r in rows:
        out.append(
            {
                "id": int(r[0]),
                "created_at": r[1],
                "level": r[2],
                "message": r[3],
                "data": r[4] or {},
            }
        )
    return out


def append_autopilot_event(email: str, level: str, event_type: str, message: str, data: Optional[dict] = None) -> None:
    query = '''
        INSERT INTO autopilot_events (email, level, event_type, message, data)
        VALUES (%s, %s, %s, %s, %s);
    '''
    with get_conn() as conn:
        with conn.cursor() as cursor:
            cursor.execute(
                query,
                (
                    email,
                    level,
                    event_type,
                    message,
                    json.dumps(data or {}, default=str),
                ),
            )
        conn.commit()


def list_autopilot_events(email: str, after_id: int = 0, limit: int = 100) -> list[dict]:
    q_limit = max(1, min(int(limit or 100), 500))
    query = '''
        SELECT id, created_at, level, event_type, message, data
        FROM autopilot_events
        WHERE email=%s AND id>%s
        ORDER BY id ASC
        LIMIT %s;
    '''
    with get_conn() as conn:
        with conn.cursor() as cursor:
            cursor.execute(query, (email, int(after_id or 0), q_limit))
            rows = cursor.fetchall()
    out = []
    for row in rows:
        out.append(
            {
                "id": int(row[0]),
                "created_at": row[1],
                "level": row[2],
                "event_type": row[3],
                "message": row[4],
                "data": row[5] or {},
            }
        )
    return out


def upsert_autopilot_profile(
    email: str,
    *,
    enabled: bool,
    mode: str,
    interval_minutes: int,
    min_new_feedback: int,
    email_provider: str,
    max_items: int,
    query: str,
    security_mode: Optional[str],
    analyze_params: Optional[dict],
    metadata: Optional[dict] = None,
) -> dict:
    query_sql = '''
        INSERT INTO autopilot_profiles (
            email, enabled, mode, interval_minutes, min_new_feedback, email_provider,
            max_items, query, security_mode, analyze_params, metadata, next_check_at
        )
        VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, NOW())
        ON CONFLICT (email) DO UPDATE SET
            enabled=EXCLUDED.enabled,
            mode=EXCLUDED.mode,
            interval_minutes=EXCLUDED.interval_minutes,
            min_new_feedback=EXCLUDED.min_new_feedback,
            email_provider=EXCLUDED.email_provider,
            max_items=EXCLUDED.max_items,
            query=EXCLUDED.query,
            security_mode=EXCLUDED.security_mode,
            analyze_params=EXCLUDED.analyze_params,
            metadata=COALESCE(EXCLUDED.metadata, autopilot_profiles.metadata),
            updated_at=NOW(),
            next_check_at=CASE
                WHEN EXCLUDED.enabled THEN COALESCE(autopilot_profiles.next_check_at, NOW())
                ELSE NULL
            END
        RETURNING
            email, enabled, mode, interval_minutes, min_new_feedback, email_provider,
            max_items, query, security_mode, analyze_params,
            last_checked_at, next_check_at, last_triggered_at, last_error,
            last_seen_feedback_ids, last_seen_signature, metadata, created_at, updated_at;
    '''
    with get_conn() as conn:
        with conn.cursor() as cursor:
            cursor.execute(
                query_sql,
                (
                    email,
                    bool(enabled),
                    mode,
                    int(interval_minutes),
                    int(min_new_feedback),
                    email_provider,
                    int(max_items),
                    query or "",
                    security_mode,
                    json.dumps(analyze_params or {}),
                    json.dumps(metadata or {}),
                ),
            )
            row = cursor.fetchone()
        conn.commit()
    return _autopilot_row_to_dict(row)


def get_autopilot_profile(email: str) -> Optional[dict]:
    query = '''
        SELECT
            email, enabled, mode, interval_minutes, min_new_feedback, email_provider,
            max_items, query, security_mode, analyze_params,
            last_checked_at, next_check_at, last_triggered_at, last_error,
            last_seen_feedback_ids, last_seen_signature, metadata, created_at, updated_at
        FROM autopilot_profiles
        WHERE email=%s
        LIMIT 1;
    '''
    with get_conn() as conn:
        with conn.cursor() as cursor:
            cursor.execute(query, (email,))
            row = cursor.fetchone()
    if not row:
        return None
    return _autopilot_row_to_dict(row)


def _autopilot_row_to_dict(row) -> dict:
    return {
        "email": row[0],
        "enabled": bool(row[1]),
        "mode": row[2],
        "interval_minutes": int(row[3] or 30),
        "min_new_feedback": int(row[4] or 1),
        "email_provider": row[5] or "auto",
        "max_items": int(row[6] or 200),
        "query": row[7] or "",
        "security_mode": row[8],
        "analyze_params": row[9] or {},
        "last_checked_at": row[10],
        "next_check_at": row[11],
        "last_triggered_at": row[12],
        "last_error": row[13],
        "last_seen_feedback_ids": row[14] or [],
        "last_seen_signature": row[15] or "",
        "metadata": row[16] or {},
        "created_at": row[17],
        "updated_at": row[18],
    }


def list_due_autopilot_profiles(limit: int = 20) -> list[dict]:
    q_limit = max(1, min(int(limit), 200))
    query = '''
        SELECT
            email, enabled, mode, interval_minutes, min_new_feedback, email_provider,
            max_items, query, security_mode, analyze_params,
            last_checked_at, next_check_at, last_triggered_at, last_error,
            last_seen_feedback_ids, last_seen_signature, metadata, created_at, updated_at
        FROM autopilot_profiles
        WHERE enabled=TRUE
          AND (next_check_at IS NULL OR next_check_at <= NOW())
        ORDER BY COALESCE(next_check_at, created_at) ASC
        LIMIT %s;
    '''
    with get_conn() as conn:
        with conn.cursor() as cursor:
            cursor.execute(query, (q_limit,))
            rows = cursor.fetchall()
    return [_autopilot_row_to_dict(r) for r in rows]


def touch_autopilot_check(
    email: str,
    *,
    interval_minutes: int,
    mark_checked: bool = True,
    last_error: Optional[str] = None,
    last_seen_feedback_ids: Optional[list[str]] = None,
    last_seen_signature: Optional[str] = None,
    last_triggered: bool = False,
    metadata: Optional[dict] = None,
) -> None:
    query = '''
        UPDATE autopilot_profiles
        SET last_checked_at=CASE WHEN %s THEN NOW() ELSE last_checked_at END,
            next_check_at=NOW() + (%s || ' minutes')::interval,
            last_error=%s,
            last_seen_feedback_ids=COALESCE(%s, last_seen_feedback_ids),
            last_seen_signature=COALESCE(%s, last_seen_signature),
            last_triggered_at=CASE WHEN %s THEN NOW() ELSE last_triggered_at END,
            metadata=COALESCE(%s, metadata),
            updated_at=NOW()
        WHERE email=%s;
    '''
    with get_conn() as conn:
        with conn.cursor() as cursor:
            cursor.execute(
                query,
                (
                    bool(mark_checked),
                    str(max(1, int(interval_minutes))),
                    last_error,
                    json.dumps(last_seen_feedback_ids) if last_seen_feedback_ids is not None else None,
                    last_seen_signature,
                    bool(last_triggered),
                    json.dumps(metadata) if metadata is not None else None,
                    email,
                ),
            )
        conn.commit()


def list_connected_integrations_for_email(email: str) -> list[dict]:
    query = '''
        SELECT provider, email, token_path, created_at, updated_at, last_synced_at, metadata
        FROM integrations
        WHERE email=%s
        ORDER BY provider ASC;
    '''
    with get_conn() as conn:
        with conn.cursor() as cursor:
            cursor.execute(query, (email,))
            rows = cursor.fetchall()
    out = []
    for row in rows:
        out.append(
            {
                "provider": row[0],
                "email": row[1],
                "token_path": row[2],
                "created_at": row[3],
                "updated_at": row[4],
                "last_synced_at": row[5],
                "metadata": row[6] or {},
            }
        )
    return out


def upsert_agent_artifact(run_id: str, kind: str, payload: dict) -> str:
    from uuid import uuid4

    artifact_id = str(uuid4())
    query = '''
        INSERT INTO agent_run_artifacts (id, run_id, kind, payload)
        VALUES (%s, %s, %s, %s);
    '''
    with get_conn() as conn:
        with conn.cursor() as cursor:
            cursor.execute(query, (artifact_id, run_id, kind, json.dumps(payload)))
        conn.commit()
    return artifact_id


def get_latest_agent_artifact(run_id: str, kind: str) -> Optional[dict]:
    query = '''
        SELECT id, created_at, payload
        FROM agent_run_artifacts
        WHERE run_id=%s AND kind=%s
        ORDER BY created_at DESC
        LIMIT 1;
    '''
    with get_conn() as conn:
        with conn.cursor() as cursor:
            cursor.execute(query, (run_id, kind))
            row = cursor.fetchone()
    if not row:
        return None
    return {"id": str(row[0]), "created_at": row[1], "payload": row[2] or {}}


def get_latest_agent_artifact_like(run_id: str, kind_like: str) -> Optional[dict]:
    """
    Fetch the latest artifact where kind matches a SQL LIKE pattern, e.g. "verification_attempt_%".
    """
    query = '''
        SELECT id, created_at, kind, payload
        FROM agent_run_artifacts
        WHERE run_id=%s AND kind LIKE %s
        ORDER BY created_at DESC
        LIMIT 1;
    '''
    with get_conn() as conn:
        with conn.cursor() as cursor:
            cursor.execute(query, (run_id, kind_like))
            row = cursor.fetchone()
    if not row:
        return None
    return {"id": str(row[0]), "created_at": row[1], "kind": row[2], "payload": row[3] or {}}


def upsert_agent_run_share(run_id: str, snapshot: dict, is_public: bool = False) -> dict:
    from uuid import uuid4

    share_id = str(uuid4())
    token = secrets.token_urlsafe(12)
    query = '''
        INSERT INTO agent_run_shares (id, run_id, token, is_public, snapshot)
        VALUES (%s, %s, %s, %s, %s)
        ON CONFLICT (run_id) DO UPDATE SET
            updated_at=NOW(),
            snapshot=EXCLUDED.snapshot,
            is_public=CASE
                WHEN EXCLUDED.is_public THEN TRUE
                ELSE agent_run_shares.is_public
            END
        RETURNING id, run_id, token, created_at, updated_at, is_public, snapshot;
    '''
    with get_conn() as conn:
        with conn.cursor() as cursor:
            cursor.execute(
                query,
                (share_id, run_id, token, bool(is_public), json.dumps(snapshot or {}, default=str)),
            )
            row = cursor.fetchone()
        conn.commit()
    return {
        "id": str(row[0]),
        "run_id": str(row[1]),
        "token": row[2],
        "created_at": row[3],
        "updated_at": row[4],
        "is_public": bool(row[5]),
        "snapshot": row[6] or {},
    }


def get_agent_run_share_by_run(run_id: str) -> Optional[dict]:
    query = '''
        SELECT id, run_id, token, created_at, updated_at, is_public, snapshot
        FROM agent_run_shares
        WHERE run_id=%s
        LIMIT 1;
    '''
    with get_conn() as conn:
        with conn.cursor() as cursor:
            cursor.execute(query, (run_id,))
            row = cursor.fetchone()
    if not row:
        return None
    return {
        "id": str(row[0]),
        "run_id": str(row[1]),
        "token": row[2],
        "created_at": row[3],
        "updated_at": row[4],
        "is_public": bool(row[5]),
        "snapshot": row[6] or {},
    }


def get_agent_run_share_by_token(token: str) -> Optional[dict]:
    query = '''
        SELECT id, run_id, token, created_at, updated_at, is_public, snapshot
        FROM agent_run_shares
        WHERE token=%s
        LIMIT 1;
    '''
    with get_conn() as conn:
        with conn.cursor() as cursor:
            cursor.execute(query, (token,))
            row = cursor.fetchone()
    if not row:
        return None
    return {
        "id": str(row[0]),
        "run_id": str(row[1]),
        "token": row[2],
        "created_at": row[3],
        "updated_at": row[4],
        "is_public": bool(row[5]),
        "snapshot": row[6] or {},
    }


def set_agent_run_share_public(run_id: str, is_public: bool) -> Optional[dict]:
    query = '''
        UPDATE agent_run_shares
        SET is_public=%s,
            updated_at=NOW()
        WHERE run_id=%s
        RETURNING id, run_id, token, created_at, updated_at, is_public, snapshot;
    '''
    with get_conn() as conn:
        with conn.cursor() as cursor:
            cursor.execute(query, (bool(is_public), run_id))
            row = cursor.fetchone()
        conn.commit()
    if not row:
        return None
    return {
        "id": str(row[0]),
        "run_id": str(row[1]),
        "token": row[2],
        "created_at": row[3],
        "updated_at": row[4],
        "is_public": bool(row[5]),
        "snapshot": row[6] or {},
    }


def list_public_agent_run_shares(limit: int = 10) -> list[dict]:
    q_limit = max(1, min(int(limit), 50))
    query = '''
        SELECT id, run_id, token, created_at, updated_at, is_public, snapshot
        FROM agent_run_shares
        WHERE is_public=TRUE
        ORDER BY updated_at DESC
        LIMIT %s;
    '''
    with get_conn() as conn:
        with conn.cursor() as cursor:
            cursor.execute(query, (q_limit,))
            rows = cursor.fetchall()
    out = []
    for row in rows:
        out.append(
            {
                "id": str(row[0]),
                "run_id": str(row[1]),
                "token": row[2],
                "created_at": row[3],
                "updated_at": row[4],
                "is_public": bool(row[5]),
                "snapshot": row[6] or {},
            }
        )
    return out


def upsert_security_profile(email: str, mode: str, metadata: Optional[dict] = None) -> dict:
    query = '''
        INSERT INTO security_profiles (email, mode, metadata)
        VALUES (%s, %s, %s)
        ON CONFLICT (email) DO UPDATE SET
            mode=EXCLUDED.mode,
            metadata=EXCLUDED.metadata,
            updated_at=NOW()
        RETURNING email, mode, created_at, updated_at, metadata;
    '''
    with get_conn() as conn:
        with conn.cursor() as cursor:
            cursor.execute(query, (email, mode, json.dumps(metadata or {})))
            row = cursor.fetchone()
        conn.commit()
    return {
        "email": row[0],
        "mode": row[1],
        "created_at": row[2],
        "updated_at": row[3],
        "metadata": row[4] or {},
    }


def get_security_profile(email: str) -> Optional[dict]:
    query = '''
        SELECT email, mode, created_at, updated_at, metadata
        FROM security_profiles
        WHERE email=%s
        LIMIT 1;
    '''
    with get_conn() as conn:
        with conn.cursor() as cursor:
            cursor.execute(query, (email,))
            row = cursor.fetchone()
    if not row:
        return None
    return {
        "email": row[0],
        "mode": row[1],
        "created_at": row[2],
        "updated_at": row[3],
        "metadata": row[4] or {},
    }


def append_security_audit_event(
    action: str,
    outcome: str,
    email: Optional[str] = None,
    run_id: Optional[str] = None,
    details: Optional[dict] = None,
) -> int:
    query = '''
        INSERT INTO security_audit_events (email, run_id, action, outcome, details)
        VALUES (%s, %s, %s, %s, %s)
        RETURNING id;
    '''
    with get_conn() as conn:
        with conn.cursor() as cursor:
            cursor.execute(query, (email, run_id, action, outcome, json.dumps(details or {}, default=str)))
            row = cursor.fetchone()
        conn.commit()
    return int(row[0])


def list_security_audit_events(
    email: Optional[str] = None,
    run_id: Optional[str] = None,
    limit: int = 200,
) -> list[dict]:
    where = []
    params = []
    if email:
        where.append("email=%s")
        params.append(email)
    if run_id:
        where.append("run_id=%s")
        params.append(run_id)
    clause = ("WHERE " + " AND ".join(where)) if where else ""
    q_limit = max(1, min(int(limit), 1000))
    query = f'''
        SELECT id, created_at, email, run_id, action, outcome, details
        FROM security_audit_events
        {clause}
        ORDER BY created_at DESC
        LIMIT %s;
    '''
    params.append(q_limit)
    with get_conn() as conn:
        with conn.cursor() as cursor:
            cursor.execute(query, tuple(params))
            rows = cursor.fetchall()
    out = []
    for row in rows:
        out.append(
            {
                "id": int(row[0]),
                "created_at": row[1],
                "email": row[2],
                "run_id": str(row[3]) if row[3] else None,
                "action": row[4],
                "outcome": row[5],
                "details": row[6] or {},
            }
        )
    return out


def create_pr_approval(run_id: str, approved_by_email: str, ttl_minutes: int = 20) -> dict:
    from uuid import uuid4

    approval_id = str(uuid4())
    token = secrets.token_urlsafe(24)
    expires_at = datetime.now(timezone.utc) + timedelta(minutes=max(1, int(ttl_minutes)))
    query = '''
        INSERT INTO agent_run_pr_approvals (id, run_id, token, approved_by_email, expires_at)
        VALUES (%s, %s, %s, %s, %s)
        RETURNING id, run_id, token, approved_by_email, created_at, expires_at, consumed_at;
    '''
    with get_conn() as conn:
        with conn.cursor() as cursor:
            cursor.execute(query, (approval_id, run_id, token, approved_by_email, expires_at))
            row = cursor.fetchone()
        conn.commit()
    return {
        "id": str(row[0]),
        "run_id": str(row[1]),
        "token": row[2],
        "approved_by_email": row[3],
        "created_at": row[4],
        "expires_at": row[5],
        "consumed_at": row[6],
    }


def consume_pr_approval(run_id: str, token: str) -> Optional[dict]:
    query = '''
        UPDATE agent_run_pr_approvals
        SET consumed_at=NOW()
        WHERE run_id=%s
          AND token=%s
          AND consumed_at IS NULL
          AND expires_at > NOW()
        RETURNING id, run_id, token, approved_by_email, created_at, expires_at, consumed_at;
    '''
    with get_conn() as conn:
        with conn.cursor() as cursor:
            cursor.execute(query, (run_id, token))
            row = cursor.fetchone()
        conn.commit()
    if not row:
        return None
    return {
        "id": str(row[0]),
        "run_id": str(row[1]),
        "token": row[2],
        "approved_by_email": row[3],
        "created_at": row[4],
        "expires_at": row[5],
        "consumed_at": row[6],
    }
