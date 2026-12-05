from datetime import date, datetime
from typing import Annotated, Literal, Optional

from langchain_core.runnables import RunnableConfig
from langchain_core.tools import tool
from sqlalchemy import Column, Integer, String, Text, UniqueConstraint, text

from chatbot.database import Base, engine, sessionMaker
from src.chatbot.date_utils import normalize_tracker_date
from src.chatbot.job_application_merge import (
    companies_match,
    merge_job_notes,
    normalize_company_name,
    should_update_gmail_status,
)
from src.chatbot.llm.rag import retrieve_context
from src.chatbot.memory import get_memory, delete_user_memories, add_memory


class JobApplication(Base):
    __tablename__ = "job_applications"
    __table_args__ = (
        UniqueConstraint("user_id", "company", "role", name="uq_user_company_role"),
        {"extend_existing": True},
    )

    id = Column(Integer, primary_key=True, autoincrement=True)
    user_id = Column(String, index=True, nullable=False)
    company = Column(String, nullable=False)
    role = Column(String, nullable=False)
    role_track = Column(String, default="Other")
    source = Column(String, nullable=True)
    date_applied = Column(String, nullable=True)
    status = Column(String, nullable=False)
    contact_referral = Column(String, nullable=True)
    follow_up_date = Column(String, nullable=True)
    job_link = Column(Text, nullable=True)
    notes = Column(Text, nullable=True)
    updated_at = Column(String, nullable=False)

Base.metadata.create_all(bind=engine)


def upsert_job_application(
    *,
    user_id: str,
    company: str,
    role: str,
    status: str,
    source: str = "",
    date_applied: str = "",
    role_track: str = "",
    contact_referral: str = "",
    follow_up_date: str = "",
    job_link: str = "",
    notes: str = "",
) -> dict[str, str | None]:
    """Upsert a tracker row, merging records for equivalent company names."""
    userid = str(user_id).strip()
    clean_company = company.strip()
    clean_role = role.strip()
    if not userid or not clean_company or not clean_role:
        raise ValueError("user_id, company, and role must be non-empty")

    now_time = datetime.now().strftime("%Y-%m-%d %H:%M")
    normalized_date = normalize_tracker_date(date_applied)
    normalized_follow_up_date = normalize_tracker_date(follow_up_date)
    resolved_track = role_track.strip() or _detect_role_track(clean_role)

    insert_values = {
        "user_id": userid,
        "company": clean_company,
        "role": clean_role,
        "role_track": resolved_track,
        "source": source.strip() or None,
        "date_applied": normalized_date,
        "status": status,
        "contact_referral": contact_referral.strip() or None,
        "follow_up_date": normalized_follow_up_date,
        "job_link": job_link.strip() or None,
        "notes": notes.strip() or None,
        "updated_at": now_time,
    }

    with sessionMaker() as conn:
        conn.execute(
            text("SELECT pg_advisory_xact_lock(hashtextextended(:user_id, 0))"),
            {"user_id": userid},
        )
        existing_rows = (
            conn.query(JobApplication)
            .filter(JobApplication.user_id == userid)
            .all()
        )
        matching_rows = [
            application
            for application in existing_rows
            if companies_match(application.company, clean_company)
        ]

        if matching_rows:
            normalized_company = normalize_company_name(clean_company)
            matching_rows.sort(
                key=lambda application: (
                    normalize_company_name(application.company) == normalized_company,
                    application.role.casefold().strip() == clean_role.casefold(),
                    application.id or 0,
                ),
                reverse=True,
            )
            application = matching_rows[0]
            is_gmail_update = source.strip().casefold() == "gmail"
            if not is_gmail_update or should_update_gmail_status(
                application.status, status
            ):
                application.status = status

            for field in (
                "source",
                "date_applied",
                "role_track",
                "contact_referral",
                "follow_up_date",
                "job_link",
            ):
                if insert_values[field]:
                    setattr(application, field, insert_values[field])

            application.notes = merge_job_notes(
                application.notes,
                insert_values["notes"],
                from_gmail=is_gmail_update,
            )
            application.updated_at = now_time
        else:
            application = JobApplication(**insert_values)
            conn.add(application)

        result = {
            "company": application.company,
            "role": application.role,
            "status": application.status,
            "role_track": application.role_track,
            "source": application.source,
            "date_applied": application.date_applied,
            "notes": application.notes,
        }
        conn.commit()

    return result

def _detect_role_track(role: str) -> str:
    r = role.lower()
    if any(k in r for k in ["ux", "ui/", "product design", "experience design"]):
        return "UX/Design"
    if any(k in r for k in ["ai", "ml", "machine learning", "deep learning", "genai", "llm", "prompt"]):
        return "AI/ML"
    if any(k in r for k in ["data", "analyst", "analytics", "bi "]):
        return "Data"
    if any(k in r for k in ["software", "sde", "backend", "frontend", "full stack", "developer", "engineer"]):
        return "Software"
    if any(k in r for k in ["product", "business", "growth", "founder"]):
        return "Product/Biz"
    return "Other"


