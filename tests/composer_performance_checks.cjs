// Shared visible Chromium and stdio fixture from smoke_composer.cjs.
const assert = require('node:assert/strict');
const { createHash } = require('node:crypto');
const { readFileSync } = require('node:fs');

module.exports = async ({ page, $, mcp, revision, shot }) => {
  const submit = () => $('#dialogBody button.primary').click();
  const tab = (name) => $('[data-tab="' + name + '"]').click();
  await page.setViewportSize({ width: 1470, height: 960 });
  await $('#new').click();
  await $('#select-template').selectOption('quartet');
  await $('#dialogBody input[name=title]').fill('Paper Boats');
  await submit();
  await revision(1);
  const project_id = await $('#projects').inputValue();
  const get = () => mcp('get', { project_id });
  const at = (revision) => ({ project_id, revision, track_id: 'cello' });
  const cello = (score) => score.tracks.find((t) => t.id === 'cello');
  const before = get();
  const pianoHash = mcp('render', { ...at(1), track_id: 'piano' }).sha256;
  await tab('Piano roll');
  await $('[data-select=cello]').click();
  const sfz = mcp('list').instruments.find((i) => i.id === 'bigcat_cello');
  if (sfz) assert.equal(sfz.articulations.find((a) => a.id === 'pizzicato').instrument, 'bigcat_plucked');
  await $('#select-instrument').selectOption(sfz ? 'bigcat_cello' : 'viola');
  await revision(2);
  await $('#bankState').filter({ hasText: 'Keys ready' }).waitFor();
  await $('[data-n="0"]').click();
  await $('#select-noteArt').selectOption('accent');
  await $('#editNote button').click();
  await revision(3);
  const first = cello(get());
  assert.equal(first.notes[0].articulation, 'accent');
  assert.deepEqual(first.notes.slice(1), cello(before).notes.slice(1));
  await $('#perform').click();
  await $('#dialogBody input[name=first]').fill('2');
  await $('#dialogBody input[name=last]').fill('3');
  await $('#select-technique').selectOption('pizzicato');
  await $('#ramp').check();
  await shot('shape-phrase');
  await submit();
  await revision(4);
  const changed = cello(get()).notes;
  assert.equal(changed.filter((n) => n.articulation === 'pizzicato').length, 4);
  assert.equal(changed[2].velocity, 68);
  assert.equal(changed[5].velocity, 106);
  assert.deepEqual(changed.slice(6), first.notes.slice(6));
  const onDisk = mcp('render', at(4));
  await $('#undo').click();
  await revision(5);
  const next = mcp('perform', {
    ...at(5),
    start: 1920,
    end: 5760,
    articulation: 'pizzicato',
    velocity_start: 68,
    velocity_end: 106,
  });
  assert.deepEqual(cello(next).notes, changed);
  await $('#reload').click();
  await revision(6);
  await $('[data-select=cello]').click();
  await $('#export').click();
  const [wav] = await Promise.all([page.waitForEvent('download'), $('#partWav').click()]);
  assert.equal(
    createHash('sha256')
      .update(readFileSync(await wav.path()))
      .digest('hex'),
    onDisk.sha256,
  );
  await tab('Automation');
  let v = 6;
  for (const lane of ['pitch_bend', 'modulation', 'expression']) {
    await $('[data-lane=' + lane + ']').click();
    await $('#newGesture').click();
    await $('#dialogBody [name=start]').fill('5740');
    await $('#dialogBody [name=end]').fill('7680');
    await submit();
    await revision(++v);
    assert(cello(get())[lane].length > 2);
  }
  await shot('expressive-automation');
  await $('#home').click();
  await $('#play').click();
  await $('#peak').filter({ hasText: 'Live' }).waitFor();
  await page.waitForTimeout(370);
  await $('#stop').click();
  assert.notEqual(mcp('render', at(9)).sha256, onDisk.sha256);
  if ((await $('#click').getAttribute('aria-pressed')) === 'true') await $('#click').click();
  await $('#connect').click();
  await $('#connect').filter({ hasText: 'MIDI input' }).waitFor();
  await $('#home').click();
  await $('#record').click();
  await $('#message').filter({ hasText: 'Recording MIDI' }).waitFor();
  await page.waitForTimeout(130);
  await page.evaluate(() => {
    window.sendMidi(144, 52, 109);
    window.sendMidi(176, 11, 58);
    window.sendMidi(176, 1, 79);
    window.sendMidi(224, 0, 96);
  });
  await page.waitForTimeout(225);
  await page.evaluate(() => {
    window.sendMidi(224, 0, 64);
    window.sendMidi(176, 11, 127);
    window.sendMidi(176, 1, 0);
    window.sendMidi(128, 52, 0);
  });
  await $('#stop').click();
  await revision(10);
  const final = get(),
    track = cello(final);
  assert(track.pitch_bend.some((p) => p.value === 100));
  assert(track.expression.some((p) => p.value === 58));
  assert(track.modulation.some((p) => p.value === 79));
  assert.equal(track.notes.at(-1).velocity, 109);
  assert.deepEqual(track.notes.slice(0, -1), changed);
  assert.deepEqual(
    final.tracks.filter((t) => t.id !== 'cello'),
    before.tracks.filter((t) => t.id !== 'cello'),
  );
  assert.equal(mcp('render', { ...at(10), track_id: 'piano' }).sha256, pianoHash);
  const exported = readFileSync(mcp('midi', at(10)).path);
  const imported = mcp('import_midi', {
    title: 'MIDI performance',
    midi_base64: exported.toString('base64'),
  });
  for (const lane of ['pitch_bend', 'expression', 'modulation'])
    assert.deepEqual(imported.tracks[0][lane], track[lane]);
  await tab('Piano roll');
  await $('[data-n="2"]').click();
  await shot('expressive-notes');
  await page.setViewportSize({ width: 390, height: 844 });
  assert(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth));
  await shot('expressive-mobile');
  console.log(
    'PASS per-note and phrase edits, UI and MCP stem identity, all gesture lanes, live play, simulated controllers, MIDI round trip and isolated piano',
  );
};
