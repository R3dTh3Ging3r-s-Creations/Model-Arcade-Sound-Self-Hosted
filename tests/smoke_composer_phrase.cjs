// Run with CHROME_BIN and playwright-core. Every revision belongs to a disposable account.
const assert = require('node:assert/strict');
const { chromium } = require('playwright-core');
const { spawn } = require('node:child_process');
const { mkdtempSync, rmSync } = require('node:fs');
const { tmpdir } = require('node:os');
const { join } = require('node:path');
const { once } = require('node:events');
const tmp = mkdtempSync(join(tmpdir(), 'composer-phrase-'));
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
s=command(store,'artist','Studio',dict(action='create',template='quartet',title='Anticipated downbeats'))
# The opening attack is nine ticks early. The next phrase starts five ticks early.
notes=[dict(pitch=p,start=t,length=180,velocity=78,articulation='tenuto')
       for p,t in [(67,25915),(78,23031),(76,23512),(74,23750),(73,24243),(69,24471),(66,25194)]]
s=command(store,'artist','Studio',dict(action='edit',project_id=s['project_id'],revision=1,
  settings=dict(bars=20,beats=6,unit=8,sections=[dict(bar=17,name='Reply')],
    conductor=[dict(bar=19,bpm=94,beats=5,unit=8,ramp=False)]),
  track_id='cello',track=dict(notes=notes,articulation='legato')))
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
    const input = (name) => $('#phraseRange input[name="' + name + '"]');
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
        await page.screenshot({ path: join(process.env.STUDIO_UI_SHOTS, 'phrase-' + name + '.png') });
    };
    await page.goto(origin + '/#pages/create-studio');
    await page.locator('#token').evaluate((el, v) => {
      el.value = v;
      el.dispatchEvent(new Event('input'));
    }, token);
    await page.click('#composer-tab');
    await revision(2);
    const original = await api();
    await $('[data-select=cello]').click();
    await $('#jumpSection').selectOption('17');
    assert.match(await $('#trackOverrides').textContent(), /7 notes override/);
    await $('#perform').click();
    await input('last').fill('18');
    assert.equal(await input('start').inputValue(), '23040');
    assert.equal(await input('end').inputValue(), '25920');
    assert.match(await $('#gestureSummary').textContent(), /6 attacks selected · 6 overrides/);
    assert.match(await $('#gestureEdges').textContent(), /E5.*23512[\s\S]*G4.*25915/);
    assert.match(await $('#gestureOutside').textContent(), /F♯5.*23031/);
    await shot('bars');
    await $('#select-technique').selectOption('accent');
    await submit();
    await revision(3);
    const cello = (s) => s.tracks.find((t) => t.id === 'cello');
    const notes = (s) => cello(s).notes;
    assert.deepEqual(
      notes(await api())
        .filter((n) => n.articulation === 'tenuto')
        .map((n) => n.start),
      [23031],
    );
    await $('#undo').click();
    await revision(4);
    await $('#perform').click();
    await input('start').fill('23031');
    await input('last').fill('19');
    assert.equal(await input('end').inputValue(), '27120'); // The new 5/8 bar adds 1,200 ticks.
    assert.equal(await input('start').inputValue(), '23031');
    await $('#select-technique').selectOption('inherit');
    assert(await $('#dialogBody button.primary').isEnabled());
    await input('end').fill('23031');
    assert(await $('#dialogBody button.primary').isDisabled());
    await input('end').fill('25915');
    assert.equal(await input('first').inputValue(), '16');
    assert.equal(await input('last').inputValue(), '18');
    assert.match(await $('#gestureEdges').textContent(), /F♯5.*23031[\s\S]*F♯4.*25194/);
    await $('#select-pitch').selectOption('78');
    assert.match(await $('#gestureSummary').textContent(), /1 attack selected · 1 override/);
    await $('#select-pitch').selectOption('all');
    assert.match(await $('#gestureOutside').textContent(), /G4.*25915.*Follow track.*Legato/);
    assert.match(await $('#gestureHint').textContent(), /fast preview.*Play part.*Hear master/);
    await $('#ramp').check();
    await page.setViewportSize({ width: 320, height: 640 });
    assert(await $('#dialog').evaluate((el) => el.scrollWidth <= el.clientWidth));
    await page.setViewportSize({ width: 390, height: 844 });
    assert(await $('#dialog').evaluate((el) => el.scrollWidth <= el.clientWidth));
    await shot('ticks');
    await submit();
    await revision(5);
    const edited = await api();
    assert.deepEqual(
      notes(edited)
        .filter((n) => n.articulation)
        .map((n) => n.start),
      [25915],
    );
    assert.equal(notes(edited).find((n) => n.start === 23031).velocity, 68);
    assert.equal(notes(edited).find((n) => n.start === 25194).velocity, 106);
    assert.deepEqual(
      edited.tracks.filter((t) => t.id !== 'cello'),
      original.tracks.filter((t) => t.id !== 'cello'),
    );
    await $('#undo').click();
    await revision(6);
    assert.deepEqual((await api()).tracks, original.tracks);
    await $('#perform').click();
    await input('start').fill('23031');
    await input('end').fill('25915');
    await $('#select-pitch').selectOption('78');
    await $('#select-phrasing').selectOption('bow');
    assert(await $('#select-pitch').isDisabled());
    assert(await $('#dialogBody button.primary').isDisabled()); // Tenuto override
    await $('#select-technique').selectOption('natural');
    await $('#swell').check();
    await $('[name=peak]').fill('94');
    assert(await $('#dialog').evaluate((el) => el.scrollWidth <= el.clientWidth));
    await submit();
    await revision(7);
    const bow = cello(await api());
    assert(bow.expression.some(({ value }) => value === 94));
    assert.deepEqual(bow.notes[0], notes(original)[0]); // Excluded attack
    await $('#undo').click();
    await revision(8);
    assert.deepEqual((await api()).tracks, original.tracks);
    const replay = await api('perform', {
      revision: 8,
      track_id: 'cello',
      start: 23031,
      end: 25915,
      articulation: 'inherit',
      velocity_start: 68,
      velocity_end: 106,
    });
    assert.deepEqual(replay.tracks, edited.tracks);
    assert.deepEqual(errors, []);
    console.log(
      'PASS whole bars, exact half-open ticks, early attacks, pitch filter, overrides, ramp, undo and mobile width.',
    );
  } finally {
    await browser?.close();
    server.kill();
    rmSync(tmp, { recursive: true, force: true });
  }
})().catch((err) => {
  console.error(err);
  process.exitCode = 1;
});
