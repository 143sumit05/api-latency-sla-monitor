"""Integration tests for the monitoring engine and CLI."""

from contextlib import redirect_stderr, redirect_stdout
from datetime import date
import io
import json
from pathlib import Path
import tempfile
import unittest

import alerts as cli
from monitor.engine import evaluate_alerts, run_monitor
from monitor.parser import parse_rules_json, parse_telemetry_csv
from monitor.rules import format_alert


class TestEngineAndCLI(unittest.TestCase):
    """Test multi-endpoint isolation, alert ordering, no-alert cases, and CLI."""

    def test_multiple_endpoints_evaluated_independently(self) -> None:
        # /v1/a has high latency on Sep 1; /v1/b has high latency on Sep 2.
        # Combined they would look like 2 consecutive days, independently neither breaches 2d.
        csv_text = (
            "date,endpoint,p95_ms,error_rate\n"
            "2026-09-01,/v1/a,400,0.01\n"
            "2026-09-02,/v1/a,100,0.01\n"
            "2026-09-01,/v1/b,100,0.01\n"
            "2026-09-02,/v1/b,400,0.01\n"
        )
        rules = parse_rules_json(
            '{"rules": [{"id": 1, "type": "sla_breach", "max_ms": 300, "consecutive_days": 2, "cooldown_days": 0}]}'
        )
        obs = parse_telemetry_csv(csv_text)
        self.assertEqual(evaluate_alerts(obs, rules), [])

    def test_multiple_alerts_same_day_ordered_by_date_then_rule_id(self) -> None:
        csv_text = (
            "date,endpoint,p95_ms,error_rate\n"
            "2026-08-31,/v1/payments,100,0.01\n"
            "2026-09-01,/v1/payments,100,0.01\n"
            "2026-09-02,/v1/payments,100,0.01\n"
            "2026-09-03,/v1/payments,400,0.20\n"
            "2026-09-04,/v1/payments,400,0.01\n"
        )
        # Put rules out of numeric ID order (10, 2, 1, 3) to verify numeric sorting by rule ID.
        rules = parse_rules_json(
            json.dumps(
                [
                    {
                        "id": 10,
                        "type": "p95_volatility",
                        "window_days": 3,
                        "max_range_ms": 150,
                    },
                    {
                        "id": 2,
                        "type": "pct_spike",
                        "window_days": 2,
                        "increase_pct": 50,
                        "min_baseline_ms": 50,
                    },
                    {
                        "id": 1,
                        "type": "sla_breach",
                        "max_ms": 300,
                        "consecutive_days": 2,
                        "cooldown_days": 0,
                    },
                    {
                        "id": 3,
                        "type": "error_budget_burn",
                        "window_days": 3,
                        "max_avg_error_rate": 0.05,
                    },
                ]
            )
        )
        obs = parse_telemetry_csv(csv_text)
        alerts = evaluate_alerts(obs, rules)
        self.assertEqual(
            [(a.date, a.rule_id) for a in alerts],
            [
                (date(2026, 9, 3), 2),
                (date(2026, 9, 3), 3),
                (date(2026, 9, 3), 10),
                (date(2026, 9, 4), 1),
            ],
        )

    def test_rules_operate_independently_without_state_interference(self) -> None:
        csv_text = (
            "date,endpoint,p95_ms,error_rate\n"
            "2026-09-01,/v1/payments,120,0.01\n"
            "2026-09-02,/v1/payments,310,0.02\n"
            "2026-09-03,/v1/payments,320,0.03\n"
            "2026-09-04,/v1/payments,340,0.04\n"
            "2026-09-05,/v1/payments,200,0.08\n"
            "2026-09-06,/v1/payments,210,0.07\n"
            "2026-09-07,/v1/payments,450,0.06\n"
            "2026-09-08,/v1/payments,460,0.01\n"
        )
        rules = parse_rules_json(
            json.dumps(
                [
                    {
                        "id": 1,
                        "type": "sla_breach",
                        "max_ms": 300,
                        "consecutive_days": 2,
                        "cooldown_days": 3,
                    },
                    {
                        "id": 2,
                        "type": "sla_breach",
                        "max_ms": 400,
                        "consecutive_days": 1,
                        "cooldown_days": 10,
                    },
                    {
                        "id": 3,
                        "type": "pct_spike",
                        "window_days": 3,
                        "increase_pct": 50,
                        "min_baseline_ms": 100,
                    },
                    {
                        "id": 4,
                        "type": "error_budget_burn",
                        "window_days": 3,
                        "max_avg_error_rate": 0.05,
                    },
                    {
                        "id": 5,
                        "type": "p95_volatility",
                        "window_days": 3,
                        "max_range_ms": 150,
                    },
                ]
            )
        )
        obs = parse_telemetry_csv(csv_text)
        combined = evaluate_alerts(obs, rules)
        individual_union = []
        for single_rule in rules:
            individual_union.extend(evaluate_alerts(obs, [single_rule]))
        individual_union.sort(key=lambda a: (a.date, a.rule_id, a.endpoint))
        self.assertEqual(combined, individual_union)

    def test_empty_telemetry_and_no_alert_scenarios(self) -> None:
        rules = parse_rules_json(
            '{"rules": [{"id": 1, "type": "sla_breach", "max_ms": 300, "consecutive_days": 2, "cooldown_days": 1}]}'
        )
        self.assertEqual(evaluate_alerts([], rules), [])

        healthy_obs = parse_telemetry_csv(
            "date,endpoint,p95_ms,error_rate\n"
            "2026-09-01,/v1/a,100,0.01\n"
            "2026-09-02,/v1/a,120,0.01\n"
        )
        self.assertEqual(evaluate_alerts(healthy_obs, rules), [])
        self.assertEqual(evaluate_alerts(healthy_obs, []), [])

    def test_alert_formatting_matches_specification(self) -> None:
        csv_text = (
            "date,endpoint,p95_ms,error_rate\n"
            "2026-09-02,/v1/payments,310,0.01\n"
            "2026-09-03,/v1/payments,320,0.01\n"
        )
        rules = parse_rules_json(
            '{"rules": [{"id": 1, "type": "sla_breach", "max_ms": 300, "consecutive_days": 2, "cooldown_days": 0}]}'
        )
        alerts = evaluate_alerts(parse_telemetry_csv(csv_text), rules)
        self.assertEqual(len(alerts), 1)
        self.assertEqual(
            format_alert(alerts[0]),
            "2026-09-03  1  /v1/payments  sla_breach > 300ms (2d)",
        )

    def test_cli_end_to_end_success_and_error(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            tmp = Path(tmpdir)
            csv_file = tmp / "telemetry.csv"
            rules_file = tmp / "rules.json"

            csv_file.write_text(
                "date,endpoint,p95_ms,error_rate\n"
                "2026-09-02,/v1/payments,310,0.01\n"
                "2026-09-03,/v1/payments,320,0.01\n",
                encoding="utf-8",
            )
            rules_file.write_text(
                '{"rules": [{"id": 1, "type": "sla_breach", "max_ms": 300, "consecutive_days": 2, "cooldown_days": 0}]}',
                encoding="utf-8",
            )

            stdout = io.StringIO()
            stderr = io.StringIO()
            with redirect_stdout(stdout), redirect_stderr(stderr):
                code = cli.main([str(csv_file), str(rules_file)])

            self.assertEqual(code, 0)
            self.assertEqual(stderr.getvalue(), "")
            self.assertEqual(
                stdout.getvalue().strip(),
                "2026-09-03  1  /v1/payments  sla_breach > 300ms (2d)",
            )

            # Empty telemetry produces no output and exits 0
            empty_csv = tmp / "empty.csv"
            empty_csv.write_text("", encoding="utf-8")
            stdout_empty = io.StringIO()
            with redirect_stdout(stdout_empty):
                code_empty = cli.main([str(empty_csv), str(rules_file)])
            self.assertEqual(code_empty, 0)
            self.assertEqual(stdout_empty.getvalue(), "")

            # Invalid input prints error to stderr and exits 1
            bad_rules = tmp / "bad_rules.json"
            bad_rules.write_text('{"rules": [{"id": 1, "type": "bad"}]}', encoding="utf-8")
            err_buf = io.StringIO()
            with redirect_stderr(err_buf):
                err_code = cli.main([str(csv_file), str(bad_rules)])
            self.assertEqual(err_code, 1)
            self.assertIn("Error:", err_buf.getvalue())

    def test_cli_end_to_end_with_top_level_json_array(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            tmp = Path(tmpdir)
            csv_file = tmp / "telemetry.csv"
            rules_file = tmp / "rules.json"

            csv_file.write_text(
                "date,endpoint,p95_ms,error_rate\n"
                "2026-09-02,/v1/payments,310,0.01\n"
                "2026-09-03,/v1/payments,320,0.01\n",
                encoding="utf-8",
            )
            rules_file.write_text(
                '[{"id": 1, "type": "sla_breach", "max_ms": 300, "consecutive_days": 2, "cooldown_days": 0}]',
                encoding="utf-8",
            )

            stdout = io.StringIO()
            stderr = io.StringIO()
            with redirect_stdout(stdout), redirect_stderr(stderr):
                code = cli.main([str(csv_file), str(rules_file)])

            self.assertEqual(code, 0)
            self.assertEqual(stderr.getvalue(), "")
            self.assertEqual(
                stdout.getvalue().strip(),
                "2026-09-03  1  /v1/payments  sla_breach > 300ms (2d)",
            )

    def test_rule_applies_only_to_its_endpoint(self) -> None:
        rules = parse_rules_json(
            '[{"id": "1", "endpoint": "/v1/payments", "type": "sla_breach", '
            '"max_ms": 300, "consecutive_days": 1, "cooldown_days": 0}]'
        )
        obs = parse_telemetry_csv(
            "date,endpoint,p95_ms,error_rate\n"
            "2026-09-01,/v1/orders,400,0.01\n"
            "2026-09-01,/v1/payments,100,0.01\n"
        )
        self.assertEqual(evaluate_alerts(obs, rules), [])

    def test_numeric_string_ids_sort_numerically(self) -> None:
        rule = '{{"id": "{}", "type": "sla_breach", "max_ms": 300, "consecutive_days": 1, "cooldown_days": 0}}'
        rules = parse_rules_json(f"[{rule.format(10)}, {rule.format(2)}]")
        obs = parse_telemetry_csv(
            "date,endpoint,p95_ms,error_rate\n2026-09-01,/v1/a,400,0.01\n"
        )
        self.assertEqual([a.rule_id for a in evaluate_alerts(obs, rules)], ["2", "10"])

    def test_brief_sample_output_is_reproduced_exactly(self) -> None:
        examples = Path(__file__).resolve().parent.parent / "examples"
        alerts = run_monitor(
            examples / "brief_telemetry.csv", examples / "brief_rules.json"
        )
        self.assertEqual(
            [format_alert(a) for a in alerts],
            [
                "2026-09-03  1  /v1/payments  sla_breach > 300ms (2d)",
                "2026-09-06  2  /v1/orders    pct_spike >= 25% (5d)",
                "2026-09-07  3  /v1/payments  error_budget_burn > 0.015 (7d)",
                "2026-09-09  4  /v1/orders    p95_volatility > 120ms (4d)",
            ],
        )

    def test_run_monitor_on_examples(self) -> None:
        root = Path(__file__).resolve().parent.parent
        alerts = run_monitor(
            root / "examples" / "telemetry.csv",
            root / "examples" / "rules.json",
        )
        self.assertGreater(len(alerts), 0)
        # Verify ordering invariant: non-decreasing (date, rule_id)
        keys = [(a.date, a.rule_id) for a in alerts]
        self.assertEqual(keys, sorted(keys))


if __name__ == "__main__":
    unittest.main()
