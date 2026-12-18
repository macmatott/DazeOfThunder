"""
F1 schedule data for the Formula Tour section. `get_upcoming_races`
and `get_season_timeline` read each season's real-world Grand Prix
calendar from a static table (STATIC_RACE_CALENDAR_BY_SEASON) — this used
to be a live Jolpica-F1 fetch, but the only thing that ever needed live,
driver-level real F1 results was the Fantasy Championship, which is gone.
What's left is calendar flavor only (round name, date, host country), so
a frozen-per-season table is no loss and drops a live external
dependency: 2026's was captured from a live Jolpica pull before that
dependency was removed; 2027's was hand-built from the official calendar
since Jolpica has no 2027 data yet anyway. `get_season_timeline`
additionally merges in real results from our own iRacing imports — reads
go through `public_client()`, since this is public-facing data.

Every admin-curated override below (temperature, conditions, canceled
rounds, lap counts, iRacing track assignments) is keyed by season name
first, then round number — round numbers repeat every season (1-23/24),
so without the season key a new season's config would silently corrupt
an old season's schedule page.
"""

from __future__ import annotations

from collections import Counter, defaultdict
from datetime import date, datetime, timezone
from pathlib import Path

from app.db.supabase_client import admin_client, public_client
from app.services.constructor_draft import get_pairs
from app.services.draft import LEAGUE_TIMEZONE
from app.services.driver_photos import slugify_name

TRACK_IMAGE_DIR = Path(__file__).resolve().parent.parent / "static" / "img" / "tracks"

# Real-world Grand Prix calendar per season, shaped like Jolpica-F1's own
# race list used to be (round/raceName/date/time/Circuit.circuitName/
# Circuit.Location.{locality,country}) so the rest of this module (built
# against that shape) didn't need to change. 2026 is the exact data a
# live Jolpica pull returned; 2027 dates/GPs are from the official 2027
# F1 calendar (see docs/2027-sim-schedule-draft.md) with each GP's
# long-standing host circuit — race times are approximate (matched to the
# same venue's typical slot in recent seasons), since nothing scores off
# this, it's calendar flavor only.
STATIC_RACE_CALENDAR_BY_SEASON: dict[str, list[dict]] = {
    "2026": [
        {"round": "1", "raceName": "Australian Grand Prix", "date": "2026-03-08", "time": "04:00:00Z", "Circuit": {"circuitName": "Albert Park Grand Prix Circuit", "Location": {"locality": "Melbourne", "country": "Australia"}}},
        {"round": "2", "raceName": "Chinese Grand Prix", "date": "2026-03-15", "time": "07:00:00Z", "Circuit": {"circuitName": "Shanghai International Circuit", "Location": {"locality": "Shanghai", "country": "China"}}},
        {"round": "3", "raceName": "Japanese Grand Prix", "date": "2026-03-29", "time": "05:00:00Z", "Circuit": {"circuitName": "Suzuka Circuit", "Location": {"locality": "Suzuka", "country": "Japan"}}},
        {"round": "4", "raceName": "Miami Grand Prix", "date": "2026-05-03", "time": "20:00:00Z", "Circuit": {"circuitName": "Miami International Autodrome", "Location": {"locality": "Miami", "country": "USA"}}},
        {"round": "5", "raceName": "Canadian Grand Prix", "date": "2026-05-24", "time": "20:00:00Z", "Circuit": {"circuitName": "Circuit Gilles Villeneuve", "Location": {"locality": "Montreal", "country": "Canada"}}},
        {"round": "6", "raceName": "Monaco Grand Prix", "date": "2026-06-07", "time": "13:00:00Z", "Circuit": {"circuitName": "Circuit de Monaco", "Location": {"locality": "Monte Carlo", "country": "Monaco"}}},
        {"round": "7", "raceName": "Barcelona Grand Prix", "date": "2026-06-14", "time": "13:00:00Z", "Circuit": {"circuitName": "Circuit de Barcelona-Catalunya", "Location": {"locality": "Barcelona", "country": "Spain"}}},
        {"round": "8", "raceName": "Austrian Grand Prix", "date": "2026-06-28", "time": "13:00:00Z", "Circuit": {"circuitName": "Red Bull Ring", "Location": {"locality": "Spielberg", "country": "Austria"}}},
        {"round": "9", "raceName": "British Grand Prix", "date": "2026-07-05", "time": "14:00:00Z", "Circuit": {"circuitName": "Silverstone Circuit", "Location": {"locality": "Silverstone", "country": "UK"}}},
        {"round": "10", "raceName": "Belgian Grand Prix", "date": "2026-07-19", "time": "13:00:00Z", "Circuit": {"circuitName": "Circuit de Spa-Francorchamps", "Location": {"locality": "Spa", "country": "Belgium"}}},
        {"round": "11", "raceName": "Hungarian Grand Prix", "date": "2026-07-26", "time": "13:00:00Z", "Circuit": {"circuitName": "Hungaroring", "Location": {"locality": "Budapest", "country": "Hungary"}}},
        {"round": "12", "raceName": "Dutch Grand Prix", "date": "2026-08-23", "time": "13:00:00Z", "Circuit": {"circuitName": "Circuit Park Zandvoort", "Location": {"locality": "Zandvoort", "country": "Netherlands"}}},
        {"round": "13", "raceName": "Italian Grand Prix", "date": "2026-09-06", "time": "13:00:00Z", "Circuit": {"circuitName": "Autodromo Nazionale di Monza", "Location": {"locality": "Monza", "country": "Italy"}}},
        {"round": "14", "raceName": "Spanish Grand Prix", "date": "2026-09-13", "time": "13:00:00Z", "Circuit": {"circuitName": "Madring", "Location": {"locality": "Madrid", "country": "Spain"}}},
        {"round": "15", "raceName": "Azerbaijan Grand Prix", "date": "2026-09-26", "time": "11:00:00Z", "Circuit": {"circuitName": "Baku City Circuit", "Location": {"locality": "Baku", "country": "Azerbaijan"}}},
        {"round": "16", "raceName": "Bahrain Grand Prix in Malaysia", "date": "2026-10-04", "time": "07:00:00Z", "Circuit": {"circuitName": "Sepang International Circuit", "Location": {"locality": "Kuala Lumpur", "country": "Malaysia"}}},
        {"round": "17", "raceName": "Singapore Grand Prix", "date": "2026-10-11", "time": "12:00:00Z", "Circuit": {"circuitName": "Marina Bay Street Circuit", "Location": {"locality": "Marina Bay", "country": "Singapore"}}},
        {"round": "18", "raceName": "United States Grand Prix", "date": "2026-10-25", "time": "20:00:00Z", "Circuit": {"circuitName": "Circuit of the Americas", "Location": {"locality": "Austin", "country": "USA"}}},
        {"round": "19", "raceName": "Mexico City Grand Prix", "date": "2026-11-01", "time": "20:00:00Z", "Circuit": {"circuitName": "Autódromo Hermanos Rodríguez", "Location": {"locality": "Mexico City", "country": "Mexico"}}},
        {"round": "20", "raceName": "Brazilian Grand Prix", "date": "2026-11-08", "time": "17:00:00Z", "Circuit": {"circuitName": "Autódromo José Carlos Pace", "Location": {"locality": "São Paulo", "country": "Brazil"}}},
        {"round": "21", "raceName": "Las Vegas Grand Prix", "date": "2026-11-22", "time": "04:00:00Z", "Circuit": {"circuitName": "Las Vegas Strip Street Circuit", "Location": {"locality": "Las Vegas", "country": "USA"}}},
        {"round": "22", "raceName": "Qatar Grand Prix", "date": "2026-11-29", "time": "16:00:00Z", "Circuit": {"circuitName": "Lusail International Circuit", "Location": {"locality": "Lusail", "country": "Qatar"}}},
        {"round": "23", "raceName": "Abu Dhabi Grand Prix", "date": "2026-12-06", "time": "13:00:00Z", "Circuit": {"circuitName": "Yas Marina Circuit", "Location": {"locality": "Abu Dhabi", "country": "UAE"}}},
    ],
    "2027": [
        {"round": "1", "raceName": "Bahrain Grand Prix", "date": "2027-03-14", "time": "17:00:00Z", "Circuit": {"circuitName": "Bahrain International Circuit", "Location": {"locality": "Sakhir", "country": "Bahrain"}}},
        {"round": "2", "raceName": "Saudi Arabian Grand Prix", "date": "2027-03-21", "time": "17:00:00Z", "Circuit": {"circuitName": "Jeddah Corniche Circuit", "Location": {"locality": "Jeddah", "country": "Saudi Arabia"}}},
        {"round": "3", "raceName": "Australian Grand Prix", "date": "2027-04-04", "time": "04:00:00Z", "Circuit": {"circuitName": "Albert Park Grand Prix Circuit", "Location": {"locality": "Melbourne", "country": "Australia"}}},
        {"round": "4", "raceName": "Japanese Grand Prix", "date": "2027-04-11", "time": "05:00:00Z", "Circuit": {"circuitName": "Suzuka Circuit", "Location": {"locality": "Suzuka", "country": "Japan"}}},
        {"round": "5", "raceName": "Chinese Grand Prix", "date": "2027-04-18", "time": "07:00:00Z", "Circuit": {"circuitName": "Shanghai International Circuit", "Location": {"locality": "Shanghai", "country": "China"}}},
        {"round": "6", "raceName": "Miami Grand Prix", "date": "2027-05-02", "time": "20:00:00Z", "Circuit": {"circuitName": "Miami International Autodrome", "Location": {"locality": "Miami", "country": "USA"}}},
        {"round": "7", "raceName": "Canadian Grand Prix", "date": "2027-05-23", "time": "20:00:00Z", "Circuit": {"circuitName": "Circuit Gilles Villeneuve", "Location": {"locality": "Montreal", "country": "Canada"}}},
        {"round": "8", "raceName": "Monaco Grand Prix", "date": "2027-06-06", "time": "13:00:00Z", "Circuit": {"circuitName": "Circuit de Monaco", "Location": {"locality": "Monte Carlo", "country": "Monaco"}}},
        {"round": "9", "raceName": "Portuguese Grand Prix", "date": "2027-06-20", "time": "13:00:00Z", "Circuit": {"circuitName": "Autódromo do Algarve", "Location": {"locality": "Portimão", "country": "Portugal"}}},
        {"round": "10", "raceName": "British Grand Prix", "date": "2027-07-04", "time": "14:00:00Z", "Circuit": {"circuitName": "Silverstone Circuit", "Location": {"locality": "Silverstone", "country": "UK"}}},
        {"round": "11", "raceName": "Austrian Grand Prix", "date": "2027-07-11", "time": "13:00:00Z", "Circuit": {"circuitName": "Red Bull Ring", "Location": {"locality": "Spielberg", "country": "Austria"}}},
        {"round": "12", "raceName": "Belgian Grand Prix", "date": "2027-07-25", "time": "13:00:00Z", "Circuit": {"circuitName": "Circuit de Spa-Francorchamps", "Location": {"locality": "Spa", "country": "Belgium"}}},
        {"round": "13", "raceName": "Hungarian Grand Prix", "date": "2027-08-01", "time": "13:00:00Z", "Circuit": {"circuitName": "Hungaroring", "Location": {"locality": "Budapest", "country": "Hungary"}}},
        {"round": "14", "raceName": "Italian Grand Prix", "date": "2027-09-05", "time": "13:00:00Z", "Circuit": {"circuitName": "Autodromo Nazionale di Monza", "Location": {"locality": "Monza", "country": "Italy"}}},
        {"round": "15", "raceName": "Spanish Grand Prix", "date": "2027-09-12", "time": "13:00:00Z", "Circuit": {"circuitName": "Circuit de Barcelona-Catalunya", "Location": {"locality": "Barcelona", "country": "Spain"}}},
        {"round": "16", "raceName": "Azerbaijan Grand Prix", "date": "2027-09-26", "time": "11:00:00Z", "Circuit": {"circuitName": "Baku City Circuit", "Location": {"locality": "Baku", "country": "Azerbaijan"}}},
        {"round": "17", "raceName": "Turkish Grand Prix", "date": "2027-10-03", "time": "13:00:00Z", "Circuit": {"circuitName": "Istanbul Park", "Location": {"locality": "Istanbul", "country": "Turkey"}}},
        {"round": "18", "raceName": "Singapore Grand Prix", "date": "2027-10-10", "time": "12:00:00Z", "Circuit": {"circuitName": "Marina Bay Street Circuit", "Location": {"locality": "Marina Bay", "country": "Singapore"}}},
        {"round": "19", "raceName": "United States Grand Prix", "date": "2027-10-24", "time": "20:00:00Z", "Circuit": {"circuitName": "Circuit of the Americas", "Location": {"locality": "Austin", "country": "USA"}}},
        {"round": "20", "raceName": "Mexico City Grand Prix", "date": "2027-10-31", "time": "20:00:00Z", "Circuit": {"circuitName": "Autódromo Hermanos Rodríguez", "Location": {"locality": "Mexico City", "country": "Mexico"}}},
        {"round": "21", "raceName": "São Paulo Grand Prix", "date": "2027-11-07", "time": "17:00:00Z", "Circuit": {"circuitName": "Autódromo José Carlos Pace", "Location": {"locality": "São Paulo", "country": "Brazil"}}},
        {"round": "22", "raceName": "Las Vegas Grand Prix", "date": "2027-11-20", "time": "04:00:00Z", "Circuit": {"circuitName": "Las Vegas Strip Street Circuit", "Location": {"locality": "Las Vegas", "country": "USA"}}},
        {"round": "23", "raceName": "Qatar Grand Prix", "date": "2027-12-05", "time": "16:00:00Z", "Circuit": {"circuitName": "Lusail International Circuit", "Location": {"locality": "Lusail", "country": "Qatar"}}},
        {"round": "24", "raceName": "Abu Dhabi Grand Prix", "date": "2027-12-12", "time": "13:00:00Z", "Circuit": {"circuitName": "Yas Marina Circuit", "Location": {"locality": "Abu Dhabi", "country": "UAE"}}},
    ],
}


