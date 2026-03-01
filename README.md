# AI-Powered Product Decision Engine

A standalone backend + CLI that ingests feedback (Slack + Google Drive), clusters it, summarizes key pain points, and generates ranked feature proposals with evidence.

## Quickstart

1) Configure `.env` (see `config/settings.py` for required keys)
2) Start Postgres + pgvector:

```bash
docker-compose up -d
```

3) Install deps:

```bash
pip install -r requirements.txt
```

4) Run API:

```bash
./scripts/dev_api.sh
```

5) Run CLI:

```bash
python -m cli.main --help
```

## Class Demo (Fast)

1) Start Postgres:

```bash
docker-compose up -d
```

2) Make sure Ollama is running and models exist (dev default):

```bash
ollama list
```

3) Run the API:

```bash
./scripts/dev_api.sh
```

4) Open Swagger UI and run the flow live:
- `http://localhost:8000/docs`
- Run `POST /ingest/batch` then `POST /analyze` then `GET /features`

Note: `POST /analyze` returns immediately with a `run_id`. Poll `GET /runs/{run_id}` until it becomes `completed`, then fetch `GET /features?run_id=...`.

Or run the bundled demo script (seeds synthetic feedback + analyzes + prints top features):

```bash
python3 demo/run_demo.py
```

## LLM Provider

This project supports:
- Local Ollama (recommended for development)
- Google Gemini (AI Studio) (good for development/prototyping)
- Azure OpenAI (typical for production)

Select via `LLM_PROVIDER` in `.env`:
- `LLM_PROVIDER=ollama` uses `OLLAMA_CHAT_MODEL` (default `deepseek-r1:8b`) and `OLLAMA_EMBED_MODEL` (default `nomic-embed-text`)
- `LLM_PROVIDER=gemini` uses `GEMINI_CHAT_MODEL` (default `gemini-2.5-flash`), `GEMINI_CODE_MODEL` (default `gemini-2.5-pro`), and `GEMINI_EMBED_MODEL` (default `gemini-embedding-001`)
- `LLM_PROVIDER=azure` uses:
  - `AZURE_OPENAI_DEFAULT_DEPLOYMENT` (chat/reasoning)
  - `AZURE_OPENAI_CODE_DEPLOYMENT` (optional; defaults to `AZURE_OPENAI_DEFAULT_DEPLOYMENT`)
  - `AZURE_OPENAI_JUDGE_DEPLOYMENT` (optional; defaults to `AZURE_OPENAI_DEFAULT_DEPLOYMENT`)
  - `AZURE_OPENAI_EMBEDDING_DEPLOYMENT` (embeddings)

## API

- `GET /health`
- `POST /connect/gmail/start`
- `GET /connect/gmail/callback`
- `POST /connect/gmail/disconnect`
- `POST /connect/outlook/start`
- `GET /connect/outlook/callback`
- `POST /connect/outlook/disconnect`
- `POST /connect/github/start`
- `GET /connect/github/callback`
- `GET /connect/github/repos`
- `POST /connect/github/select`
- `POST /ingest/slack`
- `POST /ingest/gdrive`
- `POST /ingest/gmail`
- `POST /ingest/outlook`
- `POST /ingest/batch`
- `POST /analyze`
- `GET /runs/{run_id}`
- `GET /features?run_id=...`
- `GET /feedback?source=slack&since=...`
  - Optional: `email=you@domain.com` to filter by connected identity for email sources.

Auth: `X-API-Key` header with `API_KEY` env.

## Gmail (Agentic)

Gmail cannot be accessed "just from an email address" without user consent. The agentic flow is:
1) You enter your email
2) The backend returns a Google OAuth consent URL
3) You approve once
4) After that, the system can auto-sync feedback emails and feed them into the reasoning pipeline

Setup:
1) Enable Gmail API in Google Cloud
2) Create an OAuth Client (Web application)
3) Set redirect URI to match `GMAIL_OAUTH_REDIRECT_URI` (default `http://localhost:8000/connect/gmail/callback`)
4) Set `GMAIL_OAUTH_CLIENT_SECRET_JSON` to the downloaded client secrets JSON path

Connect:
```bash
curl -sS -X POST http://127.0.0.1:8000/connect/gmail/start \
  -H 'Content-Type: application/json' \
  -d '{"email":"you@domain.com"}'
```
Open `auth_url` in a browser, approve, then you can ingest:

