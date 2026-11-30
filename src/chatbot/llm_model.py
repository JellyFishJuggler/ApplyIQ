# import sqlite3
# from langgraph.checkpoint.sqlite import SqliteSaver

from langgraph.checkpoint.postgres import PostgresSaver
from psycopg_pool import ConnectionPool

import langchain
from langchain_core.messages import HumanMessage, SystemMessage, AIMessage
from langchain.agents import create_agent
from langchain_google_genai import ChatGoogleGenerativeAI
from langchain_ollama import ChatOllama
from langgraph.graph import StateGraph, START, END
from langgraph.graph.message import add_messages
from langgraph.prebuilt import ToolNode, tools_condition
# from langgraph.checkpoint.memory import InMemorySaver
from langchain_core.runnables import RunnableConfig
# from langgraph.prebuilt import create_react_agent
from dotenv import load_dotenv
# from pydantic import BaseModel
from typing_extensions import TypedDict, Annotated

from src.chatbot.llm.rag import retrieve_context
from src.chatbot.llm.tools import search_career_documents, log_job_application, get_job_application, generate_interview_questions, analyze_jd_match
from src.chatbot.memory import get_memory
from .config import DATA_DIR
import os

load_dotenv()

DB_URL = os.getenv("DATABASE_URL")

tools = [search_career_documents, log_job_application, get_job_application, generate_interview_questions, analyze_jd_match]

gemini_llm = ChatGoogleGenerativeAI(model='gemini-2.5-flash', temperature=0)
gemini_llm = gemini_llm.bind_tools(tools)

ollama_llm = ChatOllama(model='qwen2.5:7b', temperature=0)
ollama_llm = ollama_llm.bind_tools(tools)

llm = gemini_llm.with_fallbacks([ollama_llm])

# CHECKPOINT_DB_PATH = str(DATA_DIR / "chat_memory.db")
connection = ConnectionPool(
    conninfo=DB_URL,
    max_size=10,
    kwargs={
        "autocommit":True,
        "prepare_threshold":0
    }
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


def _responseChatBot(_humanMessage: str, user_id:str, thread_id:str = 'default_user', chatGraph: StateGraph = graph):

    config = {"configurable":{"thread_id":thread_id, "user_id":user_id}}
    response = graph.invoke({"messages":[HumanMessage(_humanMessage)]}, config=config)
    # print(f'Type of response : {type(response)} || Response: {response}')
    content_response = response["messages"][-1].content
    return extract_text(content_response)

def delete_user_checkpoints(thread_ids: list[str]):
    if not thread_ids:
        return
    for tid in thread_ids:
        memory.delete_thread(tid)  # module-level SqliteSaver instance
