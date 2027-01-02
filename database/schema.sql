-- Formula Fantasy — Core Schema
-- Target: Supabase (Postgres + Row Level Security)
--
-- Design notes:
-- - Raw results are immutable once imported; corrections supersede rather
--   than mutate, so standings can always be recomputed from source data.
-- - Every "points" table is a *derived* table, not hand-edited — if scoring
--   rules change, recompute from race_results, don't patch totals directly.
-- - Constructor pairing is intentionally NOT hard-coded to exactly 2
--   members (league size is 11, which doesn't split evenly) — see the
--   constructor_members join table below.

-- ============================================================
-- Auth / Identity
-- ============================================================

-- Supabase Auth (auth.users) handles login. This table extends it with
-- league-specific profile data and links to the stable iRacing identity.
create table public.participants (
    id uuid primary key default gen_random_uuid(),
    auth_user_id uuid unique references auth.users(id) on delete set null,

    display_name text not null,
    role text not null default 'member'
        check (role in ('owner', 'admin', 'dot_member', 'member')),
    is_active boolean not null default true,

    -- Mirrors auth.users.email so admin views (pending-approval list,
    -- member roster) can show contact info without a service-role call
    -- into auth.users. Nullable during the Discord-to-email migration
    -- window: existing Discord-only members have none until they set
    -- one up from /profile. Unique like iracing_cust_id — Postgres
    -- treats multiple NULLs as distinct, so many not-yet-migrated rows
    -- coexist fine.
    email text unique,

    -- Stable iRacing identity — the key CSV rows are matched against.
    -- Nullable: a participant can exist before their iRacing account is linked.
    iracing_cust_id bigint unique,
    iracing_display_name text,

    -- The member's own iRacing car number, reserved via the Car Numbers
    -- page (or /profile) and shown next to their name in standings.
    -- Unique among active members — see participants_car_number_active
    -- below — so a number has exactly one owner at a time.
    car_number int,
    -- When car_number was last claimed/renewed. Drives the "New" badge
    -- (recently claimed) and the December-to-12/31 expiry reminder on
    -- the Car Numbers page; cleared to null alongside car_number.
    car_number_assigned_at timestamptz,

    created_at timestamptz not null default now(),
    updated_at timestamptz not null default now()
);

comment on table public.participants is
    'A Formula Fantasy league member. auth_user_id links to Supabase Auth; '
    'iracing_cust_id is the stable key for matching iRacing CSV rows.';

-- At most one Owner can ever exist, enforced independently of the app layer.
create unique index participants_one_owner_only on public.participants ((true))
    where role = 'owner';

-- A car number belongs to at most one active member at a time (the Car
-- Numbers page enforces reservations; inactive members' old numbers don't
-- block anyone since they're excluded here).
create unique index participants_car_number_active on public.participants (car_number)
    where is_active;

-- ============================================================
-- Seasons
-- ============================================================

create table public.seasons (
    id uuid primary key default gen_random_uuid(),
    name text not null,                    -- e.g. '2027'
    is_active boolean not null default false,
    draft_locked boolean not null default false,
    draft_scheduled_at timestamptz,        -- powers the site-wide header countdown banner; null once the draft is launched or unset
    car_image text,                        -- /static/img/<car_image> — the car model raced this season (e.g. 'formula-tour-f4.jpg'), shown on the Formula Tour landing page's "Your Season" card
    created_at timestamptz not null default now()
);

-- One row per (season, round) on the real-world F1 calendar, plus every
-- admin-curated sim-race override for that round — consolidates what
-- used to be a dozen hardcoded dicts in app/services/f1_schedule.py
-- (STATIC_RACE_CALENDAR_BY_SEASON, SIM_TEMPERATURE_BY_ROUND, etc.) into
-- one admin-editable table. A real race_events import (matched via
-- ff_round_number) always wins over this row's sim_* override columns
-- once one exists — see _merge_schedule_with_results's precedence logic.
-- Read via admin_client() like race_events, not opened up for public
-- anon reads (no RLS policy below) — same closed-by-default posture as
-- race_events, even though some of this data (round dates) ends up on
-- public pages.
create table public.schedule_rounds (
    id uuid primary key default gen_random_uuid(),
    season_id uuid not null references public.seasons(id) on delete cascade,
    round_number int not null,

    -- Real-world F1 calendar info — calendar flavor only, nothing on
    -- the site scores off this.
    race_name text not null,
    circuit_name text not null,
    locality text not null,
    country text not null,
    race_date date not null,
    race_time time not null default '00:00:00',
    f1_laps int,

    -- Sim-race admin overrides.
    iracing_track text,
    sim_race_date_override date,
    sim_laps_override int,
    sim_temperature_f int,
    sim_conditions text,
    sim_humidity text,
    sim_wind text,
    sim_rain_chance text,
    sim_track_water text,
    sim_race_canceled_reason text,

    created_at timestamptz not null default now(),
    unique (season_id, round_number)
);

-- ============================================================
-- iRacing race events + results
-- ============================================================

create table public.race_events (
    id uuid primary key default gen_random_uuid(),
    season_id uuid not null references public.seasons(id),

    -- Extracted from the export filename (eventresult_<id>_0.csv), not the
    -- CSV body — confirmed the iRacing event id is filename-only.
    iracing_event_id bigint not null unique,

    track text not null,
    series text not null,
    start_time timestamptz not null,

    -- iRacing's own season bookkeeping — separate from our `seasons` table.
    iracing_season_year int,
    iracing_season_quarter int,
    race_week int,
    strength_of_field int,
    special_event_type text,

    -- Real track conditions during the Race session, parsed from the
    -- import's own weather_result (see app/services/iracing_ingest.py's
    -- _parse_weather) — null for an import predating this field, or one
    -- with no weather data at all; the Track Details page falls back to
    -- its admin-curated override dicts in that case.
    sim_temperature_f int,
    sim_conditions text,
    sim_humidity text,
    sim_wind text,
    sim_rain_chance text,
    sim_track_water text,

    -- Maps this iRacing race to a round on the real F1 calendar. Nullable
    -- at import time — the CSV has no such link, an admin supplies it
    -- (e.g. "this counts as Round 7 — Hungary").
    ff_round_name text,
    ff_round_number int,

    -- Correction path: bad imports are superseded, never edited/deleted,
    -- so the audit trail and reproducibility guarantee both hold.
    is_superseded boolean not null default false,
    superseded_by_id uuid references public.race_events(id),

    source_filename text not null,
    imported_by uuid references public.participants(id),
    imported_at timestamptz not null default now()
);

-- Season-independent paid/free-content status for the fantasy schedule's
-- iRacing tracks (see app/services/f1_schedule.py's IRACING_TRACK_BY_ROUND).
-- Keyed by track name rather than round, so it carries forward
-- automatically when a future season reuses a track on a different round
-- — only genuinely new tracks need a manual is_paid entry.
create table public.iracing_tracks (
    name text primary key,
    is_paid boolean not null default false,
    -- Turn count for the Track Details page, read off this track's own
    -- -map.png circuit diagram (highest numbered corner marker) rather
    -- than an external official figure, so it always matches what's
    -- actually drawn on the map shown alongside it. Null for a track
    -- with no map image to count from yet.
    turns int,
    -- Length of a single lap, in miles, for the Track Details page's
    -- "Lap Distance" stat. Null for a track with no figure entered yet.
    lap_distance_mi numeric,
    updated_at timestamptz not null default now()
);

create table public.race_results (
    id uuid primary key default gen_random_uuid(),
    race_event_id uuid not null references public.race_events(id) on delete cascade,

    -- Nullable: null = this iRacing driver hasn't been matched to a
    -- registered participant. Row is stored in full regardless — unknown
    -- drivers are flagged for admin review, never silently dropped.
    participant_id uuid references public.participants(id),

    iracing_cust_id bigint not null,
    iracing_display_name text not null,

    finish_position int not null,
    start_position int not null,
    car_name text,
    car_class text,
    car_number text,

    status text not null,               -- Running / Disconnected / Disqualified / DNS / etc.
    interval text,                       -- raw string, e.g. "-1 L" or "-09.068"
    laps_led int not null default 0,
    laps_completed int not null default 0,
    incidents int not null default 0,

    qualify_time text,                   -- raw, formats are inconsistent in practice
    average_lap_time text,
    fastest_lap_time text,
    fastest_lap_number int,

    -- iRacing's own native points — reference data, NOT league scoring.
    iracing_points int,
    iracing_club_points int,

    old_irating int,
    new_irating int,

    is_ai boolean not null default false,

    created_at timestamptz not null default now(),

    unique (race_event_id, iracing_cust_id)
);

-- Derived: sim racing points actually awarded under league scoring rules.
-- Kept separate from race_results so rescoring never touches raw data.
create table public.sim_points_awarded (
    id uuid primary key default gen_random_uuid(),
    race_event_id uuid not null references public.race_events(id) on delete cascade,
    participant_id uuid not null references public.participants(id),
    points numeric not null,
    scoring_rule_version text not null,
    calculated_at timestamptz not null default now(),
    unique (race_event_id, participant_id)
);

-- ============================================================
-- Driver Draft
-- ============================================================

-- The admin-set draft order itself — no live picking anymore (see
-- app/services/draft.py), so there's no picks table: the back half of
-- draft_order becomes team captains for the Constructor Draft below,
-- and that's the only thing this order is for.
create table public.draft_state (
    id uuid primary key default gen_random_uuid(),
    season_id uuid not null unique references public.seasons(id),
    is_live boolean not null default false,
    draft_order uuid[] not null default '{}',
    total_rounds int not null default 2,
    launched_at timestamptz,
    launched_by uuid references public.participants(id)
);

-- ============================================================
-- Constructors' Championship
-- ============================================================

-- `name` is nullable: a pair exists (formed by the pairing draft) before
-- it has a real F1 team name (assigned by the naming draft that follows
-- it). `pick_number`/`paired_at` record pairing-draft formation order
-- (mirrors draft_picks.pick_number/picked_at); `named_at` records when
-- the naming draft pick was made. unique(season_id, name) is race-safe
-- with a nullable column — Postgres treats NULLs as distinct for
-- uniqueness, so multiple not-yet-named rows coexist fine, only real
-- duplicate name claims get blocked (same pattern as draft_picks'
-- unique(season_id, f1_driver_id)). unique(season_id, pick_number) is
-- the same race-safety idea applied to pairing-draft formation order.
create table public.constructors (
    id uuid primary key default gen_random_uuid(),
    season_id uuid not null references public.seasons(id),
    name text,                          -- e.g. "McLaren" — set once claimed
    pick_number int,
    paired_at timestamptz,
    named_at timestamptz,
    unique (season_id, name),
    unique (season_id, pick_number)
);

-- Join table rather than a fixed 2-column pairing on `constructors` — kept
-- general even though the league's pairing draft always forms exactly
-- 2-person teams (10 active members, 5 clean pairs), so team size stays
-- an application-layer rule (see app/services/constructor_draft.py), not
-- a schema constraint. `season_id` is denormalized here (constructors
-- already carries it) specifically so "each participant is in at most
-- one pair per season" can be a real DB constraint rather than requiring
-- a join to enforce.
create table public.constructor_members (
    constructor_id uuid not null references public.constructors(id) on delete cascade,
    participant_id uuid not null references public.participants(id),
    season_id uuid not null references public.seasons(id),
    primary key (constructor_id, participant_id),
    unique (constructor_id, participant_id),
    unique (season_id, participant_id)
);

-- Live pairing-draft session state — separate from draft_state (the
-- driver draft) because draft_state.season_id is unique (one row per
-- season, already spoken for). Whose turn it is in either phase is
-- *computed* (see compute_pairing_status/compute_naming_status), never
-- stored — phase only tracks the coarse not_started/pairing/naming state.
create table public.constructor_draft_state (
    id uuid primary key default gen_random_uuid(),
    season_id uuid not null unique references public.seasons(id),
    phase text not null default 'not_started'
        check (phase in ('not_started', 'pairing', 'naming')),
    pairing_order uuid[] not null default '{}',
    pairing_launched_at timestamptz,
    naming_launched_at timestamptz,
    launched_by uuid references public.participants(id)
);

-- ============================================================
-- Team Events (iRacing special events, RSVP)
-- ============================================================

-- League-social events (iRacing special/team events), separate from
-- race_events (imported per-race results) — these are admin-posted
-- "here's what's coming up" listings members RSVP to, not results.
-- start_date/end_date are plain dates (no time-of-day) — iRacing special
-- events typically run over a stretch of days rather than needing a
-- precise start/end time; equal start/end covers a single-day event.
create table public.team_events (
    id uuid primary key default gen_random_uuid(),
    title text not null,
    description text,
    start_date date not null,
    end_date date not null,
    car_classes text[],
    track_name text,
    image_url text,
    external_link text,
    created_by uuid references public.participants(id),
    created_at timestamptz not null default now(),
    updated_at timestamptz not null default now()
);

-- One RSVP row per (event, participant) — upserted when a member
-- changes their pick, never accumulated as history.
create table public.event_rsvps (
    id uuid primary key default gen_random_uuid(),
    event_id uuid not null references public.team_events(id) on delete cascade,
    participant_id uuid not null references public.participants(id) on delete cascade,
    status text not null check (status in ('not_interested', 'interested', 'signed_up')),
    updated_at timestamptz not null default now(),
    unique (event_id, participant_id)
);

-- One RSVP row per (season, round, participant) for a Formula Tour race —
-- upserted when a member changes their pick, never accumulated as
-- history. Keyed on season/round_number rather than FKing to
-- race_events, because a race_events row only exists once results are
-- imported (its id comes from the CSV export filename), but RSVPing only
-- makes sense before that happens.
create table public.race_rsvps (
    id uuid primary key default gen_random_uuid(),
    season int not null,
    round_number int not null,
    participant_id uuid not null references public.participants(id) on delete cascade,
    status text not null check (status in ('going', 'not_going', 'unsure')),
    updated_at timestamptz not null default now(),
    unique (season, round_number, participant_id)
);

-- Race results uploaded for a Team Event, shown on its card. Separate
-- from race_results (F1-round-linked, feeds sim_points_awarded) —
-- these are purely informational and only kept for our own registered
-- members (an unmatched entrant isn't kept; there's no scoring or
-- audit-trail need here, unlike race_results). A re-upload replaces
-- the prior rows outright rather than superseding them.
create table public.team_event_results (
    id uuid primary key default gen_random_uuid(),
    team_event_id uuid not null references public.team_events(id) on delete cascade,
    participant_id uuid not null references public.participants(id),

    finish_position int not null,
    start_position int not null,
    car_name text,
    -- The actual number on the car for this one race (from the JSON's
    -- livery.car_number) — not the same thing as participants.car_number,
    -- which is that driver's own season-long personal number and often
    -- differs from whatever number their car happened to race under here.
    car_number text,
    -- iRacing's own per-car team id/name for this session (team_id is
    -- negative, iRacing's own convention) — a Team Event can field more
    -- than one of our own crews at once (e.g. a 2027 enduro with both
    -- "Daze of Thunder Alpha" and "Daze of Thunder Beta" entered), so
    -- this is what groups co-drivers into the right car/team rather
    -- than assuming every matched row shares one car. Null for an
    -- export with no team concept (a solo-class session).
    team_id int,
    team_name text,
    laps_completed int not null default 0,
    incidents int not null default 0,
    average_lap_time text,
    fastest_lap_time text,

    -- The real session's own start time (not the team_events row's
    -- admin-entered start_date/end_date range), which iRacing split we
    -- raced in (e.g. "Split 2/6"), and that split's own strength of
    -- field — all from the JSON import, null until a re-upload
    -- backfills them.
    session_start_time timestamptz,
    split_number int,
    split_total int,
    strength_of_field int,

    source_filename text not null,
    imported_by uuid references public.participants(id),
    imported_at timestamptz not null default now(),

    unique (team_event_id, participant_id)
);

-- One row per YouTube stream we've already posted a "we're live"
-- Discord message for — the unique constraint is what makes the
-- notification idempotent (safe against overlapping/duplicate cron
-- hits, and against the app process restarting mid-stream on Fly.io's
-- auto-stop, which would otherwise forget an in-memory "already
-- notified" flag). See discord_webhooks.py::check_and_notify_youtube_live.
create table public.youtube_live_notifications (
    id uuid primary key default gen_random_uuid(),
    video_id text not null unique,
    notified_at timestamptz not null default now()
);

-- One row per round we've already posted a weekly "Race Week" Discord
-- reminder for — same idempotency purpose as youtube_live_notifications,
-- guarding a weekly cron against duplicate posts if it's ever manually
-- re-triggered. See discord_webhooks.py::check_and_post_race_week_reminder.
create table public.race_reminder_notifications (
    id uuid primary key default gen_random_uuid(),
    season_id uuid not null references public.seasons(id),
    round_number int not null,
    notified_at timestamptz not null default now(),
    unique (season_id, round_number)
);

-- One row per round we've already posted the race-day admin
-- session-setup checklist for — same idempotency purpose as
-- race_reminder_notifications, guarding the Sunday-8 PM-ET cron
-- against a duplicate post on a re-run / manual dispatch. See
-- discord_webhooks.py::check_and_post_race_check_reminder.
create table public.race_check_reminder_notifications (
    id uuid primary key default gen_random_uuid(),
    season_id uuid not null references public.seasons(id),
    round_number int not null,
    notified_at timestamptz not null default now(),
    unique (season_id, round_number)
);

-- ============================================================
-- Scoring configuration
-- ============================================================

-- Configurable position -> points mapping, versioned so historical
-- standings remain reproducible even after rules change mid-season.
create table public.scoring_rules (
    id uuid primary key default gen_random_uuid(),
    season_id uuid not null references public.seasons(id),
    rule_type text not null,            -- 'sim_racing'
    version text not null,
    position int not null,
    points numeric not null,
    is_active boolean not null default true,
    unique (season_id, rule_type, version, position)
);

-- ============================================================
-- Row Level Security (enabled, policies TBD once auth roles are finalized)
-- ============================================================

alter table public.participants enable row level security;
alter table public.seasons enable row level security;
alter table public.schedule_rounds enable row level security;
alter table public.race_events enable row level security;
alter table public.race_results enable row level security;
alter table public.sim_points_awarded enable row level security;
alter table public.draft_state enable row level security;
alter table public.constructors enable row level security;
alter table public.constructor_members enable row level security;
alter table public.constructor_draft_state enable row level security;
alter table public.scoring_rules enable row level security;
alter table public.team_events enable row level security;
alter table public.event_rsvps enable row level security;
alter table public.race_rsvps enable row level security;
alter table public.team_event_results enable row level security;
alter table public.iracing_tracks enable row level security;
alter table public.youtube_live_notifications enable row level security;
alter table public.race_reminder_notifications enable row level security;
alter table public.race_check_reminder_notifications enable row level security;

-- Policies intentionally not defined yet — public vs. private page split
-- (Section 11 of the design doc) is still open. RLS is enabled by default
-- (safe default = no access) so nothing is accidentally exposed before
-- policies are written.
--
-- Exception: seasons/iracing_tracks are public reference data (not
-- accounts or picks) that the public-facing site reads directly via
-- the anon key — opened up read-only below. Everything else stays
-- fully closed until the public/private split is decided.

create policy "Public read access" on public.seasons for select using (true);
create policy "Public read access" on public.iracing_tracks for select using (true);