def _season_schedule(season: int) -> list[dict]:
    return STATIC_RACE_CALENDAR_BY_SEASON.get(str(season), [])


# Placeholder sim-session weather, per round — set by league admin as real
# forecasts/conditions come in. Rounds not yet listed here fall back to the
# defaults below.
SIM_TEMPERATURE_F = 80
SIM_CONDITIONS = "No rain"

SIM_TEMPERATURE_BY_ROUND: dict[str, dict[int, int]] = {
    "2026": {
        1: 72,
        2: 66,
        3: 67,
        4: 85,
        5: 67,
        6: 69,
        7: 75,
        8: 77,
        9: 67,
        10: 67,
        11: 71,
        12: 69,
        13: 84,
        21: 68,
        23: 66,  # World Wide Technology Raceway (Gateway)
    },
    "2027": {},
}
SIM_CONDITIONS_BY_ROUND: dict[str, dict[int, str]] = {
    "2026": {
        1: "No rain",
        2: "No rain",
        3: "No rain",
        4: "No rain",
        5: "No rain",
        6: "No rain",
        7: "No rain",
        8: "No rain",
        9: "No rain",
        10: "No rain",
        11: "No rain",
        12: "No rain",
        13: "No rain",
        21: "Mostly cloudy skies",
        22: "100% rain",  # Lime Rock, tonight
        23: "No rain",
    },
    "2027": {},
}

# Additional track-conditions fields for the Track Details box — like the
# temperature/sky dicts above, set by league admin as real data comes in;
# a round with no entry here just renders a blank ("—") for that field
# rather than a guessed default (unlike temperature/sky, which do have
# defaults, these have none since there's no sane placeholder for them).
SIM_HUMIDITY_BY_ROUND: dict[str, dict[int, str]] = {
    "2026": {},
    "2027": {},
}
SIM_WIND_BY_ROUND: dict[str, dict[int, str]] = {
    "2026": {
        21: "1.9 mph SW",
    },
    "2027": {},
}
SIM_RAIN_CHANCE_BY_ROUND: dict[str, dict[int, str]] = {
    "2026": {
        21: "0%",
    },
    "2027": {},
}
SIM_TRACK_WATER_BY_ROUND: dict[str, dict[int, str]] = {
    "2026": {
        21: "None",
    },
    "2027": {},
}

