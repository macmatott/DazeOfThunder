import pytest

from app.services.race_rsvps import InvalidRsvpStatusError, set_race_rsvp


def test_set_race_rsvp_rejects_invalid_status():
    with pytest.raises(InvalidRsvpStatusError):
        set_race_rsvp(2027, 1, "participant-1", "maybe")
