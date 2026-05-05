import os
from dotenv import load_dotenv

load_dotenv()

def _default_provider() -> str:
    # Default preference order (unless LLM_PROVIDER is set explicitly):
    # OpenRouter -> Gemini (AI Studio) -> Azure OpenAI -> local Ollama.
    if os.getenv("OPENROUTER_API_KEY"):
        return "openrouter"
    if os.getenv("GEMINI_API_KEY"):
        return "gemini"
    if os.getenv("AZURE_OPENAI_API_KEY") and os.getenv("AZURE_OPENAI_ENDPOINT"):
        return "azure"
    return "ollama"


DB_URL = os.getenv("DATABASE_URL") or os.getenv("DB_URL") or ""
DB_HOST = os.getenv("DB_HOST", "localhost")
DB_PORT = int(os.getenv("DB_PORT", "5432"))
DB_NAME = os.getenv("DB_NAME", "decision_engine")
DB_USER = os.getenv("DB_USER", "postgres")
DB_PASSWORD = os.getenv("DB_PASSWORD", "postgres")

LLM_PROVIDER = (os.getenv("LLM_PROVIDER") or _default_provider()).lower()
EMBEDDING_PROVIDER = (os.getenv("EMBEDDING_PROVIDER") or LLM_PROVIDER).lower()

# Ollama (dev/local)
OLLAMA_HOST = os.getenv("OLLAMA_HOST", "http://localhost:11434")
OLLAMA_CHAT_MODEL = os.getenv("OLLAMA_CHAT_MODEL", "deepseek-r1:8b")
# Use an embedding model available in Ollama (often `nomic-embed-text` or `mxbai-embed-large`).
OLLAMA_EMBED_MODEL = os.getenv("OLLAMA_EMBED_MODEL", "nomic-embed-text")
OLLAMA_TIMEOUT_SECONDS = float(os.getenv("OLLAMA_TIMEOUT_SECONDS", "120"))
OLLAMA_FILTER_MODEL = os.getenv("OLLAMA_FILTER_MODEL", "")

# Codegen reliability
CODEGEN_MAX_ATTEMPTS = int(os.getenv("CODEGEN_MAX_ATTEMPTS", "2"))
# Verification reliability
VERIFICATION_AUTO_INSTALL_PY_DEPS = (os.getenv("VERIFICATION_AUTO_INSTALL_PY_DEPS", "1").strip() != "0")
# Run pytest during auto-verification (can require infra like Postgres/Redis).
# Default OFF to avoid false blockers in isolated agent workspaces.
VERIFICATION_RUN_PYTEST = (os.getenv("VERIFICATION_RUN_PYTEST", "0").strip() == "1")
VERIFICATION_AGENT_ENABLED = (os.getenv("VERIFICATION_AGENT_ENABLED", "1").strip() != "0")
VERIFICATION_AGENT_STRICT_MODE = (os.getenv("VERIFICATION_AGENT_STRICT_MODE", "1").strip() != "0")
VERIFICATION_AGENT_FAIL_CONFIDENCE = float(os.getenv("VERIFICATION_AGENT_FAIL_CONFIDENCE", "0.75"))
VERIFICATION_AGENT_MAX_DIFF_CHARS = int(os.getenv("VERIFICATION_AGENT_MAX_DIFF_CHARS", "16000"))
VERIFICATION_MAX_NODE_PROJECTS = int(os.getenv("VERIFICATION_MAX_NODE_PROJECTS", "4"))

# LLM-as-judge scoring/ranking (recommended for robust prioritization)
JUDGE_ENABLED = (os.getenv("JUDGE_ENABLED", "1").strip() != "0")
JUDGE_MAX_CANDIDATES = int(os.getenv("JUDGE_MAX_CANDIDATES", "12"))
JUDGE_NUM_PASSES = int(os.getenv("JUDGE_NUM_PASSES", "1"))
EMAIL_FEEDBACK_FILTER_MAX_BODY_CHARS = int(os.getenv("EMAIL_FEEDBACK_FILTER_MAX_BODY_CHARS", "1800"))

