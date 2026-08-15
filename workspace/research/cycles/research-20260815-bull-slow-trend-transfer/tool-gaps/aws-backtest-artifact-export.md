# AWS Backtest Artifact Export Tool Gap

## Needed capability

Export an existing AWS Development backtest artifact from `workspace/backtests/runs/<run_id>.json` through a registered AI Quant Lab Tool into the bounded Development export area, or return a bounded qualification summary without printing the full period log.

## Observed evidence

- Frozen replay run: `bt-5e3993fd3a5daa9d6ba2`
- Artifact SHA-256: `65eb09050037cd87740fc6d8660d6a41e7df1e7c548487484e7f23f61dbffa8f`
- Full result workflow: <https://github.com/hauwei1108/ai-quant-lab/actions/runs/31871172826>
- `backtest result --run` printed the artifact into the GitHub Actions log, where the long period log was truncated.
- `upload-artifact` can only read the bounded Development export directory, while Backtest CLI has no registered export or copy command.

## Safety decision

No ad hoc shell, direct AWS access, database access or unregistered file copy was used. The AWS run ID, artifact hash and primary metrics remain valid reproducibility evidence, but the complete artifact is not treated as locally available Qualification Evidence.

## Effect

- AWS Development reproducibility comparison: passed.
- Complete Experimental Paper qualification evidence: blocked.
- Paper, Risk, Broker and Live authority: none.

## Required future platform work

Add a bounded, read-only artifact export or qualification-summary command to the registered Backtest/Cloud Tool contract. This is not part of the current research task.
