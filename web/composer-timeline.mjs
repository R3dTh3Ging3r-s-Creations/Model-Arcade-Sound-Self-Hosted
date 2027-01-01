// Edits are ordinary score patches. MIDI regions own notes by onset, not by index,
// so a piano-roll edit or MCP lane replacement never leaves stale note references.
import { scoreClock } from './composer-clock.mjs';

const clamp = (v, lo, hi) => Math.max(lo, Math.min(hi, v));
const byStart = (a, b) => a.start - b.start;
const endOf = (n) => n.start + n.length;
const total = (s) => scoreClock(s).length;
const maxTicks = (s) => Math.floor(scoreClock(s).tick(8 * 60));
const clipWidth = (clip, score) => scoreClock(score).after(clip.start, clip.duration_ms) - clip.start;
function trimTicks(clip, edge, delta, sourceDuration, score) {
  const clock = scoreClock(score);
  const edgeTick = edge === 'left' ? clip.start : clock.after(clip.start, clip.duration_ms);
  return trimClip(clip, edge, Math.round(clock.msBetween(edgeTick, edgeTick + delta)), sourceDuration, score);
}
const inside = (region, n) => n.start >= region.start && n.start < endOf(region);
const percentage = (x, width) => (100 * x) / width + '%';
const esc = (s) =>
  String(s)
    .replaceAll('&', '&amp;')
    .replaceAll('<', '&lt;')
    .replaceAll('>', '&gt;')
    .replaceAll('"', '&quot;');
const validate = (ok, message) => {
  if (!ok) throw new RangeError(message);
};

// A single path keeps scrolling cheap even for hundreds of irregular measures.
export function barLines(score) {
  const clock = scoreClock(score);
  const path = Array.from({ length: score.bars }, (_, i) => `M${clock.barStart(i + 1)} 0v1`).join('');
  return `<svg class="bar-lines" viewBox="0 0 ${clock.length} 1" preserveAspectRatio="none" aria-hidden="true"><path d="${path}" vector-effect="non-scaling-stroke"/></svg>`;
}

// The overview is passive. Group strokes by velocity to avoid one node per note.
export function noteOverview(notes, length) {
  if (!notes.length) return '';
  const pitches = notes.map((n) => n.pitch),
    top = Math.max(...pitches),
    range = Math.max(1, top - Math.min(...pitches));
  const groups = Array(6).fill('');
  for (const n of notes) {
    const y = 23 + ((top - n.pitch) * 50) / range;
    groups[Math.floor((n.velocity * groups.length) / 128)] += `M${n.start} ${y.toFixed(1)}h${n.length}`;
  }
  const paths = groups
    .map((d, i) => d && `<path opacity="${(i + 5) / 10}" vector-effect="non-scaling-stroke" d="${d}"/>`)
    .join('');
  return `<div class="rg-keys"><svg width="100%" height="100%" viewBox="0 0 ${length} 100" preserveAspectRatio="none" aria-hidden="true" stroke="var(--accent)" stroke-width="1.8" stroke-linecap="round" fill="none">${paths}</svg></div>`;
}

export function midiRegions(track, score) {
  if (track.instrument === 'audio') return [];
  // Infer a handle for MIDI material between saved regions, including old projects.
  const saved = track.regions || [],
    notes = track.notes;
  if (!notes.length) return saved.slice();
  const clock = scoreClock(score);
  const regions = [];
  let start = 0;
  const ordered = notes.toSorted(byStart);
  let i = 0;
  for (let j = 0; j <= saved.length; j++) {
    const region = saved[j],
      end = region?.start ?? total(score);
    while (i < ordered.length && ordered[i].start < start) i++;
    if (i < ordered.length && ordered[i].start < end) {
      const from = Math.max(start, clock.barStart(clock.barAt(ordered[i].start)));
      let last = 0;
      while (i < ordered.length && ordered[i].start < end) last = Math.max(last, endOf(ordered[i++]));
      regions.push({
        name: track.name,
        start: from,
        length: Math.min(end, clock.barStart(clock.barsThrough(last) + 1)) - from,
      });
    }
    if (region) {
      regions.push(region);
      start = endOf(region);
    }
  }
  return regions.length <= 256 ? regions : saved.slice();
}

function sortedRegions(regions) {
  validate(regions.length <= 256, 'Use up to 256 MIDI regions per track.');
  const result = regions.toSorted(byStart);
  for (const [i, r] of result.entries()) {
    validate(
      Number.isInteger(r.start) && r.start >= 0 && Number.isInteger(r.length) && r.length > 0,
      'Choose a positive region length.',
    );
    validate(r.name.trim(), 'Name this region.');
    validate(
      !i || endOf(result[i - 1]) <= r.start,
      'Move the region to open space or choose a later repeat position.',
    );
  }
  return result;
}

// Marking a section only repartitions its timeline, preserving every event.
export function markRegion(regions, region) {
  const result = [region];
  for (const old of regions) {
    if (endOf(old) <= region.start || old.start >= endOf(region)) {
      result.push(old);
      continue;
    }
    if (old.start < region.start) result.push({ ...old, length: region.start - old.start });
    if (endOf(old) > endOf(region))
      result.push({ ...old, start: endOf(region), length: endOf(old) - endOf(region) });
  }
  return sortedRegions(result);
}

export function regionPatch(track, regions, index, target, { copy = false, count = 1 } = {}) {
  const previous = regions[index];
  validate(previous, 'Select a region first.');
  validate(Number.isInteger(count) && count >= 1 && count <= 256, 'Choose 1–256 copies.');
  if (
    target &&
    !copy &&
    count === 1 &&
    target.length === previous.length &&
    target.start === previous.start
  ) {
    return { regions: sortedRegions(regions.with(index, target)), notes: track.notes };
  }
  const source = track.notes.filter((n) => inside(previous, n));
  const notes = copy ? track.notes.slice() : track.notes.filter((n) => !inside(previous, n));
  const next = copy ? regions.slice() : regions.filter((_, i) => i !== index);
  if (target) {
    validate(notes.length + source.length * count <= 8192, 'This repeat would exceed 8,192 notes.');
    const ratio = target.length / previous.length;
    for (let i = 0; i < count; i++) {
      const dest = { ...target, start: target.start + i * target.length };
      next.push(dest);
      for (const n of source) {
        const at = Math.min(dest.length - 1, Math.round((n.start - previous.start) * ratio));
        const until = Math.round((endOf(n) - previous.start) * ratio);
        notes.push({ ...n, start: dest.start + at, length: Math.max(1, until - at) });
      }
    }
  }
  return { regions: sortedRegions(next), notes };
}

function sliceNotes(notes, start, end) {
  return notes
    .filter((n) => n.start < end && endOf(n) > start)
    .map((n) => {
      const from = Math.max(n.start, start);
      return { ...n, start: from, length: Math.min(endOf(n), end) - from };
    });
}

export function applyTake(notes, take, overdub = false) {
  if (overdub) return [...notes, ...take.notes];
  const kept = [];
  for (const n of notes) {
    if (endOf(n) <= take.start || n.start >= endOf(take)) {
      kept.push(n);
      continue;
    }
    if (n.start < take.start) kept.push({ ...n, length: take.start - n.start });
    if (endOf(n) > endOf(take)) kept.push({ ...n, start: endOf(take), length: endOf(n) - endOf(take) });
  }
  return [...kept, ...take.notes];
}

export function captured(track, notes, range, stopTick) {
  const { start, end, mode } = range;
  const recorded = sliceNotes(notes, start, end);
  if (!recorded.length) return null;
  // Quantization can lengthen a short note beyond the moment Stop was pressed.
  const last = recorded.reduce((t, n) => Math.max(t, endOf(n)), stopTick ?? start);
  const take = {
    name: 'Take ' + ((track.takes?.length || 0) + 1),
    start,
    length: Math.min(last, end) - start,
    notes: recorded,
  };
  return { notes: applyTake(track.notes, take, mode === 'overdub'), takes: [...(track.takes || []), take] };
}

