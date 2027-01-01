import test from 'node:test';
import assert from 'node:assert/strict';
import { scoreClock } from '../web/composer-clock.mjs';
import { spell, keyName, keyAt, glyph, engrave } from '../web/composer-notation.mjs';
import { voicing, stepTick } from '../web/composer-writing.mjs';

const score = {
  bars: 3,
  bpm: 92,
  beats: 4,
  unit: 4,
  conductor: [{ bar: 2, bpm: 110, beats: 6, unit: 8, ramp: true }],
  sections: [
    { bar: 1, name: 'Birds & tides' },
    { bar: 2, name: '<quiet>' },
  ],
  keys: [{ bar: 2, tonic: 2, mode: 'minor' }],
};
const clock = scoreClock(score);
test('The active key chooses spellings through key changes and across the octave', () => {
  assert.equal(keyName(keyAt(score, 1)), 'C major');
  assert.equal(keyName(keyAt(score, 3)), 'D minor');
  assert.equal(spell(70, keyAt(score, 3)).name, 'B♭');
  assert.equal(spell(65, { mode: 'major', tonic: 6 }).name, 'E♯');
  assert.equal(spell(60, keyAt(score, 1)).oct, 4);
  assert.equal(spell(40, keyAt(score, 1)).step, 16);
});
test('Scale tones, inversion and seventh previews follow the bar key', () => {
  const chord = { degree: 1, octave: 3, inversion: 0, quality: 'diatonic' };
  assert.deepEqual(voicing(chord, keyAt(score, 1)), { pitches: [48, 52, 55], label: 'C', roman: 'I' });
  assert.equal(voicing({ ...chord, degree: 7 }, keyAt(score, 1)).label, 'B°');
  assert.deepEqual(voicing({ ...chord, inversion: 1, quality: 'min7' }, keyAt(score, 2)), {
    pitches: [53, 57, 60, 62],
    label: 'Dm7/F',
    roman: 'i',
  });
  assert.deepEqual(
    voicing({ ...chord, degree: 5, inversion: 3, quality: '7' }, keyAt(score, 2)).pitches,
    [67, 69, 73, 76],
  );
  assert.deepEqual(voicing({ ...chord, degree: 7 }, { mode: 'minor', tonic: 11 }).pitches, [69, 73, 76]);
});
test('Swing delays alternating steps within their own cells, even in very short odd bars', () => {
  assert.equal(stepTick(0, 1920, 3, 16, 33), 399);
  for (const length of [120, 360, 1440, 3360])
    for (const count of [4, 9, 12, 17, 32]) {
      const played = Array.from({ length: count }, (_, i) => stepTick(480, 480 + length, i, count, 75));
      assert.equal(played[0], 480);
      assert(played.at(-1) < 480 + length);
      assert(played.slice(1).every((p, i) => p > played[i]));
    }
});
test('Durations distinguish dotted notes, rests, hollow heads and beams', () => {
  assert.deepEqual(glyph(460), { base: 480, dotted: false, flags: 0 });
  assert.deepEqual(glyph(180), { base: 120, dotted: true, flags: 2 });
  assert.deepEqual(glyph(940), { base: 960, dotted: false, flags: 0 });
  assert.deepEqual(glyph(5), { base: 60, dotted: false, flags: 3 });
});
test('Crossing notes retain their original edit indices, markup is escaped, and the playhead follows the clock', () => {
  const track = {
    instrument: 'piano',
    name: 'Piano & "<strings>"',
    notes: [
      { start: 1800, pitch: 48, length: 750, velocity: 95 },
      { start: 1850, pitch: 71, length: 140, velocity: 57 },
      { start: 0, pitch: 60, length: 720, velocity: 58 },
      { start: 1990, pitch: 69, length: 600, velocity: 81 },
    ],
  };
  const before = JSON.stringify(track);
  const { svg, measures } = engrave(score, track, clock, 1, 3, 'auto', false);
  assert.equal(JSON.stringify(track), before);
  assert(!/(NaN|undefined|<strings>|<quiet>)/.test(svg));
  assert.match(svg, /Birds &amp; tides/);
  assert.match(svg, /&lt;quiet&gt;/);
  assert.equal((svg.match(/data-head="0"/g) || []).length, 2);
  assert.equal((svg.match(/data-head="1"/g) || []).length, 2);
  assert.equal(measures[0].points.length, 2);
  assert.equal(measures[1].meter.beats, 6);
  assert.deepEqual(
    measures.map((m) => m.start),
    [0, 1920, 3360],
  );
  assert(measures[1].newKey && measures[1].newMeter);
  for (const bar of measures) {
    let prev = 0;
    for (let t = bar.start; t < bar.end; t += 5) {
      const x = bar.at(t);
      assert(x > prev && x <= bar.right);
      prev = x;
    }
  }
});
