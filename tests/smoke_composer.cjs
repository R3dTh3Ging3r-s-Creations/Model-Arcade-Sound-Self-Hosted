// From the checkout root, with playwright-core available to Node and CHROME_BIN set.
const { chromium } = require('playwright-core');
const { spawn, execFileSync } = require('node:child_process');
const { mkdtempSync, rmSync, readFileSync } = require('node:fs');
const { createHash } = require('node:crypto');
const { tmpdir } = require('node:os');
const { join } = require('node:path');
const { once } = require('node:events');
const assert = require('node:assert/strict');
const tmp = mkdtempSync(join(tmpdir(), 'composer-check-'));
const fixture = spawn(
  'python3',
  [
    '-B',
    '-c',
    `
import json, sys, secrets
from pathlib import Path
from studio.http import make_server,run_one
from studio.integration_keys import IntegrationKeys
from studio.library import Library
db=Path(sys.argv[1])/"studio.sqlite"
keys=IntegrationKeys(str(db.with_suffix(".keys")),owner_eligible=lambda owner:owner=='musician')
key=keys.issue('musician','Composer test',ttl_seconds=300,scopes={'composer:write','artifact:download'})
token=secrets.token_urlsafe(32)
server=make_server(0,db,lambda:{token:('musician',{'read','submit'})},integration_keys=keys)
store=Library(db)
job=store.submit('musician','tone',dict(model='fixture',kind='music',duration=2,prompt='Workspace trial'))
assert run_one(db)
store.keep('musician',job['id'],dict(title='Guide audio'))
print(json.dumps(dict(origin='http://127.0.0.1:'+str(server.server_port),token=token,key=key.secret)),flush=True)
server.serve_forever()
`,
    tmp,
  ],
  { stdio: ['ignore', 'pipe', 'inherit'] },
);
(async () => {
  let browser, page;
  const errors = [];
  const shots = process.env.STUDIO_UI_SHOTS;
  const shot = async (name) => {
    if (shots) await page.screenshot({ path: join(shots, name + '.png'), fullPage: true });
  };
  try {
    const { origin, token, key } = JSON.parse(
      (
        await Promise.race([
          once(fixture.stdout, 'data'),
          once(fixture, 'exit').then(() => {
            throw Error('Fixture exited');
          }),
        ])
      )[0].toString(),
    );
    function mcp(action, args = {}) {
      const input =
        [
          { id: 1, method: 'initialize', params: { protocolVersion: '2025-06-18' } },
          { method: 'notifications/initialized' },
          { id: 2, method: 'tools/call', params: { name: 'composer_' + action, arguments: args } },
        ]
          .map((m) => JSON.stringify({ ...m, jsonrpc: '2.0' }))
          .join('\n') + '\n';
      const out = execFileSync('python3', ['-B', '-m', 'experiments.studio_mcp'], {
        input,
        encoding: 'utf8',
        env: {
          PATH: process.env.PATH,
          STUDIO_DOWNLOAD_DIR: tmp,
          STUDIO_API_KEY: key,
          STUDIO_API_ORIGIN: origin,
        },
      });
      const msg = JSON.parse(out.trim().split('\n').pop()).result;
      assert.ok(!msg.isError, msg.content[0].text);
      return JSON.parse(msg.content[0].text);
    }
    browser = await chromium.launch({
      executablePath: process.env.CHROME_BIN,
      args: ['--disable-dev-shm-usage'],
    });
    page = await browser.newPage({ viewport: { width: 1440, height: 960 } });
    page.setDefaultTimeout(12000);
    page.on('pageerror', (e) => {
      errors.push(e.message);
      console.error('Page error', e.message);
    });
    page.on('response', (r) => {
      if (r.status() >= 400) console.error(new URL(r.url()).pathname, r.status());
    });
    const $ = (selector) => page.locator('#composer').locator(selector);
    const revision = (v) =>
      page.waitForFunction(
        (v) =>
          document.getElementById('composer').shadowRoot?.getElementById('revision').textContent === 'v' + v,
        v,
      );
    // Simulate the browser API at the device boundary, including CC64.
    await page.addInitScript(() => {
      const input = { name: 'Test controller' };
      Object.defineProperty(navigator, 'requestMIDIAccess', {
        value: async () => ({ inputs: new Map([['one', input]]) }),
      });
      window.sendMidi = (...data) => input.onmidimessage({ data: new Uint8Array(data) });
    });
    await page.goto(origin + '/#pages/create-studio');
    await page.locator('#token').evaluate((el, token) => {
      el.value = token;
      el.dispatchEvent(new Event('input'));
    }, token);
    await shot('production');
    // Hold the first catalog request so a fast click cannot observe a half-loaded editor.
    let releaseCatalog;
    const opening = new Promise((resolve) => {
      releaseCatalog = resolve;
    });
    await page.route(
      '**/api/composer',
      async (route) => {
        await opening;
        await route.continue();
      },
      { times: 1 },
    );
    await page.click('#composer-tab');
    try {
      await $('#new').waitFor();
      for (const id of ['new', 'export', 'undo', 'browse', 'history'])
        assert.ok(await $('#' + id).isDisabled());
    } finally {
      releaseCatalog();
    }
    await $('#sample').waitFor();
    assert.ok(await $('#new').isEnabled());
    await $('#sample').click();
    await revision(1);
    await $('#bankState')
      .getByText('Keys ready')
      .or($('#bankState').filter({ hasText: 'Keys ready' }))
      .first()
      .waitFor();
    await shot('composer');
    await page.keyboard.press('Control+k');
    await page.locator('#command-search').pressSequentially('library');
    assert.equal(await page.locator('#command-search').inputValue(), 'library');
    await page.keyboard.press('Escape');
    const { project_id } = mcp('list').projects[0];
    const current = () => mcp('get', { project_id });
    const original = current();
    const originalMidi = mcp('midi', { project_id, revision: 1 }).path;
    const mix = mcp('render', { project_id, revision: 1 });
    assert.equal(mix.frames, 970200);
    assert.ok(mix.peak_dbfs < 0 && mix.rms_dbfs < mix.peak_dbfs);
    await $('#zoomIn').click();
    await $('#zoomOut').click();
    assert.equal(await $('#quantize').count(), 1);
    const stems = (revision) =>
      Object.fromEntries(
        original.tracks.map(({ id }) => [id, mcp('render', { project_id, revision, track_id: id }).sha256]),
      );
    const first = stems(1);
    await $('[data-n="0"]').click();
    await $('#editNote input[name=velocity]').fill('112');
    await $('#editNote button').click();
    await revision(2);
    const second = current();
    assert.equal(second.tracks[0].notes[0].velocity, 112);
    assert.deepEqual(second.tracks.slice(1), original.tracks.slice(1));
    const next = stems(2);
    const diff = (before, after) => Object.keys(before).filter((k) => before[k] !== after[k]);
    assert.deepEqual(diff(first, next), ['piano']);
    await $('#export').click();
    const [download] = await Promise.all([page.waitForEvent('download'), $('#partWav').click()]);
    assert.equal(
      createHash('sha256')
        .update(readFileSync(await download.path()))
        .digest('hex'),
      next.piano,
    );
    console.log('UI changed only piano, exported stem matches MCP', next.piano);
    const cello = second.tracks[1];
    const notes = cello.notes.map((n, i) => (i === 2 ? { ...n, pitch: n.pitch + 5 } : n));
    const third = mcp('edit', {
      project_id,
      revision: 2,
      track_id: 'cello',
      track: { notes, articulation: 'pizzicato' },
    });
    assert.deepEqual(third.tracks, second.tracks.with(1, { ...cello, notes, articulation: 'pizzicato' }));
    const last = stems(3);
    assert.deepEqual(diff(next, last), ['cello']);
    assert.equal(
      mcp('render', { project_id, revision: 3, track_id: 'cello', source_revision: 2 }).sha256,
      mcp('render', { project_id, revision: 2 }).sha256,
    );
    console.log('MCP changed only cello, prior part in context matches v2', last.cello);
    await $('[data-id="drums"] [data-toggle="mute"]').click();
    await $('#message').filter({ hasText: 'newer revision' }).waitFor();
    assert.deepEqual(current(), third);
    await $('#reload').click();
    await revision(3);
    await $('[data-select="cello"]').click();
    assert.equal(await $('#select-art').inputValue(), 'pizzicato');
    await $('#history').click();
    await $('[data-try="2"]').click();
    await $('#message').filter({ hasText: 'earlier part' }).waitFor();
    await $('#stop').click();
    await $('#undo').click();
    await revision(4);
    assert.deepEqual(current().tracks, second.tracks);
    await $('[data-select="piano"]').click();
    await $('#bankState').filter({ hasText: 'Keys ready' }).waitFor();
    await $('#record').click();
    await $('#message').filter({ hasText: 'Recording MIDI' }).waitFor();
    const keyBox = await $('[data-key="60"]').boundingBox();
    await page.mouse.move(keyBox.x + keyBox.width / 2, keyBox.y + keyBox.height - 10);
    await page.mouse.down();
    await page.waitForTimeout(290);
    await page.mouse.up();
    await $('#stop').click();
    await revision(5);
    const recorded = current();
    assert.equal(recorded.tracks[0].notes.length, original.tracks[0].notes.length + 1);
    assert.equal(recorded.tracks[0].notes.at(-1).pitch, 60);
    console.log('Recorded real pointer input', recorded.tracks[0].notes.at(-1));
    await $('[data-tab="Mixer"]').click();
    await shot('mixer');
    await $('[data-tab="Clips"]').click();
    await $('#addClip').click();
    await $('#dialogBody button.primary').click();
    await revision(6);
    assert.equal(current().tracks[0].clips[0].duration_ms, 2000);
    await $('[data-tab="Automation"]').click();
    await $('#newPoint').click();
    await $('#dialogBody input[name=db]').fill('-3');
    await $('#dialogBody button.primary').click();
    await revision(7);
    await $('[data-tab="Piano roll"]').click();
    await page.setViewportSize({ width: 390, height: 844 });
    await shot('composer-mobile');
    assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth));
    await page.click('#production-tab');
    assert.ok(await page.locator('#create-studio').isVisible());
    await page.setViewportSize({ width: 1360, height: 900 });
    await page.click('#library-link');
    await page.getByRole('button', { name: 'Use in Composer' }).first().click();
    await $('#dialogBody button.primary').click();
    await revision(8);
    assert.equal(current().tracks.at(-1).instrument, 'audio');
    await $('[data-select="piano"]').click();
    await $('#connect').click();
    await $('#connect').filter({ hasText: '1 MIDI input' }).waitFor();
    await $('#record').click();
    await $('#message').filter({ hasText: 'Recording MIDI' }).waitFor();
    await page.evaluate(() => {
      window.sendMidi(144, 65, 123);
      window.sendMidi(176, 64, 127);
      window.sendMidi(128, 65, 0);
    });
    await page.waitForTimeout(600);
    await page.evaluate(() => window.sendMidi(176, 64, 0));
    await page.click('#production-tab');
    await page.click('#composer-tab');
    await $('#heading').filter({ hasText: 'Recover recording' }).waitFor();
    await $('#dialogBody button.primary').click();
    await revision(9);
    const midiNote = current().tracks[0].notes.at(-1);
    assert.equal(midiNote.velocity, 123);
    assert.ok(midiNote.length >= 240);
    console.log('Simulated MIDI note with sustain survived workspace change', midiNote);
    await $('#phrase').click();
    await $('#dialogBody input[name=to]').fill('9');
    await $('#dialogBody button.primary').click();
    await revision(10);
    assert.equal(current().bars, 9);
    await $('#new').click();
    await $('#select-template').selectOption('midi');
    await $('#midiInput').setInputFiles(originalMidi);
    await $('#dialogBody button.primary').click();
    await revision(1);
    const imported = mcp('get', { project_id: await $('#projects').inputValue() });
    assert.notEqual(imported.project_id, project_id);
    assert.equal(
      imported.tracks.reduce((s, t) => s + t.notes.length, 0),
      183,
    );
    assert.equal(current().revision, 10);
    await $('#click').click();
    await $('#record').click();
    await $('#message').filter({ hasText: 'Count in' }).waitFor();
    await page.keyboard.press('f');
    await $('#message').filter({ hasText: 'Recording MIDI' }).waitFor();
    await page.keyboard.down('a');
    await page.waitForTimeout(220);
    await page.keyboard.up('a');
    await $('#stop').click();
    await revision(2);
    const played = mcp('get', { project_id: imported.project_id });
    assert.equal(played.tracks[0].notes.length, imported.tracks[0].notes.length + 1);
    assert.equal(played.tracks[0].notes.at(-1).pitch, 48);
    await $('#undo').click();
    await revision(3);
    await $('#undo').click();
    await $('#message').filter({ hasText: 'first version' }).waitFor();
    assert.ok(await $('#undo').isDisabled());
    await $('#new').click();
    await $('#select-template').selectOption('orchestra');
    await $('#dialogBody button.primary').click();
    await revision(1);
    await $('[data-tab="Mixer"]').click();
    await $('.mixers').evaluate((e) => (e.scrollLeft = e.scrollWidth));
    const offset = await $('.mixers').evaluate((e) => e.scrollLeft);
    assert.ok(offset > 100);
    await $('[data-param="master_db"]').evaluate((e) => {
      e.value = 3;
      e.dispatchEvent(new Event('change', { bubbles: true }));
    });
    await revision(2);
    assert.equal(await $('.mixers').evaluate((e) => e.scrollLeft), offset);
    console.log('Count-in, typing keys, end of undo and 18-part mixer position passed');
    await require('./composer_live_checks.cjs')({ page, $, mcp, revision, shot });
    await require('./composer_performance_checks.cjs')({ page, $, mcp, revision, shot });
    if (process.env.SOUND_TEST_ORCHESTRA === '1')
      await require('./composer_orchestra_checks.cjs')({ page, $, mcp, revision, shot });
    await page.locator('#token').evaluate((el) => {
      el.value = '';
      el.dispatchEvent(new Event('input'));
    });
    assert.equal(await $('#revision').textContent(), '');
    assert.deepEqual(errors, []);
    console.log('PASS two clients, conflict, alternative, undo, record, clips, automation, mobile, sign out');
  } catch (e) {
    if (page) {
      console.error(
        await page
          .locator('#composer')
          .evaluate((el) => el.shadowRoot?.textContent.slice(-520) || el.textContent)
          .catch(() => ''),
      );
      await shot('failure');
    }
    throw e;
  } finally {
    if (browser) await browser.close();
    fixture.kill();
    rmSync(tmp, { recursive: true, force: true });
  }
})().catch((e) => {
  console.error(e);
  process.exitCode = 1;
});
