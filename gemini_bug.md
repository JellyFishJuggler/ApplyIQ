# Career & Knowledge Assistant — Engineering Log & Bug Postmortem

## Architecture Overview
* **Backend:** FastAPI (`api.py`)
* **Agent Orchestration:** LangGraph (`llm_model.py`) with `SqliteSaver` checkpointer
* **LLM Runtime:** Local Ollama (`qwen2.5:3b` / `qwen2.5:7b`)
* **Vector Store:** ChromaDB (`rag.py`) for multi-document semantic retrieval
* **Structured Persistence:** SQLite (`tools.py`) for job application tracking
* **Data Directory:** `~/.local/share/chatbot_data/` (`chroma_db`, `chat_memory.db`, `job_tracker.db`)

---

## Resolved Bugs & Lessons Learned

### 1. LangGraph & Agent Loop (`llm_model.py`)
* **Missing Tool Execution Node:** The initial `StateGraph` routed straight from the LLM node to `END` without a `ToolNode` or `tools_condition` edge, causing the model to hallucinate database actions instead of executing tools.
* **Unbound Model Reference:** Creating the agent before calling `.bind_tools(tools)`—or invoking the unbound base model—stripped tool schemas from the LLM call.
* **Conflicting Graph Edges:** Combining a static `add_edge("llmchatbot", END)` with `add_conditional_edges("llmchatbot", tools_condition)` conflicted with the conditional tool loop.
* **Hardcoded RAG Injection:** Injecting `retrieve_context()` unconditionally inside the chatbot node bypassed agentic tool selection on every turn.

### 2. LLM Provider & Model Compatibility
* **Lack of Native Tool Calling (`dolphin-phi:2.7b`):** `dolphin-phi:2.7b` silently ignored `.bind_tools()` in Ollama; switching to the `qwen2.5` family resolved function-calling support.
* **Reasoning Block Serialization (`gemini-2.5-flash`):** Reasoning models return `AIMessage.content` as `list[dict]` (`[{'type': 'text', ...}]`) rather than `str`, causing JavaScript `textContent` assignments to render `[object Object]` unless normalized to plain strings on the backend.

### 3. Tool Schemas & SQLite Execution (`tools.py`)
* **`RunnableConfig` Default Value Leakage:** Declaring `config: RunnableConfig = None` broke LangChain's automatic config injection and exposed `config` in the LLM-facing JSON schema, stalling tool execution. `config: RunnableConfig` must never have a default value and must precede any optional parameters.
* **Docstring Validation (`parse_docstring=True`):** Tools with zero LLM-facing parameters (only `config: RunnableConfig`) failed Google-style docstring parsing when `Args:` was omitted or mismatched.
* **Python / SQLite Parameter Syntax:**
  * Missing comma between the SQL string and parameter tuple caused `TypeError: 'str' object is not callable`.
  * Passing `(userid)` instead of `(userid,)` treated a 6-character username string as 6 individual character bindings (`sqlite3.ProgrammingError`).

### 4. Persistence & Multi-Document Retrieval (`rag.py` & `api.py`)
* **Ephemeral `/tmp` Storage:** Storing databases in `/tmp` led to total data loss across OS reboots and `systemd-tmpfiles` cleanups; resolved by moving all stores to `~/.local/share/chatbot_data/`.
* **Silent File Uploads:** `/upload` wrote chunks to ChromaDB without notifying LangGraph's message state, leaving the LLM unaware of newly uploaded files during follow-up turns.
* **Untagged Document Pool:** Storing chunks under `user_id` without `source` filename or `uploaded_at` metadata prevented targeted retrieval when multiple PDFs were uploaded.

### 5. Frontend History Rendering (`llm_model.py` & `index.html`)
* **Empty Tool-Call Bubbles:** `getHistory()` rendered intermediate `AIMessage` objects whose `.content` was empty (`""`) during tool-call turns, producing blank bubbles on page reload[cite: 1, 2].
* **Raw Markdown Output:** Rendering responses via `div.textContent` displayed raw Markdown syntax instead of formatted HTML[cite: 3, 6].

---

## Upcoming Milestone: Multi-Thread Chat & History Sidebar
* Decouple `user_id` (tenant ownership for ChromaDB, SQLite job tracker, and thread list) from `thread_id` (per-conversation UUID in `SqliteSaver`).
* Add `GET /threads`, `POST /threads`, and `GET /history/{thread_id}` endpoints with user-ownership checks.# Career & Knowledge Assistant — Engineering Log & Bug Postmortem

