from fastapi import FastAPI, Depends, HTTPException, Response, Request, UploadFile, File, Form
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from fastapi.security import HTTPBearer
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field
from pwdlib import PasswordHash
from typing import Literal, Optional
from langchain_core.runnables import RunnableConfig

from chatbot.database import Base, sessionMaker, engine
import chatbot.model
from sqlalchemy.orm import Session, load_only
from sqlalchemy import text, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.dialects.postgresql import insert as pg_insert
from chatbot.model import User, ChatThread, ProcessedEmail, ApplicationUpdate
from chatbot.llm_model import _responseChatBot, _streamResponseChatBot, getHistory, extract_text
from chatbot.chat_errors import build_chat_error_payload
from src.chatbot.memory import extract_and_save_memory, extract_conversation_memories
from src.chatbot.llm.rag import ingest_text

from chatbot.llm_model import delete_thread_checkpoints, delete_user_checkpoints as chat_db
from chatbot.llm.tools import delete_user_jobs as tool_db
from chatbot.llm.tools import CHARTS_DIR, upsert_job_application
from chatbot.llm.tools import JobApplication
from chatbot.job_application_merge import companies_match, normalize_company_name
from chatbot.llm.rag import delete_user_docs as rag_db
from chatbot.memory import delete_user_memories as memory_db
from chatbot.llm.rag import DocumentChunk
from .config import IS_PRODUCTION

from psycopg_pool import ConnectionPool

from pathlib import Path
import secrets
from uuid import uuid4
import jwt
from datetime import datetime, timezone

from dotenv import load_dotenv
import os
import random
import logging
import json
import time
import asyncio
from contextlib import asynccontextmanager
import threading

import httpx

from io import BytesIO
from html.parser import HTMLParser
from email.header import decode_header
from email.utils import getaddresses
from urllib.parse import urlparse
import base64
import re
from bisect import bisect_left
from pypdf import PdfReader

from googleapiclient.discovery import build
from googleapiclient.errors import HttpError
from google.oauth2.credentials import Credentials
from google.auth.transport.requests import Request as GoogleAuthRequest
from google.auth.exceptions import RefreshError
from google_auth_oauthlib.flow import Flow
from langchain_google_genai import ChatGoogleGenerativeAI
from src.chatbot.gmail_oauth import (
    decrypt_gmail_oauth_state,
    encrypt_gmail_oauth_state,
)

load_dotenv()
logger = logging.getLogger(__name__)

CHART_TTL_SECONDS = int(os.getenv("CHART_TTL_HOURS", "168")) * 3600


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


@asynccontextmanager
async def lifespan(_app: FastAPI):
    _cleanup_expired_charts()
    task = asyncio.create_task(_chart_cleanup_loop())
    try:
        yield
    finally:
        task.cancel()


app = FastAPI(lifespan=lifespan)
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

DB_URL = os.getenv("DATABASE_URL")

connection = ConnectionPool(
    conninfo=DB_URL,
    max_size=10,
    kwargs={
        "autocommit": True,
        "prepare_threshold": 0,
    },
)

SCOPES = ["https://www.googleapis.com/auth/gmail.readonly"]
OAUTH_ENV_ALIASES = {
    "GOOGLE_CLIENT_ID": "GOOGLE_OAUTH_CLIENT_ID",
    "GOOGLE_CLIENT_SECRET": "GOOGLE_OAUTH_CLIENT_SECRET",
    "GMAIL_REDIRECT_URI": "GMAIL_REDIRECT_URL",
}


def get_oauth_setting(name: str) -> str | None:
    value = os.getenv(name) or os.getenv(OAUTH_ENV_ALIASES.get(name, ""))
    return value.strip() if value else None


