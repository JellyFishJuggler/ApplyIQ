from langgraph.checkpoint.postgres import PostgresSaver
from psycopg_pool import ConnectionPool

from langchain_core.messages import HumanMessage, SystemMessage, AIMessage, ToolMessage, RemoveMessage
from langchain.agents import create_agent
from langchain_google_genai import ChatGoogleGenerativeAI
from langchain_ollama import ChatOllama
from langgraph.graph import StateGraph, START, END
from langgraph.graph.message import add_messages
from langgraph.prebuilt import ToolNode, tools_condition
from langchain_core.runnables import RunnableConfig
from dotenv import load_dotenv
from typing_extensions import TypedDict, Annotated
from typing import Optional

from src.chatbot.llm.rag import retrieve_context
from src.chatbot.llm.tools import plotly, search_career_documents, log_job_application, get_job_application, generate_interview_questions, analyze_jd_match, save_user_memories, delete_user_memories_tool, delete_job_applications, tavily_web_search
from src.chatbot.memory import get_memory, delete_user_memories, add_memory
from fastapi import HTTPException
from pypdf import PdfReader
from io import BytesIO
import asyncio
import base64
import json
import os
import re
import threading
import sys
from typing import Any
from urllib.parse import urlsplit
from uuid import UUID, uuid4

from langchain_core.callbacks import BaseCallbackHandler

load_dotenv()

DB_URL = os.getenv("DATABASE_URL")

tools = [plotly, search_career_documents, log_job_application, get_job_application, generate_interview_questions, analyze_jd_match, save_user_memories, delete_user_memories_tool, delete_job_applications, tavily_web_search]

gemini_llm = ChatGoogleGenerativeAI(model='gemini-2.5-flash', temperature=0)
gemini_llm = gemini_llm.bind_tools(tools)

ollama_llm = ChatOllama(model='qwen2.5:7b', temperature=0)
ollama_llm = ollama_llm.bind_tools(tools)

llm = gemini_llm.with_fallbacks([ollama_llm])

connection = ConnectionPool(
    conninfo=DB_URL,
    min_size=1,
    max_size=10,
    max_idle=240,
    check=ConnectionPool.check_connection,
    kwargs={
        "autocommit": True,
        "prepare_threshold": 0,
        "keepalives": 1,
        "keepalives_idle": 30,
        "keepalives_interval": 10,
        "keepalives_count": 5,
    },
)

model = create_agent(llm)
memory = PostgresSaver(connection)
memory.setup()

class State(TypedDict):
    """Messages have the type of list. The add_messages function in the annotation defines how this state should be updated. (in our case it appends messages to the list rather than overwriting them)"""
    messages: Annotated[list, add_messages]
    thread_summary: Optional[str]


_CHART_REQUEST_TERMS = re.compile(
    r"\b(?:charts?|graphs?|plots?|visuali[sz]ations?)\b", re.IGNORECASE
)
_CHART_REQUEST_ACTIONS = re.compile(
    r"\b(?:show|display|make|create|generate|draw|render|give|provide|"
    r"dikha(?:o|na)?|bana(?:o|na)?|banake)\b",
    re.IGNORECASE,
)


def _requests_chart(messages: list) -> bool:
    human_message = next(
        (message for message in reversed(messages) if isinstance(message, HumanMessage)),
        None,
    )
    if human_message is None:
        return False

    content = human_message.content
    if isinstance(content, list):
        content = " ".join(
            block.get("text", "")
            for block in content
            if isinstance(block, dict) and isinstance(block.get("text"), str)
        )
    if not isinstance(content, str):
        return False

    return bool(
        _CHART_REQUEST_TERMS.search(content)
        and _CHART_REQUEST_ACTIONS.search(content)
    )


