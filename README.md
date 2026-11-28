# 🌙 Career Chatbot

> A warm little AI workspace that remembers your conversations, reads your documents, and helps you get ready for interviews.

**Career Chatbot** is a FastAPI service with a browser UI served from the same origin, backed by a LangGraph agent using Gemini 2.5 Flash. It signs users up with email OTP verification, keeps per-user chat history, indexes uploaded résumés and job descriptions with ChromaDB (Google `text-embedding-004`), and can track job applications — all backed by local SQLite/vector files under one `DATA_DIR`. No cloud database, no vector DB server, and no local model weights to download.

---

## ✨ What it can do

- **Accounts with OTP verification** — signup, 4-digit code by email, JWT auth cookie (`HttpOnly`, `SameSite=Lax`, `Secure` in production, 10-minute lifetime), login and logout.
- **Persistent conversations** — each user gets their own LangGraph thread stored in SQLite, so `/history/{thread_id}` survives restarts.
- **RAG over your documents** — upload `.txt` or `.pdf` files; text is chunked and embedded with Gemini into a persistent ChromaDB collection, scoped per user.
- **Career-focused agent tools**
  - `search_career_documents` — find facts in uploaded résumés, cover letters, and JDs.
  - `analyze_jd_match` — compare a résumé against a pasted job description and surface gaps.
  - `generate_interview_questions` — tailored mock questions for a role and focus area.
  - `log_job_application` / `get_job_application` — upsert and list applications with status.
- **One persistent directory** — every database and the vector store live under `DATA_DIR`, ready for a mounted volume.

---

## 🧩 Architecture at a glance

```
index.html (served by FastAPI at /, same origin as the API)
        │  HTTP + auth cookie (no CORS needed)
        ▼
FastAPI (src/chatbot/api.py)
        │
        ├── SQLAlchemy ──────────► $DATA_DIR/app.db                 (users, OTP, verification)
        ├── LangGraph agent ─────► $DATA_DIR/chat_memory.db         (conversation checkpoints)
        │       ├── LLM: Gemini 2.5 Flash
        │       └── tools ───────► $DATA_DIR/job_tracker.db         (application statuses)
        └── RAG ingest/retrieve ─► $DATA_DIR/chroma_db/             (Gemini text-embedding-004)
```

The agent is a small state graph: **`llmchatbot → tools → llmchatbot`**, with a conditional edge that only routes through tools when the model asks for one. The username from the auth cookie is used to scope the graph and each store.

---

## 🚀 Getting started

### Prerequisites

