# API Latency SLA Monitor

A pure Python 3 standard-library command-line tool that evaluates API latency (`p95_ms`) and error-rate (`error_rate`) telemetry against configurable SLA monitoring rules.

## Project Structure

`alerts.py` (CLI), `monitor/` (`parser.py`, `validator.py`, `engine.py`, `rules.py`), `tests/`, `examples/`.

## Usage

Run from the repository root using Python 3 (no external dependencies required):

```bash
python alerts.py examples/brief_telemetry.csv examples/brief_rules.json
```

`brief_*` reproduces the four sample alerts in the brief. `telemetry.csv` / `rules.json` is a second example.

### Input Formats

1. **Telemetry CSV** (`date,endpoint,p95_ms,error_rate`)
   - `date`: Strict `YYYY-MM-DD` calendar date (rows may be unsorted).
   - `endpoint`: Non-empty endpoint identifier.
   - `p95_ms`: Finite non-negative number (`>= 0`).
   - `error_rate`: Finite number in `[0, 1]`.
   - Duplicate `(endpoint, date)` rows are rejected.

2. **Rules JSON** (`[...]` top-level array of rule objects; `{"rules": [...]}` is also supported for backward compatibility)
   An optional `endpoint` field limits a rule to that endpoint; without it the rule applies to every endpoint.

   Supported rule types:
   - `sla_breach`: `id`, `max_ms` (`> 0`), `consecutive_days` (`>= 1`), `cooldown_days` (`>= 0`). Fires when `p95_ms > max_ms` for `consecutive_days` consecutive calendar days, suppresses continuation, and enforces `cooldown_days` elapsed since the last alert.
   - `pct_spike`: `id`, `window_days` (`>= 1`), `increase_pct` (`> 0`), `min_baseline_ms` (`>= 0`). Compares today's `p95_ms` against the preceding `window_days` calendar days (excluding today); fires on the first day of a spike episode when baseline mean `>= min_baseline_ms` and increase `>= increase_pct`.
   - `error_budget_burn`: `id`, `window_days` (`>= 1`), `max_avg_error_rate` (`0..1`). Computes mean `error_rate` across `window_days` calendar days including today and fires on the first day it is above `max_avg_error_rate`, including the first full window.
   - `p95_volatility`: `id`, `window_days` (`>= 1`), `max_range_ms` (`>= 0`). Computes `max(p95_ms) - min(p95_ms)` across `window_days` calendar days including today and fires on the first day the range exceeds `max_range_ms`.

### Output Format

Alerts are printed one per line, sorted chronologically by date and then by rule ID:

```text
2026-09-03  1  /v1/payments  sla_breach > 300ms (2d)
```

Nothing is printed when no rules fire. Validation or I/O errors are written to `stderr` with exit code `1`.

## Running Tests

```bash
python -m unittest discover -s tests -v
```

## AI Assistance & Verification

- **AI tools**: Antigravity (build and audit), Claude (second review against the brief).
- **Prompts (brief)**: build the CLI with four rules and `unittest` coverage; audit it against the assessment spec; review edge cases; re-check behaviour against the brief's rules file and sample output.
- **What AI got wrong, and the fixes**:
  - Accepted only `{"rules": [...]}`; added the brief's top-level array.
  - Ignored each rule's `endpoint`, so rules ran on every endpoint; now scoped.
  - Added extra detail to three alert messages; now matches the sample output.
  - Sorted string ids as text (`"10"` before `"2"`); numeric ids now sort numerically.
  - The audit changed `error_budget_burn` to stay silent when the first full window was already high. The brief's sample shows it alerting on that day, so this was reversed.
- **Assumption**: a breach held back by cooldown can alert later in the same episode, once the cooldown ends.
