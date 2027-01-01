// Listen at the browser's output node and exercise the actual controls and stdio adapter.
const assert = require('node:assert/strict');
module.exports = async function liveChecks({ page, $, mcp, revision, shot }) {
  const warn = [];
  await page.evaluate(() => {
    const connect = AudioNode.prototype.connect;
    const taps = new Set();
    AudioNode.prototype.connect = function (dest, ...args) {
      if (dest instanceof AudioDestinationNode) {
        const meter = this.context.createAnalyser();
        meter.fftSize = 2048;
        taps.add(meter);
        connect.call(this, meter);
      }
      return connect.call(this, dest, ...args);
    };
    window.monitor = () => {
      const buf = new Float32Array(2048);
      let energy = 0;
      for (const meter of taps) {
        meter.getFloatTimeDomainData(buf);
        for (const x of buf) energy += x * x;
      }
      return Math.sqrt(energy / buf.length);
    };
  });
  const sample = () => page.evaluate(() => monitor());
  const waitAudible = () => page.waitForFunction(() => monitor() > 0.0001);
  const watch = (req) => {
    if (req.url().endsWith('/api/composer') && req.postDataJSON()?.action === 'render') warn.push('render');
  };
  page.on('request', watch);
  await $('#new').click();
  await $('#select-template').selectOption('quartet');
  await $('#dialogBody button.primary').click();
  await revision(1);
  const project_id = await $('#projects').inputValue();
  const get = () => mcp('get', { project_id });
  const trigger = async function (selector, value, commit = true) {
    await $(selector).evaluate(
      (input, [v, save]) => {
        input.value = v;
        input.dispatchEvent(new Event('input', { bubbles: true }));
        if (save) input.dispatchEvent(new Event('change', { bubbles: true }));
      },
      [value, commit],
    );
  };
  const counter = () => $('#counter').textContent();
  const tab = (name) => $(`[data-tab="${name}"]`).click();
  await tab('Piano roll');
  if ((await $('#click').getAttribute('aria-pressed')) === 'true') await $('#click').click();
  await $('[data-select="strings"]').click();
  await $('#bankState').filter({ hasText: 'Keys ready' }).waitFor();
  await page.keyboard.down('k');
  await waitAudible();
  await page.waitForTimeout(2350);
  const sustain = await sample();
  assert.ok(sustain > 0.0001, 'held key must sustain');
  await page.keyboard.up('k');
  await page.waitForTimeout(400);
  assert.ok((await sample()) < 0.0001);
  await $('[data-select="piano"]').click();
  await $('#play').click();
  await waitAudible();
  const v1 = await counter();
  await $('[data-n="0"]').click();
  await $('#editNote input[name=velocity]').fill('97');
  await $('#editNote button').click();
  await revision(2);
  await waitAudible();
  assert.notEqual(await counter(), v1);
  await tab('Mixer');
  await page.waitForFunction(
    () => document.getElementById('composer').shadowRoot.querySelector('[data-meter]').value > 0,
  );
  const before = await sample();
  await trigger('[data-param="master_db"]', -24, false);
  await page.waitForTimeout(200);
  const muted = await sample();
  assert.ok(muted < before * 0.3, 'master fader changed while dragging');
  await trigger('[data-param="master_db"]', 5);
  await revision(3);
  await waitAudible();
  assert.equal(await $('#play').getAttribute('aria-label'), 'Pause');
  assert.deepEqual(warn, []);
  console.log(
    'Live output RMS',
    { sustain, before, muted },
    'notes and faders changed while playing, no server print',
  );

  await $('#addBus').click();
  await $('#dialogBody button.primary').click();
  await revision(4);
  const bus_id = get().buses[0].id;
  await $('#select-output').selectOption(bus_id);
  await revision(5);
  assert.equal(get().tracks[0].output, bus_id);
  await $('[data-select="cello"]').click();
  await trigger('[data-send]', 33);
  await revision(6);
  assert.deepEqual(get().tracks[1].sends, [{ bus_id, level: 33 }]);
  await page.waitForFunction(
    () => document.getElementById('composer').shadowRoot.querySelector('[data-meter][data-bus]').value > 0,
  );
  await shot('live-bus');
  await $('#stop').click();
  const bus = mcp('render', { project_id, bus_id, revision: 6 });
  assert.ok(bus.peak_dbfs < 0 && bus.rms_dbfs < bus.peak_dbfs);
  const mutedBus = mcp('bus', { project_id, bus_id, revision: 6, bus: { mute: true } });
  assert.equal(mutedBus.buses[0].mute, true);
  assert.equal(mcp('render', { project_id, bus_id, revision: 7 }).sha256, bus.sha256);
  await $('#reload').click();
  await revision(7);
  assert.equal(await $('[data-bus-toggle][data-flag="mute"]').getAttribute('aria-pressed'), 'true');
  await $('#browse').click();
  await $('#voiceSearch').fill('warm');
  assert.ok((await $('[data-voice]').count()) > 0);
  await $('[data-voice]').first().click();
  await $('#voiceStatus').filter({ hasText: 'Playing' }).waitFor();
  await $('#star').click();
  await $('#star[aria-pressed="true"]').waitFor();
  const id = await $('[data-voice][aria-current=true]').getAttribute('data-voice');
  assert.deepEqual(mcp('list').favorites, [id]);
  await $('#keepVoice').click();
  await $('#keepVoice').filter({ hasText: 'Remove' }).waitFor();
  await shot('instruments');
  await $('#keepVoice').click();
  await $('#keepVoice').filter({ hasText: 'Download keys' }).waitFor();
  assert.deepEqual(mcp('favorite', { instrument: id, favorite: false }).favorites, []);
  await $('#dismiss').click();
  await $('#layout').click();
  const popupWait = page.waitForEvent('popup');
  await $('[data-detach=editorPanel]').click();
  const popup = await popupWait;
  popup.setDefaultTimeout(8000);
  await popup.locator('.mixers').waitFor();
  await popup.locator('[data-param="master_db"]').evaluate((el) => {
    el.value = '-4';
    el.dispatchEvent(new Event('change', { bubbles: true }));
  });
  await revision(8);
  assert.equal(get().master_db, -4);
  // Docking closes the popup synchronously. Chromium can close its target
  // before acknowledging the final pointer event to Playwright.
  const closed = popup.waitForEvent('close');
  await popup.getByRole('button', { name: 'Dock Editor' }).click().catch((err) => {
    if (!popup.isClosed() || !err.message.includes('has been closed')) throw err;
  });
  await closed;
  await $('.mixers').waitFor();
  await $('#layout').click();
  await $('#full').click();
  await page.waitForFunction(
    () => !!document.fullscreenElement || document.getElementById('composer').classList.contains('focus'),
  );
  await $('#layout').click();
  await $('#full').click();
  assert.deepEqual(warn, []);
  const asset = mcp('list').assets[0];
  assert.ok(mcp('source', { take_id: asset.take_id }).bytes > 44);
  page.off('request', watch);
  console.log(
    'PASS group, send, bus print, account favorite, download, floating mixer, full screen and Library source',
  );
};