def _sanitize_context_messages(messages: list) -> list:
    """Return a Gemini-safe message window.

    Gemini requires that an assistant turn with tool/function calls comes
    immediately after a user turn or after a function response turn, and that
    each tool response corresponds to a preceding tool call in the same turn.
    Slicing history can orphan these messages, so we trim to a valid sequence.
    """
    sanitized = list(messages)

    # Drop leading messages that cannot validly start the context.
    # A ToolMessage needs a preceding AI tool-call message; an AI tool-call
    # message needs a preceding user/tool-response turn (not SystemMessage).
    while sanitized:
        first = sanitized[0]
        if isinstance(first, ToolMessage):
            sanitized.pop(0)
            continue
        if isinstance(first, AIMessage) and getattr(first, "tool_calls", None):
            sanitized.pop(0)
            continue
        break

    # Remove orphaned tool-call groups and orphaned tool responses.
    result: list = []
    i = 0
    while i < len(sanitized):
        msg = sanitized[i]
        if isinstance(msg, AIMessage) and getattr(msg, "tool_calls", None):
            tool_call_ids = set()
            for tc in (msg.tool_calls or []):
                tc_id = tc.get("id") if isinstance(tc, dict) else getattr(tc, "id", None)
                if tc_id:
                    tool_call_ids.add(tc_id)
            # Collect contiguous following tool messages that belong to this call.
            j = i + 1
            matched_ids: set[str] = set()
            while j < len(sanitized) and isinstance(sanitized[j], ToolMessage):
                tc_id = getattr(sanitized[j], "tool_call_id", None)
                if tc_id in tool_call_ids:
                    matched_ids.add(tc_id)
                j += 1
            # Keep the group only if all tool calls have responses.
            if tool_call_ids and tool_call_ids == matched_ids:
                result.extend(sanitized[i:j])
                i = j
                continue
            # Incomplete group: drop the AI tool-call message and its partial tool messages.
            i = j
            continue

        if isinstance(msg, ToolMessage):
            # Orphan tool response (no matching preceding tool-call group kept).
            i += 1
            continue

        result.append(msg)
        i += 1

    # Gemini also rejects an AI tool-call message if it ends up last? No, but
    # in our graph this shouldn't happen. Still, ensure we don't end on a
    # dangling tool-call AI message without responses.
    while result:
        last = result[-1]
        if isinstance(last, AIMessage) and getattr(last, "tool_calls", None):
            result.pop()
            continue
        break

    return result


def _sanitize_orphaned_tool_calls(messages: list) -> list:
    """Drop tool-call turns that are not complete and immediately contiguous."""
    result: list = []
    i = 0
    while i < len(messages):
        message = messages[i]
        if isinstance(message, AIMessage) and getattr(message, "tool_calls", None):
            call_ids = {
                call.get("id") if isinstance(call, dict) else getattr(call, "id", None)
                for call in message.tool_calls
            }
            call_ids.discard(None)

            j = i + 1
            response_ids = set()
            while j < len(messages) and isinstance(messages[j], ToolMessage):
                if getattr(messages[j], "tool_call_id", None) in call_ids:
                    response_ids.add(messages[j].tool_call_id)
                j += 1

            previous = result[-1] if result else None
            valid_previous = isinstance(previous, (HumanMessage, ToolMessage))
            if valid_previous and call_ids and call_ids == response_ids:
                result.append(message)
                result.extend(messages[i + 1:j])
            i = j
            continue

        if isinstance(message, ToolMessage):
            i += 1
            continue

        result.append(message)
        i += 1

    while result:
        last = result[-1]
        if isinstance(last, AIMessage) and getattr(last, "tool_calls", None):
            result.pop()
            continue
        break
    return result


def getHistory(thread_id:str) -> list[dict]:
    
    config = {"configurable":{"thread_id":thread_id}}
    getGraphState = graph.get_state(config)

    mesg = getGraphState.values.get("messages",[])
    chatHistory = list()
    pending_chart_urls = []

    for m in mesg:
        if isinstance(m, HumanMessage):
            pending_chart_urls = []
            chatHistory.append({"role":"user", "content":m.content})
        elif isinstance(m, ToolMessage):
            chart_url = _chart_url_from_tool_message(m)
            if chart_url and chart_url not in pending_chart_urls:
                pending_chart_urls.append(chart_url)
        elif isinstance(m, AIMessage):
            if not extract_text(m.content).strip():
                continue
            chatHistory.append({
                "role":"ai",
                "content":m.content,
                "chart_urls": list(pending_chart_urls),
            })
            pending_chart_urls = []

    return chatHistory

