# Watched The Stats: brand and field visualization rules

The visual identity for every figure, table and the dashboard in this project.

## Files in `visualization/`

| File | What it is |
|---|---|
| `tokens.json` | Every colour, font, size and field value. Plain JSON, so Python and the dashboard's JavaScript read the same file. **The source of truth.** |
| `fonts/` | Barlow, Barlow Condensed, DM Mono (static TTFs) and their SIL OFL licence texts. |
| `BRAND.md` | This file: the rules for using the tokens. |
| `reference/` | Inspiration only, copied from an earlier project. The code there does not run as-is in this repo (see `reference/viz_toolkit.md`). |

Rules
- Use tokens by name (`role.offense`), never a raw hex value in code.
- Don't invent a colour, font, size or phrase format. If a token is missing, add it to `tokens.json` first.
- When a brand choice changes, update `tokens.json` and this file in the same commit.

---

## 1. Identity
- **Positioning:** rigorous, football-literate analysis that a coach would use and a fan would share.
- **Look:** mostly FiveThirtyEight (clean, typographic, editorial, findings first).
- **Mode:** light only.
- **Team logos:** not used. Team colours are fine.

## 2. Colour
All values are in `tokens.json → color`. Validated with OKLab ΔE and WCAG contrast on 2026-09-30.

| Role | Token | Hex | Note |
|---|---|---|---|
| Page/figure surface | `surface` | `#f2f1ec` | warm off-white |
| Primary ink | `ink` | `#1f1e1b` | titles, LOS line, focal ring |
| Secondary ink | `ink_2` | `#5f5c55` | subtitles, source line, axes |
| Offense | `role.offense` | `#2a5fa8` | white text contrast 6.4:1 |
| Defense | `role.defense` | `#c2410c` | white text 5.2:1; colour-blind ΔE vs offense 21.9 |
| Offense muted | `role_muted.offense` | `#a9bcd9` | non-focal players |
| Defense muted | `role_muted.defense` | `#e7b39b` | non-focal players |
| Muted on green | `field.themes.broadcast.player_muted` | `#6a8fc2`, `#d47a55` | non-focal players on the broadcast field: the role colour mixed 30% toward white (the default tints are ~60% and wash out on green) |
| Ball | `ball` | `#5b3a1e` | a special mark with a white edge, not a series colour |
| Line to gain | `line_to_gain` | `#d9a400` | gold, reserved for this line only |
| Team colours | `teams.<ABBR>` | | OPEN: not built yet |

Rules
- **Offense = blue, defense = orange-red** in every output, including non-field charts about offense vs defense. On the field, the offense is the possession team (`posteam`).
- Categorical, sequential and diverging palettes are OPEN. Until they exist: never cycle hues, never use a rainbow, never encode with red/green alone.
- Text is always in `ink` / `ink_2`, never in a series colour.

## 3. Typography (decided 2026-09-30)
Barlow / Barlow Condensed / DM Mono, all SIL OFL.

| Token | Family | Weights bundled | Used for |
|---|---|---|---|
| `font.head` | Barlow | 400, 500, 600, 700, italic 400 | titles, yard numbers |
| `font.body` | Barlow | (same files) | subtitles, captions, body and table text |
| `font.num` | Barlow Condensed | 500, 600, 700 (**no 400**) | jersey numbers: always bold |
| `font.mono` | DM Mono | 400, 500 | source line, clocks, numbers that must line up |

Rules
- Titles are SemiBold (`font.weight.title`).
- **HTML (dashboard):** load the TTFs with `@font-face` and set `font-variant-numeric: tabular-nums` on any number that updates or sits in a column.
- **matplotlib:** it can't switch on Barlow's tabular digits, so numbers that must line up use the mono font.