def _compute_next_action(status: str, date_applied: Optional[str]) -> str:
    if status in {"Offer", "Rejected", "Ghosted", "Withdrawn"}:
        return "Closed"
    if status == "Replied":
        return "Reply / schedule call"
    if status in {"Assessment", "Interview"}:
        return "Prepare & complete round"
    if status in {"Applied", "Viewed"} and date_applied:
        try:
            normalized_date = normalize_tracker_date(date_applied)
            if normalized_date is None:
                return "Wait for response"
            days = (date.today() - date.fromisoformat(normalized_date)).days
            if days >= 14:
                return "Send polite follow-up"
        except ValueError:
            pass
    return "Wait for response"


@tool
def search_career_documents(
    config: RunnableConfig,
    query: Annotated[
        str, "Free-text search terms for a skill, project, metric, or requirement."
    ],
    filename: Annotated[
        str,
        "Exact uploaded filename to restrict the search; empty string searches all documents.",
    ] = "",
) -> str:
    """Search facts inside the user's uploaded career documents using a free-text query and an optional exact filename.

    Use ONLY when the user asks for specific details inside their uploaded resume, project reports, or job descriptions, such as skills, experience, projects, education, or metrics.

    Do NOT call this just to check which files are uploaded—that information is already in the system prompt—and do not use it for job-application tracking or general advice.
    """
    userid = config["configurable"]["user_id"]
    return retrieve_context(query, userid, filename=filename or None)


@tool
def analyze_jd_match(
    job_description: Annotated[
        str, "Full text or key requirements of the target job posting."
    ],
    config: RunnableConfig,
) -> str:
    """Fetch the user's uploaded resume context and pair it with a pasted job description so the assistant can identify matched skills, missing keywords, and alignment gaps.

    Use ONLY when the user provides a job description and asks how well their profile fits that specific role.

    Do NOT call this to summarize a resume, list uploaded files, or answer a question that has no target job description.
    """
    userid = config["configurable"]["user_id"]
    resume_context = retrieve_context(job_description, userid)

    if resume_context == "No context available":
        return "No uploaded resume found for this user. Ask the user to upload their resume first."

    return (
        f"CANDIDATE RESUME CONTEXT:\n{resume_context}\n\n"
        f"TARGET JOB DESCRIPTION:\n{job_description}\n\n"
        "Compare the candidate's actual resume context above against the job description. "
        "List: (1) Matched skills & projects with evidence, (2) Missing keywords or skill gaps, "
        "and (3) An honest overall fit verdict."
    )


@tool
def generate_interview_questions(
    target_role: Annotated[
        str, "Job title to practice for, e.g. 'Backend Developer'."
    ],
    config: RunnableConfig,
    focus_area: Annotated[
        str, "Interview emphasis: 'technical', 'system_design', or 'behavioral'."
    ] = "technical",
) -> str:
    """Fetch the user's uploaded experience and projects to build tailored mock interview questions for a target role and focus area.

    Use ONLY when the user asks to practice an interview or requests mock questions for a specific role.

    Do NOT call this for general career advice, to list uploaded files, or when the user has not named a role; it returns a clear 'no resume' message when no document context exists.
    """
    userid = config["configurable"]["user_id"]
    resume_context = retrieve_context(
        query=f"{target_role} {focus_area} experience project skills", user_id=userid
    )

    if resume_context == "No context available":
        return "No uploaded resume found for this user. Ask the user to upload their resume first."

    return (
        f"Target Role: \n{target_role}\n\n"
        f"Focus Area: \n{focus_area}\n\n"
        f"Resume Context: \n{resume_context}\n\n"
        f"Provide a set of questions based on the above information and from fetched resume. If resume has multiple experience in different fields then provide a set of 5 questions based on each experience. Follow the similar pattern in case of multiple projects.\n\n"
    )


