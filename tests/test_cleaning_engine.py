"""Multi-column cleaning steps (params["cols"])."""
from services.preprocessing_service import CleaningEngine

H = ["id", "sex", "gpa", "income"]
R = [
    ["1", "M", "90", ""],
    ["2", "", "85", "low"],
    ["3", "F", "", "low"],
]


def test_drop_several_columns_in_one_step():
    h, r = CleaningEngine.apply(H, R, [
        {"op": "drop_column", "params": {"cols": ["sex", "income"]}, "label": ""}
    ])
    assert h == ["id", "gpa"]
    assert r == [["1", "90"], ["2", "85"], ["3", ""]]


def test_fill_mode_on_several_columns():
    h, r = CleaningEngine.apply(H, R, [
        {"op": "fill_missing_mode", "params": {"cols": ["sex", "income"]}, "label": ""}
    ])
    assert all(row[h.index("income")] == "low" for row in r)
    assert all(row[h.index("sex")] for row in r)
    assert r[2][h.index("gpa")] == ""          # untouched column


def test_single_col_steps_still_work():
    h, _ = CleaningEngine.apply(H, R, [
        {"op": "drop_column", "params": {"col": "gpa"}, "label": ""}
    ])
    assert h == ["id", "sex", "income"]


def test_unknown_columns_are_ignored():
    h, r = CleaningEngine.apply(H, R, [
        {"op": "drop_column", "params": {"cols": ["nope", "sex"]}, "label": ""}
    ])
    assert h == ["id", "gpa", "income"]
    assert len(r) == 3