# Rounds whose league sim race was called off outright (not just unrun
# yet) — the real F1 race weekend still happened/happens as scheduled,
# only our own iRacing session didn't. Set by league admin; a round
# never gets removed from the schedule, just flagged so the page can
# say why there's no sim race here instead of leaving it looking
# merely overdue. Keyed by season, then round_number -> the reason shown
# on the schedule page.
CANCELED_SIM_ROUNDS: dict[str, dict[int, str]] = {
    "2026": {
        1: "Canceled — league hadn't started yet",
        2: "Canceled — league hadn't started yet",
        3: "Canceled — league hadn't started yet",
        4: "Canceled — league hadn't started yet",
        5: "Canceled — league hadn't started yet",
        6: "Canceled — league hadn't started yet",
        7: "Canceled — league hadn't started yet",
        8: "Canceled — league hadn't started yet",
        9: "Canceled — league hadn't started yet",
        10: "Canceled — league hadn't started yet",
        11: "Canceled — league hadn't started yet",
        16: "Canceled — low participation",
    },
    "2027": {},
}

# Rounds whose league sim race runs on a different calendar day than the
# real F1 race it's otherwise keyed to (see _sim_race_date) — set by
# league admin when the session gets rescheduled independent of the real
# race weekend. Takes precedence over the same-day-as-the-real-race
# default.
SIM_RACE_DATE_OVERRIDE_BY_ROUND: dict[str, dict[int, date]] = {
    "2026": {
        20: date(2026, 11, 15),  # Pushed back a week — scheduling conflict
    },
    "2027": {},
}

# Real F1 race distance (laps) per round — fixed by circuit, known in
# advance regardless of whether the round has been run yet. The sim race
# runs 50% distance, rounded down for odd lap counts. 2027 is left empty
# until each round's real lap count is confirmed, same as laps/
# temperature/conditions below — not guessed ahead of time.
F1_LAPS_BY_ROUND: dict[str, dict[int, int]] = {
    "2026": {
        1: 58,
        2: 56,
        3: 53,
        4: 57,
        5: 70,
        6: 78,
        7: 66,
        8: 71,
        9: 52,
        10: 44,
        11: 70,
        12: 72,
        13: 53,
        14: 57,
        15: 51,
        16: 57,
        17: 62,
        18: 56,
        19: 71,
        20: 71,
        21: 50,
        22: 57,
        23: 58,
    },
    "2027": {},
}


# Manual override for rounds whose sim race distance can't be derived
# exactly from the real F1 race (e.g. the sim track was swapped to
# something with a different lap length than the real-world circuit —
# see IRACING_TRACK_BY_ROUND). Set by league admin, chosen to still land
# close to 50% of the real GP distance; takes precedence over the
# 50%-of-F1-distance formula.
#
# 2027 real-world F1 races are a fixed 290 km regardless of circuit (a
# rules change, unlike 2026 and earlier where race distance varied by
# lap count) — so every 2027 round is overridden here instead, each at
# round(145 km / that round's lap length) (half rounds up), rather than
# filling in F1_LAPS_BY_ROUND["2027"] and halving it like 2026 does.
SIM_LAPS_OVERRIDE_BY_ROUND: dict[str, dict[int, int]] = {
    "2026": {
        14: 48,  # Tsukuba Circuit — 2000 Full
        15: 48,  # Summit Point Raceway
        16: 38,  # Motorsport Arena Oschersleben — Grand Prix
        17: 39,  # Virginia International Raceway — Full Course
        21: 27,  # Daytona International Speedway — Road Course
        22: 40,  # Lime Rock Park — Chicanes (swapped in from round 23)
        23: 100,  # Worldwide Technology Raceway (Gateway)
    },
    "2027": {
        1: 32,  # Hockenheimring Baden-Württemberg — 4.57 km/lap
        2: 46,  # Long Beach Street Circuit — 3.16 km/lap
        3: 45,  # Adelaide Street Circuit — 3.23 km/lap
        4: 25,  # Suzuka International Racing Course — 5.8 km/lap
        5: 26,  # Watkins Glen International — 5.55 km/lap
        6: 27,  # Miami International Autodrome — 5.4 km/lap
        7: 33,  # Circuit Gilles Villeneuve — 4.36 km/lap
        8: 27,  # Qualcomm Circuit (Naval Base Coronado) — 5.47 km/lap
        9: 32,  # Algarve International Circuit — 4.59 km/lap
        10: 25,  # Silverstone Circuit — 5.89 km/lap
        11: 34,  # Red Bull Ring — 4.31 km/lap
        12: 21,  # Circuit de Spa-Francorchamps — 7 km/lap
        13: 33,  # Hungaroring — 4.38 km/lap
        14: 25,  # Autodromo Nazionale Monza — 5.79 km/lap
        15: 31,  # Circuit de Barcelona Catalunya — 4.65 km/lap
        16: 25,  # Daytona International Speedway — 5.72 km/lap
        17: 34,  # Circuit Park Zandvoort — 4.25 km/lap
        18: 50,  # St Petersburg — 2.9 km/lap
        19: 26,  # Circuit of the Americas — 5.51 km/lap
        20: 34,  # Autódromo Hermanos Rodríguez — 4.3 km/lap
        21: 34,  # Autódromo José Carlos Pace — 4.3 km/lap
        22: 22,  # Road America — 6.51 km/lap
        23: 30,  # Autodromo Internazionale Enzo e Dino Ferrari — 4.9 km/lap
        24: 36,  # Road Atlanta — 4.08 km/lap
    },
}


def sim_race_laps(season_name: str, round_number: int) -> int | None:
    override = SIM_LAPS_OVERRIDE_BY_ROUND.get(season_name, {})
    if round_number in override:
        return override[round_number]
    f1_laps = F1_LAPS_BY_ROUND.get(season_name, {}).get(round_number)
    return f1_laps // 2 if f1_laps else None  # round down for odd F1 lap counts


# iRacing track assigned to each round's sim race — set by league admin,
# not derived from the F1 calendar. Not tied to real-world geography (the
# sim track doesn't have to match the host country).
IRACING_TRACK_BY_ROUND: dict[str, dict[int, str]] = {
    "2026": {
        1: "Phillip Island Circuit",
        2: "Okayama International Circuit — Full Course",
        3: "Suzuka International Racing Course — Grand Prix",
        4: "Miami International Autodrome — Grand Prix",
        5: "Circuit Gilles Villeneuve — Grand Prix",
        6: "Adelaide Street Circuit",
        7: "Circuit de Barcelona-Catalunya — Grand Prix",
        8: "Red Bull Ring — Grand Prix",
        9: "Silverstone Circuit — Grand Prix",
        10: "Circuit de Spa-Francorchamps — Grand Prix Pits",
        11: "Hungaroring",
        12: "Circuit Park Zandvoort — Grand Prix",
        13: "Autodromo Nazionale Monza — Grand Prix",
        14: "Tsukuba Circuit — 2000 Full",
        15: "Summit Point Raceway — Summit Point Raceway",
        16: "Motorsport Arena Oschersleben — Grand Prix",
        17: "Virginia International Raceway — Full Course",
        18: "Circuit of the Americas — Grand Prix",
        19: "Autódromo Hermanos Rodríguez — Grand Prix",
        20: "Autódromo José Carlos Pace — Grand Prix",
        21: "Daytona International Speedway — Road Course",
        22: "Lime Rock Park — Chicanes",  # Swapped with round 23, moved up to run tonight
        23: "Worldwide Technology Raceway (Gateway)",
    },
    "2027": {
        1: "Hockenheimring Baden-Württemberg — Grand Prix",
        2: "Long Beach Street Circuit",
        3: "Adelaide Street Circuit",
        4: "Suzuka International Racing Course — Grand Prix",
        5: "Watkins Glen International — Boot",
        6: "Miami International Autodrome — Grand Prix",
        7: "Circuit Gilles Villeneuve",
        8: "Qualcomm Circuit (Naval Base Coronado)",
        9: "Algarve International Circuit — Grand Prix",
        10: "Silverstone Circuit — Grand Prix",
        11: "Red Bull Ring — Grand Prix",
        12: "Circuit de Spa-Francorchamps — Grand Prix Pits",
        13: "Hungaroring",
        14: "Autodromo Nazionale Monza — Grand Prix",
        15: "Circuit de Barcelona Catalunya — Grand Prix",
        16: "Daytona International Speedway — Road Course",
        17: "Circuit Park Zandvoort — Grand Prix",
        18: "St Petersburg — Grand Prix",
        19: "Circuit of the Americas — Grand Prix",
        20: "Autódromo Hermanos Rodríguez — Grand Prix",
        21: "Autódromo José Carlos Pace — Grand Prix",
        22: "Road America — Full Course",
        23: "Autodromo Internazionale Enzo e Dino Ferrari — Grand Prix",
        24: "Road Atlanta — Full Course",
    },
}

