import asyncio
import os
import re
from typing import Any
from urllib.parse import urlparse

import httpx

from app.models import (
    CommenterResult,
    DiscoveryRequest,
    DiscoveryResponse,
    PostResult,
    ProfileResult,
)
from app.services.ranking import rank_contexts

APIFY_API = "https://api.apify.com/v2"
POST_SEARCH_ACTOR = "harvestapi~linkedin-post-search"
COMMENTS_ACTOR = "harvestapi~linkedin-post-comments"
PROFILE_SEARCH_ACTOR = "harvestapi~linkedin-profile-search"


class ApifyError(RuntimeError):
    def __init__(self, message: str, status_code: int = 502) -> None:
        super().__init__(message)
        self.status_code = status_code


def _clean(value: Any) -> str:
    return value.strip() if isinstance(value, str) else ""


def _actor_data(item: dict[str, Any]) -> dict[str, Any]:
    actor = item.get("actor")
    return actor if isinstance(actor, dict) else {}


def _is_linkedin_url(value: str) -> bool:
    parsed = urlparse(value)
    return (
        parsed.scheme == "https"
        and parsed.hostname in {"linkedin.com", "www.linkedin.com"}
    )


def _profile_url(item: dict[str, Any]) -> str:
    actor = _actor_data(item)
    value = _clean(actor.get("linkedinUrl") or item.get("linkedinUrl") or item.get("url"))
    if not _is_linkedin_url(value):
        return ""
    return value


def _post_results(items: list[dict[str, Any]]) -> list[PostResult]:
    posts: list[PostResult] = []
    seen_urls: set[str] = set()
    for item in items:
        url = _clean(item.get("linkedinUrl") or item.get("url"))
        if not _is_linkedin_url(url) or url in seen_urls:
            continue
        seen_urls.add(url)
        author = item.get("author")
        author_name = (
            _clean(author.get("name"))
            if isinstance(author, dict)
            else _clean(author)
        )
        posted_at = item.get("postedAt")
        date = (
            _clean(posted_at.get("date") or posted_at.get("postedAgoText"))
            if isinstance(posted_at, dict)
            else _clean(posted_at)
        )
        posts.append(
            PostResult(
                url=url,
                author=author_name,
                date=date,
                snippet=_clean(item.get("content"))[:500],
            )
        )
    return posts


def _profile_identity(url: str, name: str) -> str:
    if url:
        parsed = urlparse(url)
        path = re.sub(r"/+$", "", parsed.path).casefold()
        if path:
            return path
    return re.sub(r"\W+", "", name.casefold())


def _current_position(item: dict[str, Any]) -> tuple[str, str]:
    position = item.get("position")
    if not position:
        actor = _actor_data(item)
        position = actor.get("position")
    if isinstance(position, str):
        return position, ""
    if isinstance(position, dict):
        return (
            _clean(position.get("title") or position.get("position")),
            _clean(position.get("companyName") or position.get("company")),
        )
    current = item.get("currentPosition")
    if isinstance(current, list) and current:
        entry = current[0]
        if isinstance(entry, dict):
            return (
                _clean(entry.get("position") or entry.get("title")),
                _clean(entry.get("companyName")),
            )
    return "", ""


async def _run_actor(actor_id: str, actor_input: dict[str, Any]) -> list[dict[str, Any]]:
    token = os.getenv("APIFY_API_TOKEN", "").strip()
    if not token:
        raise ApifyError(
            "APIFY_API_TOKEN is not configured. Add it to the environment before running extraction.",
            503,
        )

    headers = {"Authorization": f"Bearer {token}"}
    async with httpx.AsyncClient(timeout=75) as client:
        try:
            response = await client.post(
                f"{APIFY_API}/acts/{actor_id}/runs",
                params={"waitForFinish": 60},
                headers=headers,
                json=actor_input,
            )
            response.raise_for_status()
            run = response.json()["data"]
            status = run["status"]

            while status in {"READY", "RUNNING"}:
                await asyncio.sleep(2)
                response = await client.get(
                    f"{APIFY_API}/actor-runs/{run['id']}",
                    params={"waitForFinish": 60},
                    headers=headers,
                )
                response.raise_for_status()
                run = response.json()["data"]
                status = run["status"]

            if status != "SUCCEEDED":
                raise ApifyError(f"Apify actor {actor_id} finished with status {status}.")

            dataset_id = run.get("defaultDatasetId")
            if not dataset_id:
                return []
            response = await client.get(
                f"{APIFY_API}/datasets/{dataset_id}/items",
                params={"format": "json", "clean": "true"},
                headers=headers,
            )
            response.raise_for_status()
            items = response.json()
            if not isinstance(items, list):
                raise ApifyError(f"Apify actor {actor_id} returned an invalid dataset.")
            return [item for item in items if isinstance(item, dict)]
        except ApifyError:
            raise
        except httpx.HTTPStatusError as exc:
            message = exc.response.text[:500] or exc.response.reason_phrase
            raise ApifyError(f"Apify request failed: {message}") from exc
        except (httpx.HTTPError, KeyError, TypeError, ValueError) as exc:
            raise ApifyError(f"Could not retrieve Apify results: {exc}") from exc


