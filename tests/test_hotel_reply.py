import pytest

from proofline.domain.assembly import AssemblyOutput, Evidence, Fact, FollowUp
from proofline.domain.hotel_reply import InvalidRoomReply, apply_offer, matches_room


@pytest.mark.parametrize(
    ("text", "quote", "number", "valid"),
    [
        ("Номер 214 тихий.", "Номер 214 тихий.", "214", True),
        ("Окна в комнате 218 во двор.", "комнате 218 во двор", "218", True),
        ("№ 2140 тихий", "№ 214", "214", False),
        ("№ 214 занят, № 218 свободен", "№ 214 занят, № 218 свободен", "218", False),
        ("№ 214 занят, № 218 свободен", "№ 218 свободен", "218", True),
        ("№ 214 тихий", "тихий", None, False),
        ("№ 214 тихий", "№ 214 тихий", "218", False),
        ("Тихо", "Тихо", "214", False),
    ],
)
def test_only_one_complete_room_in_quote(
    text: str, quote: str, number: str | None, valid: bool
) -> None:
    assert matches_room(text, quote, number) is valid


def test_anonymous_or_unrelated_offer_never_inherits_a_confirmation() -> None:
    guest = Evidence(source_id="guest", fragments=["Если тихо, окна во двор"])
    original = AssemblyOutput(
        case_id="hotel",
        facts=[Fact(key="alternative_acceptance", value="conditional", evidence=[guest])],
        timeline=[],
        readiness="request_evidence",
        follow_up=FollowUp(
            action="ask_user",
            locator=None,
            requirements=["quiet_room", "courtyard_windows", "delivery_receipt"],
        ),
    )
    for number, prefix in [(None, ""), ("214", "Номер 214. ")]:
        quiet = Evidence(source_id="first", fragments=[prefix + "Тихо"])
        windows = Evidence(source_id="second", fragments=[prefix + "Окна во двор"])
        first, offer = apply_offer(
            original, None, quiet, quiet.fragments[0], number, False, ["quiet_room"]
        )
        if number is None:
            with pytest.raises(InvalidRoomReply):
                apply_offer(
                    first, offer, windows, windows.fragments[0], None, True, ["courtyard_windows"]
                )
        new, changed = apply_offer(
            first, offer, windows, windows.fragments[0], number, False, ["courtyard_windows"]
        )
        assert changed.sources == {"courtyard_windows": "second"}
        assert new.follow_up.requirements == ["delivery_receipt", "quiet_room"]
        assert first.facts[0].evidence == [guest, quiet]
        assert new.facts[0].evidence == [guest, windows]
