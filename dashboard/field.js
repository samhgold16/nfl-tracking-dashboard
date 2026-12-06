// field.js: draw an NFL field and the players of one tracking frame into an <svg>.
//
// Units: everything is in yards, the tracking data's own units (x 0-120 along the field,
// y 0-53.33 across it). Colours, sizes and geometry come from visualization/tokens.json.
// It draws the real field direction (raw x, y), so the picture matches the game film.
//
// Usage:
//   const tokens = await loadTokens("../visualization/tokens.json");
//   const field = createField(svgElement, tokens);   // theme and detail default from tokens
//   field.setPlay(play);                              // play = {meta, frames}, see below
//   field.drawFrame(37.4);                            // fractional frames are interpolated
//   field.setTheme("editorial");                      // redraws the field, keeps the frame
//   field.setView(x0, x1, y0, y1);                    // show this part of the field (yards)
//   field.setCamera((t) => [x0, x1, y0, y1]);         // or a view that moves with time t
//   field.onPlayerClick((nflId) => ...);              // called when a player is clicked
//   field.onPlayerHover((nflId) => ...);              // pointer enters a player (nflId) or leaves (null)
//   field.playerRect(nflId);                          // that player's dot on screen (DOMRect) or null
//
// play.meta:   {posteam, los_x, line_to_gain_x, focal: [nfl_id, ...] or null}
// play.frames: [{nfl_id, frame_id, x, y, team, jersey_number, is_ball}, ...]

import * as d3 from "https://cdn.jsdelivr.net/npm/d3@7.9.0/+esm";

const PX_PER_PT = 4 / 3;  // tokens give line widths in points; CSS uses pixels

export async function loadTokens(url) {
  const response = await fetch(url);
  if (!response.ok) throw new Error(`Could not load ${url}: ${response.status}`);
  return response.json();
}

