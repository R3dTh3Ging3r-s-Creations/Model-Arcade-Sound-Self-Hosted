// Run from the repository root with CHROME_BIN, playwright-core and the Composer SFZ runtime.
// Uses a temporary catalog. Set SOUND_TEST_MARKET_OFFLINE=1 to test search and policy
// without the separate preview and installation of approved CC0 recordings.
const { chromium } = require('playwright-core');
const { spawn } = require('node:child_process');
const { mkdtempSync, rmSync } = require('node:fs');
const { tmpdir } = require('node:os');
const { join } = require('node:path');
const { once } = require('node:events');
const assert = require('node:assert/strict');

const root = mkdtempSync(join(tmpdir(), 'sound-market-'));
const server = spawn(
  'python3',
  [
    '-B',
    '-c',
    `
import os,secrets,json,sys
from pathlib import Path
from studio.http import make_server
from studio.library import Library
from studio.composer import command
folder=Path(sys.argv[1])
market=folder/'market'
market.mkdir(mode=0o700)
os.environ.update(SOUND_COMPOSER_MARKET=str(market),SOUND_COMPOSER_MANAGER='musician')
token=secrets.token_urlsafe(32)
viewer=secrets.token_urlsafe(32)
path=folder/'library.sqlite'
server=make_server(0,path,lambda:{token:('musician',{'read','submit'}), viewer:('guest',{'read','submit'})})
score=command(Library(path),'musician','Studio',dict(action='create',title='Night Sounds',template='quartet'))
print(json.dumps(dict(origin='http://127.0.0.1:'+str(server.server_port),token=token,viewer=viewer,project_id=score["project_id"])),flush=True)
server.serve_forever()
`,
    root,
  ],
  { stdio: ['ignore', 'pipe', 'inherit'] },
);

