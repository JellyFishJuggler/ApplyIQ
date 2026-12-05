from datetime import date, datetime, timedelta


_GOOGLE_SHEETS_EPOCH = date(1899, 12, 30)


def normalize_tracker_date(value: object) -> str | None:
    if value is None:
        return None

    if isinstance(value, str) and not value.strip():
        return None
    if isinstance(value, datetime):
        return value.date().isoformat()
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        try:
            return (_GOOGLE_SHEETS_EPOCH + timedelta(days=value)).isoformat()
        except OverflowError as exc:
            raise ValueError(f"Invalid date value: {value!r}") from exc

    text = str(value).strip()
    if not text:
        return None

    try:
        return date.fromisoformat(text[:10]).isoformat()
    except ValueError:
        pass

    try:
        return datetime.fromisoformat(text.replace("Z", "+00:00")).date().isoformat()
    except ValueError:
        pass

    formats_with_year = (
        "%d %b %Y",
        "%d %B %Y",
        "%d %b %y",
        "%d %B %y",
        "%d-%b-%Y",
        "%d-%b-%y",
        "%b %d %Y",
        "%B %d %Y",
        "%b %d, %Y",
        "%B %d, %Y",
    )
    for date_format in formats_with_year:
        try:
            return datetime.strptime(text, date_format).date().isoformat()
        except ValueError:
            continue

    formats_without_year = ("%d %b", "%d %B", "%b %d", "%B %d")
    for date_format in formats_without_year:
        try:
            parsed = datetime.strptime(text, date_format).date()
            return parsed.replace(year=date.today().year).isoformat()
        except ValueError:
            continue

    raise ValueError(f"Unsupported date format: {value!r}")