# Gemini (Google AI Studio / Generative Language API)
GEMINI_API_KEY = os.getenv("GEMINI_API_KEY")
GEMINI_HOST = os.getenv("GEMINI_HOST", "https://generativelanguage.googleapis.com")
GEMINI_API_VERSION = os.getenv("GEMINI_API_VERSION", "v1beta")
# General-purpose reasoning / summarization model.
GEMINI_CHAT_MODEL = os.getenv("GEMINI_CHAT_MODEL", "gemini-2.5-flash")
# Strong "judge" model for calibrated scoring/ranking.
GEMINI_JUDGE_MODEL = os.getenv("GEMINI_JUDGE_MODEL", "gemini-2.5-pro")
# Code generation model (can be different from chat model).
# If this model hits quota/429, the runtime falls back to GEMINI_CHAT_MODEL.
GEMINI_CODE_MODEL = os.getenv("GEMINI_CODE_MODEL", "gemini-2.5-pro")
# Embeddings model. We'll request outputDimensionality=EMBEDDING_DIM.
GEMINI_EMBED_MODEL = os.getenv("GEMINI_EMBED_MODEL", "gemini-embedding-001")
GEMINI_TIMEOUT_SECONDS = float(os.getenv("GEMINI_TIMEOUT_SECONDS", "180"))
GEMINI_FILTER_MODEL = os.getenv("GEMINI_FILTER_MODEL", "")
GEMINI_VERIFICATION_MODEL = os.getenv("GEMINI_VERIFICATION_MODEL", "")

# OpenRouter (chat/code/judge)
OPENROUTER_API_KEY = os.getenv("OPENROUTER_API_KEY")
OPENROUTER_BASE_URL = os.getenv("OPENROUTER_BASE_URL", "https://openrouter.ai/api/v1")
OPENROUTER_TIMEOUT_SECONDS = float(os.getenv("OPENROUTER_TIMEOUT_SECONDS", "180"))
OPENROUTER_SITE_URL = os.getenv("OPENROUTER_SITE_URL", "")
OPENROUTER_SITE_NAME = os.getenv("OPENROUTER_SITE_NAME", "")
OPENROUTER_CHAT_MODEL = os.getenv("OPENROUTER_CHAT_MODEL", "openai/gpt-4.1")
OPENROUTER_CODE_MODEL = os.getenv("OPENROUTER_CODE_MODEL", "openai/gpt-5.2-codex")
OPENROUTER_JUDGE_MODEL = os.getenv("OPENROUTER_JUDGE_MODEL", "openai/gpt-4.1")
OPENROUTER_EMBED_MODEL = os.getenv("OPENROUTER_EMBED_MODEL", "openai/text-embedding-3-small")
OPENROUTER_FILTER_MODEL = os.getenv("OPENROUTER_FILTER_MODEL", "")
OPENROUTER_VERIFICATION_MODEL = os.getenv("OPENROUTER_VERIFICATION_MODEL", "openai/gpt-4.1")

AZURE_OPENAI_API_KEY = os.getenv("AZURE_OPENAI_API_KEY")
AZURE_OPENAI_ENDPOINT = os.getenv("AZURE_OPENAI_ENDPOINT")
AZURE_OPENAI_DEFAULT_DEPLOYMENT = os.getenv("AZURE_OPENAI_DEFAULT_DEPLOYMENT", "gpt-4.1")
# Optional: separate deployments for codegen/judging (fallback to DEFAULT_DEPLOYMENT).
AZURE_OPENAI_CODE_DEPLOYMENT = os.getenv("AZURE_OPENAI_CODE_DEPLOYMENT", "")
AZURE_OPENAI_JUDGE_DEPLOYMENT = os.getenv("AZURE_OPENAI_JUDGE_DEPLOYMENT", "")
AZURE_OPENAI_EMBEDDING_DEPLOYMENT = os.getenv("AZURE_OPENAI_EMBEDDING_DEPLOYMENT")
AZURE_OPENAI_API_VERSION = os.getenv("AZURE_OPENAI_API_VERSION", "2024-10-21")
AZURE_OPENAI_FILTER_DEPLOYMENT = os.getenv("AZURE_OPENAI_FILTER_DEPLOYMENT", "")
AZURE_OPENAI_VERIFICATION_DEPLOYMENT = os.getenv("AZURE_OPENAI_VERIFICATION_DEPLOYMENT", "")

