// Real sampler, disposable local Composer store. Needs the VSCO horn and Chromium.
const { chromium } = require('playwright-core');
const { spawn, execFileSync } = require('node:child_process');
const { mkdtempSync, rmSync, readFileSync } = require('node:fs');
const { tmpdir } = require('node:os');
const { join } = require('node:path');
const { once } = require('node:events');
const assert = require('node:assert/strict');

const tmp = mkdtempSync(join(tmpdir(), 'composer-monitor-'));
const fixture = spawn(
  'python3',
  [
    '-B',
    '-c',
    `
import json, sys, secrets
from pathlib import Path
from studio.composer import PROGRAMS, command
from studio.http import make_server
from studio.integration_keys import IntegrationKeys
from studio.library import Library
db=Path(sys.argv[1])/"studio.sqlite"
keys=IntegrationKeys(str(db.with_suffix(".keys")),owner_eligible=lambda owner: owner=='artist')
key=keys.issue('artist','Keyboard test',ttl_seconds=300,scopes={'composer:write','artifact:download'})
token=secrets.token_urlsafe(32)
server=make_server(0,db,lambda:{token:('artist',{'read','submit'})},integration_keys=keys)
store=Library(db)
assert 'vsco_horn' in PROGRAMS, 'Install the VSCO horn to run this integration check.'
project=command(store,'artist','Studio',dict(action='create',title='Three calls',template='empty'))
for name,inst,notes in [
  ('solo','vsco_horn', [dict(pitch=60,length=360,start=i*480,velocity=v) for i,v in enumerate([40,76,108])]),
  ('answer','piano',[dict(pitch=60,length=360,start=1920,velocity=79,articulation='accent')]),
]:
    project=command(store,'artist','Studio',dict(action='edit',project_id=project['project_id'],
              revision=project['revision'],track_id=name,track=dict(name=name,instrument=inst,notes=notes)))
print(json.dumps(dict(origin='http://127.0.0.1:'+str(server.server_port),token=token,key=key.secret)),flush=True)
server.serve_forever()
`,
    tmp,
  ],
  { stdio: ['ignore', 'pipe', 'inherit'] },
);