def chatResponse(state: State, config: RunnableConfig) -> dict:
    user_id = config['configurable']['user_id']
    user_memories = get_memory(user_id)
    messages = state["messages"]
    human_count = sum(isinstance(message, HumanMessage) for message in messages)
    thread_summary = state.get("thread_summary")

    if human_count >= 20 and not thread_summary:
        older_messages = messages[:-8]
        summary_text = "\n".join(
            f"{'User' if isinstance(message, HumanMessage) else 'Assistant'}: "
            f"{_sanitize_content(getattr(message, 'content', ''))}"
            for message in older_messages
        )[:12_000]
        try:
            summary_result = llm.invoke(
                [
                    SystemMessage(
                        content="Create a compact career assistant conversation summary. "
                        "Preserve names, roles, job applications, interview dates, "
                        "preferences, constraints, decisions, and unresolved requests."
                    ),
                    HumanMessage(content=summary_text),
                ]
            )
            thread_summary = extract_text(summary_result.content).strip()
        except Exception as exc:
            print(f"[CHECKPOINT WARN] Could not summarize thread: {exc}")
            thread_summary = None

    context_messages = _sanitize_context_messages(
        _sanitize_orphaned_tool_calls(messages[-10:])
    )
    summary_header = (
        f"\n\nRolling conversation summary:\n{thread_summary}"
        if thread_summary
        else ""
    )
    latest_user_index = next(
        (
            index
            for index in range(len(state["messages"]) - 1, -1, -1)
            if isinstance(state["messages"][index], HumanMessage)
        ),
        -1,
    )
    chart_already_called = any(
        isinstance(message, ToolMessage) and message.name == "plotly"
        for message in state["messages"][latest_user_index + 1 :]
    )

    SYSTEM = f"""You are a career and interview preparation assistant.

Known user memories and uploaded documents:
{user_memories}

Rules:
- Use your tools whenever the user asks about detailed contents of their resume, skills, projects, JD match, interview practice, or tracking/listing job applications.
- Whenever the user asks to show, create, or display a chart, graph, or visualization of their application tracker, always call the `plotly` tool, even if you have already retrieved the underlying counts with another tool.
- Never claim that a chart was generated or rendered unless the `plotly` tool returned successfully.
- For application submission counts, filter only on `date_applied`; for recently updated statuses, filter only on `updated_at`. Never combine these date ranges.
- You may directly reference high-level facts listed in the known user memories above (such as uploaded filenames and document summaries).
- Never claim you saved, updated, or retrieved an application or deeper resume detail without calling the appropriate tool first.
- When the user asks to delete job applications, call `delete_job_applications` with every explicitly provided filter (company, role, role track, status, source, applied-date range, and/or updated-date range). Multiple filters are combined. If the user asks for an unfiltered deletion, ask what scope they mean instead of deleting.
- Never claim that job applications were deleted unless `delete_job_applications` returned a successful deletion result.
- Rely ONLY on facts in your memory, returned by your tools, or stated in the conversation. Do not guess or fabricate details.
- For casual greetings (like "hi", "hello"), respond naturally without calling tools.
- If not sure about any question related to job application database do not suggest the use to look into the databse itself and use tools or commands to retrieve/update the information. Instead, inform that you have saved it in your memory and will retrieve it for them when they ask for it.
- Use the tavily search engine tool for any web search queries. Do not provide any web search results without using the tool.
- Never include markdown image tags like ![chart](/charts/...) or raw chart JSON in replies; the chart is rendered automatically."""
    SYSTEM += summary_header

    result = llm.invoke([SystemMessage(content=SYSTEM)] + context_messages)
    if _requests_chart(state["messages"]) and not chart_already_called:
        tool_calls = list(result.tool_calls)
        if not any(tool_call["name"] == "plotly" for tool_call in tool_calls):
            tool_calls.append(
                {
                    "name": "plotly",
                    "args": {"charts": "bar", "group_by": "status"},
                    "id": uuid4().hex,
                    "type": "tool_call",
                }
            )
            result = AIMessage(content=result.content, tool_calls=tool_calls)
    return {
        "messages": [result],
        **({"thread_summary": thread_summary} if thread_summary else {}),
    }

