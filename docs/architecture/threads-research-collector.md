# Threads Research Collector Architecture

## Boundary

This is a research-only source adapter. The path is:

`GitHub Actions Secret (THREADS_ACCESS_TOKEN) → collector → local filters/dedup → short-lived workflow artifact`.

It is deliberately outside the trading Runtime, Broker, Risk, Paper, Live, AWS Secrets Manager, and any order/execution path. The workflow only has `contents: read`; it does not write back to the repository.

## API contract

The collector calls the versioned Meta endpoint `https://graph.threads.net/v1.0/keyword_search` with:

- `search_type=RECENT`
- `search_mode=KEYWORD`
- `fields=id,username,text,timestamp,permalink,has_replies`
- UNIX `since`/`until` bounds
- an `after` cursor when the response exposes one

OAuth/token exchange endpoints remain on the Threads Graph host without the `v1.0` path. The scheduled workflow only needs the already-issued long-lived user token.

## Data minimization and evidence boundary

The API payload is parsed in memory. Records failing date, required-field, local-keyword, empty-text, short-text, or obvious-ad checks are discarded. Remaining posts are deduplicated by id and capped before `llm_candidates.jsonl` is written. The SQLite table stores only the seven required fields and has no raw response column.

The artifact is retained for 30 days as a low-cost research handoff. It is not a qualification result: post claims are hypotheses, and any strategy idea must be independently tested with frozen data, OOS validation, costs, slippage, and paper/live comparison before it can affect AI Quant Lab decisions.
