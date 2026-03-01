-- pgvector is optional (Railway Postgres often does not ship with it).
-- We try to enable it, but fall back to plain float arrays if unavailable.
DO $$
BEGIN
    BEGIN
        CREATE EXTENSION IF NOT EXISTS vector;
    EXCEPTION WHEN OTHERS THEN
        -- ignore: extension not available
        NULL;
    END;
END $$;

CREATE TABLE IF NOT EXISTS feedback_items (
    id UUID PRIMARY KEY,
    source TEXT NOT NULL,
    source_id TEXT NOT NULL,
    text TEXT NOT NULL,
    author TEXT,
    timestamp TIMESTAMP,
    metadata JSONB
);

-- Best-effort dedupe so we can enforce stable identity on (source, source_id).
WITH ranked AS (
    SELECT
        ctid,
        source,
        source_id,
        row_number() OVER (
            PARTITION BY source, source_id
            ORDER BY timestamp DESC NULLS LAST
        ) AS rn
    FROM feedback_items
)
DELETE FROM feedback_items f
USING ranked r
WHERE f.ctid = r.ctid
  AND r.rn > 1;

CREATE UNIQUE INDEX IF NOT EXISTS feedback_items_source_sourceid_idx
    ON feedback_items (source, source_id);

DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM pg_extension WHERE extname = 'vector') THEN
        EXECUTE '
            CREATE TABLE IF NOT EXISTS feedback_embeddings (
                feedback_id UUID PRIMARY KEY REFERENCES feedback_items(id) ON DELETE CASCADE,
                embedding VECTOR(1536)
            );
        ';
    ELSE
        EXECUTE '
            CREATE TABLE IF NOT EXISTS feedback_embeddings (
                feedback_id UUID PRIMARY KEY REFERENCES feedback_items(id) ON DELETE CASCADE,
                embedding DOUBLE PRECISION[]
            );
        ';
    END IF;
END $$;

CREATE TABLE IF NOT EXISTS analysis_runs (
    id UUID PRIMARY KEY,
    created_at TIMESTAMP DEFAULT NOW(),
    params JSONB,
    status TEXT
);

DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM pg_extension WHERE extname = 'vector') THEN
        EXECUTE '
            CREATE TABLE IF NOT EXISTS clusters (
                id UUID PRIMARY KEY,
                run_id UUID REFERENCES analysis_runs(id) ON DELETE CASCADE,
                label TEXT,
                summary TEXT,
                size INT,
                centroid_embedding VECTOR(1536)
            );
        ';
    ELSE
        EXECUTE '
            CREATE TABLE IF NOT EXISTS clusters (
                id UUID PRIMARY KEY,
                run_id UUID REFERENCES analysis_runs(id) ON DELETE CASCADE,
                label TEXT,
                summary TEXT,
                size INT,
                centroid_embedding DOUBLE PRECISION[]
            );
        ';
    END IF;
END $$;

CREATE TABLE IF NOT EXISTS cluster_members (
    cluster_id UUID REFERENCES clusters(id) ON DELETE CASCADE,
    feedback_id UUID REFERENCES feedback_items(id) ON DELETE CASCADE,
    similarity FLOAT
);

CREATE TABLE IF NOT EXISTS feature_proposals (
    id UUID PRIMARY KEY,
    run_id UUID REFERENCES analysis_runs(id) ON DELETE CASCADE,
    title TEXT,
    rationale TEXT,
    tasks JSONB,
    score FLOAT,
    evidence JSONB,
    judge JSONB,
    deliberation JSONB
);

ALTER TABLE feature_proposals
    ADD COLUMN IF NOT EXISTS judge JSONB;
ALTER TABLE feature_proposals
    ADD COLUMN IF NOT EXISTS deliberation JSONB;

-- OAuth / integrations
CREATE TABLE IF NOT EXISTS oauth_states (
    state TEXT PRIMARY KEY,
    provider TEXT NOT NULL,
    email TEXT NOT NULL,
    created_at TIMESTAMP DEFAULT NOW(),
    metadata JSONB
);

ALTER TABLE oauth_states
    ADD COLUMN IF NOT EXISTS metadata JSONB;

CREATE TABLE IF NOT EXISTS integrations (
    id UUID PRIMARY KEY,
    provider TEXT NOT NULL,
    email TEXT NOT NULL,
    token_path TEXT NOT NULL,
    created_at TIMESTAMP DEFAULT NOW(),
    updated_at TIMESTAMP DEFAULT NOW(),
    last_synced_at TIMESTAMP,
    metadata JSONB
);

