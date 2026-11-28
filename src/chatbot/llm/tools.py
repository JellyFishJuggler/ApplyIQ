from datetime import datetime
import sqlite3
import os
from typing import Annotated, Literal, Optional

from langchain_core.runnables import RunnableConfig
from langchain_core.tools import tool

from src.chatbot.llm.rag import retrieve_context
from ..config import DATA_DIR

JOB_DB_PATH = str(DATA_DIR / "job_tracker.db")


def _init_tracker_db():
    with sqlite3.connect(JOB_DB_PATH) as conn:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS job_applications (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id TEXT NOT NULL,
                company TEXT NOT NULL,
                role TEXT NOT NULL,
                status TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                UNIQUE(user_id, company, role)
            )
        """)


_init_tracker_db()


@tool
def search_career_documents(
    config: RunnableConfig,
    query: Annotated[str, "Free-text search terms for a skill, project, metric, or requirement."],
    filename: Annotated[str, "Exact uploaded filename to restrict the search; empty string searches all documents."] = "",
) -> str:
    """Search facts inside the user's uploaded career documents using a free-text query and an optional exact filename.

    Use ONLY when the user asks for specific details inside their uploaded resume, project reports, or job descriptions, such as skills, experience, projects, education, or metrics.

    Do NOT call this just to check which files are uploaded—that information is already in the system prompt—and do not use it for job-application tracking or general advice.
    """
    userid = config['configurable']['user_id']
    return retrieve_context(query, userid, filename=filename or None)


@tool
def analyze_jd_match(
    job_description: Annotated[str, "Full text or key requirements of the target job posting."],
    config: RunnableConfig,
) -> str:
    """Fetch the user's uploaded resume context and pair it with a pasted job description so the assistant can identify matched skills, missing keywords, and alignment gaps.

    Use ONLY when the user provides a job description and asks how well their profile fits that specific role.

    Do NOT call this to summarize a resume, list uploaded files, or answer a question that has no target job description.
    """
    userid = config['configurable']['user_id']
    resume_context = retrieve_context(job_description, userid)

    if resume_context == 'No context available':
        return 'No uploaded resume found for this user. Ask the user to upload their resume first.'

    return (
        f"CANDIDATE RESUME CONTEXT:\n{resume_context}\n\n"
        f"TARGET JOB DESCRIPTION:\n{job_description}\n\n"
        "Compare the candidate's actual resume context above against the job description. "
        "List: (1) Matched skills & projects with evidence, (2) Missing keywords or skill gaps, "
        "and (3) An honest overall fit verdict."
    )


@tool
def generate_interview_questions(
    target_role: Annotated[str, "Job title to practice for, e.g. 'Backend Developer'."],
    config: RunnableConfig,
    focus_area: Annotated[str, "Interview emphasis: 'technical', 'system_design', or 'behavioral'."] = "technical",
) -> str:
    """Fetch the user's uploaded experience and projects to build tailored mock interview questions for a target role and focus area.

    Use ONLY when the user asks to practice an interview or requests mock questions for a specific role.

    Do NOT call this for general career advice, to list uploaded files, or when the user has not named a role; it returns a clear 'no resume' message when no document context exists.
    """
    userid = config['configurable']['user_id']
    resume_context = retrieve_context(
        query=f'{target_role} {focus_area} experience project skills', user_id=userid
    )

    if resume_context == 'No context available':
        return 'No uploaded resume found for this user. Ask the user to upload their resume first.'

    return (
        f"Target Role: \n{target_role}\n\n"
        f"Focus Area: \n{focus_area}\n\n"
        f"Resume Context: \n{resume_context}\n\n"
        f"Provide a set of questions based on the above information and from fetched resume. If resume has multiple experience in different fields then provide a set of 5 questions based on each experience. Follow the similar pattern in case of multiple projects.\n\n"
    )


@tool
def log_job_application(
    company: Annotated[str, "Company name, e.g. 'Google'."],
    role: Annotated[str, "Position title, e.g. 'Backend Developer'."],
    status: Annotated[
        Literal['Applied', 'Interviewing', 'Offer', 'Rejected', 'Ghosted'],
        "Exactly one of: 'Applied', 'Interviewing', 'Offer', 'Rejected', 'Ghosted' (case-sensitive).",
    ],
    config: RunnableConfig,
) -> str:
    """Create or update one job application in the user's personal tracker from the company, role, and status provided.

    Use ONLY when the user explicitly says they applied, are interviewing, received an offer or rejection, or asks to record or change an application's status.

    Do NOT call this to list applications, to search uploaded documents, or when either the company or the role is missing.
    """
    userid = config['configurable']['user_id']
    now_time = datetime.now().strftime("%Y-%m-%d %H:%M")

    with sqlite3.connect(JOB_DB_PATH) as conn:
        conn.execute(
            """
            INSERT INTO job_applications(user_id, company, role, status, updated_at)
            VALUES(?,?,?,?,?)
            ON CONFLICT(user_id,company,role)
            DO UPDATE SET status = excluded.status, updated_at = excluded.updated_at
            """,
            (userid, company.strip(), role.strip(), status, now_time),
        )

    return (
        f"Saved in tracker -> Company: {company} | Role: {role} | Status: {status} (Updated: {now_time}). "
        "Confirm this update clearly to the user."
    )


@tool
def get_job_application(config: RunnableConfig) -> str:
    """List all tracked job applications for the user with company, role, status, and last-updated time.

    Use ONLY when the user asks which applications they have applied to or wants to check a tracked application's status.

    Do NOT call this to add or change an application, or to search the user's uploaded documents.
    """
    userid = config['configurable']['user_id']

    with sqlite3.connect(JOB_DB_PATH) as conn:
        rows = conn.execute(
            """
            SELECT company, role, status, updated_at
            FROM job_applications
            WHERE user_id = ?
            ORDER BY updated_at DESC
            """,
            (userid,),
        ).fetchall()

    if not rows:
        return "No job applications found in the tracker for this user yet."

    formatted_rows = "\n".join(
        f"- {company} | {role} | Status: {status} (Updated: {updated_at})"
        for company, role, status, updated_at in rows
    )

    return (
            f"TRACKED JOB APPLICATIONS:\n{formatted_rows}\n\n"
            "Present these tracked applications clearly to the user."
    )


def delete_user_jobs(user_id: str):
    if not os.path.exists(JOB_DB_PATH):  # jo variable tools.py:9 par defined hai
        return
    with sqlite3.connect(JOB_DB_PATH) as conn:
        conn.execute("DELETE FROM job_applications WHERE user_id = ?", (user_id,))
