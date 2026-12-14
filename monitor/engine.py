"""Monitoring engine orchestrating per-endpoint evaluation and alert ordering."""

from __future__ import annotations

from collections import defaultdict
from datetime import date
from pathlib import Path
from typing import Any

from .parser import load_rules, load_telemetry
from .rules import Alert, evaluate_rule
from .validator import Observation


def _rule_id_sort_key(rule_id: int | str) -> tuple[int, int | str]:
    """Provide deterministic ordering for integer and string rule IDs."""
    text = str(rule_id)
    if text.isdecimal():
        return (0, int(text))
    return (1, text)


def group_observations_by_endpoint(
    observations: list[Observation],
) -> dict[str, dict[date, Observation]]:
    """Group telemetry observations independently by endpoint and date."""
    grouped: dict[str, dict[date, Observation]] = defaultdict(dict)
    for obs in observations:
        grouped[obs.endpoint][obs.date] = obs
    return dict(grouped)


def evaluate_alerts(
    observations: list[Observation],
    rules: list[dict[str, Any]],
) -> list[Alert]:
    """Evaluate all rules independently per endpoint and sort alerts by date then rule ID."""
    if not observations or not rules:
        return []

    by_endpoint = group_observations_by_endpoint(observations)
    alerts: list[Alert] = []

    for endpoint in sorted(by_endpoint):
        obs_by_date = by_endpoint[endpoint]
        sorted_dates = sorted(obs_by_date.keys())
        for rule in rules:
            # A rule without an "endpoint" field applies to every endpoint.
            if rule.get("endpoint") not in (None, endpoint):
                continue
            alerts.extend(evaluate_rule(rule, obs_by_date, sorted_dates))

    alerts.sort(
        key=lambda alert: (alert.date, _rule_id_sort_key(alert.rule_id), alert.endpoint)
    )
    return alerts


def run_monitor(telemetry_path: str | Path, rules_path: str | Path) -> list[Alert]:
    """Load telemetry and rules files, evaluate rules, and return sorted alerts."""
    observations = load_telemetry(telemetry_path)
    rules = load_rules(rules_path)
    return evaluate_alerts(observations, rules)
