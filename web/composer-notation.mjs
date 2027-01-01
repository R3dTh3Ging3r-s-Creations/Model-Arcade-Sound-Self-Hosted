// Read-only engraving. Every head links to the unrounded performance in the piano roll.
const semitones = [0, 2, 4, 5, 7, 9, 11];
const order = { sharp: [3, 0, 4, 1, 5, 2, 6], flat: [6, 2, 5, 1, 4, 0, 3] };
const fifths = [0, -5, 2, -3, 4, -1, 6, 1, -4, 3, -2, 5];
const esc = (s) =>
  String(s)
    .replaceAll('&', '&amp;')
    .replaceAll('<', '&lt;')
    .replaceAll('>', '&gt;')
    .replaceAll('"', '&quot;');
const line = (x, y, a, b, w = 1) =>
  `<path stroke-width="${w}" d="M${x} ${y} L${a} ${b}" fill="none" stroke="currentColor"/>`;
const label = (x, y, text, size = 12, attrs = '') =>
  `<text x="${x}" y="${y}" font-size="${size}" ${attrs}>${esc(text)}</text>`;
export const keyAt = (score, bar) => score.keys?.findLast((k) => k.bar <= bar) || { tonic: 0, mode: 'major' };
const signature = (key) => fifths[(key.tonic + (key.mode === 'minor' ? 3 : 0)) % 12];
const accidental = (n) => (n === 1 ? '♯' : n === -1 ? '♭' : '♮');
export function spell(pitch, key) {
  const count = signature(key),
    alterations = Array(7).fill(0);
  for (const note of (count < 0 ? order.flat : order.sharp).slice(0, Math.abs(count)))
    alterations[note] = Math.sign(count);
  // Prefer scale spellings, such as E♯ in F♯ major.
  for (const delta of [null, 0, count < 0 ? -1 : 1, count < 0 ? 1 : -1]) {
    for (let i = 0; i < 7; i++) {
      const a = delta ?? alterations[i],
        val = semitones[i] + a;
      if ((val + 12) % 12 !== pitch % 12) continue;
      const oct = Math.floor(pitch / 12) - 1 - Math.floor(val / 12);
      return {
        step: i + 7 * oct,
        alter: a,
        base: alterations[i],
        name: 'CDEFGAB'[i] + (a ? accidental(a) : ''),
        oct,
      };
    }
  }
}
export const keyName = (key) => spell(key.tonic + 60, key).name + ' ' + key.mode;
function clefShape(clef, x, y) {
  const contents = {
    bass: `<path d="M3 11C2 -4 25 -5 25 9Q25 23 3 33Q21 21 19 8C18 -2 7 -1 6 7A4 4 0 1 1 3 11"/><circle cx="30" cy="5" r="1.9"/><circle cx="30" cy="15" r="1.9"/>`,
    drum: `<path d="M8 10h5v20H8zm9 0h5v20h-5z"/>`,
    treble: `<path d="M16 38C3 34 9 18 21 20C38 23 32 47 15 43C3 42 -2 29 5 18C10 10 25 0 20 -11C17 -10 12 -4 13 3L23 50Q25 64 11 62A6 6 0 1 1 17 57Q25 60 21 49L11 5Q8 -10 20 -19Q31 -3 15 14C8 22 -1 34 12 40C26 47 33 31 24 26C15 21 8 32 16 38"/>`,
  };
  return `<g transform="translate(${x} ${y})">${contents[clef]}</g>`;
}
function keyMarks(clef, count, x, y) {
  if (clef === 'drum') return '';
  const marks = (count > 0 ? [0, 3, -1, 2, 5, 1, 4] : [4, 1, 5, 2, 6, 3, 7]).slice(0, Math.abs(count));
  return marks
    .map((v, i) =>
      label(x + i * 10, y + v * 5 + 6 + (clef === 'bass' ? 10 : 0), accidental(Math.sign(count)), 21),
    )
    .join('');
}
const noteStyles = [1920, 1440, 960, 720, 480, 360, 240, 180, 120, 90, 60];
export function glyph(ticks) {
  const duration = noteStyles.reduce((a, b) => (Math.abs(a - ticks) < Math.abs(b - ticks) ? a : b));
  const dotted = [1440, 720, 360, 180, 90].includes(duration);
  const base = dotted ? duration / 1.5 : duration;
  return { base, dotted, flags: Math.max(0, Math.round(Math.log2(480 / base))) };
}
function rest(x, y, span, full = false) {
  const { base, dotted, flags } = glyph(span);
  let shape;
  if (full || base >= 960)
    shape = `<rect x="-5" y="${full || base > 960 ? -10 : -4}" width="11" height="4"/>`;
  else if (base === 480) shape = '<path d="M-4 -15L5 -5L1 1L6 8Q-6 3 0 14Q-10 4 2 5L-4 -2L1 -7Z"/>';
  else {
    shape = line(4, -7, -2, 7 + 6 * (flags - 1), 1.6);
    for (let i = 0; i < flags; i++)
      shape += `<path transform="translate(${-i * 2} ${i * 6})" d="M4 -7Q-1 -2 -3 -9A2.7 2.7 0 1 0 -5 -4Q0 -1 4 -7"/>`;
  }
  return `<g opacity=".66" transform="translate(${x} ${y + 20})">${shape}${!full && dotted ? '<circle cx="10" cy="-5" r="1.8"/>' : ''}</g>`;
}
function drumStep(pitch) {
  if (pitch === 35 || pitch === 36) return 1;
  if (pitch === 38 || pitch === 40) return 5;
  if ([42, 44, 46].includes(pitch)) return pitch === 44 ? -1 : 9;
  if ([41, 43, 45, 47, 48, 50].includes(pitch)) return [41, 43, 45, 47, 48, 50].indexOf(pitch) + 2;
  return pitch >= 49 ? 10 : 4;
}
function point(clef, n, key) {
  const { step, name, oct, alter, base } = spell(n.pitch, key);
  const height = clef === 'drum' ? drumStep(n.pitch) : step - (clef === 'bass' ? 18 : 30);
  return {
    ...n,
    height,
    y: 40 - 5 * height,
    chromatic: clef !== 'drum',
    alter,
    base,
    note: clef === 'drum' ? 'Drum ' + n.pitch : name + oct,
  };
}
function stavesFor(track, choice, drum) {
  if (drum) return ['drum'];
  if (choice === 'grand') return ['treble', 'bass'];
  if (choice !== 'auto') return [choice];
  const list = track.notes.map((n) => n.pitch).sort((a, b) => a - b);
  if (
    list.length &&
    list[0] < 57 &&
    list.at(-1) >= 65 &&
    /(piano|keys|organ|harpsi|salamander)/.test(track.instrument)
  )
    return ['treble', 'bass'];
  return [(list[Math.floor(list.length / 2)] ?? 60) < 60 ? 'bass' : 'treble'];
}