CREATE UNIQUE INDEX IF NOT EXISTS integrations_provider_email_idx
    ON integrations (provider, email);

-- Autopilot (background sync + agent triggers)
CREATE TABLE IF NOT EXISTS autopilot_profiles (
    email TEXT PRIMARY KEY,
    enabled BOOLEAN NOT NULL DEFAULT FALSE,
    mode TEXT NOT NULL DEFAULT 'scheduled', -- scheduled | event_driven
    interval_minutes INTEGER NOT NULL DEFAULT 30,
    min_new_feedback INTEGER NOT NULL DEFAULT 1,
    email_provider TEXT NOT NULL DEFAULT 'auto', -- auto | gmail | outlook
    max_items INTEGER NOT NULL DEFAULT 200,
    query TEXT DEFAULT '',
    security_mode TEXT,
    analyze_params JSONB,
    last_checked_at TIMESTAMP,
    next_check_at TIMESTAMP,
    last_triggered_at TIMESTAMP,
    last_error TEXT,
    last_seen_feedback_ids JSONB,
    last_seen_signature TEXT,
    metadata JSONB,
    created_at TIMESTAMP DEFAULT NOW(),
    updated_at TIMESTAMP DEFAULT NOW()
);

ALTER TABLE autopilot_profiles
    ADD COLUMN IF NOT EXISTS enabled BOOLEAN NOT NULL DEFAULT FALSE;
ALTER TABLE autopilot_profiles
    ADD COLUMN IF NOT EXISTS mode TEXT NOT NULL DEFAULT 'scheduled';
ALTER TABLE autopilot_profiles
    ADD COLUMN IF NOT EXISTS interval_minutes INTEGER NOT NULL DEFAULT 30;
ALTER TABLE autopilot_profiles
    ADD COLUMN IF NOT EXISTS min_new_feedback INTEGER NOT NULL DEFAULT 1;
ALTER TABLE autopilot_profiles
    ADD COLUMN IF NOT EXISTS email_provider TEXT NOT NULL DEFAULT 'auto';
ALTER TABLE autopilot_profiles
    ADD COLUMN IF NOT EXISTS max_items INTEGER NOT NULL DEFAULT 200;
ALTER TABLE autopilot_profiles
    ADD COLUMN IF NOT EXISTS query TEXT DEFAULT '';
ALTER TABLE autopilot_profiles
    ADD COLUMN IF NOT EXISTS security_mode TEXT;
ALTER TABLE autopilot_profiles
    ADD COLUMN IF NOT EXISTS analyze_params JSONB;
ALTER TABLE autopilot_profiles
    ADD COLUMN IF NOT EXISTS last_checked_at TIMESTAMP;
ALTER TABLE autopilot_profiles
    ADD COLUMN IF NOT EXISTS next_check_at TIMESTAMP;
ALTER TABLE autopilot_profiles
    ADD COLUMN IF NOT EXISTS last_triggered_at TIMESTAMP;
ALTER TABLE autopilot_profiles
    ADD COLUMN IF NOT EXISTS last_error TEXT;
ALTER TABLE autopilot_profiles
    ADD COLUMN IF NOT EXISTS last_seen_feedback_ids JSONB;
ALTER TABLE autopilot_profiles
    ADD COLUMN IF NOT EXISTS last_seen_signature TEXT;
ALTER TABLE autopilot_profiles
    ADD COLUMN IF NOT EXISTS metadata JSONB;
ALTER TABLE autopilot_profiles
    ADD COLUMN IF NOT EXISTS created_at TIMESTAMP DEFAULT NOW();
ALTER TABLE autopilot_profiles
    ADD COLUMN IF NOT EXISTS updated_at TIMESTAMP DEFAULT NOW();

-- Autopilot activity timeline (background checks + decisions + triggers)
CREATE TABLE IF NOT EXISTS autopilot_events (
    id BIGSERIAL PRIMARY KEY,
    email TEXT NOT NULL,
    created_at TIMESTAMP DEFAULT NOW(),
    level TEXT NOT NULL,
    event_type TEXT NOT NULL,
    message TEXT NOT NULL,
    data JSONB
);

CREATE INDEX IF NOT EXISTS autopilot_events_email_id_idx
    ON autopilot_events (email, id DESC);

-- Agent runs (UI + realtime logs)
CREATE TABLE IF NOT EXISTS agent_runs (
    id UUID PRIMARY KEY,
    created_at TIMESTAMP DEFAULT NOW(),
    status TEXT NOT NULL,
    input JSONB,
    output JSONB
);

