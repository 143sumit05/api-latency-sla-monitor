"""Input validation utilities and core data models."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
import math
import re
from typing import Any

REQUIRED_CSV_COLUMNS = ("date", "endpoint", "p95_ms", "error_rate")
SUPPORTED_RULE_TYPES = frozenset(
    {"sla_breach", "pct_spike", "error_budget_burn", "p95_volatility"}
)
_ISO_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


class ValidationError(Exception):
    """Raised when telemetry CSV or rules JSON input is invalid."""


@dataclass(frozen=True)
class Observation:
    """Single calendar-day telemetry observation for an endpoint."""

    date: date
    endpoint: str
    p95_ms: float
    error_rate: float


def _is_int(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _is_number(value: Any) -> bool:
    return (
        isinstance(value, (int, float))
        and not isinstance(value, bool)
        and math.isfinite(float(value))
    )


def validate_csv_headers(fieldnames: list[str] | None) -> None:
    """Validate that required CSV columns are present."""
    if not fieldnames:
        raise ValidationError("Telemetry CSV is missing a header row.")

    normalized = [col.strip() for col in fieldnames]
    missing = [col for col in REQUIRED_CSV_COLUMNS if col not in normalized]
    if missing:
        raise ValidationError(
            f"Telemetry CSV is missing required column(s): {', '.join(missing)}"
        )

    if len(normalized) != len(set(normalized)):
        raise ValidationError("Telemetry CSV contains duplicate header columns.")


def validate_date(raw_date: str, context: str = "") -> date:
    """Parse and validate a strict YYYY-MM-DD calendar date."""
    value = raw_date.strip()
    if not _ISO_DATE_RE.fullmatch(value):
        prefix = f"{context}: " if context else ""
        raise ValidationError(
            f"{prefix}Invalid date '{raw_date}'. Expected YYYY-MM-DD format."
        )
    try:
        return date.fromisoformat(value)
    except ValueError as exc:
        prefix = f"{context}: " if context else ""
        raise ValidationError(
            f"{prefix}Invalid calendar date '{raw_date}'."
        ) from exc


def validate_csv_row(row: dict[str | None, str | None], row_num: int) -> Observation:
    """Validate and convert a single CSV dictionary row into an Observation."""
    context = f"CSV row {row_num}"
    if None in row:
        raise ValidationError(f"{context}: Extra columns found beyond header.")

    for col in REQUIRED_CSV_COLUMNS:
        if row.get(col) is None:
            raise ValidationError(f"{context}: Missing value for column '{col}'.")

    parsed_date = validate_date(str(row["date"]), context=context)

    endpoint = str(row["endpoint"]).strip()
    if not endpoint:
        raise ValidationError(f"{context}: 'endpoint' must not be empty.")

    raw_p95 = str(row["p95_ms"]).strip()
    try:
        p95_ms = float(raw_p95)
    except ValueError as exc:
        raise ValidationError(
            f"{context}: Invalid numeric value '{raw_p95}' for 'p95_ms'."
        ) from exc
    if not math.isfinite(p95_ms) or p95_ms < 0:
        raise ValidationError(
            f"{context}: 'p95_ms' must be a finite non-negative number, got '{raw_p95}'."
        )

    raw_error_rate = str(row["error_rate"]).strip()
    try:
        error_rate = float(raw_error_rate)
    except ValueError as exc:
        raise ValidationError(
            f"{context}: Invalid numeric value '{raw_error_rate}' for 'error_rate'."
        ) from exc
    if not math.isfinite(error_rate) or error_rate < 0.0 or error_rate > 1.0:
        raise ValidationError(
            f"{context}: 'error_rate' must be between 0 and 1 inclusive, got '{raw_error_rate}'."
        )

    return Observation(
        date=parsed_date,
        endpoint=endpoint,
        p95_ms=p95_ms,
        error_rate=error_rate,
    )


def _require_int(rule: dict[str, Any], field: str, minimum: int, context: str) -> int:
    if field not in rule:
        raise ValidationError(f"{context}: Missing required field '{field}'.")
    value = rule[field]
    if not _is_int(value) or value < minimum:
        raise ValidationError(
            f"{context}: Field '{field}' must be an integer >= {minimum}, got {value!r}."
        )
    return int(value)


def _require_number(
    rule: dict[str, Any],
    field: str,
    context: str,
    *,
    minimum: float | None = None,
    exclusive_min: float | None = None,
    maximum: float | None = None,
) -> float:
    if field not in rule:
        raise ValidationError(f"{context}: Missing required field '{field}'.")
    value = rule[field]
    if not _is_number(value):
        raise ValidationError(
            f"{context}: Field '{field}' must be a finite number, got {value!r}."
        )
    num = float(value)
    if exclusive_min is not None and num <= exclusive_min:
        raise ValidationError(
            f"{context}: Field '{field}' must be > {exclusive_min}, got {value!r}."
        )
    if minimum is not None and num < minimum:
        raise ValidationError(
            f"{context}: Field '{field}' must be >= {minimum}, got {value!r}."
        )
    if maximum is not None and num > maximum:
        raise ValidationError(
            f"{context}: Field '{field}' must be <= {maximum}, got {value!r}."
        )
    return num


def validate_rule(rule: Any, index: int) -> dict[str, Any]:
    """Validate a single monitoring rule configuration object."""
    context = f"Rule at index {index}"
    if not isinstance(rule, dict):
        raise ValidationError(f"{context}: Rule must be a JSON object.")

    if "id" not in rule:
        raise ValidationError(f"{context}: Missing required field 'id'.")
    rule_id = rule["id"]
    if isinstance(rule_id, bool) or not isinstance(rule_id, (int, str)):
        raise ValidationError(
            f"{context}: Field 'id' must be an integer or non-empty string."
        )
    if isinstance(rule_id, str):
        rule_id = rule_id.strip()
        if not rule_id:
            raise ValidationError(f"{context}: Field 'id' must not be empty.")
    elif rule_id < 0:
        raise ValidationError(f"{context}: Integer 'id' must be >= 0.")

    if "type" not in rule:
        raise ValidationError(f"{context} (id={rule_id}): Missing required field 'type'.")
    rule_type = rule["type"]
    if not isinstance(rule_type, str) or rule_type not in SUPPORTED_RULE_TYPES:
        raise ValidationError(
            f"{context} (id={rule_id}): Unsupported rule type {rule_type!r}. "
            f"Supported types: {', '.join(sorted(SUPPORTED_RULE_TYPES))}."
        )

    rule_ctx = f"Rule {rule_id} ({rule_type})"

    endpoint = rule.get("endpoint")
    if endpoint is not None:
        if not isinstance(endpoint, str) or not endpoint.strip():
            raise ValidationError(f"{rule_ctx}: Field 'endpoint' must be a non-empty string.")
        endpoint = endpoint.strip()

    if rule_type == "sla_breach":
        return {
            "endpoint": endpoint,
            "id": rule_id,
            "type": rule_type,
            "max_ms": _require_number(rule, "max_ms", rule_ctx, exclusive_min=0.0),
            "consecutive_days": _require_int(rule, "consecutive_days", 1, rule_ctx),
            "cooldown_days": _require_int(rule, "cooldown_days", 0, rule_ctx),
        }

    if rule_type == "pct_spike":
        return {
            "endpoint": endpoint,
            "id": rule_id,
            "type": rule_type,
            "window_days": _require_int(rule, "window_days", 1, rule_ctx),
            "increase_pct": _require_number(
                rule, "increase_pct", rule_ctx, exclusive_min=0.0
            ),
            "min_baseline_ms": _require_number(
                rule, "min_baseline_ms", rule_ctx, minimum=0.0
            ),
        }

    if rule_type == "error_budget_burn":
        return {
            "endpoint": endpoint,
            "id": rule_id,
            "type": rule_type,
            "window_days": _require_int(rule, "window_days", 1, rule_ctx),
            "max_avg_error_rate": _require_number(
                rule, "max_avg_error_rate", rule_ctx, minimum=0.0, maximum=1.0
            ),
        }

    # p95_volatility
    return {
        "endpoint": endpoint,
        "id": rule_id,
        "type": rule_type,
        "window_days": _require_int(rule, "window_days", 1, rule_ctx),
        "max_range_ms": _require_number(rule, "max_range_ms", rule_ctx, minimum=0.0),
    }


def validate_rules_config(data: Any) -> list[dict[str, Any]]:
    """Validate rules JSON configuration (top-level list or {'rules': [...]})."""
    if isinstance(data, list):
        raw_rules = data
    elif isinstance(data, dict):
        if "rules" not in data:
            raise ValidationError("Rules configuration is missing required 'rules' key.")
        raw_rules = data["rules"]
        if not isinstance(raw_rules, list):
            raise ValidationError("Rules configuration field 'rules' must be a list.")
    else:
        raise ValidationError(
            "Rules configuration must be a JSON array of rule objects "
            "or a JSON object with a 'rules' list."
        )

    validated_rules: list[dict[str, Any]] = []
    seen_ids: set[tuple[str, int | str]] = set()

    for idx, raw_rule in enumerate(raw_rules):
        validated = validate_rule(raw_rule, idx)
        id_key = (type(validated["id"]).__name__, validated["id"])
        if id_key in seen_ids:
            raise ValidationError(
                f"Duplicate rule id {validated['id']!r} in configuration."
            )
        seen_ids.add(id_key)
        validated_rules.append(validated)

    return validated_rules
