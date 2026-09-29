# Threads Research Collector

Research-only collector for public Threads posts. It uses Meta's official Threads Graph API with the minimum read permissions already approved for this app:

- `threads_basic`
- `threads_keyword_search`

The collector does not publish, reply, trade, call an LLM, or access the trading Runtime.

## What it does

The default run searches the last 14 days for the configured quant-research terms with `search_type=RECENT` and `search_mode=KEYWORD`. Each term is paginated (default: two pages of 25). Before anything can become an LLM candidate, the program:

1. normalizes whitespace and removes empty/very short text;
2. checks timestamp, required identity/link fields, and the local keyword/alias match;
3. removes obvious ads and low-value sales language;
4. deduplicates by post id; and
5. bounds the candidate file (default: 40 newest posts).

Only these seven fields are retained: `id`, `username`, `text`, `timestamp`, `permalink`, and `has_replies` (plus the SQLite primary-key representation of `id`). The full API response is never written to an artifact and this workflow does not send anything to a model. All strategy claims remain hypotheses requiring independent backtest/OOS/live or paper verification.

## Cloud execution

The repository workflow is `.github/workflows/threads-research.yml`.

- **Schedule:** daily at 00:15 UTC (08:15 Asia/Taipei; GitHub may delay scheduled jobs).
- **Manual:** GitHub → Actions → **Threads Research Collector** → **Run workflow**.
- **Artifact:** `threads-research-<run id>`, retained for 30 days, containing `threads.sqlite3` and `llm_candidates.jsonl`.
- **Cost boundary:** no AWS, package installation, or LLM call is needed. The artifact is a low-cost handoff; it is not a permanent database.

### One manual GitHub step

In the repository, open **Settings → Secrets and variables → Actions → New repository secret** and create:

- Name: `THREADS_ACCESS_TOKEN`
- Value: paste the long-lived Threads user token into GitHub's secret field only.

Do not paste the token into chat, code, an issue, a pull request, a log, or an artifact. This research-only secret is not injected into any trading workflow. If the token is revoked or expires, replace the GitHub Secret; no password is stored by this collector.

## Local verification without credentials

The collector is standard-library Python 3.10+. Unit tests use a fake API response and never require a token:

```bash
python -B -m unittest discover -s tests/threads_research -p 'test_*.py'
```

For the API contract, see Meta's [Keyword Search](https://developers.facebook.com/documentation/threads/keyword-search), [access tokens and permissions](https://developers.facebook.com/docs/threads/get-started/get-access-tokens-and-permissions/), and [official Threads Postman collection](https://www.postman.com/meta/threads/documentation/dht3nzz/threads-api).