SLACK_BOT_TOKEN = os.getenv("SLACK_BOT_TOKEN")
SLACK_CHANNEL_IDS = os.getenv("SLACK_CHANNEL_IDS", "")

GDRIVE_SERVICE_ACCOUNT_JSON = os.getenv("GDRIVE_SERVICE_ACCOUNT_JSON")
GDRIVE_FOLDER_ID = os.getenv("GDRIVE_FOLDER_ID")

# Gmail (email feedback)
GMAIL_OAUTH_CLIENT_SECRET_JSON = os.getenv("GMAIL_OAUTH_CLIENT_SECRET_JSON")
GMAIL_TOKEN_JSON = os.getenv("GMAIL_TOKEN_JSON", "storage/raw/gmail_token.json")
GMAIL_TOKEN_STORE_DIR = os.getenv("GMAIL_TOKEN_STORE_DIR", "storage/raw/gmail_tokens")
GMAIL_USER = os.getenv("GMAIL_USER", "me")
GMAIL_OAUTH_REDIRECT_URI = os.getenv("GMAIL_OAUTH_REDIRECT_URI", "http://localhost:8000/connect/gmail/callback")

# When query is empty, use this broad recall-first query and let the classifier decide.
GMAIL_FEEDBACK_QUERY = os.getenv(
    "GMAIL_FEEDBACK_QUERY",
    "newer_than:3d -category:social -category:promotions -category:updates",
)
GMAIL_FEEDBACK_KEYWORD_QUERY = os.getenv(
    "GMAIL_FEEDBACK_KEYWORD_QUERY",
    "(subject:(feedback OR bug OR issue OR problem OR request OR feature OR suggestion OR upgrade) "
    "OR \"feature request\" OR \"doesn't work\" OR \"does not work\" OR \"wish\" OR \"it would be great\" "
    "OR \"i would want you to\" OR \"please add\" OR \"please change\") "
    "-category:social -category:promotions -category:updates",
)
GMAIL_MULTI_LANE_QUERY_ENABLED = (os.getenv("GMAIL_MULTI_LANE_QUERY_ENABLED", "1").strip() != "0")
GMAIL_QUERY_RAW_FETCH_MULTIPLIER = int(os.getenv("GMAIL_QUERY_RAW_FETCH_MULTIPLIER", "4"))
GMAIL_QUERY_RAW_FETCH_MAX = int(os.getenv("GMAIL_QUERY_RAW_FETCH_MAX", "800"))
GMAIL_LLM_FILTER = (os.getenv("GMAIL_LLM_FILTER", "1").strip() != "0")
GMAIL_MAX_LOOKBACK_DAYS = int(os.getenv("GMAIL_MAX_LOOKBACK_DAYS", "3"))

# Outlook / Microsoft 365 (email feedback)
OUTLOOK_OAUTH_CLIENT_ID = os.getenv("OUTLOOK_OAUTH_CLIENT_ID", "")
OUTLOOK_OAUTH_CLIENT_SECRET = os.getenv("OUTLOOK_OAUTH_CLIENT_SECRET", "")
OUTLOOK_OAUTH_REDIRECT_URI = os.getenv("OUTLOOK_OAUTH_REDIRECT_URI", "http://localhost:8000/connect/outlook/callback")
OUTLOOK_OAUTH_AUTHORITY = os.getenv("OUTLOOK_OAUTH_AUTHORITY", "https://login.microsoftonline.com/common")
OUTLOOK_OAUTH_SCOPES = os.getenv("OUTLOOK_OAUTH_SCOPES", "offline_access openid profile Mail.Read")
OUTLOOK_TOKEN_STORE_DIR = os.getenv("OUTLOOK_TOKEN_STORE_DIR", "storage/raw/outlook_tokens")
OUTLOOK_USER = os.getenv("OUTLOOK_USER", "me")
OUTLOOK_FEEDBACK_QUERY = os.getenv(
    "OUTLOOK_FEEDBACK_QUERY",
    "feedback bug issue problem request feature wish doesn't work does not work",
)
OUTLOOK_LLM_FILTER = (os.getenv("OUTLOOK_LLM_FILTER", "1").strip() != "0")
OUTLOOK_MAX_LOOKBACK_DAYS = int(os.getenv("OUTLOOK_MAX_LOOKBACK_DAYS", "3"))

