# Tool Gap: official TWSE MarketBreadth history is rate blocked

## Scope

The frozen `twse-limit-imbalance-regime-continuation@0.1.0` research hypothesis requires the official TWSE `MarketBreadth` fields `advance_limits` and `decline_limits` from 2021-01-04 through 2025-08-19. No unofficial substitute is authorized.

## Verified state

- `market data sync` is immutable and resumable in bounded seven-calendar-day chunks.
- The first long request stopped at an all-holiday Lunar New Year chunk; completed chunks remained reusable.
- A resumed request persisted official observations through 2021-04-21.
- The official endpoint then returned HTTP 307 for 2021-04-22 on all 25 bounded retries, producing failed Market run `5e819523c9dd49f0ab28e2cfa582b61b`.
- No Coverage, performance, final holdout, Signal, Paper, Risk, Broker, Automation, deployment or Live action was executed.

## Required resolution

After the provider block clears, resume from 2021-04-22 while skipping known all-holiday chunks. Do not change the frozen hypothesis, use a scraped or unofficial mirror, infer missing price-limit counts, or run Coverage on the partial period.