## Architecture Overview
* **Backend:** FastAPI (`api.py`)
* **Agent Orchestration:** LangGraph (`llm_model.py`) with `SqliteSaver` checkpointer
* **LLM Runtime:** Local Ollama (`qwen2.5:3b` / `qwen2.5:7b`)
* **Vector Store:** ChromaDB (`rag.py`) for multi-document semantic retrieval
* **Structured Persistence:** SQLite (`tools.py`) for job application tracking
* **Data Directory:** `~/.local/share/chatbot_data/` (`chroma_db`, `chat_memory.db`, `job_tracker.db`)

---

## Resolved Bugs & Lessons Learned

### 1. LangGraph & Agent Loop (`llm_model.py`)
* **Missing Tool Execution Node:** The initial `StateGraph` routed straight from the LLM node to `END` without a `ToolNode` or `tools_condition` edge, causing the model to hallucinate database actions instead of executing tools.
* **Unbound Model Reference:** Creating the agent before calling `.bind_tools(tools)`—or invoking the unbound base model—stripped tool schemas from the LLM call.
* **Conflicting Graph Edges:** Combining a static `add_edge("llmchatbot", END)` with `add_conditional_edges("llmchatbot", tools_condition)` conflicted with the conditional tool loop.
* **Hardcoded RAG Injection:** Injecting `retrieve_context()` unconditionally inside the chatbot node bypassed agentic tool selection on every turn.

### 2. LLM Provider & Model Compatibility
* **Lack of Native Tool Calling (`dolphin-phi:2.7b`):** `dolphin-phi:2.7b` silently ignored `.bind_tools()` in Ollama; switching to the `qwen2.5` family resolved function-calling support.
* **Reasoning Block Serialization (`gemini-2.5-flash`):** Reasoning models return `AIMessage.content` as `list[dict]` (`[{'type': 'text', ...}]`) rather than `str`, causing JavaScript `textContent` assignments to render `[object Object]` unless normalized to plain strings on the backend.

### 3. Tool Schemas & SQLite Execution (`tools.py`)
* **`RunnableConfig` Default Value Leakage:** Declaring `config: RunnableConfig = None` broke LangChain's automatic config injection and exposed `config` in the LLM-facing JSON schema, stalling tool execution. `config: RunnableConfig` must never have a default value and must precede any optional parameters.
* **Docstring Validation (`parse_docstring=True`):** Tools with zero LLM-facing parameters (only `config: RunnableConfig`) failed Google-style docstring parsing when `Args:` was omitted or mismatched.
* **Python / SQLite Parameter Syntax:**
  * Missing comma between the SQL string and parameter tuple caused `TypeError: 'str' object is not callable`.
  * Passing `(userid)` instead of `(userid,)` treated a 6-character username string as 6 individual character bindings (`sqlite3.ProgrammingError`).

### 4. Persistence & Multi-Document Retrieval (`rag.py` & `api.py`)
* **Ephemeral `/tmp` Storage:** Storing databases in `/tmp` led to total data loss across OS reboots and `systemd-tmpfiles` cleanups; resolved by moving all stores to `~/.local/share/chatbot_data/`.
* **Silent File Uploads:** `/upload` wrote chunks to ChromaDB without notifying LangGraph's message state, leaving the LLM unaware of newly uploaded files during follow-up turns.
* **Untagged Document Pool:** Storing chunks under `user_id` without `source` filename or `uploaded_at` metadata prevented targeted retrieval when multiple PDFs were uploaded.

### 5. Frontend History Rendering (`llm_model.py` & `index.html`)
* **Empty Tool-Call Bubbles:** `getHistory()` rendered intermediate `AIMessage` objects whose `.content` was empty (`""`) during tool-call turns, producing blank bubbles on page reload[cite: 1, 2].
* **Raw Markdown Output:** Rendering responses via `div.textContent` displayed raw Markdown syntax instead of formatted HTML[cite: 3, 6].

---

## Upcoming Milestone: Multi-Thread Chat & History Sidebar
* Decouple `user_id` (tenant ownership for ChromaDB, SQLite job tracker, and thread list) from `thread_id` (per-conversation UUID in `SqliteSaver`).
* Add `GET /threads`, `POST /threads`, and `GET /history/{thread_id}` endpoints with user-ownership checks.