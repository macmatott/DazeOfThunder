# 2027 Sim Schedule — Draft

Mockup of the league's 2027 sim schedule, built from the official 2027 F1
calendar (24 rounds, revealed by F1 in late 2026) cross-referenced against
iRacing's current track list (iracing.com/tracks/, "150+ tracks" as of
late 2026).

**Status:** Part 1 — real-circuit matches identified below. Gaps (no
real-world match in iRacing) still need a substitute track assigned,
same convention as this league already uses for 2026 (e.g. Phillip
Island standing in for Albert Park, Adelaide Street Circuit standing in
for Melbourne-adjacent rounds, etc.) — see `IRACING_TRACK_BY_ROUND` in
`frontend/app/services/f1_schedule.py`.

Dates below are the **real F1 race day** for each round (per
formula1.com/en/racing/2027 + planetf1.com, cross-checked). This
league's convention is the sim race runs the same Sunday evening, so
these are the candidate sim race dates once the schedule is finalized.

**Caveat on the source calendar:** one secondary source (PlanetF1)
flagged that the Middle East rounds (Bahrain, Saudi Arabia, Qatar, Abu
Dhabi) carry contingency/relocation uncertainty and that a reduced
22-race season is possible. The official F1 calendar page shows all 24
rounds with no such caveat. Treat rounds 1, 2, 23, 24 as the most
likely to still move.

## Full tentative schedule (all 24 rounds)

| Round | Race Day (2027) | Grand Prix | iRacing Track |
|---|---|---|---|
| 1 | Mar 14 | Bahrain GP | Hockenheimring |
| 2 | Mar 21 | Saudi Arabian GP | Long Beach Street Circuit |
| 3 | Apr 4 | Australian GP | Adelaide Street Circuit |
| 4 | Apr 11 | Japanese GP | Suzuka International Racing Course |
| 5 | Apr 18 | Chinese GP | Watkins Glen International |
| 6 | May 2 | Miami GP | Miami International Autodrome |
| 7 | May 23 | Canadian GP | Circuit Gilles Villeneuve |
| 8 | Jun 6 | Monaco GP | Coronado (Qualcomm Circuit) |
| 9 | Jun 20 | Portuguese GP | Algarve International Circuit |
| 10 | Jul 4 | British GP | Silverstone Circuit |
| 11 | Jul 11 | Austrian GP | Red Bull Ring — Spielberg |
| 12 | Jul 25 | Belgian GP | Circuit de Spa-Francorchamps |
| 13 | Aug 1 | Hungarian GP | Hungaroring |
| 14 | Sep 5 | Italian GP | Autódromo Nazionale Monza |
| 15 | Sep 12 | Spanish GP | Circuit de Barcelona-Catalunya |
| 16 | Sep 26 | Azerbaijan GP | Daytona Road Course |
| 17 | Oct 3 | Turkish GP | Circuit Park Zandvoort |
| 18 | Oct 10 | Singapore GP | St Petersburg Grand Prix |
| 19 | Oct 24 | United States GP | Circuit of the Americas |
| 20 | Oct 31 | Mexico City GP | Autódromo Hermanos Rodriguez |
| 21 | Nov 7 | São Paulo GP | Autódromo José Carlos Pace |
| 22 | Nov 20 | Las Vegas GP | Road America |
| 23 | Dec 5 | Qatar GP | Autodromo Internazionale Enzo e Dino Ferrari (Imola) |
| 24 | Dec 12 | Abu Dhabi GP | Road Atlanta |

All 24 rounds now have a track assigned. Breakdown of how each
assignment was made is below.

## Rounds with a real-circuit match in iRacing (13 of 24)

| Round | Race Day (2027) | Grand Prix | Real Circuit | iRacing Track (confirmed) |
|---|---|---|---|---|
| 4 | Apr 11 | Japanese GP | Suzuka Circuit | Suzuka International Racing Course |
| 6 | May 2 | Miami GP | Miami International Autodrome | Miami International Autodrome |
| 7 | May 23 | Canadian GP | Circuit Gilles Villeneuve | Circuit Gilles Villeneuve |
| 9 | Jun 20 | Portuguese GP | Autódromo do Algarve (Portimão) | Algarve International Circuit |
| 10 | Jul 4 | British GP | Silverstone Circuit | Silverstone Circuit |
| 11 | Jul 11 | Austrian GP | Red Bull Ring | Red Bull Ring — Spielberg |
| 12 | Jul 25 | Belgian GP | Circuit de Spa-Francorchamps | Circuit de Spa-Francorchamps |
| 13 | Aug 1 | Hungarian GP | Hungaroring | Hungaroring |
| 14 | Sep 5 | Italian GP | Autodromo Nazionale Monza | Autódromo Nazionale Monza |
| 15 | Sep 12 | Spanish GP | Circuit de Barcelona-Catalunya | Circuit de Barcelona-Catalunya |
| 19 | Oct 24 | United States GP | Circuit of the Americas | Circuit of the Americas |
| 20 | Oct 31 | Mexico City GP | Autódromo Hermanos Rodríguez | Autódromo Hermanos Rodriguez |
| 21 | Nov 7 | São Paulo GP | Autódromo José Carlos Pace (Interlagos) | Autódromo José Carlos Pace |

## Gaps — no real-circuit match in iRacing, filled with substitutes (11 of 11)