# Short, recognizable nicknames for IRACING_TRACK_BY_ROUND's full venue
# names — keyed by the venue name only, with any " — <layout>" suffix
# (e.g. "— Grand Prix", "— Full Course") already stripped by
# track_short_name below. Used anywhere the full iRacing track string is
# too long to display (e.g. the nav's next-race card) — a venue missing
# here just falls back to its own (stripped) name as-is.
TRACK_SHORT_NAME = {
    "Phillip Island Circuit": "Phillip Island",
    "Okayama International Circuit": "Okayama",
    "Suzuka International Racing Course": "Suzuka",
    "Suzuka Circuit": "Suzuka",
    "Miami International Autodrome": "Miami",
    "Circuit Gilles Villeneuve": "Montreal",
    "Adelaide Street Circuit": "Adelaide",
    "Circuit de Barcelona-Catalunya": "Barcelona",
    "Circuit de Barcelona Catalunya": "Barcelona",
    "Silverstone Circuit": "Silverstone",
    "Circuit de Spa-Francorchamps": "Spa-Francorchamps",
    "Circuit Park Zandvoort": "Zandvoort",
    "Autodromo Nazionale Monza": "Monza",
    "Tsukuba Circuit": "Tsukuba",
    "Summit Point Raceway": "Summit Point",
    "Motorsport Arena Oschersleben": "Oschersleben",
    "Virginia International Raceway": "VIR",
    "Circuit of the Americas": "COTA",
    "Autódromo Hermanos Rodríguez": "Mexico City",
    "Autódromo José Carlos Pace": "Interlagos",
    "Daytona International Speedway": "Daytona",
    "Lime Rock Park": "Lime Rock",
    "Worldwide Technology Raceway (Gateway)": "Gateway",
    "Hockenheimring Baden-Württemberg": "Hockenheim",
    "Long Beach Street Circuit": "Long Beach",
    "Watkins Glen International": "Watkins Glen",
    "Qualcomm Circuit (Naval Base Coronado)": "Coronado",
    "Algarve International Circuit": "Algarve",
    "Autodromo Internazionale Enzo e Dino Ferrari": "Imola",
}


def track_short_name(iracing_track: str | None) -> str | None:
    """"Autodromo Nazionale Monza — Grand Prix" -> "Monza" — strips the
    layout suffix iRacing track strings carry (everything from the first
    " — " on) and maps the remaining venue name to a short nickname via
    TRACK_SHORT_NAME, falling back to the stripped name itself for any
    venue not in that dict."""
    if not iracing_track:
        return iracing_track
    base_name = iracing_track.split(" — ", 1)[0]
    return TRACK_SHORT_NAME.get(base_name, base_name)


def _get_paid_track_names() -> set[str]:
    """Track names (not round-keyed) confirmed as paid iRacing DLC, from
    the iracing_tracks table — kept by track identity rather than round
    number so a future season reusing a track on a different round picks
    up its paid/free status automatically instead of needing it
    re-entered. Only genuinely new tracks need a manual is_paid row (see
    database/schema.sql's iracing_tracks table)."""
    rows = (
        public_client()
        .table("iracing_tracks")
        .select("name")
        .eq("is_paid", True)
        .execute()
        .data
    )
    return {row["name"] for row in rows}


def _get_track_turns() -> dict[str, int]:
    """Track names (not round-keyed) -> turn count, from the
    iracing_tracks table — same keyed-by-identity reasoning as
    _get_paid_track_names, and the same table. A track with no turns
    value yet (no map image to count from) is simply absent here, so
    callers fall back to showing a blank rather than a guessed number."""
    rows = (
        public_client()
        .table("iracing_tracks")
        .select("name, turns")
        .not_.is_("turns", "null")
        .execute()
        .data
    )
    return {row["name"]: row["turns"] for row in rows}


def _get_track_lap_distances() -> dict[str, float]:
    """Track names -> lap length in miles, same table/keying as
    _get_track_turns. A track with no figure entered yet is simply
    absent here, so callers fall back to showing a blank."""
    rows = (
        public_client()
        .table("iracing_tracks")
        .select("name, lap_distance_mi")
        .not_.is_("lap_distance_mi", "null")
        .execute()
        .data
    )
    return {row["name"]: row["lap_distance_mi"] for row in rows}


def _race_datetime(race: dict) -> datetime:
    date_str = race["date"]
    time = race.get("time", "00:00:00Z")
    return datetime.fromisoformat(f"{date_str}T{time}".replace("Z", "+00:00"))


def _sim_race_date(race_dt: datetime) -> date:
    """League sim race runs the same calendar day as the real F1 race —
    just later that evening (see SIM_RACE_HOUR/MINUTE below), after the
    real race itself has run."""
    return race_dt.date()


# Matches the schedule page's own "📅 Sundays • 8:30PM EST" meta card —
# not read from there (that's a hardcoded template string, like the rest
# of that card's admin-known session times), just kept in sync with it
# by hand since nothing on the site treats race start time as real data
# beyond this one countdown's need for an actual instant to count down
# to.
SIM_RACE_HOUR = 20
SIM_RACE_MINUTE = 30


def _sim_race_datetime(sim_date: date) -> datetime:
    return datetime(
        sim_date.year, sim_date.month, sim_date.day, SIM_RACE_HOUR, SIM_RACE_MINUTE, tzinfo=LEAGUE_TIMEZONE
    )


def _split_track_name(iracing_track: str | None) -> tuple[str, str]:
    """"Circuit Park Zandvoort — Grand Prix" -> ("Circuit Park Zandvoort",
    "Grand Prix") — the track itself vs. which layout/config a round uses.
    One track image covers every config, so only the first half matters
    there; the session detail popout shows both halves separately."""
    if iracing_track and " — " in iracing_track:
        track_name, track_config = iracing_track.split(" — ", 1)
    else:
        track_name, track_config = (iracing_track or "—"), "—"
    return track_name, track_config


def track_image_url(iracing_track: str | None) -> str | None:
    """Existence-checked (like track_background_url below) so a track
    with a background photo but no logo yet renders as just the photo
    — no broken/missing thumbnail — rather than a stale or 404'd
    image."""
    if not iracing_track:
        return None
    track_name, _ = _split_track_name(iracing_track)
    slug = slugify_name(track_name)
    if not (TRACK_IMAGE_DIR / f"{slug}.png").is_file():
        return None
    return f"/static/img/tracks/{slug}.png"


def track_background_url(iracing_track: str | None) -> str | None:
    """Optional wide/blurred photo, layered *behind* track_image_url's
    logo on the schedule page — most tracks don't have one yet, this
    is being trialed one track at a time (currently just Zandvoort).
    Resolved by the same slug convention (<slug>-bg.jpg), so adding
    another is just dropping in a file, no code change — but unlike
    track_image_url, this one is existence-checked since the layered
    CSS only activates when a background is actually present."""
    if not iracing_track:
        return None
    track_name, _ = _split_track_name(iracing_track)
    slug = slugify_name(track_name)
    if not (TRACK_IMAGE_DIR / f"{slug}-bg.jpg").is_file():
        return None
    return f"/static/img/tracks/{slug}-bg.jpg"


