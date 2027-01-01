"""
F1 schedule data for the Formula Tour section. `get_upcoming_races`
and `get_season_timeline` read each season's real-world Grand Prix
calendar, plus every admin-curated sim-race override (iRacing track
assignment, lap counts, placeholder weather ahead of a real import,
canceled rounds, etc), from the `schedule_rounds` table (one row per
season+round) via `get_schedule_rounds` — this used to be a frozen
per-season dict plus a dozen admin-curated override dicts, migrated to
the database so the admin hub can edit them directly instead of a code
change (see database/schema.sql's schedule_rounds table). What's left
on the public side is calendar flavor only (round name, date, host
country) plus `get_season_timeline`'s merge of real results from our
own iRacing imports — reads go through `admin_client()` (schedule_rounds
has no public RLS policy, same posture as race_events, even though some
of this data ends up on public pages).
"""

from __future__ import annotations

import re
from collections import Counter, defaultdict
from datetime import date, datetime, timezone
from pathlib import Path

from app.db.supabase_client import admin_client, public_client
from app.services.constructor_draft import get_pairs
from app.services.draft import LEAGUE_TIMEZONE, get_season_id
from app.services.driver_photos import track_art_slug

TRACK_IMAGE_DIR = Path(__file__).resolve().parent.parent / "static" / "img" / "tracks"


def get_schedule_rounds(season_id: str) -> dict[int, dict]:
    """season_id -> {round_number: schedule_rounds row} for every round
    on this season's calendar — the database-backed replacement for the
    dozen per-round dicts this module used to hardcode (see module
    docstring). Read via admin_client() since schedule_rounds has no
    public RLS policy."""
    rows = (
        admin_client()
        .table("schedule_rounds")
        .select("*")
        .eq("season_id", season_id)
        .execute()
        .data
    )
    return {row["round_number"]: row for row in rows}


def list_schedule_rounds_for_admin(season_id: str) -> list[dict]:
    """Every round of this season's schedule, ascending by round number —
    raw schedule_rounds columns (not get_season_timeline's merged/
    formatted shape) for the admin Schedule section's list view."""
    return (
        admin_client()
        .table("schedule_rounds")
        .select("*")
        .eq("season_id", season_id)
        .order("round_number")
        .execute()
        .data
    )


def get_schedule_round(round_id: str) -> dict | None:
    result = admin_client().table("schedule_rounds").select("*").eq("id", round_id).execute()
    return result.data[0] if result.data else None


def _schedule_round_fields(
    *,
    race_name: str,
    circuit_name: str,
    locality: str,
    country: str,
    race_date: str,
    race_time: str,
    f1_laps: int | None,
    iracing_track: str | None,
    sim_race_date_override: str | None,
    sim_laps_override: int | None,
    sim_temperature_f: int | None,
    sim_conditions: str | None,
    sim_humidity: str | None,
    sim_wind: str | None,
    sim_rain_chance: str | None,
    sim_track_water: str | None,
    sim_race_canceled_reason: str | None,
) -> dict:
    return {
        "race_name": race_name,
        "circuit_name": circuit_name,
        "locality": locality,
        "country": country,
        "race_date": race_date,
        "race_time": race_time,
        "f1_laps": f1_laps,
        "iracing_track": iracing_track,
        "sim_race_date_override": sim_race_date_override,
        "sim_laps_override": sim_laps_override,
        "sim_temperature_f": sim_temperature_f,
        "sim_conditions": sim_conditions,
        "sim_humidity": sim_humidity,
        "sim_wind": sim_wind,
        "sim_rain_chance": sim_rain_chance,
        "sim_track_water": sim_track_water,
        "sim_race_canceled_reason": sim_race_canceled_reason,
    }


def create_schedule_round(season_id: str, round_number: int, **fields) -> dict:
    """Keyed on the (season_id, round_number) unique constraint — so
    re-submitting the "Add Round" form with a round number that already
    exists for this season corrects that round in place instead of
    erroring. **fields are _schedule_round_fields's keyword args."""
    result = (
        admin_client()
        .table("schedule_rounds")
        .upsert(
            {"season_id": season_id, "round_number": round_number, **_schedule_round_fields(**fields)},
            on_conflict="season_id,round_number",
        )
        .execute()
    )
    return result.data[0]


def update_schedule_round(round_id: str, round_number: int, **fields) -> dict:
    """Edits an existing round by its own row id — unlike
    create_schedule_round, so renumbering a round (round_number is
    itself editable) updates that row in place rather than upserting a
    second one under the new number. Raises postgrest.exceptions.APIError
    (code 23505) if the new round_number collides with a different
    existing round in the same season."""
    result = (
        admin_client()
        .table("schedule_rounds")
        .update({"round_number": round_number, **_schedule_round_fields(**fields)})
        .eq("id", round_id)
        .execute()
    )
    return result.data[0]


# Generic fallback weather, used only when a round has no real import yet
# *and* schedule_rounds has no admin-entered placeholder for it either.
SIM_TEMPERATURE_F = 80
SIM_CONDITIONS = "No rain"

def sim_race_laps(round_row: dict) -> int | None:
    """This round's sim race distance — schedule_rounds.sim_laps_override
    when the admin has set one (e.g. the sim track was swapped to
    something with a different lap length than the real-world circuit),
    otherwise 50% of the real F1 race's lap count, rounded down."""
    if round_row.get("sim_laps_override") is not None:
        return round_row["sim_laps_override"]
    f1_laps = round_row.get("f1_laps")
    return f1_laps // 2 if f1_laps else None


