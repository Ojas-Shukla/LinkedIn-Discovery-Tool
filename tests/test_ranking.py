import asyncio
import os
import unittest
from unittest.mock import AsyncMock, patch

import httpx
from pydantic import ValidationError

from app.models import DEFAULT_RANKING_CRITERIA, DiscoveryRequest
from app.services.apify import (
    COMMENTS_ACTOR,
    POST_SEARCH_ACTOR,
    _commenter_candidates,
    _post_results,
    run_discovery,
)
from app.services.ranking import (
    _ranking_messages,
    _raise_provider_error,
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

    def test_provider_http_error_includes_api_error_detail(self) -> None:
        response = httpx.Response(
            404,
            json={"error": {"message": "Model ID is unavailable."}},
            request=httpx.Request("POST", "https://provider.example/generate"),
        )

        with self.assertRaisesRegex(RuntimeError, "Model ID is unavailable"):
            _raise_provider_error("Gemini", response)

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

    def test_request_requires_nonblank_ranking_criteria(self) -> None:
        with self.assertRaises(ValidationError):
            DiscoveryRequest(
                phrase="K12 B2B Sales",
                ranking_criteria="   ",
                actor_usage_confirmed=True,
            )

    def test_request_defaults_to_editable_school_workflow_criteria(self) -> None:
        request = DiscoveryRequest(
            phrase="K12 B2B Sales",
            actor_usage_confirmed=True,
        )

        self.assertEqual(request.ranking_criteria, DEFAULT_RANKING_CRITERIA)

    def test_request_requires_actor_usage_confirmation(self) -> None:
        with self.assertRaises(ValidationError):
            DiscoveryRequest(phrase="K12 B2B Sales")

    def test_post_search_results_are_deduplicated_and_validated(self) -> None:
        results = _post_results(
            [
                {
                    "linkedinUrl": "https://www.linkedin.com/posts/example-post-1",
                    "content": "Relevant post content",
                    "author": {"name": "Post Author"},
                    "postedAt": {"date": "2026-12-01"},
                },
                {
                    "linkedinUrl": "https://www.linkedin.com/posts/example-post-1",
                    "content": "Duplicate post",
                },
                {"linkedinUrl": "https://example.com/not-linkedin"},
            ]
        )

        self.assertEqual(len(results), 1)
        self.assertEqual(results[0].author, "Post Author")
        self.assertEqual(results[0].date, "2026-12-01")
        self.assertEqual(results[0].snippet, "Relevant post content")

    def test_phrase_discovery_feeds_found_urls_to_comment_extraction(self) -> None:
        discovered_url = "https://www.linkedin.com/posts/example-post-1"

        async def fake_actor(actor_id: str, actor_input: dict) -> list[dict]:
            if actor_id == POST_SEARCH_ACTOR:
                return [
                    {
                        "linkedinUrl": discovered_url,
                        "content": "Post about school services",
                        "author": {"name": "Post Author"},
                        "postedAt": {"date": "2026-12-01"},
                    }
                ]
            if actor_id == COMMENTS_ACTOR:
                return [
                    {
                        "actor": {
                            "name": "Commenter",
                            "linkedinUrl": "https://www.linkedin.com/in/commenter/",
                            "position": "School consultant",
                        }
                    }
                ]
            raise AssertionError(f"Unexpected actor: {actor_id}")

        with (
            patch("app.services.apify._run_actor", new=AsyncMock(side_effect=fake_actor)) as actor,
            patch(
                "app.services.apify.rank_contexts",
                new=AsyncMock(return_value=([(75, "Relevant role.")], "Groq classification")),
            ),
        ):
            result = asyncio.run(
                run_discovery(
                    DiscoveryRequest(
                        phrase="K12 B2B Sales",
                        actor_usage_confirmed=True,
                    )
                )
            )

        self.assertEqual(result.posts[0].url, discovered_url)
        self.assertEqual(result.posts[0].author, "Post Author")
        self.assertEqual(result.commenters[0].post_urls, [discovered_url])
        self.assertEqual(actor.await_args_list[0].args[0], POST_SEARCH_ACTOR)
        self.assertEqual(
            actor.await_args_list[0].args[1]["searchQueries"], ["K12 B2B Sales"]
        )
        self.assertEqual(actor.await_args_list[1].args[0], COMMENTS_ACTOR)
        self.assertEqual(
            actor.await_args_list[1].args[1]["posts"], [discovered_url]
        )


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