function drawHead(n, x, y, style, alter) {
  let html = '';
  for (let l = -2; l >= n.height; l -= 2) html += line(x - 10, y + 40 - l * 5, x + 10, y + 40 - l * 5, 1.3);
  for (let l = 10; l <= n.height; l += 2) html += line(x - 10, y + 40 - l * 5, x + 10, y + 40 - l * 5, 1.3);
  y += n.y;
  if (alter) html += label(x - 17, y + 6, alter, 21);
  const info = `${n.note} · tick ${n.performed.start} · ${n.performed.length} ticks · velocity ${n.velocity}${n.articulation ? ' · ' + n.articulation : ''}`;
  const shape =
    !n.chromatic && [42, 44, 46, 49, 51, 52, 53, 55, 57, 59].includes(n.pitch)
      ? line(-4, -4, 4, 4, 2.4) + line(-4, 4, 4, -4, 2.4)
      : `<ellipse rx="${style.base === 1920 ? 7 : 6}" ry="4.4" transform="rotate(-19)"/>${style.base >= 960 ? '<ellipse rx="2.8" ry="3.7" transform="rotate(-19)" fill="var(--paper)"/>' : ''}`;
  const dot = style.dotted ? `<circle cx="11" cy="${n.height % 2 ? 0 : -5}" r="1.65"/>` : '';
  const tie = (dir) => `<path d="M${dir * 2} 8q${dir * 9} 6 ${dir * 19} 0q${-dir * 10} 9 ${-dir * 19} 0"/>`;
  return (
    html +
    `<g class="engraved" role="button" tabindex="0" data-head="${n.index}" aria-label="Edit ${esc(info)}" transform="translate(${x} ${y})">
 <title>${esc(info)}</title><ellipse rx="9" ry="6" fill="transparent"/>${shape}${dot}${n.incoming ? tie(-1) : ''}${n.outgoing ? tie(1) : ''}</g>`
  );
}
function groupStem(g, tip, up, beamed) {
  if (g.style.base === 1920) return '';
  const x = g.x + (up ? 5.3 : -5.3);
  let shape = line(x, up ? g.bottom : g.top, x, tip, 1.55);
  if (!beamed)
    for (let i = 0; i < g.style.flags; i++)
      shape += `<path transform="translate(${x} ${tip + (up ? 1 : -1) * 6 * i}) scale(1 ${up ? 1 : -1})" d="M0 0C0 5 14 7 8 22Q9 13 0 9Z"/>`;
  return shape;
}
function stems(groups) {
  let shape = '';
  for (let i = 0; i < groups.length; ) {
    const first = groups[i],
      chunk = [first];
    let next = i + 1;
    while (
      first.style.flags &&
      groups[next]?.style.flags &&
      groups[next].beat === first.beat &&
      groups[next].start - groups[next - 1].end < 120
    )
      chunk.push(groups[next++]);
    const up =
      Math.min(...chunk.map((g) => g.top)) + Math.max(...chunk.map((g) => g.bottom)) >= 2 * first.middle;
    const tip = up
      ? Math.min(first.middle, Math.min(...chunk.map((g) => g.top)) - 31)
      : Math.max(first.middle, Math.max(...chunk.map((g) => g.bottom)) + 31);
    for (const [j, g] of chunk.entries()) {
      g.up = up;
      shape += groupStem(g, tip, up, chunk.length > 1);
      if (chunk.length === 1) continue;
      const x = g.x + (up ? 5.3 : -5.3);
      for (let f = 0; f < g.style.flags; f++) {
        const prev = chunk[j - 1]?.style.flags > f,
          after = chunk[j + 1]?.style.flags > f;
        const y = tip + (up ? 1 : -1) * (2 + 6 * f);
        if (after) shape += line(x, y, x + chunk[j + 1].x - g.x, y, 4);
        else if (!prev) shape += line(x, y, x + (j ? -9 : 9), y, 4);
      }
    }
    i = next;
  }
  return shape;
}
function voice(bar, y, notes) {
  if (!notes.length) return rest((bar.left + bar.right) / 2, y, bar.end - bar.start, true);
  const clusters = new Map();
  for (const n of notes) {
    const t = Math.max(bar.start, n.start),
      col = bar.columnAt.get(t);
    const g = clusters.get(col.start) || {
      start: col.start,
      x: col.x,
      end: t,
      top: Infinity,
      bottom: -Infinity,
      middle: y + 20,
      notes: [],
      beat: Math.floor((col.start - bar.start) / bar.pulse),
    };
    g.top = Math.min(g.top, y + n.y);
    g.bottom = Math.max(g.bottom, y + n.y);
    g.end = Math.max(g.end, Math.min(bar.end, n.start + n.length));
    g.notes.push(n);
    clusters.set(col.start, g);
  }
  const groups = [...clusters.values()].sort((a, b) => a.start - b.start);
  for (const [i, g] of groups.entries()) {
    const next = groups[i + 1]?.start ?? bar.end;
    const slot = next - g.start;
    // Close small gaps and overlaps at the next regular pulse.
    const gate = (g.end - g.start) / slot;
    if (noteStyles.includes(slot) && gate >= 0.76 && gate <= 1.4) g.end = next;
    g.style = glyph(g.end - g.start);
  }
  let prev = bar.start,
    edge = bar.left,
    result = stems(groups);
  const seen = new Map();
  const silence = (until, limit) => {
    if (until - prev >= 180 && limit - edge >= 22) result += rest((edge + limit) / 2, y, until - prev);
  };
  for (const g of groups) {
    silence(g.start, g.x);
    let last = -100;
    for (const n of g.notes.sort((a, b) => a.height - b.height)) {
      const accidentalNeeded = n.chromatic && n.alter !== (seen.get(n.height) ?? n.base);
      const shifted = n.height - last === 1;
      result += drawHead(
        n,
        g.x + (shifted ? (g.up ? 10 : -10) : 0),
        y,
        g.style,
        accidentalNeeded ? accidental(n.alter) : '',
      );
      last = shifted ? -100 : n.height;
      seen.set(n.height, n.alter);
    }
    const art = g.notes[0].articulation;
    if (art && ['accent', 'staccato', 'tenuto', 'marcato'].includes(art))
      result += label(
        g.x,
        g.up ? g.bottom + 17 : g.top - 9,
        { accent: '>', staccato: '•', tenuto: '–', marcato: '^' }[art],
        14,
        'text-anchor="middle"',
      );
    prev = Math.max(prev, g.end);
    edge = g.x;
  }
  silence(bar.end, bar.right);
  return result;
}
// Space neighboring attacks apart while keeping every staff and cursor aligned.
function columns(bar, minWidth) {
  const starts = bar.notes.map((n) => Math.max(n.start, bar.start)).sort((a, b) => a - b);
  let x = bar.left + 18,
    last = bar.start;
  const cols = [];
  bar.columnAt = new Map();
  for (const t of starts) {
    if (!cols.length || t - last >= 30) {
      x += Math.max(cols.length ? 27 : 0, ((t - last) * minWidth) / (bar.end - bar.start));
      cols.push({ start: t, x });
      last = t;
    }
    bar.columnAt.set(t, cols.at(-1));
  }
  bar.right = Math.max(
    bar.left + minWidth,
    x + Math.max(24, ((bar.end - last) * minWidth) / (bar.end - bar.start)),
  );
  const anchors = [{ start: bar.start, x: bar.left + 5 }, ...cols, { start: bar.end, x: bar.right - 5 }];
  bar.at = (t) => {
    let lo = 0,
      hi = anchors.length;
    while (lo < hi) {
      const m = (lo + hi) >> 1;
      if (anchors[m].start <= t) lo = m + 1;
      else hi = m;
    }
    const next = lo === anchors.length ? -1 : lo;
    if (next < 1) return next === 0 ? bar.left : bar.right;
    const a = anchors[next - 1],
      b = anchors[next];
    return a.x + ((t - a.start) * (b.x - a.x)) / (b.start - a.start);
  };
}

