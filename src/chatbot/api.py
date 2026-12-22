from fastapi import FastAPI, Depends, HTTPException, Response, Request, UploadFile, File, Form
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from fastapi.security import HTTPBearer
from fastapi.middleware.cors import CORSMiddleware

from pydantic import BaseModel, Field
from pwdlib import PasswordHash
from typing import Literal, Optional
from langchain_core.runnables import RunnableConfig
from psycopg_pool import ConnectionPool
from dotenv import load_dotenv
import httpx
from chatbot.database import Base, sessionMaker, engine
import chatbot.model
from sqlalchemy.orm import Session, load_only
from sqlalchemy import func, or_, text, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.dialects.postgresql import insert as pg_insert

from chatbot.model import User, ChatThread, ProcessedEmail, ApplicationUpdate
from chatbot.llm_model import _responseChatBot, _streamResponseChatBot, getHistory, extract_text
from chatbot.chat_errors import build_chat_error_payload
from chatbot.llm_model import delete_thread_checkpoints, delete_user_checkpoints as chat_db
from chatbot.llm.tools import delete_user_jobs as tool_db
from chatbot.llm.tools import CHARTS_DIR, upsert_job_application
from chatbot.llm.tools import JobApplication
from chatbot.job_application_merge import companies_match, normalize_company_name
from chatbot.llm.rag import delete_user_docs as rag_db
from chatbot.memory import delete_user_memories as memory_db
from chatbot.llm.rag import DocumentChunk
from src.chatbot.memory import extract_and_save_memory, extract_conversation_memories
from src.chatbot.llm.rag import ingest_text

from google.oauth2 import id_token
from google.auth.exceptions import GoogleAuthError
from google.auth.transport import requests as google_requests

from .config import IS_PRODUCTION
from pathlib import Path
import re
import secrets
from uuid import uuid4
import jwt
from datetime import datetime, timezone
import os
import random
import logging
import json
import time
import asyncio
from contextlib import asynccontextmanager
import threading
from io import BytesIO
from html.parser import HTMLParser
from pypdf import PdfReader

load_dotenv()
logger = logging.getLogger(__name__)

CHART_TTL_SECONDS = int(os.getenv("CHART_TTL_HOURS", "168")) * 3600
GOOGLE_CLIENT_ID = os.getenv("GOOGLE_CLIENT_ID") or os.getenv("VITE_GOOGLE_CLIENT_ID")


@asynccontextmanager
async def lifespan(_app: FastAPI):
    _cleanup_expired_charts()
    task = asyncio.create_task(_chart_cleanup_loop())
    try:
        yield
    finally:
        task.cancel()


app = FastAPI(lifespan=lifespan)

class GoogleOAuthToken(BaseModel):
    token: str


class Signup(BaseModel):
    username: str
    password: str
    mail: str


class Login(BaseModel):
    username: str
    password: str


class Chat(BaseModel):
    message: str
    thread_id: str


class VerifyOTP(BaseModel):
    username: str
    otp: str


class EmailJobUpdate(BaseModel):
    is_job_update: bool = Field(description="True only for an application-specific status update, not newsletters or job alerts.")
    company: str = Field(default="", description="Employer or company name, empty when this is not a job update.")
    role: str = Field(default="", description="Specific job title, empty when this is not a job update.")
    status: Literal["Applied", "Assessment", "Interview", "Offer", "Rejected"] | None = Field(
        default=None,
        description="Application status evidenced by this email; do not guess.",
    )
    notes: str = Field(default="", description="Brief useful summary of the application update.")


