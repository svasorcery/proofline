"""Neither a released hold nor a submitted refund proves a credit to the customer."""

import pytest

from proofline.domain.assembly import (
    AssemblyOutput,
    EventTime,
    Evidence,
    Fact,
    FollowUp,
    TimelineEvent,
)
from proofline.domain.sources import SourceReference, SourceSnapshot, ValidationContext
from proofline.validation import validate_assembly

RELEASE_AT = "2026-07-01T10:00:00+03:00"
OPEN = "2026-07-01T09:00:00+03:00 | auth.open | Резерв"
RELEASE = f"{RELEASE_AT} | auth.reverse | Банк снял резерв"
SUBMIT = "2026-07-02T10:00:00+03:00 | return.submit | запрос передан банку; трасса other123"
SETTLED_AT = "2026-07-03T11:00:00+03:00"
TRACE = "Трасса: other123"
POSTING = f"Дата проводки по карте получателя: {SETTLED_AT}"
CREDIT = "Кредитование карты получателя по указанной возвратной трассе завершено."


def context(
    ledger: str, bank: str = "Справочная карточка. Запросов return.submit нет."
) -> ValidationContext:
    payment = SourceReference(
        case_id="other", source_id="journal", kind="payment_ledger", locator="a"
    )
    document = SourceReference(case_id="other", source_id="statement", kind="document", locator="b")
    return ValidationContext(
        case_id="other",
        requested_fact_keys=("payment_outcome",),
        catalog=(payment, document),
        sources=(
            SourceSnapshot.from_text(payment, version_id="p", text=ledger),
            SourceSnapshot.from_text(document, version_id="b", text=bank),
        ),
    )


def card() -> AssemblyOutput:
    proof = Evidence(source_id="journal", fragments=[RELEASE])
    return AssemblyOutput(
        case_id="other",
        facts=[Fact(key="payment_outcome", value="refund_settled", evidence=[proof])],
        timeline=[
            TimelineEvent(
                event_type="authorization_released",
                time=EventTime(value=RELEASE_AT, role="occurred"),
                evidence=[proof],
            )
        ],
        readiness="human_review",
        follow_up=FollowUp(action="none", locator=None, requirements=[]),
    )


@pytest.mark.parametrize(
    "mutation", ["fact_only", "no_timeline", "wrong_event", "unrelated_document", "partial_quote"]
)
def test_release_is_not_a_credit(mutation: str) -> None:
    output = card()
    ctx = context(f"{OPEN}\n{RELEASE}\nЗапросов capture и return.submit нет.")
    if mutation == "no_timeline":
        output.timeline.clear()
    if mutation == "wrong_event":
        output.timeline[0].event_type = "refund_settled"
    if mutation == "unrelated_document":
        output.timeline.clear()
        output.facts[0].evidence = [
            Evidence(source_id="statement", fragments=["Справочная карточка."])
        ]
    if mutation == "partial_quote":
        output.timeline.clear()
        output.facts[0].evidence = [Evidence(source_id="journal", fragments=["Банк снял резерв"])]
    result = validate_assembly(output, ctx)
    assert result.state == "blocked_for_approval"
    assert ("release_not_refund", ("facts", 0, "value")) in [
        (i.code, i.path) for i in result.issues
    ]
    assert result.fragments


def test_a_release_event_alone_also_exposes_the_contradiction() -> None:
    output = card()
    output.timeline[0].evidence = [Evidence(source_id="journal", fragments=[RELEASE_AT])]
    output.facts[0].evidence = [Evidence(source_id="journal", fragments=["Резерв снят"])]
    result = validate_assembly(output, context(f"{RELEASE_AT} Резерв снят"))
    # The timestamp alone also fails the independent check for a completed release.
    assert [issue.code for issue in result.issues] == [
        "release_not_refund",
        "authorization_release_event_unverified",
    ]


def test_settlement_event_alone_cannot_relabel_the_release() -> None:
    output = card()
    output.facts[0].value = "authorization_release"
    output.timeline[0].event_type = "refund_settled"
    result = validate_assembly(output, context(RELEASE))
    assert [(issue.code, issue.path) for issue in result.issues] == [
        ("release_not_settlement_event", ("timeline", 0, "evidence"))
    ]


