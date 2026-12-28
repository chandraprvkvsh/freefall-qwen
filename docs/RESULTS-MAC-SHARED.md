# Recording results

This harness does not ship measured scores: results depend on the Mac, macOS
build, model, endpoint and Freefall version you test. Record your own.

## What to record

- Environment: macOS version, Freefall commit (see `pyproject.toml` pin), model id, endpoint type, thinking on or off.
- Campaign name (for example `frames2` or `think-frames2`), number of tasks and runs.
- Per task: passed / runs, with a 95% confidence interval. Small n (about 12 per task) gives wide intervals; do not read differences between campaigns as proven unless the intervals clearly separate.
- Verification method for each live task. Tasks are verified by something other than the model's word (marker file, `pgrep`, `lsappinfo`, loopback server log, transcript).

## Results table template

| campaign | what it is | passed | rate (95% CI) | time per task |
|---|---|---|---|---|
| | | | | |

## Confidence levels

State claims with the evidence behind them, for example: "<what you tested>: <result>" is a strong claim when repeatable;
"it behaves the same on another Mac, macOS version or model" is unknown until tested.
Keep the confirmation policy on for any unattended run.