def track_background_sharp_url(iracing_track: str | None) -> str | None:
    """Optional *unblurred* counterpart to track_background_url
    (<slug>-bg-sharp.jpg), for rounds that haven't happened yet — the
    schedule page prefers this one over the blurred version for any
    round that isn't past, falling back to the blurred version (or
    nothing) if a track doesn't have a sharp photo yet. Same existence-
    check reasoning as track_background_url: most tracks won't have one
    for a while, this is being rolled in one track at a time."""
    if not iracing_track:
        return None
    track_name, _ = _split_track_name(iracing_track)
    slug = slugify_name(track_name)
    if not (TRACK_IMAGE_DIR / f"{slug}-bg-sharp.jpg").is_file():
        return None
    return f"/static/img/tracks/{slug}-bg-sharp.jpg"


def track_map_url(iracing_track: str | None) -> str | None:
    """Optional circuit-layout diagram (<slug>-map.png, transparent
    background) shown on a round's preview/results page so drivers can
    study the track beforehand — same one-track-at-a-time, existence-
    checked rollout as the other track images above."""
    if not iracing_track:
        return None
    track_name, _ = _split_track_name(iracing_track)
    slug = slugify_name(track_name)
    if not (TRACK_IMAGE_DIR / f"{slug}-map.png").is_file():
        return None
    return f"/static/img/tracks/{slug}-map.png"


# Circuit.Location.country strings (see STATIC_RACE_CALENDAR_BY_SEASON) ->
# ISO 3166-1 alpha-2 code, for the schedule page's Grand Prix flag. Covers
# every country hosting a round across the seasons we track (2026 and
# 2027); a country not listed here (a future season adding a new host)
# just gets no flag rather than a broken image.
COUNTRY_ISO_CODE: dict[str, str] = {
    "Australia": "AU",
    "Austria": "AT",
    "Azerbaijan": "AZ",
    "Bahrain": "BH",
    "Belgium": "BE",
    "Brazil": "BR",
    "Canada": "CA",
    "China": "CN",
    "Hungary": "HU",
    "Italy": "IT",
    "Japan": "JP",
    "Malaysia": "MY",
    "Mexico": "MX",
    "Monaco": "MC",
    "Netherlands": "NL",
    "Portugal": "PT",
    "Qatar": "QA",
    "Saudi Arabia": "SA",
    "Singapore": "SG",
    "Spain": "ES",
    "Turkey": "TR",
    "UAE": "AE",
    "UK": "GB",
    "USA": "US",
}

# Twemoji's SVG flags, pinned to a specific tag — same graphics behind
# the 🇦🇺-style flag emoji, but as actual images. Needed because Windows'
# emoji font has no flag glyphs at all: a country's two-letter "regional
# indicator" emoji just renders as plain letters there (AU, CN, ...)
# instead of a flag, on every browser that uses the OS font (Chrome,
# Edge, Firefox). Images render identically everywhere regardless of the
# viewer's OS/font. The codepoint math (regional indicator = U+1F1E6 +
# letter's offset from 'A') is standard emoji flag construction, not
# specific to Twemoji.
TWEMOJI_VERSION = "17.0.3"


def country_flag_url(country: str) -> str | None:
    code = COUNTRY_ISO_CODE.get(country)
    if not code:
        return None
    codepoints = "-".join(f"{0x1F1E6 + (ord(letter) - ord('A')):x}" for letter in code)
    return f"https://cdn.jsdelivr.net/gh/jdecked/twemoji@{TWEMOJI_VERSION}/assets/svg/{codepoints}.svg"


def _format_race(season_name: str, race: dict, race_dt: datetime) -> dict:
    circuit = race["Circuit"]
    location = circuit["Location"]
    round_number = int(race["round"])
    sim_date = (
        SIM_RACE_DATE_OVERRIDE_BY_ROUND.get(season_name, {}).get(round_number)
        or _sim_race_date(race_dt)
    )
    iracing_track = IRACING_TRACK_BY_ROUND.get(season_name, {}).get(round_number)
    return {
        "round_number": round_number,
        "race_name": race["raceName"],
        "circuit_name": circuit["circuitName"],
        "country": location["country"],
        "country_flag_url": country_flag_url(location["country"]),
        "location": f"{location['locality']}, {location['country']}",
        "race_datetime": race_dt,
        "race_date": f"{race_dt:%b} {race_dt.day}, {race_dt:%Y}",
        "race_date_iso": f"{race_dt:%Y-%m-%d}",
        "iracing_track": iracing_track,
        "track_short_name": track_short_name(iracing_track) or circuit["circuitName"],
        "track_image_url": track_image_url(iracing_track),
        "track_background_url": track_background_url(iracing_track),
        "track_background_sharp_url": track_background_sharp_url(iracing_track),
        "track_map_url": track_map_url(iracing_track),
        "sim_date": f"{sim_date:%b} {sim_date.day}, {sim_date:%Y}",
        "sim_datetime": _sim_race_datetime(sim_date),
    }


def get_upcoming_races(season: int, *, now: datetime | None = None) -> list[dict]:
    """Filters/sorts by each round's own sim race time, not the real F1
    race time — normally the same ordering since the sim race runs
    later that same Sunday, but a round whose sim race was pushed to a
    later date (SIM_RACE_DATE_OVERRIDE_BY_ROUND) needs to stay "upcoming"
    even once its real F1 race has already happened."""
    now = now or datetime.now(timezone.utc)
    races = _season_schedule(season)

    upcoming = []
    for race in races:
        race_dt = _race_datetime(race)
        formatted = _format_race(str(season), race, race_dt)
        if formatted["sim_datetime"] < now:
            continue
        upcoming.append(formatted)

    upcoming.sort(key=lambda r: r["sim_datetime"])
    return upcoming


def _parse_lap_time_seconds(text: str | None) -> float | None:
    """"1:35.381" or "35.381" -> seconds, for comparing lap times.
    None (missing/unparseable) for anything else."""
    if not text:
        return None
    minutes, sep, rest = text.rpartition(":")
    try:
        seconds = float(rest)
        return seconds + int(minutes) * 60 if sep else seconds
    except ValueError:
        return None