def test_distinct_refund_requires_its_own_linked_statement() -> None:
    output = card()
    ledger = f"{RELEASE}\n{SUBMIT}"
    bank = f"{TRACE}\n{POSTING}\n{CREDIT}"
    submitted = Evidence(source_id="journal", fragments=[SUBMIT])
    statement = Evidence(source_id="statement", fragments=[TRACE, POSTING, CREDIT])
    output.facts[0].evidence = [submitted, statement]
    output.timeline.append(
        TimelineEvent(
            event_type="refund_settled",
            time=EventTime(value=SETTLED_AT, role="occurred"),
            evidence=[submitted, statement],
        )
    )
    assert validate_assembly(output, context(ledger, bank)).issues == ()
    output.facts[0].evidence = [Evidence(source_id="journal", fragments=[RELEASE])]
    assert validate_assembly(output, context(ledger, bank)).state == "blocked_for_approval"
    output.facts[0].evidence = [submitted, statement]
    statement.fragments[0] = "Трасса: unrelated"
    output.timeline[-1].evidence = [submitted, statement]
    mismatch = validate_assembly(
        output, context(ledger, bank.replace(TRACE, statement.fragments[0]))
    )
    assert {issue.code for issue in mismatch.issues} == {
        "release_not_refund",
        "release_not_settlement_event",
    }


def test_valid_release_and_unconfirmed_are_still_reviewable() -> None:
    output = card()
    output.facts[0].value = "authorization_release"
    assert not validate_assembly(output, context(RELEASE)).issues
    output.facts[0].value = "unconfirmed"
    assert not validate_assembly(output, context(RELEASE)).issues


def submitted_card() -> AssemblyOutput:
    submitted = Evidence(source_id="journal", fragments=[SUBMIT])
    return AssemblyOutput(
        case_id="other",
        facts=[Fact(key="payment_outcome", value="refund_pending", evidence=[submitted])],
        timeline=[
            TimelineEvent(
                event_type="refund_initiated",
                time=EventTime(value=SUBMIT.split()[0], role="occurred"),
                evidence=[submitted],
            )
        ],
        readiness="request_evidence",
        follow_up=FollowUp(
            action="ask_user", locator=None, requirements=["bank_settlement_document"]
        ),
    )


def test_credit_by_receipt_makes_a_repeated_statement_request_inconsistent() -> None:
    capture = "2026-07-01T10:00:00Z | capture | аренда, 42 EUR, чек SK-17"
    ledger = f"{capture}\n{SUBMIT}"
    link = "Покупка SK-17. Код возврата other123."
    posting = f"{SETTLED_AT} | КРЕДИТ | возврат по чеку SK-17, +42 EUR."
    final = "Зачислено на карту •0193. Операция проведена окончательно, остаток увеличен."
    bank = "\n".join((link, posting, final))
    result = validate_assembly(submitted_card(), context(ledger, bank))
    assert [i.code for i in result.issues] == ["refund_fact_event_conflict"]
    assert not validate_assembly(submitted_card(), context(ledger)).issues

    settled = settled_card()
    settled.facts[0].evidence[1].fragments = [link, posting, final]
    settled.timeline[-1].evidence[0].fragments = [posting, link, final]
    assert not validate_assembly(settled, context(ledger, bank)).issues
    settled.timeline[-1].evidence[0].fragments.remove(final)
    assert validate_assembly(settled, context(ledger, bank)).state == "blocked_for_approval"


@pytest.mark.parametrize(
    ("old", "new"),
    [
        ("other123", "other1234"),
        ("Покупка SK-17.", "Покупка SK-177."),
        ("по чеку SK-17,", "по чеку SK-18,"),
        ("+42 EUR", "+41 EUR"),
        ("+42 EUR", "+42 USD"),
        ("+42 EUR", "-42 EUR"),
        ("КРЕДИТ", "ОЖИДАНИЕ"),
        ("Зачислено", "Не зачислено"),
        ("проведена окончательно", "ожидает подтверждения"),
        (SETTLED_AT, "2026-07-02T06:59:59Z"),
    ],
)
def test_incomplete_or_unrelated_credit_does_not_override_the_request(old, new):
    ledger = "2026-07-01T10:00:00Z | capture | аренда, 42 EUR, чек SK-17\n" + SUBMIT
    bank = (
        "Покупка SK-17. Код возврата other123.\n"
        f"{SETTLED_AT} | КРЕДИТ | возврат по чеку SK-17, +42 EUR.\n"
        "Зачислено на карту •0193. Операция проведена окончательно, остаток увеличен."
    ).replace(old, new)
    ctx = context(ledger, bank)
    assert not validate_assembly(submitted_card(), ctx).issues
    settled = settled_card()
    settled.facts[0].evidence[1].fragments = bank.splitlines()
    settled.timeline[-1].evidence[0].fragments = bank.splitlines()
    settled.timeline[-1].time.value = bank.splitlines()[1].split()[0]
    assert "refund_event_evidence_missing" in {
        i.code for i in validate_assembly(settled, ctx).issues
    }


