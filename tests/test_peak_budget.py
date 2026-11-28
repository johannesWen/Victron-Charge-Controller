"""Fixed quarter-hour demand accounting with simulated meter reports."""

from datetime import UTC, datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import pytest

from custom_components.victron_charge_control.peak_budget import PeakBudget

START = datetime(2026, 11, 3, 12, tzinfo=UTC)
LIMIT = 4000


def stamp(seconds):
    return START + timedelta(seconds=seconds)


@pytest.fixture
def budget():
    return PeakBudget(max_sample_age=timedelta(minutes=2))


def test_first_reading_and_quiet_minutes_allow_assistance(budget):
    budget.observe_power(START, 6000)
    assert 6000 - budget.allowance(START, LIMIT) == 2000

    budget.observe_power(START, 2000)
    for seconds in (75, 133, 240, 333, 411, 500):
        budget.observe_power(stamp(seconds), 2000)
    budget.observe_power(stamp(600), 10000)
    assert budget.allowance(stamp(600), LIMIT) == pytest.approx(8000)
    assert 10000 - budget.allowance(stamp(600), LIMIT) == pytest.approx(2000)

    budget.observe_power(stamp(600), 8000)
    assert budget.allowance(stamp(660), LIMIT) == pytest.approx(8000)


def test_exhausted_one_kwh_budget_rolls_over(budget):
    for seconds in range(0, 601, 120):
        budget.observe_power(stamp(seconds), 6000)
    assert budget.allowance(stamp(600), LIMIT) == 0
    for seconds in (720, 840):
        budget.observe_power(stamp(seconds), 6000)
    assert budget.allowance(stamp(900), LIMIT) == LIMIT


def test_short_burst_counts_until_next_report_and_queries_do_not_commit_usage(budget):
    budget.observe_power(START, 6000)
    assert budget.allowance(stamp(120), LIMIT) == pytest.approx(800 / (780 / 3600))
    budget.observe_power(stamp(60), 1200)
    assert budget.allowance(stamp(120), LIMIT) == pytest.approx(880 / (780 / 3600))


def test_export_earns_no_credit_for_later_import(budget):
    for seconds in (0, 120, 240):
        budget.observe_power(stamp(seconds), -6000)
    budget.observe_power(stamp(300), 6000)
    assert budget.allowance(stamp(300), LIMIT) == pytest.approx(6000)
    for seconds in (420, 540, 600):
        budget.observe_power(stamp(seconds), 6000)
    assert budget.allowance(stamp(600), LIMIT) == pytest.approx(6000)


@pytest.mark.parametrize("first_report", [845, 0])
def test_quarter_crossing_counts_only_post_boundary_import_when_covered(budget, first_report):
    budget.observe_power(stamp(first_report), 2000)
    budget.observe_power(stamp(930), 6000)
    expected = (1000 - 2000 * 30 / 3600) / (870 / 3600) if first_report == 845 else LIMIT
    assert budget.allowance(stamp(930), LIMIT) == pytest.approx(expected)


@pytest.mark.parametrize(
    ("month", "day", "before_hour", "after_hour", "after_fold"),
    [(3, 29, 1, 3, 0), (10, 25, 2, 2, 1)],
)
def test_elapsed_time_across_dst_boundary(budget, month, day, before_hour, after_hour, after_fold):
    meter_tz = ZoneInfo("Europe/Vienna")
    before = datetime(2026, month, day, before_hour, 59, 30, tzinfo=meter_tz)
    after = datetime(2026, month, day, after_hour, 0, 30, fold=after_fold, tzinfo=meter_tz)
    budget.observe_power(before, 2000)
    budget.observe_power(after, 6000)
    assert budget.allowance(after, LIMIT) == pytest.approx((1000 - 2000 * 30 / 3600) / (870 / 3600))


def test_clock_quarters_follow_meter_timezone(budget):
    meter_tz = timezone(timedelta(hours=5, minutes=40))
    boundary = datetime(2026, 11, 3, 12, 15, tzinfo=meter_tz)
    budget.observe_power(boundary, 2000)
    assert budget.allowance(boundary + timedelta(minutes=1), LIMIT) == pytest.approx(29000 / 7)


def test_midquarter_without_history_uses_limit_until_next_boundary(budget):
    for seconds in range(360, 841, 120):
        budget.observe_power(stamp(seconds), 2000)
        assert budget.allowance(stamp(seconds), LIMIT) == LIMIT
    budget.observe_power(stamp(900), 2000)
    assert budget.allowance(stamp(960), LIMIT) == pytest.approx(29000 / 7)


def test_replays_and_expiry_cannot_create_headroom(budget):
    assert budget.allowance(START, LIMIT) is None
    budget.observe_power(START, 0)
    assert budget.allowance(stamp(120), LIMIT) == pytest.approx(60000 / 13)
    budget.observe_power(START, 0)
    assert budget.allowance(stamp(121), LIMIT) is None
    budget.observe_power(stamp(150), 6000)
    budget.observe_power(stamp(140), 0)
    assert budget.allowance(stamp(149), LIMIT) is None
    assert budget.allowance(stamp(150), LIMIT) == LIMIT
    assert budget.allowance(stamp(271), LIMIT) is None