def create_google_flow(
    state: str | None = None, code_verifier: str | None = None
) -> Flow:
    client_id = get_oauth_setting("GOOGLE_CLIENT_ID")
    client_secret = get_oauth_setting("GOOGLE_CLIENT_SECRET")
    redirect_uri = get_oauth_setting("GMAIL_REDIRECT_URI")
    client_config = {
        "web": {
            "client_id": client_id,
            "client_secret": client_secret,
            "auth_uri": "https://accounts.google.com/o/oauth2/auth",
            "token_uri": "https://oauth2.googleapis.com/token",
            "redirect_uris": [redirect_uri],
        }
    }
    flow = Flow.from_client_config(
        client_config,
        scopes=SCOPES,
        state=state,
        code_verifier=code_verifier,
    )
    flow.redirect_uri = redirect_uri
    return flow


if (FRONTEND_DIST / "assets").is_dir():
    app.mount(
        "/assets",
        StaticFiles(directory=FRONTEND_DIST / "assets"),
        name="frontend-assets",
    )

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
        text(
            "CREATE UNIQUE INDEX IF NOT EXISTS uq_processed_email_user_msg "
            "ON processed_emails (user_id, gmail_msg_id)"
        )
    )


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


def _decode_email_header(value: str) -> str:
    decoded_parts = []
    for part, encoding in decode_header(value or ""):
        if isinstance(part, bytes):
            decoded_parts.append(part.decode(encoding or "utf-8", errors="replace"))
        else:
            decoded_parts.append(part)
    return "".join(decoded_parts)


def _decode_gmail_body(payload: dict) -> str:
    plain_parts: list[str] = []
    html_parts: list[str] = []

    def visit(part: dict):
        if part.get("filename"):
            return
        mime_type = part.get("mimeType", "")
        body_data = (part.get("body") or {}).get("data")
        if body_data:
            padded = body_data + "=" * (-len(body_data) % 4)
            text = base64.urlsafe_b64decode(padded).decode("utf-8", errors="replace")
            if mime_type == "text/plain":
                plain_parts.append(text)
            elif mime_type == "text/html":
                html_parts.append(text)
        for child in part.get("parts", []) or []:
            visit(child)

    visit(payload)
    if plain_parts:
        return "\n".join(plain_parts).strip()
    if html_parts:
        extractor = _HTMLTextExtractor()
        extractor.feed("\n".join(html_parts))
        return extractor.text()
    return ""


def _classify_job_email(subject: str, sender: str, body: str) -> EmailJobUpdate:
    classifier = ChatGoogleGenerativeAI(
        model="gemini-2.5-flash",
        temperature=0,
    ).with_structured_output(EmailJobUpdate)
    prompt = (
        "Classify this email for a personal job application tracker. Only mark it as a job update "
        "when it refers to a specific application by this person and provides a concrete status "
        "(Applied, Assessment, Interview, Offer, or Rejected). Treat rejection wording such as "
        "'decided not to proceed', 'not moving forward', 'identified other candidates', "
        "'other candidates', 'Application Feedback', and 'Update on your application' as a "
        "Rejected update when it refers to this person's application. Ignore newsletters, promotional "
        "mail, general company announcements, and all LinkedIn job alerts/recommendations. "
        "Do not infer a status or invent a company or role. Leave unknown fields blank.\n\n"
        f"Subject: {subject}\nSender: {sender}\nEmail body:\n{body[:14000]}"
    )
    return classifier.invoke(prompt)


def _gmail_email_addresses(value: str) -> set[str]:
    return {address.casefold() for _, address in getaddresses([value or ""]) if "@" in address}


def _binary_search(values: list[str], target: str) -> bool:
    """Exact membership check over a pre-sorted Gmail target list."""
    index = bisect_left(values, target)
    return index < len(values) and values[index] == target


def _binary_search_application_by_company(
    applications: list[JobApplication], company: str
) -> JobApplication | None:
    sorted_rows = sorted(
        ((normalize_company_name(application.company), application) for application in applications),
        key=lambda item: item[0],
    )
    keys = [key for key, _ in sorted_rows]
    target = normalize_company_name(company)
    index = bisect_left(keys, target)
    return sorted_rows[index][1] if index < len(keys) and keys[index] == target else None