class _HTMLTextExtractor(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self.ignored_depth = 0

    def handle_starttag(self, tag, attrs):
        if tag in {"script", "style", "head"}:
            self.ignored_depth += 1
        elif not self.ignored_depth and tag in {"br", "p", "div", "li", "tr"}:
            self.parts.append("\n")

    def handle_endtag(self, tag):
        if tag in {"script", "style", "head"} and self.ignored_depth:
            self.ignored_depth -= 1
        elif not self.ignored_depth and tag in {"p", "div", "li", "tr"}:
            self.parts.append("\n")

    def handle_data(self, data):
        if not self.ignored_depth:
            self.parts.append(data)

    def text(self) -> str:
        return re.sub(r"\n{3,}", "\n\n", " ".join(self.parts)).strip()


def _cleanup_expired_charts():
    cutoff = time.time() - CHART_TTL_SECONDS
    for path in CHARTS_DIR.glob("*.png"):
        try:
            if path.stat().st_mtime < cutoff:
                path.unlink()
        except FileNotFoundError:
            pass


async def _chart_cleanup_loop():
    while True:
        await asyncio.sleep(3600)
        _cleanup_expired_charts()


def _chart_path(chart_filename: str) -> Path:
    if not re.fullmatch(r"[a-f0-9]{32}\.png", chart_filename):
        raise HTTPException(status_code=404, detail="Chart not found")
    return CHARTS_DIR / chart_filename


def _normalize_history_message(message: dict) -> dict:
    content = message.get("content")
    attachment_name = message.get("attachmentName", "")
    if isinstance(content, list):
        text_blocks = [
            str(block.get("text", ""))
            for block in content
            if isinstance(block, dict) and block.get("type") == "text"
        ]
        has_image = any(
            isinstance(block, dict) and block.get("type") == "image_url"
            for block in content
        )
        content = "\n".join(text_blocks)
        if has_image:
            attachment_name = "Image"
    elif message.get("role") == "user" and isinstance(content, str):
        match = re.match(r"^\[Attached (?:PDF|File): ([^\]]+)\]\n[\s\S]*\n\n([\s\S]*)$", content)
        if match:
            attachment_name, content = match.groups()

    chart_urls = []
    stored = message.get("chart_urls")
    if isinstance(stored, list):
        chart_urls.extend(url for url in stored if isinstance(url, str))
    legacy = message.get("chartUrl") or message.get("chart_url")
    if isinstance(legacy, str) and legacy:
        chart_urls.append(legacy)

    return {
        "role": "assistant" if message.get("role") in ("assistant", "ai") else message.get("role"),
        "content": content,
        "attachmentName": attachment_name,
        "chart_urls": list(dict.fromkeys(chart_urls)),
    }


def _group_assistant_messages(messages: list[dict]) -> list[list[dict]]:
    groups = []
    for message in messages:
        if message["role"] == "user":
            groups.append([])
        elif message["role"] == "assistant" and groups:
            groups[-1].append(message)
    return groups


def _serialize_app(row: JobApplication) -> dict:
    return {
        "id": row.id,
        "company": row.company or "",
        "role": getattr(row, "role", "") or "",
        "role_track": getattr(row, "role_track", "") or "Other",
        "status": row.status or "Applied",
        "source": row.source or "Other",
        "date_applied": str(row.date_applied) if row.date_applied else "",
        "job_url": getattr(row, "job_link", "") or getattr(row, "job_url", "") or "",
        "notes": getattr(row, "notes", "") or "",
    }


def get_db():
    db = sessionMaker()
    try:
        yield db
    finally:
        db.close()


def get_current_user(request: Request, database: Session = Depends(get_db)):
    token = request.cookies.get("access_token")

    if not token:
        raise HTTPException(status_code=401, detail="Not Authorized")

    try:
        payload = jwt.decode(token, SECRET_KEY, algorithms=[ALGORITHM])
        username: str = payload.get("sub")
        if username is None:
            raise HTTPException(status_code=401, detail="Invalid authentication credentials")
        if not database.query(User.id).filter(User.username == username).first():
            raise HTTPException(status_code=401, detail="User no longer exists")
        return username
    except jwt.PyJWTError:
        raise HTTPException(status_code=401, detail="Could not validate credentials")


def create_access_token(data: dict):
    to_encode = data.copy()
    encode_jwt = jwt.encode(to_encode, SECRET_KEY, algorithm=ALGORITHM)
    return encode_jwt


def unique_username(database: Session, email: str) -> str:
    local = email.split("@", 1)[0]
    base = re.sub(r"[^a-z0-9_.-]+", "_", local.lower()).strip("._-")[:32] or "user"
    candidate = base
    for suffix in range(2, 50):
        if not database.query(User.id).filter(User.username == candidate).first():
            return candidate
        candidate = f"{base}_{suffix}"
    return f"{base}_{secrets.token_hex(4)}"


def link_google_user(database: Session, user: User, google_sub: str):
    if user.password_hash and not user.is_verified:
        raise HTTPException(
            status_code=403,
            detail="Verify your existing account with its OTP before linking Google Sign-In.",
        )
    if user.google_sub and user.google_sub != google_sub:
        raise HTTPException(
            status_code=403,
            detail="This email is already linked to another Google account.",
        )
    user.google_sub = google_sub
    user.email_verified = True
    user.is_verified = True
    if not user.password_hash:
        user.auth_provider = "google"
    try:
        database.commit()
    except IntegrityError:
        database.rollback()
        raise HTTPException(status_code=409, detail="Could not link Google account. Please retry.")


app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "http://127.0.0.1:5500",
        "http://localhost:5500",
        "http://127.0.0.1:5173",
        "http://localhost:5173",
    ],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