export function trimClip(clip, edge, deltaMs, duration, score) {
  // On the arrangement lane the left edge moves with the trim. In the waveform
  // editor the destination stays fixed while the musician slips the source.
  const next = { ...clip };
  if (edge === 'left') {
    const floor = score
      ? -Math.min(clip.offset_ms, Math.floor(scoreClock(score).seconds(clip.start) * 1000))
      : -clip.offset_ms;
    const amount = clamp(deltaMs, floor, clip.duration_ms - 1);
    next.offset_ms += amount;
    next.duration_ms -= amount;
    if (score) next.start = Math.round(scoreClock(score).after(clip.start, amount));
  } else if (edge === 'right') {
    next.duration_ms = clamp(clip.duration_ms + deltaMs, 1, duration - clip.offset_ms);
  } else {
    next.offset_ms = clamp(clip.offset_ms + deltaMs, 0, duration - clip.duration_ms);
  }
  return next;
}

export function copyClip(clips, index, score, count = 1) {
  const clip = clips[index];
  validate(
    Number.isInteger(count) && count >= 1 && clips.length + count <= 64,
    'Use up to 64 audio clips per score.',
  );
  const copies = Array.from({ length: count }, (_, i) => ({
    ...clip,
    start: Math.round(scoreClock(score).after(clip.start, (i + 1) * clip.duration_ms)),
  }));
  return [...clips, ...copies];
}

export function splitClip(clips, index, cursor, score) {
  const clip = clips[index];
  const ms = Math.round(scoreClock(score).msBetween(clip.start, cursor));
  validate(ms > 0 && ms < clip.duration_ms, 'Place the playhead inside the clip first.');
  return clips.toSpliced(
    index,
    1,
    { ...clip, duration_ms: ms },
    { ...clip, start: cursor, offset_ms: clip.offset_ms + ms, duration_ms: clip.duration_ms - ms },
  );
}

export function patchBars(patch, score) {
  let end = total(score);
  for (const list of [patch.notes, patch.regions, patch.takes]) {
    for (const piece of list || []) end = Math.max(end, endOf(piece));
  }
  for (const clip of patch.clips || [])
    end = Math.max(end, scoreClock(score).after(clip.start, clip.duration_ms));
  return scoreClock(score).barsThrough(end);
}

export function envelope(buffer, width) {
  const channels = Array.from({ length: buffer.numberOfChannels }, (_, i) => buffer.getChannelData(i));
  const peaks = new Float32Array(width);
  for (let i = 0; i < width; i++) {
    const start = Math.floor((i * buffer.length) / width);
    const stop = Math.max(start + 1, Math.floor(((i + 1) * buffer.length) / width));
    let value = 0;
    for (const samples of channels)
      for (let j = start; j < stop; j++) value = Math.max(value, Math.abs(samples[j]));
    peaks[i] = value;
  }
  return peaks;
}

const lanes = {
  automation: {
    name: 'Volume',
    min: -60,
    max: 12,
    neutral: 0,
    field: 'db',
    unit: ' dB',
    ticks: [12, 0, -12, -24, -36, -48, -60],
    color: '#72dec6',
    hint: 'Track gain offset in dB.',
  },
  expression: {
    name: 'Expression',
    min: 0,
    max: 127,
    neutral: 127,
    field: 'value',
    unit: '',
    ticks: [127, 96, 64, 32, 0],
    color: '#89bfff',
    hint: 'CC11 shapes dynamics. 127 gives full expression.',
    amount: 54,
    amountLabel: 'Quiet level',
    shapes: { swell: 'Swell', rise: 'Crescendo', fall: 'Diminuendo', dip: 'Dip' },
  },
  pitch_bend: {
    name: 'Pitch bend',
    min: -200,
    max: 200,
    neutral: 0,
    field: 'value',
    unit: ' ct',
    ticks: [200, 100, 0, -100, -200],
    color: '#ffb078',
    hint: '100 cents equals one semitone. Zero returns to the written pitch.',
    amount: -80,
    amountLabel: 'Bend · cents',
    shapes: { scoop: 'Scoop into pitch', dip: 'Bend and return', fall: 'Bend away' },
  },
  modulation: {
    name: 'Modulation',
    min: 0,
    max: 127,
    neutral: 0,
    field: 'value',
    unit: '',
    ticks: [127, 96, 64, 32, 0],
    color: '#d3a8ff',
    hint: 'CC1 controls vibrato depth. Zero turns vibrato off.',
    amount: 65,
    amountLabel: 'Depth',
    shapes: { vibrato: 'Vibrato', fade_in: 'Fade in', fade_out: 'Fade out' },
  },
};
function checkPoint(p, lane, limit) {
  validate(Number.isInteger(p.tick) && p.tick >= 0 && p.tick <= limit, 'Choose a tick in this arrangement.');
  const v = p[lane.field];
  validate(Number.isInteger(v) && v >= lane.min && v <= lane.max, 'Choose a value within the lane range.');
}
export function placePoint(points, index, point, laneName = 'automation', limit = Infinity) {
  const lane = lanes[laneName],
    cap = laneName === 'automation' ? 256 : 1024;
  checkPoint(point, lane, limit);
  const next = points.filter((_, i) => i !== index);
  validate(!next.some((p) => p.tick === point.tick), 'There is already a point at that tick.');
  validate(next.length < cap, `Use up to ${cap} points in this lane.`);
  return [...next, point].sort((a, b) => a.tick - b.tick);
}

// Values at either edge hold. Empty lanes are neutral and existing points interpolate linearly.
export function laneValue(laneName, points, tick) {
  const lane = lanes[laneName],
    key = lane.field;
  if (!points.length) return lane.neutral;
  const next = points.findIndex((p) => p.tick >= tick);
  if (next === -1) return points.at(-1)[key];
  if (next === 0) return points[0][key];
  const a = points[next - 1],
    b = points[next];
  return Math.round(a[key] + ((b[key] - a[key]) * (tick - a.tick)) / (b.tick - a.tick));
}

// A freehand stroke replaces only its own span. Reversing over a tick revises its value.
export function drawStroke(laneName, points, samples, limit) {
  const lane = lanes[laneName];
  validate(
    lane?.field === 'value' && samples.length,
    'Choose a performance lane and draw at least one point.',
  );
  const stroke = new Map();
  for (const sample of samples) {
    checkPoint(sample, lane, limit);
    stroke.set(sample.tick, sample);
  }
  const sorted = [...stroke.values()].sort((a, b) => a.tick - b.tick);
  const rest = points.filter((p) => p.tick < sorted[0].tick || p.tick > sorted.at(-1).tick);
  validate(rest.length + sorted.length <= 1024, 'Use up to 1024 points in this lane. Try a coarser grid.');
  return [...rest, ...sorted].sort((a, b) => a.tick - b.tick);
}

