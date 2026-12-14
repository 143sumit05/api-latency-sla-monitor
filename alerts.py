"""Command-line entry point for API Latency SLA Monitor."""

from __future__ import annotations

import argparse
import sys
from typing import Sequence

from monitor.engine import run_monitor
from monitor.rules import format_alert
from monitor.validator import ValidationError


def build_parser() -> argparse.ArgumentParser:
    """Create CLI argument parser."""
    parser = argparse.ArgumentParser(
        prog="alerts.py",
        description="Evaluate API latency and error-rate telemetry against SLA monitoring rules.",
    )
    parser.add_argument("telemetry_csv", help="Path to CSV telemetry file.")
    parser.add_argument("rules_json", help="Path to JSON rules configuration file.")
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    """Execute the SLA monitor CLI and return an exit status code."""
    parser = build_parser()
    args = parser.parse_args(argv)

    try:
        alerts = run_monitor(args.telemetry_csv, args.rules_json)
    except ValidationError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1

    for alert in alerts:
        print(format_alert(alert))

    return 0


if __name__ == "__main__":
    sys.exit(main())
