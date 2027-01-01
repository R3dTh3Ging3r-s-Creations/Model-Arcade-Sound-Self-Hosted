// One clock per immutable score revision. Tempo is quarter notes per minute.
// A ramp interpolates BPM linearly in score ticks.
const cache = new WeakMap();
const ppq = 480;
const scale = 60 / ppq;

function elapsed(point, ticks) {
  return point.slope && ticks >= 0
    ? (scale * Math.log1p((point.slope * ticks) / point.bpm)) / point.slope
    : (scale * ticks) / point.bpm;
}

export function scoreClock(score) {
  if (cache.has(score)) return cache.get(score);
  const points = [];
  function add({ bar, beats, unit, bpm, ramp }) {
    const previous = points.at(-1);
    let start = 0,
      time = 0;
    if (previous) {
      const delta = (bar - previous.bar) * previous.barTicks;
      if (ramp) previous.slope = (bpm - previous.bpm) / delta;
      start = previous.start + delta;
      previous.nextStart = start;
      time = previous.time + elapsed(previous, delta);
    }
    const beatTicks = (4 * ppq) / unit;
    points.push({ bar, beats, unit, bpm, start, time, beatTicks, barTicks: beats * beatTicks, slope: 0 });
  }
  add({ bar: 1, beats: score.beats, unit: score.unit, bpm: score.bpm });
  for (const change of score.conductor || []) add(change);
  function segment(key, value) {
    let lo = 0,
      hi = points.length;
    while (hi - lo > 1) {
      const mid = (hi + lo) >> 1;
      if (points[mid][key] > value) hi = mid;
      else lo = mid;
    }
    return points[lo];
  }
  // Extrapolate with the last tempo and meter when extending the arrangement.
  function barStart(bar) {
    const p = segment('bar', bar);
    return p.start + (bar - p.bar) * p.barTicks;
  }
  function barAt(tick) {
    const p = segment('start', tick);
    return p.bar + Math.floor((Math.max(0, tick) - p.start) / p.barTicks);
  }
  function barsThrough(endTick) {
    const p = segment('start', endTick);
    return p.bar - 1 + Math.ceil((endTick - p.start - 1e-7) / p.barTicks);
  }
  function at(tick) {
    const p = segment('start', tick);
    const bar = barAt(tick);
    return {
      bar,
      beats: p.beats,
      unit: p.unit,
      beatTicks: p.beatTicks,
      barTicks: p.barTicks,
      start: p.start + (bar - p.bar) * p.barTicks,
      bpm: p.bpm + Math.max(0, tick - p.start) * p.slope,
    };
  }
  function seconds(tick) {
    const p = segment('start', tick);
    return p.time + elapsed(p, tick - p.start);
  }
  function tick(seconds) {
    const p = segment('time', seconds);
    const t = (seconds - p.time) / scale;
    return p.start + (p.slope && t >= 0 ? (p.bpm * Math.expm1(t * p.slope)) / p.slope : p.bpm * t);
  }
  const length = barStart(score.bars + 1);
  // Moving a recorded clip preserves the source duration. Its width in the
  // score depends on the tempo at the destination and every change it crosses.
  function after(start, ms) {
    return tick(seconds(start) + ms / 1000);
  }
  function msBetween(start, end) {
    return (seconds(end) - seconds(start)) * 1000;
  }
  function position(tick) {
    const p = at(tick);
    const within = tick - p.start;
    return [p.bar, 1 + Math.floor(within / p.beatTicks), within % p.beatTicks];
  }
  // Web Audio interpolates parameters in seconds, but gestures interpolate in ticks.
  // Include tempo boundaries and subdivide ramps for accurate in-between playback.
  function curve(events, field) {
    if (points.length === 1 || events.length < 2) return events;
    const result = [events[0]];
    for (const next of events.slice(1)) {
      const prev = result.at(-1);
      let t = prev.tick;
      while (t < next.tick) {
        const p = segment('start', t);
        const boundary = p.nextStart ?? Infinity;
        t = Math.min(next.tick, boundary, p.slope ? t + 120 : Infinity);
        if (t < next.tick)
          result.push({
            tick: t,
            [field]: prev[field] + ((next[field] - prev[field]) * (t - prev.tick)) / (next.tick - prev.tick),
          });
      }
      result.push(next);
    }
    return result;
  }
  function snap(tick, grid, nearest = true) {
    // Reset the grid at every bar. A 5/8 bar need not contain a whole
    // number of quarters or eighth-note triplets.
    const { start, barTicks } = at(tick);
    const offset = (tick - start) / grid;
    const lower = Math.floor(offset) * grid;
    const upper = Math.min(barTicks, lower + grid);
    return start + (nearest && tick - start >= (upper + lower) / 2 ? upper : lower);
  }
  function shift(tick, delta, grid) {
    // Preserve how far a performed note sits ahead of or behind the grid.
    const anchor = snap(tick, grid);
    return snap(anchor + delta, grid) - anchor;
  }
  function cell(tick, grid) {
    return Math.min(grid, barStart(barAt(tick) + 1) - tick);
  }
  function retime(notes, fromBpm) {
    const convert = (t) => Math.round(tick((t * scale) / fromBpm));
    return notes.map((n) => {
      const start = convert(n.start);
      return { ...n, start, length: Math.max(1, convert(n.start + n.length) - start) };
    });
  }
  function pulses() {
    const result = [];
    for (let bar = 1; bar <= score.bars; bar++) {
      const meter = at(barStart(bar));
      for (let beat = 0; beat < meter.beats; beat++) {
        const t = meter.start + beat * meter.beatTicks;
        result.push({ tick: t, time: seconds(t), downbeat: beat === 0 });
      }
    }
    return result;
  }
  const clock = {
    snap,
    shift,
    cell,
    retime,
    pulses,
    barStart,
    barAt,
    barsThrough,
    at,
    seconds,
    tick,
    length,
    duration: seconds(length),
    after,
    msBetween,
    position,
    curve,
  };
  cache.set(score, clock);
  return clock;
}
