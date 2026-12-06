"""Field plots, play animations and player highlighting in the house style.

REFERENCE ONLY (copied from an earlier project). It imports `wts.brand`, which doesn't exist
here, and the Field drawing methods are unimplemented stubs. FieldSpec and the layer design
(zorder per layer, minimal vs full detail) are the useful parts.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from matplotlib.axes import Axes
from matplotlib.collections import LineCollection
from matplotlib.patches import Rectangle

from wts import brand

# Draw order, back to front. Set zorder per layer; never rely on call order.
# Players (Step 5) slot in above the overlays.
Z = {"surface": 0, "lines": 1, "numbers": 2, "overlays": 3, "players": 5, "ball": 6}

DETAILS = ("minimal", "full")
NUMBERS_TOP_ROW = ("upside_down", "readable")

# DECISION (a) pending: hash ticks in `minimal` every 5 yd (mockup), every 1 yd,
# or None (no hashes).
MINIMAL_HASH_STEP: int | None = 5


@dataclass(frozen=True)
class FieldSpec:
    """
    NFL field geometry in yards (spec §3). Immutable; renderers read it, never change it.

    Coordinates follow the tracking data: x runs 0 -> 120 along the field (end zones
    included), y runs 0 -> width across it. Only measured values are stored; positions
    that follow from them are properties, so they can't drift out of sync.

    Parameters
    ----------
    length : float
        End line to end line, including both end zones (120).
    width : float
        Sideline to sideline (160/3 ≈ 53.333; never 53.3).
    endzone_depth : float
        Depth of each end zone (10).
    hash_from_sideline : float
        Sideline to the nearer hash mark (70 ft 9 in ≈ 23.583).
    tick_length : float
        Length of the 1-yd ticks (2 ft ≈ 0.667).
    number_bottom_from_sideline : float
        Sideline to the bottom edge of the yard numbers (12).
    number_height : float
        Height of the yard numbers (6 ft = 2).
    try_line_x_from_goal : float
        Goal line to the try-line mark (2).
    try_line_length : float
        Length of the try-line mark (3 ft = 1).
    """

    length: float
    width: float
    endzone_depth: float
    hash_from_sideline: float
    tick_length: float
    number_bottom_from_sideline: float
    number_height: float
    try_line_x_from_goal: float
    try_line_length: float

    @classmethod
    def from_tokens(cls, tokens: dict[str, Any] | None = None) -> FieldSpec:
        """
        Build from ``tokens["field"]["geometry"]`` (defaults to ``brand.load_tokens()``).

        Keys starting with ``_`` (e.g. ``_source``) are notes, not geometry, and are skipped.
        """

        if tokens is None:
            tokens = brand.load_tokens()

        geometry = tokens["field"]["geometry"]
        geometry = {k: v for k, v in geometry.items() if not k.startswith("_")}

        return cls(**geometry)

    @property
    def goal_lines(self) -> tuple[float, float]:
        """x of the two goal lines: (10, 110)."""
        # Near goal line sits one end zone in from x=0; far one, one end zone in from x=length.
        return (self.endzone_depth, self.length - self.endzone_depth)

    @property
    def hashes(self) -> tuple[float, float]:
        """y of the two rows of hash marks: (≈23.583, ≈29.750)."""
        return (self.hash_from_sideline, self.width - self.hash_from_sideline)

    @property
    def number_centers(self) -> tuple[float, float]:
        """y of the centers of the two rows of yard numbers: (13, ≈40.333)."""
        return (
            self.number_bottom_from_sideline + self.number_height * 0.5,
            self.width - self.number_bottom_from_sideline - self.number_height * 0.5,
        )


class Field:
    """
    Draws the field background: fills, lines, hashes, numbers and the LOS / line-to-gain overlays.

    Everything is in yards (data coordinates). Each layer is one artist tagged with a ``gid``
    (e.g. ``"ten_lines"``), so tests and later steps can find it with ``ax.findobj``.

    Parameters
    ----------
    theme : str, optional
        Key of ``tokens.field.themes`` (``"editorial"`` | ``"broadcast"``).
        Defaults to ``brand.DEFAULT_FIELD_THEME``.
    detail : str, optional
        ``"minimal"`` | ``"full"`` (spec §5 table). Defaults to ``tokens.defaults.field_detail``.
    spec : FieldSpec, optional
        Geometry. Defaults to ``FieldSpec.from_tokens()``.
    """

    def __init__(
        self,
        theme: str | None = None,
        detail: str | None = None,
        spec: FieldSpec | None = None,
    ) -> None:
        tokens = brand.load_tokens()
        self.theme = theme or brand.DEFAULT_FIELD_THEME
        self.detail = detail or tokens["defaults"]["field_detail"]
        self.spec = spec or FieldSpec.from_tokens(tokens)

        themes = tokens["field"]["themes"]
        if self.theme not in themes:
            raise ValueError(f"Unknown field theme {self.theme!r} (valid: {sorted(themes)})")
        if self.detail not in DETAILS:
            raise ValueError(f"Unknown detail {self.detail!r} (valid: {DETAILS})")

        self.colors: dict[str, str] = themes[self.theme]  # field, endzone, line, line_major, number
        # Points, which is what linewidths= expects; no yard conversion needed.
        self.lw: dict[str, float] = tokens["field"]["line_width_pt"]
        self._top_row_token: str = tokens["field"]["numbers"]["top_row"]

    def draw(
        self,
        ax: Axes | None = None,
        *,
        los_x: float | None = None,
        line_to_gain_x: float | None = None,
        numbers_top_row: str | None = None,
    ) -> Axes:
        """
        Draw the field on ``ax`` (a new figure if None) and return the axes.

        Parameters
        ----------
        ax : Axes, optional
            Target axes. If None, create one with ``plt.subplots()``.
        los_x, line_to_gain_x : float, optional
            x (yd) of the line of scrimmage / line to gain. None = don't draw it.
        numbers_top_row : str, optional
            ``"upside_down"`` | ``"readable"``. None = use the token ``field.numbers.top_row``;
            raise while that token is still OPEN (DECISION (b)), so nothing ships on a guess.

        Returns
        -------
        Axes
            The axes, limited to the whole field, with equal aspect and no ticks or spines.
        """
        # TODO(Sam): resolve `numbers_top_row` (argument -> token; raise ValueError if the token
        #   still starts with "OPEN" or the value isn't in NUMBERS_TOP_ROW).
        # TODO(Sam): if ax is None, make one.
        # TODO(Sam): call the layers in any order (zorder handles stacking):
        #   _draw_surface, _draw_yard_lines, _draw_hashes, _draw_numbers, _draw_overlays,
        #   and only for detail == "full": _draw_sideline_ticks, _draw_try_lines.
        # TODO(Sam): limits = the whole field (0..length, 0..width); equal aspect; axis off.
        #   (Step 7 replaces the fixed limits with view presets.)
        raise NotImplementedError

    # -- helpers ------------------------------------------------------------------------------

    def _add_lines(
        self,
        ax: Axes,
        segments: list[tuple[tuple[float, float], tuple[float, float]]],
        *,
        color: str,
        lw: float,
        gid: str,
        zorder: float = Z["lines"],
    ) -> LineCollection:
        """
        Add ``segments`` (each ``((x0, y0), (x1, y1))`` in yards) to ``ax`` as one LineCollection.
        """
        # TODO(Sam): build the LineCollection (colors, linewidths, zorder, gid), add it, return it.
        #   Hint: see primer §5. capstyle="butt" keeps line ends exactly on their coordinates.
        raise NotImplementedError

    # -- layers -------------------------------------------------------------------------------

    def _draw_surface(self, ax: Axes) -> None:
        """Field fill plus the two end-zone fills (worked example)."""
        s = self.spec
        # lw=0: fills have no outline; the boundary is its own line layer.
        ax.add_patch(
            Rectangle(
                (0, 0),
                s.length,
                s.width,
                facecolor=self.colors["field"],
                lw=0,
                zorder=Z["surface"],
                gid="field",
            )
        )
        for x0 in (0.0, s.length - s.endzone_depth):
            ax.add_patch(
                Rectangle(
                    (x0, 0),
                    s.endzone_depth,
                    s.width,
                    facecolor=self.colors["endzone"],
                    lw=0,
                    zorder=Z["surface"],
                    gid="endzone",
                )
            )

    def _draw_yard_lines(self, ax: Axes) -> None:
        """
        Boundary, goal lines, 10-yd lines (and 5-yd lines in ``full``), all sideline to sideline.

        gids: ``"boundary"``, ``"goal_lines"``, ``"ten_lines"`` (x = 20..100, goal lines excluded),
        ``"five_lines"`` (x = 15, 25, .., 105; ``full`` only).
        """
        # TODO(Sam): one _add_lines call per gid. Use spec.goal_lines, don't hard-code 10/110.
        #   Widths: self.lw["boundary" | "goal_line" | "ten" | "five"].
        #   Colors: boundary + goal lines -> self.colors["line_major"]; 10s and 5s -> ["line"].
        #   Boundary = the 4 edges of the 0..length x 0..width rectangle.
        raise NotImplementedError

    def _draw_hashes(self, ax: Axes) -> None:
        """
        Hash ticks at both rows (spec.hashes), between the goal lines. gid ``"hashes"``.

        ``full``: every yard. ``minimal``: every ``MINIMAL_HASH_STEP`` yards (None = skip).
        """
        # TODO(Sam): each tick is a short segment parallel to the yard lines (constant x),
        #   spec.tick_length long. Check Rule 1 for which edge of the mark sits at 70'9" and set
        #   the segment's y-range to match. Width self.lw["tick"], color self.colors["line"].
        raise NotImplementedError

    def _draw_sideline_ticks(self, ax: Axes) -> None:
        """``full`` only: 1-yd ticks on both sidelines. gid ``"sideline_ticks"``."""
        # TODO(Sam): same as hashes, but starting at y = 0 and y = width, pointing into the field.
        raise NotImplementedError

    def _draw_try_lines(self, ax: Axes) -> None:
        """``full`` only: try-line marks on the 2-yd lines. gid ``"try_lines"``."""
        # TODO(Sam): x from spec.try_line_x_from_goal; length spec.try_line_length,
        #   centered on width / 2.
        raise NotImplementedError

    def _draw_numbers(self, ax: Axes, top_row: str) -> None:
        """
        Yard numbers 10..50..10 at x = 20..100, both rows (spec.number_centers).

        gid ``"yard_numbers"``.
        """
        # TODO(Sam): label = yards to the nearer goal line. Font brand.font("num"), weight="bold"
        #   (no 400 weight, spec §13), size tokens font.size_pt.yard_number,
        #   color self.colors["number"].
        #   Center on (x, y_center). clip_on=True (primer §3). zorder Z["numbers"].
        #   Top row: rotation=180 if top_row == "upside_down", else 0.
        raise NotImplementedError

    def _draw_overlays(self, ax: Axes, los_x: float | None, line_to_gain_x: float | None) -> None:
        """
        LOS (gid ``"los"``) and line to gain (gid ``"line_to_gain"``), sideline to sideline.

        Either one is skipped when its x is None.
        """
        # TODO(Sam): colors brand.color("los") / brand.color("line_to_gain");
        #   widths self.lw["los"] / self.lw["line_to_gain"]; zorder Z["overlays"].
        raise NotImplementedError