graph_builder = StateGraph(State)
graph_builder.add_node("llmchatbot", chatResponse)
tools_node = ToolNode(tools=tools)
graph_builder.add_node("tools",tools_node)
graph_builder.add_conditional_edges("llmchatbot", tools_condition)
graph_builder.add_edge("tools","llmchatbot")
graph_builder.add_edge(START, "llmchatbot")
# graph_builder.add_edge("llmchatbot", END)

graph = graph_builder.compile(checkpointer=memory)


def prune_thread_checkpoints(thread_id: str, keep: int = 2) -> None:
    """Keep only the latest checkpoints for a thread."""
    if keep < 1:
        return
    write_deleted = 0
    blob_deleted = 0
    checkpoint_deleted = 0
    try:
        with connection.connection() as conn:
            with conn.cursor() as cursor:
                cursor.execute(
                    """
                    SELECT checkpoint_id, checkpoint_ns
                    FROM checkpoints
                    WHERE thread_id = %s
                    ORDER BY checkpoint_id DESC
                    LIMIT %s
                    """,
                    (thread_id, keep),
                )
                retained = cursor.fetchall()
                if not retained:
                    return

                retained_ids = [row[0] for row in retained]
                retained_namespaces = list({row[1] or "" for row in retained})
                if retained_ids:
                    placeholders = ", ".join(["%s"] * len(retained_ids))
                    cursor.execute(
                        f"DELETE FROM checkpoint_writes "
                        f"WHERE thread_id = %s AND checkpoint_id NOT IN ({placeholders})",
                        (thread_id, *retained_ids),
                    )
                    write_deleted = cursor.rowcount
                if retained_namespaces:
                    placeholders = ", ".join(["%s"] * len(retained_namespaces))
                    cursor.execute(
                        f"DELETE FROM checkpoint_blobs "
                        f"WHERE thread_id = %s "
                        f"AND ("
                        f"COALESCE(checkpoint_ns, '') NOT IN ({placeholders}) "
                        f"OR ("
                        f"EXISTS ("
                        f"SELECT 1 FROM checkpoint_writes rw "
                        f"WHERE rw.thread_id = %s "
                        f"AND rw.checkpoint_id IN ({placeholders})"
                        f") "
                        f"AND NOT EXISTS ("
                        f"SELECT 1 FROM checkpoint_writes rw "
                        f"WHERE rw.thread_id = checkpoint_blobs.thread_id "
                        f"AND rw.checkpoint_ns = checkpoint_blobs.checkpoint_ns "
                        f"AND rw.channel = checkpoint_blobs.channel "
                        f"AND rw.checkpoint_id IN ({placeholders})"
                        f")"
                        f")"
                        f")",
                        (
                            thread_id,
                            *retained_namespaces,
                            thread_id,
                            *retained_ids,
                            *retained_ids,
                        ),
                    )
                    blob_deleted = cursor.rowcount
                placeholders = ", ".join(["%s"] * len(retained_ids))
                cursor.execute(
                    f"DELETE FROM checkpoints "
                    f"WHERE thread_id = %s AND checkpoint_id NOT IN ({placeholders})",
                    (thread_id, *retained_ids),
                )
                checkpoint_deleted = cursor.rowcount
                print(
                    f"[CHECKPOINT PRUNE] thread={thread_id} "
                    f"retained={len(retained_ids)} "
                    f"writes_deleted={write_deleted} "
                    f"checkpoints_deleted={checkpoint_deleted} "
                    f"blobs_deleted={blob_deleted}"
                )
    except Exception as exc:
        print(
            f"[CHECKPOINT ERROR] Could not prune thread {thread_id}: "
            f"{type(exc).__name__}: {exc}",
            file=sys.stderr,
        )


