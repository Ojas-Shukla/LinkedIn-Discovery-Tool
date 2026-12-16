import json
import os
import re
from typing import Any

import httpx


def _raise_provider_error(provider: str, response: httpx.Response) -> None:
    try:
        body = response.json()
        detail = body.get("error", {}).get("message", "")
    except (ValueError, AttributeError):
        detail = ""
    if not detail:
        detail = response.text.strip()
    if not detail:
        detail = response.reason_phrase
    raise RuntimeError(
        f"{provider} API returned HTTP {response.status_code}: {detail[:1000]}"
    )


def _normalized_text(value: str) -> str:
    return re.sub(r"\s+", " ", value.casefold()).strip()


def _tokens(value: str) -> set[str]:
    return set(re.findall(r"[a-z0-9]+", _normalized_text(value)))


def heuristic_rank(context: str, ranking_criteria: str) -> tuple[int, str]:
    context_tokens = _tokens(context)
    criteria_tokens = _tokens(ranking_criteria)
    if not context_tokens:
        return 0, "No role or professional context was provided by the source."
    matched = sorted(context_tokens & criteria_tokens)
    if not criteria_tokens:
        return 0, "No usable terms were found in the supplied ranking criteria."
    score = round(100 * len(matched) / len(criteria_tokens))
    if not matched:
        return 0, "No terms from the supplied criteria appeared in the available context."
    return score, "Context overlaps with supplied criterion terms: " + ", ".join(matched) + "."


def _ranking_messages(
    contexts: list[str], ranking_criteria: str
) -> list[dict[str, str]]:
    candidates = [
        {"id": index, "professional_context": context[:1800]}
        for index, context in enumerate(contexts)
    ]
    return [
        {
            "role": "system",
            "content": (
                "Assess each person's professional relevance to the user-provided "
                "ranking criteria. Use professional context and semantic fit, not "
                "exact keyword presence alone. Do not infer facts not in the supplied "
                "context. Return JSON with an array 'results'; each item has integer "
                "'id', integer 'score' from 0 to 100, and a brief evidence-based "
                "'explanation'."
            ),
        },
        {
            "role": "user",
            "content": json.dumps(
                {
                    "ranking_criteria": ranking_criteria,
                    "candidates": candidates,
                }
            ),
        },
    ]


def _parse_rankings(content: str, contexts: list[str]) -> list[tuple[int, str]]:
    try:
        parsed: dict[str, Any] = json.loads(content)
        raw_results = parsed["results"]
    except (KeyError, TypeError, ValueError) as exc:
        raise RuntimeError("The LLM returned invalid JSON ranking results.") from exc
    if not isinstance(raw_results, list):
        raise RuntimeError("The LLM returned invalid JSON ranking results.")

    indexed: dict[int, tuple[int, str]] = {}
    for item in raw_results:
        if not isinstance(item, dict):
            continue
        try:
            candidate_id = int(item["id"])
            score = max(0, min(100, int(item["score"])))
            explanation = str(item["explanation"]).strip()
        except (KeyError, TypeError, ValueError):
            continue
        if 0 <= candidate_id < len(contexts) and explanation:
            indexed[candidate_id] = (score, explanation)

    if len(indexed) != len(contexts):
        raise RuntimeError("The LLM returned incomplete or invalid ranking results.")
    return [indexed[index] for index in range(len(contexts))]


async def _rank_with_groq(
    contexts: list[str], ranking_criteria: str, api_key: str
) -> list[tuple[int, str]]:
    payload = {
        "model": os.getenv("GROQ_MODEL", "llama-3.3-70b-versatile"),
        "response_format": {"type": "json_object"},
        "temperature": 0,
        "messages": _ranking_messages(contexts, ranking_criteria),
    }
    async with httpx.AsyncClient(timeout=45) as client:
        response = await client.post(
            "https://api.groq.com/openai/v1/chat/completions",
            headers={"Authorization": f"Bearer {api_key}"},
            json=payload,
        )
        if response.is_error:
            _raise_provider_error("Groq", response)
    try:
        content = response.json()["choices"][0]["message"]["content"]
    except (KeyError, IndexError, TypeError) as exc:
        raise RuntimeError("Groq returned an invalid response.") from exc
    return _parse_rankings(content, contexts)


async def _rank_with_gemini(
    contexts: list[str], ranking_criteria: str, api_key: str
) -> list[tuple[int, str]]:
    messages = _ranking_messages(contexts, ranking_criteria)
    payload = {
        "systemInstruction": {"parts": [{"text": messages[0]["content"]}]},
        "contents": [{"role": "user", "parts": [{"text": messages[1]["content"]}]}],
        "generationConfig": {"responseMimeType": "application/json", "temperature": 0},
    }
    model = os.getenv("GEMINI_MODEL", "gemini-3.5-flash-lite")
    async with httpx.AsyncClient(timeout=45) as client:
        response = await client.post(
            f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent",
            headers={"x-goog-api-key": api_key},
            json=payload,
        )
        if response.is_error:
            _raise_provider_error("Gemini", response)
    try:
        content = response.json()["candidates"][0]["content"]["parts"][0]["text"]
    except (KeyError, IndexError, TypeError) as exc:
        raise RuntimeError("Gemini returned an invalid response.") from exc
    return _parse_rankings(content, contexts)


async def rank_contexts(
    contexts: list[str], ranking_criteria: str
) -> tuple[list[tuple[int, str]], str]:
    groq_key = os.getenv("GROQ_API_KEY", "").strip()
    gemini_key = os.getenv("GEMINI_API_KEY", "").strip()

    if not contexts:
        provider = "Groq" if groq_key else "Gemini" if gemini_key else None
        method = f"{provider} classification" if provider else (
            "Contextual heuristic (set GROQ_API_KEY or GEMINI_API_KEY to enable LLM classification)"
        )
        return [], method

    groq_error: Exception | None = None
    if groq_key:
        try:
            return (
                await _rank_with_groq(contexts, ranking_criteria, groq_key),
                "Groq classification",
            )
        except (httpx.HTTPError, RuntimeError, ValueError) as exc:
            groq_error = exc
            if not gemini_key:
                raise RuntimeError(f"Groq ranking failed: {exc}") from exc

    if gemini_key:
        try:
            rankings = await _rank_with_gemini(
                contexts, ranking_criteria, gemini_key
            )
            method = (
                "Gemini fallback after Groq failure"
                if groq_error
                else "Gemini classification"
            )
            return rankings, method
        except (httpx.HTTPError, RuntimeError, ValueError) as exc:
            if groq_error:
                raise RuntimeError(
                    f"Groq ranking failed ({groq_error}); Gemini fallback failed: {exc}"
                ) from exc
            raise RuntimeError(f"Gemini ranking failed: {exc}") from exc

    return [heuristic_rank(context, ranking_criteria) for context in contexts], (
        "Contextual heuristic (set GROQ_API_KEY or GEMINI_API_KEY to enable LLM classification)"
    )
