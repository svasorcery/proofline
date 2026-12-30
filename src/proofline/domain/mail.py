"""Literal headers in an exported email or delivery receipt."""

import re

SENT = "Date|Отправлено клиентом"
RECEIVED = "Received by supplier|Получено поставщиком|Доставлено поставщику"


def header_values(text: str, labels: str) -> list[str]:
    return re.findall(rf"^(?:{labels})[ \t]*:[ \t]*(.*)$", text, re.I | re.M)


def message_id(text: str) -> str | None:
    """Compare the whole token, preserving case. Never substitute a thread reference."""
    values = header_values(text, "Message-ID")
    if not values:
        return None
    if len(values) != 1:
        raise ValueError("Ambiguous Message-ID")
    value = values[0].strip()
    if not re.fullmatch(r"<[^<>\s]+>|[^<>\s]+", value):
        raise ValueError("Invalid Message-ID")
    return value


def same_message(sent: str | None, received: str | None, *, combined: bool) -> bool:
    return sent == received and (combined or sent is not None)