def _gmail_target_terms(applications: list[JobApplication]) -> tuple[list[str], list[str]]:
    companies = sorted({application.company.strip() for application in applications if application.company.strip()}, key=str.casefold)
    contacts: set[str] = set()
    for application in applications:
        for address in _gmail_email_addresses(application.contact_referral or ""):
            contacts.add(address)
            contacts.add(address.rsplit("@", 1)[1])
        if application.job_link:
            link_host = urlparse(application.job_link).hostname
            if link_host:
                contacts.add(link_host.casefold().removeprefix("www."))
    return companies, sorted(contacts)


def _gmail_target_query(company: str, contacts: list[str]) -> str:
    escaped_company = company.replace("\\", "\\\\").replace('"', '\\"')
    terms = [f'"{escaped_company}"']
    for address in contacts:
        terms.extend((f"from:{address}", f"to:{address}"))
    return " ".join(terms)


def _gmail_sender_is_sent_recipient(sender: str, sent_addresses: set[str]) -> bool:
    return bool(_gmail_email_addresses(sender) & sent_addresses)


def _gmail_sent_allowlist(gmail) -> tuple[set[str], set[str]]:
    recipient_addresses: set[str] = set()
    thread_ids: set[str] = set()
    page_token = None

    while True:
        result = _execute_gmail_request(gmail.users().messages().list(
            userId="me",
            q="newer_than:14d in:sent",
            maxResults=100,
            pageToken=page_token,
        ))
        for item in result.get("messages", []) or []:
            message_id = item.get("id")
            thread_id = item.get("threadId")
            if thread_id:
                thread_ids.add(thread_id)
            if not message_id:
                continue
            message = _execute_gmail_request(gmail.users().messages().get(
                userId="me",
                id=message_id,
                format="metadata",
                metadataHeaders=["To", "Cc", "Bcc"],
            ))
            if message.get("threadId"):
                thread_ids.add(message["threadId"])
            headers = {
                header.get("name", "").casefold(): header.get("value", "")
                for header in (message.get("payload", {}).get("headers") or [])
            }
            for name in ("to", "cc", "bcc"):
                recipient_addresses.update(_gmail_email_addresses(headers.get(name, "")))

        page_token = result.get("nextPageToken")
        if not page_token:
            break

    return recipient_addresses, thread_ids


def _matching_gmail_application(
    sender: str, applications: list[JobApplication], subject: str = "", body: str = ""
) -> JobApplication | None:
    sender_addresses = _gmail_email_addresses(sender)
    sender_domains = {address.rsplit("@", 1)[1] for address in sender_addresses}
    sender_text = " ".join(f"{sender or ''} {subject or ''} {body or ''}".casefold().split())
    for application in applications:
        known_contacts = sorted(_gmail_email_addresses(application.contact_referral or ""))
        if any(_binary_search(known_contacts, address) for address in sender_addresses):
            return application
        if companies_match(sender_text, application.company):
            return application
        company_words = normalize_company_name(application.company).split()
        known_domains = {
            address.rsplit("@", 1)[1]
            for address in _gmail_email_addresses(application.contact_referral or "")
        }
        if application.job_link:
            link_host = urlparse(application.job_link).hostname
            if link_host:
                known_domains.add(link_host.casefold().removeprefix("www."))
        if any(
            sender_domain == known_domain or sender_domain.endswith("." + known_domain)
            for sender_domain in sender_domains
            for known_domain in known_domains
        ):
            return application
        if any(
            word in domain.split(".")[0]
            for word in company_words
            if len(word) >= 4
            for domain in sender_domains
        ):
            return application
    return None