# Twilio SMS notifications
SMS_NOTIFY_ENABLED = (os.getenv("SMS_NOTIFY_ENABLED", "1").strip() != "0")
TWILIO_ACCOUNT_SID = os.getenv("TWILIO_ACCOUNT_SID", "")
TWILIO_AUTH_TOKEN = os.getenv("TWILIO_AUTH_TOKEN", "")
TWILIO_FROM_NUMBER = os.getenv("TWILIO_FROM_NUMBER", "")
# Comma-separated list of recipient phone numbers (E.164 format, e.g. +12025551234)
TWILIO_TO_NUMBERS = os.getenv("TWILIO_TO_NUMBERS", "")
# ntfy.sh push notifications (instant, no verification needed)
NTFY_TOPIC = os.getenv("NTFY_TOPIC", "")
NTFY_URL = os.getenv("NTFY_URL", "https://ntfy.sh")

API_KEY = os.getenv("API_KEY", "")

EMBEDDING_DIM = int(os.getenv("EMBEDDING_DIM", "1536"))

# Auth/session
AUTH_PASSWORD_MIN_LENGTH = int(os.getenv("AUTH_PASSWORD_MIN_LENGTH", "8"))
AUTH_SESSION_DAYS = int(os.getenv("AUTH_SESSION_DAYS", "7"))
AUTH_SESSION_REMEMBER_DAYS = int(os.getenv("AUTH_SESSION_REMEMBER_DAYS", "30"))
# Comma-separated emails allowed to run the agent/autopilot.
RUN_ACCESS_ALLOWLIST_EMAILS = os.getenv("RUN_ACCESS_ALLOWLIST_EMAILS", "")
# Global safety cap across all users (UTC day). 0 disables the cap.
GLOBAL_AGENT_RUNS_PER_DAY = int(os.getenv("GLOBAL_AGENT_RUNS_PER_DAY", "0"))

# CORS
# Comma-separated list. Example:
# CORS_ALLOW_ORIGINS=https://intent-ui.up.railway.app,https://yourdomain.com
CORS_ALLOW_ORIGINS = os.getenv("CORS_ALLOW_ORIGINS", "http://localhost:3000,http://127.0.0.1:3000")

# UI (optional): used for OAuth callback pages to link back to the frontend.
UI_BASE_URL = os.getenv("UI_BASE_URL", "http://localhost:3000")