export function drawGesture(laneName, points, { start, end, amount, shape }, limit) {
  const lane = lanes[laneName];
  validate(lane?.shapes && Object.hasOwn(lane.shapes, shape), 'Choose a gesture for this lane.');
  validate(end > start, 'End the gesture after its first tick.');
  checkPoint({ tick: start, value: amount }, lane, limit);
  checkPoint({ tick: end, value: amount }, lane, limit);
  const normal = lane.neutral;
  const levels = {
    swell: [amount, normal, amount],
    vibrato: [normal, amount, amount, normal],
    fade_in: [normal, amount],
    fade_out: [amount, normal],
    dip: [normal, amount, normal],
    scoop: [amount, normal],
    rise: [amount, normal],
    fall: [normal, amount],
  }[shape];
  const length = end - start;
  validate(length >= levels.length - 1, 'Use a longer interval for this gesture.');
  const curve = [];
  // Anchor both edges to the prior lane so the new gesture cannot pull distant notes out of tune.
  if (start > 0) curve.push({ tick: start - 1, value: laneValue(laneName, points, start - 1) });
  for (let i = 1; i < levels.length; i++) {
    const from = start + Math.round((length * (i - 1)) / (levels.length - 1));
    const to = start + Math.round((length * i) / (levels.length - 1));
    const steps = levels[i] === levels[i - 1] ? 1 : Math.min(8, to - from);
    for (let j = i === 1 ? 0 : 1; j <= steps; j++) {
      const t = j / steps;
      curve.push({
        tick: from + Math.round(t * (to - from)),
        value: Math.round(levels[i - 1] + (levels[i] - levels[i - 1]) * t * t * (3 - 2 * t)),
      });
    }
  }
  if (end < limit) curve.push({ tick: end + 1, value: laneValue(laneName, points, end + 1) });
  return drawStroke(laneName, points, curve, limit);
}
// Bake shaped fades into ordinary dB points. Offline prints, live playback and
// other clients use precisely the same automation, including at boundaries.
export function drawFade(points, from, to, shape) {
  validate(to.tick > from.tick, 'End the fade after its first tick.');
  const easing = {
    linear: (t) => t,
    smooth: (t) => t * t * (3 - 2 * t),
    in: (t) => t * t,
    out: (t) => 1 - (1 - t) ** 2,
  }[shape];
  validate(typeof easing === 'function', 'Choose a fade shape.');
  const steps = shape === 'linear' ? 1 : Math.min(24, to.tick - from.tick);
  const result = points.filter((p) => p.tick < from.tick || p.tick > to.tick);
  for (let i = 0; i <= steps; i++) {
    const t = i / steps;
    result.push({
      tick: from.tick + Math.round((to.tick - from.tick) * t),
      db: Math.round(from.db + (to.db - from.db) * easing(t)),
    });
  }
  validate(result.length <= 256, 'Remove some points before drawing this curve.');
  return result.sort((a, b) => a.tick - b.tick);
}

const css = `
#recordMode{font-size:12px;gap:6px;min-width:0!important;margin-left:3px;border:1px solid var(--edge)!important}
#recordMode[data-punch]{color:#ff8f8f}
.lane .rg-block,#sourceRange{position:absolute;padding:0;min-height:0;min-width:4px;text-align:left;display:block;touch-action:none;cursor:grab;user-select:none;overflow:hidden;top:5px;bottom:5px;border:1px solid color-mix(in srgb,var(--accent) 58%,transparent);border-left:3px solid var(--accent);border-radius:4px;background:color-mix(in srgb,var(--accent) 15%,transparent)}
.rg-block span{font-size:10px;text-shadow:0 1px 2px var(--bg);position:absolute;top:0;left:6px;right:5px;text-overflow:ellipsis;overflow:hidden;white-space:nowrap;color:var(--ink);line-height:12px}
.lane .rg-block:focus-visible,.lane .rg-block:hover,.lane .rg-block.dragging{z-index:1;box-shadow:inset 0 0 0 1px var(--accent);background:color-mix(in srgb,var(--accent) 28%,transparent)}
.rg-block.dragging,#sourceRange.dragging{cursor:grabbing;opacity:.75}
.lane [data-rg-audio]{background:repeating-linear-gradient(110deg,transparent 0 6px,#ffffff17 6px 8px),color-mix(in srgb,var(--accent) 29%,transparent)}
.lane .rg-block[data-mixed]{bottom:43%}
.lane [data-rg-audio][data-mixed]{bottom:4px;top:62%}
.lane .rg-block [data-edge],#sourceRange [data-edge]{position:absolute;top:0;bottom:0;width:min(22%,12px);cursor:ew-resize}
[data-edge=left]{left:0}
[data-edge=right]{right:0}
[data-edge]::after{content:"";position:absolute;top:19%;bottom:19%;width:2px;left:50%;border-radius:2px;background:var(--accent)}
.rg-block [data-edge]::after{opacity:0}
.rg-block:hover [data-edge]::after,.rg-block:focus-visible [data-edge]::after{opacity:.9}
.rg-punch{position:absolute;background:#fa797b1a;border-inline:1px dashed #fa797b;pointer-events:none;inset-block:0}
.bar-lines{position:absolute;inset:0;width:100%;height:100%;pointer-events:none;stroke:var(--line);shape-rendering:crispEdges}
.rg-keys{position:absolute;inset:9% 0 0;pointer-events:none}
.rg-keys[data-mixed]{inset:23% 0 38%}
.rg-list{overflow:auto;max-height:220px}
.rg-row{display:flex;flex-wrap:wrap;justify-content:space-between;align-items:center;gap:8px;padding:9px 0;border-top:1px solid var(--line)}
.rg-row :is(button,small){font-size:12px}
.rg-label{display:grid;gap:3px;flex:1;min-width:min(200px,100%);max-width:100%}
.rg-title{margin-top:8px}
.rg-title h3{color:var(--accent)}
.rg-wave,.rg-auto,.rg-scope{position:relative;min-width:0;isolation:isolate}
.rg-wave,.rg-auto{background:var(--bed);color:var(--accent);border-radius:6px;border:1px solid var(--edge);height:106px;user-select:none;padding:0}
.rg-wave{overflow:hidden}.rg-wave svg,.rg-auto svg{width:100%;height:100%;display:block;pointer-events:none}
#sourceRange{top:0;bottom:0;background:color-mix(in srgb,var(--accent) 22%,transparent);border-inline:3px solid var(--accent);box-shadow:0 0 0 200vw #060a1466}
#sourceRange [data-edge]::after{height:16px;width:3px;top:calc(50% - 8px)}
.rg-scope{padding:10px;border:1px solid var(--edge);border-radius:7px;gap:8px}
.rg-scope>small,.rg-readout{font:12px ui-monospace,monospace;font-variant-numeric:tabular-nums}
.rg-auto{height:165px;margin:8px 12px 4px 42px;cursor:crosshair;touch-action:none}
.rg-auto [data-db]{position:absolute;left:0;right:0;height:1px;background:#8a9bb52d;pointer-events:none;color:var(--muted)}
.rg-auto [data-db]::before{content:attr(data-db);position:absolute;right:calc(100% + 8px);top:-7px;font:11px ui-monospace,monospace}
.rg-auto [data-db="0"]{background:#8396af9a}
.rg-dot{border:0;background:transparent!important;min-height:0;position:absolute;transform:translate(-50%,-50%);height:23px;width:23px;padding:0;touch-action:none;cursor:move;border-radius:50%}
.rg-dot::before{content:"";width:10px;height:10px;background:var(--accent);border-radius:50%;border:1px solid var(--bed)}
.rg-dot.dense{width:11px;height:16px}
.rg-dot.dense::before{width:7px;height:7px}
.rg-dot:hover::before,.rg-dot:focus::before,.rg-dot.dragging::before{background:#fff;box-shadow:0 0 0 3px color-mix(in srgb,var(--accent) 55%,transparent)}
.rg-points{display:flex;overflow:auto;gap:5px;scroll-snap-type:x proximity;padding-bottom:4px}
.rg-points button{font-size:12px;flex:0 0 auto;scroll-snap-align:start}
@media (max-width:700px){.rg-block span{display:none}.rg-row .flex{gap:4px}.rg-row button{padding-inline:6px}.rg-scope{padding:6px}.rg-auto{height:132px}}
.rg-auto [data-db][data-neutral]{background:color-mix(in srgb,var(--accent) 46%,transparent)}
.rg-controls{display:grid;gap:10px;grid-template-columns:minmax(0,1fr);container-type:inline-size}
.rg-lanes{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:7px}
.rg-lanes button{display:flex;gap:10px;justify-content:flex-start;align-items:center;padding:9px 11px;color:var(--ink);border-color:var(--line);background:var(--panel);white-space:normal;text-align:left}
.rg-lanes small{margin-left:auto;font-size:11px;font-variant-numeric:tabular-nums}
.rg-lanes button[aria-pressed=true]{color:var(--ink);border-color:var(--tone);background:color-mix(in srgb,var(--tone) 13%,var(--panel));font-weight:610}
.rg-lanes svg{color:var(--tone);width:36px;height:18px}
.rg-controls .rg-command button{font-size:12px}
.rg-controls .rg-command #newGesture{color:var(--ink);border-color:var(--accent)}
.rg-controls #drawLane[aria-pressed=true]{color:#111924;background:var(--accent)}
.rg-controls #autoReadout{color:var(--accent)}
.rg-controls .rg-auto[data-drawing] .rg-dot{pointer-events:none}
.rg-auto.dragging .rg-dot{visibility:hidden}
.rg-controls .rg-points button{max-width:none}
.rg-controls .rg-points:empty{display:none}
.rg-controls .rg-points button:hover{color:var(--accent)}
@container(max-width:740px){
 .rg-lanes{grid-template-columns:repeat(2,minmax(0,1fr))}
 .rg-lanes button{gap:6px;padding:7px 9px}
 .rg-command{gap:5px}
}
@container(max-width:340px){
 .rg-lanes svg{display:none}
 .rg-lanes button{padding:7px 5px;font-size:12px}
}
`;

