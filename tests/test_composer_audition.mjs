import { test } from 'node:test';
import assert from 'node:assert/strict';
import { scoreClock } from '../web/composer-clock.mjs';
import { inspectTake, levelMatch, listeningRange } from '../web/composer-audition.mjs';

test('two bars around the playhead stay on the clock across a ramp and a meter change', () => {
  const clock = scoreClock({
    bpm: 100,
    beats: 4,
    unit: 4,
    bars: 4,
    conductor: [{ bar: 3, bpm: 72, beats: 5, unit: 8, ramp: true }],
  });
  assert.deepEqual(listeningRange(clock, 2012), { start: 1920, end: 5040 });
  assert.deepEqual(listeningRange(clock, clock.length), { start: 5040, end: 6240 });
  const slow = scoreClock({ bpm: 30, beats: 12, unit: 2, bars: 2 });
  const { start, end } = listeningRange(slow, 40);
  assert.equal(start, 40);
  assert.equal(slow.msBetween(start, end), 30000);
  assert.deepEqual(listeningRange(slow, slow.length), { start: slow.length - 1, end: slow.length });
});
test('RMS comparison counts stereo energy, never increases either side and preserves silence', () => {
  const stereo = (gain) =>
    inspectTake({
      length: 4,
      numberOfChannels: 2,
      getChannelData: (c) => [gain, gain, -gain, -gain].map((x) => (c ? -x : x)),
    });
  const A = stereo(0.75),
    B = stereo(0.25);
  assert.equal(A.rms, 0.75);
  assert.equal(Math.max(...B.peaks), 0.25);
  assert.deepEqual(levelMatch(A, B), [1 / 3, 1]);
  assert.deepEqual(levelMatch(B, A), [1, 1 / 3]);
  assert.deepEqual(levelMatch(A, stereo(0)), [1, 1]);
  assert.deepEqual(levelMatch(null, A), [1, 1]);
  assert.deepEqual(levelMatch(A, stereo(1e-7)), [1, 1]);
});
