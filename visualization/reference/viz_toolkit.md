# Reference: play visualization toolkit
_Copied from an earlier project (paused there) as a reference for this one. Brand rules live in `visualization/BRAND.md`; values live in `visualization/tokens.json`. Section numbers are kept from the original. The Python names here (`FieldSpec`, `Field`, `plot_frame`, `animate_play`) refer to `reference/viz.py` and `reference/mockup_script.py`; the dashboard ports the same ideas to JavaScript._

---

## 3. Field geometry (`FieldSpec`), all in yards

Everything is computed in **yards, the data's native unit**. Other units exist only at the edges: axis labels (`yd`, `ft`, `m`) and pixels at export (dpi / figure size). Don't carry unit switches through the geometry code.

| Quantity | Value (yd) | Source |
|---|---|---|
| Length incl. end zones | 120 (x: 0 → 120) | BDB data key; [Wikipedia: American football field](https://en.wikipedia.org/wiki/American_football_field) (360 ft) |
| Width | 160 ft = **53.333** (use `160/3`, not 53.3) | same |
| Goal lines | x = 10 and x = 110 | follows from 10-yd end zones |
| Hash marks (inbounds lines) | 70 ft 9 in from each sideline = **23.583**; so y = 23.583 and 29.750; 18 ft 6 in (6.167 yd) apart | Wikipedia (NFL since 1972) |
| 1-yd ticks | 2 ft (0.667 yd) long, 4 in wide, every yard, along sidelines and at the hashes | Wikipedia |
| Yard numbers | 6 ft (2 yd) tall; **bottom edge 12 yd from the sideline**, so centers at y = 13 and y = 40.333; every 10 yd from 10 to 50 | Wikipedia |
| Direction arrows | Next to numbers 10–40, pointing to the nearer goal line (`detail="full"` only, _later_). base of triangle is 18 inches, sides are 3 feet each. | Wikipedia |
| Try line | 3-ft (1-yd) mark at the center of the 2-yard line: x = 12 and x = 108 | Wikipedia |
| Sideline / end line border | 6 ft wide, **outside** the playing field | Wikipedia |
| Goalposts | not drawn (decision 9) | — |

`FieldSpec` is a frozen dataclass of these numbers, built from `tokens.json["field"]["geometry"]`. It is never mutated. Renderers read it.

---

## 4. Coordinate frames and orientation

Three frames; conversions are pure functions with tests.

| Frame | x | y | Who produces it |
|---|---|---|---|
| `absolute` | 0–120 as delivered | 0–53.33 | raw data |
| `standardized` | offense always moving +x (left → right) | flipped to match | `build_clean_data.py` (`x_std`, `y_std`, `o_std`, `dir_std` in `clean/tracking`) |
| `los` | yards past the LOS (LOS = 0) | yards from the ball's y at the snap (ball = 0) | `viz.to_los_frame(df, los_x, ball_y)` |

In the `los` frame the field background is drawn shifted by the same offsets, so yard lines stay correct. Axis ticks can label "yds past LOS".

**Orientation** (`orientation="horizontal" | "vertical"`). Vertical is a true 90° counter-clockwise rotation, so handedness is kept and offense moves **up**:

```
X' = W - y        Y' = x        (W = 160/3)
angle' = angle - 90°  (mod 360)   # applies to o and dir
```
- The rotation happens once, in one function (`rotate_vertical`), applied to players, the ball, the field markings and the view box. No renderer knows about orientation.
- The angle convention: 0° points along +y and angles increase clockwise (90° = +x). Checked on this project's data: `dir` matched the heading computed from x/y within 0.8°.
- Test: rotating 4 times returns the input; the offense's left (+y) ends up on the screen's left after rotation.

---

## 5. Themes and detail levels

**Where the theme is changed (make this obvious):**
1. The global default is `tokens.json → defaults.field_theme` (currently `"broadcast"`).
2. Per call: `Field(theme="broadcast")` overrides it.

| Layer | `minimal` (default) | `full` |
|---|---|---|
| Field + end zone fills | yes | yes |
| Goal lines, 10-yd lines | yes | yes |
| 5-yd lines | no | yes |
| Hash marks | short ticks at each 5-yd line (see DECISION) | every yard |
| Sideline 1-yd ticks | no | yes |
| Yard numbers | yes, where they fall in the view | yes |
| Try line marks | no | yes |
| Direction arrows | no | _later_ |
| Goalposts | never | never |

Overlays, independent of detail: `los=True` (solid ink line), `line_to_gain=True` (gold line). Both come from play data and can be turned off.

---

## 6. Player layer

```python
plot_frame(ax, frame, *, color_by="role", shape_by=None, focal=None,
           trail=None, numbers=True, spec=None)
```

**Color** (`color_by`)
- `"role"` (default): tokens `role.offense` and `role.defense`. The ball is a separate small brown mark with a white edge, drawn on top. It isn't a series color.
- `"team"`: `tokens.teams[abbr].primary`. The team table is built **once** from `nflreadpy.load_teams()` (32 current teams only; drop relocated historical codes) and frozen into `tokens.json` with a date and source note. It is never fetched at plot time.
- **Clash rule** (team mode): if the two teams' primaries are within ΔE < 15 (OKLab ×100), the defense uses its secondary color. If that still clashes, fall back to role colors and warn.
- **Number color** on a dot: white or ink, whichever has the higher WCAG contrast against the fill (team colors vary).

**Focal player(s)** (`focal=[nflId, ...]`)
- Focal players are full color, with an ink ring (radius + 0.45 yd, 1.3 pt).
- Everyone else uses muted tints (`role_muted.*`). Team mode gets a lighter tint of the team color.
- `focal=None` means everyone is full color.

**Size**
- Marker radius is set **in yards** (default 0.6 yd, token `players.radius_yd`), so markers scale with zoom.
- Clamp to a minimum in points so players don't vanish at full-field views.
- **Hide jersey numbers automatically** when the radius is under about 9 px on screen (token `players.min_number_px`).
- The mockups showed that a 0.95 yd radius makes linemen overlap (they line up about 1.2 yd apart). That's why the default is 0.6.

**Shape** (`shape_by="position"`, off by default). Proposed groups: four shapes at most, and numbers must still fit:

| Group | Positions | Marker |
|---|---|---|
| QB | QB | diamond |
| Trenches | T, G, C, DT, DE, NT | square |
| Second level | RB, FB, TE, ILB, MLB, OLB | hexagon |
| Perimeter | WR, CB, S, FS, SS | circle |

**Trail** (`trail=10`, in frames = 1.0 s): the last N positions, alpha fading from 0.1 to 0.6, width 1.6 pt. Default `trail_who="focal"` (option `"all"`). Off when `trail=None`.

_Later (not v1):_ velocity arrows, orientation ticks, influence/space fields, pass arc, player-name labels.

---

## 7. Views (zoom presets)

A view is a pure function that returns a box `(xmin, xmax, ymin, ymax)` in the current frame. `Field.draw(view=...)` applies it with `set_aspect("equal")`. The box is clipped to the field plus a 2-yd margin.

| Preset | Signature (defaults) | Box |
|---|---|---|
| `full()` | — | 0–120 × 0–53.33 |
| `los_box(los_x, back=10, fwd=20, width=None)` | `width=None` means full width | `[los-back, los+fwd]` |
| `matchup(a_xy, b_xy, pad=6)` | two players' positions (or tracks) | the bounding box of both plus `pad` on every side, squared up |
| `follow(track, window=(20, 15), smooth=0.2)` | a per-frame box centered on a player | EMA-smoothed center, so the camera doesn't jitter |
| `red_zone(side="offense", depth=20)` | — | the 20 yd before the goal line plus the end zone |
| `custom(xlim, ylim)` | — | as given |

`follow` is the only per-frame view. In animation the axes limits update every frame. Static plots use the whole track's box.

---

## 8. Chart furniture on every field figure

This comes from BRAND.md; it's implemented once as `brand.frame_figure(fig, title, subtitle, source=...)`:
- Title = the finding. Subtitle = the scope + units (e.g., "Frames 1–12 after the snap · 1st & 10 at own 35").
- Source line bottom-left in the mono font (`tokens.text.source_line`).
- Background `surface`; savefig always passes `facecolor`.

---

## 9. Animation (*WORK IN PROGRESS*) 

`animate_play(play_frames, *, field=..., view=..., fps=10, holds={"ball_snap": 1.0, "pass_forward": 0.5, "pass_arrived": 0.5}, clock=True, out="play.mp4")`

- Draw the field **once**. Create the player artists once (patches + text), then move them in `update(i)`. Don't redraw everything each frame.
- **Holds:** repeat frames for N seconds at key events.
- **Clock:** "t = +1.3 s" relative to the snap, in mono, top-right.
- **Writers:** `FFMpegWriter` for MP4 (H.264, `yuv420p` so it plays everywhere); `PillowWriter` for GIF.
- **Needs ffmpeg on the Mac** (`brew install ffmpeg`). Check with `which ffmpeg`.
- Start with `blit=False` (simpler, and fast enough for ~60–100 frames). Consider `blit=True` only if rendering is slow.
- Keep a reference to the returned `FuncAnimation`. If it's garbage-collected, the animation silently stops.
- `fps=30` interpolation (site only): linear interpolation between frames, with "interpolated from 10 Hz" written into the caption.

---

## 13. Gotchas (from the mockup session)

- **Text is not clipped by default.** When zoomed, jersey numbers of off-screen players still drew outside the axes. Always pass `clip_on=True` on field text.
- **`set_aspect("equal")`** or yards stop being square.
- **Width is `160/3`**, not 53.3. The 0.03 yd error shows up at the far sideline.
- **Barlow Condensed has no regular (400) weight.** Ask for `weight="bold"` (jersey numbers), or matplotlib warns and substitutes 500.
- **Barlow digits are proportional** and matplotlib can't enable `tnum`. Use the mono font for numbers that must line up (clock, stacked labels).
- **Variable fonts.** Fontsource's variable-font subsets registered in matplotlib under the wrong family names ("Libre Franklin Thin"). Use static TTFs from Google Fonts. After adding fonts, clear the cache (`rm -rf ~/.matplotlib` or `~/.cache/matplotlib`).
- **`savefig(facecolor=fig.get_facecolor())`**, or the background turns white.
- **FuncAnimation** needs a live reference to keep running, and ffmpeg installed.
- **Team colors** clash (several reds and blues); keep the clash rule.

---