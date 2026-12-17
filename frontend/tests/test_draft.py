from datetime import datetime, timedelta, timezone

import pytest

from app.services.draft import (
    PICK_TIMER_SECONDS,
    color_for_team,
    compute_draft_countdown,
    compute_seconds_remaining,
    format_draft_scheduled_at_local,
    get_turn_started_at,
    is_pick_expired,
    logo_url_for_team,
    parse_draft_scheduled_at,
    secondary_color_for_team,
    tertiary_color_for_team,
    validate_draft_order,
)


def test_validate_draft_order_accepts_a_clean_permutation():
    validate_draft_order(["A", "B", "C"], {"A", "B", "C"})  # no exception


def test_validate_draft_order_rejects_duplicates():
    with pytest.raises(ValueError):
        validate_draft_order(["A", "A", "B"], {"A", "B"})


def test_validate_draft_order_rejects_missing_participant():
    with pytest.raises(ValueError):
        validate_draft_order(["A"], {"A", "B"})


def test_validate_draft_order_rejects_unknown_participant():
    with pytest.raises(ValueError):
        validate_draft_order(["A", "Z"], {"A", "B"})


def test_validate_draft_order_rejects_empty():
    with pytest.raises(ValueError):
        validate_draft_order([], {"A"})


def test_logo_url_for_known_team():
    assert logo_url_for_team("Ferrari") == "/static/img/constructors/2026ferrarilogo.svg"
    assert logo_url_for_team("Alpine F1 Team") == "/static/img/constructors/2026alpinelogo.svg"


def test_logo_url_for_unknown_team_is_none():
    assert logo_url_for_team("Some New Team") is None


def test_color_for_known_team():
    assert color_for_team("Ferrari") == "#E8002D"
    assert color_for_team("Red Bull Racing") == "#3671C6"


def test_color_for_unknown_team_is_none():
    assert color_for_team("Some New Team") is None


def test_secondary_color_for_known_team():
    assert secondary_color_for_team("Ferrari") == "#5C0012"
    assert secondary_color_for_team("Red Bull Racing") == "#142948"
    # Distinct from the primary color for every team, or the whole point
    # (telling the top scorer's bar apart from the rest) falls flat.
    from app.services.draft import CONSTRUCTOR_COLORS, CONSTRUCTOR_SECONDARY_COLORS

    for team, primary in CONSTRUCTOR_COLORS.items():
        assert CONSTRUCTOR_SECONDARY_COLORS[team] != primary


def test_secondary_color_for_unknown_team_is_none():
    assert secondary_color_for_team("Some New Team") is None


def test_tertiary_color_for_known_team():
    assert tertiary_color_for_team("Red Bull Racing") == "#DC0000"


def test_tertiary_color_for_unknown_team_is_none():
    assert tertiary_color_for_team("Some New Team") is None


def test_all_three_tiers_distinct_per_team():
    from app.services.draft import (
        CONSTRUCTOR_COLORS,
        CONSTRUCTOR_SECONDARY_COLORS,
        CONSTRUCTOR_TERTIARY_COLORS,
    )

    for team, primary in CONSTRUCTOR_COLORS.items():
        secondary = CONSTRUCTOR_SECONDARY_COLORS[team]
        tertiary = CONSTRUCTOR_TERTIARY_COLORS[team]
        assert len({primary, secondary, tertiary}) == 3


def test_compute_seconds_remaining_counts_down():
    started = datetime(2026, 1, 1, tzinfo=timezone.utc)
    now = started + timedelta(seconds=10)
    assert compute_seconds_remaining(started, now) == PICK_TIMER_SECONDS - 10


def test_compute_seconds_remaining_floors_at_zero():
    started = datetime(2026, 1, 1, tzinfo=timezone.utc)
    now = started + timedelta(seconds=PICK_TIMER_SECONDS + 45)
    assert compute_seconds_remaining(started, now) == 0.0


