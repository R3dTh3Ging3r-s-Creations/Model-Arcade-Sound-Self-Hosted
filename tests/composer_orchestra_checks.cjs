// Optional full-bank browser and stdio acceptance. Use SOUND_TEST_ORCHESTRA=1.
const assert = require('node:assert/strict');
const { createHash } = require('node:crypto');
const { readFileSync } = require('node:fs');
module.exports = async ({ page, $, mcp, revision, shot }) => {
  await page.setViewportSize({ width: 1512, height: 1016 });
  const submit = () => $('#dialogBody button.primary').click();
  await $('#new').click();
  await $('#select-template').selectOption('light');
  assert.equal(await $('#dialogBody input[name=title]').inputValue(), 'The Light We Leave On');
  await submit();
  await revision(1);
  const project_id = await $('#projects').inputValue();
  const get = () => mcp('get', { project_id });
  const stem = (track_id, revision) => mcp('render', { project_id, revision, track_id });
  const s = get();
  assert.equal(s.bars, 140);
  assert.equal(s.tracks.length, 15);
  assert.equal(
    s.tracks.reduce((n, t) => n + t.notes.length, 0),
    2946,
  );
  const main = (t) => t.id === 'wood';
  const others = (score) => score.tracks.filter((t) => !main(t));
  const part = (score) => score.tracks.find(main);
  await $('[data-tab="Piano roll"]').click();
  await $('[data-select=wood]').click();
  await $('#jumpSection').selectOption('41');
  await $('[data-tab=Score]').click();
  await $('[data-head]').first().waitFor();
  await shot('crossing-score');
  await $('#play').click();
  await $('#peak').filter({ hasText: 'Live' }).waitFor({ timeout: 75000 });
  await page.waitForTimeout(520);
  await $('#stop').click();
  await $('#jumpSection').selectOption('133');
  await $('[data-select=glass]').click();
  await shot('coda-score');
  console.log('PASS opened the complete orchestra, followed the 7/8 clarinet entrance and reached the coda');
  await $('[data-tab="Piano roll"]').click();
  await $('[data-select=wood]').click();
  const piano = stem('glass', 1).sha256;
  const original = stem('wood', 1).sha256;
  await $('#perform').click();
  await $('#dialogBody input[name=first]').fill('41');
  await $('#dialogBody input[name=last]').fill('44');
  await $('#select-technique').selectOption('tenuto');
  await $('#ramp').check();
  await submit();
  await revision(2);
  const shaped = get();
  assert.deepEqual(others(shaped), others(s));
  const changed = part(shaped).notes.filter((n) => n.articulation === 'tenuto');
  assert(changed.length > 0);
  assert(changed.every((n) => n.start >= 57600 && n.start < 64320));
  await $('#export').click();
  const [file] = await Promise.all([
    page.waitForEvent('download', { timeout: 90000 }),
    $('#partWav').click(),
  ]);
  const wav = readFileSync(await file.path());
  const hash = createHash('sha256').update(wav).digest('hex');
  assert.equal(wav.length, 300 * 44100 * 4 + 44);
  assert.notEqual(hash, original);
  await $('#undo').click();
  await revision(3);
  assert.deepEqual(get().tracks, s.tracks);
  const replay = mcp('perform', {
    project_id,
    revision: 3,
    track_id: 'wood',
    start: 57600,
    end: 64320,
    articulation: 'tenuto',
    velocity_start: 68,
    velocity_end: 106,
  });
  assert.deepEqual(replay.tracks, shaped.tracks);
  assert.equal(stem('wood', 4).sha256, hash);
  assert.equal(stem('glass', 4).sha256, piano);
  await $('#reload').click();
  await revision(4);
  console.log(
    'PASS independent UI and MCP revisions, aligned five-minute stems, undo and unchanged piano',
    changed.length,
    hash,
    piano,
  );
};
