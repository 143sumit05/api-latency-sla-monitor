# API Latency SLA Monitor

A pure Python 3 standard-library command-line tool that evaluates API latency (`p95_ms`) and error-rate (`error_rate`) telemetry against configurable SLA monitoring rules.

## Project Structure

```text
api-latency-sla-monitor/
    alerts.py               # CLI entry point
    monitor/
        __init__.py         # Public package exports
        validator.py        # Input/config validation and data models
        parser.py           # CSV telemetry and JSON rules loaders
        rules.py            # Rule evaluation functions and alert formatting
        engine.py           # Per-endpoint orchestration and alert sorting
    tests/
        __init__.py
        test_parser.py
        test_validation.py
        test_rules.py
        test_engine.py
    examples/
        telemetry.csv
        rules.json
    README.md
    .gitignore
```

## Usage

Run from the repository root using Python 3 (no external dependencies required):

```bash
python alerts.py examples/telemetry.csv examples/rules.json
```

### Input Formats

1. **Telemetry CSV** (`date,endpoint,p95_ms,error_rate`)
   - `date`: Strict `YYYY-MM-DD` calendar date (rows may be unsorted).
   - `endpoint`: Non-empty endpoint identifier.
   - `p95_ms`: Finite non-negative number (`>= 0`).
   - `error_rate`: Finite number in `[0, 1]`.
   - Duplicate `(endpoint, date)` rows are rejected.

2. **Rules JSON** (`[...]` top-level array of rule objects; `{"rules": [...]}` is also supported for backward compatibility)
   Supported rule types:
   - `sla_breach`: `id`, `max_ms` (`> 0`), `consecutive_days` (`>= 1`), `cooldown_days` (`>= 0`). Fires when `p95_ms > max_ms` for `consecutive_days` consecutive calendar days, suppresses continuation, and enforces `cooldown_days` elapsed since the last alert.
   - `pct_spike`: `id`, `window_days` (`>= 1`), `increase_pct` (`> 0`), `min_baseline_ms` (`>= 0`). Compares today's `p95_ms` against the preceding `window_days` calendar days (excluding today); fires on the first day of a spike episode when baseline mean `>= min_baseline_ms` and increase `>= increase_pct`.
   - `error_budget_burn`: `id`, `window_days` (`>= 1`), `max_avg_error_rate` (`0..1`). Computes mean `error_rate` across `window_days` calendar days including today and fires when crossing above `max_avg_error_rate`.
   - `p95_volatility`: `id`, `window_days` (`>= 1`), `max_range_ms` (`>= 0`). Computes `max(p95_ms) - min(p95_ms)` across `window_days` calendar days including today and fires on the first day the range exceeds `max_range_ms`.

### Output Format

Alerts are printed one per line, sorted chronologically by date and then by rule ID:

```text
2026-09-03       1   /v1/payments      sla_breach > 300ms (2d)
```

Nothing is printed when no rules fire. Validation or I/O errors are written to `stderr` with exit code `1`.

## Running Tests

```bash
python -m unittest discover -s tests -v
```

## AI Assistance & Verification

- **AI Tool**: Antigravity
- **Prompts Used**:
  1. Build the modular Python CLI with four monitoring rules (`sla_breach`, `pct_spike`, `error_budget_burn`, `p95_volatility`) and `unittest` coverage.
  2. Audit the implementation against the original assessment specification.
  3. Review edge cases and correct semantic issues.
- **What AI Initially Got Wrong**:
  - Supported only `{"rules": [...]}` instead of the assessment's top-level JSON array format.
  - Treated an already-high first `error_budget_burn` window as a threshold crossing without a prior valid window at or below the threshold.
- **Changes Made & Verification**:
  - Updated rule config validation to accept the top-level JSON array format (while keeping `{"rules": [...]}` as a backward-compatible alternative) and updated `examples/rules.json`.
  - Updated `error_budget_burn` to fire only when transitioning from a previous valid window `<= max_avg_error_rate` to a window `> max_avg_error_rate`.
  - Added regression tests covering both fixes and verified the CLI and `unittest` suite locally.