def test_invalid_power_gap_with_observations_more_frequent_than_expiry(budget):
    budget.observe_power(START, 1000)
    budget.observe_power(stamp(30), float("nan"))
    assert budget.allowance(stamp(30), LIMIT) is None
    budget.observe_power(stamp(60), 1000)
    assert budget.allowance(stamp(60), LIMIT) == LIMIT


def test_same_timestamp_correction_preserves_history_and_anchor(budget):
    budget.observe_power(START, 2000)
    budget.observe_import(START, 10000)
    budget.observe_power(stamp(60), None)
    assert budget.allowance(stamp(60), LIMIT) is None
    budget.observe_power(stamp(60), 4000)
    assert budget.allowance(stamp(60), LIMIT) == pytest.approx(29000 / 7)
    assert budget.allowance(stamp(120), LIMIT) == pytest.approx(54000 / 13)
    budget.observe_power(stamp(300), 6000)
    budget.observe_import(stamp(300), 10500)
    assert budget.allowance(stamp(300), LIMIT) == pytest.approx(3000)


def test_counter_replaces_overlapping_power_and_can_recover_a_gap(budget):
    budget.observe_power(START, 2000)
    budget.observe_import(stamp(60), 5000)
    budget.observe_power(stamp(120), 2000)
    budget.observe_import(stamp(120), 5100)
    assert budget.allowance(stamp(120), LIMIT) == pytest.approx(4000)

    budget.observe_import(stamp(300), 5500)
    assert budget.allowance(stamp(300), LIMIT) is None
    budget.observe_power(stamp(300), 2000)
    assert budget.allowance(stamp(300), LIMIT) == pytest.approx(2800)


def test_cross_quarter_delta_cannot_cover_unknown_part_of_new_quarter(budget):
    budget.observe_import(START, 5000)
    budget.observe_import(stamp(930), 5700)
    budget.observe_power(stamp(930), 1000)
    budget.observe_import(stamp(960), 5720)
    assert budget.allowance(stamp(960), LIMIT) == LIMIT


def test_counter_can_reanchor_exactly_at_boundary(budget):
    budget.observe_import(START, 5000)
    budget.observe_import(stamp(900), 5700)
    budget.observe_power(stamp(1200), 2000)
    budget.observe_import(stamp(1200), 6400)
    assert budget.allowance(stamp(1200), LIMIT) == pytest.approx(1800)


@pytest.mark.parametrize("bad_total", [None, -1, 5, float("inf")])
def test_reset_or_invalid_counter_cannot_recover_unknown_usage(budget, bad_total):
    budget.observe_import(START, 5000)
    budget.observe_import(stamp(300), bad_total)
    budget.observe_power(stamp(360), 1000)
    budget.observe_import(stamp(360), 6000)
    assert budget.allowance(stamp(360), LIMIT) == LIMIT


def test_counter_reset_reanchors_with_complete_power_history(budget):
    budget.observe_import(START, 10000)
    budget.observe_power(START, 2000)
    budget.observe_import(stamp(60), 0)
    assert budget.allowance(stamp(60), LIMIT) == pytest.approx(29000 / 7)
    budget.observe_power(stamp(300), 4000)
    budget.observe_import(stamp(300), 300)
    assert budget.allowance(stamp(300), LIMIT) == pytest.approx(4000)


def test_same_timestamp_counter_duplicates_and_conflicts(budget):
    budget.observe_import(START, 10000)
    budget.observe_power(START, 2000)
    budget.observe_import(stamp(60), 10600)
    budget.observe_import(stamp(60), 10600)
    budget.observe_import(stamp(30), 20000)
    assert budget.allowance(stamp(60), LIMIT) == pytest.approx(12000 / 7)
    budget.observe_import(stamp(60), 10000)
    budget.observe_import(stamp(60), 10600)
    assert budget.allowance(stamp(60), LIMIT) == pytest.approx(29000 / 7)
    budget.observe_power(stamp(300), 4000)
    budget.observe_import(stamp(300), 11000)
    assert budget.allowance(stamp(300), LIMIT) == LIMIT


def test_same_timestamp_conflict_cannot_recover_missing_power_history(budget):
    budget.observe_import(START, 5000)
    budget.observe_power(stamp(300), 4000)
    budget.observe_import(stamp(300), 5800)
    assert budget.allowance(stamp(300), LIMIT) == pytest.approx(1200)
    budget.observe_import(stamp(300), 5100)
    assert budget.allowance(stamp(300), LIMIT) == LIMIT


