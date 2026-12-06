import pytest
from services.school_year_service import normalize, suggest_next, SchoolYear


@pytest.mark.parametrize("text, out", [
    ("2027-2028", "2027-2028"), (" 2027 - 2028 ", "2027-2028"),
    ("2027–2028", "2027-2028"), ("2027/2028", "2027-2028")])
def test_normalize_accepts_common_spellings(text, out):
    assert normalize(text) == out


@pytest.mark.parametrize("text", ["2027", "2027-2029", "2028-2027", "27-28", "abcd-efgh", ""])
def test_normalize_rejects_bad_years(text):
    with pytest.raises(ValueError):
        normalize(text)


def test_suggest_next():
    assert suggest_next(["2024-2025", "2026-2027", "2025-2026"]) == "2027-2028"


def test_removal_rules():
    base = dict(academic_year="2027-2028", added_at=None, added_by="", interventions=0)
    assert SchoolYear(**base, is_current=False, predictions=0, uploads=0).can_remove
    assert not SchoolYear(**base, is_current=True, predictions=0, uploads=0).can_remove
    used = SchoolYear(**base, is_current=False, predictions=12, uploads=0)
    assert not used.can_remove and "12 prediction" in used.why_not_removable