def delete_thread_checkpoints(thread_id: str) -> None:
    """Delete every LangGraph checkpoint row belonging to a thread."""
    try:
        memory.delete_thread(thread_id)
    except Exception as exc:
        print(f"[CHECKPOINT WARN] PostgresSaver delete failed for {thread_id}: {exc}")

    try:
        with connection.connection() as conn:
            with conn.cursor() as cursor:
                cursor.execute(
                    "DELETE FROM checkpoint_writes WHERE thread_id = %s", (thread_id,)
                )
                cursor.execute(
                    "DELETE FROM checkpoint_blobs WHERE thread_id = %s", (thread_id,)
                )
                cursor.execute(
                    "DELETE FROM checkpoints WHERE thread_id = %s", (thread_id,)
                )
    except Exception as exc:
        print(f"[CHECKPOINT WARN] Direct delete failed for {thread_id}: {exc}")


def _sanitize_content(content: Any) -> str:
    if isinstance(content, str):
        if len(content) > 20_000:
            return content[:20_000] + "\n[content truncated]"
        return content
    if isinstance(content, list):
        text_parts = []
        for block in content:
            if isinstance(block, dict):
                if block.get("type") == "text" and isinstance(block.get("text"), str):
                    text_parts.append(block["text"])
            else:
                text_parts.append(str(block))
        return "\n".join(text_parts).strip() or "[image attachment]"
    if isinstance(content, dict):
        return str(content.get("text", "[structured attachment]"))[:20_000]
    return str(content)[:20_000]


def sanitize_thread_checkpoints(thread_id: str, chatGraph: StateGraph = graph) -> None:
    """Replace large or base64-heavy message content in the latest checkpoint."""
    try:
        config = {"configurable": {"thread_id": thread_id}}
        snapshot = chatGraph.get_state(config)
        messages = snapshot.values.get("messages", []) if snapshot.values else []
        if not messages:
            return

        removals = []
        replacements = []
        for message in messages:
            content = getattr(message, "content", None)
            if isinstance(content, list) and any(
                isinstance(block, dict)
                and (
                    block.get("type") in {"image_url", "image"}
                    or "image_url" in block
                    or str(block.get("url", "")).startswith("data:")
                )
                for block in content
            ):
                removals.append(RemoveMessage(id=message.id))
                replacements.append(
                    HumanMessage(id=message.id, content=_sanitize_content(content))
                )
            elif isinstance(content, str) and len(content) > 20_000:
                removals.append(RemoveMessage(id=message.id))
                if isinstance(message, HumanMessage):
                    replacements.append(
                        HumanMessage(id=message.id, content=_sanitize_content(content))
                    )
                elif isinstance(message, AIMessage):
                    replacements.append(
                        AIMessage(id=message.id, content=_sanitize_content(content))
                    )
                elif isinstance(message, ToolMessage):
                    replacements.append(
                        ToolMessage(
                            id=message.id,
                            content=_sanitize_content(content),
                            tool_call_id=message.tool_call_id,
                            name=message.name,
                        )
                    )

        if removals:
            chatGraph.update_state(config, {"messages": removals + replacements})
    except Exception as exc:
        print(f"[CHECKPOINT WARN] Could not sanitize thread {thread_id}: {exc}")

def extract_text(content) -> str:
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return "".join(block.get("text","") if isinstance(block, dict) else str(block) for block in content)
    if isinstance(content,dict):
        return content.get("text", str(content))
    return str(content)


def _build_message_content(
    human_message: str,
    file_byte: Optional[bytes],
    mime_byte: Optional[str],
    filename: Optional[str],
):
    mime = (mime_byte or "").lower()

    match mime:
        case "":
            return human_message

        case "image/png" | "image/jpeg" | "image/webp":
            b64_image = base64.b64encode(file_byte).decode("utf-8")
            prompt = human_message.strip() or "Analyze this image and help me with it."
            return [
                {"type": "text", "text": prompt},
                {
                    "type": "image_url",
                    "image_url": {"url": f"data:{mime};base64,{b64_image}"},
                },
            ]

        case "application/pdf":
            reader = PdfReader(BytesIO(file_byte))
            extracted_text = "\n".join(page.extract_text() or "" for page in reader.pages).strip()
            prompt = human_message.strip() or "Summarize and analyze this attached PDF."
            return f"[Attached PDF: {filename}]\n{extracted_text}\n\n{prompt}"

        case "text/plain" | "text/markdown":
            extracted_text = file_byte.decode("utf-8", errors="replace").strip()
            prompt = human_message.strip() or "Summarize and analyze this attached file."
            return f"[Attached File: {filename}]\n{extracted_text}\n\n{prompt}"

        case _:
            raise HTTPException(status_code=400, detail=f"Unsupported file type: {mime}")


