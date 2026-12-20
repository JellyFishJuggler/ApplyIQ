import re

from src.chatbot.date_utils import normalize_tracker_date


_COMPANY_SUFFIXES = {
    "india",
    "pvt",
    "ltd",
    "private",
    "limited",
    "inc",
    "corp",
    "technologies",
    "solutions",
    "services",
}

_STATUS_RANKS = {
    "applied": 1,
    "assessment": 2,
    "interview": 3,
    "offer": 4,
    "rejected": 4,
}


def normalize_company_name(company: str) -> str:
    normalized = re.sub(r"[\W_]+", " ", company.casefold()).strip()
    words = normalized.split()
    while words and words[-1] in _COMPANY_SUFFIXES:
        words.pop()
    return " ".join(words) or normalized


def companies_match(left: str, right: str) -> bool:
    normalized_left = normalize_company_name(left)
    normalized_right = normalize_company_name(right)
    if normalized_left == normalized_right:
        return True
    return (
        len(normalized_left) >= 4
        and len(normalized_right) >= 4
        and (
            normalized_left in normalized_right
            or normalized_right in normalized_left
        )
    )


def application_matches_delete_filters(
    *,
    company: str,
    role: str,
    role_track: str,
    status: str,
    source: str,
    date_applied: str | None,
    updated_at: str | None,
    filters: dict[str, str],
) -> bool:
    if filters.get("company") and not companies_match(company or "", filters["company"]):
        return False
    if filters.get("role") and (role or "").casefold().strip() != filters["role"].casefold():
        return False
    values = {
        "role_track": role_track,
        "status": status,
        "source": source,
    }
    for field, value in values.items():
        if filters.get(field) and (value or "").casefold().strip() != filters[field].casefold():
            return False

    for value, start_key, end_key in (
        (date_applied, "applied_date_from", "applied_date_to"),
        (updated_at, "updated_date_from", "updated_date_to"),
    ):
        start = filters.get(start_key)
        end = filters.get(end_key)
        if not start and not end:
            continue
        try:
            normalized_value = normalize_tracker_date(value)
        except ValueError:
            return False
        if (
            normalized_value is None
            or (start and normalized_value < start)
            or (end and normalized_value > end)
        ):
            return False
    return True


def status_rank(status: str) -> int:
    return _STATUS_RANKS.get(status.strip().casefold(), 0)


def should_update_gmail_status(existing_status: str, new_status: str) -> bool:
    return status_rank(new_status) >= status_rank(existing_status)


def merge_job_notes(
    existing_notes: str | None,
    incoming_notes: str | None,
    *,
    from_gmail: bool,
) -> str | None:
    existing = (existing_notes or "").strip()
    incoming = (incoming_notes or "").strip()
    if not incoming:
        return existing or None

    note = f"[Gmail] {incoming}" if from_gmail else incoming
    if not existing:
        return note

    existing_blocks = existing.split("\n\n")
    if note in existing_blocks:
        return existing
    return f"{existing}\n\n{note}"
