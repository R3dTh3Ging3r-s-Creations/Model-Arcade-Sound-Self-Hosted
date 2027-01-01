import { test } from 'node:test';
import assert from 'node:assert/strict';
import { scoreClock } from '../web/composer-clock.mjs';
import { copyClip, midiRegions, patchBars, splitClip, trimClip } from '../web/composer-timeline.mjs';

const opening = { bpm: 120, beats: 4, unit: 4, bars: 8 };
const steps = {
  ...opening,
  conductor: [
    { bar: 3, bpm: 60, beats: 3, unit: 4, ramp: false },
    { bar: 5, bpm: 120, beats: 5, unit: 8, ramp: false },
    { bar: 7, bpm: 150, beats: 2, unit: 2, ramp: false },
  ],
};
const score = { ...steps, conductor: steps.conductor.map((p, i) => ({ ...p, ramp: i < 2 })) };
const almost = (a, b, tolerance = 1e-8) => assert(Math.abs(a - b) < tolerance, `${a} != ${b}`);

test('unchanged flat clock, bar boundaries, mixed meters and extrapolation', () => {
  const flat = scoreClock(opening);
  assert.equal(flat.duration, 16);
  assert.equal(flat.length, 15360);
  assert.equal(flat.tick(10), 9600);
  assert.equal(flat.barStart(11), 19200);
  const map = scoreClock(steps);
  assert.deepEqual(
    [1, 2, 3, 4, 5, 6, 7, 8, 9].map(map.barStart),
    [0, 1920, 3840, 5280, 6720, 7920, 9120, 11040, 12960],
  );
  assert.equal(map.at(9120).unit, 2);
  assert.equal(map.at(9120).bpm, 150);
  assert.deepEqual(map.position(3840), [3, 1, 0]);
  assert.deepEqual(map.position(6967), [5, 2, 7]);
  assert.deepEqual(map.position(12960), [9, 1, 0]);
  assert.equal(map.seconds(3840), 4);
  assert.equal(map.seconds(6720), 10);
  almost(map.duration, 15.7);
  assert.equal(map.barsThrough(12960), 8);
  assert.equal(map.barsThrough(12961), 9);
  assert.equal(map.barAt(12960), 9);
});

test('ritardando and accelerando follow a linear BPM slope in ticks, including seeks and recording', () => {
  const map = scoreClock(score);
  assert.equal(map.at(1920).bpm, 90);
  assert.equal(map.at(5280).bpm, 90);
  almost(map.seconds(3840), 8 * Math.log(2));
  almost(map.seconds(6720), 14 * Math.log(2));
  for (let t = 0; t <= map.length + 3840; t++) almost(map.tick(map.seconds(t)), t);
  const offset = 3511;
  almost(map.tick(map.seconds(offset) + map.msBetween(offset, 7444) / 1000), 7444);
  assert.equal(map.at(9119).bpm, 120);
  assert.equal(map.at(9120).bpm, 150);
  assert.equal(scoreClock({ ...opening, bars: 240 }).duration, 480);
});

test('metronome downbeats and event times match the changing meter', () => {
  const map = scoreClock(score);
  const pulses = map.pulses();
  assert.equal(pulses.length, 28);
  assert.deepEqual(
    pulses.filter((p) => p.downbeat).map((p) => p.tick),
    Array.from({ length: 8 }, (_, i) => map.barStart(i + 1)),
  );
  assert.equal(pulses[15].tick, 6960);
  assert.ok(pulses[1].time > 0.5);
  almost(pulses[14].time, 14 * Math.log(2));
});

test('web audio breakpoints preserve the score curve at all tempo boundaries', () => {
  const map = scoreClock(score);
  const changes = [
    { tick: 0, db: -60 },
    { tick: 12000, db: 0 },
  ];
  const curve = map.curve(changes, 'db');
  for (const tick of [120, 1920, 3840, 6720, 9120, 12000]) {
    const found = curve.find((p) => p.tick === tick);
    almost(found.db, -60 + tick / 200);
  }
  assert.equal(changes.length, 2);
  assert.deepEqual(map.curve([], 'value'), []);
  assert.deepEqual(map.curve([{ tick: 9, value: 99 }], 'value'), [{ tick: 9, value: 99 }]);
  assert.equal(scoreClock(opening).curve(changes, 'db'), changes);
});

test('audio trim, split and repeat preserve real time across a new tempo', () => {
  const map = scoreClock(steps);
  const clip = { start: 3360, duration_ms: 1500, offset_ms: 0 };
  const left = trimClip(clip, 'left', 1000, 3000, steps);
  assert.equal(left.start, 4080);
  assert.equal(left.duration_ms, 500);
  const split = splitClip([clip], 0, 4080, steps);
  assert.equal(split[0].duration_ms, 1000);
  assert.equal(split[1].offset_ms, 1000);
  const repeats = copyClip([clip], 0, steps, 6);
  assert.deepEqual(
    repeats.map((c) => c.start),
    [3360, 4320, 5040, 5760, 6480, 7680, 9120],
  );
  for (const [i, c] of repeats.entries()) almost(map.msBetween(clip.start, c.start), 1500 * i);
  assert.equal(patchBars({ clips: repeats }, steps), 8);
  assert.equal(patchBars({ clips: copyClip([clip], 0, steps, 8) }, steps), 9);
});

test('ramped clip extensions and transcribed attacks land on the same audio', () => {
  const map = scoreClock(score);
  const clip = { start: 1120, duration_ms: 1234, offset_ms: 0 };
  const repeats = copyClip([clip], 0, score, 8);
  for (const [i, c] of repeats.entries()) almost(map.msBetween(clip.start, c.start), 1234 * i, 1.05);
  const notes = map.retime([{ pitch: 70, start: 2880, length: 9600 }], 120);
  almost(map.seconds(notes[0].start), 3, 0.0011);
  almost(map.seconds(notes[0].start + notes[0].length), 13, 0.0011);
  assert.deepEqual(midiRegions({ name: 'Cello', notes: [{ start: 5290, length: 1550 }] }, score), [
    { name: 'Cello', start: 5280, length: 2640 },
  ]);
});

test('snapping restarts on each 5/8 downbeat for quarter notes and eighth-note triplets', () => {
  const clock = scoreClock(steps);
  assert.equal(clock.snap(7915, 480), 7920);
  assert.equal(clock.snap(7915, 480, false), 7680);
  assert.equal(clock.snap(7940, 480), 7920);
  assert.equal(clock.snap(7940, 160), 7920);
  assert.equal(clock.snap(8120, 160), 8080);
  assert.equal(clock.cell(7680, 480), 240);
  assert.equal(clock.shift(7680, 240, 480), 240);
  assert.equal(clock.shift(7687, 240, 480), 240);
  assert.equal(clock.shift(7920, -240, 480), -240);
});
