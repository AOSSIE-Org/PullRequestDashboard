import pytest

from github import extract_linked_issue


@pytest.mark.parametrize(
    ("body", "expected"),
    [
        ("", None),
        (None, None),
        ("This prefixes #42 with v2", None),
        ("Encloses #99 in quotes", None),
        ("Discloses #7 in docs", None),
        ("Fix #12", 12),
        ("Fixed #13", 13),
        ("Fixes #14", 14),
        ("Fixes: #15", 15),
        ("close #21", 21),
        ("closed #22", 22),
        ("Closes #7", 7),
        ("resolve #31", 31),
        ("resolved #32", 32),
        ("Resolves: #33", 33),
        ("Summary line\n\nFixes #44\nMore context", 44),
        ("No linked issue here", None),
    ],
)
def test_extract_linked_issue(body: str | None, expected: int | None) -> None:
    """Verify word-boundary, keyword, and colon handling for linked issues."""
    assert extract_linked_issue(body) == expected