def _commenter_candidates(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    candidates: dict[str, dict[str, Any]] = {}
    for item in items:
        actor = _actor_data(item)
        name = _clean(actor.get("name") or item.get("name"))
        url = _profile_url(item)
        if not name or not url:
            continue
        key = _profile_identity(url, name)
        position, organisation = _current_position(item)
        candidate = candidates.setdefault(
            key,
            {
                "name": name,
                "profile_url": url,
                "role": position,
                "organisation": organisation,
                "location": _clean(actor.get("location") or item.get("location")),
                "post_urls": [],
                "contexts": [],
            },
        )
        if not candidate["role"] and position:
            candidate["role"] = position
        if not candidate["organisation"] and organisation:
            candidate["organisation"] = organisation
        if not candidate["location"]:
            candidate["location"] = _clean(actor.get("location") or item.get("location"))
        post_url = _clean(item.get("_sourcePostUrl") or item.get("postUrl") or item.get("postURL"))
        if post_url and post_url not in candidate["post_urls"]:
            candidate["post_urls"].append(post_url)
        context = " ".join(
            filter(
                None,
                [
                    candidate["role"],
                    candidate["organisation"],
                    candidate["location"],
                    _clean(item.get("headline")),
                    _clean(item.get("summary")),
                ],
            )
        )
        candidate["contexts"].append(context)

    for candidate in candidates.values():
        candidate["context"] = " ".join(dict.fromkeys(candidate.pop("contexts")))
    return list(candidates.values())


def _profile_candidates(items: list[dict[str, Any]]) -> list[dict[str, str]]:
    profiles: dict[str, dict[str, str]] = {}
    for item in items:
        name = _clean(item.get("name") or item.get("fullName"))
        url = _profile_url(item)
        if not name or not url:
            continue
        role, organisation = _current_position(item)
        identity = _profile_identity(url, name)
        profiles.setdefault(
            identity,
            {
                "name": name,
                "profile_url": url,
                "role": role or _clean(item.get("headline")),
                "organisation": organisation,
                "location": _clean(item.get("location")),
            },
        )
    return list(profiles.values())


async def run_discovery(request: DiscoveryRequest) -> DiscoveryResponse:
    post_items = await _run_actor(
        POST_SEARCH_ACTOR,
        {
            "searchQueries": [request.phrase],
            "maxPosts": 5,
            "postedLimit": request.posted_limit,
            "sortBy": "date",
            "scrapeComments": False,
            "scrapeReactions": False,
        },
    )
    posts = _post_results(post_items)[:5]
    if not posts:
        raise ApifyError(
            "The post-search actor returned no LinkedIn posts for this phrase and date range. Try a broader phrase or recency window.",
            404,
        )
    posts_by_url = {post.url: post for post in posts}
    urls = list(posts_by_url)

    actor_input: dict[str, Any] = {
        "maxItems": request.max_comments_per_post,
        "scrapeReplies": False,
    }
    comment_tasks = [
        _run_actor(COMMENTS_ACTOR, {**actor_input, "posts": [url]})
        for url in urls
    ]

    if request.search_profiles:
        profile_task = _run_actor(
            PROFILE_SEARCH_ACTOR,
            {
                "searchQuery": request.phrase,
                "profileScraperMode": "Short",
                "takePages": 1,
                "maxItems": 25,
            },
        )
        per_post_items, profile_items = await asyncio.gather(
            asyncio.gather(*comment_tasks), profile_task
        )
    else:
        per_post_items = await asyncio.gather(*comment_tasks)
        profile_items = []

    comment_items = [
        {**item, "_sourcePostUrl": urls[index]}
        for index, items in enumerate(per_post_items)
        for item in items
    ]
    candidates = _commenter_candidates(comment_items)
    contexts = [candidate["context"] for candidate in candidates]
    rankings, ranking_method = await rank_contexts(
        contexts, request.ranking_criteria
    )

    commenters = [
        CommenterResult(
            name=candidate["name"],
            profile_url=candidate["profile_url"],
            role=candidate["role"],
            organisation=candidate["organisation"],
            location=candidate["location"],
            post_urls=candidate["post_urls"],
            relevance_score=score,
            explanation=explanation,
        )
        for candidate, (score, explanation) in zip(candidates, rankings)
    ]
    commenters.sort(key=lambda result: result.relevance_score, reverse=True)

    supplemental_profiles: list[ProfileResult] = []
    if profile_items:
        profiles = _profile_candidates(profile_items)
        profile_contexts = [
            " ".join(
                filter(
                    None,
                    [
                        profile["role"],
                        profile["organisation"],
                        profile["location"],
                    ],
                )
            )
            for profile in profiles
        ]
        profile_rankings, _ = await rank_contexts(
            profile_contexts, request.ranking_criteria
        )
        supplemental_profiles = [
            ProfileResult(
                **profile,
                relevance_score=score,
                explanation=explanation,
            )
            for profile, (score, explanation) in zip(profiles, profile_rankings)
        ]
        supplemental_profiles.sort(
            key=lambda result: result.relevance_score, reverse=True
        )

    for post in posts_by_url.values():
        post.commenter_count = sum(post.url in person.post_urls for person in commenters)

    notice = (
        f"Posts were searched automatically using the supplied phrase; "
        f"{len(posts)} post(s) were returned within the selected recency window. "
        "Post and commenter data come from HarvestAPI Apify actors. Use only data "
        "and access methods you are authorized to use."
    )
    return DiscoveryResponse(
        phrase=request.phrase,
        ranking_method=ranking_method,
        posts=list(posts_by_url.values()),
        commenters=commenters,
        supplemental_profiles=supplemental_profiles,
        notice=notice,
    )
