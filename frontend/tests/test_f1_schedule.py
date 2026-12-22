"""
_merge_schedule_with_results and its supporting pure helpers, tested
against hand-built schedule_rounds-shaped row dicts (same shape as a
row of the database table — see database/schema.sql) rather than a
live Supabase fetch. get_upcoming_races/get_season_timeline themselves
now call admin_client() (schedule_rounds has no public RLS policy, see
f1_schedule.py's module docstring) so aren't covered here — same
established pattern as the rest of this test suite only unit-testing
the pure logic behind a DB-backed entry point (e.g. test_standings.py
never calls get_sim_only_standings directly either); verified instead
via the running dev server.
"""

from datetime import date, datetime, timezone

from app.services.f1_schedule import (
    SIM_CONDITIONS,
    SIM_TEMPERATURE_F,
    _merge_schedule_with_results,
    _parse_lap_time_seconds,
    _sim_race_date,
    sim_race_laps,
)

# Rounds 1-3, shaped like a schedule_rounds row — reused across tests so
# round-keyed overrides (iracing_track, sim_temperature_f, ...) apply the
# same way they would for a real admin-entered row.
SCHEDULE = {
    1: {
        "round_number": 1,
        "race_name": "Australian Grand Prix",
        "circuit_name": "Albert Park Grand Prix Circuit",
        "locality": "Melbourne",
        "country": "Australia",
        "race_date": "2026-03-08",
        "race_time": "04:00:00",
        "f1_laps": 58,
        "iracing_track": "Phillip Island Circuit",
        "sim_race_date_override": None,
        "sim_laps_override": None,
        "sim_temperature_f": 72,
        "sim_conditions": "No rain",
        "sim_humidity": None,
        "sim_wind": None,
        "sim_rain_chance": None,
        "sim_track_water": None,
        "sim_race_canceled_reason": "Canceled — league hadn't started yet",
    },
    2: {
        "round_number": 2,
        "race_name": "Chinese Grand Prix",
        "circuit_name": "Shanghai International Circuit",
        "locality": "Shanghai",
        "country": "China",
        "race_date": "2026-03-22",
        "race_time": "07:00:00",
        "f1_laps": 56,
        "iracing_track": "Okayama International Circuit — Full Course",
        "sim_race_date_override": None,
        "sim_laps_override": None,
        "sim_temperature_f": 66,
        "sim_conditions": "No rain",
        "sim_humidity": None,
        "sim_wind": None,
        "sim_rain_chance": None,
        "sim_track_water": None,
        "sim_race_canceled_reason": None,
    },
    3: {
        "round_number": 3,
        "race_name": "Japanese Grand Prix",
        "circuit_name": "Suzuka Circuit",
        "locality": "Suzuka",
        "country": "Japan",
        "race_date": "2026-04-05",
        "race_time": "00:00:00",  # "some far-future rounds have no confirmed time yet"
        "f1_laps": None,
        "iracing_track": None,  # not yet assigned
        "sim_race_date_override": None,
        "sim_laps_override": 48,
        "sim_temperature_f": None,
        "sim_conditions": None,
        "sim_humidity": None,
        "sim_wind": None,
        "sim_rain_chance": None,
        "sim_track_water": None,
        "sim_race_canceled_reason": None,
    },
}


def test_merge_marks_past_next_and_future():
    now = datetime(2026, 3, 10, tzinfo=timezone.utc)  # after round 1, before 2 & 3

    races = _merge_schedule_with_results(SCHEDULE, now)
    by_round = {r["round_number"]: r for r in races}

    assert by_round[1]["is_past"] is True
    assert by_round[1]["is_next"] is False

    assert by_round[2]["is_past"] is False
    assert by_round[2]["is_next"] is True

    assert by_round[3]["is_past"] is False
    assert by_round[3]["is_next"] is False


