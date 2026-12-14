"""Unit tests for all four monitoring rule types and their edge cases."""

from datetime import date, timedelta
import unittest

from monitor.rules import (
    evaluate_error_budget_burn,
    evaluate_p95_volatility,
    evaluate_pct_spike,
    evaluate_sla_breach,
)
from monitor.validator import Observation


def make_series(
    rows: list[tuple[int, float, float]],
    *,
    endpoint: str = "/v1/payments",
    start_date: date = date(2026, 9, 1),
) -> tuple[dict[date, Observation], list[date]]:
    """Build (obs_by_date, sorted_dates) from (day_offset, p95_ms, error_rate) tuples."""
    obs_by_date: dict[date, Observation] = {}
    for offset, p95_ms, error_rate in rows:
        d = start_date + timedelta(days=offset)
        obs_by_date[d] = Observation(
            date=d, endpoint=endpoint, p95_ms=p95_ms, error_rate=error_rate
        )
    return obs_by_date, sorted(obs_by_date.keys())


class TestSlaBreachRule(unittest.TestCase):
    """Tests for sla_breach rule."""

    def test_triggers_on_consecutive_days_and_suppresses_continuation(self) -> None:
        rule = {
            "id": 1,
            "type": "sla_breach",
            "max_ms": 300,
            "consecutive_days": 2,
            "cooldown_days": 0,
        }
        obs, dates = make_series([
            (0, 290, 0.01),
            (1, 301, 0.01),
            (2, 305, 0.01),
            (3, 350, 0.01),
            (4, 400, 0.01),
        ])
        alerts = evaluate_sla_breach(rule, obs, dates)
        self.assertEqual([a.date for a in alerts], [date(2026, 9, 3)])
        self.assertEqual(alerts[0].message, "sla_breach > 300ms (2d)")

    def test_boundary_equal_to_max_ms_does_not_breach(self) -> None:
        rule = {
            "id": 1,
            "type": "sla_breach",
            "max_ms": 300,
            "consecutive_days": 2,
            "cooldown_days": 0,
        }
        obs, dates = make_series([
            (0, 300, 0.01),
            (1, 300, 0.01),
            (2, 301, 0.01),
            (3, 300, 0.01),
        ])
        self.assertEqual(evaluate_sla_breach(rule, obs, dates), [])

    def test_missing_calendar_day_breaks_consecutive_streak(self) -> None:
        rule = {
            "id": 1,
            "type": "sla_breach",
            "max_ms": 300,
            "consecutive_days": 2,
            "cooldown_days": 0,
        }
        # Day 0 and Day 2 breach, Day 1 is missing -> never 2 consecutive calendar days
        obs, dates = make_series([
            (0, 350, 0.01),
            (2, 350, 0.01),
            (4, 350, 0.01),
        ])
        self.assertEqual(evaluate_sla_breach(rule, obs, dates), [])

    def test_cooldown_and_recovery_reentry(self) -> None:
        rule = {
            "id": 1,
            "type": "sla_breach",
            "max_ms": 300,
            "consecutive_days": 2,
            "cooldown_days": 4,
        }
        obs, dates = make_series([
            (0, 310, 0.01),  # Sep 1: streak 1
            (1, 320, 0.01),  # Sep 2: streak 2 -> fires! last_alert=Sep 2
            (2, 200, 0.01),  # Sep 3: recover
            (3, 330, 0.01),  # Sep 4: streak 1
            (4, 340, 0.01),  # Sep 5: streak 2, elapsed=3 < 4 (blocked by cooldown)
            (5, 250, 0.01),  # Sep 6: recover
            (6, 350, 0.01),  # Sep 7: streak 1
            (7, 360, 0.01),  # Sep 8: streak 2, elapsed=6 >= 4 -> fires!
        ])
        alerts = evaluate_sla_breach(rule, obs, dates)
        self.assertEqual(
            [a.date for a in alerts],
            [date(2026, 9, 2), date(2026, 9, 8)],
        )

    def test_ongoing_breach_fires_once_cooldown_elapses(self) -> None:
        rule = {
            "id": 1,
            "type": "sla_breach",
            "max_ms": 300,
            "consecutive_days": 2,
            "cooldown_days": 4,
        }
        obs, dates = make_series([
            (0, 310, 0.01),  # Sep 1
            (1, 320, 0.01),  # Sep 2 -> fires!
            (2, 200, 0.01),  # Sep 3 -> recover
            (3, 330, 0.01),  # Sep 4 -> streak 1
            (4, 340, 0.01),  # Sep 5 -> streak 2, elapsed=3 < 4 (cooldown)
            (5, 350, 0.01),  # Sep 6 -> streak 3, elapsed=4 >= 4 -> fires!
            (6, 360, 0.01),  # Sep 7 -> continues, already alerted for this breach
        ])
        alerts = evaluate_sla_breach(rule, obs, dates)
        self.assertEqual(
            [a.date for a in alerts],
            [date(2026, 9, 2), date(2026, 9, 6)],
        )

    def test_insufficient_data(self) -> None:
        rule = {
            "id": 1,
            "type": "sla_breach",
            "max_ms": 300,
            "consecutive_days": 3,
            "cooldown_days": 0,
        }
        obs, dates = make_series([(0, 400, 0.01), (1, 400, 0.01)])
        self.assertEqual(evaluate_sla_breach(rule, obs, dates), [])

    def test_cooldown_exact_boundary(self) -> None:
        rule = {
            "id": 1,
            "type": "sla_breach",
            "max_ms": 300,
            "consecutive_days": 2,
            "cooldown_days": 3,
        }
        obs, dates = make_series([
            (0, 310, 0.01),  # Sep 1: streak 1
            (1, 320, 0.01),  # Sep 2: streak 2 -> fires! last_alert=Sep 2
            (2, 200, 0.01),  # Sep 3: recover
            (3, 310, 0.01),  # Sep 4: streak 1
            (4, 320, 0.01),  # Sep 5: streak 2, elapsed=(Sep 5 - Sep 2)=3 >= 3 -> fires!
        ])
        alerts = evaluate_sla_breach(rule, obs, dates)
        self.assertEqual(
            [a.date for a in alerts],
            [date(2026, 9, 2), date(2026, 9, 5)],
        )

        # With cooldown_days=4, Sep 5 (elapsed=3) is blocked; recovering Sep 6 suppresses alert.
        rule_longer = dict(rule, cooldown_days=4)
        obs_blocked, dates_blocked = make_series([
            (0, 310, 0.01),
            (1, 320, 0.01),  # Sep 2: fires
            (2, 200, 0.01),  # Sep 3: recover
            (3, 310, 0.01),
            (4, 320, 0.01),  # Sep 5: elapsed=3 < 4 (blocked)
            (5, 200, 0.01),  # Sep 6: recover before cooldown ends
        ])
        self.assertEqual(
            [a.date for a in evaluate_sla_breach(rule_longer, obs_blocked, dates_blocked)],
            [date(2026, 9, 2)],
        )


