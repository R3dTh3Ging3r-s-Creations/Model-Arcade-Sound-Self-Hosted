// From the checkout root, with playwright-core available to Node and CHROME_BIN set.
const { chromium } = require('playwright-core');
const { spawn, execFileSync } = require('node:child_process');
const { mkdtempSync, rmSync, readFileSync } = require('node:fs');
const { createHash } = require('node:crypto');
const { tmpdir } = require('node:os');
const { join } = require('node:path');
const { once } = require('node:events');
const assert = require('node:assert/strict');
const tmp = mkdtempSync(join(tmpdir(), 'workspaces-'));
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
import math,wave,struct
with wave.open(str(db.parent/'sample.wav'),'wb') as sample:
    sample.setparams((2,2,44100,0,'NONE','NONE'))
    sample.writeframes(b''.join(struct.pack('<h', round(math.sin(i*2*math.pi*440/44100)*3500))*2 for i in range(44100))*6)
keys=IntegrationKeys(str(db.with_suffix(".keys")),owner_eligible=lambda owner:owner=='musician')
key=keys.issue('musician','Composer test',ttl_seconds=300,scopes={'composer:write','artifact:download','library:write'})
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
      args: [
        '--disable-dev-shm-usage',
        '--use-fake-ui-for-media-stream',
        '--use-fake-device-for-media-stream',
        '--use-file-for-fake-audio-capture=' + join(tmp, 'sample.wav'),
      ],
    });
    page = await browser.newPage({ viewport: { width: 1440, height: 960 } });
    page.setDefaultTimeout(22000);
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
    await page.goto(origin + '/#pages/create-studio');
    await page.locator('#token').evaluate((el, token) => {
      el.value = token;
      el.dispatchEvent(new Event('input'));
    }, token);
    const waitText = (id, pattern) =>
      $('#' + id)
        .filter({ hasText: pattern })
        .waitFor();
    const open = async (tab, id) => {
      await page.click('#' + tab + '-tab');
      await $('#' + id).waitFor();
      assert.equal(await page.getAttribute('#' + tab + '-tab', 'aria-current'), 'page');
    };
    await open('composer', 'sample');
    await $('#sample').click();
    await revision(1);
    const { project_id } = mcp('list').projects[0];
    const current = () => mcp('get', { project_id });
    const original = current();
    const digest = (path) => createHash('sha256').update(readFileSync(path)).digest('hex');
    const stem = (revision) =>
      mcp('render', { project_id, revision, track_id: original.tracks[0].id }).sha256;
    const piano = stem(1);
    await open('audio-editor', 'aeChoose');
    await $('#aeImport').setInputFiles(join(tmp, 'sample.wav'));
    await revision(2);
    await $('#aeSave').waitFor();
    await waitText('aeStatus', /Source/);
    await $('#aeIn').fill('100');
    await $('#aeOut').fill('5800');
    await $('#aePitch').fill('100');
    await $('#aeFadeOut').fill('150');
    await $('#aeHum').selectOption('60');
    await $('#aeListen').click();
    await $('#aeListen[aria-pressed=true]').waitFor();
    await $('#aeListen').click();
    await $('#aeSave').click();
    await revision(3);
    const clip = current().tracks.at(-1).clips[0];
    assert.equal(clip.processing.pitch_cents, 100);
    assert.equal(clip.offset_ms, 100);
    assert.equal(clip.duration_ms, 5700);
    const source = mcp('source', { take_id: clip.take_id });
    assert.equal(source.sha256, digest(join(tmp, 'sample.wav')));
    assert.notEqual(mcp('preview_clip', { clip }).sha256, source.sha256);
    await waitText('aeStatus', /Source/);
    await shot('workspace-editor');
    console.log('PASS multi-chunk upload, source identity, trim, audition and pitch edit');
    await $('#aeRecord').click();
    await $('#aeRecord[aria-pressed=true]').waitFor();
    await page.waitForTimeout(1150);
    await $('#aeRecord').click();
    await $('#aeKeep').waitFor();
    page.once('dialog', (dialog) => dialog.dismiss());
    await page.click('#production-tab');
    assert.ok(await $('#aeKeep').isVisible());
    await $('#undo').click();
    await waitText('message', /Keep or discard/);
    assert.equal(current().revision, 3);
    await $('#aeTitle').fill('Copper keys');
    await $('#aeKeep').click();
    await revision(4);
    await open('sound-library', 'hubList');
    await $('[data-collection="recording"]').click();
    await waitText('hubList', /Copper keys/);
    await $('#hubSearch').fill('copper');
    assert.equal(await $('#hubList .asset').count(), 1);
    await $('#hubList [data-action=edit]').click();
    await $('#aeClip').waitFor();
    assert.equal(current().revision, 4);
    await page.click('#production-tab');
    await page.waitForSelector('#suiteProject');
    assert.match(await page.textContent('#suiteProject'), /Lanterns.+v4/);
    await shot('workspace-production');
    console.log('PASS microphone stream, discard guard, Library and Production project');
    await open('mix-master', 'masterEnabled');
    await $('#masterEnabled').click();
    await revision(5);
    await $('#masterMeasure').click();
    const level = $('[data-level="integrated_lufs"]');
    await level.filter({ hasText: /\d/ }).waitFor();
    const state = { project_id, revision: 5 };
    const measures = mcp('analyze', state);
    assert.equal(await level.textContent(), measures.integrated_lufs.toFixed(1).replace('-', '−'));
    await $('[data-focus=piano]').click();
    assert.equal(await level.textContent(), measures.integrated_lufs.toFixed(1).replace('-', '−'));
    await shot('workspace-mix');
    await $('#masterSave').click();
    await $('#dialogBody input[name=name]').fill('Warm stereo');
    await $('#dialogBody button.primary').click();
    await waitText('message', /Saved preset/);
    await $('#masterKeep').click();
    await waitText('message', /in Library/);
    const master = mcp('keep_mix', state);
    assert.ok(master.existing);
    const print = mcp('render', state);
    assert.equal(mcp('source', { take_id: master.take_id }).sha256, print.sha256);
    assert.notEqual(mcp('render', { ...state, bypass_master: true }).sha256, print.sha256);
    const download = page.waitForEvent('download');
    await $('#masterDownload').click();
    assert.equal(digest(await (await download).path()), print.sha256);
    assert.equal(piano, stem(5));
    assert.deepEqual(current().tracks.slice(0, 4), original.tracks);
    console.log(
      'PASS browser, MCP and Library print identity, bypass and untouched instrumental parts',
      measures,
    );
    mcp('edit', { ...state, settings: { mastering: { enabled: false, target_lufs: -18, compression: 0 } } });
    await open('sound-library', 'hubList');
    await revision(6);
    await $('[data-collection="presets"]').click();
    await waitText('hubList', /Warm stereo/);
    await $('[data-action="apply"]').click();
    await $('#dialogBody button.primary').click();
    await revision(7);
    assert.equal(mcp('render', { project_id, revision: 7 }).sha256, print.sha256);
    await $('[data-collection="audio"]').click();
    await shot('workspace-library');
    await $('#hubSort').selectOption('short');
    assert.equal(await $('#hubList .asset b').first().textContent(), 'Copper keys');
    await $('#hubSort').selectOption('long');
    assert.match(await $('#hubList .asset b').first().textContent(), /Mix v5/);
    await $('#hubSort').selectOption('');
    await page.click('#production-tab');
    await page.click('#takes-link');
    await page
      .locator('#jobs')
      .getByRole('button', { name: 'Open in Audio Editor', exact: true })
      .first()
      .click();
    await $('#aeClip').waitFor();
    await revision(8);
    assert.equal(
      current().tracks.at(-1).clips[0].take_id,
      mcp('list').assets.find((t) => t.title === 'Guide audio').take_id,
    );
    assert.deepEqual(current().tracks.slice(0, 4), original.tracks);
    console.log('PASS original take handed from Production Studio to the same song');
    await page.setViewportSize({ width: 390, height: 844 });
    for (const [tab, id] of [
      ['sound-library', 'hubList'],
      ['audio-editor', 'aeChoose'],
      ['mix-master', 'masterEnabled'],
    ]) {
      await open(tab, id);
      await shot('mobile-' + tab);
      assert.ok(
        await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1),
        tab + ' overflow',
      );
    }
    await $('#mixJump').selectOption('6');
    assert(await $('.mixers').evaluate((e) => e.scrollLeft > 0));
    const guide = current().tracks.at(-1);
    await $('button[data-focus="' + guide.id + '"]').click();
    assert.equal(await $('#select-instrument').inputValue(), 'audio');
    const prior = current().tracks;
    await $('[data-channel=piano] [data-mix=mute]').click();
    await revision(9);
    assert.equal(current().tracks[0].mute, true);
    await $('[data-channel=cello] [data-mix=solo]').click();
    await revision(10);
    assert.equal(current().tracks[1].solo, true);
    assert.deepEqual(current().tracks.slice(2), prior.slice(2));
    await $('#undo').click();
    await revision(11);
    await $('#undo').click();
    await revision(12);
    assert.deepEqual(current().tracks, prior);
    console.log('PASS Library sort, mixer inspection, mute/solo and undo');
    assert.deepEqual(errors, []);
    await page.locator('#token').evaluate((el) => {
      el.value = '';
      el.dispatchEvent(new Event('input'));
    });
    assert.equal(await $('#revision').textContent(), '');
    console.log('PASS saved preset across clients, mobile widths and sign out');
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