def test_is_pick_expired_false_before_timer_elapses():
    started = datetime(2026, 1, 1, tzinfo=timezone.utc)
    now = started + timedelta(seconds=PICK_TIMER_SECONDS - 1)
    assert is_pick_expired(started, now) is False


def test_is_pick_expired_true_once_timer_elapses():
    started = datetime(2026, 1, 1, tzinfo=timezone.utc)
    now = started + timedelta(seconds=PICK_TIMER_SECONDS)
    assert is_pick_expired(started, now) is True


def test_get_turn_started_at_uses_launched_at_before_any_picks():
    state = {"launched_at": "2026-01-01T12:00:00+00:00"}
    assert get_turn_started_at(state, []) == datetime(
        2026, 1, 1, 12, 0, 0, tzinfo=timezone.utc
    )


def test_get_turn_started_at_uses_most_recent_pick():
    state = {"launched_at": "2026-01-01T12:00:00+00:00"}
    picks = [
        {"picked_at": "2026-01-01T12:00:05+00:00"},
        {"picked_at": "2026-01-01T12:00:40+00:00"},
    ]
    assert get_turn_started_at(state, picks) == datetime(
        2026, 1, 1, 12, 0, 40, tzinfo=timezone.utc
    )


def test_get_turn_started_at_offsets_first_pick_by_intro_seconds():
    state = {"launched_at": "2026-01-01T12:00:00+00:00"}
    assert get_turn_started_at(state, [], intro_seconds=60) == datetime(
        2026, 1, 1, 12, 1, 0, tzinfo=timezone.utc
    )


def test_get_turn_started_at_ignores_intro_seconds_once_picks_exist():
    state = {"launched_at": "2026-01-01T12:00:00+00:00"}
    picks = [{"picked_at": "2026-01-01T12:00:05+00:00"}]
    assert get_turn_started_at(state, picks, intro_seconds=60) == datetime(
        2026, 1, 1, 12, 0, 5, tzinfo=timezone.utc
    )


def test_get_turn_started_at_offsets_by_celebration_seconds():
    state = {"launched_at": "2026-01-01T12:00:00+00:00"}
    picks = [{"picked_at": "2026-01-01T12:00:05+00:00"}]
    assert get_turn_started_at(state, picks, celebration_seconds=8) == datetime(
        2026, 1, 1, 12, 0, 13, tzinfo=timezone.utc
    )


def test_compute_draft_countdown_breaks_down_days_hours_minutes():
    now = datetime(2026, 1, 1, tzinfo=timezone.utc)
    scheduled_at = now + timedelta(days=2, hours=3, minutes=25)
    assert compute_draft_countdown(scheduled_at, now) == {
        "total_seconds": (2 * 86400) + (3 * 3600) + (25 * 60),
        "days": 2,
        "hours": 3,
        "minutes": 25,
    }


def test_compute_draft_countdown_under_a_day():
    now = datetime(2026, 1, 1, tzinfo=timezone.utc)
    scheduled_at = now + timedelta(hours=5, minutes=10)
    countdown = compute_draft_countdown(scheduled_at, now)
    assert countdown["days"] == 0
    assert countdown["hours"] == 5
    assert countdown["minutes"] == 10


def test_compute_draft_countdown_clamps_at_zero_once_passed():
    now = datetime(2026, 1, 1, tzinfo=timezone.utc)
    scheduled_at = now - timedelta(hours=1)
    assert compute_draft_countdown(scheduled_at, now) == {
        "total_seconds": 0,
        "days": 0,
        "hours": 0,
        "minutes": 0,
    }


def test_parse_draft_scheduled_at_converts_eastern_to_utc():
    # Mid-January — solidly outside any DST transition window, so EST
    # (UTC-5) applies unambiguously.
    assert parse_draft_scheduled_at("2026-01-15T19:00") == "2026-01-16T00:00:00+00:00"


def test_format_draft_scheduled_at_local_round_trips_parse():
    local_value = "2026-01-15T19:00"
    assert format_draft_scheduled_at_local(parse_draft_scheduled_at(local_value)) == local_value