## 4. The field
Values are in `tokens.json → field`; the geometry is explained in `reference/viz_toolkit.md` §3.
- **Theme:** `broadcast` (green) by default; `editorial` (off-white) is the alternative. Both are in `tokens.json → field.themes`, so the dashboard can offer a toggle between them.
- **Detail:** `minimal` by default (10-yd lines, hash ticks every 5 yd, numbers); `full` adds 5-yd lines, 1-yd ticks and try-line marks. No goalposts.
- **Direction:**
  - Dashboard: the **real field direction** (raw `x`, `y`), so the animation matches the game film.
  - Report figures: may use the standardized columns (`x_std`, `y_std`), where the offense always moves left → right.
- **Geometry:** 120 × 53.333 yd (`160/3`, never 53.3); hashes 23.583 yd from each sideline; numbers' bottom edge 12 yd in.
- **LOS** = solid ink line; **line to gain** = gold line.
- **Top-row yard numbers** are upside-down, as painted (decided 2026-11-29; `field.numbers.top_row`).

## 5. Players
- A circle (radius 0.7 yd) with a 1.2 pt edge in the theme's `player_edge` colour (white on green) and the jersey number inside in Barlow Condensed bold, white or ink, whichever contrasts more with the fill. At 0.7 yd, linemen about 1.2 yd apart just touch.
- An ink ring on the focal player; non-focal players use the muted tints.
- A fading trail (10 frames = 1 s) on the focal players, and on the ball in its own brown (`players.trail.ball`), so a pass shows its flight.
- Numbers hide automatically when markers get too small on screen.
- Colour by role by default; team colours and shape-by-position are optional, later.

## 6. Chart grammar (every figure)
- **Title states the finding, with a number.**
- **Subtitle states the scope and units:** "2022 weeks 1–9 · pass plays only · yds/s".
- **Source line**, bottom-left, mono, `ink_2`: `Data: NFL Big Data Bowl · nflverse` (`tokens.json → text.source_line`).
- One idea per figure. Direct labels over legends. Annotate 1–3 points; mute the rest.
- Show uncertainty whenever a number is estimated.
- Export sizes: `tokens.json → export`.

## 7. Tables
No vertical rules; one thin rule under the header; numbers right-aligned in tabular figures; at most one colour scale per table.

## 8. Voice
- Direct, confident and specific. Lead with the finding, then the evidence.
- Football-literate, not jargon-heavy. Define any term a casual fan wouldn't know at first use.
- Numbers carry the argument: "3.1 yds of separation", not "a lot of separation".
- No hype words and no hedging stacks. Active voice; present tense for findings.
- Say plainly what the data or model can't tell you.

## 9. Conventions
| Thing | In figures / tables | In prose |
|---|---|---|
| Yards | `3.4 yds` (`1 yd` singular) | "3.4 yards" |
| Speed | `8.2 yds/s`; mph only for broadcast-style copy | "8.2 yards per second" |
| Time | `+1.3 s` after the snap; clock `12:04 Q2` | "1.3 seconds after the snap" |
| Down & distance | `3rd & 7` | "third-and-7" |
| Field position | `own 35`, `opp 20` | "their own 35" |
| Percentages | `62%`, no decimals unless n is large | "62%" |
| Probabilities | `0.62` in tables; `62%` in headlines | same |
| Intervals | `1.8 (90% CI 0.9–2.7)`, en dash | "1.8 (90% interval: 0.9 to 2.7)" |
| Signs | always sign deltas: `+0.12`, `−0.05` (true minus sign) | same |
| Decimals | 1 for yards/speed, 2 for probabilities, 3 max anywhere | same |
| Thousands | `12,408` | same |
| Teams | nflverse codes in figures (`BUF`) | full name on first mention, then the city or nickname |
| Players | `No. 11` or `J. Smith` in figures | full name on first mention, then last name |
| Positions | QB, RB, WR, TE, OL, DL, LB, CB, S | same |
| Tracking terms | "frame" = 0.1 s snapshot; "snap", "throw", "catch" as event names | same |