def _format_gap_display(raw: str | None) -> str | None:
    """iRacing's own import stores a gap as a negative delta behind the
    leader ("-34.766", "-1:12.125") or a lapped-down count ("-2 L") —
    see _format_interval in iracing_ingest.py, which this deliberately
    doesn't touch (that string is the source-of-truth import format,
    confirmed against iRacing's own CSV export). The results page shows
    gaps as a plain positive distance instead (explicit "+" prefix, same
    convention as the Positions Gained award), rounded to the nearest
    hundredth — millisecond precision reads as false precision for a
    casual gap column. Rounds via integer centisecond math (not
    round(seconds, 2)) so float/binary rounding can't nudge a value
    like "x.125" to the wrong side."""
    if not raw:
        return raw
    text = raw.lstrip("-")
    if text.endswith(" L"):
        return f"+{text}"
    minutes_part, sep, rest = text.rpartition(":")
    sec_str, _, milli_str = rest.partition(".")
    try:
        total_ms = (int(minutes_part) * 60_000 if sep else 0) + int(sec_str) * 1000 + int(milli_str.ljust(3, "0")[:3])
    except ValueError:
        return text
    rounded_ms = ((total_ms + 5) // 10) * 10
    minutes, rem_ms = divmod(rounded_ms, 60_000)
    seconds, ms = divmod(rem_ms, 1000)
    hundredths = ms // 10
    formatted = f"{minutes}:{seconds:02d}.{hundredths:02d}" if minutes else f"{seconds:02d}.{hundredths:02d}"
    return f"+{formatted}"


def list_seasons_with_sim_results() -> list[str]:
    """Season names (e.g. ["2026"]) that have at least one race_events
    row — for the Results page's season picker, so it doesn't offer a
    season (like 2025, which only exists as F1 scoring reference data
    for the mock draft) that could never show anything but an empty
    state."""
    rows = admin_client().table("race_events").select("seasons(name)").execute().data
    names = {row["seasons"]["name"] for row in rows if row.get("seasons")}
    return sorted(names, key=int, reverse=True)


def get_sim_session_details_by_round(season_id: str) -> dict[int, dict]:
    """Real per-round iRacing session detail (event metadata + full
    per-driver results), keyed by ff_round_number — derived entirely
    from an actual CSV import, never placeholder data. A round missing
    from this dict has no real import yet, which the schedule page uses
    to decide whether to show that round's "i" info button at all,
    rather than showing made-up data for a round nothing's actually
    been uploaded for. A handful of queries total regardless of season
    length — every non-superseded race_event this season, then every
    result row and every awarded-points row for all of them at once.
    Each result's awarded_points is the site's own Sim Racing scoring
    for that round (sim_points_awarded), not iRacing's native
    iracing_points/iracing_club_points, which are kept separately for
    reference."""
    client = admin_client()
    events = (
        client.table("race_events")
        .select("*")
        .eq("season_id", season_id)
        .eq("is_superseded", False)
        .execute()
        .data
    )
    if not events:
        return {}

    event_ids = [e["id"] for e in events]
    results = (
        client.table("race_results")
        .select(
            "race_event_id, finish_position, start_position, iracing_display_name, "
            "car_name, car_class, car_number, status, interval, laps_led, "
            "laps_completed, incidents, qualify_time, average_lap_time, "
            "fastest_lap_time, fastest_lap_number, iracing_points, "
            "iracing_club_points, old_irating, new_irating, is_ai, participant_id, "
            "participants(display_name)"
        )
        .in_("race_event_id", event_ids)
        .order("finish_position")
        .execute()
        .data
    )
    results_by_event: dict[str, list[dict]] = defaultdict(list)
    for row in results:
        results_by_event[row["race_event_id"]].append(row)

    awarded_points_rows = (
        client.table("sim_points_awarded")
        .select("race_event_id, participant_id, points")
        .in_("race_event_id", event_ids)
        .execute()
        .data
    )
    points_by_event_participant: dict[tuple[str, str], float] = {
        (row["race_event_id"], row["participant_id"]): row["points"] for row in awarded_points_rows
    }

    team_by_participant_id: dict[str, dict] = {}
    for pair in get_pairs(season_id):
        for member in pair["constructor_members"]:
            team_by_participant_id[member["participant_id"]] = {
                "team_name": pair["name"],
                "team_logo_url": pair["logo_url"],
            }

    detail_by_round: dict[int, dict] = {}
    for event in events:
        round_number = event["ff_round_number"]
        if round_number is None:
            continue

        results = [
            {
                "participant_id": row["participant_id"],
                "position": row["finish_position"],
                "start_position": row["start_position"],
                "driver_name": (
                    row["participants"]["display_name"]
                    if row["participants"]
                    else row["iracing_display_name"]
                ),
                "car": row["car_name"],
                "car_class": row["car_class"],
                "car_number": row["car_number"],
                "status": row["status"],
                "interval": _format_gap_display(row["interval"]),
                "laps_led": row["laps_led"],
                "laps_completed": row["laps_completed"],
                "incidents": row["incidents"],
                "qualify_time": row["qualify_time"],
                "average_lap_time": row["average_lap_time"],
                "fastest_lap_time": row["fastest_lap_time"],
                "fastest_lap_number": row["fastest_lap_number"],
                "iracing_points": row["iracing_points"],
                "iracing_club_points": row["iracing_club_points"],
                "old_irating": row["old_irating"],
                "new_irating": row["new_irating"],
                "is_ai": row["is_ai"],
                "team_name": team_by_participant_id.get(row["participant_id"], {}).get("team_name"),
                "team_logo_url": team_by_participant_id.get(row["participant_id"], {}).get("team_logo_url"),
                "awarded_points": points_by_event_participant.get((row["race_event_id"], row["participant_id"])),
                "is_fastest_lap": False,
            }
            for row in results_by_event.get(event["id"], [])
        ]

        lap_seconds = [
            (i, _parse_lap_time_seconds(r["fastest_lap_time"]))
            for i, r in enumerate(results)
        ]
        timed = [(i, s) for i, s in lap_seconds if s is not None]
        if timed:
            fastest_index, _ = min(timed, key=lambda pair: pair[1])
            results[fastest_index]["is_fastest_lap"] = True

        detail_by_round[round_number] = {
            "track": event["track"],
            "series": event["series"],
            "start_time": event["start_time"],
            "iracing_season_year": event["iracing_season_year"],
            "iracing_season_quarter": event["iracing_season_quarter"],
            "race_week": event["race_week"],
            "strength_of_field": event["strength_of_field"],
            "special_event_type": event["special_event_type"],
            # Real conditions parsed at import time (iracing_ingest.py's
            # _parse_weather) — None for an import predating this field,
            # in which case the caller falls back to its own admin-curated
            # override dicts instead of showing a blank.
            "sim_temperature_f": event.get("sim_temperature_f"),
            "sim_conditions": event.get("sim_conditions"),
            "sim_humidity": event.get("sim_humidity"),
            "sim_wind": event.get("sim_wind"),
            "sim_rain_chance": event.get("sim_rain_chance"),
            "sim_track_water": event.get("sim_track_water"),
            "results": results,
        }
    return detail_by_round


def _format_lap_seconds(seconds: float | None) -> str | None:
    """Inverse of _parse_lap_time_seconds, for displaying a computed
    value (an average, a gap) back in the site's own "1:35.381" form."""
    if seconds is None:
        return None
    minutes, rest = divmod(seconds, 60)
    return f"{int(minutes)}:{rest:06.3f}" if minutes else f"{rest:.3f}"


def compute_race_summary(detail: dict) -> dict:
    """Podium(s)/awards/stats for the Race Summary box on a round's
    results page — derived entirely from that round's own results, never
    a second source of truth. Split into a podium per car_class only
    when a race actually ran more than one class (today's single-class
    FIA F4 series never does) — multiclass sim events would otherwise
    need their Pro/Am splits hand-maintained somewhere, which this avoids
    by reading the classes straight off the results themselves."""
    results = detail["results"]

    class_names = sorted({r["car_class"] for r in results if r["car_class"]})
    podiums = []
    groups = [(None, results)] if len(class_names) <= 1 else [
        (name, [r for r in results if r["car_class"] == name]) for name in class_names
    ]
    for class_name, group in groups:
        ranked = sorted(
            (r for r in group if r["position"] is not None),
            key=lambda r: r["position"],
        )[:3]
        if not ranked:
            continue
        leader_interval = ranked[0]["interval"]
        podiums.append(
            {
                "class_name": class_name,
                "drivers": [
                    {
                        "class_position": i + 1,
                        "driver_name": r["driver_name"],
                        "car_number": r["car_number"],
                        "car": r["car"],
                        "team_name": r["team_name"],
                        "team_logo_url": r["team_logo_url"],
                        "fastest_lap_time": r["fastest_lap_time"],
                        "interval": "Leader" if i == 0 else (r["interval"] or "—"),
                        "incidents": r["incidents"],
                    }
                    for i, r in enumerate(ranked)
                ],
            }
        )

    fastest_lap = next((r for r in results if r["is_fastest_lap"]), None)
    cleanest_drive = min(
        (r for r in results if r["incidents"] is not None), key=lambda r: r["incidents"], default=None
    )
    gains = [
        (r, r["start_position"] - r["position"])
        for r in results
        if r["start_position"] is not None and r["position"] is not None
    ]
    positions_gained, positions_gained_value = max(gains, key=lambda pair: pair[1], default=(None, None))
    pole_position = next((r for r in results if r["start_position"] == 1), None)
    most_laps_led = max(
        (r for r in results if r["laps_led"]), key=lambda r: r["laps_led"], default=None
    )
    consistency = [
        (r, _parse_lap_time_seconds(r["average_lap_time"]) - _parse_lap_time_seconds(r["fastest_lap_time"]))
        for r in results
        if _parse_lap_time_seconds(r["average_lap_time"]) is not None
        and _parse_lap_time_seconds(r["fastest_lap_time"]) is not None
    ]
    most_consistent, most_consistent_value = min(consistency, key=lambda pair: pair[1], default=(None, None))

    awards = {
        "fastest_lap": fastest_lap,
        "cleanest_drive": cleanest_drive,
        "positions_gained": positions_gained,
        "positions_gained_value": positions_gained_value,
        "pole_position": pole_position,
        "most_laps_led": most_laps_led,
        "most_consistent": most_consistent,
        "most_consistent_value": _format_lap_seconds(most_consistent_value),
    }

    total_laps = max((r["laps_completed"] for r in results if r["laps_completed"]), default=None)
    half = total_laps / 2 if total_laps else None
    over_half_distance = sum(
        1 for r in results if half is not None and r["laps_completed"] and r["laps_completed"] >= half
    )
    # On the lead lap, i.e. not a lap down on the leader — same count as
    # the race leader's own laps_completed (total_laps above), distinct
    # from over_half_distance's more lenient "didn't fall out early"
    # read used by the results page's own Race Statistics panel.
    on_lead_lap = (
        sum(1 for r in results if r["laps_completed"] == total_laps) if total_laps is not None else None
    )
    lap_leaders = sum(1 for r in results if r["laps_led"])
    incidents = [r["incidents"] for r in results if r["incidents"] is not None]
    avg_lap_seconds = [
        s for s in (_parse_lap_time_seconds(r["average_lap_time"]) for r in results) if s is not None
    ]

    stats = {
        "over_half_distance": over_half_distance,
        "on_lead_lap": on_lead_lap,
        "lap_leaders": lap_leaders,
        "total_drivers": len(results),
        "clean_drivers": sum(1 for inc in incidents if inc == 0),
        "avg_incidents": round(sum(incidents) / len(incidents), 1) if incidents else None,
        "avg_lap": _format_lap_seconds(sum(avg_lap_seconds) / len(avg_lap_seconds)) if avg_lap_seconds else None,
        "total_laps": total_laps,
    }

    return {"podiums": podiums, "awards": awards, "stats": stats}


def compute_track_records(track_name: str) -> dict | None:
    """All-time records at this specific track, across every season with
    real sim results — not just one round's own awards (compute_race_summary
    above), but the best/most ever posted here. Fastest lap, cleanest
    drive, and biggest position gain are single-race bests (the one
    standout drive, so showing the year it happened is meaningful); most
    wins, most laps led, and most consistent are career aggregates at this
    track (summed/counted/averaged per driver across every race they've
    run here) — running totals that keep accumulating as more seasons are
    raced, so unlike the single-race bests there's no one "year it was
    set" worth displaying. None if this track has no results anywhere yet
    (most 2027 tracks, since only a handful repeat from 2026's partial
    season — see get_season_timeline's track_name)."""
    all_results: list[dict] = []
    for season_name in list_seasons_with_sim_results():
        for race in get_season_timeline(int(season_name)):
            if race["track_name"] != track_name:
                continue
            detail = race["sim_session_detail"]
            if detail and detail["results"]:
                all_results.extend(dict(r, _season=season_name) for r in detail["results"])

    if not all_results:
        return None

    fastest_lap = min(
        (r for r in all_results if _parse_lap_time_seconds(r["fastest_lap_time"]) is not None),
        key=lambda r: _parse_lap_time_seconds(r["fastest_lap_time"]),
        default=None,
    )
    cleanest_drive = min(
        (r for r in all_results if r["incidents"] is not None), key=lambda r: r["incidents"], default=None
    )
    gains = [
        (r, r["start_position"] - r["position"])
        for r in all_results
        if r["start_position"] is not None and r["position"] is not None
    ]
    positions_gained, positions_gained_value = max(gains, key=lambda pair: pair[1], default=(None, None))

    wins_by_driver: Counter[str] = Counter()
    laps_led_by_driver: Counter[str] = Counter()
    consistency_by_driver: dict[str, list[float]] = defaultdict(list)
    for r in all_results:
        name = r["driver_name"]
        if r["position"] == 1:
            wins_by_driver[name] += 1
        if r["laps_led"]:
            laps_led_by_driver[name] += r["laps_led"]
        avg_seconds = _parse_lap_time_seconds(r["average_lap_time"])
        fastest_seconds = _parse_lap_time_seconds(r["fastest_lap_time"])
        if avg_seconds is not None and fastest_seconds is not None:
            consistency_by_driver[name].append(avg_seconds - fastest_seconds)

    # Career totals are ties far more often than single-race bests (a
    # handful of races at a track makes "2 wins apiece" common) — list
    # every driver at the record value rather than silently picking one,
    # which is what a plain max()/min() would do.
    most_wins_count = max(wins_by_driver.values(), default=None)
    most_wins_names = _tied_names(wins_by_driver, most_wins_count)
    most_laps_led_count = max(laps_led_by_driver.values(), default=None)
    most_laps_led_names = _tied_names(laps_led_by_driver, most_laps_led_count)
    consistency_avgs = {name: sum(vals) / len(vals) for name, vals in consistency_by_driver.items()}
    most_consistent_avg = min(consistency_avgs.values(), default=None)
    most_consistent_names = _tied_names(consistency_avgs, most_consistent_avg)

    return {
        "fastest_lap": fastest_lap,
        "fastest_lap_year": fastest_lap["_season"] if fastest_lap else None,
        "cleanest_drive": cleanest_drive,
        "cleanest_drive_year": cleanest_drive["_season"] if cleanest_drive else None,
        "positions_gained": positions_gained,
        "positions_gained_value": positions_gained_value,
        "positions_gained_year": positions_gained["_season"] if positions_gained else None,
        "most_wins_names": most_wins_names,
        "most_wins_count": most_wins_count,
        "most_laps_led_names": most_laps_led_names,
        "most_laps_led_count": most_laps_led_count,
        "most_consistent_names": most_consistent_names,
        "most_consistent_value": _format_lap_seconds(most_consistent_avg),
    }


def _tied_names(value_by_driver: dict[str, float], record_value: float | None) -> list[str]:
    """Every driver sitting at the record value, alphabetical — not just
    whichever one happened to be seen first."""
    if record_value is None:
        return []
    return sorted(name for name, value in value_by_driver.items() if value == record_value)


SEASON_AWARD_CATEGORIES = (
    "most_wins",
    "cleanest_drive",
    "fastest_lap",
    "pole_position",
    "most_laps_led",
    "most_consistent",
    "positions_gained",
)


def _tied_award_rows(results: list[dict]) -> dict[str, list[tuple[dict, str]]]:
    """Every driver who won each of the seven awards in one race's own
    results, paired with a short human-readable detail of *how* (e.g.
    "1:56.845" for a fastest lap, "4 inc" for a clean drive) — unlike
    compute_race_summary's single pick per award (which just takes
    whichever tied row min()/max() happens to see first), a race where
    two drivers logged the exact same incident count both get credit for
    Cleanest Drive here, since that's what feeds the season tally below
    (compute_season_award_tallies) and a silently-dropped tie would
    undercount a driver's real total. The detail string is what the
    Season Stats box's hover tooltip shows per qualifying race."""
    fastest_candidates = [
        (r, s) for r in results if (s := _parse_lap_time_seconds(r["fastest_lap_time"])) is not None
    ]
    clean_candidates = [(r, r["incidents"]) for r in results if r["incidents"] is not None]
    gain_candidates = [
        (r, r["start_position"] - r["position"])
        for r in results
        if r["start_position"] is not None and r["position"] is not None
    ]
    gain_candidates = [(r, g) for r, g in gain_candidates if g > 0]
    led_candidates = [(r, r["laps_led"]) for r in results if r["laps_led"]]
    consistency_candidates = [
        (r, avg - fastest)
        for r in results
        if (avg := _parse_lap_time_seconds(r["average_lap_time"])) is not None
        and (fastest := _parse_lap_time_seconds(r["fastest_lap_time"])) is not None
    ]

    def _tied_at(pairs: list[tuple[dict, float]], pick) -> list[tuple[dict, float]]:
        if not pairs:
            return []
        best = pick(value for _, value in pairs)
        return [(r, value) for r, value in pairs if value == best]

    return {
        "most_wins": [(r, "Race winner") for r in results if r["position"] == 1],
        "fastest_lap": [(r, r["fastest_lap_time"]) for r, _ in _tied_at(fastest_candidates, min)],
        "cleanest_drive": [(r, f"{inc} inc") for r, inc in _tied_at(clean_candidates, min)],
        "pole_position": [(r, "Pole position") for r in results if r["start_position"] == 1],
        "most_laps_led": [(r, f"{led} laps led") for r, led in _tied_at(led_candidates, max)],
        "most_consistent": [
            (r, f"±{_format_lap_seconds(gap)}") for r, gap in _tied_at(consistency_candidates, min)
        ],
        "positions_gained": [(r, f"+{gain} positions") for r, gain in _tied_at(gain_candidates, max)],
    }


def compute_season_award_tallies(season: int, scope: str) -> list[dict]:
    """How many races each driver has won each of the seven awards —
    scope="season" counts every result from this one season, full stop
    (not just the rounds raced before whichever round's results page
    happens to be open); scope="all_time" adds every other season with
    results on top of that. Returns one dict per category in
    SEASON_AWARD_CATEGORIES order, each holding that category's drivers
    ranked by win count (ties broken alphabetically, same philosophy as
    compute_track_records); each ranking also carries a "races" list
    (newest first) of every qualifying race — track, date, and the
    _tied_award_rows detail string — for the Season Stats box's hover
    tooltip."""
    seasons_to_scan = (
        [str(season)] if scope == "season" else list_seasons_with_sim_results()
    )

    tallies: dict[str, Counter[str]] = {category: Counter() for category in SEASON_AWARD_CATEGORIES}
    races_by_driver: dict[str, dict[str, list[tuple[datetime, dict]]]] = {
        category: defaultdict(list) for category in SEASON_AWARD_CATEGORIES
    }
    for season_name in seasons_to_scan:
        for race in get_season_timeline(int(season_name)):
            detail = race["sim_session_detail"]
            if not detail or not detail["results"]:
                continue
            tied = _tied_award_rows(detail["results"])
            for category, pairs in tied.items():
                for r, label in pairs:
                    name = r["driver_name"]
                    tallies[category][name] += 1
                    races_by_driver[category][name].append(
                        (
                            race["sim_datetime"],
                            {
                                "track_name": race["track_name"],
                                "date": race["sim_datetime"].strftime("%d %b %Y"),
                                "detail": label,
                            },
                        )
                    )

    result = []
    for category in SEASON_AWARD_CATEGORIES:
        rankings = [
            {
                "driver_name": name,
                "count": count,
                "races": [
                    race
                    for _, race in sorted(
                        races_by_driver[category][name], key=lambda pair: pair[0], reverse=True
                    )
                ],
            }
            for name, count in tallies[category].items()
        ]
        rankings.sort(key=lambda row: (-row["count"], row["driver_name"]))
        result.append({"category": category, "rankings": rankings})
    return result


def _merge_schedule_with_results(
    season_name: str,
    schedule: list[dict],
    now: datetime,
    paid_track_names: set[str] = frozenset(),
    track_turns: dict[str, int] | None = None,
    track_lap_distances: dict[str, float] | None = None,
    sim_session_details: dict[int, dict] | None = None,
) -> list[dict]:
    track_turns = track_turns or {}
    track_lap_distances = track_lap_distances or {}
    sim_session_details = sim_session_details or {}
    races = []
    next_assigned = False
    next_sim_assigned = False
    for race in schedule:
        race_dt = _race_datetime(race)
        is_past = race_dt < now
        is_next = (not is_past) and (not next_assigned)
        next_assigned = next_assigned or is_next

        formatted = _format_race(season_name, race, race_dt)
        formatted["is_past"] = is_past
        formatted["is_next"] = is_next
        formatted["sim_race_canceled_reason"] = CANCELED_SIM_ROUNDS.get(season_name, {}).get(
            formatted["round_number"]
        )

        # Deliberately its own flag, not is_next above: is_next tracks
        # the real F1 race itself, which is_past is based on — the sim
        # race runs the same Sunday but later that evening (see
        # SIM_RACE_HOUR/MINUTE), so for the gap between the real race
        # finishing and that evening's sim race, is_next has already
        # flipped to the following round even though this round's own
        # sim race hasn't happened yet. The schedule page's countdown
        # needs the sim race's own actual next-up round instead.
        # A canceled round is skipped here too, so the countdown moves
        # straight on to the next round that's actually happening.
        is_next_sim_race = (
            (formatted["sim_datetime"] >= now)
            and (not next_sim_assigned)
            and not formatted["sim_race_canceled_reason"]
        )
        next_sim_assigned = next_sim_assigned or is_next_sim_race
        formatted["is_next_sim_race"] = is_next_sim_race

        # Also its own flag: the schedule page's "Past Races"/complete
        # styling is about the league's own sim race, not the real F1
        # one is_past tracks — normally identical (same Sunday, sim just
        # later that evening) but a round whose sim race was pushed to a
        # later date (SIM_RACE_DATE_OVERRIDE_BY_ROUND) needs to keep
        # reading as "next"/not-complete on the schedule page even once
        # its real F1 race has already happened. is_past itself stays
        # real-race-based since the admin F1-results-import picker
        # depends on whether real results actually exist to import.
        formatted["is_sim_past"] = formatted["sim_datetime"] < now

        track_name, _ = _split_track_name(formatted["iracing_track"])
        formatted["track_name"] = track_name
        formatted["iracing_track_is_paid"] = track_name in paid_track_names
        formatted["track_turns"] = track_turns.get(track_name)
        formatted["track_lap_distance_mi"] = track_lap_distances.get(track_name)

        # Real per-round session detail (event + full results), not
        # placeholder data — a round has no entry here (and the schedule
        # page shows no dropdown at all for it) until an actual iRacing
        # CSV import exists for it.
        session_detail = sim_session_details.get(formatted["round_number"])
        formatted["sim_session_detail"] = session_detail
        formatted["race_summary"] = (
            compute_race_summary(session_detail) if session_detail and session_detail["results"] else None
        )

        # Prefer real conditions parsed from the import itself (see
        # iracing_ingest.py's _parse_weather) over the admin-curated
        # override dicts below — those dicts exist only as a placeholder
        # for rounds imported before this field existed, or hand-entered
        # ahead of an upload.
        formatted["sim_temperature_f"] = (
            (session_detail or {}).get("sim_temperature_f")
            if session_detail and session_detail.get("sim_temperature_f") is not None
            else SIM_TEMPERATURE_BY_ROUND.get(season_name, {}).get(
                formatted["round_number"], SIM_TEMPERATURE_F
            )
        )
        formatted["sim_conditions"] = (
            session_detail.get("sim_conditions")
            if session_detail and session_detail.get("sim_conditions") is not None
            else SIM_CONDITIONS_BY_ROUND.get(season_name, {}).get(
                formatted["round_number"], SIM_CONDITIONS
            )
        )
        formatted["sim_humidity"] = (
            session_detail.get("sim_humidity")
            if session_detail and session_detail.get("sim_humidity") is not None
            else SIM_HUMIDITY_BY_ROUND.get(season_name, {}).get(formatted["round_number"])
        )
        formatted["sim_wind"] = (
            session_detail.get("sim_wind")
            if session_detail and session_detail.get("sim_wind") is not None
            else SIM_WIND_BY_ROUND.get(season_name, {}).get(formatted["round_number"])
        )
        formatted["sim_rain_chance"] = (
            session_detail.get("sim_rain_chance")
            if session_detail and session_detail.get("sim_rain_chance") is not None
            else SIM_RAIN_CHANCE_BY_ROUND.get(season_name, {}).get(formatted["round_number"])
        )
        formatted["sim_track_water"] = (
            session_detail.get("sim_track_water")
            if session_detail and session_detail.get("sim_track_water") is not None
            else SIM_TRACK_WATER_BY_ROUND.get(season_name, {}).get(formatted["round_number"])
        )
        formatted["sim_laps"] = sim_race_laps(season_name, formatted["round_number"])

        races.append(formatted)

    races.sort(key=lambda r: r["race_datetime"])
    return races


def get_season_timeline(season: int, *, now: datetime | None = None) -> list[dict]:
    now = now or datetime.now(timezone.utc)
    schedule = _season_schedule(season)

    client = public_client()
    season_row = client.table("seasons").select("id").eq("name", str(season)).execute()
    season_id = season_row.data[0]["id"] if season_row.data else None

    sim_session_details: dict[int, dict] = {}
    if season_id:
        sim_session_details = get_sim_session_details_by_round(season_id)

    paid_track_names = _get_paid_track_names()
    track_turns = _get_track_turns()
    track_lap_distances = _get_track_lap_distances()
    return _merge_schedule_with_results(
        str(season),
        schedule,
        now,
        paid_track_names=paid_track_names,
        track_turns=track_turns,
        track_lap_distances=track_lap_distances,
        sim_session_details=sim_session_details,
    )
