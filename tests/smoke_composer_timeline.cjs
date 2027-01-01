// Run in the checkout with playwright-core in NODE_PATH and CHROME_BIN configured.
const { chromium } = require('playwright-core');
const { spawn } = require('node:child_process');
const { mkdtempSync, rmSync } = require('node:fs');
const { tmpdir } = require('node:os');
const { join } = require('node:path');
const { once } = require('node:events');
const assert = require('node:assert/strict');
const tmp = mkdtempSync(join(tmpdir(), 'composer-timeline-'));
const fixture = spawn(
  'python3',
  [
    '-B',
    '-c',
    `
import json, sys, secrets
from pathlib import Path
from studio.http import make_server, run_one
from studio.library import Library
from studio.composer import command
db=Path(sys.argv[1])/'catalog.sqlite'
token=secrets.token_urlsafe(32)
server=make_server(0,db,lambda:{token:('artist',{'read','submit'})})
store=Library(db)
job=store.submit('artist','take',dict(model='fixture',kind='music',duration=2,prompt='Waveform'))
assert run_one(db)
store.keep('artist',job['id'],dict(title='Guide audio'))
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
        path: join(process.env.STUDIO_UI_SHOTS, 'timeline-' + name + '.png'),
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
    // Observe the short metronome buffers on the browser's actual audio clock.
    await page.addInitScript(() => {
      const start = AudioBufferSourceNode.prototype.start;
      window.beats = [];
      AudioBufferSourceNode.prototype.start = function (...args) {
        if (Math.abs(this.buffer?.duration - 0.04) < 0.0001) window.beats.push(args[0]);
        return start.apply(this, args);
      };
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
    const original = await read();
    const saved = async () => {
      revision++;
      await wait();
      const current = await read();
      assert.equal(current.revision, revision);
      assert.deepEqual(current.tracks.slice(1), original.tracks.slice(1));
      return current.tracks[0];
    };
    const submit = () => $('#dialogBody button.primary').click();
    const tab = (name) => $('[data-tab="' + name + '"]').click();
    const drag = async (selector, dx, dy = 0, from = 0.5) => {
      const el = $(selector);
      await el.scrollIntoViewIfNeeded();
      const box = await el.boundingBox();
      const x = box.x + box.width * from,
        y = box.y + box.height * 0.5;
      await page.mouse.move(x, y);
      await page.mouse.down();
      await page.mouse.move(x + dx, y + dy, { steps: 5 });
      await page.mouse.up();
    };
    await wait();
    await tab('Regions');
    await $('#markRegion').click();
    await $('#dialogBody input[name=name]').fill('Theme');
    await submit();
    const marked = await saved();
    assert.equal(marked.regions.length, 2);
    assert.deepEqual(marked.notes, original.tracks[0].notes);
    await $('[data-region-repeat="0"]').click();
    await submit();
    const repeated = await saved();
    assert.equal(repeated.regions.length, 3);
    assert.equal(repeated.regions.at(-1).start, 15360);
    assert.equal(
      repeated.notes.length,
      marked.notes.length + marked.notes.filter((n) => n.start < 1920).length,
    );
    const last = '[data-id="piano"] [data-rg-midi="2"]';
    const w = (await $(last).boundingBox()).width;
    await drag(last + ' [data-edge="right"]', -w * 0.5);
    const resized = await saved();
    assert.equal(resized.regions.at(-1).length, 960);
    await drag(last, w * 0.25);
    const moved = await saved();
    assert.equal(moved.regions.at(-1).start, 15840);
    await $('#keepPass').click();
    await submit();
    assert.deepEqual((await saved()).takes[0].notes, moved.notes);
    await $('#recordMode').click();
    await $('#recordType').selectOption('punch');
    await $('#punchBars [name=from]').fill('2');
    await $('#punchBars [name=through]').fill('2');
    await submit();
    await shot('regions');
    await $('#record').click();
    await $('#message').filter({ hasText: 'Recording MIDI' }).waitFor({ timeout: 30000 });
    await page.keyboard.down('w');
    await page.waitForTimeout(220);
    await page.keyboard.up('w');
    await $('#stop').click();
    const punched = await saved();
    assert.equal(punched.takes.length, 2);
    assert.equal(punched.takes[1].start, 1920);
    assert.equal(punched.takes[1].notes[0].pitch, 49);
    assert.ok(punched.takes[1].length <= 1920);
    await $('[data-use="0"]').click();
    assert.deepEqual((await saved()).notes, moved.notes);
    await $('[data-layer="1"]').click();
    assert.deepEqual((await saved()).notes, [...moved.notes, ...punched.takes[1].notes]);
    await $('#record').click();
    await $('#message').filter({ hasText: 'Recording MIDI' }).waitFor();
    await page.keyboard.down('u');
    const completed = await saved();
    await page.keyboard.up('u');
    const lastPass = completed.takes.at(-1);
    assert.equal(lastPass.start, 1920);
    assert.equal(lastPass.length, 1920);
    assert.equal(lastPass.notes[0].start + lastPass.notes[0].length, 3840);
    assert.deepEqual(
      completed.notes.filter((n) => n.start >= 3840),
      moved.notes.filter((n) => n.start >= 3840),
    );
    await $('#home').click();
    await tab('Clips');
    await $('#addClip').click();
    await submit();
    const firstClip = (await saved()).clips[0];
    assert.equal(firstClip.duration_ms, 2000);
    await $('#sourceRange').waitFor();
    const wave = (await $('#clipWave').boundingBox()).width;
    await drag('#sourceRange [data-edge=left]', wave * 0.25);
    const trimmed = (await saved()).clips[0];
    assert.ok(Math.abs(trimmed.offset_ms - 500) < 8);
    assert.equal(trimmed.duration_ms + trimmed.offset_ms, 2000);
    assert.equal(trimmed.start, 0);
    await drag('#sourceRange', -wave * 0.1);
    const shifted = (await saved()).clips[0];
    assert.equal(shifted.duration_ms, trimmed.duration_ms);
    assert.ok(Math.abs(shifted.offset_ms - 300) < 8);
    await shot('wave');
    await $('#clipRepeat').click();
    await submit();
    const audio = await saved();
    assert.equal(audio.clips.length, 2);
    assert.equal(audio.clips[1].start, Math.round(trimmed.duration_ms * 0.768));
    await $('#sourceRange').click();
    await $('#clipSplit').click();
    const split = await saved();
    assert.equal(split.clips.length, 3);
    assert.equal(split.clips[0].duration_ms + split.clips[1].duration_ms, shifted.duration_ms);
    await $('#home').click();
    await tab('Automation');
    const graph = await $('#volumeCurve').boundingBox();
    await page.mouse.click(graph.x + graph.width * 0.25, graph.y + graph.height * 0.3);
    const firstPoint = (await saved()).automation[0];
    await drag('[data-node="0"]', graph.width * 0.3, graph.height * 0.2);
    const movedPoint = (await saved()).automation[0];
    assert.ok(movedPoint.tick > firstPoint.tick && movedPoint.db < firstPoint.db);
    await $('#newPoint').click();
    await $('#dialogBody [name=tick]').fill('0');
    await submit();
    assert.equal((await saved()).automation.length, 2);
    await shot('automation');
    await $('[data-node="1"]').click({ button: 'right' });
    assert.deepEqual((await saved()).automation, [{ tick: 0, db: 0 }]);
    await $('#newFade').click();
    await $('#dialogBody [name=end]').fill('13440');
    await submit();
    const faded = (await saved()).automation;
    assert.equal(faded[0].db, -24);
    assert.deepEqual(faded.at(-1), { tick: 13440, db: 0 });
    assert.ok(
      await $('.rg-points button').evaluateAll((els) =>
        els.every((el) => el.scrollWidth <= el.clientWidth + 1),
      ),
    );
    await shot('curve');
    await $('#layout').click();
    const [editor] = await Promise.all([page.waitForEvent('popup'), $('[data-detach=editorPanel]').click()]);
    const detached = editor.locator('#volumeCurve');
    await detached.waitFor();
    assert.ok((await detached.boundingBox()).height > 100);
    const selectedNode = await editor.locator('[data-node="10"]').boundingBox();
    const x = selectedNode.x + selectedNode.width / 2,
      y = selectedNode.y + selectedNode.height / 2;
    await editor.mouse.move(x, y);
    await editor.mouse.down();
    await editor.mouse.move(x, y - 18, { steps: 4 });
    await editor.mouse.up();
    assert.ok((await saved()).automation[10].db > faded[10].db);
    await editor.locator('[data-node="10"]').click({ button: 'right' });
    assert.equal((await saved()).automation.length, faded.length - 1);
    await editor.getByRole('button', { name: 'Dock Editor' }).click();
    await $('#volumeCurve').waitFor();
    await page.setViewportSize({ width: 390, height: 844 });
    for (const name of ['Regions', 'Clips', 'Automation']) {
      await tab(name);
      assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), name);
    }
    await shot('mobile');
    assert.deepEqual(errors, []);
    console.log(
      'PASS',
      revision,
      'revisions. Mark, repeat, resize, move, punch, takes, waveform and automation preserve the other tracks.',
    );

    // Extend the same score from another client, keeping the edits above.
    const changed = await page.request.post(origin + '/api/composer', {
      headers: { Authorization: 'Bearer ' + token },
      data: {
        action: 'edit',
        project_id: id,
        revision,
        settings: {
          bars: 128,
          conductor: [
            { bar: 3, bpm: 120, beats: 3, unit: 4, ramp: false },
            { bar: 5, bpm: 100, beats: 5, unit: 8, ramp: true },
            { bar: 9, bpm: 105, beats: 6, unit: 8, ramp: false },
            { bar: 21, bpm: 96, beats: 4, unit: 4, ramp: false },
            { bar: 101, bpm: 76, beats: 4, unit: 4, ramp: true },
          ],
          sections: [
            { bar: 1, name: 'Shore' },
            { bar: 3, name: 'Answer' },
            { bar: 101, name: 'Return' },
          ],
        },
      },
    });
    assert.equal(changed.status(), 200);
    revision++;
    await $('#reload').click();
    await wait();
    await tab('Piano roll');
    assert.match(await $('#timestamp').textContent(), /\/ 5:47/);
    await $('#jumpSection').selectOption('101');
    assert.equal(await $('#counter').textContent(), '101.01.000');
    assert.equal(await $('#tempoNow').textContent(), '76');
    assert(await $('#roll').evaluate((el) => el.scrollLeft > 5000));
    assert(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth));
    await shot('map-mobile');
    await page.setViewportSize({ width: 1440, height: 1000 });
    await $('#home').click();
    await $('[data-section="3"]').click();
    assert.equal(await $('#meterNow').textContent(), '3/4');
    if ((await $('#click').getAttribute('aria-pressed')) !== 'true') await $('#click').click();
    await $('#play').click();
    await $('#peak').filter({ hasText: 'Live' }).waitFor({ timeout: 36000 });
    await page.waitForFunction(() => window.beats.length >= 4);
    await $('#stop').click();
    const beats = await page.evaluate(() => window.beats);
    for (let i = 1; i < 4; i++) {
      // 120 to 100 BPM over six quarter notes.
      assert(Math.abs(beats[i] - beats[0] + 18 * Math.log1p(-i / 36)) < 0.0001);
    }
    await $('#recordMode').click();
    await $('#recordType').selectOption('punch');
    await $('#punchBars [name=from]').fill('5');
    await $('#punchBars [name=through]').fill('5');
    await submit();
    assert.equal(await $('#meterNow').textContent(), '5/8');
    await page.evaluate(() => (window.beats = []));
    await $('#record').click();
    await $('#message').filter({ hasText: 'Recording MIDI' }).waitFor();
    await page.keyboard.down('w');
    await page.waitForTimeout(180);
    await page.keyboard.up('w');
    await $('#stop').click();
    const take = (await saved()).takes.at(-1);
    assert.equal(take.start, 6720);
    assert.equal(take.notes[0].pitch, 49);
    const pulses = await page.evaluate(() => window.beats);
    assert(pulses.length >= 6);
    for (let i = 1; i < 6; i++) assert(Math.abs(pulses[i] - pulses[i - 1] - 0.3) < 0.0001);
    await tab('Regions');
    await $('#markRegion').click();
    await $('#dialogBody [name=from]').fill('4');
    await $('#dialogBody [name=count]').fill('2');
    await submit();
    const combined = await saved();
    assert(combined.regions.some((r) => r.start === 5280 && r.length === 2640));
    await shot('map');
    assert.deepEqual(errors, []);
    console.log(
      'PASS tempo ramps, mixed meters, section jumps beyond four minutes, count-in, punch and regions',
    );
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
