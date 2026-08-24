# Tool Gap: High-dispersion Bear reversal exact Coverage seam

status: resolved_2026-08-24

The frozen Research Idea reuses the existing immutable
`TAIWAN-FOUR-DIGIT-INTRADAY-RETURN-DISPERSION` market product, but the registered Backtest CLI can count only the
previously rejected low-dispersion Bull/Bear continuation rule.

Add one read-only `backtest coverage` Engine for the exact Bear-only reversal rule: prior-only 252/126 upper 70th
percentile dispersion, negative TX signal-day open-to-close return, prior-completed Bear Regime, next complete day
same explicit TX contract, complete open/close, no gap over four calendar days, and more than three trading days to
expiry. It must report event counts and integrity evidence only.

FinMind does not contain the known Saturday make-up trading observations in the existing 2010–2018 dispersion
snapshot. Weekend observations are therefore explicit cash days; missing weekday observations still reject Coverage.

The public seam under test is the existing `backtest coverage` command and its immutable coverage artifact. The test
must prove that qualifying Bear/down/high-dispersion observations are counted as next-day long opportunities while
Bull days, positive TX days, unsafe expiry, contract changes, and non-high-dispersion days remain cash. It must also
prove that no performance metrics or signal are produced.

The Engine must remain unsupported by `backtest run` and `signal`. No Strategy Library registration, performance,
Validation, Paper, Risk, Broker, Automation, deployment, or Live effect is authorized.

Resolution: the registered coverage-only Engine now counts the frozen Bear/down/high-dispersion events, supports the
two frozen recent windows, treats provider-missing weekend observations as cash, and remains unavailable to `run`
and `signal`. The all-stock source adapter retries transient connection errors up to three times, and dispersion sync
uses 24 bounded workers. Relevant Market and Backtest suites passed 268 tests. Feasibility Coverage found 63 events,
but recent Coverage found only 53 total and 12 in 2023–2025, so the research was rejected before performance.
