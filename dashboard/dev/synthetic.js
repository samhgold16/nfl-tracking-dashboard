// synthetic.js: two made-up plays in the exact shape of the real extract (dashboard/extract/),
// so the dashboard can be built and styled before the real data and the film exist.
// Player names, numbers and scores are fake; the page shows "Data: synthetic play".
//
// The extract shape (build_extract.py will write the same keys):
//   game: {game_id, season, week, home_team, away_team, home_score, away_score,  (final score)
//          tracked_plays, plays: [{play_id, play_index, label}]}               (the play picker)
//   play: {meta:    {game_id, play_id, play_index, qtr, clock, down, ydstogo, yrdln,
//                    posteam, defteam, home_team, away_team, home_score, away_score,  (at the snap)
//                    play_type, yards_gained, description, play_direction,
//                    los_x, line_to_gain_x, snap_frame, first_frame, last_frame,
//                    fastest_nfl_id, fastest_speed, farthest_nfl_id, farthest_yards},
//          players: {nfl_id: {name, short, position, team, jersey}},
//          leaders_before: [{rank, nfl_id, yards, top_speed}],   (game totals before the play)
//          leaders_after:  [{rank, nfl_id, yards, top_speed}],   (and after it)
//          frames:  [{nfl_id, frame_id, x, y, s, dis, event, team, jersey_number, is_ball}]}

import { playStats } from "../play_stats.js";

const W = 160 / 3;
const MID = W / 2;

// One template per side: [jersey, position, x behind(-)/past(+) the LOS, y, yds per frame in x, in y].
// x offsets and speeds are toward the offense's goal, so a template works in either direction.
const OFFENSE = [
  [72, "T", -1, MID - 2.4, 0.01, 0], [65, "G", -1, MID - 1.2, 0.01, 0], [60, "C", -1, MID, 0.01, 0],
  [77, "G", -1, MID + 1.2, 0.01, 0], [70, "T", -1, MID + 2.4, 0.01, 0],
  [17, "QB", -5, MID, -0.08, 0],
  [22, "RB", -7, MID + 1.8, 0.1, 0.12],
  [88, "TE", -1, MID - 5, 0.45, -0.05],
  [11, "WR", -1, 8.0, 0.8, 0.15],      // go route; catches the pass
  [13, "WR", -1.5, 38, 0.6, 0.25],
  [14, "WR", -1, 47.5, 0.75, -0.1],
];
const DEFENSE = [
  [95, "DE", 1.3, MID - 4.5, -0.01, 0], [97, "DT", 1.3, MID - 1.5, -0.01, 0],
  [93, "DT", 1.3, MID + 1.5, -0.01, 0], [91, "DE", 1.3, MID + 4.5, -0.01, 0],
  [54, "OLB", 5, MID - 6, 0.05, 0], [52, "ILB", 5, MID, 0, 0], [44, "OLB", 5, MID + 6, 0.05, 0.02],
  [21, "CB", 1.2, 8, 0.82, 0.17],      // in press on No. 11
  [24, "CB", 6, 45.5, 0.7, -0.05],
  [32, "SS", 13, 19, 0.35, -0.12], [29, "FS", 12, 36, 0.4, -0.1],
];

// Fake game totals before the first synthetic play: [nfl_id, yards, top speed yd/s]
const GAME_SO_FAR = [
  [108, 512, 8.9], [207, 498, 9.3], [210, 471, 8.4], [109, 455, 8.7], [208, 430, 9.1],
  [110, 401, 8.2], [107, 388, 7.9], [209, 377, 8.8],
];

export function syntheticGame() {
  const plays = [
    makePlay({
      play_id: 9001, play_index: 71, qtr: 3, clock: "8:12", down: 2, ydstogo: 7,
      offense: "BUF", defense: "KC", direction: "right", los_x: 45, away_score: 10, home_score: 14,
      offenseIds: 100, defenseIds: 200, totals: GAME_SO_FAR,
    }),
  ];
  // Second play: KC's ball, moving left; game totals carry on from the first play
  plays.push(makePlay({
    play_id: 9002, play_index: 74, qtr: 3, clock: "5:40", down: 1, ydstogo: 10,
    offense: "KC", defense: "BUF", direction: "left", los_x: 75, away_score: 17, home_score: 14,
    offenseIds: 200, defenseIds: 100,
    totals: plays[0].leaders_after_all,
  }));

  const game = {
    game_id: 0, season: 2022, week: 6, home_team: "KC", away_team: "BUF",
    home_score: 20, away_score: 24, tracked_plays: 133,
    plays: plays.map((p) => ({ play_id: p.meta.play_id, play_index: p.meta.play_index,
                               label: p.label })),
  };
  const byId = Object.fromEntries(plays.map((p) => {
    const { label, leaders_after_all, ...play } = p;
    return [p.meta.play_id, play];
  }));
  return { game, plays: byId };
}