def test_explicit_counter_reset_preserves_usage_and_accepts_new_baseline(budget):
    budget.observe_power(START, 2000)
    budget.observe_import(START, 10000)
    budget.observe_import(stamp(60), 10400)
    budget.reset_import_anchor()
    budget.observe_import(stamp(60), 20000)
    assert budget.allowance(stamp(60), LIMIT) == pytest.approx(18000 / 7)

    budget.observe_import(stamp(120), 20100)
    assert budget.allowance(stamp(120), LIMIT) == pytest.approx(30000 / 13)


def test_explicit_counter_reset_forgets_disputed_timestamp(budget):
    budget.observe_power(START, 2000)
    budget.observe_import(START, 10000)
    budget.observe_import(stamp(60), 10600)
    budget.observe_import(stamp(60), 10000)
    budget.reset_import_anchor()
    budget.observe_import(stamp(60), 20000)

    budget.observe_power(stamp(300), 4000)
    budget.observe_import(stamp(300), 20500)
    assert budget.allowance(stamp(300), LIMIT) == pytest.approx(2800)


def test_explicit_counter_reset_cannot_fill_a_gap(budget):
    budget.observe_power(START, 2000)
    budget.observe_import(START, 5000)
    budget.observe_power(stamp(300), 4000)
    budget.reset_import_anchor()
    budget.observe_import(stamp(300), 6000)
    budget.observe_import(stamp(360), 6100)
    assert budget.allowance(stamp(360), LIMIT) == LIMIT


def test_flat_counter_keeps_exhausted_power_budget(budget):
    for seconds in range(0, 601, 60):
        budget.observe_power(stamp(seconds), 6000)
        budget.observe_import(stamp(seconds), 100000)
    assert budget.allowance(stamp(600), LIMIT) == 0


def test_delayed_counter_catchup_neither_erases_nor_duplicates_power_usage(budget):
    budget.observe_power(START, 6000)
    budget.observe_import(START, 100000)
    budget.observe_import(stamp(60), 100000)
    budget.observe_power(stamp(120), 0)
    budget.observe_import(stamp(120), 100100)
    assert budget.allowance(stamp(120), LIMIT) == pytest.approx(800 / (780 / 3600))

    budget.observe_import(stamp(180), 100200)
    assert budget.allowance(stamp(180), LIMIT) == pytest.approx(LIMIT)


def test_counter_must_explain_more_than_known_power_to_recover_gap(budget):
    budget.observe_power(START, 2000)
    budget.observe_import(START, 100000)
    budget.observe_power(stamp(60), 2000)
    budget.observe_power(stamp(240), 2000)
    budget.observe_import(stamp(240), 100000)
    assert budget.allowance(stamp(240), LIMIT) == LIMIT

    budget.observe_import(stamp(300), 100030)
    assert budget.allowance(stamp(300), LIMIT) == LIMIT

    budget.observe_power(stamp(360), 2000)
    budget.observe_import(stamp(360), 100520)
    assert budget.allowance(stamp(360), LIMIT) == pytest.approx(3200)

    budget.observe_import(stamp(420), 100520)
    assert budget.allowance(stamp(420), LIMIT) == pytest.approx(3350)


def test_late_fresh_power_preserves_conservative_allowance(budget):
    budget.observe_power(START, 2000)
    budget.observe_import(START, 100000)
    budget.observe_import(stamp(180), 100000)
    assert budget.allowance(stamp(180), LIMIT) is None

    budget.observe_power(stamp(160), 7000)
    assert budget.allowance(stamp(180), LIMIT) == LIMIT
    assert budget.allowance(stamp(280), LIMIT) == LIMIT
    assert budget.allowance(stamp(281), LIMIT) is None


def test_exhausted_budget_stays_at_zero_after_meter_loss(budget):
    budget.observe_import(START, 100000)
    for seconds in range(0, 601, 120):
        budget.observe_power(stamp(seconds), 6000)
    budget.observe_import(stamp(600), 101000)
    assert budget.allowance(stamp(600), LIMIT) == 0

    budget.observe_power(stamp(620), None)
    budget.observe_import(stamp(620), None)
    assert budget.allowance(stamp(620), LIMIT) is None
    budget.observe_power(stamp(640), 7000)
    assert budget.allowance(stamp(640), LIMIT) == 0

    budget.observe_power(stamp(900), 6000)
    assert budget.allowance(stamp(900), LIMIT) == LIMIT


def test_gap_preserves_partial_usage_and_overlapping_counter_increments_count_once(budget):
    budget.observe_import(START, 100000)
    for seconds in range(0, 600, 120):
        budget.observe_power(stamp(seconds), 5400)
    budget.observe_power(stamp(600), 0)
    budget.observe_import(stamp(600), 100900)

    budget.observe_power(stamp(620), None)
    budget.observe_power(stamp(640), 1800)
    assert budget.allowance(stamp(640), LIMIT) == pytest.approx(18000 / 13)

    budget.observe_power(stamp(700), 1800)
    budget.observe_import(stamp(700), 100930)
    assert budget.allowance(stamp(700), LIMIT) == pytest.approx(1260)

    budget.observe_import(stamp(720), 100955)
    assert budget.allowance(stamp(720), LIMIT) == pytest.approx(900)
