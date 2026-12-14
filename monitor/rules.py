"""Monitoring rule evaluation logic and alert formatting."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, timedelta
from fractions import Fraction
from typing import Any, Callable

from .validator import Observation


def _to_exact(value: int | float) -> Fraction:
    """Convert a numeric value to an exact Fraction via its decimal string."""
    return Fraction(str(value))


@dataclass(frozen=True)
class Alert:
    """Represents a single triggered monitoring alert."""

    date: date
    rule_id: int | str
    endpoint: str
    rule_type: str
    message: str


def format_number(value: float) -> str:
    """Format numeric threshold cleanly without unnecessary trailing .0."""
    if float(value).is_integer():
        return str(int(value))
    return f"{value:g}"


def format_alert(alert: Alert) -> str:
    """Format an alert into the required single-line CLI output string."""
    return (
        f"{alert.date.isoformat()}  "
        f"{str(alert.rule_id):>6}   "
        f"{alert.endpoint:<16}  "
        f"{alert.message}"
    )


def evaluate_sla_breach(
    rule: dict[str, Any],
    obs_by_date: dict[date, Observation],
    sorted_dates: list[date],
) -> list[Alert]:
    """Evaluate sla_breach for a single endpoint across chronological dates."""
    max_ms: float = rule["max_ms"]
    max_ms_exact = _to_exact(max_ms)
    consecutive_days: int = rule["consecutive_days"]
    cooldown_days: int = rule["cooldown_days"]
    rule_id = rule["id"]

    alerts: list[Alert] = []
    streak = 0
    alerted_in_episode = False
    last_alert_date: date | None = None
    prev_date: date | None = None

    for current_date in sorted_dates:
        # Missing calendar day breaks any ongoing streak and episode.
        if prev_date is not None and current_date != prev_date + timedelta(days=1):
            streak = 0
            alerted_in_episode = False
        prev_date = current_date

        obs = obs_by_date[current_date]
        if _to_exact(obs.p95_ms) > max_ms_exact:
            streak += 1
            if streak >= consecutive_days and not alerted_in_episode:
                cooldown_ok = (
                    last_alert_date is None
                    or (current_date - last_alert_date).days >= cooldown_days
                )
                if cooldown_ok:
                    alerts.append(
                        Alert(
                            date=current_date,
                            rule_id=rule_id,
                            endpoint=obs.endpoint,
                            rule_type="sla_breach",
                            message=f"sla_breach > {format_number(max_ms)}ms ({consecutive_days}d)",
                        )
                    )
                    alerted_in_episode = True
                    last_alert_date = current_date
        else:
            streak = 0
            alerted_in_episode = False

    return alerts


def evaluate_pct_spike(
    rule: dict[str, Any],
    obs_by_date: dict[date, Observation],
    sorted_dates: list[date],
) -> list[Alert]:
    """Evaluate pct_spike against preceding window_days calendar days."""
    window_days: int = rule["window_days"]
    increase_pct: float = rule["increase_pct"]
    increase_pct_exact = _to_exact(increase_pct)
    min_baseline_exact = _to_exact(rule["min_baseline_ms"])
    rule_id = rule["id"]

    alerts: list[Alert] = []
    in_episode = False
    prev_date: date | None = None

    for current_date in sorted_dates:
        if prev_date is not None and current_date != prev_date + timedelta(days=1):
            in_episode = False
        prev_date = current_date

        baseline_dates = [
            current_date - timedelta(days=offset) for offset in range(1, window_days + 1)
        ]
        if not all(d in obs_by_date for d in baseline_dates):
            in_episode = False
            continue

        obs = obs_by_date[current_date]
        baseline_mean = (
            sum(_to_exact(obs_by_date[d].p95_ms) for d in baseline_dates) / window_days
        )

        if baseline_mean < min_baseline_exact or baseline_mean <= 0:
            in_episode = False
            continue

        pct_change = ((_to_exact(obs.p95_ms) - baseline_mean) / baseline_mean) * 100
        if pct_change >= increase_pct_exact:
            if not in_episode:
                alerts.append(
                    Alert(
                        date=current_date,
                        rule_id=rule_id,
                        endpoint=obs.endpoint,
                        rule_type="pct_spike",
                        message=(
                            f"pct_spike >= {format_number(increase_pct)}% "
                            f"(+{float(pct_change):.1f}% vs {window_days}d avg)"
                        ),
                    )
                )
                in_episode = True
        else:
            in_episode = False

    return alerts


def evaluate_error_budget_burn(
    rule: dict[str, Any],
    obs_by_date: dict[date, Observation],
    sorted_dates: list[date],
) -> list[Alert]:
    """Evaluate error_budget_burn across window_days inclusive of today."""
    window_days: int = rule["window_days"]
    max_avg_error_rate: float = rule["max_avg_error_rate"]
    max_avg_exact = _to_exact(max_avg_error_rate)
    rule_id = rule["id"]

    alerts: list[Alert] = []
    # None means no consecutive prior valid window exists to establish a crossing.
    prev_was_above: bool | None = None
    prev_date: date | None = None

    for current_date in sorted_dates:
        if prev_date is not None and current_date != prev_date + timedelta(days=1):
            prev_was_above = None
        prev_date = current_date

        window_dates = [
            current_date - timedelta(days=offset) for offset in range(window_days)
        ]
        if not all(d in obs_by_date for d in window_dates):
            prev_was_above = None
            continue

        obs = obs_by_date[current_date]
        avg_error_rate = (
            sum(_to_exact(obs_by_date[d].error_rate) for d in window_dates) / window_days
        )

        is_above = avg_error_rate > max_avg_exact
        if is_above and prev_was_above is False:
            alerts.append(
                Alert(
                    date=current_date,
                    rule_id=rule_id,
                    endpoint=obs.endpoint,
                    rule_type="error_budget_burn",
                    message=(
                        f"error_budget_burn > {format_number(max_avg_error_rate)} "
                        f"({window_days}d avg {float(avg_error_rate):.4f})"
                    ),
                )
            )
        prev_was_above = is_above

    return alerts


def evaluate_p95_volatility(
    rule: dict[str, Any],
    obs_by_date: dict[date, Observation],
    sorted_dates: list[date],
) -> list[Alert]:
    """Evaluate p95_volatility across window_days inclusive of today."""
    window_days: int = rule["window_days"]
    max_range_ms: float = rule["max_range_ms"]
    max_range_exact = _to_exact(max_range_ms)
    rule_id = rule["id"]

    alerts: list[Alert] = []
    in_episode = False
    prev_date: date | None = None

    for current_date in sorted_dates:
        if prev_date is not None and current_date != prev_date + timedelta(days=1):
            in_episode = False
        prev_date = current_date

        window_dates = [
            current_date - timedelta(days=offset) for offset in range(window_days)
        ]
        if not all(d in obs_by_date for d in window_dates):
            in_episode = False
            continue

        obs = obs_by_date[current_date]
        values = [_to_exact(obs_by_date[d].p95_ms) for d in window_dates]
        val_range = max(values) - min(values)

        if val_range > max_range_exact:
            if not in_episode:
                alerts.append(
                    Alert(
                        date=current_date,
                        rule_id=rule_id,
                        endpoint=obs.endpoint,
                        rule_type="p95_volatility",
                        message=(
                            f"p95_volatility > {format_number(max_range_ms)}ms "
                            f"({window_days}d range {format_number(round(float(val_range), 2))}ms)"
                        ),
                    )
                )
                in_episode = True
        else:
            in_episode = False

    return alerts


RuleEvaluator = Callable[[dict[str, Any], dict[date, Observation], list[date]], list[Alert]]

RULE_EVALUATORS: dict[str, RuleEvaluator] = {
    "sla_breach": evaluate_sla_breach,
    "pct_spike": evaluate_pct_spike,
    "error_budget_burn": evaluate_error_budget_burn,
    "p95_volatility": evaluate_p95_volatility,
}


def evaluate_rule(
    rule: dict[str, Any],
    obs_by_date: dict[date, Observation],
    sorted_dates: list[date],
) -> list[Alert]:
    """Dispatch rule evaluation to the appropriate rule handler."""
    evaluator = RULE_EVALUATORS.get(rule["type"])
    if evaluator is None:
        raise ValueError(f"Unsupported rule type: {rule['type']}")
    return evaluator(rule, obs_by_date, sorted_dates)
