// playhead.js: the dashboard's clock. Its value is t, the time in the play measured in frames
// (fractional: 37.4 is 0.4 of the way from frame 37 to 38; field.js interpolates).
//
// Two clocks with the same controls (Play/Pause and a scrubber with event marks):
//   timerPlayhead: a timer, for plays without a film clip
//   videoPlayhead: the film's own clock, so the field stays in step with the video through
//                  play, pause and seeking:  t = snap_frame + (video time − snap_time_s) × fps
//
// In the page (OJS): viewof t = timerPlayhead({...}) or videoPlayhead({...}). The element fires
// "input" whenever t changes, which is how Observable inputs tell the page their value changed.

// The shared controls. The scrubber runs from `min` to `max` in the clock's own units
// (frames for the timer, video seconds for the film); marks are [{at, label}] in those units.
function controls({ min, max, step, marks, invalidation }) {
  const el = document.createElement("div");
  el.className = "playhead";
  el.innerHTML = `
    <button type="button" class="playhead-button" aria-label="Play">Play</button>
    <div class="playhead-track">
      <input type="range" min="${min}" max="${max}" step="${step}" aria-label="Time in the play">
      <div class="playhead-marks"></div>
    </div>`;

  // Event marks under the scrubber ("snap", "throw", ...)
  const markBox = el.querySelector(".playhead-marks");
  for (const { at, label } of marks) {
    const pct = (100 * (at - min)) / (max - min);
    if (pct < 0 || pct > 100) continue;
    const m = document.createElement("span");
    m.textContent = label;
    m.style.left = `${pct}%`;
    if (pct > 92) m.classList.add("playhead-mark-end");   // keep a label near the end inside
    markBox.append(m);
  }
  // Once laid out (and whenever the scrubber's width changes): each label goes on the top line
  // if it fits, else on the second line, else it is hidden (on a narrow scrubber; the clock card
  // still names the latest event)
  const arrange = () => {
    const right = { top: -Infinity, low: -Infinity };   // right edge of the last label per line
    for (const m of markBox.children) {
      m.classList.remove("playhead-mark-low", "playhead-mark-hidden");
      const r = m.getBoundingClientRect();
      const line = r.left >= right.top + 6 ? "top" : r.left >= right.low + 6 ? "low" : null;
      if (line) right[line] = r.right;
      if (line === "low") m.classList.add("playhead-mark-low");
      if (!line) m.classList.add("playhead-mark-hidden");
    }
  };
  const ro = new ResizeObserver(arrange);
  ro.observe(markBox);
  invalidation?.then(() => ro.disconnect());

  const button = el.querySelector("button");
  const showPlaying = (playing) => {
    button.textContent = playing ? "Pause" : "Play";
    button.setAttribute("aria-label", button.textContent);
  };
  return { el, button, range: el.querySelector("input"), showPlaying };
}

export function timerPlayhead({ first, last, start = first, fps = 10, marks = [], invalidation }) {
  const ui = controls({ min: first, max: last, step: 0.1, invalidation,
                        marks: marks.map((m) => ({ at: m.frame, label: m.label })) });
  const { el, range } = ui;

  let playing = false;
  let previous = null;   // time of the previous screen refresh, ms
  let request = null;

  function set(t) {
    el.value = Math.min(Math.max(t, first), last);
    range.value = el.value;
    el.dispatchEvent(new Event("input", { bubbles: true }));
  }

  // One step per screen refresh: advance t by the real time elapsed since the last one
  function tick(now) {
    if (previous != null) set(el.value + ((now - previous) / 1000) * fps);
    previous = now;
    if (el.value >= last) pause();
    else request = requestAnimationFrame(tick);
  }
  function play() {
    if (el.value >= last) set(first);
    playing = true;
    previous = null;
    ui.showPlaying(true);
    request = requestAnimationFrame(tick);
  }
  function pause() {
    playing = false;
    cancelAnimationFrame(request);
    ui.showPlaying(false);
  }

  ui.button.addEventListener("click", () => (playing ? pause() : play()));
  range.addEventListener("input", (e) => {
    e.stopPropagation();   // set() sends the one "input" event the page listens to
    pause();
    set(Number(range.value));
  });
  invalidation?.then(pause);   // the page replaced this playhead (another play was picked)

  el.value = start;
  range.value = start;
  return el;
}

