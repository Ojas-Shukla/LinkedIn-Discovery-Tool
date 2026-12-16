import json
import os
import re
from typing import Any

import httpx

SCHOOL_CONTEXT = (
    "school education, K-12 schools, school networks, school leadership, school "
    "operations, education consulting, education technology, and selling services "
    "to schools"
)

_SIGNALS: dict[str, tuple[str, ...]] = {
    "school leadership": (
        "principal",
        "headteacher",
        "head of school",
        "school director",
        "school owner",
        "trustee",
        "school leader",
        "school leadership",
    ),
    "education expertise": (
        "education consultant",
        "education advisor",
        "education adviser",
        "educator",
        "teacher",
        "curriculum",
        "k-12",
        "k12",
        "school",
        "schools",
    ),
    "school-network relationships": (
        "school network",
        "multiple schools",
        "school groups",
        "school group",
        "education entrepreneur",
        "edtech",
        "education technology",
    ),
}


def _normalized_text(value: str) -> str:
    return re.sub(r"\s+", " ", value.casefold()).strip()


def heuristic_rank(context: str) -> tuple[int, str]:
    text = _normalized_text(context)
    matched = [
        label
        for label, terms in _SIGNALS.items()
        if any(_normalized_text(term) in text for term in terms)
    ]
    if not text.strip():
        return 0, "No role or professional context was provided by the source."
    score = min(25 + 25 * len(matched), 95)
    if not matched:
        return 20, "Limited profile context is available; relevance is uncertain."
    return score, "Professional context indicates " + ", ".join(matched) + "."


def _ranking_messages(contexts: list[str]) -> list[dict[str, str]]:
    candidates = [
        {"id": index, "professional_context": context[:1800]}
        for index, context in enumerate(contexts)
    ]
    return [
        {
            "role": "system",
            "content": (
                "Assess professional fit for school-network outreach. Score each "
                "person 0-100 using their professional context, not names or "
                "keyword presence alone. Relevant contexts include school/education "
                "consultants, current or former principals, school directors, "
                "owners, trustees, education entrepreneurs, school-network "
                "professionals, and people serving multiple schools. Do not infer "
                "facts not in the supplied context. Return JSON with an array "
                "'results'; each item has integer 'id', integer 'score', and a "
                "brief evidence-based 'explanation'."
            ),
        },
        {
            "role": "user",
            "content": json.dumps(
                {"target_context": SCHOOL_CONTEXT, "candidates": candidates}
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
    contexts: list[str], api_key: str
) -> list[tuple[int, str]]:
    payload = {
        "model": os.getenv("GROQ_MODEL", "llama-3.3-70b-versatile"),
        "response_format": {"type": "json_object"},
        "temperature": 0,
        "messages": _ranking_messages(contexts),
    }
    async with httpx.AsyncClient(timeout=45) as client:
        response = await client.post(
            "https://api.groq.com/openai/v1/chat/completions",
            headers={"Authorization": f"Bearer {api_key}"},
            json=payload,
        )
        response.raise_for_status()
    try:
        content = response.json()["choices"][0]["message"]["content"]
    except (KeyError, IndexError, TypeError) as exc:
        raise RuntimeError("Groq returned an invalid response.") from exc
    return _parse_rankings(content, contexts)


async def _rank_with_gemini(
    contexts: list[str], api_key: str
) -> list[tuple[int, str]]:
    messages = _ranking_messages(contexts)
    payload = {
        "systemInstruction": {"parts": [{"text": messages[0]["content"]}]},
        "contents": [{"role": "user", "parts": [{"text": messages[1]["content"]}]}],
        "generationConfig": {"responseMimeType": "application/json", "temperature": 0},
    }
    model = os.getenv("GEMINI_MODEL", "gemini-2.5-flash")
    async with httpx.AsyncClient(timeout=45) as client:
        response = await client.post(
            f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent",
            headers={"x-goog-api-key": api_key},
            json=payload,
        )
        response.raise_for_status()
    try:
        content = response.json()["candidates"][0]["content"]["parts"][0]["text"]
    except (KeyError, IndexError, TypeError) as exc:
        raise RuntimeError("Gemini returned an invalid response.") from exc
    return _parse_rankings(content, contexts)


async def rank_contexts(contexts: list[str]) -> tuple[list[tuple[int, str]], str]:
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
            return await _rank_with_groq(contexts, groq_key), "Groq classification"
        except (httpx.HTTPError, RuntimeError, ValueError) as exc:
            groq_error = exc
            if not gemini_key:
                raise RuntimeError(f"Groq ranking failed: {exc}") from exc

    if gemini_key:
        try:
            rankings = await _rank_with_gemini(contexts, gemini_key)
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

    return [heuristic_rank(context) for context in contexts], (
        "Contextual heuristic (set GROQ_API_KEY or GEMINI_API_KEY to enable LLM classification)"
    )