def _google_http_error_info(error: HttpError) -> tuple[str, str]:
    reason = ""
    message = ""
    try:
        payload = json.loads(error.content.decode("utf-8", errors="replace"))
        details = payload.get("error", {})
        message = details.get("message", "") if isinstance(details, dict) else ""
        if isinstance(details, dict):
            reasons = [
                item.get("reason", "")
                for item in details.get("errors", [])
                if isinstance(item, dict) and item.get("reason")
            ]
            reason = ", ".join(reasons)
    except (AttributeError, TypeError, ValueError):
        pass
    return reason or str(error.reason or "unknown"), message[:240]


def _execute_gmail_request(request, retries: int = 3):
    for attempt in range(retries + 1):
        try:
            return request.execute()
        except HttpError as exc:
            reason, _ = _google_http_error_info(exc)
            rate_limited = exc.status_code in {403, 429} and any(
                value in reason
                for value in ("rateLimitExceeded", "userRateLimitExceeded", "tooManyRequests")
            )
            if not rate_limited or attempt == retries:
                raise
            time.sleep((2**attempt) + random.random())


def _gmail_403_detail(reason: str, message: str) -> str:
    if "insufficientPermissions" in reason:
        return "Google says this Gmail token lacks read permission. Revoke this app's access in your Google Account, reconnect Gmail, and approve Gmail read access."
    if "accessNotConfigured" in reason or "SERVICE_DISABLED" in reason:
        return "The Gmail API is not enabled for this Google Cloud project. Enable Gmail API in Google Cloud Console, then retry."
    if "dailyLimitExceeded" in reason or "quotaExceeded" in reason:
        return "The Google Cloud project has reached its configured daily Gmail API quota. Check Gmail API quotas in Google Cloud Console."
    if "rateLimitExceeded" in reason or "userRateLimitExceeded" in reason or "tooManyRequests" in reason:
        return "Gmail is throttling requests for this account. The sync will save progress in small batches; wait briefly and retry."
    return f"Google denied the Gmail request ({reason}). {message}".strip()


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

@app.post('/charts')
def serve_chart(chart_filename: str = Form(...)):
    """Do NOT include markdown image syntax ![...](...) in your text response—the frontend renders chart_url automatically."""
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


def _chart_path(chart_filename: str) -> Path:
    if not re.fullmatch(r"[a-f0-9]{32}\.png", chart_filename):
        raise HTTPException(status_code=404, detail="Chart not found")
    return CHARTS_DIR / chart_filename


CHARTS_DIR.mkdir(parents=True, exist_ok=True)
app.mount("/charts", StaticFiles(directory=str(CHARTS_DIR)), name="charts")

@app.get("/me")
def current_session(currentUser: str = Depends(get_current_user), database: Session = Depends(get_db)):
    user = database.query(User).filter(User.username == currentUser).first()
    return {
        "username": currentUser,
        "gmail_email": user.gmail_email if user else None,
        "last_gmail_sync": user.last_gmail_sync if user else None,
    }


@app.post("/login")
def login(credentials: Login, response: Response, database: Session = Depends(get_db)):
    user = database.query(User).filter(credentials.username == User.username).first()
    if not user:
        return {"error": "No such user exists.", "login": "failed"}

    if not user.is_verified:
        return {"error": "Please verify your account first."}

    if not pwd_hash.verify(credentials.password, user.password):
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
            and pwd_hash.verify(credentials.password, existing_user.password)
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
        password=pwd_hash.hash(credentials.password),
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
                and pwd_hash.verify(credentials.password, raced_user.password)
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


# def chat(credentials: Chat, currentUser: str = Depends(get_current_user), database: Session = Depends(get_db)):
#     userInput = credentials.message
#     response = _responseChatBot(_humanMessage=userInput, user_id=currentUser, thread_id=credentials.thread_id)
#     thread = (
#         database.query(ChatThread)
#         .filter(ChatThread.thread_id == credentials.thread_id, ChatThread.user_id == currentUser)
#         .first()
#     )

#     if thread:
#         if thread.title == "New Chat":
#             thread.title = userInput[:40]
#         thread.updated_at = datetime.now(timezone.utc)
#     database.commit()