PROJECT_ROOT = Path(__file__).resolve().parents[2]
FRONTEND_DIST = PROJECT_ROOT / "frontend" / "dist"

if (FRONTEND_DIST / "assets").is_dir():
    app.mount(
        "/assets",
        StaticFiles(directory=FRONTEND_DIST / "assets"),
        name="frontend-assets",
    )

CHARTS_DIR.mkdir(parents=True, exist_ok=True)
app.mount("/charts", StaticFiles(directory=str(CHARTS_DIR)), name="charts")

SECRET_KEY = os.getenv("JWT_SECRET_KEY") or os.getenv("SECRET_KEY")
if not SECRET_KEY:
    raise RuntimeError("JWT_SECRET_KEY must be set to sign access tokens")
ALGORITHM = "HS256"

security = HTTPBearer()
pwd_hash = PasswordHash.recommended()

chatbot.model.Base.metadata.create_all(bind=engine)
with engine.begin() as migration_connection:
    migration_connection.execute(
        text(
            "DELETE FROM chat_threads WHERE user_id NOT IN "
            "(SELECT username FROM users)"
        )
    )
    migration_connection.execute(
        text(
            "DO $$ BEGIN "
            "IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'fk_chat_threads_user') THEN "
            "ALTER TABLE chat_threads ADD CONSTRAINT fk_chat_threads_user "
            "FOREIGN KEY (user_id) REFERENCES users(username) ON DELETE CASCADE; "
            "END IF; END $$"
        )
    )
    migration_connection.execute(
        text("ALTER TABLE users ADD COLUMN IF NOT EXISTS google_id VARCHAR")
    )
    migration_connection.execute(
        text("ALTER TABLE users ADD COLUMN IF NOT EXISTS auth_proiver VARCHAR NOT NULL DEFAULT 'local'")
    )
    migration_connection.execute(
        text("ALTER TABLE users ADD COLUMN IF NOT EXISTS email_verified BOOLEAN NOT NULL DEFAULT FALSE")
    )
    migration_connection.execute(
        text("CREATE UNIQUE INDEX IF NOT EXISTS ix_users_google_id ON users (google_id)")
    )

DB_URL = os.getenv("DATABASE_URL")

connection = ConnectionPool(
    conninfo=DB_URL,
    max_size=10,
    kwargs={
        "autocommit": True,
        "prepare_threshold": 0,
    },
)


@app.get("/", include_in_schema=False)
def serve_ui():
    built_index = FRONTEND_DIST / "index.html"
    if not built_index.is_file():
        raise HTTPException(
            status_code=503,
            detail=(
                "Frontend build not found. Run `cd frontend && npm install "
                "&& npm run build` and restart the server."
            ),
        )
    return FileResponse(built_index)


@app.get("/health", include_in_schema=False)
def health():
    return {"api_status": "live"}


@app.get("/config", include_in_schema=False)
def frontend_config():
    return {"google_client_id": GOOGLE_CLIENT_ID}


@app.get("/me")
def current_session(currentUser: str = Depends(get_current_user), database: Session = Depends(get_db)):
    user = database.query(User).filter(User.username == currentUser).first()
    return {
        "username": currentUser,
    }


@app.post("/login")
def login(credentials: Login, response: Response, database: Session = Depends(get_db)):
    user = database.query(User).filter(credentials.username == User.username).first()
    if not user:
        return {"error": "No such user exists.", "login": "failed"}

    if not user.is_verified:
        return {"error": "Please verify your account first."}

    if not user.password_hash:
        return {"error": "This account uses Google Sign-In. Please continue with Google."}

    if not pwd_hash.verify(credentials.password, user.password_hash):
        return {"error": "Wrong password. Login Failed. Try again."}

    encoded_token = create_access_token(data={"sub": user.username})

    response.set_cookie(
        key="access_token",
        value=encoded_token,
        httponly=True,
        secure=IS_PRODUCTION,
        samesite="lax",
    )

    return {
        "login": "success",
        "username": user.username,
        "access_token": encoded_token,
        "token_type": "bearer",
    }