class TestPctSpikeRule(unittest.TestCase):
    """Tests for pct_spike rule."""

    def test_excludes_today_from_baseline_and_fires_first_day_only(self) -> None:
        rule = {
            "id": 2,
            "type": "pct_spike",
            "window_days": 3,
            "increase_pct": 50,
            "min_baseline_ms": 100,
        }
        obs, dates = make_series([
            (0, 100, 0.01),
            (1, 100, 0.01),
            (2, 100, 0.01),
            (3, 200, 0.01),  # baseline=100, +100% -> fires!
            (4, 200, 0.01),  # baseline=(100+100+200)/3=133.33, +50% -> still in spike, no refire
            (5, 200, 0.01),  # baseline=(100+200+200)/3=166.67, +20% -> ends spike
            (6, 400, 0.01),  # baseline=(200+200+200)/3=200, +100% -> new spike episode, fires!
        ])
        alerts = evaluate_pct_spike(rule, obs, dates)
        self.assertEqual(
            [a.date for a in alerts],
            [date(2026, 9, 4), date(2026, 9, 7)],
        )

    def test_exact_percentage_and_min_baseline_boundaries(self) -> None:
        rule = {
            "id": 2,
            "type": "pct_spike",
            "window_days": 2,
            "increase_pct": 50,
            "min_baseline_ms": 100,
        }
        # Baseline == 100 (exact min_baseline_ms), today == 150 (exact +50%) -> fires!
        obs, dates = make_series([
            (0, 100, 0.01),
            (1, 100, 0.01),
            (2, 150, 0.01),
        ])
        alerts = evaluate_pct_spike(rule, obs, dates)
        self.assertEqual([a.date for a in alerts], [date(2026, 9, 3)])

        # Baseline < min_baseline_ms -> does not fire even on huge pct jump
        obs_low, dates_low = make_series([
            (0, 99, 0.01),
            (1, 99, 0.01),
            (2, 500, 0.01),
        ])
        self.assertEqual(evaluate_pct_spike(rule, obs_low, dates_low), [])

        # Just below increase_pct -> does not fire
        obs_under, dates_under = make_series([
            (0, 100, 0.01),
            (1, 100, 0.01),
            (2, 149.9, 0.01),
        ])
        self.assertEqual(evaluate_pct_spike(rule, obs_under, dates_under), [])

    def test_missing_day_invalidates_baseline_window(self) -> None:
        rule = {
            "id": 2,
            "type": "pct_spike",
            "window_days": 3,
            "increase_pct": 50,
            "min_baseline_ms": 50,
        }
        obs, dates = make_series([
            (0, 100, 0.01),
            (1, 100, 0.01),
            # Day 2 missing
            (3, 500, 0.01),
        ])
        self.assertEqual(evaluate_pct_spike(rule, obs, dates), [])


