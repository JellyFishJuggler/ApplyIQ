import sys
import traceback
from uuid import uuid4


_ERROR_MESSAGES = {
    "rate_limit": "AI service is temporarily busy (rate limit). Please retry in a moment.",
    "timeout": "The request timed out before finishing. Please try again.",
    "invalid_conversation": "Couldn't process this conversation state. Please retry or start a new chat.",
    "database": "Temporary database issue. Please retry in a moment.",
    "generation_failed": "Something went wrong while generating the response. Please retry.",
}


def build_chat_error_payload(exc: Exception, thread_id: str) -> dict[str, str]:
    error_id = uuid4().hex[:8]
    error_code = classify_chat_error(exc)
    print(
        f"[CHAT ERROR] error_id={error_id} thread_id={thread_id} "
        f"type={type(exc).__name__} message={exc}",
        file=sys.stderr,
    )
    traceback.print_exception(type(exc), exc, exc.__traceback__, file=sys.stderr)
    return {
        "type": "error",
        "error_id": error_id,
        "error_code": error_code,
        "error_message": _ERROR_MESSAGES[error_code],
    }


def classify_chat_error(exc: Exception) -> str:
    message = str(exc).casefold()
    exception_name = type(exc).__name__.casefold()
    module_name = type(exc).__module__.casefold()
    status_code = getattr(exc, "status_code", None)
    code = getattr(exc, "code", None)
    if callable(code):
        code = code()
    code_text = str(code).casefold()

    if (
        status_code == 429
        or "429" in message
        or "rate limit" in message
        or "quota" in message
        or "resourceexhausted" in exception_name
        or "resource_exhausted" in code_text
    ):
        return "rate_limit"
    if (
        "timeout" in message
        or "deadline exceeded" in message
        or "timeout" in exception_name
        or "deadlineexceeded" in exception_name
    ):
        return "timeout"
    if (
        status_code == 400
        or "invalid_argument" in message
        or "invalid argument" in message
        or "bad history" in message
        or "function call turn" in message
        or "invalidargument" in exception_name
    ):
        return "invalid_conversation"
    if (
        module_name.startswith(("sqlalchemy", "psycopg"))
        or "database" in exception_name
        or "connection" in exception_name
        or "sqlstate" in message
    ):
        return "database"
    return "generation_failed"
