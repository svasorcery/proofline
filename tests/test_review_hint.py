"""Queue hints must not interpret an arbitrary fragment as a verified statement."""

import pytest

from proofline.application.read_models import _review_hint
from proofline.domain.assembly import AssemblyOutput, Evidence, Fact, FollowUp


@pytest.mark.parametrize(
    ("key", "value", "fragment"),
    [
        (
            "payment_outcome",
            "unconfirmed",
            "Ранее авторизация активна, но теперь операция отменена.",
        ),
        ("payment_outcome", "refund_settled", "ARN возврата: не указан."),
        ("alternative_acceptance", "not_accepted", "Обсуждали, что не переезжаем в новый офис."),
    ],
)
def test_queue_does_not_infer_facts_from_quoted_words(key, value, fragment):
    def hint(text):
        body = AssemblyOutput(
            case_id="demo",
            facts=[
                Fact(key=key, value=value, evidence=[Evidence(source_id="doc", fragments=[text])])
            ],
            timeline=[],
            readiness="human_review",
            follow_up=FollowUp(action="none", locator=None, requirements=[]),
        )
        return _review_hint(body, [])

    assert hint(fragment) == hint("Сверить по документу.")