CREATE TABLE IF NOT EXISTS agent_run_logs (
    id BIGSERIAL PRIMARY KEY,
    run_id UUID REFERENCES agent_runs(id) ON DELETE CASCADE,
    created_at TIMESTAMP DEFAULT NOW(),
    level TEXT NOT NULL,
    message TEXT NOT NULL,
    data JSONB
);

CREATE INDEX IF NOT EXISTS agent_run_logs_run_id_id_idx
    ON agent_run_logs (run_id, id);

CREATE TABLE IF NOT EXISTS agent_run_artifacts (
    id UUID PRIMARY KEY,
    run_id UUID REFERENCES agent_runs(id) ON DELETE CASCADE,
    created_at TIMESTAMP DEFAULT NOW(),
    kind TEXT NOT NULL,
    payload JSONB
);

CREATE INDEX IF NOT EXISTS agent_run_artifacts_run_id_kind_idx
    ON agent_run_artifacts (run_id, kind);

-- Public share links for agent runs (virality layer)
CREATE TABLE IF NOT EXISTS agent_run_shares (
    id UUID PRIMARY KEY,
    run_id UUID UNIQUE REFERENCES agent_runs(id) ON DELETE CASCADE,
    token TEXT UNIQUE NOT NULL,
    created_at TIMESTAMP DEFAULT NOW(),
    updated_at TIMESTAMP DEFAULT NOW(),
    is_public BOOLEAN DEFAULT FALSE,
    snapshot JSONB NOT NULL
);

CREATE INDEX IF NOT EXISTS agent_run_shares_public_updated_idx
    ON agent_run_shares (is_public, updated_at DESC);

-- Security mode profile per identity.
CREATE TABLE IF NOT EXISTS security_profiles (
    email TEXT PRIMARY KEY,
    mode TEXT NOT NULL DEFAULT 'mode2',
    created_at TIMESTAMP DEFAULT NOW(),
    updated_at TIMESTAMP DEFAULT NOW(),
    metadata JSONB
);

-- Immutable-ish audit trail for security-relevant actions.
CREATE TABLE IF NOT EXISTS security_audit_events (
    id BIGSERIAL PRIMARY KEY,
    created_at TIMESTAMP DEFAULT NOW(),
    email TEXT,
    run_id UUID,
    action TEXT NOT NULL,
    outcome TEXT NOT NULL,
    details JSONB
);

CREATE INDEX IF NOT EXISTS security_audit_email_created_idx
    ON security_audit_events (email, created_at DESC);

CREATE INDEX IF NOT EXISTS security_audit_run_created_idx
    ON security_audit_events (run_id, created_at DESC);

-- One-time explicit approvals for PR action in mode2.
CREATE TABLE IF NOT EXISTS agent_run_pr_approvals (
    id UUID PRIMARY KEY,
    run_id UUID REFERENCES agent_runs(id) ON DELETE CASCADE,
    token TEXT UNIQUE NOT NULL,
    approved_by_email TEXT,
    created_at TIMESTAMP DEFAULT NOW(),
    expires_at TIMESTAMP NOT NULL,
    consumed_at TIMESTAMP
);

CREATE INDEX IF NOT EXISTS agent_run_pr_approvals_run_expires_idx
    ON agent_run_pr_approvals (run_id, expires_at DESC);

-- App users + session tokens.
CREATE TABLE IF NOT EXISTS app_users (
    id UUID PRIMARY KEY,
    email TEXT UNIQUE NOT NULL,
    password_hash TEXT NOT NULL,
    name TEXT,
    created_at TIMESTAMP DEFAULT NOW(),
    updated_at TIMESTAMP DEFAULT NOW()
);

ALTER TABLE app_users
    ADD COLUMN IF NOT EXISTS status TEXT DEFAULT 'pending';
ALTER TABLE app_users
    ADD COLUMN IF NOT EXISTS approved_at TIMESTAMP;
ALTER TABLE app_users
    ADD COLUMN IF NOT EXISTS approval_source TEXT;

CREATE TABLE IF NOT EXISTS app_user_sessions (
    id UUID PRIMARY KEY,
    user_id UUID NOT NULL REFERENCES app_users(id) ON DELETE CASCADE,
    token_hash TEXT UNIQUE NOT NULL,
    remember BOOLEAN DEFAULT FALSE,
    created_at TIMESTAMP DEFAULT NOW(),
    expires_at TIMESTAMP NOT NULL,
    last_seen_at TIMESTAMP,
    revoked_at TIMESTAMP
);

CREATE INDEX IF NOT EXISTS app_user_sessions_user_expires_idx
    ON app_user_sessions (user_id, expires_at DESC);