export function engrave(score, track, clock, first, count, clefChoice, drum) {
  const staves = stavesFor(track, clefChoice, drum);
  const measures = [];
  let edge = 16;
  // A few ticks of rubato around a beat should not create a 32nd tied
  // across a bar line. Keep the original event for the tooltip and editing.
  const align = (t) => (Math.abs(t - Math.round(t / 60) * 60) <= 14 ? Math.round(t / 60) * 60 : t);
  const indexed = track.notes.map((n, index) => {
    const start = align(n.start),
      end = align(n.start + n.length);
    return {
      ...n,
      performed: n,
      index,
      ...(end > start && start < clock.length ? { start, length: end - start } : {}),
    };
  });
  for (let i = 0; i < count && first + i <= score.bars; i++) {
    const number = first + i,
      start = clock.barStart(number),
      end = clock.barStart(number + 1),
      key = keyAt(score, number);
    const meter = clock.at(start),
      prev = clock.at(Math.max(0, start - 1));
    const keyCount = drum ? 0 : signature(key);
    const newKey = !drum && (i === 0 || signature(keyAt(score, number - 1)) !== keyCount);
    const newMeter = i === 0 || meter.beats !== prev.beats || meter.unit !== prev.unit;
    const bar = {
      number,
      start,
      end,
      key,
      keyCount,
      newKey,
      newMeter,
      meter,
      edge,
      pulse: meter.beatTicks * (meter.unit === 8 && meter.beats % 3 === 0 && meter.beats > 3 ? 3 : 1),
      left: edge + (i ? 0 : 40) + (newKey ? Math.abs(keyCount) * 10 + 8 : 0) + (newMeter ? 30 : 0),
      notes: indexed.filter((n) => n.start < end && n.start + n.length > start),
    };
    columns(bar, Math.max(163, Math.min(428, (end - start) * 0.095)));
    bar.points = staves.map((clef) =>
      bar.notes
        .filter((n) => staves.length === 1 || (clef === 'treble') === n.pitch >= 60)
        .map((n) =>
          point(clef, { ...n, incoming: n.start < start, outgoing: n.start + n.length > end }, key),
        ),
    );
    measures.push(bar);
    edge = bar.right;
  }
  let height = 41;
  const ys = staves.map((_, i) => {
    const pitches = measures.flatMap((b) => b.points[i].map((n) => n.y));
    const y = height + Math.max(24, 10 - Math.min(0, ...pitches));
    height = y + Math.max(69, Math.max(40, ...pitches) + 21);
    return y;
  });
  let lines = '',
    heads = '',
    captions = '';
  for (const [index, bar] of measures.entries()) {
    const { number, keyCount, meter } = bar;
    const section = score.sections?.find((s) => s.bar === number);
    const conductor = score.conductor?.find((c) => c.bar === number);
    const keyChange = score.keys?.find((k) => k.bar === number);
    const title = [
      number,
      section?.name,
      conductor || !index ? '♩ ' + Math.round(meter.bpm) : '',
      !drum && !section && (keyChange || !index) ? keyName(bar.key) : '',
    ]
      .filter(Boolean)
      .join(' · ');
    const max = Math.floor((bar.right - bar.edge - 14) / 7);
    captions += label(
      bar.edge + 6,
      20,
      title.length > max ? title.slice(0, max - 1) + '…' : title,
      12,
      'class="folio"',
    );
    for (const [s, clef] of staves.entries()) {
      let x = bar.edge + 5;
      const y = ys[s];
      for (let k = 0; k < 5; k++) lines += line(bar.edge, y + k * 10, bar.right, y + k * 10, 0.85);
      if (!index) {
        heads += clefShape(clef, x, y);
        x += 38;
      }
      if (bar.newKey) {
        heads += keyMarks(clef, keyCount, x, y);
        x += Math.abs(keyCount) * 10 + 5;
      }
      if (bar.newMeter) {
        for (const [m, text] of [meter.beats, meter.unit].entries())
          heads += label(
            x + 12,
            y + 17 + m * 20,
            text,
            22,
            'font-family="serif" font-weight="bold" text-anchor="middle"',
          );
      }
      heads += voice(bar, y, bar.points[s]);
    }
    lines += line(bar.edge, ys[0], bar.edge, ys.at(-1) + 40, 1.35);
  }
  lines += line(edge, ys[0], edge, ys.at(-1) + 40, 1.4);
  if (measures.at(-1).number === score.bars) lines += line(edge + 4, ys[0], edge + 4, ys.at(-1) + 40, 3.5);
  const width = Math.ceil(edge + 16);
  const svg = `<svg class="notation" viewBox="0 0 ${width} ${height}" style="min-width:${Math.round(width * 0.85)}px;max-width:${Math.round(width * 1.55)}px" role="group" aria-label="${esc(track.name)} • bars ${first} to ${measures.at(-1).number}" fill="currentColor">
 <g opacity=".63">${lines}</g>${captions}<rect id="activeMeasure" x="0" y="29" width="0" height="${height - 34}" rx="3"/>
 ${heads}<path id="inkCursor" d="M0 32V${height - 9}" pointer-events="none" stroke-width="1.7"/>
 </svg>`;
  return { svg, measures, width };
}
