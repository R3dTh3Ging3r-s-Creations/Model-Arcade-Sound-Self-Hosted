// Request planning tests. Real waveform and device graph checks live in smoke_composer_monitor.cjs.
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { soundLibrary, keyboardSamples } from '../web/composer-live.mjs';

const info = (id) => ({
  id,
  percussion: id === 'drums',
  low: 24,
  high: 96,
  articulations: [{ id: 'short', instrument: id + '_stac' }],
});
const pair = (pitch, velocity) => ({ pitch, velocity });
const note = (start, velocity, extras = {}) => ({ start, pitch: 60, length: 480, velocity, ...extras });
const track = (instrument, ...notes) => ({ instrument, notes, clips: [], articulation: 'natural' });
const score = (tracks) => ({ tracks, bpm: 120, beats: 4, unit: 4, bars: 16 });

function blank(size) {
  const bytes = new ArrayBuffer(44 + 88200 * size);
  const pcm = new DataView(bytes);
  for (const [i, n] of [
    [0, 0x52494646],
    [8, 0x57415645],
    [12, 0x666d7420],
    [36, 0x64617461],
  ])
    pcm.setUint32(i, n);
  for (const [i, n] of [
    [4, bytes.byteLength - 8],
    [16, 16],
    [24, 22050],
    [40, bytes.byteLength - 44],
  ])
    pcm.setUint32(i, n, true);
  for (const [i, n] of [
    [20, 1],
    [22, 1],
    [34, 16],
  ])
    pcm.setUint16(i, n, true);
  return new Blob([bytes]);
}

function fixture(response) {
  const requests = [];
  const audio = () => ({ createBuffer: (_, n) => ({ getChannelData: () => new Float32Array(n) }) });
  const api = async (name, body) => {
    assert.equal(name, 'bank');
    assert.equal(body.compact, true);
    requests.push(body);
    return response ? response() : blank(body.samples.length);
  };
  return { requests, library: soundLibrary({ info, audio, api }) };
}

test('A score groups shared techniques, applying the attack before choosing a layer', async () => {
  const { requests, library } = fixture();
  const p = score([
    track(
      'vsco_horn',
      note(0, 40),
      note(480, 76),
      note(960, 79, { articulation: 'accent' }),
      note(1440, 50, { articulation: 'short' }),
    ),
    track('vsco_horn', note(0, 76), note(480, 76)),
  ]);
  await library.prepare(p);
  assert.deepEqual(
    requests.map((r) => [r.instrument, r.samples]),
    [
      ['vsco_horn', [pair(60, 40), pair(60, 76), pair(60, 108)]],
      ['vsco_horn_stac', [pair(60, 76)]],
    ],
  );
  await library.prepare(p);
  assert.equal(requests.length, 2);
  await library.keys('vsco_horn', [pair(52, 41), pair(52, 42), pair(52, 83), pair(52, 84)]);
  assert.deepEqual(requests.at(-1).samples, [pair(52, 40), pair(52, 76), pair(52, 108)]);
  await library.keys('bigcat_cello', [pair(63, 64), pair(63, 65), pair(63, 96), pair(63, 97)]);
  assert.deepEqual(requests.at(-1).samples, [pair(64, 40), pair(64, 76), pair(64, 108)]);
});

test('Visible octaves, simultaneous play, MIDI and percussion request only missing samples', async () => {
  const { requests, library } = fixture();
  await Promise.all([library.keyboard('piano', 48), library.keys('piano', [pair(60, 76)])]);
  assert.equal(requests.length, 1);
  assert.equal(requests[0].samples.length, 21);
  await library.keyboard('piano', 60);
  assert.equal(requests[1].samples.length, 9);
  await library.keyboard('piano');
  assert.equal(requests[2].samples.length, 27);
  assert.equal(new Set(requests.flatMap((r) => r.samples.map((s) => JSON.stringify(s)))).size, 57);
  await library.keys('drums', [pair(34, 8), pair(35, 8), pair(81, 127), pair(82, 127)]);
  assert.deepEqual(requests[3].samples, [pair(35, 40), pair(81, 108)]);
  assert.equal(keyboardSamples(info('drums')).length, 141);
});

test('Seek prepares held and imminent notes, loop boundaries and complete recording', async () => {
  const { requests, library } = fixture();
  const tracks = [
    track('piano', note(0, 76)),
    track('horn', note(9000, 76, { length: 2000 })),
    track('cello', note(16000, 70)),
    track('flute', note(23000, 76)),
    ...Array.from({ length: 4 }, (_, i) => track('silent' + i)),
  ];
  const arrangement = score(tracks);
  await library.prepare(arrangement, null, 9600);
  assert.deepEqual(
    requests.map((r) => r.instrument),
    ['horn', 'cello'],
  );
  await library.prepare(arrangement, null, 30000);
  assert.equal(requests.at(-1).instrument, 'piano');
  await library.prepare(arrangement);
  assert.deepEqual(
    requests.map((r) => r.instrument),
    ['horn', 'cello', 'piano', 'flute'],
  );
});

test('Compact strips reject truncated slots, allow a retry and cancel on session change', async () => {
  let first = true;
  const { library, requests } = fixture(() => {
    if (first) {
      first = false;
      return blank(0);
    }
    return blank(1);
  });
  await assert.rejects(library.keys('horn', [pair(60, 76)]), /Invalid keyboard/);
  await library.keys('horn', [pair(60, 76)]);
  const next = library.keys('horn', [pair(60, 108)]);
  library.clear();
  await assert.rejects(next, (e) => e.name === 'AbortError');
  assert(requests.length >= 2);
});

test('Iowa keyboard stores three dynamics and two blends, with adjacent alternate bow slots', async () => {
  const { requests, library } = fixture();
  const instrument = 'iowa_violin';
  const notes = [43, 58, 72, 93, 117].map((v) => pair(60, v));
  const bank = await library.keys(instrument, notes);
  const expected = [40, 58, 76, 95, 108].flatMap((v) => [pair(60, v), pair(60, v)]);
  assert.deepEqual(requests[0].samples, expected);
  assert.equal(bank.roots.size, 5);
  assert.equal(bank.alternates.size, 5);
  await library.keys(instrument, notes);
  assert.equal(requests.length, 1);
  const reed = await library.keys('iowa_oboe', notes);
  assert.equal(reed.roots.size, 5);
  assert.equal(reed.alternates.size, 0);
  const samples = keyboardSamples({ id: 'iowa_cello', low: 36, high: 77 });
  assert.equal(samples.length, 110);
  assert.deepEqual(samples[0], samples[1]);
});

test('Missing sample banks leave MIDI editable without requesting invalid pitches', async () => {
  const library = soundLibrary({
    info: (id) => ({ id, name: 'Piano (unavailable)' }),
    api: () => assert.fail('An unavailable instrument cannot supply a bank'),
  });
  await assert.rejects(library.keyboard('piano', 60), /sample bank/);
});
