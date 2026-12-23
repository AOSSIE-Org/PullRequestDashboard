
import unittest
from unittest.mock import patch

import ollama
from render import (
    build_isolated_html,
    bullet_list,
    risk_badge,
)


class TestAnalysisValidation(unittest.TestCase):
    def setUp(self):
        self.pr = {
            "number": 1,
            "title": "Handle a timeout",
            "author": "fixture-author",
            "created_at": "2026-11-28T00:00:00Z",
            "files": [],
            "coderabbit": None,
        }

    @patch(
        "ollama._call",
        return_value={
            "risk": None,
            "summary": "Needs review",
        },
    )
    def test_null_risk_returns_fallback(self, mock_call):
        result = ollama.analyse_single_pr(self.pr)

        self.assertEqual(result["risk"], "medium")
        self.assertIn("Analysis unavailable", result["summary"])

    @patch(
        "ollama._call",
        return_value={
            "approach": "Approach",
            "what_changed": "Changes",
            "strengths": "Good",
            "weaknesses": "None",
            "outcome_if_merged": "Works",
            "open_questions": "",
            "risk": "HIGH",
            "summary": "Valid analysis",
        },
    )
    def test_valid_response_is_preserved(self, mock_call):
        result = ollama.analyse_single_pr(self.pr)

        self.assertEqual(result["risk"], "high")
        self.assertEqual(result["summary"], "Valid analysis")

    def test_risk_badge_handles_null(self):
        self.assertIn("Medium Risk", risk_badge(None))

    def test_bullet_list_handles_null(self):
        self.assertEqual(bullet_list(None), "")

    @patch(
        "ollama._call",
        return_value={
            "risk": None,
            "summary": "Needs review",
        },
    )
    def test_invalid_analysis_still_renders_isolated_report(
        self, mock_call
    ):
        pr = dict(self.pr)
        pr["analysis"] = ollama.analyse_single_pr(pr)

        html = build_isolated_html([pr])

        self.assertIn("Could not analyse.", html)
        self.assertIn("Medium Risk", html)
        self.assertIn("PR #1", html)

    @patch(
        "ollama._call",
        return_value={
            "shared_problem": "Related changes",
            "shared_goal": "Improve reliability",
            "why_they_conflict": "Different approaches",
            "if_merge_sequence": "Review first",
            "recommendation": "Prefer PR 1",
            "preferred_pr": "1",
            "pr_analyses": [
                {
                    "pr_number": 1,
                    "approach": "Approach",
                    "what_changed": "Changes",
                    "strengths": "Good",
                    "weaknesses": "None",
                    "outcome_if_merged": "Works",
                    "open_questions": "",
                    "risk": "HIGH",
                    "summary": "Valid analysis",
                }
            ],
        },
    )
    def test_group_analysis_normalizes_valid_risk(self, mock_call):
        result = ollama.analyse_group(
            {"problem": "Related changes"}, [self.pr]
        )

        self.assertEqual(result["pr_analyses"][0]["risk"], "high")

    @patch(
        "ollama._call",
        return_value={
            "shared_problem": "Related changes",
            "shared_goal": "Improve reliability",
            "why_they_conflict": "Different approaches",
            "if_merge_sequence": "Review first",
            "recommendation": "Prefer PR 1",
            "preferred_pr": "1",
            "pr_analyses": [
                {
                    "pr_number": 1,
                    "approach": "Approach",
                    "what_changed": "Changes",
                    "strengths": "Good",
                    "weaknesses": "None",
                    "outcome_if_merged": "Works",
                    "open_questions": "",
                    "risk": None,
                    "summary": "Invalid analysis",
                }
            ],
        },
    )
    def test_group_analysis_rejects_null_risk(self, mock_call):
        result = ollama.analyse_group(
            {"problem": "Related changes"}, [self.pr]
        )

        self.assertIsNone(result)

    @patch("ollama._call", return_value=None)
    def test_group_analysis_rejects_missing_response(self, mock_call):
        result = ollama.analyse_group(
            {"problem": "Related changes"}, [self.pr]
        )

        self.assertIsNone(result)


if __name__ == "__main__":
    unittest.main()