function drag(event, node, move, finish, cancel, click) {
  // Capture one pointer. Cancellation never commits a half-finished edit.
  if (event.button !== 0 || !event.isPrimary) return;
  node.setPointerCapture(event.pointerId);
  let changed = false;
  const active = (e) => e.pointerId === event.pointerId;
  const controller = new AbortController();
  const options = { signal: controller.signal };
  function close() {
    controller.abort();
    node.classList.remove('dragging');
    if (node.hasPointerCapture(event.pointerId)) node.releasePointerCapture(event.pointerId);
  }
  node.addEventListener(
    'pointermove',
    (e) => {
      if (!active(e)) return;
      if (!changed && Math.hypot(e.clientX - event.clientX, e.clientY - event.clientY) < 3) return;
      changed = true;
      node.classList.add('dragging');
      move(e);
    },
    options,
  );
  node.addEventListener(
    'pointerup',
    (e) => {
      if (!active(e)) return;
      close();
      if (changed) finish();
      else click?.();
    },
    options,
  );
  for (const type of ['pointercancel', 'lostpointercapture'])
    node.addEventListener(
      type,
      (e) => {
        if (!active(e)) return;
        close();
        cancel();
      },
      options,
    );
}

const handles = '<em data-edge="left"></em><em data-edge="right"></em>';
const secondsLabel = (ms) => (ms / 1000).toFixed(3) + ' s';
const titleField = (value) =>
  `<label>Name<input name="name" maxlength="80" required value="${esc(value)}"></label>`;