def test_is_next_sim_race_decoupled_from_is_next():
    # Round 1 has a sim_race_canceled_reason in SCHEDULE (the league
    # started mid-season) — clear it so this test only exercises the
    # is_next/is_next_sim_race decoupling it's named for.
    schedule = {**SCHEDULE, 1: {**SCHEDULE[1], "sim_race_canceled_reason": None}}

    # Round 1's real race is early Sunday 2026-03-08 (04:00 UTC); its
    # own sim race is that same Sunday evening, 8:30 PM ET -> 2026-03-09
    # 00:30 UTC (EDT, since US DST starts that same morning). At noon
    # UTC on race day, the real race has already happened (is_next has
    # already flipped to round 2) but round 1's own sim race isn't
    # until tonight — the schedule page's countdown needs that *sim*
    # race's own next-up round instead, which should still be round 1.
    now = datetime(2026, 3, 8, 12, 0, tzinfo=timezone.utc)  # Sunday noon UTC, after the real race, before tonight's sim race

    races = _merge_schedule_with_results(schedule, now)
    by_round = {r["round_number"]: r for r in races}

    assert by_round[1]["is_next"] is False  # round 1's real race already happened this morning
    assert by_round[1]["is_next_sim_race"] is True  # round 1's own sim race isn't until tonight

    assert by_round[2]["is_next"] is True
    assert by_round[2]["is_next_sim_race"] is False


def test_sim_race_date_matches_f1_race_day():
    # The league sim race runs the same calendar day as the real F1
    # race — just later that evening (see SIM_RACE_HOUR/MINUTE).
    race_dt = datetime(2026, 3, 8, 4, 0, tzinfo=timezone.utc)
    assert _sim_race_date(race_dt) == date(2026, 3, 8)


def test_merge_attaches_sim_placeholder_fields_to_every_race():
    now = datetime(2026, 3, 10, tzinfo=timezone.utc)
    races = _merge_schedule_with_results(SCHEDULE, now)

    by_round = {r["round_number"]: r for r in races}
    assert by_round[1]["sim_date"] == "Mar 8, 2026"
    assert by_round[2]["sim_date"] == "Mar 22, 2026"
    assert by_round[3]["sim_date"] == "Apr 5, 2026"
    assert by_round[1]["sim_temperature_f"] == 72
    assert by_round[2]["sim_temperature_f"] == 66
    for race in races:
        assert "sim_temperature_f" in race
        assert "sim_conditions" in race


def test_merge_attaches_iracing_track_from_round_row():
    now = datetime(2026, 3, 10, tzinfo=timezone.utc)
    races = _merge_schedule_with_results(SCHEDULE, now)

    by_round = {r["round_number"]: r for r in races}
    assert by_round[1]["iracing_track"] == "Phillip Island Circuit"
    assert by_round[2]["iracing_track"] == "Okayama International Circuit — Full Course"


def test_merge_iracing_track_is_none_for_unassigned_round():
    now = datetime(2026, 3, 10, tzinfo=timezone.utc)
    races = _merge_schedule_with_results(SCHEDULE, now)

    by_round = {r["round_number"]: r for r in races}
    assert by_round[3]["iracing_track"] is None


def test_merge_defaults_iracing_track_is_paid_to_false():
    now = datetime(2026, 3, 10, tzinfo=timezone.utc)
    races = _merge_schedule_with_results(SCHEDULE, now)

    assert all(race["iracing_track_is_paid"] is False for race in races)


def test_merge_marks_iracing_track_is_paid_when_name_matches():
    now = datetime(2026, 3, 10, tzinfo=timezone.utc)
    # Round 1 -> "Phillip Island Circuit" (no " — config" suffix).
    races = _merge_schedule_with_results(SCHEDULE, now, {"Phillip Island Circuit"})

    by_round = {r["round_number"]: r for r in races}
    assert by_round[1]["iracing_track_is_paid"] is True
    assert by_round[2]["iracing_track_is_paid"] is False


def test_merge_matches_paid_track_names_against_the_base_name_only():
    now = datetime(2026, 3, 10, tzinfo=timezone.utc)
    # Round 2 -> "Okayama International Circuit — Full Course" — the paid
    # set is keyed by track identity, not the round's specific config, so
    # the bare name (no " — config" suffix) must still match.
    races = _merge_schedule_with_results(SCHEDULE, now, {"Okayama International Circuit"})

    by_round = {r["round_number"]: r for r in races}
    assert by_round[2]["iracing_track_is_paid"] is True


