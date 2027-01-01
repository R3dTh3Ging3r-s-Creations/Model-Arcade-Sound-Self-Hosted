// Run with CHROME_BIN and playwright-core. Every revision belongs to a disposable account.
const assert = require('node:assert/strict');
const { chromium } = require('playwright-core');
const { spawn } = require('node:child_process');
const { mkdtempSync, rmSync } = require('node:fs');
const { tmpdir } = require('node:os');
const { join } = require('node:path');
const { once } = require('node:events');
const tmp = mkdtempSync(join(tmpdir(), 'composer-audition-'));
const server = spawn(
  'python3',
  [
    '-B',
    '-c',
    `
import json,secrets,sys
from pathlib import Path
from studio.http import make_server
from studio.library import Library
from studio.composer import command
db=Path(sys.argv[1])/'studio.sqlite'
token=secrets.token_urlsafe(32)
server=make_server(0,db,lambda:{token:('artist',{'read','submit'})})
store=Library(db)
s=command(store,'artist','Studio',dict(action='create',template='quartet',title='Lanterns at Low Tide'))
s=command(store,'artist','Studio',dict(action='edit',project_id=s['project_id'],revision=1,
  settings=dict(bars=32,conductor=[dict(bar=5,bpm=115,beats=5,unit=8,ramp=True)])))
print(json.dumps([server.server_port,token,s['project_id']]),flush=True)
server.serve_forever()
`,
    tmp,
  ],
  { stdio: ['ignore', 'pipe', 'inherit'] },
);
(async () => {
  let browser;
  try {
    const [port, token, project_id] = JSON.parse(
      (
        await Promise.race([
          once(server.stdout, 'data'),
          once(server, 'exit').then(() => {
            throw Error('Fixture exited');
          }),
        ])
      )[0].toString(),
    );
    const origin = 'http://127.0.0.1:' + port;
    browser = await chromium.launch({ executablePath: process.env.CHROME_BIN });
    const page = await browser.newPage({ viewport: { width: 1440, height: 960 } });
    const $ = (s) => page.locator('#composer').locator(s);
    const submit = () => $('#dialogBody button.primary').click();
    const revision = (v) =>
      $('#revision')
        .filter({ hasText: 'v' + v })
        .waitFor();
    const errors = [];
    page.on('pageerror', (e) => errors.push(e.message));
    async function api(action = 'get', params = {}) {
      const response = await page.request.post(origin + '/api/composer', {
        headers: { Authorization: 'Bearer ' + token },
        data: { action, project_id, ...params },
      });
      assert.equal(response.status(), 200);
      return response.json();
    }
    const shot = async (name) => {
      if (process.env.STUDIO_UI_SHOTS)
        await page.screenshot({ path: join(process.env.STUDIO_UI_SHOTS, 'audition-' + name + '.png') });
    };

    // Observe genuine Web Audio buffer starts and their downstream gain controls.
    await page.addInitScript(() => {
      window.pairs = [];
      const start = AudioBufferSourceNode.prototype.start;
      const connect = AudioBufferSourceNode.prototype.connect;
      AudioBufferSourceNode.prototype.connect = function (to, ...args) {
        this.downstream = to;
        return connect.call(this, to, ...args);
      };
      AudioBufferSourceNode.prototype.start = function (at, offset, ...args) {
        if (this.downstream?.gain) window.pairs.push({ src: this, at, offset });
        return start.call(this, at, offset, ...args);
      };
    });
    const nodes = () =>
      page.evaluate(() =>
        window.pairs.map(({ src, at, offset }) => ({
          at,
          offset,
          gain: src.downstream.gain.value,
          loop: src.loop,
          seconds: src.buffer.duration,
        })),
      );
    const requests = [];
    page.on('request', (request) => {
      if (request.url() !== origin + '/api/composer' || request.method() !== 'POST') return;
      const data = request.postDataJSON();
      if (data.action === 'render' && 'start_tick' in data) requests.push(data);
    });
    await page.goto(origin + '/#pages/create-studio');
    await page.locator('#token').evaluate((el, v) => {
      el.value = v;
      el.dispatchEvent(new Event('input'));
    }, token);
    await page.click('#composer-tab');
    await revision(2);
    await $('[data-select=cello]').click();
    await $('#perform').click();
    await $('#phraseRange [name=start]').fill('1915');
    await $('#phraseRange [name=end]').fill('3840');
    await $('#select-technique').selectOption('pizzicato');
    await $('#ramp').check();
    await $('[name=low]').fill('38');
    await $('[name=high]').fill('62');
    await submit();
    await revision(3);
    const before = await api();
    const au = (name) => $('#au' + name);
    const field = (name) => $('#auRange input[name="' + name + '"]');
    const ready = () => $('#auPlay:enabled').waitFor();
    const play = async () => {
      await au('Play').click();
      await au('Play').filter({ hasText: 'Pause' }).waitFor({ timeout: 60000 });
    };
    await $('#audition').click();
    await ready();
    assert.equal(await field('start').inputValue(), '1915');
    assert.equal(await field('end').inputValue(), '3840');
    assert.equal(await au('History').inputValue(), '2');
    await field('last').fill('32');
    assert(await au('Play').isDisabled());
    await au('Here').click();
    assert.equal(await field('start').inputValue(), '0');
    await au('Phrase').click();
    assert.equal(await field('start').inputValue(), '1915');
    await au('Loop').click();
    await play();
    const assertRender = (i, solo) => {
      const body = {
        action: 'render',
        project_id,
        revision: 3,
        track_id: 'cello',
        start_tick: 1915,
        end_tick: 3840,
        solo,
      };
      assert.deepEqual(requests[i], body);
      assert.deepEqual(requests[i + 1], { ...body, source_revision: 2 });
    };
    assertRender(0, false);
    const [b, a] = await nodes();
    assert.equal(a.at, b.at);
    assert(a.loop && b.loop);
    assert.equal(a.seconds, b.seconds);
    assert(a.seconds > 2 && a.seconds < 3);
    assert.equal(a.gain, 0);
    assert(b.gain > 0);
    await page.keyboard.press('a');
    assert.equal(await au('A').getAttribute('aria-pressed'), 'true');
    await page.keyboard.press('b');
    assert.equal(await au('B').getAttribute('aria-pressed'), 'true');
    await au('A').click();
    await page.waitForTimeout(100);
    const [silent, earlier] = await nodes();
    assert(silent.gain < 1e-4);
    assert(earlier.gain > 0);
    await shot('mix');
    await page.waitForTimeout(a.seconds * 1000);
    assert.equal((await nodes()).length, 2);
    assert.match(await au('Play').textContent(), /Pause/);
    await au('Play').click();
    await play();
    assert.equal(await au('A').getAttribute('aria-pressed'), 'true');
    assert.equal(requests.length, 2);
    await au('Stop').click();
    await au('Solo').click();
    await play();
    assertRender(2, true);
    assert.match((await au('A').textContent()) + (await au('B').textContent()), /-\d+\.\d dB/);
    await au('Match').uncheck();
    assert.match(await au('A').textContent(), /0\.0 dB/);
    assert.match(await au('B').textContent(), /0\.0 dB/);
    await au('Match').check();
    await page.setViewportSize({ width: 390, height: 844 });
    await shot('phone');
    for (const width of [390, 320]) {
      await page.setViewportSize({ width, height: 760 });
      assert(await $('#dialog').evaluate((d) => d.scrollWidth <= d.clientWidth));
      assert(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth));
    }
    await au('Stop').click();
    await au('History').selectOption('');
    await play();
    assert.equal(requests.length, 4);
    await au('Loop').click();
    const count = (await nodes()).length;
    await au('Seek').evaluate((el) => {
      for (const fraction of [0.1, 0.3, 0.6, 0.8]) {
        el.value = +el.max * fraction;
        el.dispatchEvent(new Event('input'));
      }
      el.dispatchEvent(new Event('change'));
    });
    const scrubbed = await nodes();
    assert.equal(scrubbed.length, count + 1);
    assert(Math.abs(scrubbed.at(-1).offset - a.seconds * 0.8) < 0.001);
    await au('Play')
      .filter({ hasText: /^Play$/ })
      .waitFor({ timeout: 5000 });
    assert.equal(await au('Seek').inputValue(), '0');
    await au('History').selectOption('1');
    const url = origin + '/api/composer';
    await page.route(url, (r) => r.fulfill({ status: 404, json: { error: 'Part unavailable.' } }), {
      times: 1,
    });
    await au('Play').click();
    await $('#auStatus[data-warning]').filter({ hasText: 'unavailable in v1' }).waitFor();
    assert.equal(await au('History').inputValue(), '');
    await play();
    assert.equal(requests.length, 5);
    await $('#dismiss').click();
    assert.deepEqual(await api(), before);
    console.log(
      'PASS mix and solo WAVs, synchronized A/B, loop, pause, seek, natural end, missing part, reuse, phone and no score mutations',
    );
    await page.setViewportSize({ width: 1440, height: 960 });
    await $('#audition').click();
    await ready();
    await page.route(
      url,
      (r) => r.fulfill({ status: 429, json: { error: 'Another render is in progress.' } }),
      { times: 1 },
    );
    await au('Play').click();
    await $('#auStatus[data-warning]').waitFor();
    await ready();
    const starts = (await nodes()).length;
    let unblock;
    const pending = new Promise((resolve) => {
      unblock = resolve;
    });
    let running;
    const seen = new Promise((resolve) => {
      running = resolve;
    });
    await page.route(
      url,
      async (r) => {
        running();
        await pending;
        await r.continue();
      },
      { times: 1 },
    );
    await au('Play').click();
    await seen;
    await page.keyboard.press('Escape');
    await $('#auditionPanel').waitFor({ state: 'detached' });
    const response = page.waitForResponse((r) => r.url() === url);
    unblock();
    await (await response).finished();
    assert.equal((await nodes()).length, starts);
    assert.deepEqual(await api(), before);
    await api('edit', { revision: 3, settings: { title: 'A newer revision' } });
    await $('#audition').click();
    await au('Reload').waitFor();
    assert(await au('Play').isDisabled());
    await au('Reload').click();
    await revision(4);
    // The saved edit and previous version play together without revisiting the toolbar.
    await $('[data-select=cello]').click();
    await $('#perform').click();
    await $('#phraseRange [name=last]').fill('32');
    await $('#select-technique').selectOption('natural');
    assert(await $('#applyCompare').isDisabled());
    await $('#phraseRange [name=start]').fill('1915');
    await $('#phraseRange [name=end]').fill('3840');
    assert(await $('#gestureChart path').getAttribute('d'));
    assert(await $('#applyCompare').isEnabled());
    await $('#applyCompare').click();
    await revision(5);
    await au('Play').filter({ hasText: 'Pause' }).waitFor({ timeout: 60000 });
    assert.equal(await au('History').inputValue(), '4');
    assert.equal(await field('start').inputValue(), '1915');
    assert.equal(await field('end').inputValue(), '3840');
    assert.equal(requests.at(-1).source_revision, 4);
    await $('#dismiss').click();
    await $('#undo').click();
    await revision(6);
    assert.deepEqual((await api()).tracks, before.tracks);
    assert.deepEqual(errors, []);
    console.log('PASS Apply & compare, exact selection and undo');
    console.log('PASS error recovery, closed-dialog cancellation and stale-revision guard');
  } finally {
    await browser?.close();
    server.kill();
    rmSync(tmp, { recursive: true, force: true });
  }
})().catch((err) => {
  console.error(err);
  process.exitCode = 1;
});