```bash
curl -sS -X POST http://127.0.0.1:8000/ingest/gmail \
  -H 'Content-Type: application/json' \
  -d '{"email":"you@domain.com","query":"","since":null,"max_items":200}'
```

Agentic onboard (connect-if-needed, otherwise background sync):
```bash
curl -sS -X POST http://127.0.0.1:8000/agent/gmail/onboard \
  -H 'Content-Type: application/json' \
  -d '{"email":"you@domain.com","since":null,"max_items":200,"auto_analyze":true,"analyze_params":{"min_cluster_size":2}}'
```
If `auto_analyze` is true, the response includes `analysis_run_id`. Poll `GET /runs/{analysis_run_id}` until `completed`, then fetch `GET /features?run_id=...`.

By default, Gmail ingestion is capped to the last 3 days (config `GMAIL_MAX_LOOKBACK_DAYS=3`).

## Outlook (Agentic)

Outlook/Microsoft 365 follows the same pattern as Gmail:
1) user consents once via OAuth
2) backend stores refreshable token
3) agent can sync feedback emails automatically

Setup:
1) Register an app in Microsoft Entra ID
2) Add delegated Microsoft Graph permission: `Mail.Read`
3) Add redirect URI matching `OUTLOOK_OAUTH_REDIRECT_URI` (default `http://localhost:8000/connect/outlook/callback`)
4) Set in `.env`:
   - `OUTLOOK_OAUTH_CLIENT_ID=...`
   - `OUTLOOK_OAUTH_CLIENT_SECRET=...`
   - `OUTLOOK_OAUTH_REDIRECT_URI=http://localhost:8000/connect/outlook/callback`

Connect:
```bash
curl -sS -X POST http://127.0.0.1:8000/connect/outlook/start \
  -H 'Content-Type: application/json' \
  -d '{"email":"you@domain.com"}'
```

Ingest:
```bash
curl -sS -X POST http://127.0.0.1:8000/ingest/outlook \
  -H 'Content-Type: application/json' \
  -d '{"email":"you@domain.com","query":"","since":null,"max_items":200}'
```

By default, Outlook ingestion is capped to the last 3 days (config `OUTLOOK_MAX_LOOKBACK_DAYS=3`).

Note: only one email provider can be active per identity email at a time (Gmail or Outlook). Disconnect the current provider before connecting the other.

Agent runs now scope reasoning to freshly ingested feedback from the current sync (instead of the full historical store).

## GitHub (OAuth Connect + Repo Picker)

For a smoother UX than Personal Access Tokens, the UI uses GitHub OAuth:
1) User clicks "Connect GitHub"
2) Approves once
3) UI loads a repo list and user selects which repos Intent can modify

Setup:
1) Create a GitHub OAuth App (GitHub Settings -> Developer settings -> OAuth Apps)
2) Set the Authorization callback URL to match `GITHUB_OAUTH_REDIRECT_URI`
   - Default (dev): `http://localhost:8000/connect/github/callback`
3) Add to `.env`:
   - `GITHUB_OAUTH_CLIENT_ID=...`
   - `GITHUB_OAUTH_CLIENT_SECRET=...`
   - `GITHUB_OAUTH_REDIRECT_URI=http://localhost:8000/connect/github/callback`
   - `GITHUB_OAUTH_SCOPES=repo` (or `public_repo` for public-only)

Connect (API):
```bash
curl -sS -X POST http://127.0.0.1:8000/connect/github/start \
  -H 'Content-Type: application/json' \
  -d '{"email":"you@domain.com"}'
```
Open `auth_url` in a browser. After callback succeeds, select repos:

```bash
curl -sS -X POST http://127.0.0.1:8000/connect/github/select \
  -H 'Content-Type: application/json' \
  -d '{"email":"you@domain.com","repos":["owner/name"],"selected_repo":"owner/name"}'
```


## UI (Agent Console)

The UI lives in `ui/` (Next.js).

1) Start Postgres:

```bash
docker-compose up -d
```

2) Start the API:

```bash
./scripts/dev_api.sh
```

3) Start the UI:

```bash
cd ui
npm install
npm run dev
```

Open `http://localhost:3000`.

Optional UI env config (create `ui/.env.local`):
- `NEXT_PUBLIC_API_BASE=http://127.0.0.1:8000`
- `NEXT_PUBLIC_API_KEY=...` (only if backend `API_KEY` is set)
