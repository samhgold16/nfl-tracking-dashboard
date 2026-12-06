// views.js: which part of the field the dashboard shows, as camera functions for field.js.
// Each camera maps time t (in frames) to a view [x0, x1, y0, y1] in yards, shaped like the
// field card (aspect = card width / height) so the field fills it without empty bands.
//
//   "full":   the whole field (the card shows empty bands if its shape differs)
//   "los":    a fixed close-up around the line of scrimmage, more room ahead of the offense
//   "follow": a close-up that follows the football, smoothed so the view glides instead of
//             jumping (a moving average of the ball's path, so it also works when seeking)
//
// No imports, so Node can test it: node dashboard/dev/test_views.mjs

export const LOS_HEIGHT = 40;       // yards of field height shown in the "los" view
export const FOLLOW_HEIGHT = 34;    // ... and in the "follow" view
export const SMOOTH_FRAMES = 8;     // moving average over ±8 frames (±0.8 s) of the ball's path

export function makeCameras(play, geometry, aspect) {
  const L = geometry.length;
  const W = geometry.width;
  const m = play.meta;
  const ahead = m.play_direction === "left" ? -1 : 1;   // the offense moves toward +x or −x

  // A view of the given height (in yards) and the card's shape, centred on (cx, cy),
  // shifted (never shrunk) to stay on the field
  const box = (cx, cy, height) => {
    const h = Math.min(height, W);
    const w = Math.min(h * aspect, L);
    const x0 = clamp(cx - w / 2, 0, L - w);
    const y0 = clamp(cy - h / 2, 0, W - h);
    return [x0, x0 + w, y0, y0 + h];
  };

  const ball = ballPath(play.frames, m.first_frame, m.last_frame);
  const smooth = movingAverage(ball, SMOOTH_FRAMES);
  const at = (path, t) => {
    const k = clamp(t - m.first_frame, 0, path.length - 1);
    const i = Math.floor(k);
    const f = k - i;
    const a = path[i];
    const b = path[Math.min(i + 1, path.length - 1)];
    return { x: a.x + f * (b.x - a.x), y: a.y + f * (b.y - a.y) };
  };

  // "los": fixed for the whole play; the LOS sits 30% in from the offense's own side
  const snapBall = at(ball, m.snap_frame);
  const losW = Math.min(Math.min(LOS_HEIGHT, W) * aspect, L);
  const losView = box(m.los_x + ahead * 0.2 * losW, snapBall.y, LOS_HEIGHT);

  return {
    full: () => [0, L, 0, W],
    los: () => losView,
    follow: (t) => {
      const c = at(smooth, t);
      return box(c.x, c.y, FOLLOW_HEIGHT);
    },
  };
}

// The football's position on every frame from first to last; a frame without a ball row
// (rare tracking gaps) keeps the previous position.
export function ballPath(frames, first, last) {
  const byFrame = new Map();
  for (const d of frames) if (d.is_ball) byFrame.set(d.frame_id, { x: d.x, y: d.y });
  const path = [];
  let prev = byFrame.get(first) ?? [...byFrame.values()][0] ?? { x: 60, y: 160 / 6 };
  for (let f = first; f <= last; f++) {
    prev = byFrame.get(f) ?? prev;
    path.push(prev);
  }
  return path;
}

// Centred moving average over ±n points (fewer at the ends)
export function movingAverage(path, n) {
  return path.map((_, i) => {
    let x = 0, y = 0, count = 0;
    for (let j = Math.max(0, i - n); j <= Math.min(path.length - 1, i + n); j++) {
      x += path[j].x;
      y += path[j].y;
      count++;
    }
    return { x: x / count, y: y / count };
  });
}

function clamp(v, lo, hi) {
  return Math.min(Math.max(v, lo), hi);
}