# Short, recognizable nicknames for a round's iracing_track value — keyed
# by the venue name only, with any " — <layout>" suffix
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
    "Circuit Zandvoort": "Zandvoort",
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
    "World Wide Technology Raceway (Gateway)": "Gateway",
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
    " — " or " - " on — schedule_rounds.iracing_track uses an em dash,
    but race_events.track's raw iRacing import uses a plain hyphen for
    the same separator) and maps the remaining venue name to a short
    nickname via TRACK_SHORT_NAME, falling back to the stripped name
    itself for any venue not in that dict."""
    if not iracing_track:
        return iracing_track
    base_name = re.split(r" — | - ", iracing_track, maxsplit=1)[0]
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


def _race_datetime(round_row: dict) -> datetime:
    return datetime.fromisoformat(f"{round_row['race_date']}T{round_row['race_time']}+00:00")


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
    slug = track_art_slug(track_name)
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
    slug = track_art_slug(track_name)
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
    slug = track_art_slug(track_name)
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
    slug = track_art_slug(track_name)
    if not (TRACK_IMAGE_DIR / f"{slug}-map.png").is_file():
        return None
    return f"/static/img/tracks/{slug}-map.png"


# schedule_rounds.country strings -> ISO 3166-1 alpha-2 code, for the
# schedule page's Grand Prix flag. Covers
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


def _format_race(round_row: dict, race_dt: datetime) -> dict:
    sim_date_override = round_row.get("sim_race_date_override")
    sim_date = date.fromisoformat(sim_date_override) if sim_date_override else _sim_race_date(race_dt)
    iracing_track = round_row.get("iracing_track")
    return {
        "round_number": round_row["round_number"],
        "race_name": round_row["race_name"],
        "circuit_name": round_row["circuit_name"],
        "country": round_row["country"],
        "country_flag_url": country_flag_url(round_row["country"]),
        "location": f"{round_row['locality']}, {round_row['country']}",
        "race_datetime": race_dt,
        "race_date": f"{race_dt:%b} {race_dt.day}, {race_dt:%Y}",
        "race_date_iso": f"{race_dt:%Y-%m-%d}",
        "iracing_track": iracing_track,
        "track_short_name": track_short_name(iracing_track) or round_row["circuit_name"],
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
    later date (schedule_rounds.sim_race_date_override) needs to stay
    "upcoming" even once its real F1 race has already happened."""
    now = now or datetime.now(timezone.utc)
    season_id = get_season_id(str(season))
    rounds = get_schedule_rounds(season_id) if season_id else {}

    upcoming = []
    for round_row in rounds.values():
        race_dt = _race_datetime(round_row)
        formatted = _format_race(round_row, race_dt)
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
    schedule_rounds_by_number: dict[int, dict],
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
    for round_row in sorted(schedule_rounds_by_number.values(), key=lambda r: r["round_number"]):
        race_dt = _race_datetime(round_row)
        is_past = race_dt < now
        is_next = (not is_past) and (not next_assigned)
        next_assigned = next_assigned or is_next

        formatted = _format_race(round_row, race_dt)
        formatted["is_past"] = is_past
        formatted["is_next"] = is_next
        formatted["sim_race_canceled_reason"] = round_row.get("sim_race_canceled_reason")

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
        # later date (schedule_rounds.sim_race_date_override) needs to
        # keep reading as "next"/not-complete on the schedule page even
        # once its real F1 race has already happened. is_past itself
        # stays real-race-based since the admin F1-results-import picker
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
        # iracing_ingest.py's _parse_weather) over this round's own
        # schedule_rounds sim_* columns — those exist only as a
        # placeholder for rounds imported before this field existed, or
        # hand-entered ahead of an upload.
        formatted["sim_temperature_f"] = (
            (session_detail or {}).get("sim_temperature_f")
            if session_detail and session_detail.get("sim_temperature_f") is not None
            else round_row.get("sim_temperature_f") if round_row.get("sim_temperature_f") is not None
            else SIM_TEMPERATURE_F
        )
        formatted["sim_conditions"] = (
            session_detail.get("sim_conditions")
            if session_detail and session_detail.get("sim_conditions") is not None
            else round_row.get("sim_conditions") if round_row.get("sim_conditions") is not None
            else SIM_CONDITIONS
        )
        formatted["sim_humidity"] = (
            session_detail.get("sim_humidity")
            if session_detail and session_detail.get("sim_humidity") is not None
            else round_row.get("sim_humidity")
        )
        formatted["sim_wind"] = (
            session_detail.get("sim_wind")
            if session_detail and session_detail.get("sim_wind") is not None
            else round_row.get("sim_wind")
        )
        formatted["sim_rain_chance"] = (
            session_detail.get("sim_rain_chance")
            if session_detail and session_detail.get("sim_rain_chance") is not None
            else round_row.get("sim_rain_chance")
        )
        formatted["sim_track_water"] = (
            session_detail.get("sim_track_water")
            if session_detail and session_detail.get("sim_track_water") is not None
            else round_row.get("sim_track_water")
        )
        formatted["sim_laps"] = sim_race_laps(round_row)

        races.append(formatted)

    races.sort(key=lambda r: r["race_datetime"])
    return races


def get_season_timeline(season: int, *, now: datetime | None = None) -> list[dict]:
    now = now or datetime.now(timezone.utc)
    season_id = get_season_id(str(season))
    rounds = get_schedule_rounds(season_id) if season_id else {}

    sim_session_details: dict[int, dict] = {}
    if season_id:
        sim_session_details = get_sim_session_details_by_round(season_id)

    paid_track_names = _get_paid_track_names()
    track_turns = _get_track_turns()
    track_lap_distances = _get_track_lap_distances()
    return _merge_schedule_with_results(
        rounds,
        now,
        paid_track_names=paid_track_names,
        track_turns=track_turns,
        track_lap_distances=track_lap_distances,
        sim_session_details=sim_session_details,
    )
