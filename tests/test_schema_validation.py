import pytest
from unittest.mock import patch
import ollama
from render import (
    risk_badge,
    bullet_list,
    pr_detail_block,
    build_isolated_html,
    build_conflict_html,
)


def test_risk_badge_defaults_on_none_and_empty() -> None:
    badge_none = risk_badge(None)
    assert "Medium Risk" in badge_none
    assert "#f59e0b" in badge_none

    badge_empty = risk_badge("")
    assert "Medium Risk" in badge_empty
    assert "#f59e0b" in badge_empty


def test_risk_badge_valid_and_case_insensitive() -> None:
    assert "Low Risk" in risk_badge("low")
    assert "#22c55e" in risk_badge("low")

    assert "High Risk" in risk_badge("HIGH")
    assert "#ef4444" in risk_badge("HIGH")

    assert "Medium Risk" in risk_badge("  medium  ")
    assert "#f59e0b" in risk_badge("  medium  ")


def test_risk_badge_unknown_value_fallback() -> None:
    badge = risk_badge("critical")
    assert "#888" in badge
    assert "Critical Risk" in badge


def test_bullet_list_safe_on_none_and_invalid_types() -> None:
    assert bullet_list(None) == ""
    assert bullet_list("") == ""
    assert bullet_list(12345) == ""  # type: ignore[arg-type]

    rendered = bullet_list("First item | Second item")
    assert ">First item</li>" in rendered
    assert ">Second item</li>" in rendered


def test_pr_detail_block_with_null_risk() -> None:
    pr = {
        "number": 101,
        "title": "Fix memory leak",
        "author": "contributor",
        "created_at": "2026-11-28T12:00:00Z",
        "files": ["core.py"],
        "analysis": {
            "risk": None,
            "problem": None,
            "approach": None,
            "what_changed": None,
            "strengths": None,
            "weaknesses": None,
            "outcome_if_merged": None,
            "open_questions": None,
        },
    }
    html = pr_detail_block(pr)
    assert "PR #101" in html
    assert "Medium Risk" in html


def test_pr_detail_block_with_none_analysis() -> None:
    pr = {
        "number": 102,
        "title": "Update README",
        "author": "contributor",
        "created_at": "2026-11-28T12:00:00Z",
        "files": ["README.md"],
        "analysis": None,
    }
    html = pr_detail_block(pr)
    assert "PR #102" in html
    assert "Medium Risk" in html


def test_build_isolated_html_regression_issue_73() -> None:
    pr = {
        "number": 1,
        "title": "Handle a timeout",
        "author": "fixture-author",
        "created_at": "2026-11-28T00:00:00Z",
        "files": [],
        "coderabbit": None,
    }

    with patch.object(
        ollama, "_call", return_value={"risk": None, "summary": "Needs review"}
    ):
        pr["analysis"] = ollama.analyse_single_pr(pr)

    html = build_isolated_html([pr])
    assert "PR #1" in html
    assert "Medium Risk" in html


def test_build_conflict_html_with_null_risk() -> None:
    pr1 = {
        "number": 10,
        "title": "Approach A",
        "author": "alice",
        "created_at": "2026-11-28T00:00:00Z",
        "files": ["service.py"],
        "analysis": {"risk": None, "summary": "Approach A summary"},
    }
    pr2 = {
        "number": 11,
        "title": "Approach B",
        "author": "bob",
        "created_at": "2026-11-28T01:00:00Z",
        "files": ["service.py"],
        "analysis": {"risk": None, "summary": "Approach B summary"},
    }

    group_duplicate = {
        "category": "core",
        "problem": "Duplicate work",
        "prs": [pr1, pr2],
        "analysis": {"pr_analyses": [pr1["analysis"], pr2["analysis"]]},
        "group_type": "duplicate",
    }
    html_dup = build_conflict_html([group_duplicate])
    assert "PR #10" in html_dup
    assert "PR #11" in html_dup
    assert "Risk: medium" in html_dup

    group_conflict = {
        "category": "core",
        "problem": "Architectural conflict",
        "prs": [pr1, pr2],
        "analysis": {
            "pr_analyses": [pr1["analysis"], pr2["analysis"]],
            "if_merge_sequence": "Merge 10 then 11",
            "recommendation": "Prefer 10",
        },
        "group_type": "conflict",
    }
    html_conf = build_conflict_html([group_conflict])
    assert "PR #10" in html_conf
    assert "PR #11" in html_conf
    assert "Risk: medium" in html_conf


def test_analyse_single_pr_schema_validation() -> None:
    pr = {
        "number": 42,
        "title": "Feature branch",
        "author": "dev",
        "files": ["app.py"],
    }

    # Model returns None
    with patch.object(ollama, "_call", return_value=None):
        res = ollama.analyse_single_pr(pr)
        assert res["risk"] == "medium"
        assert res["approach"] == "Could not analyse."

    # Model returns non-dict
    with patch.object(ollama, "_call", return_value="invalid string"):
        res = ollama.analyse_single_pr(pr)
        assert res["risk"] == "medium"

    # Model returns dict with null values and unexpected risk
    with patch.object(
        ollama,
        "_call",
        return_value={
            "approach": None,
            "what_changed": None,
            "strengths": "Good structure",
            "weaknesses": None,
            "outcome_if_merged": None,
            "open_questions": None,
            "risk": "extreme_danger",
            "summary": None,
        },
    ):
        res = ollama.analyse_single_pr(pr)
        assert res["risk"] == "medium"
        assert res["strengths"] == "Good structure"
        assert res["approach"] == "Could not analyse."
        assert res["summary"] == "Feature branch"


def test_analyse_group_pr_analyses_validation() -> None:
    meta = {"problem": "Duplicate bug fixes"}
    prs = [{"number": 1, "author": "dev1", "files": ["main.py"]}]

    with patch.object(
        ollama,
        "_call",
        return_value={
            "shared_problem": "Fix same bug",
            "pr_analyses": [
                {"pr_number": 1, "risk": None, "approach": "Patch condition"}
            ],
        },
    ):
        res = ollama.analyse_group(meta, prs)
        assert res["pr_analyses"][0]["risk"] == "medium"