@app.post("/logout")
def logout(response: Response):
    response.delete_cookie(
        key="access_token",
        httponly=True,
        secure=IS_PRODUCTION,
        samesite="lax",
    )
    return {"logout": "success"}


@app.post("/signup")
def signup(credentials: Signup, database: Session = Depends(get_db)):
    existing_user = database.query(User).filter(credentials.username == User.username).first()
    if existing_user:
        if (
            not existing_user.is_verified
            and existing_user.mail == credentials.mail
            and existing_user.password_hash
            and pwd_hash.verify(credentials.password, existing_user.password_hash)
        ):
            previousOTP = existing_user.otp
            generatedOTP = str(random.randint(1000, 9999))
            changed = database.execute(
                update(User)
                .where(
                    User.id == existing_user.id,
                    User.is_verified.is_(False),
                    User.otp == previousOTP,
                )
                .values(otp=generatedOTP)
            ).rowcount
            if not changed:
                database.rollback()
                return {"error": "Signup is already being processed. Please try again."}
            database.commit()
            try:
                send_otp_email(existing_user.mail, generatedOTP)
            except Exception:
                database.execute(
                    update(User)
                    .where(User.id == existing_user.id, User.otp == generatedOTP)
                    .values(otp=previousOTP)
                )
                database.commit()
                raise
            return {"signin": "success"}
        return {"error": "Username taken"}

    existing_mail = database.query(User).filter(credentials.mail == User.mail).first()
    if existing_mail:
        return {"error": "Account exists with this mail."}

    generatedOTP = str(random.randint(1000, 9999))

    newUser = User(
        username=credentials.username,
        password_hash=pwd_hash.hash(credentials.password),
        mail=credentials.mail,
        otp=generatedOTP,
        is_verified=False,
    )

    database.add(newUser)
    try:
        database.commit()
    except IntegrityError:
        database.rollback()
        raced_user = database.query(User).filter(User.username == credentials.username).first()
        if raced_user:
            if (
                not raced_user.is_verified
                and raced_user.mail == credentials.mail
                and raced_user.password_hash
                and pwd_hash.verify(credentials.password, raced_user.password_hash)
            ):
                generatedOTP = str(random.randint(1000, 9999))
                changed = database.execute(
                    update(User)
                    .where(
                        User.id == raced_user.id,
                        User.is_verified.is_(False),
                        User.otp == raced_user.otp,
                    )
                    .values(otp=generatedOTP)
                ).rowcount
                if not changed:
                    database.rollback()
                    return {"error": "Signup is already being processed. Please try again."}
                database.commit()
                send_otp_email(raced_user.mail, generatedOTP)
                return {"signin": "success"}
            return {"error": "Username taken"}
        if database.query(User.id).filter(User.mail == credentials.mail).first():
            return {"error": "Account exists with this mail."}
        raise
    try:
        send_otp_email(credentials.mail, generatedOTP)
    except Exception:
        database.delete(newUser)
        database.commit()
        raise

    return {"signin": "success"}


@app.post("/verify-otp")
def verify_otp(credentials: VerifyOTP, response: Response, database: Session = Depends(get_db)):
    user = database.query(User).filter(credentials.username == User.username).first()
    if not user:
        return {"error": "User not found."}

    if user.otp != credentials.otp:
        return {"otp_status": "Invalid OTP"}

    user.is_verified = True
    user.otp = ""
    database.commit()

    encoded_token = create_access_token(data={"sub": user.username})
    response.set_cookie(
        key="access_token",
        value=encoded_token,
        httponly=True,
        secure=IS_PRODUCTION,
        samesite="lax",
    )

    return {
        "verification": "success",
        "message": "Account verified successfully.",
        "username": user.username,
    }