# GitHub (agentic PR workflow)
GITHUB_TOKEN_STORE_DIR = os.getenv("GITHUB_TOKEN_STORE_DIR", "storage/raw/github_tokens")
GITHUB_OAUTH_CLIENT_ID = os.getenv("GITHUB_OAUTH_CLIENT_ID", "")
GITHUB_OAUTH_CLIENT_SECRET = os.getenv("GITHUB_OAUTH_CLIENT_SECRET", "")
GITHUB_OAUTH_REDIRECT_URI = os.getenv("GITHUB_OAUTH_REDIRECT_URI", "http://localhost:8000/connect/github/callback")
# Default: full repo access (needed for cloning private repos + pushing branches).
# For public-only MVP you could use "public_repo".
GITHUB_OAUTH_SCOPES = os.getenv("GITHUB_OAUTH_SCOPES", "repo")
AGENT_WORKSPACE_DIR = os.getenv("AGENT_WORKSPACE_DIR", "storage/agent_workspaces")
REPO_INDEX_CACHE_DIR = os.getenv("REPO_INDEX_CACHE_DIR", "storage/repo_indexes")
REPO_SEMANTIC_INDEX_ENABLED = (os.getenv("REPO_SEMANTIC_INDEX_ENABLED", "1").strip() != "0")
REPO_SEMANTIC_MAX_CHUNKS = int(os.getenv("REPO_SEMANTIC_MAX_CHUNKS", "300"))
REPO_SEMANTIC_MAX_CHARS_PER_CHUNK = int(os.getenv("REPO_SEMANTIC_MAX_CHARS_PER_CHUNK", "1200"))
REPO_SEMANTIC_QUERY_TOP_K = int(os.getenv("REPO_SEMANTIC_QUERY_TOP_K", "24"))
REPO_PROJECT_RULE_FILES = os.getenv(
    "REPO_PROJECT_RULE_FILES",
    ".intent/rules.md,.intent/rules.txt,intent.rules.md,.cursorrules,documentation.md,docs/intent.md",
)
REPO_PROJECT_RULES_MAX_CHARS = int(os.getenv("REPO_PROJECT_RULES_MAX_CHARS", "8000"))
REPO_CONTEXT_MAX_EXTERNAL_DOCS = int(os.getenv("REPO_CONTEXT_MAX_EXTERNAL_DOCS", "3"))
REPO_CONTEXT_EXTERNAL_DOC_MAX_CHARS = int(os.getenv("REPO_CONTEXT_EXTERNAL_DOC_MAX_CHARS", "5000"))
REPO_CONTEXT_GRAPH_NEIGHBOR_BOOST = float(os.getenv("REPO_CONTEXT_GRAPH_NEIGHBOR_BOOST", "8.0"))

# Separate model for code generation (optional).
OLLAMA_CODE_MODEL = os.getenv("OLLAMA_CODE_MODEL", OLLAMA_CHAT_MODEL)
OLLAMA_VERIFICATION_MODEL = os.getenv("OLLAMA_VERIFICATION_MODEL", OLLAMA_CHAT_MODEL)

# Security mode defaults.
# mode0: decision-only (no code access)
# mode1: read-only repo + patch proposal
# mode2: PR mode with explicit per-run confirmation
DEFAULT_SECURITY_MODE = os.getenv("DEFAULT_SECURITY_MODE", "mode2")

# Background autopilot scheduler (web-process thread for current deployment)
AUTOPILOT_SCHEDULER_ENABLED = (os.getenv("AUTOPILOT_SCHEDULER_ENABLED", "1").strip() != "0")
AUTOPILOT_SCHEDULER_POLL_SECONDS = int(os.getenv("AUTOPILOT_SCHEDULER_POLL_SECONDS", "30"))
AUTOPILOT_MAX_DUE_PER_TICK = int(os.getenv("AUTOPILOT_MAX_DUE_PER_TICK", "10"))

# Agent run stale recovery (prevents autopilot from being blocked forever by zombie "running" rows)
AGENT_RUN_STALE_MINUTES = int(os.getenv("AGENT_RUN_STALE_MINUTES", "120"))

# Migration onboarding from vibe-coding platforms.
MIGRATION_WORKSPACE_DIR = os.getenv("MIGRATION_WORKSPACE_DIR", "storage/migration_workspaces")
MIGRATION_GITHUB_ONLY = (os.getenv("MIGRATION_GITHUB_ONLY", "1").strip() != "0")

# Context7 MCP / external docs grounding
CONTEXT7_ENABLED = (os.getenv("CONTEXT7_ENABLED", "1").strip() != "0")
CONTEXT7_API_KEY = os.getenv("CONTEXT7_API_KEY", "")
CONTEXT7_COMMAND = os.getenv("CONTEXT7_COMMAND", "npx")
CONTEXT7_ARGS = os.getenv("CONTEXT7_ARGS", "-y @upstash/context7-mcp")
CONTEXT7_STARTUP_TIMEOUT_MS = int(os.getenv("CONTEXT7_STARTUP_TIMEOUT_MS", "20000"))
CONTEXT7_QUERY_TIMEOUT_SECONDS = int(os.getenv("CONTEXT7_QUERY_TIMEOUT_SECONDS", "30"))
CONTEXT7_CACHE_DIR = os.getenv("CONTEXT7_CACHE_DIR", "storage/context7_cache")