// `video` is a loaded <video> element; `snapTime` is the video time of the snap (clips.csv).
// Keys: space plays and pauses; ← and → step one tracking frame (0.1 s). With sync = true, a
// readout under the scrubber shows the exact video time, and the , and . keys step one video
// frame, to find snap_time_s for clips.csv.
export function videoPlayhead({ video, snapTime, snapFrame, first, last, fps = 10, marks = [],
                                videoFps = 60, sync = false, invalidation }) {
  const toFrame = (seconds) => snapFrame + (seconds - snapTime) * fps;
  const toSeconds = (frame) => snapTime + (frame - snapFrame) / fps;
  const ui = controls({ min: 0, max: video.duration, step: 0.01, invalidation,
                        marks: marks.map((m) => ({ at: toSeconds(m.frame), label: m.label })) });
  const { el, range } = ui;

  const readout = document.createElement("div");
  readout.className = "playhead-sync";
  if (sync) el.append(readout);

  // Read the video's clock and tell the page. Before the tracking starts or after it ends,
  // the field holds its first or last frame while the film keeps running. A clip that stops a
  // moment before the tracking does still ends the play: at the film's end the field shows the
  // last frame (where the description and the final leaderboard appear).
  function update() {
    const atEnd = video.ended || video.currentTime >= video.duration - 0.05;
    el.value = atEnd ? last : Math.min(Math.max(toFrame(video.currentTime), first), last);
    range.value = video.currentTime;
    if (sync) {
      readout.textContent = `video ${video.currentTime.toFixed(3)} s · frame ${toFrame(video.currentTime).toFixed(1)}` +
        ` · snap_time_s now ${snapTime.toFixed(3)} · keys , and . step one video frame`;
    }
    el.dispatchEvent(new Event("input", { bubbles: true }));
  }

  // While playing, update once per displayed video frame (or per screen refresh as a fallback)
  let request = null;
  function loop() {
    update();
    if (video.paused || video.ended) return;
    request = video.requestVideoFrameCallback
      ? video.requestVideoFrameCallback(loop)
      : requestAnimationFrame(loop);
  }
  function stopLoop() {
    if (request == null) return;
    if (video.cancelVideoFrameCallback) video.cancelVideoFrameCallback(request);
    cancelAnimationFrame(request);
    request = null;
  }

  const toggle = () => {
    if (video.paused || video.ended) {
      if (video.ended) video.currentTime = 0;
      video.play();
    } else {
      video.pause();
    }
  };
  ui.button.addEventListener("click", toggle);
  range.addEventListener("input", (e) => {
    e.stopPropagation();   // update() sends the one "input" event the page listens to
    video.pause();
    video.currentTime = Number(range.value);
  });
  const onPlay = () => { ui.showPlaying(true); stopLoop(); loop(); };
  const onPause = () => { ui.showPlaying(false); stopLoop(); update(); };
  const onKey = (e) => {
    if (e.target.closest?.("input, select, textarea")) return;
    if (!el.offsetParent) return;   // the Play page is hidden (Game or Report page showing)
    if (e.key === " ") { e.preventDefault(); toggle(); }
    // ← and → step one tracking frame (0.1 s) back or forward
    if (e.key === "ArrowLeft" || e.key === "ArrowRight") {
      e.preventDefault();
      video.pause();
      const step = (e.key === "ArrowRight" ? 1 : -1) / fps;
      video.currentTime = Math.min(Math.max(video.currentTime + step, 0), video.duration);
    }
    if (sync && (e.key === "," || e.key === ".")) {
      video.pause();
      video.currentTime = Math.max(0, video.currentTime + (e.key === "." ? 1 : -1) / videoFps);
    }
  };
  const videoEvents = { play: onPlay, pause: onPause, ended: onPause, click: toggle,
                        seeked: update };   // seeked: after the scrubber or a key moved the video
  for (const [name, fn] of Object.entries(videoEvents)) video.addEventListener(name, fn);
  document.addEventListener("keydown", onKey);
  invalidation?.then(() => {   // the page replaced this playhead (another play was picked)
    video.pause();
    stopLoop();
    for (const [name, fn] of Object.entries(videoEvents)) video.removeEventListener(name, fn);
    document.removeEventListener("keydown", onKey);
  });

  el.value = Math.min(Math.max(toFrame(video.currentTime), first), last);
  range.value = video.currentTime;
  if (sync) update();
  return el;
}

// Load a clip; resolves to the <video> element once its length is known, or null if the file
// is missing or can't be played (the page then runs on the timer).
//
// The whole clip (a few MB) is downloaded into memory first and played from there. Seeking a
// video streamed straight from a server needs the server to answer byte-range requests; some
// don't (quarto preview), and there the browser jumps back to the start on every seek. From
// memory, the scrubber works on any server. Each clip is downloaded once per page load.
const clipCache = new Map();   // src -> Promise of an object URL (or null)

function clipUrl(src) {
  if (!clipCache.has(src)) {
    clipCache.set(src, fetch(src)
      .then((r) => (r.ok ? r.blob() : null))
      .then((blob) => (blob ? URL.createObjectURL(blob) : null))
      .catch(() => null));
  }
  return clipCache.get(src);
}

export async function loadVideo(src) {
  const url = await clipUrl(src);
  if (!url) return null;
  return new Promise((resolve) => {
    const video = document.createElement("video");
    video.className = "film-video";
    video.muted = true;
    video.playsInline = true;
    video.preload = "auto";
    video.addEventListener("loadedmetadata", () => resolve(video), { once: true });
    video.addEventListener("error", () => resolve(null), { once: true });
    video.src = url;
  });
}
