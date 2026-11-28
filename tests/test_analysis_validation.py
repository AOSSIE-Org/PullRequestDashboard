"""Analysis validation regressions; run with unittest, without external services."""

from copy import deepcopy
import unittest
from unittest.mock import patch

import ollama
from render import build_conflict_html, build_isolated_html


class AnalysisValidationTests(unittest.TestCase):
    def setUp(self) -> None:
        self.pr = {
            "number": 1,
            "title": "Handle a timeout",
            "author": "fixture-author",
            "created_at": "2026-11-28T00:00:00Z",
            "files": [],
            "coderabbit": None,
        }
        self.analysis = {
            "approach": "Retry transient timeouts.",
            "what_changed": "Add a timeout|Bound retries",
            "strengths": "Bounds the wait.",
            "weaknesses": "May need tuning.",
            "outcome_if_merged": "Requests finish promptly.",
            "open_questions": "Should the delay be configurable?",
            "risk": "low",
            "summary": "Bound request retries.",
        }
        self.meta = {"problem": "Handle request timeouts"}
        self.group_analysis = {
            "shared_problem": "Requests can stall.",
            "shared_goal": "Bound request latency.",
            "pr_analyses": [{**self.analysis, "pr_number": 1}],
            "why_they_conflict": "They change the same retry behavior.",
            "if_merge_sequence": "Choose one retry strategy.",
            "recommendation": "Review the retry bounds.",
            "preferred_pr": "1",
        }

    def analyse_single(self, response: object) -> dict:
        with patch.object(ollama, "_call", return_value=response):
            return ollama.analyse_single_pr(self.pr)

    def analyse_group(self, response: object) -> dict | None:
        with patch.object(ollama, "_call", return_value=response):
            return ollama.analyse_group(self.meta, [self.pr])

    def test_null_risk_still_renders_other_isolated_prs(self) -> None:
        broken = {**self.pr, "analysis": self.analyse_single({"risk": None})}
        valid = {
            **self.pr,
            "number": 2,
            "analysis": self.analyse_single(self.analysis),
        }
        html = build_isolated_html([broken, valid])
        self.assertIn("Could not analyse.", html)
        self.assertIn("Retry transient timeouts.", html)

    def test_valid_single_analysis_is_preserved(self) -> None:
        self.assertEqual(self.analyse_single(self.analysis), self.analysis)

    def test_non_object_single_responses_use_fallback(self) -> None:
        for response in (None, False, 1, "analysis", [], [self.analysis]):
            with self.subTest(response=response):
                result = self.analyse_single(response)
                self.assertEqual(result["approach"], "Could not analyse.")
                build_isolated_html([{**self.pr, "analysis": result}])

    def test_invalid_single_field_types_use_fallback(self) -> None:
        for field in self.analysis:
            for invalid in (None, [], {}, 1):
                with self.subTest(field=field, invalid=invalid):
                    response = {**self.analysis, field: invalid}
                    result = self.analyse_single(response)
                    self.assertEqual(result["approach"], "Could not analyse.")
                    build_isolated_html([{**self.pr, "analysis": result}])

    def test_missing_single_fields_use_fallback(self) -> None:
        for field in self.analysis:
            with self.subTest(field=field):
                response = dict(self.analysis)
                del response[field]
                self.assertEqual(
                    self.analyse_single(response)["approach"], "Could not analyse."
                )

    def test_unknown_risk_uses_fallback(self) -> None:
        self.assertEqual(
            self.analyse_single({**self.analysis, "risk": "critical"})["approach"],
            "Could not analyse.",
        )

    def test_supported_risk_values_are_preserved(self) -> None:
        for risk in ("low", "medium", "high"):
            with self.subTest(risk=risk):
                response = {**self.analysis, "risk": risk}
                self.assertEqual(self.analyse_single(response), response)

    def test_valid_group_analysis_is_preserved(self) -> None:
        self.assertEqual(self.analyse_group(self.group_analysis), self.group_analysis)

    def test_valid_group_renders_both_report_styles(self) -> None:
        result = self.analyse_group(self.group_analysis)
        group = {
            "category": "unknown",
            "problem": result["shared_problem"],
            "analysis": result,
            "prs": [{**self.pr, "analysis": result["pr_analyses"][0]}],
        }
        for group_type in ("conflict", "duplicate"):
            with self.subTest(group_type=group_type):
                html = build_conflict_html([{**group, "group_type": group_type}])
                self.assertIn("Retry transient timeouts.", html)
                self.assertIn("Bound request latency.", html)

    def test_optional_group_metadata_can_be_omitted(self) -> None:
        response = {"pr_analyses": self.group_analysis["pr_analyses"]}
        self.assertEqual(self.analyse_group(response), response)

    def test_non_object_group_responses_use_group_fallback(self) -> None:
        for response in (None, False, 1, "analysis", [], [self.group_analysis]):
            with self.subTest(response=response):
                self.assertIsNone(self.analyse_group(response))

    def test_invalid_group_analysis_container_uses_fallback(self) -> None:
        for entries in (None, {}, "analysis", [None], [[]], ["analysis"]):
            with self.subTest(entries=entries):
                response = {**self.group_analysis, "pr_analyses": entries}
                self.assertIsNone(self.analyse_group(response))

    def test_null_risk_in_group_uses_group_fallback(self) -> None:
        response = deepcopy(self.group_analysis)
        response["pr_analyses"][0]["risk"] = None
        self.assertIsNone(self.analyse_group(response))

    def test_invalid_group_text_uses_fallback(self) -> None:
        for field in ("shared_problem", "recommendation", "problem_category"):
            with self.subTest(field=field):
                self.assertIsNone(
                    self.analyse_group({**self.group_analysis, field: None})
                )

    def test_invalid_group_pr_numbers_use_fallback(self) -> None:
        for number in (None, [], True, "1", 99):
            with self.subTest(number=number):
                response = deepcopy(self.group_analysis)
                response["pr_analyses"][0]["pr_number"] = number
                self.assertIsNone(self.analyse_group(response))

    def test_group_fallback_renders_conflict_and_duplicate_reports(self) -> None:
        response = deepcopy(self.group_analysis)
        response["pr_analyses"][0]["risk"] = None
        result = self.analyse_group(response)
        # grouping.py already uses these defaults when analyse_group returns None.
        fallback = self.analyse_single(None)
        group = {
            "category": "unknown",
            "problem": self.meta["problem"],
            "analysis": result or {},
            "prs": [{**self.pr, "analysis": fallback}],
        }
        for group_type in ("conflict", "duplicate"):
            with self.subTest(group_type=group_type):
                html = build_conflict_html([{**group, "group_type": group_type}])
                self.assertIn("Could not analyse.", html)


if __name__ == "__main__":
    unittest.main()