export function createTimeline({
  root,
  score,
  part,
  catalog,
  cursor,
  snap,
  change,
  patch,
  tell,
  dialog,
  field,
  edit,
  audioFor,
  seek,
  view,
  clearSelection,
}) {
  const $ = (id) => root.getElementById(id);
  const style = $('session').ownerDocument.createElement('style');
  style.textContent = css;
  $('session').before(style);
  let laneName = 'automation',
    drawing = false;
  let mode = 'overdub',
    punchFrom = 1,
    punchThrough = 1,
    clipIndex = 0,
    lastTrack,
    lastProject,
    lastView,
    waveTicket = 0;
  function reset() {
    waveTicket++;
    laneName = 'automation';
    drawing = false;
    mode = 'overdub';
    punchFrom = punchThrough = 1;
    clipIndex = 0;
    lastTrack = lastProject = lastView = undefined;
    $('recordMode')?.remove();
  }
  function attempt(action) {
    if (!edit()) return;
    try {
      action();
    } catch (e) {
      if (!(e instanceof RangeError)) throw e;
      tell(e.message, true);
    }
  }
  function save(track, patchData) {
    const s = score();
    const bars = patchBars(patchData, s);
    validate(
      bars <= 512 && scoreClock(s).seconds(scoreClock(s).barStart(bars + 1)) <= 480 + 1e-9,
      'Keep the arrangement within eight minutes and 512 bars.',
    );
    const update = { track_id: track.id, track: patchData };
    if (bars > s.bars) update.settings = { bars };
    return change(update, 'edit', () => {
      if (track === part() && patchData.notes) clearSelection?.();
    });
  }
  function position(tick, s = score()) {
    return scoreClock(s).position(tick).join('.');
  }
  const rangeText = (r) => `${position(r.start)} – ${position(endOf(r))}`;
  const titleOf = (clip) =>
    catalog().assets.find((a) => a.take_id === clip.take_id)?.title || 'Library audio';
  const sourceLength = (clip) =>
    Math.max(
      clip.offset_ms + clip.duration_ms,
      Math.round((catalog().assets.find((a) => a.take_id === clip.take_id)?.duration || 0) * 1000),
    );

  function recording() {
    const s = score(),
      clock = scoreClock(s);
    if (mode === 'punch')
      return { mode, start: clock.barStart(punchFrom), end: clock.barStart(punchThrough + 1) };
    return { mode, start: cursor() >= total(s) ? 0 : cursor(), end: total(s) };
  }
  function recordingOptions() {
    const s = score();
    dialog(
      'Record MIDI',
      `<label>Recording mode<select name="mode" id="recordType">
    <option value="overdub">Overdub · add notes</option>
    <option value="replace">Replace · from the playhead to Stop</option>
    <option value="punch">Punch · replace selected bars</option></select></label>
    <div id="punchBars" class="two">${field('from', 'Punch in · first bar', punchFrom, 1, s.bars)}${field('through', 'Through bar', punchThrough, 1, s.bars)}</div>
    <small id="recordHint"></small>
    <small>${roomForTake(part(), 1) ? 'Each performance is kept under Regions → Recorded takes.' : 'The take archive is full. New recordings will be saved in the score and History.'} An empty recording leaves the track unchanged.</small>`,
      (v) =>
        attempt(() => {
          validate(
            +v.from <= +v.through || v.mode !== 'punch',
            'Choose an end bar at or after the first bar.',
          );
          mode = v.mode;
          if (mode === 'punch') {
            punchFrom = +v.from;
            punchThrough = +v.through;
            seek?.(scoreClock(s).barStart(punchFrom));
          }
          $('dialog').close();
          recordMode();
        }),
    );
    const type = $('recordType');
    if (!type) return;
    type.value = mode;
    type.onchange = () => {
      $('punchBars').hidden = type.value !== 'punch';
      $('recordHint').textContent = {
        overdub: 'Layer new notes on the current performance.',
        replace: 'Replace notes only in the recording interval. Earlier and later music stays in place.',
        punch: 'Start at the first selected bar. Stop early to leave the rest of the phrase intact.',
      }[type.value];
    };
    type.onchange();
  }
  function recordMode() {
    $('recordMode')?.remove();
    root.querySelectorAll('.rg-punch').forEach((e) => e.remove());
    if (!part() || part().instrument === 'audio') return;
    punchThrough = Math.min(score().bars, punchThrough);
    punchFrom = Math.min(punchThrough, punchFrom);
    const punch = mode === 'punch';
    const text = punch
      ? `Punch ${punchFrom === punchThrough ? punchFrom : punchFrom + '–' + punchThrough}`
      : mode === 'overdub'
        ? 'Overdub'
        : 'Replace';
    $('record').insertAdjacentHTML(
      'afterend',
      `<button id="recordMode" aria-label="Recording mode · ${text}" title="Choose recording mode" ${punch ? 'data-punch' : ''}>${text} ▾</button>`,
    );
    $('recordMode').onclick = () => attempt(recordingOptions);
    if (punch) {
      const clock = scoreClock(score()),
        size = clock.length,
        start = clock.barStart(punchFrom);
      const marker = `<div class="rg-punch" style="left:${percentage(start, size)};width:${percentage(clock.barStart(punchThrough + 1) - start, size)}"></div>`;
      for (const lane of root.querySelectorAll('#rulerTime,.line.selected .lane'))
        lane.insertAdjacentHTML('beforeend', marker);
    }
  }

  function roomForTake(track, count) {
    const archived = score().tracks.reduce(
      (amount, t) => amount + (t.takes || []).reduce((n, take) => n + take.notes.length, 0),
      0,
    );
    return (track.takes?.length || 0) < 32 && archived + count <= 8192;
  }

  function capture(track, notes, range, stopTick) {
    const result = captured(track, notes, range, stopTick);
    if (!result) return null;
    if (!roomForTake(track, result.takes.at(-1).notes.length)) {
      delete result.takes;
      tell('Take storage is full. This pass will be saved in the score and History only.', true);
    }
    return result;
  }

  function editRegion(track, regions, index) {
    const region = regions[index],
      limit = maxTicks(score());
    dialog(
      'Edit MIDI region',
      titleField(region.name) +
        `<div class="two">
      ${field('start', 'Start · ticks', region.start, 0, limit - 1)}
      ${field('length', 'Length · ticks', region.length, 1, limit)}</div>
      <small>Resizing stretches note positions and lengths together. Recorded takes stay at their original timing.</small>
      <div class="flex"><button id="regionSplit" type="button">Split at playhead</button>
      <button id="regionRepeat" type="button">Repeat</button>
      <button id="regionDelete" type="button" class="danger">Delete with notes</button></div>`,
      (v) =>
        attempt(() => {
          save(
            track,
            regionPatch(track, regions, index, { name: v.name.trim(), length: +v.length, start: +v.start }),
          );
        }),
    );
    if (!$('regionSplit')) return;
    $('regionSplit').onclick = () =>
      attempt(() => {
        const at = cursor();
        validate(at > region.start && at < endOf(region), 'Place the playhead inside this region.');
        save(track, { regions: markRegion(regions, { ...region, start: at, length: endOf(region) - at }) });
      });
    $('regionRepeat').onclick = () => {
      $('dialog').close();
      repeat(track, regions, index);
    };
    $('regionDelete').onclick = () => attempt(() => save(track, regionPatch(track, regions, index, null)));
  }
  function repeat(track, regions, index) {
    const region = regions[index];
    let at = endOf(region);
    for (const next of regions.slice(index + 1)) {
      if (at + region.length <= next.start) break;
      at = endOf(next);
    }
    dialog(
      'Repeat ' + region.name,
      `<div class="two">
      ${field('start', 'First copy · ticks', at, 0, maxTicks(score()) - 1)}
      ${field('count', 'Additional copies', 1, 1, 255)}</div>
      <small>Each copy can be edited independently. Open space is required. The arrangement can extend to fit.</small>`,
      (v) =>
        attempt(() =>
          save(
            track,
            regionPatch(
              track,
              regions,
              index,
              { ...region, start: +v.start },
              { copy: true, count: +v.count },
            ),
          ),
        ),
    );
  }
  function pickClip(track, index) {
    if (part()?.id !== track.id) return;
    clipIndex = index;
    if (lastView === 'Clips') waveform();
    else view?.('Clips');
  }
  function drawLanes() {
    const s = score(),
      width = total(s);
    for (const line of $('arrangement').querySelectorAll('[data-id]')) {
      const lane = line.querySelector('.lane');
      if (!lane) continue;
      const track = s.tracks.find((t) => t.id === line.dataset.id);
      if (!track) continue;
      const regions = midiRegions(track, s);
      const mixed = regions.length && track.clips.length;
      lane.querySelectorAll('.rg-block').forEach((e) => e.remove());
      lane.querySelector('.rg-keys')?.toggleAttribute('data-mixed', !!mixed);
      const controls = [];
      function block(source, index, isClip) {
        const title = isClip ? titleOf(source) : source.name;
        const kind = isClip ? 'Audio clip' : 'MIDI region';
        const len = isClip ? clipWidth(source, s) : source.length;
        controls.push(`<button type="button" class="rg-block" ${mixed ? 'data-mixed' : ''} data-rg-${isClip ? 'audio' : 'midi'}="${index}"
          aria-label="${kind} · ${esc(title)} at ${position(source.start)}"
          title="${esc(title)} · Drag to move, drag an edge to resize, Alt-drag to copy, Enter to edit"
          style="left:${percentage(source.start, width)};width:${percentage(len, width)}">${title === track.name ? '' : '<span>' + esc(title) + '</span>'}${handles}</button>`);
      }
      regions.forEach((r, i) => block(r, i, false));
      track.clips.forEach((c, i) => block(c, i, true));
      lane.insertAdjacentHTML('beforeend', controls.join(''));
      lane.onpointerdown = (e) => {
        if (!edit()) return;
        const button = e.target.closest('.rg-block');
        if (!button) return;
        const isClip = 'rgAudio' in button.dataset;
        const index = +(button.dataset.rgAudio ?? button.dataset.rgMidi);
        const source = isClip ? track.clips[index] : regions[index];
        const edge = e.target.dataset.edge,
          copy = e.altKey && !edge;
        const area = lane.getBoundingClientRect();
        const anchor =
          edge === 'right' ? source.start + (isClip ? clipWidth(source, s) : source.length) : source.start;
        const old = button.style.cssText;
        let target;
        const cancel = () => (button.style.cssText = old);
        drag(
          e,
          button,
          (m) => {
            const grid = m.shiftKey ? 1 : snap();
            const delta = scoreClock(s).shift(anchor, ((m.clientX - e.clientX) * width) / area.width, grid);
            if (!edge) {
              target = { ...source, start: Math.max(0, source.start + delta) };
            } else if (isClip) {
              target = trimTicks(source, edge, delta, sourceLength(source), s);
            } else if (edge === 'left') {
              const at = clamp(source.start + delta, 0, endOf(source) - 1);
              target = { ...source, start: at, length: endOf(source) - at };
            } else target = { ...source, length: Math.max(1, source.length + delta) };
            const len = isClip ? clipWidth(target, s) : target.length;
            button.style.left = percentage(target.start, width);
            button.style.width = percentage(len, width);
            tell(
              `${copy ? 'Copy' : edge ? 'Resize' : 'Move'} · ${position(target.start, s)} – ${position(Math.round(target.start + len), s)}`,
            );
          },
          () => {
            cancel();
            if (score() !== s || JSON.stringify(source) === JSON.stringify(target)) return;
            attempt(() => {
              const result = isClip
                ? { clips: copy ? [...track.clips, target] : track.clips.with(index, target) }
                : regionPatch(track, regions, index, target, { copy });
              save(track, result);
            });
          },
          cancel,
        );
      };
      function open(button) {
        if (button.dataset.rgAudio !== undefined) pickClip(track, +button.dataset.rgAudio);
        else editRegion(track, regions, +button.dataset.rgMidi);
      }
      lane.ondblclick = (e) => {
        const button = e.target.closest('.rg-block');
        if (button) attempt(() => open(button));
      };
      lane.onkeydown = (e) => {
        const button = e.target.closest('.rg-block');
        if (!button || !edit() || e.metaKey || e.ctrlKey) return;
        const index = +(button.dataset.rgAudio ?? button.dataset.rgMidi);
        if (e.key === 'Enter' || e.key === ' ') {
          e.preventDefault();
          e.stopPropagation();
          if (part()?.id !== track.id) line.querySelector('[data-select]')?.click();
          attempt(() => open(button));
        } else if (e.key === 'ArrowRight' || e.key === 'ArrowLeft') {
          e.preventDefault();
          e.stopPropagation();
          const isClip = 'rgAudio' in button.dataset;
          const source = isClip ? track.clips[index] : regions[index];
          const delta = (e.key === 'ArrowRight' ? 1 : -1) * snap();
          const target = e.shiftKey
            ? isClip
              ? trimTicks(source, 'right', delta, sourceLength(source), s)
              : { ...source, length: Math.max(1, source.length + delta) }
            : { ...source, start: Math.max(0, source.start + delta) };
          attempt(() =>
            save(
              track,
              isClip
                ? { clips: track.clips.with(index, target) }
                : regionPatch(track, regions, index, target),
            ),
          );
        }
      };
    }
  }

  function show() {
    const track = part(),
      s = score(),
      clock = scoreClock(s);
    const regions = midiRegions(track, s),
      takes = track.takes || [];
    const panel = $('panel');
    panel.innerHTML = `<div class="page stack">
    <div class="pair"><h2>Arrangement regions</h2><div class="flex">
    ${track.instrument !== 'audio' ? '<button id="markRegion">+ Region</button>' : ''}
    <button id="openClips">Audio clips · ${track.clips.length}</button></div></div>
    <small>Drag a region to move it. Drag an edge to ${track.instrument === 'audio' ? 'trim the source' : 'stretch MIDI notes'} or hold Alt and drag to copy. Hold Shift for precise timing.</small>
    <div class="rg-list">${regions
      .map(
        (r, i) => `<div class="rg-row">
      <div class="rg-label"><strong class="crop">${esc(r.name)}</strong><small>${rangeText(r)} · ${track.notes.filter((n) => inside(r, n)).length} notes</small></div>
      <div class="flex"><button data-region-seek="${i}">Locate</button><button data-region-edit="${i}">Edit</button><button data-region-repeat="${i}">Repeat</button></div></div>`,
      )
      .join('')}</div>
    ${
      track.instrument === 'audio'
        ? ''
        : `<div class="pair rg-title"><h3>Recorded takes · ${takes.length}</h3>
      <div class="flex"><button id="recordSettings">Recording mode</button>
      <button id="keepPass" ${track.notes.length && roomForTake(track, track.notes.length) ? '' : 'disabled'}>Save current notes</button></div></div>
      ${track.notes.length && !roomForTake(track, track.notes.length) ? '<small class="danger">Remove an alternate to make room for a complete take.</small>' : ''}
      <small>Layer adds a performance. Use take replaces its time range. Both changes can be undone.</small>
      <div class="rg-list">${takes
        .map(
          (
            take,
            i,
          ) => `<div class="rg-row"><div class="rg-label"><strong class="crop">${esc(take.name)}</strong>
        <small>${rangeText(take)} · ${take.notes.length} notes</small></div><div class="flex">
        <button data-take-edit="${i}">Edit</button><button data-layer="${i}">Layer</button><button data-use="${i}">Use take</button>
      </div></div>`,
        )
        .reverse()
        .join('')}</div>`
    }
    </div>`;
    $('openClips').onclick = () => view?.('Clips');
    if (track.instrument === 'audio') return;
    $('markRegion').onclick = () => {
      const bar = clamp(clock.barAt(cursor()), 1, s.bars);
      dialog(
        'Mark MIDI region',
        titleField('Section') +
          `<div class="two">${field('from', 'First bar', bar, 1, s.bars)}${field('count', 'Bars', 1, 1, 512)}</div>
      <small>New boundaries split overlapping regions. Existing notes stay in place.</small>`,
        (v) =>
          attempt(() => {
            const start = clock.barStart(+v.from);
            const region = { name: v.name.trim(), start, length: clock.barStart(+v.from + +v.count) - start };
            save(track, { regions: markRegion(regions, region) });
          }),
      );
    };
    $('recordSettings').onclick = () => attempt(recordingOptions);
    $('keepPass').onclick = () => {
      dialog(
        'Save current notes',
        titleField('Performance ' + (takes.length + 1)) +
          '<small>Capture the entire MIDI part as a take.</small>',
        (v) =>
          attempt(() => {
            patch({
              takes: [...takes, { name: v.name.trim(), start: 0, length: total(s), notes: track.notes }],
            });
          }),
      );
    };
    for (const el of panel.querySelectorAll('[data-region-seek]'))
      el.onclick = () => seek?.(regions[+el.dataset.regionSeek].start);
    for (const el of panel.querySelectorAll('[data-region-edit]'))
      el.onclick = () => attempt(() => editRegion(track, regions, +el.dataset.regionEdit));
    for (const el of panel.querySelectorAll('[data-region-repeat]'))
      el.onclick = () => attempt(() => repeat(track, regions, +el.dataset.regionRepeat));
    for (const el of panel.querySelectorAll('[data-layer],[data-use]'))
      el.onclick = () =>
        attempt(() => {
          const take = takes[+(el.dataset.layer ?? el.dataset.use)];
          save(track, { notes: applyTake(track.notes, take, 'layer' in el.dataset) });
        });
    for (const el of panel.querySelectorAll('[data-take-edit]'))
      el.onclick = () => {
        const i = +el.dataset.takeEdit,
          take = takes[i];
        dialog(
          'Recorded take',
          titleField(take.name) +
            `<small>${rangeText(take)} · ${take.notes.length} notes. Removing an alternate keeps the current part.</small>
      <button id="removePass" type="button" class="danger">Remove take</button>`,
          (v) => patch({ takes: takes.with(i, { ...take, name: v.name.trim() }) }),
        );
        if ($('removePass')) $('removePass').onclick = () => patch({ takes: takes.toSpliced(i, 1) });
      };
  }

  function clips() {
    const track = part();
    if (!track.clips.length) return;
    clipIndex = clamp(clipIndex, 0, track.clips.length - 1);
    for (const el of $('panel').querySelectorAll('[data-clip]')) {
      el.insertAdjacentHTML('beforebegin', `<button data-wave="${el.dataset.clip}">Waveform</button>`);
      el.previousElementSibling.onclick = () => pickClip(track, +el.dataset.clip);
    }
    const parent = $('addClip').closest('.pair');
    parent.insertAdjacentHTML('afterend', '<div id="waveEditor" class="stack rg-scope"></div>');
    waveform();
  }

  async function waveform() {
    const host = $('waveEditor');
    if (!host) return;
    const track = part(),
      s = score(),
      index = clipIndex,
      clip = track.clips[index],
      ticket = ++waveTicket;
    for (const el of $('panel').querySelectorAll('[data-wave]'))
      el.setAttribute('aria-pressed', +el.dataset.wave === index);
    host.innerHTML = `<div class="pair"><strong class="crop">${esc(titleOf(clip))}</strong>
      <div class="flex"><button id="clipLocate">Locate</button><button id="clipSplit">Split at playhead</button><button id="clipRepeat">Repeat</button></div></div>
      <span class="subtle" id="waveStatus">Reading waveform…</span>`;
    $('clipLocate').onclick = () => attempt(() => seek?.(clip.start));
    $('clipSplit').onclick = () =>
      attempt(() => {
        const clips = splitClip(track.clips, index, cursor(), s);
        save(track, { clips });
      });
    $('clipRepeat').onclick = () =>
      dialog(
        'Repeat audio clip',
        field('count', 'Additional copies', 1, 1, Math.max(1, 64 - track.clips.length)) +
          '<small>Copies play back-to-back. Existing audio at the destination plays alongside them.</small>',
        (v) => attempt(() => save(track, { clips: copyClip(track.clips, index, s, +v.count) })),
      );
    const current = () => ticket === waveTicket && score() === s && host === $('waveEditor');
    try {
      const buffer = await audioFor(clip.take_id);
      if (!current()) return;
      const asset = catalog().assets.find((a) => a.take_id === clip.take_id);
      const duration = Math.max(
        clip.offset_ms + clip.duration_ms,
        asset ? Math.round(asset.duration * 1000) : Math.floor(buffer.duration * 1000),
      );
      const peaks = envelope(buffer, 1200),
        amplitude = 45 / (Math.max(...peaks) || 1);
      let path = '';
      peaks.forEach((n, i) => {
        const y = Math.max(0.5, Math.round(n * amplitude));
        path += `M${i} ${50 - y}V${50 + y}`;
      });
      $('waveStatus').outerHTML = `<div class="rg-wave" id="clipWave">
      <svg viewBox="0 0 1200 100" preserveAspectRatio="none" aria-hidden="true"><path stroke="currentColor" d="${path}"/></svg>
      <button type="button" id="sourceRange" aria-label="Source selection. Left or right slips the audio. Shift trims the end, Alt trims the start.">${handles}<span class="playhead" id="clipHead"></span></button></div>
      <div class="pair"><small id="waveRange" class="rg-readout"></small><button id="clipReset">Use full source</button></div>
      <small>Click to seek. Drag either edge to trim or the middle to slip the source. Source length ${secondsLabel(duration)}.</small>`;
      const box = $('sourceRange'),
        trackWidth = $('clipWave'),
        readout = $('waveRange');
      const display = (c) => {
        box.style.left = percentage(c.offset_ms, duration);
        box.style.width = percentage(c.duration_ms, duration);
        $('clipHead').style.left =
          `calc((var(--cursor-ms,0) - ${scoreClock(s).seconds(c.start) * 1000}) * ${100 / c.duration_ms}%)`;
        readout.textContent = `${secondsLabel(c.offset_ms)} – ${secondsLabel(c.offset_ms + c.duration_ms)} · ${secondsLabel(c.duration_ms)}`;
      };
      const saveTrim = (c) => {
        if (current() && (clip.offset_ms !== c.offset_ms || clip.duration_ms !== c.duration_ms))
          attempt(() => save(track, { clips: track.clips.with(index, c) }));
      };
      $('clipReset').onclick = () => saveTrim({ ...clip, offset_ms: 0, duration_ms: duration });
      box.onpointerdown = (e) => {
        if (!edit()) return;
        const edge = e.target.dataset.edge;
        const width = trackWidth.getBoundingClientRect().width;
        let next;
        box.onclick = (event) => {
          if (next || edge || !event.detail || !current() || !edit()) return;
          const bounds = box.getBoundingClientRect();
          const at = clamp((event.clientX - bounds.left) / bounds.width, 0, 1);
          seek?.(Math.min(total(s) - 1, Math.round(scoreClock(s).after(clip.start, clip.duration_ms * at))));
        };
        drag(
          e,
          box,
          (m) => {
            next = trimClip(clip, edge, Math.round(((m.clientX - e.clientX) * duration) / width), duration);
            display(next);
          },
          () => {
            display(clip);
            saveTrim(next);
          },
          () => display(clip),
        );
      };
      box.onkeydown = (e) => {
        if (e.key !== 'ArrowLeft' && e.key !== 'ArrowRight') return;
        e.preventDefault();
        saveTrim(
          trimClip(
            clip,
            e.altKey ? 'left' : e.shiftKey ? 'right' : null,
            (e.key === 'ArrowLeft' ? -1 : 1) * (e.ctrlKey ? 1 : 10),
            duration,
          ),
        );
      };
      display(clip);
    } catch (e) {
      if (current()) {
        $('waveStatus')?.remove();
        host.insertAdjacentHTML(
          'beforeend',
          '<small class="danger">Waveform unavailable. Use Edit for precise source trims.</small>',
        );
      }
    }
  }

  function automation() {
    const s = score(),
      track = part(),
      limit = total(s);
    if (track.instrument === 'audio') laneName = 'automation';
    const key = laneName,
      lane = lanes[key],
      volume = key === 'automation',
      points = track[key] || [];
    const metric = lane.field,
      range = lane.max - lane.min;
    const x = (tick) => percentage(tick, limit),
      y = (value) => percentage(lane.max - value, range);
    const valueText = (value) => value + lane.unit;
    const label = (p) => `${position(p.tick)} · ${valueText(p[metric])}`;
    const point = (tick, value) => ({ tick, [metric]: value });
    const atCursor = () => point(cursor(), laneValue(key, points, cursor()));
    const panel = $('panel');
    function path(axis, items) {
      const field = axis.field;
      const values = [
        { tick: 0, [field]: items[0]?.[field] ?? axis.neutral },
        ...items,
        { tick: limit, [field]: items.at(-1)?.[field] ?? axis.neutral },
      ];
      return values
        .map((p) => (1000 * p.tick) / limit + ',' + (144 * (axis.max - p[field])) / (axis.max - axis.min))
        .join(' ');
    }
    const tabs =
      track.instrument === 'audio'
        ? ''
        : `<div class="rg-lanes" role="group" aria-label="Automation lane">
      ${Object.entries(lanes)
        .map(([name, axis]) => {
          const items = track[name] || [];
          return `<button data-lane="${name}" style="--tone:${axis.color}" aria-pressed="${name === key}" title="${axis.hint}">
          <svg viewBox="0 -10 1000 164" preserveAspectRatio="none" aria-hidden="true"><polyline stroke="currentColor" stroke-width="1.5" fill="none" vector-effect="non-scaling-stroke" points="${path(axis, items)}"/></svg>
          ${axis.name}<small>${items.length}</small></button>`;
        })
        .join('')}</div>`;
    panel.innerHTML = `<div class="page rg-controls" style="--accent:${lane.color}">${tabs}
      <div class="pair"><h2>${lane.name} automation</h2><output class="rg-readout" id="autoReadout">${label(atCursor())}</output>
      <div class="flex rg-command">
      ${
        volume
          ? '<button id="newFade">Draw fade</button>'
          : `<button id="newGesture">${Object.values(lane.shapes)[0]}…</button>
        <button id="drawLane" aria-pressed="${drawing}" title="Draw a freehand curve on the grid">Draw</button>
        <button id="neutralPoint" title="Set ${valueText(lane.neutral)} at the playhead">Neutral</button>`
      }
      <button id="newPoint">+ Point</button><button id="resetLane" ${points.length ? '' : 'disabled'}>Reset lane</button></div></div>
      <div class="rg-auto" role="group" aria-label="${lane.name} points" id="${volume ? 'volumeCurve' : 'performanceCurve'}" ${drawing && !volume ? 'data-drawing' : ''}>
       ${barLines(score())}
       ${lane.ticks.map((value) => `<span data-db="${value}" ${value === lane.neutral ? 'data-neutral' : ''} style="top:${y(value)}"></span>`).join('')}
       <svg viewBox="0 0 1000 144" preserveAspectRatio="none" aria-hidden="true">
         <polygon id="autoFill" fill="currentColor" fill-opacity=".13"/>
         <polyline id="autoLine" stroke="currentColor" stroke-width="2" fill="none" vector-effect="non-scaling-stroke"/>
       </svg>
       ${points.map((p, i) => `<button type="button" class="rg-dot ${Math.min(p.tick - (points[i - 1]?.tick ?? -limit), (points[i + 1]?.tick ?? limit * 2) - p.tick) < limit / 64 ? 'dense' : ''}" data-node="${i}" aria-label="Edit ${label(p)}" title="${label(p)}" style="left:${x(p.tick)};top:${y(p[metric])}"></button>`).join('')}
       <div class="playhead"></div>
      </div>
      <small id="autoHint"></small>
      <div class="rg-points">${points.map((p, i) => `<button data-point="${i}">${label(p)}</button>`).join('')}</div></div>`;
    const graph = $(volume ? 'volumeCurve' : 'performanceCurve'),
      line = $('autoLine'),
      fill = $('autoFill'),
      readout = $('autoReadout');
    function plot(items) {
      const curve = path(lane, items);
      const base = (144 * (lane.max - lane.neutral)) / range;
      line.setAttribute('points', curve);
      fill.setAttribute('points', `0,${base} ${curve} 1000,${base}`);
    }
    function hint() {
      $('autoHint').textContent =
        lane.hint +
        ' ' +
        (drawing && !volume
          ? 'Draw across the lane to replace points in that range.'
          : 'Click to add, drag to move or right-click to remove a point.') +
        ' Shift bypasses the grid.';
    }
    hint();
    for (const el of panel.querySelectorAll('[data-lane]')) {
      el.onclick = () => {
        if (!edit()) return;
        laneName = el.dataset.lane;
        drawing = false;
        automation();
        panel.querySelector('[data-lane="' + laneName + '"]').focus({ preventScroll: true });
      };
    }
    const commit = (next) => {
      if (part()?.id !== track.id || score() !== s || laneName !== key || !edit()) return;
      const focused = graph.querySelector('[data-node]:focus')?.dataset.node;
      patch({ [key]: next }, () => {
        if (focused === undefined) return;
        // The score refresh rebuilds the graph after the revision is accepted.
        queueMicrotask(() => {
          if (laneName !== key || part()?.id !== track.id) return;
          const index = Math.min(+focused, next.length - 1);
          const target = panel.querySelector('[data-node="' + index + '"]') || $('newPoint');
          target?.focus({ preventScroll: true });
        });
      });
    };
    const remove = (index) => commit(points.toSpliced(index, 1));
    function store(index, p) {
      if (index !== null && points[index].tick === p.tick && points[index][metric] === p[metric]) {
        $('dialog').close();
        return;
      }
      commit(placePoint(points, index, p, key, limit));
    }
    function insert(p) {
      const index = points.findIndex((node) => node.tick === p.tick);
      attempt(() => store(index === -1 ? null : index, p));
    }
    function pointDialog(index) {
      const p = points[index] || (volume ? point(cursor(), 0) : atCursor());
      dialog(
        lane.name + ' point',
        field('tick', 'Tick', p.tick, 0, limit) +
          field(
            metric,
            volume ? 'Gain offset · dB' : key === 'pitch_bend' ? 'Pitch · cents' : lane.name + ' · 0–127',
            p[metric],
            lane.min,
            lane.max,
          ) +
          (index !== null ? '<button type="button" id="deletePoint">Remove point</button>' : ''),
        (v) => attempt(() => store(index, point(+v.tick, +v[metric]))),
      );
      if ($('deletePoint')) $('deletePoint').onclick = () => remove(index);
    }
    $('resetLane').onclick = () =>
      dialog(
        'Reset ' + lane.name.toLowerCase() + '?',
        `<p>Remove all ${points.length} points from this lane and return to ${valueText(lane.neutral)}? Other lanes stay unchanged.</p>`,
        () => commit([]),
      );
    if (!volume) {
      $('neutralPoint').onclick = () => insert(point(cursor(), lane.neutral));
      $('drawLane').onclick = () => {
        drawing = !drawing;
        $('drawLane').setAttribute('aria-pressed', String(drawing));
        graph.toggleAttribute('data-drawing', drawing);
        hint();
      };
      $('newGesture').onclick = () => {
        const length = key === 'pitch_bend' ? 240 : scoreClock(s).at(cursor()).barTicks;
        const start = cursor() >= limit - 2 ? 0 : cursor();
        dialog(
          lane.name + ' gesture',
          `<label>Gesture<select name="shape">${Object.entries(lane.shapes)
            .map(([id, title]) => `<option value="${id}">${title}</option>`)
            .join('')}</select></label>
           <div class="two">${field('start', 'Start · ticks', start, 0, limit - 1)}
           ${field('end', 'End · ticks', Math.min(start + length, limit), 1, limit)}</div>
           ${field('amount', lane.amountLabel, lane.amount, lane.min, lane.max)}
           <small>${lane.hint} Replaces points in this interval and anchors the previous curve just outside it.</small>`,
          (v) =>
            attempt(() =>
              commit(
                drawGesture(
                  key,
                  points,
                  { shape: v.shape, start: +v.start, end: +v.end, amount: +v.amount },
                  limit,
                ),
              ),
            ),
        );
      };
    }
    if (volume)
      $('newFade').onclick = () => {
        const start = cursor() >= limit ? 0 : cursor();
        dialog(
          'Draw a volume fade',
          `
        <label>Curve<select name="shape"><option value="smooth">Smooth S-curve</option>
        <option value="linear">Linear in dB</option><option value="in">Ease in</option><option value="out">Ease out</option></select></label>
        <div class="two">${field('start', 'Start · ticks', start, 0, limit - 1)}
        ${field('end', 'End · ticks', Math.min(start + scoreClock(s).at(cursor()).barTicks, limit), 1, limit)}
        ${field('from', 'Start gain · dB', -24, -60, 12)}${field('to', 'End gain · dB', 0, -60, 12)}</div>
        <small>Replaces points in this interval. The curve is saved as editable volume points.</small>`,
          (v) =>
            attempt(() =>
              patch({
                automation: drawFade(
                  points,
                  { tick: +v.start, db: +v.from },
                  { tick: +v.end, db: +v.to },
                  v.shape,
                ),
              }),
            ),
        );
      };
    $('newPoint').onclick = () => pointDialog(null);
    for (const el of panel.querySelectorAll('[data-point]'))
      el.onclick = () => pointDialog(+el.dataset.point);
    function locate(e) {
      const rect = graph.getBoundingClientRect(),
        grid = e.shiftKey ? 1 : snap();
      const tick = clamp(scoreClock(s).snap(((e.clientX - rect.left) * limit) / rect.width, grid), 0, limit);
      const value = clamp(
        Math.round(lane.max - ((e.clientY - rect.top) * range) / rect.height),
        lane.min,
        lane.max,
      );
      return point(tick, value);
    }
    graph.onpointermove = (e) => {
      if (!e.buttons) readout.textContent = label(locate(e));
    };
    graph.onfocusin = (e) => {
      const node = e.target.closest('[data-node]');
      if (node) readout.textContent = label(points[+node.dataset.node]);
    };
    graph.onpointerdown = (e) => {
      if (e.button !== 0 || !e.isPrimary || !edit()) return;
      if (!volume && drawing) {
        const first = locate(e);
        const samples = new Map([[first.tick, first]]);
        let stroke;
        function paintStroke(m) {
          const p = locate(m);
          samples.set(p.tick, p);
          readout.textContent = label(p);
          try {
            stroke = drawStroke(key, points, [...samples.values()], limit);
            plot(stroke);
          } catch (error) {
            if (!(error instanceof RangeError)) throw error;
            stroke = null;
            readout.textContent = error.message;
          }
        }
        const cancel = () => {
          plot(points);
          readout.textContent = label(atCursor());
        };
        drag(
          e,
          graph,
          paintStroke,
          () => {
            plot(points);
            if (stroke) commit(stroke);
            else tell(readout.textContent, true);
          },
          cancel,
          () => insert(first),
        );
        return;
      }
      const dot = e.target.closest('[data-node]');
      if (!dot) {
        insert(locate(e));
        return;
      }
      const index = +dot.dataset.node,
        p = points[index];
      const start = points[index - 1]?.tick ?? -1,
        end = points[index + 1]?.tick ?? limit + 1;
      let target;
      function paint(node) {
        dot.style.left = x(node.tick);
        dot.style.top = y(node[metric]);
        readout.textContent = label(node);
        plot(points.with(index, node));
      }
      drag(
        e,
        dot,
        (m) => {
          target = locate(m);
          target.tick = clamp(target.tick, start + 1, end - 1);
          paint(target);
        },
        () => {
          paint(p);
          attempt(() => store(index, target));
        },
        () => paint(p),
      );
    };
    graph.oncontextmenu = (e) => {
      const dot = e.target.closest('[data-node]');
      if (!dot) return;
      e.preventDefault();
      attempt(() => remove(+dot.dataset.node));
    };
    graph.ondblclick = (e) => {
      const dot = e.target.closest('[data-node]');
      if (dot) attempt(() => pointDialog(+dot.dataset.node));
    };
    graph.onkeydown = (e) => {
      const dot = e.target.closest('[data-node]');
      if (!dot || !edit()) return;
      const i = +dot.dataset.node,
        p = points[i];
      if (!['Delete', 'Enter', 'ArrowUp', 'ArrowDown', 'ArrowRight', 'ArrowLeft'].includes(e.key)) return;
      e.preventDefault();
      e.stopPropagation();
      if (e.key === 'Delete') {
        remove(i);
        return;
      }
      if (e.key === 'Enter') {
        pointDialog(i);
        return;
      }
      const value = clamp(
        p[metric] + (e.key === 'ArrowUp' ? 1 : e.key === 'ArrowDown' ? -1 : 0),
        lane.min,
        lane.max,
      );
      const step = e.shiftKey ? 1 : snap();
      const tick = clamp(
        p.tick + (e.key === 'ArrowRight' ? step : e.key === 'ArrowLeft' ? -step : 0),
        (points[i - 1]?.tick ?? -1) + 1,
        (points[i + 1]?.tick ?? limit + 1) - 1,
      );
      attempt(() => store(i, point(tick, value)));
    };
    plot(points);
    $('help').textContent =
      lane.name + ' follows straight lines. The first and last values hold to the ends of the track.';
  }
  function draw(name) {
    waveTicket++;
    if (lastProject !== score()?.project_id) {
      reset();
      lastProject = score()?.project_id;
    }
    if (lastTrack !== part()?.id) {
      laneName = 'automation';
      drawing = false;
      clipIndex = 0;
      lastTrack = part()?.id;
    }
    lastView = name;
    if (!score()) return;
    drawLanes();
    recordMode();
    if (!part()) return;
    if (name === 'Clips') clips();
    else if (name === 'Automation') automation();
  }
  return { draw, show, recording, captured: capture, reset };
}
