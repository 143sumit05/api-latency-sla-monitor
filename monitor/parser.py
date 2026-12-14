"""CSV telemetry and JSON rule configuration parsers."""

from __future__ import annotations

import csv
from datetime import date
import io
import json
from pathlib import Path
from typing import Any

from .validator import (
    Observation,
    ValidationError,
    validate_csv_headers,
    validate_csv_row,
    validate_rules_config,
)


def parse_telemetry_csv(content: str) -> list[Observation]:
    """Parse CSV telemetry text, validate rows, reject duplicates, and sort chronologically."""
    if not content.strip():
        return []

    stream = io.StringIO(content)
    reader = csv.DictReader(stream)

    if reader.fieldnames is None:
        return []

    # Strip whitespace from header names so slightly padded headers work consistently.
    reader.fieldnames = [name.strip() for name in reader.fieldnames]
    validate_csv_headers(reader.fieldnames)

    observations: list[Observation] = []
    seen_keys: set[tuple[str, date]] = set()

    for row_num, row in enumerate(reader, start=2):
        obs = validate_csv_row(row, row_num)
        key = (obs.endpoint, obs.date)
        if key in seen_keys:
            raise ValidationError(
                f"CSV row {row_num}: Duplicate observation for endpoint '{obs.endpoint}' "
                f"on {obs.date.isoformat()}."
            )
        seen_keys.add(key)
        observations.append(obs)

    observations.sort(key=lambda obs: (obs.date, obs.endpoint))
    return observations


def load_telemetry(file_path: str | Path) -> list[Observation]:
    """Load and validate telemetry observations from a CSV file."""
    path = Path(file_path)
    if not path.exists():
        raise ValidationError(f"Telemetry file not found: {path}")
    if not path.is_file():
        raise ValidationError(f"Telemetry path is not a file: {path}")

    try:
        content = path.read_text(encoding="utf-8-sig")
    except UnicodeDecodeError as exc:
        raise ValidationError(
            f"Telemetry file '{path}' is not valid UTF-8 text."
        ) from exc
    except OSError as exc:
        raise ValidationError(f"Failed to read telemetry file '{path}': {exc}") from exc

    return parse_telemetry_csv(content)


def parse_rules_json(content: str) -> list[dict[str, Any]]:
    """Parse and validate monitoring rules from JSON text."""
    if not content.strip():
        raise ValidationError("Rules configuration file is empty.")

    try:
        data = json.loads(content)
    except json.JSONDecodeError as exc:
        raise ValidationError(
            f"Invalid JSON in rules configuration (line {exc.lineno}, col {exc.colno}): {exc.msg}"
        ) from exc

    return validate_rules_config(data)


def load_rules(file_path: str | Path) -> list[dict[str, Any]]:
    """Load and validate monitoring rules from a JSON file."""
    path = Path(file_path)
    if not path.exists():
        raise ValidationError(f"Rules configuration file not found: {path}")
    if not path.is_file():
        raise ValidationError(f"Rules configuration path is not a file: {path}")

    try:
        content = path.read_text(encoding="utf-8-sig")
    except UnicodeDecodeError as exc:
        raise ValidationError(
            f"Rules configuration file '{path}' is not valid UTF-8 text."
        ) from exc
    except OSError as exc:
        raise ValidationError(
            f"Failed to read rules configuration file '{path}': {exc}"
        ) from exc

    return parse_rules_json(content)
