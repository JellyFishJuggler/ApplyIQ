# 🌙 Career Chatbot

> A warm little AI workspace that remembers your conversations, reads your documents, and helps you get ready for interviews.

**Career Chatbot** is a FastAPI service with a small browser UI, backed by a LangGraph agent. It signs users up with email OTP verification, keeps per-user chat history, indexes uploaded résumés and job descriptions with ChromaDB, and can track job applications — all backed by local SQLite files. No cloud database, no vector DB server to babysit.

---

## ✨ What it can do

- **Accounts with OTP verification** — signup, 4-digit code by email, JWT auth cookie (`HttpOnly`, 10-minute lifetime), login and logout.
- **Persistent conversations** — each user gets their own LangGraph thread stored in SQLite, so `/history` survives restarts.
- **RAG over your documents** — upload `.txt` or `.pdf` files; text is chunked and embedded into a persistent ChromaDB collection, scoped per user.
- **Career-focused agent tools**
  - `search_career_documents` — find facts in uploaded résumés, cover letters, and JDs.
  - `analyze_jd_match` — compare a résumé against a pasted job description and surface gaps.
  - `generate_interview_questions` — tailored mock questions for a role and focus area.
  - `log_job_application` / `get_job_application` — upsert and list applications with status.
- **Local-first** — models run through Ollama by default (`qwen2.5:3b`); Google Gemini is available as an alternative in the code.

---

## 🧩 Architecture at a glance

```
index.html (browser UI)
        │  HTTP + auth cookie
        ▼
FastAPI (src/chatbot/api.py)
        │
        ├── SQLAlchemy ──────────► app.db                 (users, OTP, verification)
        ├── LangGraph agent ─────► chat_memory.db         (conversation checkpoints)
        │       ├── LLM via Ollama (qwen2.5:3b)
        │       └── tools ───────► job_tracker.db         (application statuses)
        └── RAG ingest/retrieve ─► chroma_db/             (document embeddings)
```

The agent is a small state graph: **`llmchatbot → tools → llmchatbot`**, with a conditional edge that only routes through tools when the model asks for one. The username from the auth cookie is used as the graph `thread_id`, which isolates each user's memory, documents, and applications.

---

## 🚀 Getting started

### Prerequisites

- Python 3.14+ and [`uv`](https://docs.astral.sh/uv/)
- [Ollama](https://ollama.com/) running locally, with the default model pulled:

```bash
ollama pull qwen2.5:3b
ollama serve   # skip if Ollama is already running as a service
```

### 1. Install dependencies

```bash
uv sync
```

### 2. Configure the environment

Create a `.env` file in the project root:

```dotenv
# Auth: generate with `python -c "import secrets; print(secrets.token_hex(32))"`
SECRET_KEY=replace-with-a-long-random-string

# Set even when using Ollama: the Gemini client is imported at startup.
GEMINI_API_KEY=your-gemini-key

# SMTP used to deliver signup OTPs (Gmail works with an app password)
SMTP_EMAIL=you@gmail.com
SMTP_PASSWORD=your-app-password
SMTP_SERVER=smtp.gmail.com
SMTP_PORT=587
```

> `SMTP_SERVER` and `SMTP_PORT` are optional and default to `smtp.gmail.com:587`. The other four variables are required for signup and startup.

### 3. Start the API

```bash
uv run uvicorn chatbot.api:app --reload
```

The API is live at <http://127.0.0.1:8000>; interactive docs are at <http://127.0.0.1:8000/docs>.

### 4. Open the UI

Open `src/chatbot/index.html` in a browser. It expects the API at `http://127.0.0.1:8000` (the `API_URL` constant near the bottom of the file). Then:

1. **Sign up** with a username, password, and email.
2. **Verify** the OTP sent to your inbox — verification issues the auth cookie.
3. **Upload** a `.txt` or `.pdf` résumé, then ask questions about it.
4. **Chat**: ask for a JD match review, mock interview questions, or "track my application at Acme for Backend Developer".

---

## 🛠️ API reference

| Method | Endpoint | Auth | Description |
| --- | --- | --- | --- |
| `GET` | `/` | — | Health check (`{"api_status": "live"}`) |
| `POST` | `/signup` | — | Create account, email an OTP |
| `POST` | `/verify-otp` | — | Verify OTP, set auth cookie |
| `POST` | `/login` | — | Log in, set auth cookie |
| `POST` | `/logout` | — | Clear auth cookie |
| `GET` | `/me` | cookie | Current username |
| `POST` | `/chat` | cookie | Send a message, get an agent reply |
| `POST` | `/upload` | cookie | Upload `.txt` / `.pdf` for RAG |
| `GET` | `/history` | cookie | Full per-user conversation history |

Authenticated endpoints read the `access_token` cookie. Buried in the code is also an `HTTPBearer` scheme for future Bearer-token use.

---

## 📁 Project layout

```
src/chatbot/
├── api.py           # FastAPI routes, auth, email OTP, file upload
├── database.py      # SQLAlchemy engine/session for app.db
├── model.py         # User table
├── llm_model.py     # LangGraph agent, Ollama LLM, SQLite checkpointer
├── index.html       # Single-page chat UI
└── llm/
    ├── rag.py       # Chunking, ChromaDB ingest/retrieval
    └── tools.py     # Career assistant tools + job tracker DB
```

Local data lives in `app.db` (project root) and `~/.local/share/chatbot_data/` (`chat_memory.db`, `job_tracker.db`, `chroma_db/`). Databases and `.env` are gitignored.

---

## 🔒 Before deploying

This project is currently tuned for local development:

- CORS allows all origins and methods (`allow_origins=["*"]`).
- Auth cookies are issued with `secure=False`, tokens last 10 minutes, and OTPs are 4 digits with no rate limiting.
- SMTP errors and ingest/retrieval details are printed to the console logs.

Tighten these settings, add rate limits, and serve the UI over HTTPS before exposing the service publicly.

---

## 🧭 Roadmap ideas

- Switchable provider (Ollama ↔ Gemini) from configuration.
- Token-aware document chunking instead of the current 50-word/10-word overlap window.
- Richer tracker queries (filter by status/company, delete entries).
- Serving the SPA from FastAPI so there's no hardcoded API URL.

---

Made with curiosity and too much coffee ☕.