class TestErrorBudgetBurnRule(unittest.TestCase):
    """Tests for error_budget_burn rule."""

    def test_threshold_crossing_and_boundary(self) -> None:
        rule = {
            "id": 3,
            "type": "error_budget_burn",
            "window_days": 3,
            "max_avg_error_rate": 0.05,
        }
        obs, dates = make_series([
            (0, 100, 0.05),
            (1, 100, 0.05),
            (2, 100, 0.05),  # avg == 0.05 (not > 0.05) -> no fire
            (3, 100, 0.08),  # avg == (0.05+0.05+0.08)/3 = 0.06 > 0.05 -> fires!
            (4, 100, 0.08),  # avg == 0.07 > 0.05 -> continues, no refire
            (5, 100, 0.00),  # avg == (0.08+0.08+0.00)/3 = 0.0533 > 0.05 -> continues
            (6, 100, 0.00),  # avg == (0.08+0.00+0.00)/3 = 0.0267 <= 0.05 -> drops below
            (7, 100, 0.15),  # avg == 0.05 (exact boundary) -> no fire
            (8, 100, 0.06),  # avg == (0.00+0.15+0.06)/3 = 0.07 > 0.05 -> crosses above, fires!
        ])
        alerts = evaluate_error_budget_burn(rule, obs, dates)
        self.assertEqual(
            [a.date for a in alerts],
            [date(2026, 9, 4), date(2026, 9, 9)],
        )

    def test_already_high_first_window_does_not_fire_as_crossing(self) -> None:
        rule = {
            "id": 3,
            "type": "error_budget_burn",
            "window_days": 2,
            "max_avg_error_rate": 0.05,
        }
        # First valid window [Sep 1, Sep 2] is already above 0.05 -> no crossing.
        obs, dates = make_series([
            (0, 100, 0.10),
            (1, 100, 0.10),  # first valid 2-day window (0.10 > 0.05), no prior valid window
            (2, 100, 0.10),  # remains above -> no fire
            (3, 100, 0.00),  # avg = 0.05 <= 0.05 -> recovers at/below threshold
            (4, 100, 0.10),  # avg = 0.05 <= 0.05
            (5, 100, 0.10),  # avg = 0.10 > 0.05 -> true crossing after recovery -> fires!
        ])
        alerts = evaluate_error_budget_burn(rule, obs, dates)
        self.assertEqual([a.date for a in alerts], [date(2026, 9, 6)])

    def test_missing_day_invalidates_window(self) -> None:
        rule = {
            "id": 3,
            "type": "error_budget_burn",
            "window_days": 3,
            "max_avg_error_rate": 0.05,
        }
        obs, dates = make_series([
            (0, 100, 0.20),
            (1, 100, 0.20),
            # Day 2 missing -> breaks continuity; next valid window [3,4,5] has no prior valid window
            (3, 100, 0.20),
            (4, 100, 0.20),
            (5, 100, 0.20),  # first valid window after gap (0.20 > 0.05), no crossing
            (6, 100, 0.00),  # avg = 0.1333 > 0.05
            (7, 100, 0.00),  # avg = 0.0667 > 0.05
            (8, 100, 0.00),  # avg = 0.00 <= 0.05 (valid window below threshold)
            (9, 100, 0.20),  # avg = 0.0667 > 0.05 -> crosses above -> fires!
        ])
        alerts = evaluate_error_budget_burn(rule, obs, dates)
        self.assertEqual([a.date for a in alerts], [date(2026, 9, 10)])


class TestP95VolatilityRule(unittest.TestCase):
    """Tests for p95_volatility rule."""

    def test_first_day_of_episode_and_recovery(self) -> None:
        rule = {
            "id": 4,
            "type": "p95_volatility",
            "window_days": 3,
            "max_range_ms": 100,
        }
        obs, dates = make_series([
            (0, 100, 0.01),
            (1, 150, 0.01),
            (2, 200, 0.01),  # range=100 (exact boundary, not > 100) -> no fire
            (3, 260, 0.01),  # [150,200,260] range=110 > 100 -> fires!
            (4, 270, 0.01),  # [200,260,270] range=70 <= 100 -> recovers
            (5, 100, 0.01),  # [260,270,100] range=170 > 100 -> new episode, fires!
            (6, 110, 0.01),  # [270,100,110] range=170 > 100 -> persists, no refire
        ])
        alerts = evaluate_p95_volatility(rule, obs, dates)
        self.assertEqual(
            [a.date for a in alerts],
            [date(2026, 9, 4), date(2026, 9, 6)],
        )

    def test_missing_day_prevents_window_evaluation(self) -> None:
        rule = {
            "id": 4,
            "type": "p95_volatility",
            "window_days": 3,
            "max_range_ms": 100,
        }
        obs, dates = make_series([
            (0, 100, 0.01),
            # Day 1 missing
            (2, 500, 0.01),
            (3, 500, 0.01),
        ])
        self.assertEqual(evaluate_p95_volatility(rule, obs, dates), [])


if __name__ == "__main__":
    unittest.main()
