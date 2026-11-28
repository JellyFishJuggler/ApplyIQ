import os
import sqlite3
from uuid import uuid4
from datetime import datetime, timezone

from langchain_core.messages import HumanMessage, SystemMessage
from langchain_google_genai import ChatGoogleGenerativeAI

llm = ChatGoogleGenerativeAI(model='gemini-2.5-flash', temperature=0)


APP_DB_PATH = os.path.expanduser("~/.local/share/chatbot_data/user_memory.db")


def init_memory_db():
    with sqlite3.connect(APP_DB_PATH) as conn:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS user_memories (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id TEXT NOT NULL,
                category TEXT NOT NULL,
                fact TEXT NOT NULL,
                updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        """)

def add_memory(user_id: str, fact: str, category: str = "general"):
    user_id = user_id.strip()
    fact = fact.strip()
    now = datetime.now(timezone.utc).isoformat()

    with sqlite3.connect(APP_DB_PATH) as conn:
        exists = conn.execute(
            "SELECT id FROM user_memories WHERE user_id = ? AND fact = ?",
            (user_id, fact)
        ).fetchone()

        if exists:
            conn.execute(
                "UPDATE user_memories SET updated_at = ? WHERE id = ?",
                (now, exists[0])
            )
        else:
            conn.execute(
                "INSERT INTO user_memories (id, user_id, category, fact, updated_at) VALUES (?, ?, ?, ?)",
                (user_id, category, fact, now)
            ) 

def get_memory(user_id:str) -> str:

    with sqlite3.connect(APP_DB_PATH) as conn:
        row = conn.execute(
                f"""
                SELECT category, fact
                FROM user_memories
                WHERE user_id = ?
                """, (user_id,)
            ).fetchall()

    if not row:
        return "No saved memories yet."
    return "\n".join(f'-[{cat}] {fact}' for cat, fact in row)


def extract_and_save_memory(user_id:str, filename:str | None, raw_text:str):
    raw_text_slice = raw_text[:1500].strip()

    if not raw_text_slice:
        return 

    system_prompt = (
        "You are a metadata extractor. Read the document snippet and output ONLY ONE "
        "concise, factual sentence identifying: (1) the document type (e.g., Resume, "
        "Project Report, Research Paper, Job Description), (2) its title or main topic, "
        "and (3) the full names of the candidate or all authors. "
        "Do not include intro phrases, bullet points, or speculation."
    )

    human_prompt = f"Filename: {filename}\n\nDocument text:\n{raw_text_slice}"

    response = llm.invoke([SystemMessage(content=system_prompt), HumanMessage(content=human_prompt)])

    summary = response.content.strip()
    if summary:
        add_memory(user_id=user_id, fact=f"Uploadead '{filename}' : {summary}", category="document")

def delete_user_memories(user_id: str):
    init_memory_db()
    with sqlite3.connect(APP_DB_PATH) as conn:
        conn.execute("DELETE FROM user_memories WHERE user_id = ?", (user_id,))

os.makedirs(os.path.dirname(APP_DB_PATH), exist_ok=True)
init_memory_db()