// A local launcher, two owner pages and a scoped client, all on disposable data.
const { chromium } = require('playwright-core');
const { spawn } = require('node:child_process');
const { mkdtempSync, readFileSync, rmSync } = require('node:fs');
const { tmpdir } = require('node:os');
const { join } = require('node:path');
const { once } = require('node:events');
const assert = require('node:assert/strict');

async function smoke() {
  const data = mkdtempSync(join(tmpdir(), 'sound-settings-'));
  const server = spawn('python3', ['-B', 'launch.py', '--data', data, '--port', '0'], {
    stdio: ['ignore', 'pipe', 'inherit'],
  });
  const ended = once(server, 'exit');
  let browser;
  try {
    const [line] = await Promise.race([
      once(server.stdout, 'data'),
      ended.then(() => { throw Error('Local launcher exited'); }),
    ]);
    const url = new URL(line.toString().split('\n')[0].slice(5)).origin;
    const token = readFileSync(join(data, 'browser.token'), 'utf8').trim();
    browser = await chromium.launch({ executablePath: process.env.CHROME_BIN });
    const errors = [];
    async function open(path, width) {
      const page = await browser.newPage({ viewport: { width, height: 900 } });
      page.setDefaultTimeout(8000);
      page.on('pageerror', (err) => errors.push(err.message));
      page.on('dialog', (d) => d.accept());
      await page.goto(url);
      if (await page.locator('#session-link').isVisible()) {
        await page.click('#session-link');
      } else {
        await page.click('.workspace-menu > summary');
        await page.click('#profile-link');
      }
      await page.click('#local-settings a[href="' + path + '"]');
      await page.fill('#access', token);
      await page.click('#unlock button');
      await page.locator('#lock').waitFor();
      assert.equal(await page.inputValue('#access'), '');
      return page;
    }
    const storage = await open('/admin/accounts', 1280);
    const second = await open('/admin/accounts', 360);
    await second.locator('#limit').waitFor();
    await storage.selectOption('#folder', '+');
    await storage.fill('#folder-name', 'Soloists');
    await storage.fill('#limit', '24');
    await storage.fill('#upload', '12');
    await storage.click('#save-storage');
    await storage.getByText('Storage settings saved.').waitFor();
    await second.fill('#limit', '32');
    await second.click('#save-storage');
    await second.locator('#save-status').filter({ hasText: 'changed elsewhere' }).waitFor();
    await second.click('#refresh-storage');
    await second.waitForFunction(() => document.getElementById('folder').value === 'Soloists');
    assert.equal(await second.inputValue('#limit'), '24');
    const page = await open('/integrations', 360);
    await page.fill('#name', 'Composer test');
    await page.click('[data-set="compose"]');
    await page.fill('#checkout', process.cwd());
    await page.fill('#downloads', data);
    const config = JSON.parse(await page.textContent('#example'));
    assert.deepEqual(config.env, { STUDIO_API_ORIGIN: url, STUDIO_DOWNLOAD_DIR: data });
    await page.click('#create-key');
    async function readKey() {
      await page.locator('#secret').waitFor();
      const key = await page.textContent('#secret');
      assert.ok(key.startsWith('ezs1.'));
      await page.click('#hide');
      assert.equal(await page.textContent('#secret'), '');
      return key;
    }
    async function status(key, expect) {
      const response = await fetch(url + '/api/v1/composer', {
        method: 'POST',
        headers: { Authorization: 'Bearer ' + key, 'Content-Type': 'application/json' },
        body: JSON.stringify({ action: 'status' }),
      });
      assert.equal(response.status, expect);
      if (expect === 200) {
        const { storage, limits } = await response.json();
        assert.equal(storage.can_manage, false);
        assert.equal(limits.upload_bytes, 12 * 1024 ** 2);
      }
    }
    const first = await readKey();
    await status(first, 200);
    await page.click('#keys .rotate');
    const replacement = await readKey();
    await status(first, 401);
    await status(replacement, 200);
    await page.click('#keys .revoke');
    await page.getByText('Key revoked.').waitFor();
    await status(replacement, 401);
    for (const tab of [storage, second, page]) {
      assert.ok(await tab.evaluate(() => document.documentElement.scrollWidth <= innerWidth));
      await tab.click('#lock');
      await tab.locator('#unlock').waitFor();
      const disk = await tab.evaluate(() => Object.values(localStorage).join(''));
      assert.ok(!disk.includes(token));
    }
    assert.equal(await page.inputValue('#downloads'), '');
    assert.deepEqual(errors, []);
    console.log('PASS local owner, stale storage, device widths, client configuration, key scope and lifetime');
  } finally {
    server.kill();
    await Promise.all([ended, browser?.close()]);
    rmSync(data, { recursive: true, force: true });
  }
}
smoke().catch((err) => {
  console.error(err);
  process.exitCode = 1;
});
