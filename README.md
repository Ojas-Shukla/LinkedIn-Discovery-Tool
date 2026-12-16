# LinkedIn School Influencer Discovery

A modular FastAPI MVP for finding commenters on LinkedIn posts and ranking their public professional context for school-network outreach.

## What this MVP does

1. Accepts a search phrase and discovers up to five recent LinkedIn posts automatically using `harvestapi/linkedin-post-search`.
2. Uses `harvestapi/linkedin-post-comments` once per discovered post to collect commenter names, profile links, and available position details, preserving exact post traceability.
3. Deduplicates commenters and preserves links from each commenter back to the discovered posts.
4. Ranks commenter context against ranking criteria entered by the user, using Groq as the primary LLM, Gemini as a fallback, or an explicitly labelled local text-overlap fallback when neither is configured.
5. Optionally runs `harvestapi/linkedin-profile-search` for phrase-matched profiles. These are supplemental search results, not commenters on the discovered posts.
6. Exports commenter rows to CSV or all results (including post metadata) to JSON.

## Important discovery limitation

The two originally specified actors do not discover posts by phrase. To support automatic discovery, this MVP also uses HarvestAPI's `harvestapi/linkedin-post-search` actor, which accepts `searchQueries`, supports date sorting and recency filters, and returns post URLs and metadata. The app searches by the entered phrase and uses up to five results; actual result count depends on provider availability and may be fewer.

Use only data and access methods you are authorized to use. Do not bypass authentication, access controls, CAPTCHA, or rate limits. Actor availability, “no cookies” claims, and access through Apify do not themselves establish authorization for a particular use; verify the provider's terms and your applicable obligations. Apify actor usage may incur charges. The UI shows an approximate result-based estimate, links current pricing, and requires confirmation before a run. Comments are fetched once per discovered post to preserve traceability.

## Local setup

Requires Python 3.10+.

```bash
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
```

Set `APIFY_API_TOKEN` in your shell (or load `.env` with your preferred environment manager). The app intentionally does not read `.env` itself.

```bash
export APIFY_API_TOKEN="your-apify-token"
# Optional: Groq primary model; Gemini is used if Groq fails or is not configured.
export GROQ_API_KEY="your-groq-key"
export GROQ_MODEL="llama-3.3-70b-versatile"
export GEMINI_API_KEY="your-gemini-key"
export GEMINI_MODEL="gemini-3.5-flash-lite"
uvicorn app.main:app --reload
```

Open http://127.0.0.1:8000. API docs are available at http://127.0.0.1:8000/docs. Enter the phrase, choose the post recency window, review the usage estimate, and confirm authorized use before starting the automatic search. Phrase-based profile search is optional and is a separate paid run. The server does not persist results.

## API

`POST /api/discover`

```json
{
  "phrase": "K12 B2B Sales",
  "ranking_criteria": "School and education consultants or advisors; ...",
  "posted_limit": "month",
  "max_comments_per_post": 100,
  "search_profiles": false,
  "actor_usage_confirmed": true
}
```

The backend searches for posts based on `phrase`; `posted_limit` can be `week`, `month`, or `3months`. Set `max_comments_per_post` to `0` to request all available comments (the actor documents an upper limit of 100 pages / about 1,000 root comments per post); actual availability depends on the actor. `ranking_criteria` defaults to the assignment's school-ecosystem target groups. `actor_usage_confirmed` must be `true` to acknowledge that current pricing was reviewed and only authorized data/access will be used.

`search_profiles: true` runs the profile-search actor once (up to 25 short profiles) and returns those separately as supplemental profiles. It does not claim those people commented on a discovered post.

## Ranking

The assignment's school-ecosystem target groups are provided as editable default ranking criteria. Users can replace them when their search phrase or outreach goal changes. With `GROQ_API_KEY` set, the app sends the supplied criteria and professional role/organization/location context (not names, profile URLs, or comment text) to the configured Groq chat-completions model. If the Groq key is missing or its request fails, a configured `GEMINI_API_KEY` is used as the fallback. The LLM assesses professional fit against the user's criteria and returns a score plus evidence-based explanation; keyword presence is not the sole ranking method. If neither key is configured, a basic term-overlap fallback compares supplied criteria with available profile context, and is labelled in results. It is not semantic and is less accurate than LLM classification. If a configured provider fails without another configured provider to fall back to, the failure is surfaced instead of silently switching to the local fallback.

The ranking is a prioritization aid, not a verification of a person's background, suitability, or consent to outreach. Data is held in request memory only and is not stored by this MVP. Apply appropriate lawful basis, retention, access, and consent policies before operational use.

## Project structure

```text
app/
  api/routes.py          FastAPI endpoints
  services/apify.py      Apify actor calls and result normalization
  services/ranking.py    LLM / heuristic ranking
  models.py              Validated request and response schemas
  static/                Single-page frontend
tests/                   Focused ranking tests
```

## Tests

```bash
python -m unittest discover -s tests
```
