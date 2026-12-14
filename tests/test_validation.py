"""Tests for CSV and JSON configuration validation."""

import unittest

from monitor.parser import parse_rules_json, parse_telemetry_csv
from monitor.validator import ValidationError


class TestValidation(unittest.TestCase):
    """Verify strict validation of CSV fields and JSON monitoring rules."""

    def test_missing_required_csv_columns(self) -> None:
        csv_text = "date,endpoint,p95_ms\n2026-09-01,/v1/a,100\n"
        with self.assertRaises(ValidationError) as ctx:
            parse_telemetry_csv(csv_text)
        self.assertIn("error_rate", str(ctx.exception))

    def test_invalid_dates_rejected(self) -> None:
        for bad_date in ("2026-02-30", "2026/09/01", "20260901", "2026-9-1", "bad"):
            csv_text = (
                "date,endpoint,p95_ms,error_rate\n"
                f"{bad_date},/v1/a,100,0.01\n"
            )
            with self.subTest(bad_date=bad_date):
                with self.assertRaises(ValidationError):
                    parse_telemetry_csv(csv_text)

    def test_empty_endpoint_rejected(self) -> None:
        csv_text = "date,endpoint,p95_ms,error_rate\n2026-09-01,   ,100,0.01\n"
        with self.assertRaises(ValidationError):
            parse_telemetry_csv(csv_text)

    def test_invalid_numeric_and_negative_p95_rejected(self) -> None:
        for bad_p95 in ("-1", "-0.01", "abc", "nan", "inf", "-inf", ""):
            csv_text = (
                "date,endpoint,p95_ms,error_rate\n"
                f"2026-09-01,/v1/a,{bad_p95},0.01\n"
            )
            with self.subTest(bad_p95=bad_p95):
                with self.assertRaises(ValidationError):
                    parse_telemetry_csv(csv_text)

    def test_invalid_error_rate_rejected(self) -> None:
        for bad_rate in ("-0.01", "1.01", "2.0", "abc", "nan", "inf"):
            csv_text = (
                "date,endpoint,p95_ms,error_rate\n"
                f"2026-09-01,/v1/a,100,{bad_rate}\n"
            )
            with self.subTest(bad_rate=bad_rate):
                with self.assertRaises(ValidationError):
                    parse_telemetry_csv(csv_text)

    def test_zero_and_one_error_rate_and_zero_p95_accepted(self) -> None:
        csv_text = (
            "date,endpoint,p95_ms,error_rate\n"
            "2026-09-01,/v1/a,0,0\n"
            "2026-09-02,/v1/a,50,1\n"
        )
        obs = parse_telemetry_csv(csv_text)
        self.assertEqual(len(obs), 2)
        self.assertEqual(obs[0].p95_ms, 0.0)
        self.assertEqual(obs[0].error_rate, 0.0)
        self.assertEqual(obs[1].error_rate, 1.0)

    def test_malformed_csv_row_extra_or_missing_column(self) -> None:
        missing_col_row = "date,endpoint,p95_ms,error_rate\n2026-09-01,/v1/a,100\n"
        extra_col_row = "date,endpoint,p95_ms,error_rate\n2026-09-01,/v1/a,100,0.01,extra\n"
        with self.assertRaises(ValidationError):
            parse_telemetry_csv(missing_col_row)
        with self.assertRaises(ValidationError):
            parse_telemetry_csv(extra_col_row)

    def test_invalid_rules_json_structure(self) -> None:
        for payload in (
            "{}",
            '{"rules": "not-a-list"}',
            '{"rules": ["not-an-object"]}',
            '["not-an-object"]',
            "123",
            '"invalid"',
            "null",
        ):
            with self.subTest(payload=payload):
                with self.assertRaises(ValidationError):
                    parse_rules_json(payload)

    def test_top_level_json_array_and_empty_array_valid(self) -> None:
        self.assertEqual(parse_rules_json("[]"), [])
        parsed = parse_rules_json(
            '[{"id": 1, "type": "sla_breach", "max_ms": 300, "consecutive_days": 2, "cooldown_days": 3}]'
        )
        self.assertEqual(len(parsed), 1)
        self.assertEqual(parsed[0]["id"], 1)
        self.assertEqual(parsed[0]["type"], "sla_breach")

    def test_top_level_json_array_duplicate_ids_rejected(self) -> None:
        duplicate_array = (
            "["
            '{"id": 1, "type": "sla_breach", "max_ms": 100, "consecutive_days": 1, "cooldown_days": 0},'
            '{"id": 1, "type": "p95_volatility", "window_days": 2, "max_range_ms": 50}'
            "]"
        )
        with self.assertRaises(ValidationError):
            parse_rules_json(duplicate_array)

    def test_unsupported_rule_type_and_duplicate_ids(self) -> None:
        unsupported = '{"rules": [{"id": 1, "type": "unknown_rule"}]}'
        duplicate_ids = (
            '{"rules": ['
            '{"id": 1, "type": "sla_breach", "max_ms": 100, "consecutive_days": 1, "cooldown_days": 0},'
            '{"id": 1, "type": "p95_volatility", "window_days": 2, "max_range_ms": 50}'
            "]}"
        )
        with self.assertRaises(ValidationError):
            parse_rules_json(unsupported)
        with self.assertRaises(ValidationError):
            parse_rules_json(duplicate_ids)

    def test_invalid_rule_thresholds_and_missing_fields(self) -> None:
        invalid_configs = [
            '{"rules": [{"id": 1, "type": "sla_breach", "max_ms": 0, "consecutive_days": 1, "cooldown_days": 0}]}',
            '{"rules": [{"id": 1, "type": "sla_breach", "max_ms": 100, "consecutive_days": 0, "cooldown_days": 0}]}',
            '{"rules": [{"id": 1, "type": "sla_breach", "max_ms": 100, "consecutive_days": true, "cooldown_days": 0}]}',
            '{"rules": [{"id": 1, "type": "sla_breach", "max_ms": 100, "consecutive_days": 2, "cooldown_days": -1}]}',
            '{"rules": [{"id": 1, "type": "sla_breach", "max_ms": 100, "consecutive_days": 2}]}',
            '{"rules": [{"id": 2, "type": "pct_spike", "window_days": 0, "increase_pct": 50, "min_baseline_ms": 10}]}',
            '{"rules": [{"id": 2, "type": "pct_spike", "window_days": 3, "increase_pct": 0, "min_baseline_ms": 10}]}',
            '{"rules": [{"id": 2, "type": "pct_spike", "window_days": 3, "increase_pct": 50, "min_baseline_ms": -1}]}',
            '{"rules": [{"id": 3, "type": "error_budget_burn", "window_days": 3, "max_avg_error_rate": 1.1}]}',
            '{"rules": [{"id": 3, "type": "error_budget_burn", "window_days": 3, "max_avg_error_rate": -0.1}]}',
            '{"rules": [{"id": 4, "type": "p95_volatility", "window_days": 1.5, "max_range_ms": 10}]}',
            '{"rules": [{"id": 4, "type": "p95_volatility", "window_days": 3, "max_range_ms": -5}]}',
        ]
        for cfg in invalid_configs:
            with self.subTest(cfg=cfg):
                with self.assertRaises(ValidationError):
                    parse_rules_json(cfg)


if __name__ == "__main__":
    unittest.main()
