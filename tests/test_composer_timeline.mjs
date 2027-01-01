import { test } from 'node:test';
import assert from 'node:assert/strict';
import {
  drawFade,
  drawGesture,
  drawStroke,
  laneValue,
  midiRegions,
  markRegion,
  regionPatch,
  captured,
  applyTake,
  trimClip,
  splitClip,
  copyClip,
  patchBars,
  placePoint,
  envelope,
} from '../web/composer-timeline.mjs';

const score = { beats: 4, unit: 4, bpm: 96, bars: 8 };
const note = (start, length = 120, pitch = 60) => ({ start, length, pitch, velocity: 79 });
const region = (start, length, name = 'Theme') => ({ start, length, name });
const track = { name: 'Keys', notes: [note(0), note(1920, 120, 57), note(2400), note(3840)] };
const clip = { take_id: 'library', start: 1920, duration_ms: 1250, offset_ms: 500, gain_db: -8 };

test('unsplit music gets a handle on bar boundaries in any meter', () => {
  assert.deepEqual(midiRegions(track, score), [region(0, 5760, 'Keys')]);
  assert.deepEqual(
    midiRegions({ name: 'A', notes: [note(2300, 500), note(1690)] }, { ...score, beats: 7, unit: 8 }),
    [region(1680, 1680, 'A')],
  );
  const sections = [region(1200, 1200), region(3100, 500)];
  assert.deepEqual(midiRegions({ ...track, regions: sections }, score), [
    region(0, 1200, 'Keys'),
    sections[0],
    region(2400, 700, 'Keys'),
    sections[1],
    region(3840, 1920, 'Keys'),
  ]);
  assert.deepEqual(midiRegions({ regions: sections, notes: [] }, score), sections);
});
test('marking and splitting keep both adjacent section boundaries', () => {
  const original = [region(0, 250, 'A'), region(300, 500, 'B')];
  assert.deepEqual(markRegion(original, region(100, 600)), [
    region(0, 100, 'A'),
    region(100, 600),
    region(700, 100, 'B'),
  ]);
  assert.deepEqual(markRegion(original, region(250, 50)), [original[0], region(250, 50), original[1]]);
  assert.throws(() => markRegion(original, region(10, 0)), /positive/);
  assert.deepEqual(original, [region(0, 250, 'A'), region(300, 500, 'B')]);
});
test('MIDI copy, resize and delete use onsets in [start, end)', () => {
  const regions = [region(1920, 1920)],
    original = structuredClone(track);
  const move = regionPatch(track, regions, 0, region(5760, 960));
  assert.deepEqual(move.regions, [region(5760, 960)]);
  assert.deepEqual(
    move.notes.toSorted((a, b) => a.start - b.start),
    [note(0), note(3840), note(5760, 60, 57), note(6000, 60)],
  );
  const loop = regionPatch(track, regions, 0, region(15360, 1920), { copy: true, count: 2 });
  assert.deepEqual(loop.notes.slice(-4), [
    note(15360, 120, 57),
    note(15840),
    note(17280, 120, 57),
    note(17760),
  ]);
  assert.equal(patchBars(loop, score), 10);
  assert.deepEqual(regionPatch(track, regions, 0, null), { regions: [], notes: [note(0), note(3840)] });
  assert.deepEqual(track, original);
  assert.throws(() => regionPatch(track, regions, 0, region(1920, 1920), { copy: true }), /open space/);
  assert.throws(() => regionPatch(track, regions, 0, region(0, 1920), { count: 9999 }), /copies/);
});
test('last attack stays inside a shrunken region', () => {
  const moved = regionPatch({ notes: [note(959, 1)] }, [region(0, 960)], 0, region(480, 4));
  assert.deepEqual(moved.notes, [note(483, 1)]);
});
test('overdub archives only the new pass and retains earlier attacks', () => {
  const result = captured(track, [note(1920), note(2020)], { mode: 'overdub', start: 1920, end: 3840 }, 2100);
  assert.deepEqual(result.notes, [...track.notes, note(1920), note(2020)]);
  assert.deepEqual(result.takes, [
    { name: 'Take 1', start: 1920, length: 220, notes: [note(1920), note(2020)] },
  ]);
  const next = captured(result, [note(0)], { mode: 'overdub', start: 0, end: 3840 }, 500);
  assert.deepEqual(next.takes[0], result.takes[0]);
  assert.equal(next.takes[1].name, 'Take 2');
});
test('punch keeps pre-roll, post-roll and untouched sustained tails', () => {
  const before = { notes: [note(0, 4000), note(2010, 70), note(3750, 50), note(3840)] };
  const range = { mode: 'punch', start: 1920, end: 3840 };
  const input = [note(0), note(1900, 120, 62), note(3790, 120, 67), note(3840)];
  const result = captured(before, input, range, 3880);
  assert.deepEqual(result.takes[0].notes, [note(1920, 100, 62), note(3790, 50, 67)]);
  assert.deepEqual(result.notes, [note(0, 1920), note(3840, 160), note(3840), ...result.takes[0].notes]);
  assert.deepEqual(applyTake(before.notes, result.takes[0]), result.notes);
  assert.deepEqual(applyTake(before.notes, result.takes[0], true), [
    ...before.notes,
    ...result.takes[0].notes,
  ]);
  assert.equal(captured(before, [note(0), note(3840)], range), null);
});
test('stopping a replacement early keeps the rest of the phrase', () => {
  const pass = captured(track, [note(1920)], { mode: 'replace', start: 1920, end: 15360 }, 2300);
  assert.equal(pass.takes[0].length, 380);
  assert.deepEqual(pass.notes, [note(0), note(2400), note(3840), note(1920)]);
});
test('waveform and arrangement trims use distinct clocks', () => {
  assert.deepEqual(trimClip(clip, 'left', 500, 3000), { ...clip, offset_ms: 1000, duration_ms: 750 });
  assert.deepEqual(trimClip(clip, 'left', 500, 3000, score), {
    ...clip,
    offset_ms: 1000,
    duration_ms: 750,
    start: 2304,
  });
  assert.deepEqual(trimClip(clip, 'left', -9999, 3000, score), {
    ...clip,
    offset_ms: 0,
    duration_ms: 1750,
    start: 1536,
  });
  assert.equal(trimClip({ ...clip, start: 0 }, 'left', -500, 3000, score).offset_ms, 500);
  assert.equal(trimClip(clip, 'right', 2000, 3000).duration_ms, 2500);
  assert.equal(trimClip(clip, 'right', -4000, 3000).duration_ms, 1);
  assert.deepEqual(trimClip(clip, 'slide', 2000, 3000), { ...clip, offset_ms: 1750 });
  assert.equal(trimClip(clip, 'slide', -2000, 3000).offset_ms, 0);
});
test('split uses one source and repeats avoid cumulative rounding', () => {
  assert.deepEqual(splitClip([clip], 0, 2400, score), [
    { ...clip, duration_ms: 625 },
    { ...clip, start: 2400, offset_ms: 1125, duration_ms: 625 },
  ]);
  assert.throws(() => splitClip([clip], 0, 1920, score), /inside/);
  const uneven = { ...clip, duration_ms: 501 };
  const repeated = copyClip([uneven], 0, score, 40);
  assert.equal(repeated.at(-1).start, 1920 + Math.round(40 * 501 * 0.768));
  assert.equal(patchBars({ clips: repeated }, score), 10);
  assert.throws(() => copyClip([clip], 0, score, 80), /64/);
});
test('waveform peaks include both channels, short files and silence', () => {
  const data = {
    numberOfChannels: 2,
    length: 4,
    getChannelData: (i) => (i ? [0, -1, 0, 0] : [0.5, 0, 0, 0.25]),
  };
  assert.deepEqual([...envelope(data, 2)], [1, 0.25]);
  assert.deepEqual([...envelope(data, 8)], [0.5, 0.5, 1, 1, 0, 0, 0.25, 0.25]);
});
test('automation sorts edited points and rejects duplicate ticks', () => {
  const lane = [
    { tick: 0, db: -18 },
    { tick: 480, db: 0 },
  ];
  assert.deepEqual(placePoint(lane, 0, { tick: 840, db: -9 }), [lane[1], { tick: 840, db: -9 }]);
  assert.throws(() => placePoint(lane, null, { tick: 480, db: -8 }), /already/);
  assert.throws(
    () =>
      placePoint(
        Array.from({ length: 256 }, (_, i) => ({ tick: i, db: 0 })),
        null,
        { tick: 480, db: -9 },
      ),
    /256/,
  );
});