- Python 3.14+ and [`uv`](https://docs.astral.sh/uv/)
- A Google AI Studio API key with Gemini access
- SMTP credentials for signup OTP emails (Gmail app password works)

### 1. Install dependencies

```bash
uv sync
```

### 2. Configure the environment

Copy `.env.example` to `.env` and fill in the values:

```dotenv
GOOGLE_API_KEY=your-gemini-api-key
JWT_SECRET_KEY=replace-with-a-long-random-string
SMTP_EMAIL=you@gmail.com
SMTP_PASSWORD=your-app-password
SMTP_SERVER=smtp.gmail.com
SMTP_PORT=587
DATA_DIR=/var/data          # or leave unset for ~/.local/share/chatbot_data
ENV=production              # only on HTTPS hosts; omit locally
```

> `DATA_DIR` is created on startup and holds all five stores. `SMTP_SERVER` and `SMTP_PORT` default to `smtp.gmail.com:587`. Legacy `GEMINI_API_KEY` values are still accepted as a fallback for `GOOGLE_API_KEY`; `SECRET_KEY` is still accepted as a fallback for `JWT_SECRET_KEY`.

### 3. Start the API

```bash
uv run uvicorn src.chatbot.api:app --host 0.0.0.0 --port 8000 --reload
```

### 4. Open the UI

Visit <http://127.0.0.1:8000>. The UI and API share the same origin, so the `API_URL` constant resolves to `window.location.origin`. Interactive docs are at <http://127.0.0.1:8000/docs> and the health check is at <http://127.0.0.1:8000/health>.

1. **Sign up** with a username, password, and email.
2. **Verify** the OTP sent to your inbox — verification issues the auth cookie.
3. **Upload** a `.txt` or `.pdf` résumé, then ask questions about it.
4. **Chat**: ask for a JD match review, mock interview questions, or "track my application at Acme for Backend Developer".

---

## 🛠️ API reference

| Method | Endpoint | Auth | Description |
| --- | --- | --- | --- |
| `GET` | `/` | — | Serves `index.html` |
| `GET` | `/health` | — | Health check (`{"api_status": "live"}`) |
| `POST` | `/signup` | — | Create account, email an OTP |
| `POST` | `/verify-otp` | — | Verify OTP, set auth cookie |
| `POST` | `/login` | — | Log in, set auth cookie |
| `POST` | `/logout` | — | Clear auth cookie |
| `GET` | `/me` | cookie | Current username |
| `POST` | `/chat` | cookie | Send a message, get an agent reply |
| `POST` | `/upload` | cookie | Upload `.txt` / `.pdf` for RAG |
| `GET` | `/history/{thread_id}` | cookie | Full conversation history for a thread |
| `POST` | `/threads` | cookie | Start a new chat thread |
| `GET` | `/threads` | cookie | List the user's threads |
| `DELETE` | `/user/{user_id}` | cookie | Delete account and all associated data |

Authenticated endpoints read the `access_token` cookie. Buried in the code is also an `HTTPBearer` scheme for future Bearer-token use.

---

## 📁 Project layout

```
src/chatbot/
├── api.py           # FastAPI routes, UI, auth, email OTP, file upload
├── config.py        # DATA_DIR, production flag, API key normalization
├── database.py      # SQLAlchemy engine/session for app.db
├── model.py         # User table
├── llm_model.py     # LangGraph agent, Gemini LLM, SQLite checkpointer
├── index.html       # Single-page chat UI (served at /)
└── llm/
    ├── rag.py       # Chunking, Gemini embeddings, ChromaDB ingest/retrieval
    └── tools.py     # Career assistant tools + job tracker DB
```

All persistent state lives under `DATA_DIR` (default `~/.local/share/chatbot_data/`). Databases and `.env` are gitignored.

---

## ☁️ Hosting & deployment

Railway, Fly.io, or Render (Web Service + Persistent Disk) all work. Mount the volume at `/var/data` and set `DATA_DIR=/var/data` so all five stores persist together.

Environment variables to set on the host:

| Variable | Purpose |
| --- | --- |
| `GOOGLE_API_KEY` | Gemini LLM + embeddings |
| `JWT_SECRET_KEY` | Strong random string for signing auth cookies |
| `SMTP_EMAIL`, `SMTP_PASSWORD` | OTP email delivery |
| `DATA_DIR` | Must match the mounted disk path, e.g. `/var/data` |
| `ENV` | `production` enables `Secure` auth cookies on HTTPS |

Start command:

```bash
uvicorn src.chatbot.api:app --host 0.0.0.0 --port $PORT
```

The included `Dockerfile` installs from the lockfile and honors `$PORT` as well. Build context excludes `.env` and local databases via `.dockerignore`.

Notes before going public:

- The UI is served from the same origin as the API, so CORS middleware is not needed and auth cookies are first-party.
- Auth cookies are `HttpOnly`, `SameSite=Lax`, and `Secure` when `ENV=production`; `Secure` requires HTTPS.
- OTPs are 4 digits with no rate limiting — add throttling before exposing the service broadly.
- Switching embeddings changes vector dimensions. On startup, collections built with Chroma's default model are detected and rebuilt for Gemini; alternatively delete `$DATA_DIR/chroma_db` once before deploying. Users will need to re-upload documents after that change.
- If you already have an `./app.db` from older versions, copy it into `$DATA_DIR/app.db` before starting to keep existing accounts.

### Hugging Face Space (Gradio Blank + FastAPI custom UI)

Create a Space with **Gradio → Blank** on CPU basic (2 vCPU / 16 GB / free) and upload this repo's root. Root `app.py` serves the existing FastAPI app — including `index.html` — via uvicorn on port `7860`; `gradio` is in `requirements.txt` for the Space SDK.

Set these under **Settings → Variables and secrets**:

| Name | Kind | Value |
| --- | --- | --- |
| `DATA_DIR` | Variable | `/tmp/chatbot_data` |
| `ENV` | Variable | `production` (enables `Secure` cookies on HTTPS) |
| `GOOGLE_API_KEY` | Secret | Gemini API key |
| `SECRET_KEY` | Secret | Random signing key (`JWT_SECRET_KEY` also works) |
| `SMTP_EMAIL`, `SMTP_PASSWORD`, `SMTP_SERVER`, `SMTP_PORT` | Secrets | OTP email settings |

For testing, open the direct subdomain `https://<username>-<space-name>.hf.space` rather than the Space wrapper page: the wrapper embeds the app in an iframe, where browsers may block third-party cookies. The direct URL serves the full-screen custom UI like Render/localhost.

Note: `/tmp/chatbot_data` is ephemeral — accounts, chats, and uploaded documents reset on Space restarts unless persistent storage is attached.

---

## 🧭 Roadmap ideas

- Token-aware document chunking instead of the current 50-word/10-word overlap window.
- Richer tracker queries (filter by status/company, delete entries).
- Rate limiting for signup and OTP verification.

---

Made with curiosity and too much coffee ☕.
