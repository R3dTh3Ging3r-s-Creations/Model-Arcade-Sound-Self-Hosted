// Live transport stays separate. Both comparison buttons use full-resolution stereo prints.
const defaults = { enabled: false, target_lufs: -14, compression: 30 };
const presets = {
  music: ['Balanced music', -14, 30, -1],
  speech: ['Voice', -16, 50, -2],
  loud: ['Punchy', -11, 55, -1],
  broadcast: ['Wide dynamics', -23, 0, -1],
};
const measures = [
  ['integrated_lufs', 'Integrated', 'LUFS', -40, 0],
  ['true_peak_dbtp', 'True peak', 'dBTP', -18, 1],
  ['loudness_range_lu', 'Range', 'LU', 0, 20],
  ['peak_dbfs', 'Sample peak', 'dBFS', -18, 1],
];
const styles = `
#masterPrint{container-type:inline-size;padding:16px 18px;border-block:1px solid var(--line);background:var(--panel);font-variant-numeric:tabular-nums;--accent:var(--good)}
#masterPrint .mp-head,#masterPrint .mp-foot{display:flex;align-items:center;gap:8px;flex-wrap:wrap}
#masterPrint .mp-head h2{margin-right:4px}
#masterPrint .mp-version{font:12px ui-monospace,monospace;color:var(--good)}
#masterPrint .mp-grid{display:grid;grid-template-columns:minmax(214px,1fr) minmax(380px,2.55fr);gap:clamp(16px,3cqw,40px);margin-block:16px;align-items:center}
#masterPrint .mp-controls{display:grid;gap:8px;min-width:0}
#masterPrint output,#masterPrint strong{color:var(--ink)}
#masterPrint #masterEnabled[aria-pressed=true]{background:var(--good);color:var(--bg)}
#masterPrint #masterEnabled::before{content:"";display:block;width:7px;height:7px;border-radius:100%;background:currentColor}
#masterPrint .mp-levels{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));background:var(--well);border:1px solid var(--line);border-radius:8px;overflow:hidden}
#masterPrint .mp-level{padding:6px clamp(8px,1.45cqw,21px);border-right:1px solid var(--line);display:grid;gap:5px}
#masterPrint .mp-level strong{font:600 clamp(19px,2.2cqw,30px)/1.25 ui-monospace,monospace;letter-spacing:-.06em}
#masterPrint .mp-level strong.warn{color:var(--peach)}
#masterPrint .mp-level h3{letter-spacing:.08em}
#masterPrint .mp-track{position:relative;margin-block:4px;height:6px;background:var(--hot);border-radius:2px;overflow:visible}
#masterPrint .mp-track span{position:absolute;height:100%;background:var(--good);border-radius:2px}
#masterPrint .mp-track b{position:absolute;width:2px;top:-3px;bottom:-3px;background:var(--peach)}
#masterPrint .mp-level{padding-block:12px}
#masterPrint .mp-level:last-child{border:0}
#masterPrint #masterMeasure{color:var(--good)}
#masterPrint #masterMeasure[aria-busy=true]{opacity:1}
#masterPrint #masterStatus{display:block;line-height:1.45;margin-top:12px;min-height:1.45em}
#masterPrint .mp-foot{padding-top:12px;border-top:1px solid var(--line)}
#masterPrint .mp-foot small{flex:1 1 180px;text-wrap:pretty}
#masterPrint .mp-preset{display:flex;align-items:center;gap:6px;flex-wrap:wrap}
@container(max-width:695px){#masterPrint .mp-grid{grid-template-columns:minmax(0,1fr)}#masterPrint .mp-controls{grid-template-columns:repeat(3,minmax(0,1fr));gap:18px}#masterPrint .mp-foot small{flex-basis:100%}}
@container(max-width:435px){#masterPrint .mp-levels{grid-template-columns:repeat(2,minmax(0,1fr));row-gap:8px}#masterPrint .mp-controls{grid-template-columns:minmax(0,1fr);gap:8px}#masterPrint .mp-head .grow{display:none}#masterPrint .mp-foot button{flex-grow:1}}
`;

