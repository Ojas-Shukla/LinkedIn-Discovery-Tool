import os
import unittest
from unittest.mock import AsyncMock, patch

from pydantic import ValidationError

from app.models import DEFAULT_RANKING_CRITERIA, DiscoveryRequest
from app.services.apify import _commenter_candidates
from app.services.ranking import (
    _ranking_messages,
    heuristic_rank,
    rank_contexts,
)


class RankingTests(unittest.TestCase):
    def test_user_criteria_control_fallback_ranking(self) -> None:
        context = "Former principal and education consultant"
        broad_score, _ = heuristic_rank(
            context, "financial technology product sales"
        )
        relevant_score, explanation = heuristic_rank(
            context, "principal education consultant"
        )

        self.assertGreater(relevant_score, broad_score)
        self.assertIn("principal", explanation)
        self.assertIn("consultant", explanation)

    def test_empty_context_is_not_presented_as_evidence(self) -> None:
        score, explanation = heuristic_rank("", "principal")

        self.assertEqual(score, 0)
        self.assertIn("No role or professional context", explanation)

    def test_llm_prompt_contains_user_criteria(self) -> None:
        messages = _ranking_messages(["Current professional role"], "My custom criteria")

        self.assertIn("My custom criteria", messages[1]["content"])
        self.assertNotIn("school-network outreach", messages[0]["content"])

    def test_commenter_deduplication_preserves_each_source_post(self) -> None:
        candidates = _commenter_candidates(
            [
                {
                    "_sourcePostUrl": "https://www.linkedin.com/feed/update/urn:li:activity:1/",
                    "actor": {
                        "name": "A. Person",
                        "linkedinUrl": "https://www.linkedin.com/in/a-person/",
                        "position": "Former principal",
                    },
                },
                {
                    "_sourcePostUrl": "https://www.linkedin.com/feed/update/urn:li:activity:2/",
                    "actor": {
                        "name": "A. Person",
                        "linkedinUrl": "https://www.linkedin.com/in/a-person/",
                        "position": "Former principal",
                    },
                },
            ]
        )

        self.assertEqual(len(candidates), 1)
        self.assertEqual(len(candidates[0]["post_urls"]), 2)

    def test_request_rejects_non_linkedin_and_duplicate_post_urls(self) -> None:
        with self.assertRaises(ValidationError):
            DiscoveryRequest(
                phrase="K12 B2B Sales",
                ranking_criteria="Education consulting background",
                posts=[{"url": "https://example.com/post"}],
            )
        with self.assertRaises(ValidationError):
            DiscoveryRequest(
                phrase="K12 B2B Sales",
                ranking_criteria="Education consulting background",
                posts=[
                    {"url": "https://www.linkedin.com/feed/update/urn:li:activity:1/"},
                    {"url": "https://www.linkedin.com/feed/update/urn:li:activity:1/"},
                ],
            )

    def test_request_requires_nonblank_ranking_criteria(self) -> None:
        with self.assertRaises(ValidationError):
            DiscoveryRequest(
                phrase="K12 B2B Sales",
                ranking_criteria="   ",
                posts=[{"url": "https://www.linkedin.com/feed/update/urn:li:activity:1/"}],
            )

    def test_request_defaults_to_editable_school_workflow_criteria(self) -> None:
        request = DiscoveryRequest(
            phrase="K12 B2B Sales",
            posts=[{"url": "https://www.linkedin.com/feed/update/urn:li:activity:1/"}],
        )

        self.assertEqual(request.ranking_criteria, DEFAULT_RANKING_CRITERIA)


class LlmFallbackTests(unittest.IsolatedAsyncioTestCase):
    async def test_gemini_is_used_when_groq_fails(self) -> None:
        rankings = [(82, "Education consulting experience.")]
        with (
            patch.dict(
                os.environ,
                {"GROQ_API_KEY": "groq-test", "GEMINI_API_KEY": "gemini-test"},
                clear=True,
            ),
            patch(
                "app.services.ranking._rank_with_groq",
                new=AsyncMock(side_effect=RuntimeError("Groq unavailable")),
            ),
            patch(
                "app.services.ranking._rank_with_gemini",
                new=AsyncMock(return_value=rankings),
            ) as gemini,
        ):
            result, method = await rank_contexts(
                ["Education consultant"], "Professional advising background"
            )

        self.assertEqual(result, rankings)
        self.assertEqual(method, "Gemini fallback after Groq failure")
        gemini.assert_awaited_once()

    async def test_provider_failure_is_not_hidden_by_heuristic(self) -> None:
        with (
            patch.dict(os.environ, {"GROQ_API_KEY": "groq-test"}, clear=True),
            patch(
                "app.services.ranking._rank_with_groq",
                new=AsyncMock(side_effect=RuntimeError("provider unavailable")),
            ),
        ):
            with self.assertRaisesRegex(RuntimeError, "Groq ranking failed"):
                await rank_contexts(
                    ["School principal"], "Experience as a school leader"
                )

    async def test_heuristic_is_used_only_when_no_llm_keys_are_configured(self) -> None:
        with patch.dict(os.environ, {}, clear=True):
            result, method = await rank_contexts(
                ["School principal"], "school principal"
            )

        self.assertEqual(len(result), 1)
        self.assertIn("Contextual heuristic", method)


if __name__ == "__main__":
    unittest.main()