_CHART_MARKDOWN_RE = re.compile(r"!\[.*?\]\(/charts/.*?\.(?:png|jpg|svg)\)")


def _strip_chart_markdown(text: str) -> str:
    return _CHART_MARKDOWN_RE.sub("", text).strip()


def _chart_url_from_tool_message(message) -> Optional[str]:
    artifact = getattr(message, "artifact", None)
    if isinstance(artifact, dict) and isinstance(artifact.get("chart_url"), str):
        return artifact["chart_url"]
    if isinstance(message.content, str):
        try:
            parsed = json.loads(message.content)
        except json.JSONDecodeError:
            return None
        if isinstance(parsed, dict) and isinstance(parsed.get("chart_url"), str):
            return parsed["chart_url"]
    return None


def _response_details(messages):
    content_response = messages[-1].content
    chart_urls = []
    latest_user_message = max(
        (index for index, chat_message in enumerate(messages) if isinstance(chat_message, HumanMessage)),
        default=-1,
    )
    for chat_message in messages[latest_user_message + 1:]:
        if not isinstance(chat_message, ToolMessage):
            continue
        chart_url = _chart_url_from_tool_message(chat_message)
        if chart_url and chart_url not in chart_urls:
            chart_urls.append(chart_url)

    if isinstance(content_response, dict) and "chart_url" in content_response:
        chart_url = content_response["chart_url"]
        if chart_url and chart_url not in chart_urls:
            chart_urls.append(chart_url)
        content_response = content_response.get("text", "")

    return _strip_chart_markdown(extract_text(content_response)), chart_urls


def _extract_web_sources(output):
    if hasattr(output, "content"):
        output = output.content
    if isinstance(output, list):
        output = "\n".join(
            item.get("text", "") if isinstance(item, dict) else str(item)
            for item in output
        )
    if not isinstance(output, str):
        return []

    sources = []
    seen_urls = set()
    for title, url in re.findall(r"-\s*(.*?)\s+\((https?://[^)\s]+)\)", output):
        parsed_url = urlsplit(url)
        if parsed_url.scheme not in {"http", "https"} or not parsed_url.netloc or url in seen_urls:
            continue
        seen_urls.add(url)
        sources.append({"title": title.strip(), "url": url})
    return sources


class _ToolEventHandler(BaseCallbackHandler):
    def __init__(self, loop, event_queue):
        self.loop = loop
        self.event_queue = event_queue
        self._active_tools: dict[UUID, str] = {}
        self._lock = threading.Lock()

    def _emit(self, event):
        self.loop.call_soon_threadsafe(self.event_queue.put_nowait, event)

    def on_tool_start(
        self,
        serialized: dict[str, Any],
        input_str: str,
        *,
        run_id: UUID,
        inputs: Optional[dict[str, Any]] = None,
        **kwargs: Any,
    ) -> None:
        tool_name = serialized.get("name") or serialized.get("kwargs", {}).get("name")
        if not tool_name:
            return

        with self._lock:
            self._active_tools[run_id] = tool_name
        if tool_name != "tavily_web_search":
            return

        tool_input = inputs or {}
        if not tool_input:
            try:
                tool_input = json.loads(input_str)
            except json.JSONDecodeError:
                tool_input = {}
        query = tool_input.get("query", "") if isinstance(tool_input, dict) else str(tool_input)
        self._emit({"type": "tool_start", "query": query})

    def on_tool_end(self, output: Any, *, run_id: UUID, **kwargs: Any) -> None:
        with self._lock:
            tool_name = self._active_tools.pop(run_id, None)
        if tool_name == "tavily_web_search":
            self._emit({"type": "tool_end", "sources": _extract_web_sources(output)})
        elif tool_name == "plotly":
            chart_url = _chart_url_from_tool_message(output)
            if chart_url:
                self._emit({"type": "chart", "url": chart_url})


