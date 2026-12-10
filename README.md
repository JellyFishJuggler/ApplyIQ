<div align="center">

# ApplyIQ

**An AI career workspace that tracks your job applications, reads your résumés and JDs, and answers questions about your own search.**

[![Live Demo](https://img.shields.io/badge/Live_Demo-Render-46E3B7?style=for-the-badge&logo=render&logoColor=white)](https://chatbot-b94m.onrender.com/)
[![License](https://img.shields.io/badge/Status-Active-success?style=for-the-badge)](#)

![Python](https://img.shields.io/badge/Python-3.14+-3776AB?logo=python&logoColor=white)
![FastAPI](https://img.shields.io/badge/FastAPI-009688?logo=fastapi&logoColor=white)
![React](https://img.shields.io/badge/React-61DAFB?logo=react&logoColor=black)
![LangGraph](https://img.shields.io/badge/LangGraph-1C3C3C?logo=langchain&logoColor=white)
![Gemini](https://img.shields.io/badge/Gemini_2.5_Flash-4285F4?logo=googlegemini&logoColor=white)
![PostgreSQL](https://img.shields.io/badge/PostgreSQL_+_pgvector-4169E1?logo=postgresql&logoColor=white)

[Live Demo](https://chatbot-b94m.onrender.com/) · [API Docs](#-api-reference) · [Getting Started](#-getting-started) · [Roadmap](#-roadmap)

</div>

<!-- Add a screenshot or demo GIF here, e.g. ![ApplyIQ demo](docs/demo.gif) -->

---

## Table of Contents

- [Overview](#-overview)
- [Highlights](#-highlights)
- [Features](#-features)
- [Architecture](#-architecture)
- [Getting Started](#-getting-started)
- [API Reference](#-api-reference)
- [Project Structure](#-project-structure)
- [Deployment](#-deployment)
- [Roadmap](#-roadmap)
- [Tech Stack](#-tech-stack)

---

## Overview

ApplyIQ is a full-stack job application tracker and AI career assistant built with **FastAPI, React, PostgreSQL and LangGraph**. Users can:

- Chat with a stateful agent (**Gemini 2.5 Flash**, with an optional local Ollama fallback) that remembers them across conversations
- Upload résumés and job descriptions and ask questions grounded in those documents
- Sync job-application emails from Gmail into a structured tracker
- Generate charts and analytics from their own application history

Everything lives in a single PostgreSQL database (users, threads, memories, applications, vectors and agent checkpoints). There is no separate vector DB.

---

## Highlights

| Area | What was built | Result |
|---|---|---|
| **Performance** | Moved UI chat history into a `chat_threads.messages` JSONB column, instead of deserializing LangGraph `PostgresSaver` checkpoints on every thread switch. Legacy threads are backfilled lazily on first open. | Thread load **~3.5s → ~0.7s** (text threads) |
| **Gmail pipeline** | OAuth2 (read-only) sync that classifies emails with Gemini into `Applied`, `Assessment`, `Rejected`, `Withdrawn` or `Ghosted`, with deduplicated upserts. | Supports **260+** tracked records |
| **Embeddings** | Throttled `gemini-embedding-001` (768-dim) ingestion in batches of 80 chunks via `embed_documents`. | Stays inside Gemini's 100 RPM free-tier limit (no 429s) |
| **Analytics** | Chart tool built on PostgreSQL, Pandas, Matplotlib and Seaborn that renders PNGs and serves them through FastAPI `StaticFiles`. | Charts appear inline in chat |

**Thread load times** (measured on localhost against Neon, so they include the India-to-DB round trip):

| Thread type | Load time |
|---|---|
| Text only | ~0.7s best, ~1s worst |
| With image | ~1.5s |
| 70+ page PDF | 4s on first open (lazy backfill), then ~1.8s |

---

## Features

<details>
<summary><b>Authentication and account management</b></summary>

- Email signup with a 4-digit OTP sent through Brevo
- JWT auth in HTTP-only cookies (`SameSite=Lax`, `Secure` in production)
- Login, logout and full account deletion

</details>

<details>
<summary><b>Multi-thread chat workspace</b></summary>

- Persistent, independent conversation threads backed by LangGraph checkpoints
- Sidebar thread switching, message retry and file attachments
- Markdown rendering with inline chart previews

</details>

<details>
<summary><b>Document library and RAG</b></summary>

- Upload, list and delete PDF and TXT documents
- Chunking, batch embedding and semantic retrieval with `pgvector`
- User-scoped indexing and retrieval
- Automatic summarization of uploads into long-term memory

</details>

<details>
<summary><b>Long-term user memory</b></summary>

- Stores explicit preferences and document summaries in `user_memories`
- Injects relevant memories into the agent's system prompt
- Save and delete memories through agent tools

</details>

### Agent tools

| Tool | What it does |
|---|---|
| `search_career_documents` | Semantic search across résumés, cover letters and JDs, with optional filename filter |
| `analyze_jd_match` | Compares an indexed résumé with a job description and surfaces skill gaps |
| `generate_interview_questions` | Role-specific and stack-specific interview questions |
| `log_job_application` | Creates or updates a tracked application |
| `get_job_application` | Lists applications with status filter, days elapsed and suggested next step |
| `plotly` | Charts for status, companies, sources and timelines (rendered with Matplotlib and Seaborn) |
| `save_user_memories` | Saves relevant facts and preferences |
| `delete_user_memories_tool` | Deletes stored memories on request |

---

## Architecture

```mermaid
flowchart TD
    UI["React + Vite frontend"] -->|"HTTP + auth cookie"| API["FastAPI<br/>src/chatbot/api.py"]

    API --> DB[("PostgreSQL (Neon)<br/>users, chat_threads (JSONB cache)<br/>user_memories, job_applications<br/>processed_emails, document_chunks")]
    API --> Static["StaticFiles /charts<br/>generated PNGs"]
    API --> Agent["LangGraph agent<br/>llmchatbot ⇄ tools"]
    API --> RAG["RAG pipeline"]

    Agent --> LLM["Gemini 2.5 Flash<br/>(optional Ollama fallback)"]
    Agent --> CP[("PostgresSaver<br/>checkpoints")]
    Agent --> Tools["Tools: RAG retrieval, job tracker,<br/>long-term memory, chart generation"]

    RAG --> Emb["gemini-embedding-001<br/>768 dims, batched"]
    Emb --> DB
```

The agent is a small state graph, `llmchatbot → tools → llmchatbot`, with a conditional edge that only routes through tools when the model asks for one. Every operation (threads, memories, vectors, applications) is scoped to the authenticated user.

---

## Getting Started

### Prerequisites

- Python 3.14+ and [uv](https://docs.astral.sh/uv/)
- Node.js 18+
- Google AI Studio API key
- PostgreSQL with the `pgvector` extension (Neon's free tier works)
- Brevo API key and a verified sender email for OTP delivery
- *Optional:* [Ollama](https://ollama.com/) with `qwen2.5:7b` for a local LLM fallback

### 1. Install dependencies

```bash
uv sync
```

### 2. Prepare PostgreSQL

Enable the extension once (Neon SQL editor or your own database):

```sql
CREATE EXTENSION IF NOT EXISTS vector;
```

Or run it locally with Docker:

```bash
docker run --name applyiq-pg \
  -e POSTGRES_PASSWORD=postgres \
  -p 5432:5432 \
  -d pgvector/pgvector:pg17

docker exec applyiq-pg \
  psql -U postgres \
  -c "CREATE EXTENSION IF NOT EXISTS vector;"
```

### 3. Configure environment variables

Copy `.env.example` to `.env`:

```bash
GOOGLE_API_KEY=your-gemini-api-key
JWT_SECRET_KEY=replace-with-a-long-random-string
DATABASE_URL=postgresql://user:password@host/db?sslmode=require

BREVO_API_KEY=your-brevo-api-key
SMTP_EMAIL=verified-sender@example.com

ENV=production

# Optional: Gmail inbox sync
GOOGLE_CLIENT_ID=your-google-oauth-client-id
GOOGLE_CLIENT_SECRET=your-google-oauth-client-secret
GMAIL_REDIRECT_URI=http://127.0.0.1:8000/auth/gmail/callback

# Optional: Google Sheets import
GOOGLE_APPLICATION_CREDENTIALS=credentials/google-sheets-service-account.json
```

> **Notes**
> - `DATABASE_URL` accepts `postgres://` and `postgresql://` and is normalized to the psycopg driver.
> - Legacy `GEMINI_API_KEY` and `SECRET_KEY` still work as fallbacks.
> - Set `ENV=production` on HTTPS hosts to enable `Secure` cookies.
> - Gmail and Sheets credentials are only needed for those integrations.

### 4. Import existing applications from Google Sheets *(optional)*

`scripts/import_tracker.py` reads the `Applications` tab (headers on row 4: Company, Role, Status, Role Track, Source, Date Applied, Contact / Referral, Follow-up Date, Job Link, Notes) and upserts on `(user_id, company, role)`, so re-running is safe.

```bash
uv run python scripts/import_tracker.py --user-id <username>
```

### 5. Build the frontend and start the server

```bash
cd frontend && npm install && npm run build && cd ..

uv run uvicorn src.chatbot.api:app --host 0.0.0.0 --port 8000 --reload
```

| | URL |
|---|---|
| App | http://127.0.0.1:8000 |
| API docs | http://127.0.0.1:8000/docs |

For frontend hot reload, run `npm run dev` inside `frontend/`. Vite serves on `http://localhost:5173` and proxies API calls to FastAPI.

---

## API Reference

| Method | Endpoint | Auth | Description |
|---|---|:---:|---|
| `GET` | `/` | — | Serves the built React app |
| `GET` | `/health` | — | Health check |
| `GET` | `/charts/{chart_id}` | — | Serves generated chart PNGs |
| `POST` | `/signup` | — | Creates an account and sends an OTP email |
| `POST` | `/verify-otp` | — | Verifies the OTP and sets the auth cookie |
| `POST` | `/login` | — | Logs in and sets the JWT cookie |
| `POST` | `/logout` | — | Clears the auth cookie |
| `GET` | `/me` | 🍪 | Current user and Gmail sync metadata |
| `POST` | `/chat` | 🍪 | Sends a message (optional attachment); returns the agent reply and chart URL |
| `POST` | `/library/upload` | 🍪 | Uploads, chunks, embeds and indexes a PDF or TXT file |
| `GET` | `/library` | 🍪 | Lists the user's indexed documents |
| `DELETE` | `/library/{filename}` | 🍪 | Removes a document and its vector chunks |
| `POST` | `/threads` | 🍪 | Creates a conversation thread |
| `GET` | `/threads` | 🍪 | Lists the user's threads |
| `GET` | `/history/{thread_id}` | 🍪 | Conversation history, including chart URLs |
| `DELETE` | `/user/{user_id}` | 🍪 | Deletes the account and all associated records |
| `GET` | `/auth/gmail/connect` | 🍪 | Starts the Gmail OAuth2 consent flow |
| `GET` | `/auth/gmail/callback` | — | Handles the OAuth2 callback and stores the refresh token |
| `POST` | `/gmail/sync` | 🍪 | Ingests and classifies new job-application emails |

🍪 = requires the `access_token` cookie.

---

## Project Structure

```text
.
├── app.py                        # Deployment entrypoint
├── Dockerfile                    # Multi-stage Node + Python build
├── pyproject.toml / uv.lock      # Python dependencies
├── requirements.txt              # Hugging Face Spaces dependencies
├── .env.example                  # Environment template
├── generated_charts/             # Runtime chart images (gitignored)
│
├── scripts/
│   └── import_tracker.py         # Google Sheets → PostgreSQL importer
│
├── frontend/
│   ├── vite.config.js            # Vite config and API proxy
│   └── src/
│       ├── App.jsx               # Session restore and routing
│       ├── api.js                # API wrappers
│       ├── components/           # AuthScreen, OtpScreen, ChatScreen, Library
│       └── utils/                # Markdown renderer, text/chart normalization
│
└── src/chatbot/
    ├── api.py                    # Routes, auth, Gmail sync
    ├── config.py                 # Environment configuration
    ├── database.py               # SQLAlchemy engine and sessions
    ├── date_utils.py             # Application date normalization
    ├── gmail_oauth.py            # Encrypted Gmail OAuth state helpers
    ├── job_application_merge.py  # Dedupe and merge logic
    ├── model.py                  # SQLAlchemy models
    ├── llm_model.py              # LangGraph agent and LLM fallback
    ├── memory.py                 # Long-term user memory
    └── llm/
        ├── rag.py                # Chunking, embeddings, pgvector retrieval
        └── tools.py              # RAG, JD match, tracker, memory, chart tools
```

---

## Deployment

Runs anywhere that can reach your Postgres database: [Render](https://render.com/), [Railway](https://railway.com/), [Fly.io](https://fly.io/) or a [Hugging Face Space](https://huggingface.co/spaces) (Gradio Blank SDK, `app.py` entrypoint on port `7860`). Docker is supported.

**Start command**

```bash
uvicorn src.chatbot.api:app --host 0.0.0.0 --port $PORT
```

**Environment variables**

| Variable | Purpose |
|---|---|
| `GOOGLE_API_KEY` | Gemini 2.5 Flash and embeddings |
| `DATABASE_URL` | PostgreSQL connection string (pgvector enabled) |
| `JWT_SECRET_KEY` | Signs JWT auth cookies |
| `BREVO_API_KEY` | OTP email delivery |
| `SMTP_EMAIL` | Verified sender address |
| `GOOGLE_CLIENT_ID` / `GOOGLE_CLIENT_SECRET` | Gmail OAuth2 *(optional)* |
| `GMAIL_REDIRECT_URI` | Gmail OAuth2 callback URL *(optional)* |
| `ENV` | `production` enables `Secure` cookies on HTTPS |
| `LANGSMITH_TRACING` / `LANGSMITH_API_KEY` | LangSmith tracing *(optional)* |

---

## Roadmap

- [ ] **In-app tracker UI:** application table with search, status filter, inline edits and CSV export (`GET /applications`, `PATCH /applications/{id}`)
- [ ] **Chart polish:** month/week grouping in the chart tool and no redundant Markdown image links in replies
- [ ] **Web search:** Tavily-backed company research for interview prep
- [ ] **Token-aware chunking** instead of fixed-word splitting
- [ ] **Auth throttling:** rate limiting on `/signup` and `/verify-otp`
- [ ] **Automated tests and CI** for the API and Gmail classification

---

## Tech Stack

| Category | Technologies |
|---|---|
| Backend | Python, FastAPI, SQLAlchemy |
| Frontend | React, Vite |
| Agent framework | LangGraph, LangChain, LangSmith |
| LLM | Gemini 2.5 Flash, Ollama (optional) |
| Embeddings and vectors | `gemini-embedding-001`, PostgreSQL, pgvector |
| Data and charts | Pandas, NumPy, Matplotlib, Seaborn |
| Auth | JWT cookies, Brevo OTP |
| Integrations | Gmail OAuth2, Google Sheets |
| Deployment | Docker, Render, Railway, Fly.io, Hugging Face Spaces |