test('fades preserve neighboring automation and round to valid MIDI ticks', () => {
  const points = [
    { tick: 0, db: 0 },
    { tick: 500, db: 1 },
    { tick: 1920, db: 4 },
  ];
  const start = { tick: 120, db: -24 },
    end = { tick: 1080, db: 0 };
  const smooth = drawFade(points, start, end, 'smooth');
  assert.equal(smooth[0], points[0]);
  assert.equal(smooth.at(-1), points[2]);
  assert.ok(
    smooth.every(
      (p, i) => Number.isInteger(p.tick) && Number.isInteger(p.db) && (!i || smooth[i - 1].tick < p.tick),
    ),
  );
  assert.deepEqual(smooth[13], { tick: 600, db: -12 });
  assert.deepEqual(drawFade(points, start, end, 'linear'), [points[0], start, end, points[2]]);
  assert.equal(drawFade([], start, { tick: 122, db: 0 }, 'in')[1].db, -18);
  assert.equal(drawFade([], start, { tick: 122, db: 0 }, 'out')[1].db, -6);
  assert.throws(() => drawFade([], start, start, 'linear'), /End the fade/);
});

test('empty performance lanes are neutral and non-empty lanes hold both endpoints', () => {
  assert.equal(laneValue('expression', [], 0), 127);
  for (const key of ['modulation', 'pitch_bend', 'automation']) assert.equal(laneValue(key, [], 480), 0);
  const lane = [
    { tick: 100, value: -100 },
    { tick: 200, value: 100 },
  ];
  assert.deepEqual(
    [0, 100, 125, 150, 200, 480].map((t) => laneValue('pitch_bend', lane, t)),
    [-100, -100, -50, 0, 100, 100],
  );
});
test('controller point edits obey MIDI ranges, uniqueness and per-lane ceilings', () => {
  const lane = Array.from({ length: 1024 }, (_, tick) => ({ tick, value: 0 }));
  const edit = (kind, tick, value, index = null) => placePoint(lane, index, { tick, value }, kind, 2000);
  assert.equal(edit('pitch_bend', 0, -200, 0)[0].value, -200);
  assert.equal(edit('pitch_bend', 0, 200, 0)[0].value, 200);
  assert.equal(edit('expression', 1023, 127, 1023).length, 1024);
  assert.throws(() => edit('expression', 1024, 127), /1024/);
  assert.throws(() => edit('modulation', 10, 120, 5), /already/);
  for (const [key, tick, value] of [
    ['pitch_bend', 0, 201],
    ['pitch_bend', 0, -201],
    ['modulation', 0, 128],
    ['expression', 0, -1],
    ['modulation', 0, 0.1],
    ['pitch_bend', 2001, 0],
    ['pitch_bend', 0.1, 0],
  ]) {
    assert.throws(() => edit(key, tick, value, 0), RangeError);
  }
  assert.equal(lane[0].value, 0);
});
test('freehand points sort, overwrite repeated ticks and leave surrounding events intact', () => {
  const lane = [
    { tick: 5, value: 43 },
    { tick: 25, value: 31 },
    { tick: 50, value: 11 },
  ];
  const stroke = drawStroke(
    'modulation',
    lane,
    [
      { tick: 30, value: 32 },
      { tick: 10, value: 3 },
      { tick: 30, value: 98 },
    ],
    100,
  );
  assert.deepEqual(stroke, [lane[0], { tick: 10, value: 3 }, { tick: 30, value: 98 }, lane[2]]);
  assert.equal(lane[1].value, 31);
  assert.throws(() => drawStroke('modulation', [], [], 100));
  assert.throws(
    () =>
      drawStroke(
        'modulation',
        [],
        Array.from({ length: 1025 }, (_, tick) => ({ tick, value: 10 })),
        2000,
      ),
    /1024/,
  );
});
test('swell, scoop and vibrato are editable, bounded and anchored to the prior curve', () => {
  const shape = (key, shape, amount, points = []) =>
    drawGesture(key, points, { start: 100, end: 580, shape, amount }, 960);
  const swell = shape('expression', 'swell', 50);
  assert.deepEqual(
    [99, 100, 340, 580, 581].map((t) => laneValue('expression', swell, t)),
    [127, 50, 127, 50, 127],
  );
  const before = [
    { tick: 0, value: 0 },
    { tick: 200, value: 20 },
    { tick: 900, value: 90 },
  ];
  const scoop = shape('pitch_bend', 'scoop', -85, before);
  assert.equal(scoop[0], before[0]);
  assert.equal(scoop.at(-1), before[2]);
  assert.equal(laneValue('pitch_bend', scoop, 100), -85);
  assert.equal(laneValue('pitch_bend', scoop, 580), 0);
  for (const tick of [99, 581])
    assert.equal(laneValue('pitch_bend', scoop, tick), laneValue('pitch_bend', before, tick));
  const vibrato = shape('modulation', 'vibrato', 68);
  assert.equal(laneValue('modulation', vibrato, 340), 68);
  assert.equal(laneValue('modulation', vibrato, 580), 0);
  for (const points of [swell, scoop, vibrato]) {
    assert.ok(
      points.every(
        (p, i) =>
          Number.isInteger(p.value) && Number.isInteger(p.tick) && (!i || p.tick > points[i - 1].tick),
      ),
    );
  }
  const full = drawGesture('pitch_bend', [], { start: 0, end: 1000, shape: 'scoop', amount: 145 }, 1000);
  assert.equal(full[0].tick, 0);
  assert.equal(full.at(-1).tick, 1000);
  assert.throws(() => shape('expression', 'scoop', -17));
  assert.throws(() => shape('pitch_bend', 'scoop', -210));
  assert.throws(() =>
    drawGesture('modulation', [], { start: 0, end: 2, shape: 'vibrato', amount: 80 }, 1000),
  );
});