@app.post("/chat")
async def chat(
    message: str = Form(""),
    thread_id: str = Form(...),
    file: Optional[UploadFile] = File(None),
    currentUser: str = Depends(get_current_user),
    database: Session = Depends(get_db),
):
    display_text = (message or "").strip()
    if not display_text and file:
        display_text = f"[Attached: {file.filename}]"

    file_byte = None
    mime_byte = None
    filename = None

    if file:
        file_byte = await file.read()
        mime_byte = file.content_type
        filename = file.filename

    if not display_text and not file_byte:
        raise HTTPException(status_code=400, detail="No message or file provided.")

    if not display_text and filename:
        display_text = f"[Attached: {filename}]"

    thread = (
        database.query(ChatThread)
        .filter(ChatThread.thread_id == thread_id, ChatThread.user_id == currentUser)
        .first()
    )
    try:
        response_text, chart_urls = _responseChatBot(
            _humanMessage=display_text,
            user_id=currentUser,
            thread_id=thread_id,
            file_byte=file_byte,
            mime_byte=mime_byte,
            filename=filename,
            fallback_messages=(thread.messages if thread else None),
        )
    except Exception as exc:
        database.rollback()
        return JSONResponse(
            status_code=500,
            content=build_chat_error_payload(exc, thread_id),
        )

    if thread:
        if thread.title == "New Chat":
            thread.title = display_text[:40]
        thread.updated_at = datetime.now(timezone.utc)

        attachment_name = ""
        if filename:
            attachment_name = "Image" if mime_byte and mime_byte.startswith("image/") else filename

        thread.messages = list(thread.messages or []) + [{"role": "user", "content": display_text, "attachmentName": attachment_name}, {"role": "assistant", "content": response_text, "attachmentName": "", "chart_urls": chart_urls}]
        thread.messages = thread.messages[-80:]
    database.commit()
    conversation_messages = list(thread.messages or []) if thread else [
        {"role": "user", "content": display_text},
        {"role": "assistant", "content": response_text},
    ]
    threading.Thread(
        target=extract_conversation_memories,
        args=(currentUser, conversation_messages),
        daemon=True,
    ).start()

    return {
        "username": currentUser,
        "thread_id": thread_id,
        "HumanMessage": display_text,
        "AIMessage": response_text,
        "chart_urls": chart_urls,
        "filename": filename,
        "mime_type": mime_byte,
    }