const percent = (x, lo, hi) => 100 * Math.min(1, Math.max(0, (x - lo) / (hi - lo)));
const format = (x) => (Number.isFinite(x) ? x.toFixed(1).replace('-', '−') : '—');
const slider = (id, title, value, min, max, unit) =>
  `<label for="${id}"><span class="pair">${title}<output>${value} ${unit}</output></span>
    <input type="range" id="${id}" min="${min}" max="${max}" value="${value}" data-unit="${unit}"></label>`;

export function masteringPanel({
  getScore,
  saveSettings,
  api,
  tell,
  play,
  stop,
  keepMix,
  download,
  savePreset,
}) {
  let active = 0;
  let displayed;
  function close() {
    active++;
    displayed = null;
  }

  function show(container) {
    const score = getScore();
    // Selecting another channel keeps the same revision and measurements.
    if (score === displayed && container.querySelector('#masterPrint')) return;
    displayed = score;
    const ticket = ++active;
    const address = { project_id: score.project_id, revision: score.revision };
    const settings = score.mastering || defaults;
    const { enabled, target_lufs: target, compression } = settings;
    const ceiling = score.ceiling_db;
    const current = () =>
      ticket === active &&
      address.project_id === getScore()?.project_id &&
      address.revision === getScore()?.revision;
    const el = (id) => container.querySelector('#' + id);
    const chosen = Object.keys(presets).find((key) => {
      const [, lufs, amount, limit] = presets[key];
      return enabled && lufs === target && amount === compression && limit === ceiling;
    });
    container.innerHTML = `<style>${styles}</style><section id="masterPrint" aria-label="Mastering">
    <div class="mp-head">
      <h2>Mastering</h2>
      <button type="button" id="masterEnabled" aria-pressed="${enabled}" aria-label="Enable mastering">${enabled ? 'On' : 'Off'}</button>
      <div class="mp-preset">
        <select id="masterPreset" aria-label="Mastering starting point">
          <option disabled ${chosen ? '' : 'selected'}>${enabled ? 'Custom' : 'Choose a sound'}</option>
          ${Object.entries(presets)
            .map(
              ([id, [name, lufs]]) =>
                `<option value="${id}" ${chosen === id ? 'selected' : ''}>${name} · ${lufs} LUFS</option>`,
            )
            .join('')}
        </select>
        ${savePreset ? '<button type="button" id="masterSave">Save preset</button>' : ''}
      </div>
      <div class="grow"></div>
      <span class="mp-version">v${address.revision}</span>
      <button id="masterMeasure" type="button">Measure${enabled ? ' both' : ''}</button>
    </div>
    <div class="mp-grid">
      <div class="mp-controls">
        ${slider('masterTarget', 'Target', target, -30, -9, 'LUFS')}
        ${slider('masterCompression', 'Compression', compression, 0, 100, '%')}
        ${slider('masterCeiling', 'Ceiling', ceiling, -12, 0, enabled ? 'dBTP' : 'dBFS')}
      </div>
      <div>
        <div id="masterReadout" class="mp-levels"></div>
        <small id="masterStatus" role="status"></small>
      </div>
    </div>
    <div class="mp-foot">
      <button id="masterBefore" type="button"><span aria-hidden="true">▶</span> ${enabled ? 'Before' : 'Hear mix'}</button>
      <button id="masterAfter" type="button" ${enabled ? '' : 'disabled'}><span aria-hidden="true">▶</span> After</button>
      <button id="masterStop" type="button"><span aria-hidden="true">■</span> Stop</button>
      <small>Play monitors live. ${enabled ? 'After and WAV include mastering.' : 'Enable mastering for a loudness target and true peak limit.'}</small>
      <button id="masterKeep" type="button">Keep in Library</button>
      <button id="masterDownload" type="button" class="primary">Export WAV</button>
    </div>
    </section>`;

    const status = (message) => {
      el('masterStatus').textContent = message;
    };
    function readout(before, after) {
      el('masterReadout').innerHTML = measures
        .map(([field, title, unit, lo, hi]) => {
          const value = after?.[field];
          const mark =
            field === 'integrated_lufs' && enabled
              ? target
              : field === (enabled ? 'true_peak_dbtp' : 'peak_dbfs')
                ? ceiling
                : null;
          const warn =
            field === 'true_peak_dbtp' && Number.isFinite(value) && value > (enabled ? ceiling : 0);
          return `<div class="mp-level">
        <h3>${title}</h3>
        <div><strong class="${warn ? 'warn' : ''}" data-level="${field}">${format(value)}</strong> <small>${unit}</small></div>
        <div class="mp-track" aria-hidden="true">
          <span style="width:${Number.isFinite(value) ? percent(value, lo, hi) : 0}%"></span>
          ${mark === null ? '' : `<b style="left:${percent(mark, lo, hi)}%"></b>`}
        </div>
        <small>${enabled ? 'Before ' + format(before?.[field]) : 'Mix'}</small>
        </div>`;
        })
        .join('');
    }
    readout();
    status(
      enabled
        ? 'Measure both prints to compare. Orange markers show the target and ceiling.'
        : 'Measure the current mix, or choose a sound. Moving Target or Compression turns mastering on.',
    );
    el('masterEnabled').onclick = () => saveSettings({ mastering: { ...settings, enabled: !enabled } });
    el('masterPreset').onchange = (event) => {
      const [, target_lufs, compression, ceiling_db] = presets[event.target.value];
      return saveSettings({ mastering: { enabled: true, target_lufs, compression }, ceiling_db });
    };
    for (const [id, key] of [
      ['masterTarget', 'target_lufs'],
      ['masterCompression', 'compression'],
      ['masterCeiling', 'ceiling_db'],
    ]) {
      const input = el(id);
      input.oninput = () => {
        const text = input.value + ' ' + input.dataset.unit;
        input.closest('label').querySelector('output').value = text;
        input.setAttribute('aria-valuetext', text);
      };
      input.oninput();
      input.onchange = () =>
        saveSettings(
          key === 'ceiling_db'
            ? { ceiling_db: +input.value }
            : { mastering: { ...settings, enabled: true, [key]: +input.value } },
        );
    }
    if (savePreset) el('masterSave').onclick = () => savePreset();
    el('masterBefore').onclick = () => play({ print: true, bypass_master: true });
    el('masterAfter').onclick = () => play({ print: true });
    el('masterStop').onclick = () => stop();
    el('masterDownload').onclick = () => download();
    el('masterKeep').onclick = () => keepMix();
    el('masterMeasure').onclick = async () => {
      const controls = container.querySelectorAll(
        'button:not(#masterStop):enabled,input:enabled,select:enabled',
      );
      for (const control of controls) control.disabled = true;
      const measure = el('masterMeasure');
      const originalLabel = measure.textContent;
      measure.setAttribute('aria-busy', 'true');
      measure.textContent = 'Measuring…';
      try {
        status('Measuring the stereo mix…');
        const before = await api('analyze', { ...address, bypass_master: true });
        if (!current()) return;
        if (enabled) {
          readout(before);
          status('Measuring the mastered print…');
        }
        const after = enabled ? await api('analyze', address) : before;
        if (!current()) return;
        readout(before, after);
        const time = after.duration_s.toFixed(1) + ' s · ';
        const loudness = after.integrated_lufs;
        let message;
        if (after.peak_dbfs === null) message = 'Silent print. Check mute, solo and routing.';
        else if (loudness === null)
          message = 'Too short or quiet to measure loudness. Peak protection remains active.';
        else if (!enabled)
          message =
            after.true_peak_dbtp > 0
              ? 'True peak exceeds 0 dBTP. Consider a lower ceiling.'
              : 'Mix measured. Enable mastering to adjust loudness.';
        else if (Math.abs(loudness - target) > 0.5)
          message =
            'Target missed by ' +
            Math.abs(loudness - target).toFixed(1) +
            ' LU. Check input level, compression and ceiling.';
        else message = 'Within 0.5 LU of target. The ceiling takes priority over loudness.';
        status(time + message);
      } catch (error) {
        if (current()) {
          status(error.message);
          tell(error.message, true);
        }
      } finally {
        measure.removeAttribute('aria-busy');
        measure.textContent = originalLabel;
        for (const control of controls) control.disabled = false;
      }
    };
  }
  return { show, close };
}
