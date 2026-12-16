from datetime import datetime, timedelta, timezone

import pytest

from app.services.participants import (
    _car_number_is_new,
    _car_number_status,
    parse_iracing_cust_id,
    set_participant_role,
)


def test_parse_iracing_cust_id_empty_string_is_none():
    assert parse_iracing_cust_id("") is None


def test_parse_iracing_cust_id_whitespace_only_is_none():
    assert parse_iracing_cust_id("   ") is None


def test_parse_iracing_cust_id_parses_digits():
    assert parse_iracing_cust_id("123456") == 123456


def test_parse_iracing_cust_id_strips_whitespace():
    assert parse_iracing_cust_id("  123456  ") == 123456


def test_parse_iracing_cust_id_rejects_non_numeric():
    with pytest.raises(ValueError):
        parse_iracing_cust_id("abc")


def test_set_participant_role_rejects_owner():
    # Owner is a permanent singleton, never settable through this path —
    # the validation raises before any DB call is made.
    with pytest.raises(ValueError):
        set_participant_role("some-id", "owner")


def test_set_participant_role_rejects_unknown_role():
    with pytest.raises(ValueError):
        set_participant_role("some-id", "superadmin")


def test_car_number_status_without_a_timestamp_is_plain_assigned():
    # A legacy claim made via the old free-text /profile field, before
    # car_number_assigned_at existed — no date to compute New/Expiring
    # from, and must NOT be mistaken for "no holder" (that's decided by
    # the caller filtering on car_number is not null, not by this).
    # Outside December there's nothing to warn about yet.
    now = datetime(2027, 6, 1, tzinfo=timezone.utc)
    assert _car_number_status(None, now=now) == "assigned"


def test_car_number_status_without_a_timestamp_in_december_is_expiring():
    # Same legacy claim, but once December starts there's no renewal on
    # record for it either, so it's treated the same as any other stale
    # claim rather than quietly staying "assigned" forever.
    now = datetime(2027, 12, 5, tzinfo=timezone.utc)
    assert _car_number_status(None, now=now) == "expiring"


def test_car_number_status_renewed_during_december_is_assigned_not_expiring():
    # Renewing is the entire point of the December warning — a fresh
    # claim/renewal must clear Expiring immediately, not keep showing it
    # just because it's still December. The core status is just
    # "assigned" either way — recency only drives the cosmetic New pill
    # (see _car_number_is_new), not a distinct status/color/count.
    now = datetime(2027, 12, 20, tzinfo=timezone.utc)
    assigned_at = (now - timedelta(days=2)).isoformat()
    assert _car_number_status(assigned_at, now=now) == "assigned"


def test_car_number_status_recently_claimed_is_assigned():
    now = datetime(2027, 6, 15, tzinfo=timezone.utc)
    assigned_at = (now - timedelta(days=3)).isoformat()
    assert _car_number_status(assigned_at, now=now) == "assigned"


def test_car_number_is_new_for_a_recent_claim():
    now = datetime(2027, 6, 15, tzinfo=timezone.utc)
    assigned_at = (now - timedelta(days=3)).isoformat()
    assert _car_number_is_new(assigned_at, now=now) is True


def test_car_number_is_new_false_for_an_older_claim():
    now = datetime(2027, 6, 15, tzinfo=timezone.utc)
    assigned_at = (now - timedelta(days=30)).isoformat()
    assert _car_number_is_new(assigned_at, now=now) is False


def test_car_number_is_new_false_without_a_timestamp():
    now = datetime(2027, 6, 15, tzinfo=timezone.utc)
    assert _car_number_is_new(None, now=now) is False


def test_car_number_status_claimed_a_while_ago_is_assigned():
    now = datetime(2027, 6, 15, tzinfo=timezone.utc)
    assigned_at = (now - timedelta(days=30)).isoformat()
    assert _car_number_status(assigned_at, now=now) == "assigned"


def test_car_number_status_in_december_is_expiring():
    now = datetime(2027, 12, 10, tzinfo=timezone.utc)
    assigned_at = datetime(2027, 3, 1, tzinfo=timezone.utc).isoformat()
    assert _car_number_status(assigned_at, now=now) == "expiring"


def test_car_number_status_from_a_past_year_is_available_again():
    # Lapsed past 12/31 with no renewal — lazily freed on read, not a
    # background job.
    now = datetime(2028, 1, 15, tzinfo=timezone.utc)
    assigned_at = datetime(2027, 3, 1, tzinfo=timezone.utc).isoformat()
    assert _car_number_status(assigned_at, now=now) == "available"