def test_merge_attaches_iso_f1_date():
    now = datetime(2026, 3, 10, tzinfo=timezone.utc)
    races = _merge_schedule_with_results(SCHEDULE, now)

    by_round = {r["round_number"]: r for r in races}
    assert by_round[1]["race_date_iso"] == "2026-03-08"
    assert by_round[2]["race_date_iso"] == "2026-03-22"
    assert by_round[3]["race_date_iso"] == "2026-04-05"


def test_merge_uses_per_round_sim_weather_override():
    now = datetime(2026, 3, 10, tzinfo=timezone.utc)
    races = _merge_schedule_with_results({7: {**SCHEDULE[2], "round_number": 7}}, now)

    assert races[0]["sim_temperature_f"] == 66
    assert races[0]["sim_conditions"] == "No rain"


def test_merge_uses_sim_laps_override_when_set():
    now = datetime(2026, 3, 10, tzinfo=timezone.utc)
    races = _merge_schedule_with_results({14: {**SCHEDULE[3], "round_number": 14}}, now)

    assert races[0]["sim_laps"] == 48


def test_merge_falls_back_to_default_weather_for_round_with_no_override():
    now = datetime(2026, 3, 10, tzinfo=timezone.utc)
    races = _merge_schedule_with_results({99: {**SCHEDULE[3], "round_number": 99}}, now)

    assert races[0]["sim_temperature_f"] == SIM_TEMPERATURE_F
    assert races[0]["sim_conditions"] == SIM_CONDITIONS


def test_merge_defaults_sim_session_detail_to_none_with_no_real_import():
    now = datetime(2026, 3, 10, tzinfo=timezone.utc)
    races = _merge_schedule_with_results(SCHEDULE, now)

    for race in races:
        assert race["sim_session_detail"] is None


def test_merge_attaches_sim_session_detail_only_for_rounds_with_a_real_import():
    now = datetime(2026, 3, 10, tzinfo=timezone.utc)
    sim_session_details = {1: {"track": "Phillip Island Circuit", "results": []}}
    races = _merge_schedule_with_results(SCHEDULE, now, sim_session_details=sim_session_details)

    by_round = {r["round_number"]: r for r in races}
    assert by_round[1]["sim_session_detail"] == {"track": "Phillip Island Circuit", "results": []}
    assert by_round[2]["sim_session_detail"] is None


def test_merge_prefers_real_import_conditions_over_round_row_override():
    now = datetime(2026, 3, 10, tzinfo=timezone.utc)
    sim_session_details = {2: {"track": "Okayama International Circuit", "results": [], "sim_temperature_f": 90, "sim_conditions": "Heavy rain"}}
    races = _merge_schedule_with_results(SCHEDULE, now, sim_session_details=sim_session_details)

    by_round = {r["round_number"]: r for r in races}
    assert by_round[2]["sim_temperature_f"] == 90
    assert by_round[2]["sim_conditions"] == "Heavy rain"


def test_sim_race_laps_prefers_override():
    assert sim_race_laps({"sim_laps_override": 48, "f1_laps": 58}) == 48


def test_sim_race_laps_halves_f1_laps_rounding_down_when_no_override():
    assert sim_race_laps({"sim_laps_override": None, "f1_laps": 57}) == 28


def test_sim_race_laps_none_when_nothing_known():
    assert sim_race_laps({"sim_laps_override": None, "f1_laps": None}) is None


def test_parse_lap_time_seconds_handles_minutes_and_seconds():
    assert _parse_lap_time_seconds("1:35.381") == 95.381


def test_parse_lap_time_seconds_handles_bare_seconds():
    assert _parse_lap_time_seconds("35.381") == 35.381


def test_parse_lap_time_seconds_is_none_for_missing_or_unparseable():
    assert _parse_lap_time_seconds(None) is None
    assert _parse_lap_time_seconds("") is None
    assert _parse_lap_time_seconds("DNF") is None