Re-evaluated as a full set once Imola and Laguna Seca (the league
admin's own picks) joined the pool, rather than slotting them into
whichever rounds were still open — a few tracks moved to better fits
once all 11 could be weighed against each other at once. Picked on
geography first, then track character/feel where no geographic match
was available (most of these gaps are Middle East/Asia/street circuits
with nothing comparable on the list, so character carried most picks).
No track is reused — each substitute below is used exactly once:

| Round | Race Day (2027) | Grand Prix | Real Circuit | Substitute track | Why |
|---|---|---|---|---|---|
| 3 | Apr 4 | Australian GP | Albert Park (Melbourne) | **Adelaide Street Circuit** | Same country (Australia) — both flowing, historic Australian GP-style circuits |
| 8 | Jun 6 | Monaco GP | Circuit de Monaco | **Coronado (Qualcomm Circuit)** | Tightest, slowest, most technical option available — closest feel to Monaco's defining character. Confirmed over St. Petersburg as an alternative: Monaco has essentially no long straight anywhere on the lap, which Coronado's uniform tightness matches better than St. Pete's "long backstretch + tight grid" layout would. |
| 18 | Oct 10 | Singapore GP | Marina Bay Street Circuit | **St Petersburg Grand Prix** *(moved)* | Fixes the street-vs-road type mismatch outright, and the geometry lines up well: St. Pete's one longer backstretch (the old airport runway) plus a dense grid of flat, tight 90° street corners closely mirrors Singapore's own mix of a longer straight and a run of 90° corners. A better fit than Laguna Seca, whose challenge is elevation (the Corkscrew) rather than Singapore's flat, bumpy grid layout. (Previously assigned Road Atlanta, then Laguna Seca.) |
| 1 | Mar 14 | Bahrain GP | Bahrain International Circuit | **Hockenheimring** | Long front straight into a heavy-braking hairpin mirrors Bahrain's front straight into Turn 1 |
| 2 | Mar 21 | Saudi Arabian GP | Jeddah Corniche Circuit | **Long Beach Street Circuit** *(moved)* | Jeddah is a genuine street circuit — Long Beach fixes that type mismatch outright (real walls, real street-circuit risk), and its long Shoreline Drive straight at least gives some of Jeddah's speed character even if it doesn't match Jeddah's extreme top end. A clear upgrade over Fuji, which was a wide, high-runoff permanent circuit with none of Jeddah's walled, blind-corner risk. (Previously assigned Fuji, then briefly Imola.) |
| 5 | Apr 18 | Chinese GP | Shanghai International Circuit | **Watkins Glen International** | Watkins Glen's flowing, multi-radius "Boot" sequence stands in reasonably for Shanghai's signature spiraling Turns 1–3 complex. |
| 16 | Sep 26 | Azerbaijan GP | Baku City Circuit | **Daytona Road Course** *(kept — league favorite)* | Baku's defining trait is the contrast of an enormous 2.2km straight (highest top speed on the calendar) against a tight medieval "castle section" — Daytona's mix of high-speed banking and a technical infield section captures that fast/tight contrast reasonably, though it's still a street-vs-road type mismatch (no walls-close risk). Kept as-is by league request despite that, rather than swapped for Long Beach. |
| 17 | Oct 3 | Turkish GP | Istanbul Park | **Circuit Park Zandvoort** | Banked, sustained high-G corners echo Istanbul's legendary Turn 8 |
| 22 | Nov 20 | Las Vegas GP | Las Vegas Strip Circuit | **Road America** *(moved)* | Freed up by moving Daytona to Baku — Vegas is mostly long straights connected by medium corners with no tight technical section, so Road America's pure long-straight/high-top-speed character fits better than the Baku-style fast/tight hybrid. Same country (USA) either way. (Previously assigned Daytona Road Course.) |
| 23 | Dec 5 | Qatar GP | Lusail International Circuit | **Autodromo Internazionale Enzo e Dino Ferrari (Imola)** *(moved)* | Freed up by moving Imola off Jeddah — Lusail's defining trait is a smooth, consistently fast lap with few hard braking zones, which matches Imola's flowing moderate-high-speed character (Tamburello, Acque Minerali, Variante Alta) better than it matched Jeddah's raw top-end speed. (Previously assigned to round 2.) |
| 24 | Dec 12 | Abu Dhabi GP | Yas Marina Circuit | **Road Atlanta** *(moved)* | Freed up by moving Laguna Seca to Singapore — Yas Marina mixes faster sections with a tighter technical "marina" infield, and Road Atlanta's blend of flowing, elevation-driven speed with a tighter technical section (the bottleneck at Turn 7) mirrors that mixed character better than Laguna Seca's uniformly tight, short layout. (Previously assigned to round 24 as Laguna Seca.) |

## Not yet placed — real F1 calendar skips these entirely in 2027

None — all 24 real F1 rounds are accounted for above (13 exact matches
+ 11 substitutes).

## Tracks considered but left out of the final 24

- **Fuji International Speedway** — briefly held round 2 (Saudi Arabia)
  and round 5 (China) at different points, displaced for good once Long
  Beach gave Jeddah a real street-circuit match.
- **WeatherTech Raceway Laguna Seca** — briefly held round 24 (Abu
  Dhabi) and round 18 (Singapore), displaced once St. Petersburg gave
  Singapore a closer geometric match. No remaining round fits Laguna
  Seca's tight/hilly/low-speed character better than what's already
  assigned there, so it's left out of this 24-round schedule by
  decision rather than oversight — not ruled out of future seasons.
