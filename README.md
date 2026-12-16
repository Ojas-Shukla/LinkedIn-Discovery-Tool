# LinkedIn School Influencer Discovery

A modular FastAPI MVP for finding commenters on LinkedIn posts and ranking their public professional context for school-network outreach.

## What this MVP does

1. Accepts a search phrase and up to five LinkedIn post URLs.
2. Uses `harvestapi/linkedin-post-comments` once per supplied post to collect commenter names, profile links, and available position details, preserving exact post traceability.
3. Deduplicates commenters and preserves links from each commenter back to the supplied posts.
4. Ranks commenter context against ranking criteria entered by the user, using Groq as the primary LLM, Gemini as a fallback, or an explicitly labelled local text-overlap fallback when neither is configured.
5. Optionally runs `harvestapi/linkedin-profile-search` for phrase-matched profiles. These are supplemental search results, not commenters from the supplied posts.
6. Exports commenter rows to CSV or all results (including post metadata) to JSON.

## Important discovery limitation

The two specified actors do **not** discover LinkedIn posts by phrase. The profile-search actor searches people, and the post-comments actor accepts known post URLs. Therefore this app does not invent or claim to discover five recent posts: supply up to five post URLs found through an authorized source. Post author, date, and snippet are optional user-entered metadata. A production post-discovery stage requires an authorized provider/API or manually supplied URLs.

Use only data and access methods you are authorized to use. Do not bypass authentication, access controls, CAPTCHA, or rate limits. Actor availability and access do not themselves establish authorization for a particular use. Apify actor usage may incur charges; review each actor's current pricing and your account limits before running. The comments actor is invoked once per supplied URL to maintain unambiguous post-to-commenter mapping.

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
export GEMINI_MODEL="gemini-2.5-flash"
uvicorn app.main:app --reload
```

Open http://127.0.0.1:8000. API docs are available at http://127.0.0.1:8000/docs. Enter the phrase and one or more authorized post URLs; author, date, and snippet are optional. The profile search actor is optional because it is a separate paid run. The server does not persist results.

## API

`POST /api/discover`

```json
{
  "phrase": "K12 B2B Sales",
  "posts": [
    {
      "url": "https://www.linkedin.com/feed/update/urn:li:activity:1234567890/",
      "author": "Optional author",
      "date": "Optional date",
      "snippet": "Optional user-supplied snippet"
    }
  ],
  "max_comments_per_post": 100,
  "search_profiles": false
}
```

`ranking_criteria` is optional and defaults to the assignment's school-ecosystem target groups. The UI pre-fills this same editable value; change it to fit a different search phrase or outreach goal.

`search_profiles: true` runs the profile-search actor once (up to 25 short profiles) and returns those separately as supplemental profiles. It does not claim those people commented on a supplied post.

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