#     return {
#         "username": currentUser,
#         "thread_id": credentials.thread_id,
#         "HumanMessage": userInput,
#         "AIMessage": response,
#     }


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

    return [{"id": row.id, "filename":row.filename, "content": row.content} for row in rows]

@app.delete("/library/{filename}")
def _deleteEntryLibrary(filename: str , currentUser: str = Depends(get_current_user), database: Session = Depends(get_db)):

    row = (database.query(DocumentChunk).filter(DocumentChunk.filename == filename,
                                        DocumentChunk.user_id == currentUser).delete())
    database.commit()

    if not row:
        raise HTTPException(status_code=404, detail='File not found.')

    return {
        "message":"Deleted successfully!",
        "file": filename
    }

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


@app.get("/auth/gmail/connect")
def connect_gmail(currentUser: str = Depends(get_current_user)):
    missing_config = [
        key
        for key in ("GOOGLE_CLIENT_ID", "GOOGLE_CLIENT_SECRET", "GMAIL_REDIRECT_URI")
        if not get_oauth_setting(key)
    ]
    if missing_config:
        raise HTTPException(
            status_code=503,
            detail=(
                "Gmail connection is not configured. Set "
                + ", ".join(missing_config)
                + " in the backend environment, then restart the server."
            ),
        )

    code_verifier = secrets.token_urlsafe(64)
    state = encrypt_gmail_oauth_state(currentUser, code_verifier, SECRET_KEY)
    flow = create_google_flow(state=state, code_verifier=code_verifier)
    auth_url, _ = flow.authorization_url(
        access_type="offline",
        include_granted_scopes="true",
        prompt="consent",
    )
    return {
        "message": f"Gmail connection initiated for user '{currentUser}'.",
        "auth_url": auth_url,
    }


@app.get("/auth/gmail/callback")
def gmail_callback(request: Request, code: str, state: str, database: Session = Depends(get_db)):
    if not IS_PRODUCTION:
        os.environ["OAUTHLIB_INSECURE_TRANSPORT"] = "1"

    try:
        oauth_state = decrypt_gmail_oauth_state(state, SECRET_KEY)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    flow = create_google_flow(
        state=state, code_verifier=oauth_state["code_verifier"]
    )
    flow.fetch_token(authorization_response=str(request.url))
    credentials = flow.credentials

    gmail_service = build("gmail", "v1", credentials=credentials)
    profile = gmail_service.users().getProfile(userId="me").execute()
    connected_email = profile.get("emailAddress")

    user = database.query(User).filter(User.username == oauth_state["username"]).first()
    if not user:
        raise HTTPException(status_code=404, detail="User not found")

    if credentials.refresh_token:
        user.gmail_refresh_token = credentials.refresh_token
    user.gmail_email = connected_email
    database.commit()

    redirect_target = "/" if IS_PRODUCTION else "http://localhost:5173/?gmail=connected"
    return RedirectResponse(url=redirect_target)


