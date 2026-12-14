"""Tests for CSV telemetry and JSON rule parsing."""

from datetime import date
from pathlib import Path
import tempfile
import unittest

from monitor.parser import (
    load_rules,
    load_telemetry,
    parse_rules_json,
    parse_telemetry_csv,
)
from monitor.validator import ValidationError


class TestParser(unittest.TestCase):
    """Test parsing behavior for telemetry CSV and rules JSON."""

    def test_out_of_order_dates_are_sorted_chronologically(self) -> None:
        csv_text = (
            "date,endpoint,p95_ms,error_rate\n"
            "2026-09-03,/v1/b,120,0.01\n"
            "2026-09-01,/v1/b,100,0.01\n"
            "2026-09-02,/v1/a,110,0.02\n"
            "2026-09-01,/v1/a,90,0.00\n"
        )
        obs = parse_telemetry_csv(csv_text)
        self.assertEqual(
            [(o.date, o.endpoint) for o in obs],
            [
                (date(2026, 9, 1), "/v1/a"),
                (date(2026, 9, 1), "/v1/b"),
                (date(2026, 9, 2), "/v1/a"),
                (date(2026, 9, 3), "/v1/b"),
            ],
        )

    def test_same_date_across_different_endpoints_is_allowed(self) -> None:
        csv_text = (
            "date,endpoint,p95_ms,error_rate\n"
            "2026-09-01,/v1/payments,150,0.01\n"
            "2026-09-01,/v1/orders,200,0.02\n"
        )
        obs = parse_telemetry_csv(csv_text)
        self.assertEqual(len(obs), 2)

    def test_duplicate_endpoint_and_date_is_rejected(self) -> None:
        csv_text = (
            "date,endpoint,p95_ms,error_rate\n"
            "2026-09-01,/v1/payments,150,0.01\n"
            "2026-09-01,/v1/payments,160,0.02\n"
        )
        with self.assertRaises(ValidationError) as ctx:
            parse_telemetry_csv(csv_text)
        self.assertIn("Duplicate", str(ctx.exception))

    def test_empty_csv_and_header_only_csv(self) -> None:
        self.assertEqual(parse_telemetry_csv(""), [])
        self.assertEqual(parse_telemetry_csv("   \n\n"), [])
        self.assertEqual(
            parse_telemetry_csv("date,endpoint,p95_ms,error_rate\n"),
            [],
        )

    def test_load_telemetry_and_rules_from_disk_with_utf8_bom(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            tmp = Path(tmpdir)
            csv_file = tmp / "telemetry.csv"
            rules_file = tmp / "rules.json"

            csv_file.write_text(
                "\ufeffdate,endpoint,p95_ms,error_rate\n2026-09-01,/v1/a,100,0.01\n",
                encoding="utf-8",
            )
            rules_file.write_text(
                '\ufeff{"rules": [{"id": 1, "type": "sla_breach", "max_ms": 200, "consecutive_days": 2, "cooldown_days": 1}]}',
                encoding="utf-8",
            )

            obs = load_telemetry(csv_file)
            rules = load_rules(rules_file)
            self.assertEqual(len(obs), 1)
            self.assertEqual(obs[0].endpoint, "/v1/a")
            self.assertEqual(len(rules), 1)
            self.assertEqual(rules[0]["type"], "sla_breach")

    def test_missing_files_raise_validation_error(self) -> None:
        with self.assertRaises(ValidationError):
            load_telemetry("nonexistent_telemetry.csv")
        with self.assertRaises(ValidationError):
            load_rules("nonexistent_rules.json")

    def test_empty_or_invalid_rules_json(self) -> None:
        with self.assertRaises(ValidationError):
            parse_rules_json("")
        with self.assertRaises(ValidationError):
            parse_rules_json("{bad json")

    def test_parse_rules_supports_top_level_array_and_wrapped_object(self) -> None:
        array_rules = parse_rules_json(
            '[{"id": 1, "type": "sla_breach", "max_ms": 300, "consecutive_days": 2, "cooldown_days": 3}]'
        )
        wrapped_rules = parse_rules_json(
            '{"rules": [{"id": 1, "type": "sla_breach", "max_ms": 300, "consecutive_days": 2, "cooldown_days": 3}]}'
        )
        self.assertEqual(array_rules, wrapped_rules)


if __name__ == "__main__":
    unittest.main()
