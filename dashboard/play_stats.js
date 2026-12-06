// play_stats.js: the live numbers for the dashboard's stat cards, from one play's frames.
//
// Same rules as the Spark tables (analytics/build_player_play.py), so on the play's last frame
// these numbers equal play_summary.fastest_speed / farthest_yards:
//   - only player rows (not the football) at or after the snap frame;
//   - distance = running sum of `dis` (yards moved since the previous frame);
//   - top speed = running max of `s` (yd/s), ignoring readings at or above MAX_SPEED (spikes).
//
// Usage:
//   const stats = playStats(play.frames, play.meta.snap_frame);
//   stats.at(t)              -> {fastest: {nfl_id, speed}, farthest: {nfl_id, yards}} so far,
//                               or nulls before the snap (t in frames, may be fractional)
//   stats.player(nfl_id, t)  -> {yards, top_speed} so far for one player, or null
//
// No imports, so Node can test it: node dashboard/dev/test_play_stats.mjs

export const MAX_SPEED = 12;       // yd/s, same cap as analytics/spark_common.py
export const MPH_PER_YPS = 2.045;  // 1 yd/s = 2.045 mph

export function playStats(frames, snapFrame) {
  const rows = frames.filter((d) => !d.is_ball && d.frame_id >= snapFrame);
  let lastFrame = snapFrame;
  for (const d of rows) lastFrame = Math.max(lastFrame, d.frame_id);
  const n = lastFrame - snapFrame + 1;  // frames from the snap to the end, k = 0 .. n-1

  // Each player's readings by frame offset k (a frame missing from the data adds 0 yards)
  const readings = new Map();
  for (const d of rows) {
    if (!readings.has(d.nfl_id)) {
      readings.set(d.nfl_id, { dis: new Float64Array(n), s: new Float64Array(n).fill(NaN) });
    }
    const r = readings.get(d.nfl_id);
    const k = d.frame_id - snapFrame;
    r.dis[k] = d.dis ?? 0;
    if (d.s != null && d.s < MAX_SPEED) r.s[k] = d.s;
  }

  // Running totals per player: yards so far and top speed so far (NaN until a valid reading)
  const totals = new Map();
  for (const [id, r] of readings) {
    const yards = new Float64Array(n);
    const top = new Float64Array(n);
    let sum = 0;
    let max = NaN;
    for (let k = 0; k < n; k++) {
      sum += r.dis[k];
      if (!Number.isNaN(r.s[k]) && !(r.s[k] <= max)) max = r.s[k];
      yards[k] = sum;
      top[k] = max;
    }
    totals.set(id, { yards, top });
  }

  // The leaders at every frame, computed once so the page only looks them up
  const leaders = [];
  for (let k = 0; k < n; k++) {
    let fastest = null;
    let farthest = null;
    for (const [id, p] of totals) {
      if (!Number.isNaN(p.top[k]) && (fastest === null || p.top[k] > fastest.speed)) {
        fastest = { nfl_id: id, speed: p.top[k] };
      }
      if (farthest === null || p.yards[k] > farthest.yards) {
        farthest = { nfl_id: id, yards: p.yards[k] };
      }
    }
    leaders.push({ fastest, farthest });
  }

  // Frame offset for time t, or -1 before the snap
  const offset = (t) => {
    const k = Math.floor(t) - snapFrame;
    return k < 0 ? -1 : Math.min(k, n - 1);
  };

  return {
    snapFrame,
    lastFrame,
    at(t) {
      const k = offset(t);
      return k < 0 ? { fastest: null, farthest: null } : leaders[k];
    },
    player(nflId, t) {
      const k = offset(t);
      const p = totals.get(nflId);
      if (k < 0 || !p) return null;
      return { yards: p.yards[k], top_speed: Number.isNaN(p.top[k]) ? null : p.top[k] };
    },
  };
}