(async () => {
  let browser;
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
    browser = await chromium.launch({ executablePath: process.env.CHROME_BIN });
    const page = await browser.newPage({ viewport: { width: 1360, height: 880 } });
    page.setDefaultTimeout(15000);
    const errors = [],
      requests = [];
    page.on('pageerror', (e) => {
      errors.push(e.message);
      console.error(e.message);
    });
    page.on('request', (r) => {
      if (r.url().endsWith('/api/composer') && r.method() === 'POST') {
        const body = r.postDataJSON();
        if (body.action === 'bank') requests.push(body);
      }
    });
    const $ = (selector) => page.locator('#composer').locator(selector);
    const shot = async (name) => {
      if (process.env.STUDIO_UI_SHOTS)
        await page.screenshot({
          path: join(process.env.STUDIO_UI_SHOTS, 'monitor-' + name + '.png'),
          fullPage: true,
        });
    };
    await page.addInitScript(() => {
      // Tap the actual source buffers and output graph without replacing synthesis.
      const input = { name: 'Test keyboard' };
      Object.defineProperty(navigator, 'requestMIDIAccess', {
        value: async () => ({ inputs: new Map([['one', input]]) }),
      });
      window.midi = (...data) => input.onmidimessage({ data: new Uint8Array(data) });
      window.strikes = [];
      const start = AudioBufferSourceNode.prototype.start;
      AudioBufferSourceNode.prototype.start = function (...params) {
        if (this.buffer?.sampleRate === 22050 && this.loop)
          strikes.push(this.buffer.getChannelData(0).slice(1500, 19000));
        return start.apply(this, params);
      };
      const connect = AudioNode.prototype.connect;
      AudioNode.prototype.connect = function (dest, ...args) {
        if (dest instanceof AudioDestinationNode) {
          window.meter = this.context.createAnalyser();
          connect.call(this, meter);
        }
        return connect.call(this, dest, ...args);
      };
      window.audible = () => {
        if (!window.meter) return false;
        const x = new Float32Array(meter.fftSize);
        meter.getFloatTimeDomainData(x);
        return x.some((v) => Math.abs(v) > 0.0001);
      };
      window.correlation = (i, j) => {
        const a = strikes[i],
          b = strikes[j];
        let uv = 0,
          uu = 0,
          vv = 0;
        for (let k = 0; k < a.length; k++) {
          uv += a[k] * b[k];
          uu += a[k] ** 2;
          vv += b[k] ** 2;
        }
        return uv / Math.sqrt(uu * vv);
      };
    });
    await page.goto(origin + '/#pages/create-studio');
    await page.locator('#token').evaluate((el, v) => {
      el.value = v;
      el.dispatchEvent(new Event('input'));
    }, token);
    await page.click('#composer-tab');
    await $('#bankState').filter({ hasText: 'Keys ready' }).waitFor();
    assert.equal(requests.length, 1);
    const { instrument, compact, samples } = requests[0];
    assert.equal(instrument, 'vsco_horn');
    assert.equal(compact, true);
    assert.deepEqual(
      samples.filter((s) => s.pitch === 60).map((s) => s.velocity),
      [40, 76, 108],
    );
    await $('#connect').click();
    await $('#connect').filter({ hasText: 'MIDI input' }).waitFor();
    await $('#bankState').filter({ hasText: 'Keys ready' }).waitFor();
    assert.equal(requests[1].instrument, instrument);
    assert.equal(
      new Set(requests.flatMap((r) => r.samples.map((s) => s.pitch * 128 + s.velocity))).size,
      requests.flatMap((r) => r.samples).length,
      'connecting MIDI should fill only missing roots',
    );
    const setVelocity = async (v) => {
      await $('#keyVelocity').evaluate((el, value) => {
        el.value = value;
        el.dispatchEvent(new Event('input', { bubbles: true }));
      }, v);
      assert.equal(await $('#strikeValue').textContent(), String(v));
    };
    await setVelocity(40);
    await $('[data-key="60"]').dispatchEvent('click');
    await page.waitForFunction(() => audible());
    await setVelocity(76);
    await page.keyboard.down('k');
    await page.waitForTimeout(170);
    await page.keyboard.up('k');
    await page.evaluate(() => midi(144, 60, 108));
    await page.waitForTimeout(170);
    await page.evaluate(() => midi(128, 60, 0));
    const distinct = await page.evaluate(() => [correlation(0, 1), correlation(0, 2), correlation(1, 2)]);
    assert(
      distinct.every((x) => Math.abs(x) < 0.98),
      'keyboard timbres must differ after level normalization',
    );
    console.log('PASS native C4 soft / medium / strong waveform correlations', distinct);
    if ((await $('#click').getAttribute('aria-pressed')) === 'true') await $('#click').click();
    await $('#home').click();
    await $('#play').click();
    await page.waitForFunction(() => strikes.length >= 6);
    await page.waitForFunction(() => audible());
    await $('#stop').click();
    assert.deepEqual(await page.evaluate(() => [0, 1, 2].map((i) => correlation(i, i + 3))), [1, 1, 1]);
    assert.equal(requests.length, 3);
    assert.equal(requests[2].instrument, 'piano');
    assert.deepEqual(requests[2].samples, [{ pitch: 60, velocity: 108 }]);
    console.log('PASS sequence matches keyboard. Second track warmed only one accented sample.');
    await shot('keys');
    await $('#browse').click();
    await $('[data-voice="vsco_horn"]').click();
    await $('#voiceStatus').filter({ hasText: 'Playing' }).waitFor();
    for (const velocity of [40, 76, 108]) {
      await $('[data-strike="' + velocity + '"]').click();
      await $('#voiceStatus')
        .filter({ hasText: 'velocity ' + velocity })
        .waitFor();
    }
    await $('#keepVoice').click();
    await $('#keepVoice').filter({ hasText: 'Remove' }).waitFor();
    await shot('library');
    // Verify the retained strip still plays all three dynamics without a server.
    await page.evaluate(
      async ({ token }) => {
        const legacy = await fetch('/api/composer', {
          method: 'POST',
          headers: { Authorization: 'Bearer ' + token, 'Content-Type': 'application/json' },
          body: JSON.stringify({ action: 'bank', instrument: 'vsco_horn', compact: true }),
        });
        if (!legacy.ok) throw Error('Legacy bank unavailable');
        const cache = await caches.open('sound-composer-keys-v2');
        await cache.put('/assets/monitor/vsco_horn', legacy);
      },
      { token },
    );
    await page.context().setOffline(true);
    const offline = await page.evaluate(async () => {
      const { soundLibrary, keyVoice } = await import('/assets/composer-live.mjs');
      const audio = new AudioContext();
      const store = soundLibrary({
        audio: () => audio,
        info: () => ({ low: 33, high: 77, percussion: false }),
        api: () => {
          throw Error('unexpected fetch');
        },
      });
      const bank = await store.keys('vsco_horn');
      const saved = await caches.match('/assets/monitor/vsco_horn', { cacheName: 'sound-composer-keys-v3' });
      const layout = saved.headers.get('X-Composer-Keys').split(',').map(Number);
      const reference = await new OfflineAudioContext(1, 1, 22050).decodeAudioData(await saved.arrayBuffer());
      const out = [40, 76, 108].map((v, i) => {
        const index = strikes.length;
        keyVoice(audio, bank, 60, v, audio.destination).release(audio.currentTime + 0.12);
        const start = layout.indexOf(60 * 128 + v) * 44100 + 1500;
        strikes.push(reference.getChannelData(0).slice(start, start + 17500));
        return correlation(index, index + 1);
      });
      await caches.delete('sound-composer-keys-v3');
      store.clear();
      const legacy = await store.keys('vsco_horn');
      if (!legacy.legacy || !keyVoice(audio, legacy, 60, 76, audio.destination))
        throw Error('No offline fallback for an existing V2 download');
      await store.download('vsco_horn', false);
      if (await caches.match('/assets/monitor/vsco_horn')) throw Error('Removal retained another copy');
      await audio.close();
      return out;
    });
    // Chromium's WAV decoder and normalized Int16 differ by <1 LSB.
    assert(offline.every((x) => x > 0.99999));
    await page.context().setOffline(false);
    const args = { instrument, compact, samples };
    const input =
      [
        { id: 1, method: 'initialize', params: { protocolVersion: '2025-06-18' } },
        { method: 'notifications/initialized' },
        { id: 2, method: 'tools/call', params: { name: 'composer_bank', arguments: args } },
      ]
        .map((value) => JSON.stringify({ jsonrpc: '2.0', ...value }))
        .join('\n') + '\n';
    const response = execFileSync('python3', ['-B', '-m', 'experiments.studio_mcp'], {
      input,
      encoding: 'utf8',
      env: {
        PATH: process.env.PATH,
        STUDIO_DOWNLOAD_DIR: tmp,
        STUDIO_API_ORIGIN: origin,
        STUDIO_API_KEY: key,
      },
    });
    const result = JSON.parse(response.trim().split('\n').pop()).result;
    assert.ok(!result.isError, result.content[0].text);
    const mcp = JSON.parse(result.content[0].text);
    const http = await page.request.post(origin + '/api/composer', {
      headers: { Authorization: 'Bearer ' + token },
      data: { action: 'bank', ...args },
    });
    assert.ok(http.ok());
    assert.deepEqual(await http.body(), readFileSync(mcp.path));
    assert.deepEqual(errors, []);
    console.log('PASS preview dynamics, offline replay, MCP/HTTP byte identity', mcp.bytes, 'bytes');
  } finally {
    await browser?.close();
    fixture.kill();
    rmSync(tmp, { recursive: true, force: true });
  }
})().catch((e) => {
  console.error(e);
  process.exitCode = 1;
});