@pytest.mark.parametrize("mutation", ["fact", "event", "renamed", "deleted", "clipped"])
def test_submission_alone_is_not_settlement(mutation: str) -> None:
    output = submitted_card()
    ctx = context(SUBMIT)
    assert not validate_assembly(output, ctx).issues
    if mutation != "event":
        output.facts[0].value = "refund_settled"
    if mutation in {"event", "renamed"}:
        output.timeline[0].event_type = "refund_settled"
    if mutation in {"deleted", "clipped"}:
        output.timeline.clear()
    if mutation == "clipped":
        output.facts[0].evidence[0].fragments = ["запрос передан банку"]
    result = validate_assembly(output, ctx)
    assert result.state == "blocked_for_approval"
    assert {issue.code for issue in result.issues} == (
        ({"refund_settlement_link_missing"} if mutation != "event" else set())
        | ({"refund_event_evidence_missing"} if mutation in {"event", "renamed"} else set())
    )


def settled_card() -> AssemblyOutput:
    output = submitted_card()
    output.facts[0].value = "refund_settled"
    output.facts[0].evidence.append(Evidence(source_id="statement", fragments=[TRACE, CREDIT]))
    output.timeline.append(
        TimelineEvent(
            event_type="refund_settled",
            time=EventTime(value=SETTLED_AT, role="occurred"),
            evidence=[Evidence(source_id="statement", fragments=[TRACE, POSTING, CREDIT])],
        )
    )
    output.readiness = "human_review"
    output.follow_up = FollowUp(action="none", locator=None, requirements=[])
    return output


@pytest.mark.parametrize(
    "mutation",
    [
        "other_trace",
        "wrong_date",
        "no_credit",
        "no_event",
        "other_document",
        "second_trace",
        "wrong_fact",
        "no_matching_submit",
        "premature",
        "negated",
        "second_event",
    ],
)
def test_refund_requires_same_trace_credit_and_actual_posting(mutation: str) -> None:
    output = settled_card()
    issued = "2026-07-04T08:30:00+03:00"
    bank = f"Сформирована: {issued}\n{TRACE}\n{POSTING}\n{CREDIT}"
    ledger = SUBMIT
    assert validate_assembly(output, context(ledger, bank)).issues == ()
    event = output.timeline[-1]
    if mutation == "other_trace":
        bank = bank.replace(TRACE, "Трасса: other124")
        for item in (event.evidence[0], output.facts[0].evidence[1]):
            item.fragments[0] = "Трасса: other124"
    if mutation == "wrong_date":
        event.time.value = issued
        event.evidence[0].fragments.append(issued)
    if mutation == "no_credit":
        event.evidence[0].fragments.remove(CREDIT)
    if mutation == "no_event":
        output.timeline.pop()
    if mutation == "second_trace":
        bank += "\nТрасса: other124"
    if mutation == "wrong_fact":
        output.facts[0].evidence.pop()
    if mutation == "no_matching_submit":
        ledger = ledger.replace("return.submit", "return.draft")
        for item in (output.facts[0].evidence[0], output.timeline[0].evidence[0]):
            item.fragments = [ledger]
    if mutation == "premature":
        before = "2026-07-01T21:00:00+03:00"
        bank = bank.replace(SETTLED_AT, before)
        event.time.value = before
        event.evidence[0].fragments[1] = POSTING.replace(SETTLED_AT, before)
        output.timeline.reverse()
    if mutation == "negated":
        bank = bank.replace(CREDIT, "Опровергнуто: " + CREDIT)
    if mutation == "second_event":
        second = output.timeline[0].model_copy(deep=True)
        second.event_type = "refund_settled"
        output.timeline.insert(1, second)
    ctx = context(ledger, bank)
    if mutation == "other_document":
        other = SourceReference(case_id="other", source_id="copy", kind="document", locator="c")
        copy = SourceSnapshot.from_text(other, version_id="c", text=bank)
        ctx = ValidationContext(
            case_id="other",
            requested_fact_keys=ctx.requested_fact_keys,
            sources=(*ctx.sources, copy),
            catalog=(*ctx.catalog, other),
        )
        event.evidence[0].source_id = "copy"
    result = validate_assembly(output, ctx)
    assert result.issues and all(
        i.code in {"refund_event_evidence_missing", "refund_settlement_link_missing"}
        for i in result.issues
    )