def _invoke_chat_graph(
    human_message: str,
    user_id: str,
    thread_id: str,
    file_byte: Optional[bytes],
    mime_byte: Optional[str],
    filename: Optional[str],
    chatGraph,
    callbacks: Optional[list[BaseCallbackHandler]] = None,
    fallback_messages: Optional[list[dict]] = None,
):
    config = {
        "configurable": {"thread_id": thread_id, "user_id": user_id},
        "metadata": {"thread_id": thread_id},
    }
    if callbacks:
        config["callbacks"] = callbacks
    if fallback_messages:
        try:
            snapshot = chatGraph.get_state(config)
            if not snapshot.values or not snapshot.values.get("messages"):
                hydrated = []
                for cached in fallback_messages[-10:]:
                    content = str(cached.get("content", "")).strip()
                    if not content:
                        continue
                    if cached.get("role") == "assistant":
                        hydrated.append(AIMessage(content=_sanitize_content(content)))
                    else:
                        hydrated.append(HumanMessage(content=_sanitize_content(content)))
                if hydrated:
                    chatGraph.update_state(config, {"messages": hydrated})
        except Exception as exc:
            print(f"[CHECKPOINT WARN] Could not hydrate thread {thread_id}: {exc}")
    message_content = _build_message_content(human_message, file_byte, mime_byte, filename)
    try:
        return chatGraph.invoke(
            {"messages": [HumanMessage(content=message_content)]},
            config=config,
        )
    finally:
        sanitize_thread_checkpoints(thread_id, chatGraph)
        prune_thread_checkpoints(thread_id)


def _responseChatBot(_humanMessage: str, user_id:str, thread_id:str = 'default_user', file_byte: Optional[bytes] = None, mime_byte: Optional[str] = None, filename: Optional[str] = None, chatGraph: StateGraph = graph, fallback_messages: Optional[list[dict]] = None):
    response = _invoke_chat_graph(
        _humanMessage,
        user_id,
        thread_id,
        file_byte,
        mime_byte,
        filename,
        chatGraph,
        fallback_messages=fallback_messages,
    )
    return _response_details(response["messages"])


async def _streamResponseChatBot(
    human_message: str,
    user_id: str,
    thread_id: str,
    file_byte: Optional[bytes] = None,
    mime_byte: Optional[str] = None,
    filename: Optional[str] = None,
    chatGraph=graph,
    fallback_messages: Optional[list[dict]] = None,
):
    loop = asyncio.get_running_loop()
    event_queue = asyncio.Queue()
    callback_handler = _ToolEventHandler(loop, event_queue)

    def invoke_graph():
        try:
            result = _invoke_chat_graph(
                human_message,
                user_id,
                thread_id,
                file_byte,
                mime_byte,
                filename,
                chatGraph,
                [callback_handler],
                fallback_messages=fallback_messages,
            )
            return result
        finally:
            loop.call_soon_threadsafe(event_queue.put_nowait, None)

    invocation = asyncio.create_task(asyncio.to_thread(invoke_graph))
    while True:
        event = await event_queue.get()
        if event is None:
            break
        yield event

    response = await invocation
    messages = response.get("messages", [])
    if not messages:
        raise RuntimeError("The chat graph completed without returning messages.")
    response_text, chart_urls = _response_details(messages)
    yield {
        "type": "complete",
        "AIMessage": response_text,
        "chart_urls": chart_urls,
        "chart_url": chart_urls[0] if chart_urls else None,
    }

def delete_user_checkpoints(thread_ids: list[str]):
    if not thread_ids:
        return
    for tid in thread_ids:
        memory.delete_thread(tid)  # module-level PostgresSaver instance
