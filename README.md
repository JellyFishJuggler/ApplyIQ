# 🌙 Career Chatbot

> A warm little AI workspace that remembers your conversations, reads your documents, and helps you get ready for interviews.

**Career Chatbot** is a FastAPI service with a browser UI served from the same origin, backed by a LangGraph agent using Gemini 2.5 Flash (with an optional local Ollama fallback). It signs users up with email OTP verification, keeps per-user chat history and long-term memories, indexes uploaded résumés and job descriptions with Gemini embeddings in Postgres `pgvector`, and can track job applications — all backed by a single Postgres database. No separate vector DB and no local state files; [Neon](https://neon.tech/) works well as a free hosted database.

---

## ✨ What it can do

- **Accounts with OTP verification** — signup, 4-digit code by email, JWT auth cookie (`HttpOnly`, `SameSite=Lax`, `Secure` in production, 10-minute lifetime), login and logout.
- **Persistent conversations** — chat threads and LangGraph checkpoints live in Postgres, so `/history/{thread_id}` survives restarts.
- **RAG over your documents** — upload `.txt` or `.pdf` files; text is chunked, embedded with Gemini (`gemini-embedding-001`, 768 dimensions), stored in `pgvector` per user, and summarised into a long-term memory fact.
- **Long-term user memories** — upload summaries and explicit facts live in `user_memories`; the agent can read them in its system prompt and save or clear them on request (`save_user_memories`, `delete_user_memories_tool`).
- **Full chat workspace** — Markdown-rendered replies, a sidebar of chat threads with instant history, resend/retry for failed messages, and account deletion from the UI.
- **Career-focused agent tools**
  - `search_career_documents` — find facts in uploaded résumés, cover letters, and JDs, optionally scoped to one filename.
  - `analyze_jd_match` — compare a résumé against a pasted job description and surface gaps.
  - `generate_interview_questions` — tailored mock questions for a role and focus area.
  - `log_job_application` — upsert an application with status, source, applied/follow-up dates, role track, contact, link, and notes.
  - `get_job_application` — list applications with days elapsed and a suggested next action; filter by status (`active` hides closed ones) or role track.
  - `save_user_memories` / `delete_user_memories_tool` — manage the user's long-term memory.
- **One database for everything** — users, threads, memories, job applications, document chunks, and agent checkpoints all live in Postgres. Existing tracker spreadsheets can be bulk-imported from Google Sheets.

---

## 🧩 Architecture at a glance

```
frontend/ (React + Vite, built to frontend/dist and served by FastAPI at /)
        │  HTTP + auth cookie (same origin; Vite proxies the API in development)
        ▼
FastAPI (src/chatbot/api.py)
        │
        ├── SQLAlchemy ──────────► Postgres (Neon)
        │                          ├── users, chat_threads
        │                          ├── user_memories
        │                          └── job_applications
        ├── LangGraph agent ─────► PostgresSaver checkpoints (same database)
        │       ├── LLM: Gemini 2.5 Flash → optional Ollama qwen2.5:7b fallback
        │       └── tools ───────► job_applications, user_memories
        └── RAG ingest/retrieve ─► document_chunks (pgvector, gemini-embedding-001)
```

The agent is a small state graph: **`llmchatbot → tools → llmchatbot`**, with a conditional edge that only routes through tools when the model asks for one. The username from the auth cookie scopes chat threads, memories, documents, and job applications.

Tables are created automatically on startup. The `vector` extension itself must be enabled once in the database (see below).

---

## 🚀 Getting started

### Prerequisites

- Python 3.14+ and [`uv`](https://docs.astral.sh/uv/)
- A Google AI Studio API key with Gemini access
- A Postgres database with the `pgvector` extension (Neon's free tier works)
- SMTP credentials for signup OTP emails (Gmail app password works)
- Optional: a running [Ollama](https://ollama.com/) server with `qwen2.5:7b` pulled, if you want the local fallback

### 1. Install dependencies

```bash
uv sync
```

### 2. Prepare the database

Create a Postgres database (or a Neon project), then enable pgvector once from the SQL editor:

```sql
CREATE EXTENSION IF NOT EXISTS vector;
```

The application creates its own tables on startup, but it cannot create the extension for you.

If you prefer a local database, the `pgvector/pgvector` Docker image includes the extension:

```bash
docker run --name chatbot-pg -e POSTGRES_PASSWORD=postgres -p 5432:5432 -d pgvector/pgvector:pg17
docker exec chatbot-pg psql -U postgres -c "CREATE EXTENSION IF NOT EXISTS vector;"
```

Local connection string: `postgresql://postgres:postgres@localhost:5432/postgres`.

### 3. Configure the environment

Copy `.env.example` to `.env` and fill in the values:

```dotenv
GOOGLE_API_KEY=your-gemini-api-key
JWT_SECRET_KEY=replace-with-a-long-random-string
DATABASE_URL=postgresql://user:password@host/db?sslmode=require
BREVO_API_KEY=your-brevo-api-key
SMTP_EMAIL=verified-sender@example.com
ENV=production              # only on HTTPS hosts; omit locally

# Optional: Gmail inbox sync
GOOGLE_CLIENT_ID=your-google-oauth-client-id
GOOGLE_CLIENT_SECRET=your-google-oauth-client-secret
GMAIL_REDIRECT_URI=http://127.0.0.1:8000/auth/gmail/callback

# Optional: only needed by scripts/import_tracker.py
GOOGLE_APPLICATION_CREDENTIALS=credentials/google-sheets-service-account.json
```

> `DATABASE_URL` accepts both `postgres://` and `postgresql://` URLs and is normalized to the `psycopg` driver automatically. Neon connection strings work as-is; keep `sslmode=require`. Legacy `GEMINI_API_KEY` values are still accepted as a fallback for `GOOGLE_API_KEY`; `SECRET_KEY` is still accepted as a fallback for `JWT_SECRET_KEY`. OTP emails are sent through Brevo's HTTPS API using `BREVO_API_KEY` and a verified `SMTP_EMAIL` sender. The Gmail settings also accept `GOOGLE_OAUTH_CLIENT_ID`, `GOOGLE_OAUTH_CLIENT_SECRET`, and `GMAIL_REDIRECT_URL` as aliases.

### Import job applications from Google Sheets

`scripts/import_tracker.py` reads the `Applications` tab (column headers on row 4) of the configured private Google Sheet and upserts its rows into PostgreSQL. To authorize it:

1. Enable the Google Sheets API in a Google Cloud project and create a service account.
2. Save its JSON key as `credentials/google-sheets-service-account.json` (this directory is ignored by Git).
3. Share the sheet with the service account's `client_email` as a viewer.
4. Set `GOOGLE_APPLICATION_CREDENTIALS=credentials/google-sheets-service-account.json` in `.env`, then run with the chatbot username that should own the imported rows:

   ```bash
   uv run python scripts/import_tracker.py --user-id <username>
   ```

The `Applications` tab must have these headers on row 4: `Company`, `Role`, `Status`, `Role Track`, `Source`, `Date Applied`, `Contact / Referral`, `Follow-up Date`, `Job Link`, and `Notes`.

Rows are upserted on `(user_id, company, role)`, so re-running the script is safe. `pandas` and `gspread` are declared in `pyproject.toml`, so `uv sync` installs everything the script needs. The service-account JSON and `credentials/` directory are gitignored.

### 4. Start the API

```bash
uv run uvicorn src.chatbot.api:app --host 0.0.0.0 --port 8000 --reload
```

### 5. Build and open the React UI

The browser UI lives in `frontend/` and is built with Vite. Build it once, then let FastAPI serve the output:

```bash
cd frontend
npm install
npm run build
cd ..
```

Visit <http://127.0.0.1:8000>. FastAPI serves `frontend/dist/index.html`; if the build is missing it returns a `503` asking you to run the frontend build. The UI and API share the same origin, so auth cookies are first-party. Interactive docs are at <http://127.0.0.1:8000/docs> and the health check is at <http://127.0.0.1:8000/health>.

For frontend development with hot reload, run `npm run dev` inside `frontend/` and open <http://localhost:5173>. Vite proxies `/login`, `/chat`, `/threads`, and the other API routes to `http://127.0.0.1:8000`; set `VITE_BACKEND_URL` to point at a different backend.

1. **Sign up** with a username, password, and email.
2. **Verify** the OTP sent to your inbox — verification issues the auth cookie.
3. **Upload** a `.txt` or `.pdf` résumé, then ask questions about it.
4. **Chat**: ask for a JD match review, mock interview questions, or "track my application at Acme for Backend Developer".

---

## 🛠️ API reference

| Method | Endpoint | Auth | Description |
| --- | --- | --- | --- |
| `GET` | `/` | — | Serves the built React app |
| `GET` | `/health` | — | Health check (`{"api_status": "live"}`) |
| `POST` | `/signup` | — | Create account, email an OTP |
| `POST` | `/verify-otp` | — | Verify OTP, set auth cookie |
| `POST` | `/login` | — | Log in, set auth cookie |
| `POST` | `/logout` | — | Clear auth cookie |
| `GET` | `/me` | cookie | Current username |
| `POST` | `/chat` | cookie | Send a message with an optional image, PDF, or text file; get an agent reply |
| `POST` | `/library/upload` | cookie | Upload a `.txt` / `.pdf` into the RAG library |
| `GET` | `/library` | cookie | List the user's indexed library files |
| `DELETE` | `/library/{filename}` | cookie | Delete an indexed library file |
| `GET` | `/history/{thread_id}` | cookie | Full conversation history for a thread |
| `POST` | `/threads` | cookie | Start a new chat thread |
| `GET` | `/threads` | cookie | List the user's threads |
| `DELETE` | `/user/{user_id}` | cookie | Delete account and all associated data |
| `GET` | `/auth/gmail/connect` | cookie | Start the Gmail OAuth flow |
| `GET` | `/auth/gmail/callback` | — | OAuth callback; stores the refresh token |
| `POST` | `/gmail/sync` | cookie | Sync job-application emails from Gmail |

Authenticated endpoints read the `access_token` cookie. Buried in the code is also an `HTTPBearer` scheme for future Bearer-token use.

---

## 📁 Project layout

```
.
├── app.py                    # Deployment entrypoint (uvicorn on :7860)
├── Dockerfile
├── pyproject.toml            # Python metadata and dependencies (uv)
├── uv.lock
├── requirements.txt          # Hugging Face Space dependency list
├── .env.example
├── docs/
│   ├── README.md
│   └── notes/                # Local, gitignored debugging notes
├── scripts/
│   └── import_tracker.py     # Google Sheets → Postgres job application import
├── credentials/              # OAuth / service-account JSON keys (gitignored)
├── media/                    # Local recordings and demos (gitignored)
├── frontend/                 # React + Vite chat workspace
│   ├── index.html
│   ├── vite.config.js        # Dev server + API proxy to FastAPI
│   ├── public/
│   ├── dist/                 # Generated build served by FastAPI (gitignored)
│   └── src/
│       ├── App.jsx           # Session restore and auth/OTP/chat switching
│       ├── api.js            # Fetch wrappers for the FastAPI routes
│       ├── components/       # AuthScreen, OtpScreen, ChatScreen
│       ├── utils/            # Markdown renderer + text normalization
│       ├── main.jsx
│       └── styles.css        # Dark chat workspace theme
├── src/
│   └── chatbot/              # Python application package
│       ├── api.py            # FastAPI routes, auth, OTP, uploads, Gmail
│       ├── config.py         # Production flag and API key normalization
│       ├── database.py       # SQLAlchemy engine/session for DATABASE_URL
│       ├── date_utils.py     # Job-application date normalization
│       ├── gmail_oauth.py    # Encrypted Gmail OAuth state helpers
│       ├── job_application_merge.py
│       ├── model.py          # User, ChatThread, ProcessedEmail tables
│       ├── llm_model.py      # LangGraph agent + Gemini/Ollama fallback
│       ├── memory.py         # Long-term memories and upload summaries
│       └── llm/
│           ├── rag.py        # Chunking, embeddings, pgvector ingest/retrieval
│           └── tools.py      # Career, memory, and job-tracker tools
└── tests/
    └── test_job_application_merge.py
```

All persistent state lives in Postgres. `.env`, `credentials/`, `media/`, and generated build output are gitignored.

---

## ☁️ Hosting & deployment

Any host that can reach your Postgres database works — Railway, Render, Fly.io, or a Hugging Face Space. No persistent disk is required because there are no local state files.

Environment variables to set on the host:

| Variable | Purpose |
| --- | --- |
| `GOOGLE_API_KEY` | Gemini LLM + embeddings |
| `DATABASE_URL` | Postgres connection string with pgvector enabled |
| `JWT_SECRET_KEY` | Strong random string for signing auth cookies |
| `BREVO_API_KEY`, `SMTP_EMAIL` | OTP delivery via Brevo HTTPS API (`SMTP_EMAIL` must be a verified sender) |
| `GOOGLE_CLIENT_ID`, `GOOGLE_CLIENT_SECRET`, `GMAIL_REDIRECT_URI` | Gmail inbox sync (optional) |
| `ENV` | `production` enables `Secure` auth cookies on HTTPS |
| `LANGSMITH_TRACING` | Set to `true` to enable automatic LangChain/LangGraph traces |
| `LANGSMITH_API_KEY` | LangSmith API key with trace write access |
| `LANGSMITH_ENDPOINT` | `https://api.smith.langchain.com` |
| `LANGSMITH_AGENT_ID` | `career-chatbot` |
| `LANGSMITH_AGENT_ENVIRONMENT` | `production` |

For Render, add the LangSmith values under the service's **Environment** settings. The application reads them from the process environment at runtime; keep the API key in Render's secret environment settings. Tracing is automatic for the LangChain/LangGraph agent and remains disabled locally when these variables are absent.

Start command:

```bash
uvicorn src.chatbot.api:app --host 0.0.0.0 --port $PORT
```

The included `Dockerfile` builds the React frontend with Node, installs Python dependencies from the lockfile, and honors `$PORT`. Build context excludes `.env`, `node_modules`, and local databases via `.dockerignore`.

Notes before going public:

- The UI is served from the same origin as the API, so auth cookies are first-party. CORS additionally allows the Vite dev server (`localhost:5173` / `127.0.0.1:5173`) and the old Live Server origins (`:5500`); the Vite dev server proxies API calls, so normal development stays same-origin.
- Auth cookies are `HttpOnly`, `SameSite=Lax`, and `Secure` when `ENV=production`; `Secure` requires HTTPS.
- OTPs are 4 digits with no rate limiting — add throttling before exposing the service broadly.
- Enable `pgvector` in the target database before the first boot; startup creates the application tables, not the extension.
- The embedding column is fixed at 768 dimensions (`gemini-embedding-001`). Changing the embedding model or dimensions requires dropping `document_chunks` and re-uploading documents.
- Data from older SQLite/ChromaDB versions is not migrated automatically; `chat_memory.db`, `job_tracker.db`, and `chroma_db/` are no longer read.
- The Ollama fallback is optional. Without a reachable Ollama server and the `qwen2.5:7b` model, Gemini remains the only LLM and its errors surface directly.

### Hugging Face Space (Gradio Blank + FastAPI custom UI)

Create a Space with **Gradio → Blank** on CPU basic (2 vCPU / 16 GB / free) and upload this repo's root. Build the frontend first (`cd frontend && npm install && npm run build`) so `frontend/dist` is present, or use a Docker Space so the included `Dockerfile` builds it. Root `app.py` then serves the FastAPI app with React from `frontend/dist` via uvicorn on port `7860`; `gradio` is in `requirements.txt` for the Space SDK.

Set these under **Settings → Variables and secrets**:

| Name | Kind | Value |
| --- | --- | --- |
| `DATABASE_URL` | Secret | Neon pooled Postgres connection string (pgvector enabled) |
| `ENV` | Variable | `production` (enables `Secure` cookies on HTTPS) |
| `GOOGLE_API_KEY` | Secret | Gemini API key |
| `SECRET_KEY` | Secret | Random signing key (`JWT_SECRET_KEY` also works) |
| `BREVO_API_KEY`, `SMTP_EMAIL` | Secrets | Brevo HTTPS API OTP settings; `SMTP_EMAIL` must be a verified sender |
| `GOOGLE_CLIENT_ID`, `GOOGLE_CLIENT_SECRET`, `GMAIL_REDIRECT_URI` | Secrets | Gmail inbox sync (optional) |

Run `CREATE EXTENSION IF NOT EXISTS vector;` once in the Neon SQL editor before the first deploy. Because state lives in Neon, accounts, chats, and uploaded documents survive Space restarts.

For testing, open the direct subdomain `https://<username>-<space-name>.hf.space` rather than the Space wrapper page: the wrapper embeds the app in an iframe, where browsers may block third-party cookies. The direct URL serves the full-screen custom UI like Render/localhost.

---

## 🧭 Roadmap ideas

- Token-aware document chunking instead of the current 50-word/10-word overlap window.
- A dedicated tracker view in the UI (browse, edit, and delete individual applications).
- Rate limiting for signup and OTP verification.

---

Made with curiosity and too much coffee ☕.