(async () => {
  let browser, page;
  const failures = [];
  const shot = async (name) => {
    if (process.env.STUDIO_UI_SHOTS)
      await page.screenshot({
        path: join(process.env.STUDIO_UI_SHOTS, 'market-' + name + '.png'),
        fullPage: true,
      });
  };
  try {
    const data = await Promise.race([
      once(server.stdout, 'data'),
      once(server, 'exit').then(() => {
        throw Error('Fixture exited');
      }),
    ]);
    const { origin, token, viewer, project_id } = JSON.parse(data[0].toString());
    browser = await chromium.launch({
      executablePath: process.env.CHROME_BIN,
      args: ['--disable-dev-shm-usage'],
    });
    page = await browser.newPage({ viewport: { width: 1390, height: 900 } });
    page.setDefaultTimeout(10000);
    page.on('pageerror', (error) => {
      failures.push(error.message);
      console.error(error.message);
    });
    page.on('response', (r) => {
      if (r.status() >= 400) console.error(r.status(), r.url());
    });
    const $ = (selector) => page.locator('#composer').locator(selector);
    async function signIn(credential) {
      await page.goto(origin + '/#pages/create-studio');
      await page.locator('#token').evaluate((el, key) => {
        el.value = key;
        el.dispatchEvent(new Event('input'));
      }, credential);
    }
    async function open() {
      await page.click('#sound-library-tab');
      await $('#hubVoices').click();
      await $('#marketCount').filter({ hasText: '·' }).waitFor();
    }
    const api = async (action, body = {}) => {
      const resp = await page.request.post(origin + '/api/composer', {
        headers: { Authorization: 'Bearer ' + token },
        data: { action, ...body },
      });
      assert.ok(resp.ok(), resp.statusText());
      return resp.json();
    };
    const key = 'fp_ukulele';
    const inspect = () => api('instrument_details', { instrument: key });
    const select = () => $('[data-instrument="' + key + '"]').click();
    async function install() {
      await $('#marketInstall').click();
      await $('#marketTransfer').waitFor();
      await shot('transfer');
      await $('#marketUse').waitFor({ timeout: 120000 });
      assert.ok((await inspect()).instrument.installed);
    }

    await signIn(token);
    // Other processes can change free space between requests. Check the exact snapshot the UI displays.
    const search = page.waitForResponse(
      (response) =>
        response.url() === origin + '/api/composer' &&
        response.request().postDataJSON()?.action === 'instrument_search',
    );
    await open();
    const { policy } = await (await search).json();
    await shot('desktop');
    assert.equal(await $('[data-scope=download]').getAttribute('aria-pressed'), 'true');
    const first = $('[data-instrument]').first();
    await first.press('ArrowDown');
    assert.equal(await $('[data-instrument]').nth(1).getAttribute('aria-current'), 'true');
    await select();
    await $('#marketSearch').fill('ukulele');
    assert.ok((await $('#marketTitle').textContent()).toLowerCase().includes('ukulele'));
    const storage = () => $('#marketStorage').click();
    const savePolicy = async (expectedMiB, allowMcp = false) => {
      await $('#marketSavePolicy').click();
      await $('#marketPolicy').waitFor({ state: 'hidden' });
      const { policy } = await inspect();
      assert.equal(policy.limit_mb, expectedMiB);
      assert.equal(policy.allow_mcp, allowMcp);
    };
    assert.equal(policy.limit_mb, 16 * 1024);
    await storage();
    assert.equal(await $('#marketGiB').inputValue(), '16');
    assert.equal(await $('#marketLimit').getAttribute('max'), String(policy.max_limit_mb));
    assert.equal(await $('#marketGiB').getAttribute('max'), String(policy.max_limit_mb / 1024));
    for (const [name, bytes] of Object.entries({
      Free: policy.available_bytes,
      Reserve: policy.reserve_bytes,
      BudgetRemaining: policy.limit_mb * 1024 ** 2 - policy.used_bytes,
    })) {
      assert.equal(await $('#market' + name).getAttribute('title'), bytes.toLocaleString('en-US') + ' bytes');
    }
    await $('#marketGiB').fill('1025');
    assert.ok(await $('#marketSavePolicy').isDisabled());
    await $('#marketGiB').fill('1024');
    assert.equal(await $('#marketLimit').inputValue(), '1048576');
    await savePolicy(1048576);
    await storage();
    await shot('budget');
    await $('#marketGiB').fill('64.5');
    assert.equal(await $('#marketLimit').inputValue(), '66048');
    await savePolicy(66048);
    await page.setViewportSize({ width: 390, height: 844 });
    await storage();
    await $('#marketLimit').fill('65537');
    await savePolicy(65537);
    await storage();
    assert.equal(await $('#marketGiB').inputValue(), '64.0009765625');
    await $('#marketAllowMcp').check();
    await shot('budget-mobile');
    assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth));
    await savePolicy(65537, true);
    await storage();
    await $('#marketAllowMcp').uncheck();
    await savePolicy(65537);
    await page.setViewportSize({ width: 1390, height: 900 });
    await storage();
    await $('#marketLimit').fill('1.4');
    assert.ok(await $('#marketSavePolicy').isDisabled());
    await $('#marketLimit').fill('1');
    await savePolicy(1);
    assert.ok(await $('#marketInstall').isDisabled());
    await storage();
    await $('#marketLimit').fill('15');
    await $('#marketAllowMcp').check();
    await shot('policy');
    await savePolicy(15, true);
    console.log('PASS budget up to 1024 GiB, separate disk reserve, exact MiB and mobile access changes');
    console.log('PASS policy, quota check and search');
    if (process.env.SOUND_TEST_MARKET_OFFLINE === '1') {
      assert.deepEqual(failures, []);
      console.log('SKIP online preview, install, removal and assignment');
      return;
    }
    await $('#marketListen').click();
    await $('#marketListen').filter({ hasText: 'Stop' }).waitFor({ timeout: 30000 });
    await shot('preview');
    await $('#marketListen').click();
    assert.equal((await inspect()).instrument.installed, false);
    await install();
    await $('#marketRemove').click();
    await $('#marketCancel').click();
    assert.ok((await inspect()).instrument.installed);
    await $('#marketRemove').click();
    await $('#marketConfirm').click();
    await $('#marketInstall').waitFor();
    assert.equal((await inspect()).instrument.installed, false);
    console.log('PASS listen before install, install, cancel and confirmed removal');
    await $('#marketSearch').fill('no matches XYZ');
    await $('#marketClear').click();
    await $('[data-scope=download]').click();
    await page.setViewportSize({ width: 390, height: 838 });
    await shot('mobile');
    await select();
    await shot('mobile-detail');
    assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth));
    await $('#marketResults').click();
    await page.setViewportSize({ width: 1390, height: 900 });
    await select();
    await install();
    const score = () => api('get', { project_id });
    const prior = await score();
    await $('#marketTrack').selectOption({ index: 1 });
    await $('#marketUse').click();
    await page.waitForURL('**/#pages/composer');
    await $('#revision').filter({ hasText: 'v2' }).waitFor();
    const updated = await score();
    assert.equal(updated.tracks[0].instrument, key);
    assert.deepEqual(updated.tracks[0].notes, prior.tracks[0].notes);
    assert.deepEqual(updated.tracks.slice(1), prior.tracks.slice(1));
    await open();
    await $('[data-scope=installed]').click();
    await select();
    assert.ok(await $('#marketRemove').isDisabled());
    await shot('installed');
    await $('#marketUse').click();
    await $('#revision').filter({ hasText: 'v3' }).waitFor();
    const added = await score();
    assert.equal(added.tracks.at(-1).instrument, key);
    assert.deepEqual(added.tracks.slice(0, -1), updated.tracks);
    console.log('PASS narrow viewport, assign, protection, add track and revision isolation');
    await signIn(viewer);
    await open();
    assert.ok(!(await $('#marketStorage').isVisible()));
    await $('[data-scope=installed]').click();
    await select();
    assert.ok(!(await $('#marketRemove').isVisible()));
    assert.ok(await $('#marketUse').isEnabled());
    await $('#marketUse').click();
    await $('#dialog input[name=title]').fill('New arrangement');
    await $('#dialog button[type=submit]').click();
    await $('#revision').filter({ hasText: 'v2' }).waitFor();
    await $('#browse').click();
    await $('#findPacks').click();
    await $('#marketSearch').waitFor();
    await $('#marketBack').click();
    await $('#hubVoices').waitFor();
    assert.deepEqual(failures, []);
    console.log('PASS account switch, no management rights and empty project support');
  } catch (error) {
    console.error(error);
    if (page) {
      console.error(
        await page
          .locator('#marketStatus')
          .textContent({ timeout: 1000 })
          .catch(() => 'No market status'),
      );
      await shot('failure');
    }
    process.exitCode = 1;
  } finally {
    await browser?.close();
    server.kill();
    rmSync(root, { recursive: true, force: true });
  }
})();
