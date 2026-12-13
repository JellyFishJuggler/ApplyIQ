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
    password = Column(String, nullable=False)
    mail = Column(String, unique=True, index=True, nullable=False)
    otp = Column(String, nullable=False)
    is_verified = Column(Boolean, default=False)
    gmail_refresh_token = Column(Text, nullable=True)
    gmail_email = Column(String, nullable=True)
    last_gmail_sync = Column(String, nullable=True)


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
    __table_args__ = (
        UniqueConstraint("user_id", "gmail_msg_id", name="uq_processed_email_user_msg"),
    )

    id = Column(Integer, primary_key=True, autoincrement=True)
    user_id = Column(String, index=True, nullable=False)
    gmail_msg_id = Column(String, nullable=False)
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