@tool
def log_job_application(
    company: Annotated[str, "Company name, e.g. 'Amazon'."],
    role: Annotated[str, "Position title, e.g. 'AI/ML Intern'."],
    status: Annotated[
        Literal[
            "Applied",
            "Viewed",
            "Replied",
            "Assessment",
            "Interview",
            "Offer",
            "Rejected",
            "Ghosted",
            "Withdrawn",
            "To Be Sent",
            "In Progress",
        ],
        "Application status matching tracker values.",
    ],
    config: RunnableConfig,
    source: Annotated[str, "Where applied: 'LinkedIn', 'Cold Email', 'Indeed', 'Company Website', 'Wellfound', 'Naukri', 'Referral', or 'Other'."] = "",
    date_applied: Annotated[str, "Date applied; accepts YYYY-MM-DD or common forms such as '21 Oct'. If the year is omitted, the current year is used. Leave empty to use today."] = "",
    role_track: Annotated[str, "Track: 'AI/ML', 'Data', 'Software', 'UX/Design', 'Product/Biz', or 'Other'. Leave empty to auto-detect."] = "",
    contact_referral: Annotated[str, "Recruiter email, referrer name, or contact info."] = "",
    follow_up_date: Annotated[str, "Planned follow-up date; accepts YYYY-MM-DD or common forms such as '21 Oct'. If the year is omitted, the current year is used."] = "",
    job_link: Annotated[str, "URL of the job posting."] = "",
    notes: Annotated[str, "Extra notes, stipend details, or context."] = "",
) -> str:
    """Create or update one job application in the user's tracker with full metadata (source, date, track, contact, link, notes)."""
    resolved_date = normalize_tracker_date(date_applied) or date.today().isoformat()
    result = upsert_job_application(
        user_id=config["configurable"]["user_id"],
        company=company,
        role=role,
        status=status,
        source=source,
        date_applied=resolved_date,
        role_track=role_track,
        contact_referral=contact_referral,
        follow_up_date=follow_up_date,
        job_link=job_link,
        notes=notes,
    )

    return (
        f"Saved in tracker -> {result['company']} | {result['role']} [{result['role_track']}] | "
        f"Status: {status} | Source: {source or 'N/A'} | Applied: {resolved_date}."
    )


@tool
def get_job_application(
    config: RunnableConfig,
    status_filter: Annotated[str, "Optional status filter (e.g. 'Applied', 'Replied', 'Assessment') or 'active' to hide Rejected/Ghosted/Withdrawn. Empty returns recent applications."] = "",
    role_track: Annotated[str, "Optional track filter: 'AI/ML', 'Data', 'Software', 'UX/Design', 'Product/Biz', 'Other'."] = "",
) -> str:
    """List tracked job applications with company, role, track, source, date applied, days elapsed, status, next action, and notes."""
    userid = str(config["configurable"]["user_id"]).strip()

    with sessionMaker() as conn:
        q = conn.query(JobApplication).filter(JobApplication.user_id == userid)
        if status_filter.lower() == "active":
            q = q.filter(~JobApplication.status.in_(["Rejected", "Ghosted", "Withdrawn"]))
        elif status_filter.strip():
            q = q.filter(JobApplication.status.ilike(status_filter.strip()))
        if role_track.strip():
            q = q.filter(JobApplication.role_track.ilike(role_track.strip()))

        rows = q.all()

    if not rows:
        return "No matching job applications found in the tracker."

    def normalized_sort_date(application: JobApplication) -> str:
        try:
            return normalize_tracker_date(application.date_applied) or ""
        except ValueError:
            return ""

    rows.sort(key=normalized_sort_date, reverse=True)

    lines = []
    for r in rows[:50]:
        days_str = ""
        date_display = r.date_applied or "-"
        if r.date_applied:
            try:
                normalized_date = normalize_tracker_date(r.date_applied)
                if normalized_date is None:
                    raise ValueError(f"Invalid date value: {r.date_applied!r}")
                date_display = normalized_date
                days = (date.today() - date.fromisoformat(normalized_date)).days
                days_str = f" ({days}d ago)"
            except ValueError:
                pass
        next_act = _compute_next_action(r.status, r.date_applied)
        lines.append(
            f"- **{r.company}** | {r.role} [{r.role_track or 'Other'}] | "
            f"Status: {r.status} | Source: {r.source or '-'} | "
            f"Applied: {date_display}{days_str} | Next: {next_act}"
            + (f" | Contact: {r.contact_referral}" if r.contact_referral else "")
            + (f" | Notes: {r.notes}" if r.notes else "")
        )

    return "TRACKED JOB APPLICATIONS:\n" + "\n".join(lines)

@tool
def save_user_memories(config: RunnableConfig, fact: str, category: str = "general"):
    """Call the add_memory function to save or update a fact associated with a user's long-term memory."""

    if not fact.strip():
        return "No fact provided to save in memory."

    add_memory(user_id=config["configurable"]["user_id"], fact=fact, category=category)
    return f'Saved morning memory for user {config["configurable"]["user_id"]} with category "{category}".'


@tool
def delete_user_memories_tool(config: RunnableConfig    ):
    """Call the delete_user_memories function to delete all saved memory facts for a user."""
    delete_user_memories(user_id=config["configurable"]["user_id"])
    return f'Deleted all memories for user {config["configurable"]["user_id"]}.'


def delete_user_jobs(user_id: str):
    with sessionMaker() as conn:
        conn.query(JobApplication).filter(
            JobApplication.user_id == str(user_id).strip()
        ).delete()
        conn.commit()
