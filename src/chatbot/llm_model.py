from langgraph.checkpoint.postgres import PostgresSaver
from psycopg_pool import ConnectionPool

from langchain_core.messages import HumanMessage, SystemMessage, AIMessage, ToolMessage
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

from chatbot.memory import delete_user_memories
from chatbot.memory import delete_user_memories
from src.chatbot.llm.rag import retrieve_context
from src.chatbot.llm.tools import plotly, search_career_documents, log_job_application, get_job_application, generate_interview_questions, analyze_jd_match, save_user_memories, delete_user_memories_tool
from src.chatbot.memory import get_memory, delete_user_memories, add_memory
from fastapi import HTTPException
from pypdf import PdfReader
from io import BytesIO
import base64
import json
import os

load_dotenv()

DB_URL = os.getenv("DATABASE_URL")

tools = [plotly, search_career_documents, log_job_application, get_job_application, generate_interview_questions, analyze_jd_match, save_user_memories, delete_user_memories_tool]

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


def getHistory(thread_id:str) -> list[str]:
    
    config = {"configurable":{"thread_id":thread_id}}
    getGraphState = graph.get_state(config)

    mesg = getGraphState.values.get("messages",[])
    chatHistory = list()

    for m in mesg:
        if isinstance(m, HumanMessage):
            chatHistory.append({"role":"user", "content":m.content})
        elif isinstance(m, AIMessage):
            chatHistory.append({"role":"ai", "content":m.content})

    return chatHistory

def chatResponse(state: State, config: RunnableConfig) -> dict:
    user_id = config['configurable']['user_id']
    user_memories = get_memory(user_id)

    SYSTEM = f"""You are a career and interview preparation assistant.

Known user memories and uploaded documents:
{user_memories}

Rules:
- Use your tools whenever the user asks about detailed contents of their resume, skills, projects, JD match, interview practice, or tracking/listing job applications.
- For application submission counts, filter only on `date_applied`; for recently updated statuses, filter only on `updated_at`. Never combine these date ranges.
- You may directly reference high-level facts listed in the known user memories above (such as uploaded filenames and document summaries).
- Never claim you saved, updated, or retrieved an application or deeper resume detail without calling the appropriate tool first.
- Rely ONLY on facts in your memory, returned by your tools, or stated in the conversation. Do not guess or fabricate details.
- For casual greetings (like "hi", "hello"), respond naturally without calling tools."""

    result = llm.invoke([SystemMessage(content=SYSTEM)] + state["messages"])
    return {"messages": [result]} 

graph_builder = StateGraph(State)
graph_builder.add_node("llmchatbot", chatResponse)
tools_node = ToolNode(tools=tools)
graph_builder.add_node("tools",tools_node)
graph_builder.add_conditional_edges("llmchatbot", tools_condition)
graph_builder.add_edge("tools","llmchatbot")
graph_builder.add_edge(START, "llmchatbot")
# graph_builder.add_edge("llmchatbot", END)

graph = graph_builder.compile(checkpointer=memory)

def extract_text(content) -> str:
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return "".join(block.get("text","") if isinstance(block, dict) else str(BlockingIOError) for block in content)
    if isinstance(content,dict):
        return content.get("text", str(content))
    return str(content)


def _responseChatBot(_humanMessage: str, user_id:str, thread_id:str = 'default_user', file_byte: Optional[bytes] = None, mime_byte: Optional[str] = None, filename: Optional[str] = None, chatGraph: StateGraph = graph):

    config = {
        "configurable": {"thread_id": thread_id, "user_id": user_id},
        "metadata": {"thread_id": thread_id},
    }

    mime = (mime_byte or "").lower()
    
    match mime:
         case "":
             message_content = _humanMessage

         case "image/png" | "image/jpeg" | "image/webp":
             b64_image = base64.b64encode(file_byte).decode("utf-8")
             prompt = _humanMessage.strip() or "Analyze this image and help me with it."
             message_content = [
                 {"type": "text", "text": prompt},
                 {
                     "type": "image_url",
                     "image_url": {"url": f"data:{mime};base64,{b64_image}"},
                 },
             ]

         case "application/pdf":
             reader = PdfReader(BytesIO(file_byte))
             extracted_text = "\n".join(page.extract_text() or "" for page in reader.pages).strip()
             prompt = _humanMessage.strip() or "Summarize and analyze this attached PDF."
             message_content = f"[Attached PDF: {filename}]\n{extracted_text}\n\n{prompt}"

         case "text/plain" | "text/markdown":
             extracted_text = file_byte.decode("utf-8", errors="replace").strip()
             prompt = _humanMessage.strip() or "Summarize and analyze this attached file."
             message_content = f"[Attached File: {filename}]\n{extracted_text}\n\n{prompt}"

         case _:
             raise HTTPException(status_code=400, detail=f"Unsupported file type: {mime}")

    response = chatGraph.invoke({"messages": [HumanMessage(content=message_content)]}, config=config)
    content_response = response["messages"][-1].content

    chart_url = None
    messages = response["messages"]
    latest_user_message = max(
        (index for index, chat_message in enumerate(messages) if isinstance(chat_message, HumanMessage)),
        default=-1,
    )
    for chat_message in messages[latest_user_message + 1:]:
        if not isinstance(chat_message, ToolMessage) or not isinstance(chat_message.content, str):
            continue
        try:
            tool_result = json.loads(chat_message.content)
        except json.JSONDecodeError:
            continue
        if isinstance(tool_result, dict) and isinstance(tool_result.get("chart_url"), str):
            chart_url = tool_result["chart_url"]

    if isinstance(content_response, dict) and "chart_url" in content_response:
        chart_url = content_response["chart_url"] or chart_url
        content_response = content_response.get("text", "")

    return extract_text(content_response), chart_url

def delete_user_checkpoints(thread_ids: list[str]):
    if not thread_ids:
        return
    for tid in thread_ids:
        memory.delete_thread(tid)  # module-level PostgresSaver instance
