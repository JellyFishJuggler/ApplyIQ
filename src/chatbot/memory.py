from datetime import datetime, timezone

from langchain_core.messages import HumanMessage, SystemMessage
from langchain_google_genai import ChatGoogleGenerativeAI
from langchain_ollama import ChatOllama
from sqlalchemy import Column, DateTime, Integer, String, Text

from chatbot.database import Base, engine, sessionMaker


gemini_llm = ChatGoogleGenerativeAI(
    model="gemini-2.5-flash", temperature=0, max_retries=1
)
ollama_llm = ChatOllama(model="qwen2.5:7b", temperature=0)
llm = gemini_llm.with_fallbacks([ollama_llm])


class UserMemory(Base):
    __tablename__ = "user_memories"
    __table_args__ = {"extend_existing": True}

    id = Column(Integer, primary_key=True, autoincrement=True)
    user_id = Column(String, index=True, nullable=False)
    category = Column(String, index=True, nullable=False)
    fact = Column(Text, nullable=False)
    updated_at = Column(
        DateTime(timezone=True), default=lambda: datetime.now(timezone.utc)
    )


Base.metadata.create_all(bind=engine)


def add_memory(user_id: str, fact: str, category: str = "general"):
    """Save or update a fact associated with a user's long-term memory."""
    clean_user = user_id.strip()
    clean_fact = fact.strip()

    with sessionMaker() as conn:
        memory_status = (
            conn.query(UserMemory)
            .filter(UserMemory.user_id == clean_user, UserMemory.fact == clean_fact)
            .first()
        )
        if memory_status:
            memory_status.updated_at = datetime.now(timezone.utc)
        else:
            conn.add(
                UserMemory(
                    user_id=clean_user, category=category, fact=clean_fact
                )
            )
        conn.commit()


def get_memory(user_id: str) -> str:
    """Return all saved memory facts for a user."""
    with sessionMaker() as conn:
        rows = (
            conn.query(UserMemory.category, UserMemory.fact)
            .filter(UserMemory.user_id == user_id.strip())
            .all()
        )
        if rows:
            return "\n".join(f"- [{cat}] {fact}" for cat, fact in rows)
        return "No saved memories yet."


def extract_and_save_memory(user_id: str, filename: str | None, raw_text: str):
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

    try:
        response = llm.invoke(
            [SystemMessage(content=system_prompt), HumanMessage(content=human_prompt)]
        )
        summary = response.content.strip()
    except Exception as e:
        print(f"[MEMORY WARN] LLM extraction failed, saving fallback summary: {e}")
        summary = f"Uploaded document '{filename}'."

    if summary:
        add_memory(
            user_id=user_id,
            fact=f"Uploaded '{filename}' : {summary}",
            category="document",
        )


def delete_user_memories(user_id: str):
    """Delete all saved memory facts for a user."""
    with sessionMaker() as conn:
        conn.query(UserMemory).filter(
            UserMemory.user_id == user_id.strip()
        ).delete()
        conn.commit()


def extract_conversation_memories(user_id: str, messages: list[dict]) -> None:
    """Best-effort extraction of durable career facts after a chat turn."""
    recent = messages[-12:]
    if len(recent) < 2:
        return

    conversation = "\n".join(
        f"{message.get('role', 'unknown')}: {str(message.get('content', ''))[:3000]}"
        for message in recent
    )
    system_prompt = (
        "Extract only durable career facts that would remain useful in later chats. "
        "Include target roles, career preferences and constraints, important interview "
        "dates, and application status updates. Ignore transient questions, temporary "
        "tasks, and generic chat. Output JSON as a list of objects with category and "
        "fact fields. Return [] if no durable facts are present."
    )
    try:
        response = llm.invoke(
            [
                SystemMessage(content=system_prompt),
                HumanMessage(content=conversation),
            ]
        )
        content_value = response.content
        if isinstance(content_value, list):
            content = "".join(
                block.get("text", "") if isinstance(block, dict) else str(block)
                for block in content_value
            ).strip()
        else:
            content = str(content_value).strip()
        if content.startswith("```"):
            content = content.strip("`")
            if content.startswith("json"):
                content = content[4:].strip()
        import json

        facts = json.loads(content)
    except Exception as exc:
        print(f"[MEMORY WARN] Conversation extraction failed: {exc}")
        return

    if not isinstance(facts, list):
        return
    for item in facts[:10]:
        if not isinstance(item, dict):
            continue
        fact = str(item.get("fact", "")).strip()
        category = str(item.get("category", "career")).strip() or "career"
        if fact:
            add_memory(user_id=user_id, fact=fact, category=category[:64])