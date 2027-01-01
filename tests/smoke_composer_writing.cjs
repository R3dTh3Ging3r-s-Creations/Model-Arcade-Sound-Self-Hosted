// Run in the checkout with playwright-core in NODE_PATH and CHROME_BIN configured.
const { chromium } = require('playwright-core');
const { spawn } = require('node:child_process');
const { mkdtempSync, rmSync } = require('node:fs');
const { tmpdir } = require('node:os');
const { join } = require('node:path');
const { once } = require('node:events');
const assert = require('node:assert/strict');
const tmp = mkdtempSync(join(tmpdir(), 'composer-writing-'));
const fixture = spawn(
  'python3',
  [
    '-B',
    '-c',
    `
import json, sys, secrets
from pathlib import Path
from studio.http import make_server
from studio.library import Library
from studio.composer import command
db=Path(sys.argv[1])/'catalog.sqlite'
token=secrets.token_urlsafe(32)
server=make_server(0,db,lambda:{token:('artist',{'read','submit'})})
store=Library(db)
project=command(store,'artist','Studio',dict(action='create',template='quartet',title='Lanterns at Low Tide'))
print(json.dumps(dict(origin='http://127.0.0.1:'+str(server.server_port),token=token,id=project['project_id'])),flush=True)
server.serve_forever()
`,
    tmp,
  ],
  { stdio: ['ignore', 'pipe', 'inherit'] },
);
(async () => {
  let browser, page;
  const errors = [];
  const $ = (selector) => page.locator('#composer').locator(selector);
  const shot = async (name) => {
    if (process.env.STUDIO_UI_SHOTS)
      await page.screenshot({
        fullPage: true,
        path: join(process.env.STUDIO_UI_SHOTS, 'writing-' + name + '.png'),
      });
  };
  try {
    const { origin, token, id } = JSON.parse(
      (
        await Promise.race([
          once(fixture.stdout, 'data'),
          once(fixture, 'exit').then(() => {
            throw Error('Fixture exited');
          }),
        ])
      )[0].toString(),
    );
    browser = await chromium.launch({ executablePath: process.env.CHROME_BIN });
    page = await browser.newPage({ viewport: { width: 1440, height: 1000 } });
    page.setDefaultTimeout(12000);
    page.on('pageerror', (e) => {
      errors.push(e.message);
      console.error(e.message);
    });
    page.on('response', (resp) => {
      if (resp.status() >= 400) console.error(new URL(resp.url()).pathname, resp.status());
    });
    await page.goto(origin + '/#pages/create-studio');
    await page.locator('#token').evaluate((el, v) => {
      el.value = v;
      el.dispatchEvent(new Event('input'));
    }, token);
    await page.click('#composer-tab');
    const read = async () => {
      const response = await page.request.post(origin + '/api/composer', {
        headers: { Authorization: 'Bearer ' + token },
        data: { action: 'get', project_id: id },
      });
      assert.ok(response.ok());
      return response.json();
    };
    let revision = 1;
    const wait = () =>
      $('#revision')
        .filter({ hasText: new RegExp('^v' + revision + '$') })
        .waitFor();

    const saved = async () => {
      revision++;
      await wait();
      const current = await read();
      assert.equal(current.revision, revision);
      return current;
    };
    const click = (s) => $(s).click();
    const tab = (name) => click('[data-tab="' + name + '"]');
    const tool = (i) => click('[data-tool="' + i + '"]');
    const at = async (id, value) => {
      await $('#' + id).fill(String(value));
      await $('#' + id).press('Tab');
    };
    const pick = (id, v) => $('#' + id).selectOption(String(v));
    const noOverflow = async () =>
      assert(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth));
    await wait();
    const original = await read();
    await tab('Score');
    await $('[data-head]').first().waitFor();
    await shot('piano');
    const line = $('#inkCursor');
    await click('#play');
    await $('#peak').filter({ hasText: 'Live' }).waitFor({ timeout: 35000 });
    const before = await line.getAttribute('transform');
    await page.waitForTimeout(350);
    assert.notEqual(before, await line.getAttribute('transform'));
    await click('#stop');
    await click('#nextPage');
    await click('#prevPage');
    await $('[data-head="0"]').first().click();
    assert.equal(await $('[data-tab="Piano roll"]').getAttribute('aria-pressed'), 'true');
    assert.equal(await $('[data-n="0"]').evaluate((el) => el.classList.contains('active')), true);
    console.log('PASS score playback, paging and exact note focus');
    await click('#home');
    await tab('Write');
    await tool(3);
    await pick('rootNote', 2);
    await pick('tonality', 'minor');
    await click('#writeKey');
    assert.deepEqual((await saved()).keys, [{ bar: 1, tonic: 2, mode: 'minor' }]);
    await at('writeBar', 5);
    await at('conductorBpm', 120);
    await at('meterTop', 5);
    await pick('meterBase', 4);
    await pick('tempoShape', 1);
    await click('#writeTempo');
    const timed = await saved();
    assert.deepEqual(timed.conductor, [{ bar: 5, bpm: 120, beats: 5, unit: 4, ramp: true }]);
    assert.deepEqual(timed.tracks, original.tracks);
    await shot('conductor');
    await at('writeBar', 1);
    await tool(0);
    await pick('progression', '1564');
    await pick('quality', 'min7');
    await pick('inversion', 1);
    await $('#replaceChords').check();
    await shot('harmony');
    await click('#writeChords');
    const withChords = await saved();
    assert.deepEqual(
      withChords.tracks[0].notes.filter((n) => n.start === 0).map((n) => n.pitch),
      [53, 57, 60, 62],
    );
    assert.deepEqual(
      withChords.tracks[0].notes.filter((n) => n.start >= 7680),
      original.tracks[0].notes.filter((n) => n.start >= 7680),
    );
    assert.deepEqual(withChords.tracks.slice(1), original.tracks.slice(1));
    await tab('Score');
    await shot('chords');
    await tab('Write');
    await tool(2);
    await at('through', 4);
    await click('[data-amount="16,9"]');
    await click('#applyFeel');
    const first = (await saved()).tracks;
    assert.notDeepEqual(first[0].notes, withChords.tracks[0].notes);
    await click('#undo');
    assert.deepEqual((await saved()).tracks, withChords.tracks);
    await at('through', 4);
    await click('[data-amount="16,9"]');
    await click('#applyFeel');
    assert.deepEqual((await saved()).tracks, first);
    console.log(
      'PASS key, conductor, voiced chords, bounded track replacement and reproducible humanization',
    );
    await click('[data-select=drums]');
    await tool(1);
    await at('writeBar', 1);
    await pick('groove', 'shuffle');
    await click('[data-row="0"][data-step="3"]');
    await at('loops', 2);
    await $('#tomFill').check();
    await $('#replaceGroove').check();
    await $('#bankState').filter({ hasText: 'Keys ready' }).waitFor();
    await click('#auditionPattern');
    assert.equal(await $('#auditionPattern').getAttribute('aria-pressed'), 'true');
    await page.waitForTimeout(350);
    assert.equal(await $('#auditionPattern').getAttribute('aria-pressed'), 'true');
    assert.equal((await read()).revision, revision);
    await shot('drums');
    await click('#auditionPattern');
    assert.equal(await $('#auditionPattern').getAttribute('aria-pressed'), 'false');
    await click('#writeDrums');
    const withDrums = await saved();
    assert.deepEqual(withDrums.tracks.slice(0, 3), first.slice(0, 3));
    const drums = withDrums.tracks[3].notes;
    assert(drums.some((n) => n.start === 399 && n.pitch === 36));
    assert(drums.some((n) => n.start === 3759 && n.pitch === 45));
    await tool(4);
    await $('#sectionName').fill('Prelude');
    await click('#writeSection');
    await saved();
    await at('writeBar', 5);
    await $('#sectionName').fill('Reprise');
    await click('#writeSection');
    await saved();
    await shot('sections');
    await click('#repeatSection');
    const longer = await saved();
    assert.equal(longer.bars, 12);
    assert.equal(longer.sections.at(-1).bar, 9);
    assert(longer.tracks.every((t, i) => t.notes.length > withDrums.tracks[i].notes.length));
    await click('#undo');
    assert.deepEqual((await saved()).tracks, withDrums.tracks);
    console.log('PASS drum steps, swing, fill, section repeat and undo');
    await page.setViewportSize({ width: 390, height: 860 });
    await click('[data-select=piano]');
    await tab('Score');
    await noOverflow();
    await shot('score-mobile');
    await tab('Write');
    for (const t of [0, 2, 3, 4, 1]) {
      if (t === 1) await click('[data-select=drums]');
      await tool(t);
      await noOverflow();
    }
    await shot('drums-mobile');
    assert.deepEqual(errors, []);
    console.log('PASS all mobile tools and notation');
  } catch (e) {
    if (page) {
      console.error(
        await $('#message')
          .textContent({ timeout: 500 })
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