@app.post("/gmail/sync")
def sync_gmail(currentUser: str = Depends(get_current_user), database: Session = Depends(get_db)):
    user = database.query(User).filter(User.username == currentUser).first()
    if not user or not user.gmail_refresh_token:
        raise HTTPException(status_code=409, detail="Connect Gmail before syncing.")

    known_applications = (
        database.query(JobApplication)
        .filter(JobApplication.user_id == currentUser)
        .all()
    )
    company_targets, contact_targets = _gmail_target_terms(known_applications)

    client_id = get_oauth_setting("GOOGLE_CLIENT_ID")
    client_secret = get_oauth_setting("GOOGLE_CLIENT_SECRET")
    if not client_id or not client_secret:
        raise HTTPException(status_code=503, detail="Gmail OAuth client credentials are not configured on the server.")

    credentials = Credentials(
        token=None,
        refresh_token=user.gmail_refresh_token,
        token_uri="https://oauth2.googleapis.com/token",
        client_id=client_id,
        client_secret=client_secret,
        scopes=SCOPES,
    )
    try:
        credentials.refresh(GoogleAuthRequest())
    except RefreshError as exc:
        raise HTTPException(
            status_code=401,
            detail="Gmail authorization expired. Reconnect Gmail and try again.",
        ) from exc

    try:
        gmail = build("gmail", "v1", credentials=credentials, cache_discovery=False)
        sent_recipient_addresses, sent_thread_ids = _gmail_sent_allowlist(gmail)
        update_terms = '"application" applied assessment interview offer unfortunately "Application Feedback" "Update on your application"'
        candidate_ids: list[str] = []
        target_terms = (
            [_gmail_target_query(company, []) for company in company_targets]
            + [f"from:{address}" for address in contact_targets]
            + [f"to:{address}" for address in contact_targets]
            + [f"from:{address}" for address in sorted(sent_recipient_addresses)]
            + [f"to:{address}" for address in sorted(sent_recipient_addresses)]
            + [f"thread:{thread_id}" for thread_id in sorted(sent_thread_ids)]
        )
        if not target_terms:
            return {
                "scanned": 0,
                "updated_count": 0,
                "updates": [],
                "last_gmail_sync": user.last_gmail_sync,
                "remaining": 0,
            }
        seen_ids: set[str] = set()
        for start in range(0, len(target_terms), 20):
            target_group = " ".join(target_terms[start : start + 20])
            query = f"newer_than:14d -in:sent {{{update_terms}}} {{{target_group}}}"
            page_token = None
            while True:
                result = _execute_gmail_request(gmail.users().messages().list(
                    userId="me", q=query, maxResults=100, pageToken=page_token,
                ))
                for item in result.get("messages", []):
                    message_id = item.get("id")
                    if message_id and message_id not in seen_ids:
                        seen_ids.add(message_id)
                        candidate_ids.append(message_id)
                page_token = result.get("nextPageToken")
                if not page_token:
                    break
    except HttpError as exc:
        raise HTTPException(status_code=502, detail="Could not search Gmail messages.") from exc

    processed_ids: set[str] = set()
    for start in range(0, len(candidate_ids), 500):
        chunk = candidate_ids[start : start + 500]
        processed_ids.update(
            row[0]
            for row in database.query(ProcessedEmail.gmail_msg_id)
            .filter(
                ProcessedEmail.user_id == currentUser,
                ProcessedEmail.gmail_msg_id.in_(chunk),
            )
            .all()
        )
    database.commit()

    pending_ids = [message_id for message_id in candidate_ids if message_id not in processed_ids]
    # Gmail lists newest first. Process the oldest unprocessed messages first,
    # and cap full-body fetches so one click stays comfortably within user quota.
    max_emails_per_sync = 20
    remaining_count = max(0, len(pending_ids) - max_emails_per_sync)
    selected_ids = list(reversed(pending_ids))[:max_emails_per_sync]
    unavailable_count = 0
    updates = []
    now = datetime.now(timezone.utc)
    scanned = 0

    for message_id in selected_ids:
        try:
            message = _execute_gmail_request(
                gmail.users().messages().get(
                    userId="me", id=message_id, format="full"
                )
            )
        except HttpError as exc:
            if exc.status_code == 404:
                # The user may delete a message after Gmail search returns its ID.
                database.execute(
                    pg_insert(ProcessedEmail)
                    .values(user_id=currentUser, gmail_msg_id=message_id, processed_at=now)
                    .on_conflict_do_nothing(
                        index_elements=[ProcessedEmail.user_id, ProcessedEmail.gmail_msg_id]
                    )
                )
                database.commit()
                unavailable_count += 1
                continue
            if exc.status_code == 403:
                reason, google_message = _google_http_error_info(exc)
                logger.warning("Gmail sync received HTTP 403 (%s): %s", reason, google_message)
                raise HTTPException(
                    status_code=403,
                    detail=_gmail_403_detail(reason, google_message),
                ) from exc
            logger.error("Gmail sync message fetch failed with HTTP %s (%s).", exc.status_code, exc.reason)
            raise HTTPException(
                status_code=502,
                detail=f"Google Gmail API could not read a message (HTTP {exc.status_code}: {exc.reason or 'unknown error'}). Try syncing again.",
            ) from exc

        headers = {
            header.get("name", "").lower(): _decode_email_header(header.get("value", ""))
            for header in (message.get("payload", {}).get("headers") or [])
        }
        subject = headers.get("subject", "")
        sender = headers.get("from", "")
        body = _decode_gmail_body(message.get("payload", {}))
        target_application = _matching_gmail_application(sender, known_applications, subject, body)
        sender_addresses = _gmail_email_addresses(sender)
        sent_recipient_match = bool(sender_addresses & sent_recipient_addresses)
        sent_thread_match = message.get("threadId") in sent_thread_ids
        if target_application is None and not sent_recipient_match and not sent_thread_match:
            database.execute(
                pg_insert(ProcessedEmail)
                .values(user_id=currentUser, gmail_msg_id=message_id, processed_at=now)
                .on_conflict_do_nothing(
                    index_elements=[ProcessedEmail.user_id, ProcessedEmail.gmail_msg_id]
                )
            )
            database.commit()
            scanned += 1
            continue
        try:
            classification = _classify_job_email(subject, sender, body)
        except Exception as exc:
            raise HTTPException(
                status_code=502,
                detail="Gemini could not classify a Gmail message. Earlier scanned emails are saved; try again to continue.",
            ) from exc

        if (
            classification.is_job_update
            and classification.company.strip()
            and classification.role.strip()
            and classification.status
        ):
            company_row = _binary_search_application_by_company(
                known_applications, classification.company
            )
            base_application = company_row or target_application
            if base_application is not None:
                matching_rows = [
                    application for application in known_applications
                    if companies_match(application.company, base_application.company)
                ]
                matched_row = next(
                    (application for application in matching_rows
                     if application.role.casefold().strip() == classification.role.casefold().strip()),
                    base_application,
                )
                matched_company = matched_row.company
                matched_role = matched_row.role
            else:
                matched_company = classification.company
                matched_role = classification.role
            sent_date = None
            if classification.status == "Applied":
                try:
                    sent_at = datetime.fromtimestamp(
                        int(message.get("internalDate", "0")) / 1000,
                        tz=timezone.utc,
                    )
                    sent_date = sent_at.date().isoformat()
                except (TypeError, ValueError, OSError):
                    sent_date = None

            update = upsert_job_application(
                user_id=currentUser,
                company=matched_company,
                role=matched_role,
                status=classification.status,
                source="Gmail",
                date_applied=sent_date or "",
                notes="\n".join(
                    note
                    for note in (
                        f"Subject: {subject}" if subject else "",
                        classification.notes.strip(),
                    )
                    if note
                ),
            )
            update["subject"] = subject
            updates.append(update)

        database.execute(
            pg_insert(ProcessedEmail)
            .values(
                user_id=currentUser,
                gmail_msg_id=message_id,
                processed_at=now,
            )
            .on_conflict_do_nothing(
                index_elements=[ProcessedEmail.user_id, ProcessedEmail.gmail_msg_id]
            )
        )
        database.commit()
        scanned += 1

    if credentials.refresh_token and credentials.refresh_token != user.gmail_refresh_token:
        user.gmail_refresh_token = credentials.refresh_token
    user.last_gmail_sync = now.isoformat()
    database.commit()

    return {
        "scanned": scanned + unavailable_count,
        "updated_count": len(updates),
        "updates": updates,
        "last_gmail_sync": user.last_gmail_sync,
        "remaining": remaining_count,
    }


@app.exception_handler(HTTPException)
async def http_exception_handler(request: Request, exc: HTTPException):
    return Response(
        content=f"Error: {exc.detail}",
        status_code=exc.status_code,
        media_type="text/plain",
    )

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
        return {'deleted_id':app_id}