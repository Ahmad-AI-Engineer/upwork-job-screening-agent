import pytest

from app.reasons import RULE_REASONS, describe_rejection, parse_rule_codes


def test_all_21_rules_have_text():
    assert set(RULE_REASONS) == {f"R{i}" for i in range(1, 22)}


@pytest.mark.parametrize(
    "value, expected",
    [
        ("R1, R8", ["R1", "R8"]),
        ("['R1', 'R8']", ["R1", "R8"]),
        (["r3", "R3", "R21"], ["R3", "R21"]),
        ("", []),
        (None, []),
    ],
)
def test_parse_rule_codes(value, expected):
    assert parse_rule_codes(value) == expected


def test_work_type_rule_is_described():
    reason = describe_rejection("R1, R8")
    assert "R8" in reason and "sales or lead generation" in reason
    assert "not the type of work" not in reason


def test_budget_or_location_only_is_marked():
    assert describe_rejection(["R1"]).endswith("Budget or client location only, not the type of work")


def test_no_rule_codes():
    assert describe_rejection(None, manual=True) == "Rejected by the BD team"
    assert describe_rejection("R99").startswith("Rejected by the automatic")
