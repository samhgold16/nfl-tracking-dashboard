// Checks play_stats.js on a tiny hand-made play. Run from the repo root:
//   node dashboard/dev/test_play_stats.mjs
import assert from "node:assert/strict";
import { playStats } from "../play_stats.js";

// Two players and the ball, frames 1-5, snap at frame 3.
//   A: 1 yd every frame; a 13 yd/s spike at frame 4 (ignored for speed); frame 5 missing.
//   B: 2 yds a frame after the snap, faster than A.
const row = (nfl_id, frame_id, dis, s) => ({ nfl_id, frame_id, dis, s, is_ball: false });
const frames = [
  row(1, 1, 1, 5), row(1, 2, 1, 5), row(1, 3, 1, 5), row(1, 4, 1, 13),
  row(2, 1, 0, 0), row(2, 2, 0, 0), row(2, 3, 2, 8), row(2, 4, 2, 9.5), row(2, 5, 2, 9),
  ...[1, 2, 3, 4, 5].map((f) => ({ nfl_id: null, frame_id: f, dis: 9, s: 20, is_ball: true })),
];
const stats = playStats(frames, 3);

// Before the snap: nothing yet
assert.deepEqual(stats.at(2.9), { fastest: null, farthest: null });
assert.equal(stats.player(1, 2), null);

// Snap frame: A has 1 yd at 5 yd/s, B 2 yds at 8 yd/s
assert.deepEqual(stats.player(1, 3), { yards: 1, top_speed: 5 });
assert.deepEqual(stats.player(2, 3.5), { yards: 2, top_speed: 8 });

// Frame 4: A's spike counts for distance but not speed
assert.deepEqual(stats.player(1, 4), { yards: 2, top_speed: 5 });

// Last frame: A carries forward over its missing frame; B leads both
assert.deepEqual(stats.player(1, 5), { yards: 2, top_speed: 5 });
assert.deepEqual(stats.at(5), { fastest: { nfl_id: 2, speed: 9.5 }, farthest: { nfl_id: 2, yards: 6 } });

// Past the end: stays on the last frame; the ball is never a player
assert.deepEqual(stats.at(99), stats.at(5));
assert.equal(stats.player(null, 5), null);
assert.equal(stats.lastFrame, 5);

console.log("play_stats: all checks passed");
