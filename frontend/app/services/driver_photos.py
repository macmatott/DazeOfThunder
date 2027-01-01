"""
Driver headshot images — static/img/drivers/<slug>.png, keyed off a slug
derived from full_name rather than a hand-maintained per-driver dict (like
CONSTRUCTOR_LOGOS in draft.py). The driver roster turns over every season
(new drivers, retirements) far more than the 11 constructors do, so a
deterministic name->filename rule is less upkeep than a mapping that needs
a new entry every time someone joins the grid.

Rendered as a CSS background-image (not <img>) wherever it's used — a
missing file just shows an empty placeholder circle instead of a broken-
image icon, so pages don't look broken while photos are still being
collected.
"""

from __future__ import annotations

import re
import unicodedata


def slugify_name(name: str) -> str:
    """"Nico Hülkenberg" -> "nico-hulkenberg" (accents stripped, lowercased,
    non-alphanumerics collapsed to single hyphens). Generic enough to reuse
    anywhere a name needs to become a filename slug — not driver-specific,
    despite living in this module (e.g. f1_schedule.py reuses it for track
    image filenames)."""
    ascii_name = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode("ascii")
    return re.sub(r"[^a-z0-9]+", "-", ascii_name.lower()).strip("-")


def driver_photo_url(full_name: str) -> str:
    return f"/static/img/drivers/{slugify_name(full_name)}.png"


# Some iRacing track listings are effectively the same physical venue as
# another under a different name (e.g. a "Combined"/full-course layout
# name vs. the shorter name its own art was uploaded under) — rather than
# uploading duplicate art for what's visually the same place, alias the
# slug so the existing track's art resolves for both. Keyed by the
# *already-slugified* name since that's what every track-art lookup
# compares against.
TRACK_ART_SLUG_ALIASES = {
    "nurburgring-combined-gesamtstrecke": "nordschleife",
}


def track_art_slug(name: str) -> str:
    """slugify_name(name), with TRACK_ART_SLUG_ALIASES applied — use this
    instead of slugify_name directly when resolving bundled track art
    (logo/background file lookups) so an aliased track name reuses
    another track's uploaded art instead of needing its own duplicate."""
    slug = slugify_name(name)
    return TRACK_ART_SLUG_ALIASES.get(slug, slug)