function makePlay(o) {
  const dir = o.direction === "right" ? 1 : -1;
  const snap = 21, last = 70, passAt = 40, catchAt = 52;   // pre-snap 2 s, like the clips

  // Players: offense ids o.offenseIds + i, defense o.defenseIds + i
  const side = (template, team, base) => template.map(([jersey, position, dx0, y0, vx, vy], i) => ({
    nfl_id: base + i, team, jersey, position, dx0, y0, vx, vy,
  }));
  const people = [...side(OFFENSE, o.offense, o.offenseIds), ...side(DEFENSE, o.defense, o.defenseIds)];
  const at = (p, f) => {
    const t = Math.max(0, f - snap);
    return { x: o.los_x + dir * (p.dx0 + p.vx * t), y: p.y0 + p.vy * t };
  };
  const qb = people.find((p) => p.position === "QB");
  const wr = people.find((p) => p.jersey === 11 && p.team === o.offense);

  // Frames: every row of a frame carries that frame's event, as in the real data
  const events = { [snap]: "ball_snap", [passAt]: "pass_forward", [catchAt]: "pass_outcome_caught",
                   [last]: "tackle" };
  const frames = [];
  for (let f = 1; f <= last; f++) {
    const event = events[f] ?? null;
    for (const p of people) {
      const now = at(p, f);
      const prev = at(p, f - 1);
      const dis = Math.hypot(now.x - prev.x, now.y - prev.y);
      frames.push({ nfl_id: p.nfl_id, frame_id: f, ...round2(now), s: +(dis * 10).toFixed(2),
                    dis: +dis.toFixed(2), event, team: p.team, jersey_number: p.jersey,
                    is_ball: false });
    }
    // Ball: at the LOS before the snap, with the QB until the throw, in the air, then with No. 11
    let ball;
    if (f < snap) ball = { x: o.los_x - dir * 0.1, y: MID };
    else if (f <= passAt) ball = at(qb, f);
    else if (f >= catchAt) ball = at(wr, f);
    else {
      const k = (f - passAt) / (catchAt - passAt), a = at(qb, passAt), b = at(wr, catchAt);
      ball = { x: a.x + k * (b.x - a.x), y: a.y + k * (b.y - a.y) };
    }
    frames.push({ nfl_id: null, frame_id: f, ...round2(ball), s: null, dis: null, event,
                  team: null, jersey_number: null, is_ball: true });
  }

  // Leaders of this play, with the same function the page uses
  const stats = playStats(frames, snap);
  const end = stats.at(last);
  const gained = Math.round(dir * (at(wr, last).x - o.los_x));

  // Game leaderboard before and after this play (top 5 shown; all kept for the next play)
  const before = new Map(o.totals.map(([id, yards, top]) => [id, { yards, top }]));
  const after = new Map(before);
  for (const p of people) {
    const s = stats.player(p.nfl_id, last);
    const old = after.get(p.nfl_id) ?? { yards: 0, top: 0 };
    after.set(p.nfl_id, { yards: old.yards + s.yards, top: Math.max(old.top, s.top_speed ?? 0) });
  }
  const ranked = (m) => [...m].sort((a, b) => b[1].yards - a[1].yards)
    .map(([nfl_id, v], i) => ({ rank: i + 1, nfl_id, yards: +v.yards.toFixed(1),
                                top_speed: +v.top.toFixed(2) }));

  // Everyone on the field or on the leaderboard, with fake names
  const players = {};
  for (const team of ["BUF", "KC"]) {
    const base = team === o.offense ? o.offenseIds : o.defenseIds;
    const template = team === o.offense ? OFFENSE : DEFENSE;
    template.forEach(([jersey, position], i) => {
      players[base + i] = { name: `${team} No. ${jersey}`, short: `No. ${jersey}`, position, team,
                            jersey };
    });
  }
  // Leaderboard players from the other template (not on the field in this play's roles)
  for (const [id] of after) {
    if (!(id in players)) {
      const team = id < 200 ? "BUF" : "KC";
      players[id] = { name: `${team} player ${id}`, short: `Player ${id}`, position: "", team,
                      jersey: null };
    }
  }

  const ordinal = ["", "1st", "2nd", "3rd", "4th"][o.down];
  const yrdlnTeam = dir === 1 ? (o.los_x - 10 <= 50 ? o.offense : o.defense)
                              : (110 - o.los_x <= 50 ? o.offense : o.defense);
  const yrdln = `${yrdlnTeam} ${Math.min(o.los_x - 10, 110 - o.los_x)}`;
  return {
    meta: {
      game_id: 0, play_id: o.play_id, play_index: o.play_index, qtr: o.qtr, clock: o.clock,
      down: o.down, ydstogo: o.ydstogo, yrdln, posteam: o.offense, defteam: o.defense,
      home_team: "KC", away_team: "BUF", home_score: o.home_score, away_score: o.away_score,
      play_type: "pass", yards_gained: gained,
      description: `(${o.clock}) (Shotgun) Synthetic QB pass deep to No. 11 for ${gained} yards (No. 21).`,
      play_direction: o.direction, los_x: o.los_x, line_to_gain_x: o.los_x + dir * o.ydstogo,
      snap_frame: snap, first_frame: 1, last_frame: last,
      fastest_nfl_id: end.fastest.nfl_id, fastest_speed: end.fastest.speed,
      farthest_nfl_id: end.farthest.nfl_id, farthest_yards: end.farthest.yards,
    },
    players,
    leaders_before: ranked(before).slice(0, 5),
    leaders_after: ranked(after).slice(0, 5),
    frames,
    label: `Q${o.qtr} ${o.clock} · ${o.offense} ${ordinal} & ${o.ydstogo} · pass, ${gained} yds`,
    leaders_after_all: [...after].map(([id, v]) => [id, v.yards, v.top]),
  };
}

function round2({ x, y }) {
  return { x: +x.toFixed(2), y: +y.toFixed(2) };
}