@app.post("/chat/stream")
async def chat_stream(
    message: str = Form(""),
    thread_id: str = Form(...),
    file: Optional[UploadFile] = File(None),
    currentUser: str = Depends(get_current_user),
    database: Session = Depends(get_db),
):
    display_text = (message or "").strip()
    file_byte = await file.read() if file else None
    mime_byte = file.content_type if file else None
    filename = file.filename if file else None

    if not display_text and filename:
        display_text = f"[Attached: {filename}]"
    if not display_text and not file_byte:
        raise HTTPException(status_code=400, detail="No message or file provided.")

    thread = (
        database.query(ChatThread)
        .filter(ChatThread.thread_id == thread_id, ChatThread.user_id == currentUser)
        .first()
    )
    fallback_messages = thread.messages if thread else None

    async def stream_events():
        sources = []
        chart_urls = []
        try:
            async for event in _streamResponseChatBot(
                human_message=display_text,
                user_id=currentUser,
                thread_id=thread_id,
                file_byte=file_byte,
                mime_byte=mime_byte,
                filename=filename,
                fallback_messages=fallback_messages,
            ):
                if event["type"] == "tool_end":
                    known_urls = {source["url"] for source in sources}
                    sources.extend(
                        source
                        for source in event["sources"]
                        if source["url"] not in known_urls
                    )
                if event["type"] == "chart":
                    chart_url = event.get("url")
                    if chart_url and chart_url not in chart_urls:
                        chart_urls.append(chart_url)
                if event["type"] == "complete":
                    response_text = event["AIMessage"]
                    event["sources"] = sources
                    for chart_url in event.get("chart_urls", []):
                        if chart_url not in chart_urls:
                            chart_urls.append(chart_url)
                    event["chart_urls"] = chart_urls
                    thread = (
                        database.query(ChatThread)
                        .filter(
                            ChatThread.thread_id == thread_id,
                            ChatThread.user_id == currentUser,
                        )
                        .first()
                    )
                    if thread:
                        if thread.title == "New Chat":
                            thread.title = display_text[:40]
                        thread.updated_at = datetime.now(timezone.utc)

                        attachment_name = ""
                        if filename:
                            attachment_name = (
                                "Image"
                                if mime_byte and mime_byte.startswith("image/")
                                else filename
                            )
                        thread.messages = list(thread.messages or []) + [
                            {
                                "role": "user",
                                "content": display_text,
                                "attachmentName": attachment_name,
                            },
                            {
                                "role": "assistant",
                                "content": response_text,
                                "attachmentName": "",
                                "chart_urls": chart_urls,
                                "sources": sources,
                            },
                        ]
                        thread.messages = thread.messages[-80:]
                    database.commit()
                    if thread:
                        threading.Thread(
                            target=extract_conversation_memories,
                            args=(currentUser, list(thread.messages or [])),
                            daemon=True,
                        ).start()
                    event.update(
                        {
                            "username": currentUser,
                            "thread_id": thread_id,
                            "HumanMessage": display_text,
                            "filename": filename,
                            "mime_type": mime_byte,
                        }
                    )
                yield f"data: {json.dumps(event)}\n\n"
        except Exception as exc:
            database.rollback()
            error_payload = build_chat_error_payload(exc, thread_id)
            yield f"data: {json.dumps(error_payload)}\n\n"

    return StreamingResponse(
        stream_events(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@app.post("/library/upload")
async def upload(file: UploadFile = File(...), currentUser: str = Depends(get_current_user), database: Session = Depends(get_db)):
    raw_bytes = await file.read()
    if file.filename.lower().endswith((".txt", ".md", ".csv")):
        text = raw_bytes.decode("utf-8")
    elif file.filename.lower().endswith(".pdf"):
        reader = PdfReader(BytesIO(raw_bytes))
        text = "\n".join(page.extract_text() or "" for page in reader.pages)
    else:
        raise HTTPException(status_code=404, detail="This file format is not supported.")

    database.query(DocumentChunk).filter(
            DocumentChunk.user_id == currentUser,
            DocumentChunk.filename == file.filename
        ).delete()
    database.commit()

    ingest_text(text, currentUser, file.filename)
    extract_and_save_memory(currentUser, file.filename, text)
    return {
        "message": f"{file.filename} uploaded successfully."
    }


@app.get("/library")
def _getLibrary(currentUser: str = Depends(get_current_user), database: Session = Depends(get_db)):
    rows = database.query(
        DocumentChunk.id,
        DocumentChunk.filename,
        DocumentChunk.content
    ).filter(currentUser == DocumentChunk.user_id).all()

    return [{"id": row.id, "filename": row.filename, "content": row.content} for row in rows]


@app.delete("/library/{filename}")
def _deleteEntryLibrary(filename: str, currentUser: str = Depends(get_current_user), database: Session = Depends(get_db)):
    row = (database.query(DocumentChunk).filter(DocumentChunk.filename == filename,
                                        DocumentChunk.user_id == currentUser).delete())
    database.commit()

    if not row:
        raise HTTPException(status_code=404, detail='File not found.')

    return {
        "message": "Deleted successfully!",
        "file": filename
    }


@app.get("/history/{thread_id}")
def _getHistory(thread_id: str, currentuser: str = Depends(get_current_user), database: Session = Depends(get_db)) -> dict:
    thread = (database.query(ChatThread).filter(currentuser == ChatThread.user_id, thread_id == ChatThread.thread_id).first())

    state_history = getHistory(thread_id=thread_id)
    raw_history = thread.messages if thread and thread.messages else state_history

    history = [_normalize_history_message(message) for message in raw_history]

    if thread and thread.messages:
        cached_groups = _group_assistant_messages(history)
        state_groups = _group_assistant_messages(
            [_normalize_history_message(message) for message in state_history]
        )
        for cached_group, state_group in zip(cached_groups, state_groups):
            state_contents = [
                message["content"]
                for message in state_group
                if str(message["content"] or "").strip()
            ]
            for target, source in zip(reversed(cached_group), reversed(state_contents)):
                if not str(target["content"] or "").strip():
                    target["content"] = source
            if cached_group:
                for state_message in state_group:
                    for chart_url in state_message.get("chart_urls", []):
                        if chart_url not in cached_group[-1]["chart_urls"]:
                            cached_group[-1]["chart_urls"].append(chart_url)

    if thread and history:
        thread.messages = history
        database.commit()

    return {"history": history}


@app.post("/threads")
def _newChat(database: Session = Depends(get_db), currentUser: str = Depends(get_current_user)):
    new_thread = ChatThread(
        thread_id=str(uuid4()),
        user_id=currentUser,
        title="New Chat",
        updated_at=datetime.now(timezone.utc),
    )
    database.add(new_thread)
    database.commit()
    database.refresh(new_thread)
    return new_thread


@app.get("/threads")
def _chatThread(database: Session = Depends(get_db), currentUser: str = Depends(get_current_user)):
    threads = (
        database.query(ChatThread)
        .options(load_only(ChatThread.thread_id, ChatThread.user_id, ChatThread.title, ChatThread.updated_at))
        .filter(ChatThread.user_id == currentUser)
        .order_by(ChatThread.updated_at.desc())
        .all()
    )
    return {"thread": threads}


@app.delete("/threads/{thread_id}")
def _deleteThread(thread_id: str, database: Session = Depends(get_db), currentUser: str = Depends(get_current_user)):
    thread = (
        database.query(ChatThread)
        .filter(ChatThread.thread_id == thread_id, ChatThread.user_id == currentUser)
        .first()
    )
    if not thread:
        raise HTTPException(status_code=404, detail="Chat not found.")

    delete_thread_checkpoints(thread_id)
    database.delete(thread)
    database.commit()

    return {"message": "Chat deleted.", "thread_id": thread_id}


@app.delete("/user/{user_id}")
def _deleteUser(user_id: str, currentUser: str = Depends(get_current_user), database: Session = Depends(get_db)):
    if currentUser != user_id:
        raise HTTPException(status_code=403, detail="Not authorized to delete this account")

    thread = database.query(ChatThread).filter(ChatThread.user_id == user_id).all()
    thread_ids = [t.thread_id for t in thread]

    chat_db(thread_ids)
    memory_db(user_id)
    rag_db(user_id)
    tool_db(user_id)

    database.query(ProcessedEmail).filter(ProcessedEmail.user_id == user_id).delete()
    database.query(ChatThread).filter(ChatThread.user_id == user_id).delete()
    user = database.query(User).filter(User.username == user_id).first()
    if user:
        database.delete(user)
    database.commit()

    return {"message": f"User '{user_id}' and all associated data deleted."}


@app.post('/charts')
def serve_chart(chart_filename: str = Form(...)):
    chart_path = _chart_path(chart_filename)
    if not chart_path.is_file():
        raise HTTPException(status_code=404, detail="Chart not found")
    return FileResponse(chart_path, media_type="image/png")


@app.delete("/charts/{chart_filename}")
def delete_chart(chart_filename: str, currentUser: str = Depends(get_current_user)):
    chart_path = _chart_path(chart_filename)
    try:
        chart_path.unlink()
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail="Chart not found") from exc
    return {"message": "Chart deleted."}


@app.get("/api/applications")
def get_applications(currentUser: str = Depends(get_current_user)):
    user_id = currentUser.strip()
    with sessionMaker() as db:
        entries = (
            db.query(JobApplication)
            .filter(JobApplication.user_id == user_id)
            .order_by(JobApplication.date_applied.desc(), JobApplication.id.desc())
            .all()
        )
        return {"entries": [_serialize_app(row) for row in entries]}


@app.patch("/api/applications/{app_id}")
def patch_application(
    app_id: int,
    payload: ApplicationUpdate,
    currentUser: str = Depends(get_current_user),
):
    user_id = currentUser.strip()
    with sessionMaker() as db:
        application = (
            db.query(JobApplication)
            .filter(JobApplication.user_id == user_id, JobApplication.id == app_id)
            .first()
        )
        if not application:
            raise HTTPException(status_code=404, detail="Application not found.")

        updates = payload.model_dump(exclude_unset=True)
        if "job_url" in updates:
            updates["job_link"] = updates.pop("job_url")
        for field, value in updates.items():
            if hasattr(application, field):
                setattr(application, field, value)

        db.commit()
        db.refresh(application)
        return {"entry": _serialize_app(application)}


@app.delete('/api/applications/{app_id}')
def delete_application(
    app_id: int,
    currentUser: str = Depends(get_current_user)
):
    user_id = currentUser.strip()
    with sessionMaker() as db:
        application = (
            db.query(JobApplication)
            .filter(JobApplication.user_id == user_id, JobApplication.id == app_id)
            .first()
        )

        if not application:
            raise HTTPException(status_code=404, detail="Application not found.")

        db.delete(application)
        db.commit()
        return {'deleted_id': app_id}


@app.exception_handler(HTTPException)
async def http_exception_handler(request: Request, exc: HTTPException):
    return Response(
        content=f"Error: {exc.detail}",
        status_code=exc.status_code,
        media_type="text/plain",
    )


@app.post("/auth/google")
def google_auth(token: GoogleOAuthToken, response: Response, database: Session = Depends(get_db)):
    if not GOOGLE_CLIENT_ID:
        raise HTTPException(status_code=503, detail="Google sign-in is not configured.")

    try:
        idinfo = id_token.verify_oauth2_token(
            token.token, google_requests.Request(), audience=GOOGLE_CLIENT_ID
        )
    except (ValueError, GoogleAuthError):
        raise HTTPException(status_code=401, detail="Invalid or expired Google token.")

    google_sub = idinfo.get("sub")
    email = (idinfo.get("email") or "").strip().lower()
    email_verified = idinfo.get("email_verified") is True

    if not google_sub or not email or not email_verified:
        raise HTTPException(status_code=401, detail="Invalid or unverified Google token.")

    user = database.query(User).filter(User.google_sub == google_sub).first()

    if not user:
        user = database.query(User).filter(func.lower(User.mail) == email).first()
        if user:
            link_google_user(database, user, google_sub)

    if not user:
        for _ in range(3):
            new_user = User(
                username=unique_username(database, email),
                password_hash=None,
                mail=email,
                google_sub=google_sub,
                auth_provider="google",
                email_verified=True,
                is_verified=True,
                otp="",
            )
            database.add(new_user)
            try:
                database.commit()
                database.refresh(new_user)
                user = new_user
                break
            except IntegrityError:
                database.rollback()
                user = database.query(User).filter(
                    or_(User.google_sub == google_sub, func.lower(User.mail) == email)
                ).first()
                if user:
                    link_google_user(database, user, google_sub)
                    break
        if not user:
            raise HTTPException(status_code=409, detail="Could not create account. Please retry.")

    encoded_token = create_access_token(data={"sub": user.username})
    response.set_cookie(
        key="access_token",
        value=encoded_token,
        httponly=True,
        secure=IS_PRODUCTION,
        samesite="lax",
    )

    return {
        "login": "success",
        "username": user.username,
        "access_token": encoded_token,
        "token_type": "bearer",
    }



def send_otp_email(receiver_email: str, otp: str):
    api_key = os.getenv("BREVO_API_KEY")
    sender_email = os.getenv("SMTP_EMAIL")
    if not api_key or not sender_email:
        raise HTTPException(
            status_code=500,
            detail="BREVO_API_KEY and SMTP_EMAIL must be configured.",
        )

    html = f"""
    <div style="font-family: Arial, sans-serif; padding: 20px; background-color: #f4f4f4; border-radius: 8px;">
        <h2 style="color: #bb86fc;">Account Verification</h2>
        <p>Thank you for signing up! Use the verification code below to activate your account:</p>
        <div style="font-size: 24px; font-weight: bold; background: #fff; padding: 10px; width: fit-content; border-radius: 4px; letter-spacing: 4px; color: #333;">
            {otp}
        </div>
        <p style="color: #666; font-size: 12px; margin-top: 20px;">If you didn't request this, you can safely ignore this email.</p>
    </div>
    """

    payload = {
        "sender": {"name": "AI Chat Platform", "email": sender_email},
        "to": [{"email": receiver_email}],
        "subject": "Your AI Chat Platform Verification Code",
        "htmlContent": html,
        "textContent": f"Your verification code is: {otp}",
    }
    try:
        response = httpx.post(
            "https://api.brevo.com/v3/smtp/email",
            timeout=10.0,
            headers={
                "api-key": api_key,
                "Content-Type": "application/json",
                "Accept": "application/json",
            },
            json=payload,
        )
    except httpx.RequestError as exc:
        logger.exception("Brevo API request failed")
        raise HTTPException(
            status_code=500,
            detail=f"Brevo API request failed: {exc}",
        ) from exc

    if not response.is_success:
        logger.error(
            "Brevo API error (%s): %s",
            response.status_code,
            response.text,
        )
        raise HTTPException(
            status_code=500,
            detail=f"Brevo API error ({response.status_code}): {response.text}",
        )
