// Checks views.js on the synthetic plays. Run from the repo root:
//   node dashboard/dev/test_views.mjs
import assert from "node:assert/strict";
import { makeCameras, ballPath, movingAverage, LOS_HEIGHT, FOLLOW_HEIGHT } from "../views.js";
import { syntheticGame } from "./synthetic.js";

const geometry = { length: 120, width: 160 / 3 };
const { plays } = syntheticGame();
const close = (a, b) => Math.abs(a - b) < 1e-9;

for (const aspect of [1.0, 1.8, 3.0]) {
  for (const play of Object.values(plays)) {
    const m = play.meta;
    const cams = makeCameras(play, geometry, aspect);
    for (let t = m.first_frame; t <= m.last_frame; t += 0.5) {
      for (const name of ["los", "follow"]) {
        const [x0, x1, y0, y1] = cams[name](t);
        // always on the field
        assert.ok(x0 >= 0 && x1 <= 120 && y0 >= 0 && y1 <= geometry.width + 1e-9, `${name} off the field`);
        // the card's shape, unless the field itself is too short for it
        const h = Math.min(name === "los" ? LOS_HEIGHT : FOLLOW_HEIGHT, geometry.width);
        assert.ok(close(y1 - y0, h), `${name} height`);
        assert.ok(close(x1 - x0, Math.min(h * aspect, 120)), `${name} width`);
      }
    }
    // the line of scrimmage is inside the "los" view, with more room ahead of the offense
    const [x0, x1] = cams.los(m.snap_frame);
    assert.ok(m.los_x > x0 && m.los_x < x1, "LOS in view");
    const roomAhead = m.play_direction === "right" ? x1 - m.los_x : m.los_x - x0;
    if (x0 > 0 && x1 < 120) assert.ok(roomAhead > (x1 - x0) / 2, "more room ahead of the offense");
    assert.deepEqual(cams.full(), [0, 120, 0, geometry.width]);
  }
}

// Ball path fills gaps; moving average of a straight line stays on it
const path = ballPath([{ frame_id: 1, x: 0, y: 0, is_ball: true }, { frame_id: 3, x: 2, y: 2, is_ball: true }], 1, 4);
assert.deepEqual(path, [{ x: 0, y: 0 }, { x: 0, y: 0 }, { x: 2, y: 2 }, { x: 2, y: 2 }]);
const line = Array.from({ length: 21 }, (_, i) => ({ x: i, y: 2 * i }));
assert.deepEqual(movingAverage(line, 3)[10], { x: 10, y: 20 });

console.log("views: all checks passed");
