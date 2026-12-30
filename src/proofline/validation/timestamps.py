"""Parse explicit-offset timestamps without repairing or truncating source values."""

import re
from collections.abc import Iterator, Mapping, Sequence
from datetime import UTC, datetime

from proofline.domain.sources import SourceSnapshot
from proofline.validation.result import IssueCode, ResolvedFragment

_TIMESTAMP = re.compile(
    r"[0-9]{4}-[0-9]{2}-[0-9]{2}T(?:[01][0-9]|2[0-3]):[0-5][0-9]"
    r"(?::[0-5][0-9](?:[.,][0-9]{1,6})?)?"
    r"(?:Z|[+-](?:[01][0-9]|2[0-3])(?::?[0-5][0-9])?)"
)
_CONTINUATION = re.compile(r"[.,:+-][0-9]")
_SENT_LABEL = re.compile(
    r"\b(?:уведомление(?:\s+об\s+отмене)?\s+отправлено|отправлено\s+уведомление|"
    r"(?:дата(?:\s+и\s+время)?|время)\s+отправки\s+уведомления)"
    r"(?:\s+об\s+отмене)?(?:\s+клиенту)?\s*:\s*$",
    re.IGNORECASE,
)
_PASSENGER_MAIL = re.compile(
    r"\bкогда\s+(?:письмо|уведомление)\s+ушло\s+(?:пассажиру|клиенту)\s*:\s*$", re.I
)
_DISPATCH_LABEL = re.compile(
    r"\b(?:передано\s+(?:смс|sms)[- ]оператору|доставлено\s+(?:на телефон|абоненту)|"
    r"время доставки (?:уведомления|смс|sms)(?: абоненту)?)\s*:\s*$",
    re.I,
)
_CREATED_LABEL = re.compile(
    r"\b(?:документ\s+сформирован|уведомление\s+сформировано|"
    r"(?:дата|время)\s+формирования\s+(?:документа|уведомления))\s*:\s*$",
    re.IGNORECASE,
)
_SENT_LOG_FIELD = re.compile(
    r"[ \t]*\|[ \t]*(?:отправка уведомления|уведомление отправлено)(?: клиенту)?[ \t]*\|",
    re.IGNORECASE,
)


def parse_instant(value: str) -> datetime:
    if _TIMESTAMP.fullmatch(value) is None:
        raise ValueError("Expected an extended ISO8601 timestamp with an explicit offset")
    return datetime.fromisoformat(value).astimezone(UTC)


def literal_timestamp_starts(value: str, span: ResolvedFragment, source_text: str) -> Iterator[int]:
    if not value:
        return
    offset = span.fragment.find(value)
    while offset >= 0:
        start = span.start_cp + offset
        end = start + len(value)
        suffix = source_text[end:]
        left_boundary = start == 0 or not source_text[start - 1].isalnum()
        right_boundary = not (suffix[:1].isalnum() or _CONTINUATION.match(suffix))
        if left_boundary and right_boundary:
            yield start
        offset = span.fragment.find(value, offset + 1)


def timestamp_issue(
    value: str,
    fragments: Sequence[ResolvedFragment],
    sources: Mapping[str, SourceSnapshot],
    *,
    cancellation: bool,
    archived: bool = False,
) -> IssueCode | None:
    """Check only the event's cited occurrences, including the label outside a short quote."""
    issue: IssueCode = "time_not_in_fragments"
    for span in fragments:
        text = sources[span.source_id].text
        for offset in literal_timestamp_starts(value, span, text):
            if not cancellation:
                return None
            prefix = text[text.rfind("\n", 0, offset) + 1 : offset]
            if (
                _SENT_LABEL.search(prefix)
                or _SENT_LOG_FIELD.match(text, offset + len(value))
                or (
                    not archived
                    and (_PASSENGER_MAIL.search(prefix) or _DISPATCH_LABEL.search(prefix))
                )
            ):
                issue = "notification_time_used_as_cancellation"
            elif _CREATED_LABEL.search(prefix):
                if issue == "time_not_in_fragments":
                    issue = "document_time_used_as_cancellation"
            else:
                # The operation can legitimately coincide with a notification.
                return None
    return issue