export function createField(svgElement, tokens, options = {}) {
  const geo = tokens.field.geometry;
  const L = geo.length;
  const W = geo.width;
  const C = tokens.color;
  const P = tokens.players;

  let theme = options.theme ?? tokens.defaults.field_theme;
  let detail = options.detail ?? tokens.defaults.field_detail;
  let topRow = options.topRow ?? tokens.field.numbers.top_row;  // "upside_down" | "readable"
  let view = [0, L, 0, W];                                        // visible x0, x1, y0, y1 (yards)
  let camera = null;                                              // t -> view, or null for a fixed view
  let clickHandler = null;                                        // nfl_id -> void
  let hoverHandler = null;                                        // nfl_id or null -> void
  let play = null;
  let byFrame = new Map();    // frame_id -> rows in that frame
  let tracks = new Map();     // nfl_id -> (frame_id -> row); the ball is under the key "ball"
  let currentT = null;        // last time drawn, in frames (may be fractional)

  const svg = d3.select(svgElement).attr("preserveAspectRatio", "xMidYMid meet");
  svg.selectAll("*").remove();

  // Layers, back to front: SVG draws in document order, so the order here is the z-order.
  const layer = {};
  for (const name of ["surface", "lines", "numbers", "overlays", "trails", "players", "ball"]) {
    layer[name] = svg.append("g").attr("class", name);
  }

  // Data y runs up from the y = 0 sideline; SVG y runs down. The flip happens here only.
  const sy = (y) => W - y;

  // A line in yards whose width stays the same number of pixels at any zoom.
  function line(g, x1, y1, x2, y2, color, widthPt) {
    return g.append("line")
      .attr("x1", x1).attr("y1", sy(y1)).attr("x2", x2).attr("y2", sy(y2))
      .attr("stroke", color)
      .attr("stroke-width", widthPt * PX_PER_PT)
      .attr("vector-effect", "non-scaling-stroke");
  }

  // ---- the field ------------------------------------------------------------------------

  function drawField() {
    const t = tokens.field.themes[theme];
    const lw = tokens.field.line_width_pt;
    const [goalA, goalB] = [geo.endzone_depth, L - geo.endzone_depth];
    for (const name of ["surface", "lines", "numbers"]) layer[name].selectAll("*").remove();

    // Surface: the field, then the two end zones on top
    layer.surface.append("rect")
      .attr("x", 0).attr("y", 0).attr("width", L).attr("height", W).attr("fill", t.field);
    for (const x0 of [0, goalB]) {
      layer.surface.append("rect")
        .attr("x", x0).attr("y", 0).attr("width", geo.endzone_depth).attr("height", W)
        .attr("fill", t.endzone);
    }

    // Yard lines: goal lines, every 10 yd, and every 5 yd in "full"
    for (const x of [goalA, goalB]) line(layer.lines, x, 0, x, W, t.line_major, lw.goal_line);
    for (let x = goalA + 10; x < goalB; x += 10) line(layer.lines, x, 0, x, W, t.line, lw.ten);
    if (detail === "full") {
      for (let x = goalA + 5; x < goalB; x += 10) line(layer.lines, x, 0, x, W, t.line, lw.five);
    }

    // Hash ticks on both hash rows: every yard in "full", halfway between 10-yd lines in "minimal"
    const hashRows = [geo.hash_from_sideline, W - geo.hash_from_sideline];
    const half = geo.tick_length / 2;
    for (let x = goalA + 1; x < goalB; x += 1) {
      const onLine = x % 5 === 0 && (detail === "full" || x % 10 === 0);
      const wanted = detail === "full" ? !onLine : x % 10 === 5;
      if (!wanted) continue;
      for (const y of hashRows) line(layer.lines, x, y - half, x, y + half, t.line, lw.tick);
      if (detail === "full") {  // 1-yd ticks along both sidelines, a small gap in from the edge
        line(layer.lines, x, 0.2, x, 0.2 + geo.tick_length, t.line, lw.tick);
        line(layer.lines, x, W - 0.2 - geo.tick_length, x, W - 0.2, t.line, lw.tick);
      }
    }

    // Try-line marks on the 2-yd lines ("full" only)
    if (detail === "full") {
      for (const x of [goalA + geo.try_line_x_from_goal, goalB - geo.try_line_x_from_goal]) {
        line(layer.lines, x, W / 2 - geo.try_line_length / 2, x, W / 2 + geo.try_line_length / 2,
             t.line, lw.tick);
      }
    }

    // Boundary around the whole field
    layer.lines.append("rect")
      .attr("x", 0).attr("y", 0).attr("width", L).attr("height", W)
      .attr("fill", "none").attr("stroke", t.line_major)
      .attr("stroke-width", lw.boundary * PX_PER_PT).attr("vector-effect", "non-scaling-stroke");

    // Yard numbers: yards to the nearer goal line, 2 yd tall, bottom edge 12 yd in from each sideline.
    // Barlow's digits are about 0.7 of the font size, so font size = number height / 0.7.
    const numberRows = [
      geo.number_bottom_from_sideline + geo.number_height / 2,
      W - geo.number_bottom_from_sideline - geo.number_height / 2,
    ];
    for (let x = goalA + 10; x < goalB; x += 10) {
      const label = Math.min(x - goalA, goalB - x);
      numberRows.forEach((y, row) => {
        const flip = row === 1 && topRow === "upside_down";
        layer.numbers.append("text")
          .attr("x", x).attr("y", sy(y))
          .attr("transform", flip ? `rotate(180 ${x} ${sy(y)})` : null)
          .attr("text-anchor", "middle").attr("dominant-baseline", "central")
          .attr("font-family", `"${tokens.font.head}", sans-serif`).attr("font-weight", 700)
          .attr("font-size", geo.number_height / 0.7)
          .attr("fill", t.number)
          .text(label);
      });
    }
  }

  // ---- play overlays: line of scrimmage and line to gain ---------------------------------

  function drawOverlays() {
    const lw = tokens.field.line_width_pt;
    layer.overlays.selectAll("*").remove();
    if (!play) return;
    const { los_x, line_to_gain_x } = play.meta;
    if (los_x != null) line(layer.overlays, los_x, 0, los_x, W, C.los, lw.los);
    if (line_to_gain_x != null) {
      line(layer.overlays, line_to_gain_x, 0, line_to_gain_x, W, C.line_to_gain, lw.line_to_gain);
    }
  }

  // ---- players, trails and the ball -----------------------------------------------------

  // Returns 0 while the SVG has no size yet (not laid out, or hidden).
  function pixelsPerYard() {
    const box = svgElement.getBoundingClientRect();
    return Math.min(box.width / (view[1] - view[0]), box.height / (view[3] - view[2])) || 0;
  }

  const trackKey = (d) => (d.is_ball ? "ball" : d.nfl_id);

  // Everyone's position at time t, in frames. The data has one row per 0.1 s; for a fractional
  // t (e.g. 37.4) each position is interpolated in a straight line between frames 37 and 38,
  // so the animation moves at the screen's refresh rate instead of jumping 10 times a second.
  function positionsAt(t) {
    const k = Math.floor(t);
    const f = t - k;
    return (byFrame.get(k) ?? []).map((d) => {
      const next = tracks.get(trackKey(d))?.get(k + 1) ?? d;
      return { ...d, x: d.x + f * (next.x - d.x), y: d.y + f * (next.y - d.y) };
    });
  }

  // A fading trail: the last N whole frames of one track plus the current position, as short
  // segments whose opacity rises from alpha[0] (oldest) to alpha[1] (newest).
  function trailSegments(key, t, current, color) {
    const { frames: n, alpha } = P.trail;
    const track = tracks.get(key);
    if (!track) return [];
    const points = [];
    for (let j = Math.floor(t) - n + 1; j <= Math.floor(t); j++) {
      if (track.has(j)) points.push(track.get(j));
    }
    points.push(current);
    const last = Math.max(points.length - 2, 1);
    return points.slice(1).map((b, i) => ({
      a: points[i], b, color, opacity: alpha[0] + (i / last) * (alpha[1] - alpha[0]),
    }));
  }

  function drawFrame(t) {
    if (!play) return;
    currentT = t;
    if (camera) applyView(camera(t));
    const themeColors = tokens.field.themes[theme];
    const rows = positionsAt(t);
    const people = rows.filter((d) => !d.is_ball);
    const ball = rows.filter((d) => d.is_ball);
    const focal = new Set(play.meta.focal ?? []);

    // Radius in yards, but never smaller than min_radius_pt on screen; numbers hide when tiny.
    const ppy = pixelsPerYard();
    const r = ppy > 0 ? Math.max(P.radius_yd, (P.min_radius_pt * PX_PER_PT) / ppy) : P.radius_yd;
    const showNumbers = r * ppy >= P.min_number_px;

    // Colours: offense = the possession team. Non-focal players get the muted tints; a theme
    // can override them (the green broadcast field needs darker tints than the off-white one).
    const muted = themeColors.player_muted ?? C.role_muted;
    const role = (d) => (d.team === play.meta.posteam ? "offense" : "defense");
    const isFull = (d) => focal.size === 0 || focal.has(d.nfl_id);
    const fill = (d) => (isFull(d) ? C.role[role(d)] : muted[role(d)]);

    // Trails: focal players (or everyone, if tokens say "all"), plus the ball if tokens say so
    const trailPeople = P.trail.who === "all" ? people : people.filter((d) => focal.has(d.nfl_id));
    const segments = trailPeople.flatMap((d) => trailSegments(d.nfl_id, t, d, C.role[role(d)]));
    if (P.trail.ball && ball.length) segments.push(...trailSegments("ball", t, ball[0], C.ball));

    layer.trails.selectAll("line")
      .data(segments)
      .join("line")
      .attr("x1", (s) => s.a.x).attr("y1", (s) => sy(s.a.y))
      .attr("x2", (s) => s.b.x).attr("y2", (s) => sy(s.b.y))
      .attr("stroke", (s) => s.color).attr("stroke-opacity", (s) => s.opacity)
      .attr("stroke-width", P.trail.width_pt * PX_PER_PT).attr("stroke-linecap", "round")
      .attr("vector-effect", "non-scaling-stroke");

    // Players: one <g> per nfl_id, kept across frames and moved each frame
    layer.players.selectAll("g.player")
      .data(people, (d) => d.nfl_id)
      .join((enter) => {
        const g = enter.append("g").attr("class", "player")
          .style("cursor", "pointer")
          .on("click", (event, d) => clickHandler?.(d.nfl_id))
          .on("pointerenter", (event, d) => hoverHandler?.(d.nfl_id))
          .on("pointerleave", () => hoverHandler?.(null));
        g.append("circle").attr("class", "dot").attr("vector-effect", "non-scaling-stroke");
        g.append("circle").attr("class", "ring").attr("fill", "none")
          .attr("vector-effect", "non-scaling-stroke");
        g.append("text").attr("text-anchor", "middle").attr("dominant-baseline", "central")
          .attr("font-family", `"${tokens.font.num}", sans-serif`).attr("font-weight", 700);
        return g;
      })
      .attr("transform", (d) => `translate(${d.x},${sy(d.y)})`)
      .call((g) => {
        g.select("circle.dot")
          .attr("r", r).attr("fill", fill)
          .attr("stroke", themeColors.player_edge).attr("stroke-width", P.edge_pt * PX_PER_PT);
        g.select("circle.ring")
          .attr("r", r + P.focal_ring_gap_yd)
          .attr("stroke", C.focal_ring).attr("stroke-width", P.focal_ring_pt * PX_PER_PT)
          .attr("display", (d) => (focal.has(d.nfl_id) ? null : "none"));
        g.select("text")
          .attr("font-size", r * 1.25)
          .attr("fill", (d) => numberColor(fill(d), C.ink))
          .attr("display", showNumbers ? null : "none")
          .text((d) => d.jersey_number ?? "");
      });

    // The ball: a small brown mark with a white edge, on top of everything
    layer.ball.selectAll("circle")
      .data(ball)
      .join("circle")
      .attr("cx", (d) => d.x).attr("cy", (d) => sy(d.y))
      .attr("r", P.ball_radius_yd)
      .attr("fill", C.ball).attr("stroke", C.ball_edge)
      .attr("stroke-width", P.edge_pt * PX_PER_PT).attr("vector-effect", "non-scaling-stroke");
  }

  // ---- public controls ------------------------------------------------------------------

  function setPlay(newPlay) {
    play = newPlay;
    byFrame = d3.group(play.frames, (d) => d.frame_id);
    tracks = d3.index(play.frames, trackKey, (d) => d.frame_id);
    drawOverlays();
  }

  function frameIds() {
    return [...byFrame.keys()].sort((a, b) => a - b);
  }

  // The visible part of the field, in yards (y up from the y = 0 sideline), kept on the field.
  function applyView([x0, x1, y0 = 0, y1 = W]) {
    view = [Math.max(0, x0), Math.min(L, x1), Math.max(0, y0), Math.min(W, y1)];
    // SVG y runs down, so the box's top edge is the data's y1
    svg.attr("viewBox", `${view[0]} ${sy(view[3])} ${view[1] - view[0]} ${view[3] - view[2]}`);
  }

  function setView(x0, x1, y0 = 0, y1 = W) {
    camera = null;
    applyView([x0, x1, y0, y1]);
    if (currentT != null) drawFrame(currentT);  // number visibility depends on zoom
  }

  // A view that follows the play: fn(t) returns [x0, x1, y0, y1] for time t (in frames)
  function setCamera(fn) {
    camera = fn;
    if (currentT != null) drawFrame(currentT);
  }

  function onPlayerClick(fn) {
    clickHandler = fn;
  }

  function onPlayerHover(fn) {
    hoverHandler = fn;
  }

  // Where a player's dot is on screen right now (for a tooltip), or null if not drawn
  function playerRect(nflId) {
    const dot = layer.players.selectAll("g.player")
      .filter((d) => d.nfl_id === nflId).select("circle.dot").node();
    return dot ? dot.getBoundingClientRect() : null;
  }

  function setTheme(name) {
    if (!(name in tokens.field.themes)) throw new Error(`Unknown field theme: ${name}`);
    theme = name;
    drawField();
    if (currentT != null) drawFrame(currentT);  // player colours follow the theme
  }

  function setDetail(name) {
    if (!["minimal", "full"].includes(name)) throw new Error(`Unknown detail: ${name}`);
    detail = name;
    drawField();
  }

  drawField();
  setView(0, L);
  return { setPlay, drawFrame, frameIds, setView, setCamera, setTheme, setDetail, onPlayerClick,
           onPlayerHover, playerRect };
}

// White or ink text on a coloured dot, whichever has the higher WCAG contrast.
function numberColor(fillHex, inkHex) {
  const luminance = (hex) => {
    const [r, g, b] = [1, 3, 5].map((i) => parseInt(hex.slice(i, i + 2), 16) / 255)
      .map((c) => (c <= 0.03928 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4));
    return 0.2126 * r + 0.7152 * g + 0.0722 * b;
  };
  const contrast = (a, b) => (Math.max(a, b) + 0.05) / (Math.min(a, b) + 0.05);
  const fill = luminance(fillHex);
  return contrast(fill, 1) >= contrast(fill, luminance(inkHex)) ? "white" : inkHex;  // white: luminance 1
}
