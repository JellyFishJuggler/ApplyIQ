# =============================================================================
# model.py — SQLAlchemy ORM models for the ApplyIQ chatbot database.
#
# Defines the database tables used by the FastAPI backend:
#
#   User           — Accounts table (username, password hash, email, OTP,
#                     verification flag).
#   ChatThread     — Chat conversation threads, linked to a user, storing
#                     the thread title and a JSONB array of messages.
#   ProcessedEmail — Kept for schema compatibility (no longer written to).
#   ApplicationUpdate — Pydantic model describing a single job application
#                     update (company, role, status, source, date, notes).
#
# All models inherit from `Base` defined in `chatbot.database`.
# =============================================================================
from chatbot.database import Base
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy import Column, Integer, String, Boolean, DateTime, Text, UniqueConstraint, ForeignKey
from datetime import datetime, timezone
from pydantic import BaseModel
from typing import Optional

class User(Base):

    __tablename__ = 'users'

    id = Column(Integer, primary_key=True, index=True, autoincrement=True)
    username = Column(String, unique=True, index=True, nullable=False)
    password_hash = Column("password", String, nullable=True)
    mail = Column(String, unique=True, index=True, nullable=False)
    otp = Column(String, nullable=False, default="")
    is_verified = Column(Boolean, default=False, nullable=False)
    google_sub = Column("google_id", String, unique=True, index=True, nullable=True)
    auth_provider = Column("auth_proiver", String, nullable=False, default="local", server_default="local")
    email_verified = Column(Boolean, default=False, nullable=False, server_default="false")


class ChatThread(Base):

    __tablename__ = 'chat_threads'

    thread_id = Column(String, primary_key=True, index=True)
    user_id = Column(
        String,
        ForeignKey("users.username", ondelete="CASCADE", name="fk_chat_threads_user"),
        index=True,
        nullable=False,
    )
    title = Column(String, default='New Chat', nullable=False)
    updated_at = Column(DateTime, default=datetime.now(timezone.utc), onupdate=datetime.now(timezone.utc))
    messages = Column(JSONB, nullable=False, default=list)


class ProcessedEmail(Base):
    __tablename__ = "processed_emails"

    id = Column(Integer, primary_key=True, autoincrement=True)
    user_id = Column(String, index=True, nullable=False)
    processed_at = Column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc), nullable=False)

class ApplicationUpdate(BaseModel):
    company: Optional[str] = None
    role: Optional[str] = None
    role_track: Optional[str] = None
    status: Optional[str] = None
    source: Optional[str] = None
    date_applied: Optional[str] = None
    job_url: Optional[str] = None
    notes: Optional[str] = None