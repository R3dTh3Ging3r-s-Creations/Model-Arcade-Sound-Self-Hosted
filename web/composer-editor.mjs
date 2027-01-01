import { scoreClock } from './composer-clock.mjs';
// One microphone and one isolated audition belong to this workspace.
// The same trusted module is loaded as a worklet for sample-accurate PCM capture.
const recorderName = 'sound-capture-v1';
if (typeof AudioWorkletProcessor !== 'undefined') {
  class Capture extends AudioWorkletProcessor {
    constructor() {
      super();
      this.active = true;
      this.frames = 0;
      this.chunk = new Float32Array(4096);
      this.offset = 0;
      this.port.onmessage = () => this.finish();
    }
    flush() {
      if (!this.offset) return;
      const data = this.chunk.slice(0, this.offset);
      this.port.postMessage(data, [data.buffer]);
      this.offset = 0;
    }
    finish() {
      if (!this.active) return;
      this.active = false;
      this.flush();
      this.port.postMessage(null);
    }
    process(inputs) {
      if (!this.active) return false;
      const input = inputs[0]?.[0];
      if (!input) return true;
      const n = Math.min(input.length, 240 * sampleRate - this.frames);
      for (let i = 0; i < n; i++) {
        this.chunk[this.offset++] = input[i];
        if (this.offset === this.chunk.length) this.flush();
      }
      this.frames += n;
      if (this.frames >= 240 * sampleRate) this.finish();
      return this.active;
    }
  }
  registerProcessor(recorderName, Capture);
}

const cap = (value, lo, hi) => Math.min(hi, Math.max(lo, value));
const time = (ms) => (ms / 1000).toFixed(3) + ' s';
const style = `
.ae{--accent:var(--good);display:grid;grid-template-columns:minmax(0,1fr);min-width:0;font-variant-numeric:tabular-nums}
.ae .ae-row{display:flex;align-items:center;flex-wrap:wrap;gap:8px}
.ae .ae-head{padding:12px 18px;justify-content:space-between;border-bottom:1px solid var(--line)}
.ae button[aria-pressed=true]{background:var(--accent);color:var(--bg);border-color:transparent}
.ae button:disabled{cursor:default}
.ae #aeRecord:before{content:'';background:#ff7878;width:10px;height:10px;border-radius:50%}
.ae #aeRecord[aria-pressed=true]{background:#9d3541;color:white}
.ae #aeRecord[aria-pressed=true]:before{background:white;border-radius:1px}
.ae #aeSource{width:min(25vw,280px)}
.ae #aeCapture{padding:12px 18px;background:var(--panel);border-bottom:1px solid var(--line)}
.ae #aeMicTime{font:600 15px ui-monospace,monospace}
.ae #aeMicLevel{width:min(32vw,250px);accent-color:var(--good)}
.ae #aeTitle{width:min(260px,95%)}
.ae .ae-main{display:grid;grid-template-columns:minmax(0,1fr) clamp(260px,24vw,350px);min-width:0}
.ae .ae-center{display:flex;flex-direction:column;gap:16px;min-width:0;padding:18px}
.ae #aeClip{font-size:15px;font-weight:600;flex:1 1 250px;max-width:560px}
.ae .ae-unit{color:var(--muted);font-size:12px}
.ae .ae-limits{display:flex;gap:12px;flex-wrap:wrap;align-items:end}
.ae label{font-weight:520}
.ae input[type=number]{width:94px;padding-right:4px}
.ae .ae-wave{position:relative;isolation:isolate;background:var(--bed);border:1px solid var(--edge);border-radius:8px;height:clamp(230px,34vh,470px);overflow:hidden;touch-action:none;user-select:none;cursor:crosshair}
.ae #aeCanvas{width:100%;height:100%;display:block}
.ae .ae-range{position:absolute;inset-block:24px 0;cursor:grab}
.ae .ae-handle{position:absolute;top:24px;bottom:0;touch-action:none;width:22px;transform:translateX(-50%);cursor:ew-resize;background:none;padding:0;border:none;color:#7fedd3}
.ae .ae-handle:before{content:'';position:absolute;top:0;bottom:0;width:2px;left:10px;background:currentColor}
.ae .ae-handle:after{content:'';position:absolute;top:42%;height:16%;border-inline:2px solid #112039;box-shadow:0 0 0 2px currentColor;background:currentColor;width:6px;left:6px;border-radius:2px}
.ae .ae-handle:hover:enabled{background:#7fedd317}
.ae .ae-handle:focus-visible{outline-offset:-2px}
.ae #aePosition{position:absolute;inset-block:22px 0;width:2px;background:#ffb37f;pointer-events:none}
.ae .ae-nav{padding-top:9px;gap:14px}
.ae .ae-nav input{min-width:68px;flex:1;cursor:ew-resize}
.ae #aeReadout{font:600 13px ui-monospace,monospace;color:var(--accent)}
.ae .ae-rail{display:flex;flex-direction:column;gap:16px;padding:18px;border-left:1px solid var(--line);background:var(--panel)}
.ae .ae-rail .ae-parameter{display:grid;grid-template-columns:minmax(0,1fr) 78px;align-items:center;gap:1px 12px}
.ae .ae-parameter input[type=number]{grid-column:2;grid-row:1/3;width:78px}
.ae .ae-parameter input[type=range]{grid-column:1;grid-row:2}
.ae .ae-rail h3 + .ae-parameter{margin-top:-4px}
.ae .ae-buttons{margin-top:auto;padding-top:14px;border-top:1px solid var(--line)}
.ae #aeSave{flex:1}
.ae .ae-head{background:var(--well)}
.ae .ae-rail h3:nth-of-type(2){margin-top:5px;padding-top:14px;border-top:1px solid var(--line)}
.ae #aeListen:not(:disabled,[aria-pressed=true]){border-color:color-mix(in srgb,var(--good) 40%,var(--line));color:var(--good)}
.ae .ae-limits{padding-block:10px;border-block:1px solid var(--line)}
.ae #aeGainSlider,.ae #aeFadeInSlider,.ae #aeFadeOutSlider{accent-color:var(--peach)}
.ae #aeMeta{overflow-wrap:anywhere}
.ae .ae-nav #aeFit{white-space:nowrap}
.ae .ae-nav #aeReadout{white-space:nowrap}
.ae #aePosition{box-shadow:0 0 2px #111720}
@media(max-width:560px){.ae .ae-nav input{order:3;flex-basis:100%}.ae .ae-nav #aeReadout{margin-left:auto}}
.ae #aeEmpty{display:grid;place-content:center;min-height:clamp(250px,52vh,540px);text-align:center;gap:14px;padding:20px}
.ae #aeEmpty h2{font-size:clamp(22px,3vw,34px);letter-spacing:-.03em}
.ae #aeEmpty .ae-row{justify-content:center}
.ae #aeStatus{padding:9px 18px;border-top:1px solid var(--line);color:var(--muted);font-size:12px}
.ae #aeStatus[data-error]{color:var(--peach)}
.ae #aeStatus[data-dirty]{color:var(--accent)}
@media(max-width:860px){
.ae .ae-main{grid-template-columns:minmax(0,1fr)}
.ae .ae-rail{border-top:1px solid var(--line);border-left:0;display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:14px 20px}
.ae .ae-rail h3,.ae .ae-buttons,.ae .ae-rail>small{grid-column:1/-1}
.ae #aeSource{min-width:0;max-width:100%;flex:1}
.ae .ae-head>.ae-row:last-child{flex:1 1 235px}
.ae .ae-rail .ae-parameter{gap:4px}
.ae .ae-center{gap:12px}
}
@media(max-width:560px){
.ae .ae-head,.ae #aeCapture,.ae .ae-center,.ae .ae-rail{padding:12px}
.ae .ae-rail{gap:16px}
.ae .ae-rail .ae-parameter{grid-template-columns:100%;gap:4px}
.ae .ae-parameter input[type=number]{grid-column:1;grid-row:2;width:100%}
.ae .ae-parameter input[type=range]{grid-row:3}
.ae .ae-limits{gap:8px}
.ae .ae-wave{height:208px}
.ae .ae-rail h3 + .ae-parameter{margin-top:0}
}
`;

// Use uncompressed mono PCM to preserve a take's timing and avoid codec dependencies.
function wavBlob(chunks, frames, rate) {
  const bytes = new ArrayBuffer(44 + frames * 2),
    view = new DataView(bytes);
  for (const [start, word] of [
    [0, 'RIFF'],
    [8, 'WAVEfmt '],
    [36, 'data'],
  ]) {
    for (let i = 0; i < word.length; i++) view.setUint8(start + i, word.charCodeAt(i));
  }
  for (const [pos, value] of [
    [4, 36 + frames * 2],
    [16, 16],
    [24, rate],
    [28, rate * 2],
    [40, frames * 2],
  ])
    view.setUint32(pos, value, true);
  for (const [pos, value] of [
    [20, 1],
    [22, 1],
    [32, 2],
    [34, 16],
  ])
    view.setUint16(pos, value, true);
  let i = 44;
  for (const chunk of chunks)
    for (const sample of chunk) {
      view.setInt16(i, Math.round(cap(sample, -1, 1) * 32767), true);
      i += 2;
    }
  return new Blob([bytes], { type: 'audio/wav' });
}

function parameter(id, title, min, max, step = 1) {
  return `<div class="ae-parameter"><label for="ae${id}">${title}</label>
  <input id="ae${id}" type="number" min="${min}" max="${max}" step="1">
  <input type="range" min="${min}" max="${max}" step="${step}" aria-label="${title}" id="ae${id}Slider"></div>`;
}

function layout() {
  return `<style>${style}</style>
  <div class="ae">
  <div class="ae-head ae-row"><div class="ae-row">
  <button id="aeRecord" aria-pressed="false">Record mic</button>
  <input id="aeImport" type="file" accept="audio/*" hidden><button id="aeChoose">Import audio</button>
  </div><div class="ae-row">
  <select id="aeSource" aria-label="Choose a Library recording"></select>
  <button id="aeAdd">Add track</button>
  </div></div>
  <div class="ae-row" id="aeCapture" hidden>
    <output id="aeMicTime">0.000 s</output><meter id="aeMicLevel" min="0" max="1" low=".1" high=".88" optimum=".6" aria-label="Microphone level"></meter>
    <span id="aeMicLabel">Listening for microphone…</span>
    <input id="aeTitle" maxlength="80" aria-label="Recording title" hidden>
    <button id="aeReplay" hidden>Review</button><button id="aeKeep" class="primary" hidden>Keep and add</button>
    <button id="aeDiscard">Discard</button>
  </div>
  <div id="aeEmpty" hidden><h2>Bring in a sound</h2>
    <p>Record a performance, import a file or choose an original from the Library.</p>
    <small>Trim, tune and repair the new clip while keeping its original intact.</small>
  </div>
  <div class="ae-main" id="aeMain">
    <div class="ae-center">
      <div class="ae-row">
        <select id="aeClip" aria-label="Project audio clip"></select><span class="grow"></span>
        <small id="aeMeta"></small>
      </div>
      <div>
        <div class="ae-wave" id="aeWave" aria-label="Source waveform and trim selection"><canvas id="aeCanvas"></canvas>
          <div class="ae-range" id="aeRange" title="Drag to slip the source"></div>
          <button class="ae-handle" id="aeLeft" aria-label="Trim source start" title="Trim start · use arrow keys for 1 ms, Shift for 10 ms"></button>
          <button class="ae-handle" id="aeRight" aria-label="Trim source end" title="Trim end · use arrow keys for 1 ms, Shift for 10 ms"></button>
          <div id="aePosition" hidden></div>
        </div>
        <div class="ae-row ae-nav"><button id="aeMinus" aria-label="Zoom out">−</button><button id="aePlus" aria-label="Zoom in">+</button>
        <button id="aeFit">Fit clip</button><button id="aeScale" title="Enlarge waveform peaks for display only" aria-pressed="true" disabled>View ×1.0</button><input id="aePan" type="range" aria-label="Waveform position" min="0" max="0" step="1" value="0">
        <output id="aeReadout"></output></div>
      </div>
      <div class="ae-limits">
       <label>In · ms<input id="aeIn" type="number" min="0" step="1"></label>
       <label>Out · ms<input id="aeOut" type="number" min="1" step="1"></label>
       <button id="aeFull">Full source</button>
       <span class="grow"></span><small id="aePlacement"></small>
      </div>
      <div class="ae-row">
        <button id="aeListen" aria-pressed="false">Play edit</button>
        <button id="aeBypass" aria-pressed="false">Bypass</button>
        <small>Bypass keeps the trim and plays the original level.</small>
      </div>
      <small>Drag an edge to trim. Drag inside to slip the source. Changes apply to this clip only.</small>
    </div>
    <aside class="ae-rail">
      <h3>Clip envelope</h3>
      ${parameter('Gain', 'Gain · dB', -60, 12)}
      ${parameter('FadeIn', 'Fade in · ms', 0, 240000)}
      ${parameter('FadeOut', 'Fade out · ms', 0, 240000)}
      <h3>Pitch and repair</h3>
      ${parameter('Pitch', 'Pitch · cents', -1200, 1200)}
      ${parameter('Filter', 'Low cut · Hz', 0, 300)}
      ${parameter('Gate', 'Gate · dBFS', -80, -20)}
      <label>Remove mains hum<select id="aeHum"><option value="0">Off</option><option value="50">50 Hz</option><option value="60">60 Hz</option></select></label>
      <small>100 cents = 1 semitone. Gate is off at −80.</small>
      <div class="ae-buttons ae-row"><button id="aeRevert">Revert</button><button id="aeSave" class="primary">Save edit</button></div>
    </aside>
  </div>
  <div id="aeStatus" role="status" aria-live="polite"></div></div>`;
}

// Reduce long sources once. Zoomed views use the original buffers for fine detail.
function waveform(buffer) {
  const channels = Array.from({ length: buffer.numberOfChannels }, (_, i) => buffer.getChannelData(i));
  const stride = 128;
  const summary = new Float32Array(Math.ceil(buffer.length / stride));
  const power = new Float32Array(summary.length);
  for (const channel of channels) {
    for (let i = 0; i < summary.length; i++) {
      const end = Math.min((i + 1) * stride, channel.length);
      let peak = summary[i];
      let energy = 0;
      for (let j = i * stride; j < end; j++) {
        peak = Math.max(peak, Math.abs(channel[j]));
        energy += channel[j] ** 2;
      }
      summary[i] = peak;
      power[i] += energy;
    }
  }
  return (from, to) => {
    const start = Math.max(0, Math.floor((from * buffer.sampleRate) / 1000));
    const end = Math.min(buffer.length, Math.ceil((to * buffer.sampleRate) / 1000));
    let peak = 0,
      energy = 0,
      count = 0;
    if (end - start > stride * 2) {
      for (let i = Math.floor(start / stride); i < Math.ceil(end / stride); i++) {
        peak = Math.max(peak, summary[i]);
        energy += power[i];
        count += Math.min(stride, buffer.length - i * stride);
      }
    } else {
      count = end - start;
      for (const channel of channels) {
        for (let i = start; i < end; i++) {
          peak = Math.max(peak, Math.abs(channel[i]));
          energy += channel[i] ** 2;
        }
      }
    }
    return { peak, rms: Math.sqrt(energy / Math.max(1, count * channels.length)) };
  };
}

export function audioEditor({
  root,
  api,
  getScore,
  getCatalog,
  save,
  audio,
  esc,
  stop: stopMain,
  importAudio,
  addAsset,
}) {
  const $ = (id) => root.getElementById('ae' + id);
  let host,
    session,
    items = [],
    selected,
    draft,
    sourceMs,
    maxMs,
    zoomFrom = 0,
    span = 1,
    peakAt,
    displayGain = 1,
    observer,
    preview,
    mic,
    take,
    playing,
    frame,
    submitting = false;
  const keys = {
    Gain: 'gain_db',
    FadeIn: 'fade_in_ms',
    FadeOut: 'fade_out_ms',
    Pitch: 'pitch_cents',
    Filter: 'highpass_hz',
    Gate: 'gate_db',
    Hum: 'hum_hz',
  };
  const end = () => draft.offset_ms + draft.duration_ms;
  const limits = () => $('Wave').getBoundingClientRect();
  const percent = (ms) => (100 * (ms - zoomFrom)) / span + '%';
  function status(text, error = false, dirty = false) {
    if (!host || !$('Status')) return;
    $('Status').textContent = text;
    $('Status').toggleAttribute('data-error', error);
    $('Status').toggleAttribute('data-dirty', dirty && !error);
  }
  function changed() {
    return !!draft && JSON.stringify(draft) !== JSON.stringify(selected.clip);
  }
  function enable() {
    const capturing = !!mic;
    const locked = capturing || submitting;
    $('Record').disabled = submitting || !!take;
    $('Choose').disabled = $('Source').disabled = locked || !!take;
    $('Add').disabled = locked || !!take || !$('Source').value;
    $('Clip').disabled = locked;
    $('Main').inert = locked;
    $('Keep').disabled = $('Discard').disabled = $('Replay').disabled = submitting;
    $('Save').disabled = locked || !!take || !changed();
    $('Revert').disabled = locked || !changed();
  }
  function stopPreview() {
    preview = null;
    if (playing) {
      playing.onended = null;
      playing.stop();
      playing.disconnect();
      playing = null;
    }
    cancelAnimationFrame(frame);
    if (!host || !$('Position')) return;
    $('Position').hidden = true;
    for (const key of ['Listen', 'Bypass', 'Replay']) {
      $(key).setAttribute('aria-pressed', 'false');
      $(key).textContent = { Listen: 'Play edit', Bypass: 'Bypass', Replay: 'Review' }[key];
    }
  }
  async function listen(key) {
    const again = preview?.key === key;
    stopPreview();
    if (again) {
      status('Playback stopped.');
      return;
    }
    stopMain();
    const sessionAtStart = session;
    const token = {};
    preview = token;
    token.key = key;
    const current = () => sessionAtStart === session && preview === token;
    $(key).setAttribute('aria-pressed', 'true');
    $(key).textContent = 'Stop';
    status('Preparing audio…');
    try {
      const ctx = audio();
      await ctx.resume();
      if (!current()) return;
      const clip = key === 'Bypass' ? { ...draft, gain_db: 0, processing: {} } : draft;
      const file = key === 'Replay' ? take : await api('preview_clip', { clip });
      const buffer = await ctx.decodeAudioData(await file.arrayBuffer());
      if (!current()) return;
      const node = ctx.createBufferSource();
      node.buffer = buffer;
      node.connect(ctx.destination);
      node.onended = () => {
        if (current()) {
          stopPreview();
          status('Playback finished.');
        }
      };
      playing = node;
      const started = ctx.currentTime;
      node.start();
      status(
        key === 'Replay'
          ? 'Reviewing unsaved recording.'
          : key === 'Bypass'
            ? 'Playing the original with this trim.'
            : 'Playing the edit in isolation.',
      );
      if (key === 'Replay') return;
      const tick = () => {
        if (!current()) return;
        const at = clip.offset_ms + 1000 * (ctx.currentTime - started);
        $('Position').hidden = at < zoomFrom || at > zoomFrom + span;
        $('Position').style.left = percent(at);
        frame = requestAnimationFrame(tick);
      };
      tick();
    } catch (e) {
      if (current()) {
        stopPreview();
        status(e.message, true);
      }
    }
  }

  function draw() {
    const canvas = $('Canvas');
    if (!canvas) return;
    const width = canvas.clientWidth,
      height = canvas.clientHeight;
    if (!width || !draft) return;
    const scale = Math.min(devicePixelRatio || 1, 2);
    canvas.width = width * scale;
    canvas.height = height * scale;
    const ctx = canvas.getContext('2d');
    ctx.scale(scale, scale);
    const xOf = (ms) => (width * (ms - zoomFrom)) / span;
    const msOf = (x) => zoomFrom + (span * x) / width;
    const from = draft.offset_ms,
      to = end(),
      a = xOf(from),
      b = xOf(to),
      mid = (height + 24) / 2,
      top = (height - 44) / 2;
    ctx.fillStyle = '#10222d';
    ctx.fillRect(a, 24, b - a, height - 24);
    ctx.fillStyle = '#222c37';
    ctx.fillRect(0, 0, width, 24);
    ctx.font = '11px ui-monospace,monospace';
    const step =
      [1, 2, 5, 10, 20, 50, 100, 200, 500, 1000, 2000, 5000, 10000, 20000, 30000, 60000, 120000, 240000].find(
        (t) => xOf(t + zoomFrom) > 70,
      ) || 240000;
    for (let t = Math.ceil(zoomFrom / step) * step; t <= zoomFrom + span; t += step) {
      const x = xOf(t);
      ctx.fillStyle = '#344150';
      ctx.fillRect(Math.floor(x), 24, 1, height - 24);
      ctx.fillStyle = '#bdc7d1';
      ctx.fillText(
        (t / 1000).toFixed(step >= 1000 ? 0 : step >= 100 ? 1 : step >= 10 ? 2 : 3) + 's',
        x + 5,
        16,
      );
    }
    const gain = 10 ** (draft.gain_db / 20);
    const fadeIn = Math.min(draft.duration_ms, draft.processing?.fade_in_ms || 0);
    const fadeOut = Math.min(draft.duration_ms, draft.processing?.fade_out_ms || 0);
    const envelope = (t) =>
      (fadeIn ? Math.min(1, (t - from) / fadeIn) : 1) * (fadeOut ? Math.min(1, (to - t) / fadeOut) : 1);
    const heightFactor = $('Scale').getAttribute('aria-pressed') === 'true' ? displayGain : 1;
    if (peakAt) {
      for (let x = 0; x < width; x++) {
        const at = msOf(x),
          visible = at >= from && at < to;
        const { peak, rms } = peakAt(at, msOf(x + 1));
        const amount = visible ? gain * envelope(at) : 1;
        const h = Math.min(peak * amount * heightFactor, 1) * top;
        const body = Math.min(rms * amount * heightFactor, 1) * top;
        ctx.fillStyle = !visible ? '#374756' : peak * amount > 1 ? '#ffa477' : '#307d7a';
        ctx.fillRect(x, mid - h, 1, Math.max(1, h * 2));
        ctx.fillStyle = !visible ? '#506272' : '#70dcca';
        ctx.fillRect(x, mid - body, 1, Math.max(1, body * 2));
      }
    }
    ctx.fillStyle = '#11172099';
    ctx.fillRect(0, mid, width, 1);
    ctx.strokeStyle = '#ffae79';
    ctx.lineWidth = 1.5;
    ctx.beginPath();
    for (let x = Math.max(0, a); x <= Math.min(width, b); x++) {
      ctx.lineTo(x, mid - top * envelope(msOf(x)));
    }
    ctx.stroke();
    const shown = $('Range');
    shown.style.left = percent(from);
    shown.style.width = (100 * draft.duration_ms) / span + '%';
    for (const [name, x] of [
      ['Left', a],
      ['Right', b],
    ]) {
      const handle = $(name);
      handle.hidden = x < -0.1 || x > width + 0.1;
      handle.style.left = cap(x, 8, width - 8) + 'px';
    }
    $('Pan').max = sourceMs - span;
    $('Pan').value = zoomFrom;
    $('Pan').disabled = span >= sourceMs;
    $('Minus').disabled = span >= sourceMs;
    $('Plus').disabled = span <= Math.min(sourceMs, 20);
    $('Readout').textContent = time(draft.duration_ms);
  }
  function zoom(ms, point = zoomFrom + span / 2) {
    span = cap(Math.round(ms), Math.min(sourceMs, 20), sourceMs);
    zoomFrom = cap(Math.round(point - span / 2), 0, sourceMs - span);
    draw();
  }
  function sync() {
    $('In').value = draft.offset_ms;
    $('Out').value = end();
    $('In').max = end() - 1;
    $('Out').max = Math.min(sourceMs, draft.offset_ms + maxMs);
    $('Out').min = draft.offset_ms + 1;
    for (const [id, key] of Object.entries(keys)) {
      const value = id === 'Gain' ? draft.gain_db : (draft.processing?.[key] ?? (id === 'Gate' ? -80 : 0));
      $(id).value = value;
      if (id === 'Hum') continue;
      if (id.startsWith('Fade')) {
        $(id + 'Slider').max = draft.duration_ms;
        $(id).max = Math.max(value, draft.duration_ms);
      }
      $(id + 'Slider').value = value;
    }
    $('Clip').selectedOptions[0].textContent = caption(selected, changed());
    enable();
    draw();
  }
  function modified() {
    stopPreview();
    sync();
    status(
      changed() ? 'Unsaved edit. Save to hear this clip in the project.' : 'Matches the saved clip.',
      false,
      changed(),
    );
  }
  function trim(edge, at, partial = false) {
    const t = Math.round(at);
    if (edge === 'left') {
      const last = end();
      draft.offset_ms = cap(t, Math.max(0, last - maxMs), last - 1);
      draft.duration_ms = last - draft.offset_ms;
    } else if (edge === 'right') {
      draft.duration_ms = cap(t - draft.offset_ms, 1, Math.min(maxMs, sourceMs - draft.offset_ms));
    } else draft.offset_ms = cap(t, 0, sourceMs - draft.duration_ms);
    modified();
    if (!partial && (draft.offset_ms > zoomFrom + span || end() < zoomFrom))
      zoom(span, draft.offset_ms + draft.duration_ms / 2);
  }
  function drag(e) {
    if (e.button !== 0 || !draft) return;
    const width = limits().width;
    const from = draft.offset_ms,
      last = end();
    const x = e.clientX;
    const edge =
      e.target === $('Left')
        ? 'left'
        : e.target === $('Right')
          ? 'right'
          : e.target === $('Range')
            ? 'slip'
            : null;
    if (!edge) {
      const at = zoomFrom + (span * (x - limits().left)) / width;
      trim(at < (from + last) / 2 ? 'left' : 'right', at);
      return;
    }
    const target = $('Wave');
    target.setPointerCapture(e.pointerId);
    const original = { ...draft };
    target.onpointermove = (move) => {
      if (move.pointerId !== e.pointerId) return;
      const delta = ((move.clientX - x) * span) / width;
      trim(edge, (edge === 'right' ? last : from) + delta, true);
    };
    target.onpointercancel = () => {
      draft = original;
      modified();
    };
    target.onlostpointercapture = () => {
      target.onpointercancel = target.onpointermove = null;
    };
  }

  function clearMicrophone() {
    const active = mic;
    mic = null;
    if (!active) return;
    clearTimeout(active.timer);
    active.stream?.getTracks().forEach((t) => t.stop());
    active.input?.disconnect();
    active.node?.disconnect();
    active.node?.port.close();
    active.ctx?.close().catch(() => {});
  }
  function discard() {
    stopPreview();
    clearMicrophone();
    take = null;
    $('Capture').hidden = true;
    $('Record').textContent = 'Record mic';
    $('Record').setAttribute('aria-pressed', 'false');
    status('Recording discarded.');
    enable();
  }
  function finishCapture() {
    if (!mic || mic.finishing) return;
    if (!mic.node) {
      discard();
      return;
    }
    const active = mic;
    active.finishing = true;
    active.stream.getTracks().forEach((t) => t.stop());
    active.node.port.postMessage('stop');
    clearTimeout(active.timer);
    active.timer = setTimeout(() => review(active), 1000);
  }
  function review(active) {
    if (mic !== active) return;
    clearMicrophone();
    if (active.frames < active.ctx.sampleRate / 20) {
      discard();
      status('Record a longer phrase to save this take.', true);
      return;
    }
    take = wavBlob(active.chunks, active.frames, active.ctx.sampleRate);
    $('Record').textContent = 'Record mic';
    $('Record').setAttribute('aria-pressed', 'false');
    $('MicLevel').hidden = true;
    $('MicLabel').textContent = 'Local take';
    $('Title').value = 'Microphone take';
    for (const id of ['Title', 'Replay', 'Keep']) $(id).hidden = false;
    enable();
    status(
      'Review, then keep and add the take before leaving Audio Editor. Unsaved recordings stay in this tab.',
    );
  }
  async function record() {
    if (mic) {
      finishCapture();
      return;
    }
    if (take || submitting) return;
    if (!navigator.mediaDevices?.getUserMedia || !globalThis.AudioWorkletNode) {
      status(
        'Recording needs microphone access on HTTPS or localhost in a current browser. You can import a file here.',
        true,
      );
      return;
    }
    stopMain();
    stopPreview();
    const active = (mic = { frames: 0, chunks: [] });
    $('Capture').hidden = false;
    $('MicTime').textContent = time(0);
    $('MicLevel').hidden = false;
    $('MicLevel').value = 0;
    $('MicLabel').textContent = 'Waiting for microphone…';
    $('Record').setAttribute('aria-pressed', 'true');
    $('Record').textContent = 'Cancel';
    for (const id of ['Title', 'Replay', 'Keep']) $(id).hidden = true;
    enable();
    try {
      // Capture at a fixed supported rate. No microphone audio goes to speakers.
      const ctx = (active.ctx = new AudioContext({ sampleRate: 44100 }));
      const ready = ctx.resume();
      await Promise.all([ctx.audioWorklet.addModule(import.meta.url), ready]);
      if (mic !== active) return;
      const stream = await navigator.mediaDevices.getUserMedia({
        audio: { channelCount: 1, echoCancellation: false, noiseSuppression: false, autoGainControl: false },
      });
      if (mic !== active) {
        stream.getTracks().forEach((track) => track.stop());
        return;
      }
      active.stream = stream;
      const input = (active.input = ctx.createMediaStreamSource(stream));
      const node = (active.node = new AudioWorkletNode(ctx, recorderName, {
        numberOfInputs: 1,
        numberOfOutputs: 1,
        outputChannelCount: [1],
        channelCount: 1,
        channelCountMode: 'explicit',
      }));
      node.port.onmessage = ({ data }) => {
        if (mic !== active) return;
        if (data === null) {
          review(active);
          return;
        }
        active.chunks.push(data);
        active.frames += data.length;
        let peak = 0;
        for (const sample of data) peak = Math.max(peak, Math.abs(sample));
        $('MicTime').textContent = time((active.frames * 1000) / ctx.sampleRate);
        $('MicLevel').value = peak;
        $('MicLabel').textContent =
          peak > 0.995 ? 'Input clipping · lower input level' : 'Recording · mono 44.1 kHz';
      };
      node.onprocessorerror = () => {
        if (mic !== active) return;
        review(active);
        status('Microphone interrupted. Check the device and recorded length.', true);
      };
      stream.getTracks().forEach(
        (track) =>
          (track.onended = () => {
            if (mic === active) finishCapture();
          }),
      );
      input.connect(node);
      // The processor reads input only. Its silent output keeps the audio graph running.
      node.connect(ctx.destination);
      active.timer = setTimeout(() => {
        if (mic === active) finishCapture();
      }, 240000);
      $('Record').textContent = 'Stop recording';
      status('Recording locally for up to four minutes. Stop to review.');
    } catch (e) {
      if (mic !== active) return;
      discard();
      status(
        e.name === 'NotAllowedError'
          ? 'Microphone permission denied. Allow access or import a file.'
          : 'Microphone unavailable. Connect an input or import an audio file.',
        true,
      );
    }
  }
  function stop() {
    stopPreview();
    if (mic) finishCapture();
  }
  function suspend() {
    if (mic || take) discard();
    else stopPreview();
  }
  function close() {
    window.removeEventListener('pagehide', suspend);
    stopPreview();
    clearMicrophone();
    observer?.disconnect();
    if (host?.querySelector('.ae')) host.replaceChildren();
    host = session = peakAt = draft = selected = take = observer = null;
    items = [];
    submitting = false;
  }
  async function submit(task, message) {
    if (submitting || mic) return;
    stopPreview();
    const ticket = session;
    submitting = true;
    enable();
    status(message);
    try {
      await task();
      if (ticket === session) status('Check the project status for the result.');
    } catch (e) {
      if (ticket === session) status(e.message || 'Unable to complete the edit.', true);
    } finally {
      if (ticket === session) {
        submitting = false;
        enable();
      }
    }
  }
  function resetClip() {
    draft = structuredClone(selected.clip);
    sync();
  }
  async function pick(index) {
    stopPreview();
    if (selected) selected.unsaved = changed() ? draft : null;
    const row = (selected = items[index]);
    const clip = row.clip,
      s = row.score;
    const meta = getCatalog().assets.find((a) => a.take_id === clip.take_id);
    const offsetEnd = clip.offset_ms + clip.duration_ms;
    sourceMs = Math.max(offsetEnd, Math.round((meta?.duration || 0) * 1000));
    maxMs = Math.max(clip.duration_ms, Math.floor(scoreClock(s).msBetween(clip.start, scoreClock(s).length)));
    $('Clip').value = index;
    $('Meta').textContent = meta?.title || 'Retained recording';
    const bar = scoreClock(s).barAt(clip.start);
    $('Placement').textContent = 'Bar ' + bar + ' · tick ' + clip.start;
    peakAt = null;
    displayGain = 1;
    $('Scale').disabled = true;
    $('Scale').textContent = 'View ×1.0';
    zoomFrom = 0;
    span = sourceMs;
    if (row.unsaved) {
      draft = row.unsaved;
      sync();
    } else resetClip();
    status('Opening source…');
    try {
      const blob = await api('source', { take_id: clip.take_id });
      if (selected !== row) return;
      const buffer = await audio().decodeAudioData(await blob.arrayBuffer());
      if (selected !== row) return;
      peakAt = waveform(buffer);
      const sourcePeak = peakAt(0, sourceMs).peak;
      displayGain = sourcePeak > 0 ? cap(0.9 / sourcePeak, 1, 24) : 1;
      $('Scale').textContent = 'View ×' + displayGain.toFixed(1);
      $('Scale').disabled = displayGain === 1;
      $('Scale').setAttribute('aria-pressed', 'true');
      // Redraw without resetting a number the user is still typing.
      if (!meta) {
        sourceMs = Math.max(offsetEnd, Math.floor(buffer.duration * 1000));
        $('Out').max = Math.min(sourceMs, draft.offset_ms + maxMs);
        zoom(sourceMs);
      } else draw();
      if (mic || take || submitting || preview) return;
      if (changed()) status('Unsaved edit. Save to hear this clip in the project.', false, true);
      else
        status(
          'Source · ' +
            time(sourceMs) +
            ' · ' +
            (buffer.numberOfChannels === 1 ? 'Mono' : 'Stereo') +
            ' · pitch changes preserve duration.',
        );
    } catch (e) {
      if (selected === row && !mic && !take) status(e.message || 'Unable to read the source waveform.', true);
    }
  }
  function bind() {
    $('Choose').onclick = () => $('Import').click();
    $('Import').onchange = () => {
      const file = $('Import').files[0];
      $('Import').value = '';
      if (!file) return;
      const name =
        file.name
          .replace(/\.[^.]+$/, '')
          .trim()
          .slice(0, 80) || 'Imported audio';
      submit(() => importAudio(file, name), 'Importing audio…');
    };
    $('Source').onchange = enable;
    $('Add').onclick = () => submit(() => addAsset($('Source').value), 'Adding track…');
    $('Record').onclick = record;
    $('Discard').onclick = discard;
    $('Replay').onclick = () => listen('Replay');
    $('Keep').onclick = () =>
      submit(() => importAudio(take, $('Title').value.trim() || 'Microphone take'), 'Keeping the recording…');
    $('Clip').onchange = () => pick(+$('Clip').value);
    $('Wave').onpointerdown = drag;
    $('Plus').onclick = () => zoom(span / 2);
    $('Minus').onclick = () => zoom(span * 2);
    $('Fit').onclick = () => zoom(draft.duration_ms * 1.12, draft.offset_ms + draft.duration_ms / 2);
    $('Scale').onclick = () => {
      $('Scale').setAttribute('aria-pressed', String($('Scale').getAttribute('aria-pressed') !== 'true'));
      draw();
    };
    $('Pan').oninput = () => {
      zoomFrom = +$('Pan').value;
      draw();
    };
    $('In').onchange = () => trim('left', +$('In').value);
    $('Out').onchange = () => trim('right', +$('Out').value);
    $('Full').onclick = () => {
      draft.offset_ms = 0;
      draft.duration_ms = Math.min(maxMs, sourceMs);
      zoom(sourceMs);
      modified();
      if (maxMs < sourceMs)
        status('The source runs past the arrangement. Extend the score to use it all.', true);
    };
    for (const id of ['Left', 'Right']) {
      $(id).onkeydown = (e) => {
        if (!['ArrowLeft', 'ArrowRight'].includes(e.key)) return;
        e.preventDefault();
        const step = (e.shiftKey ? 10 : 1) * (e.key === 'ArrowLeft' ? -1 : 1);
        trim(id.toLowerCase(), (id === 'Left' ? draft.offset_ms : end()) + step);
      };
    }
    for (const [id, key] of Object.entries(keys)) {
      const apply = (input) => {
        const value = id === 'Hum' ? +input.value : cap(Math.round(+input.value), +input.min, +input.max);
        if (key === 'gain_db') draft.gain_db = value;
        else {
          draft.processing ??= {};
          if (value === (key === 'gate_db' ? -80 : 0)) delete draft.processing[key];
          else draft.processing[key] = value;
          if (!Object.keys(draft.processing).length) delete draft.processing;
        }
        modified();
      };
      $(id).onchange = () => apply($(id));
      if (id !== 'Hum') $(id + 'Slider').oninput = () => apply($(id + 'Slider'));
    }
    $('Listen').onclick = () => listen('Listen');
    $('Bypass').onclick = () => listen('Bypass');
    $('Save').onclick = () =>
      submit(() => {
        const { track, index } = selected;
        const clips = track.clips.slice();
        clips[index] = draft;
        return save(track.id, { clips });
      }, 'Saving clip settings…');
    $('Revert').onclick = () => {
      stopPreview();
      resetClip();
      status('Restored the saved clip.');
    };
  }
  function caption(row, dirty) {
    return row.track.name + ' · clip ' + (row.index + 1) + (dirty ? ' · draft' : '');
  }
  function show(container, trackId) {
    const score = getScore();
    const previous = selected;
    // Keep other local drafts across an edit when their saved clips still match.
    if (previous) previous.unsaved = changed() ? draft : null;
    const drafts = items.filter((t) => t.unsaved && t.score.project_id === score?.project_id);
    close();
    window.addEventListener('pagehide', suspend);
    host = container;
    session = {};
    host.innerHTML = layout();
    const sources = getCatalog()?.assets || [];
    $('Source').innerHTML =
      '<option value="">Choose from Library…</option>' +
      sources
        .map(
          (a) =>
            `<option value="${esc(a.take_id)}">${esc(a.title)} · ${time(Math.round(a.duration * 1000))}</option>`,
        )
        .join('');
    items = (score?.tracks || []).flatMap((track) =>
      track.clips.map((clip, index) => ({ clip, index, score, track })),
    );
    $('Empty').hidden = !!items.length;
    $('Main').hidden = !items.length;
    bind();
    enable();
    if (!items.length) {
      status('Import a recording of up to four minutes or use the microphone.');
      return;
    }
    for (const row of items) {
      const match = drafts.find(
        (old) =>
          old.track.id === row.track.id &&
          old.index === row.index &&
          JSON.stringify(old.clip) === JSON.stringify(row.clip),
      );
      if (match) row.unsaved = match.unsaved;
    }
    $('Clip').innerHTML = items
      .map((row, i) => `<option value="${i}">${esc(caption(row, row.unsaved))}</option>`)
      .join('');
    const first = items.findIndex((t) => t.track.id === trackId);
    const same =
      previous?.score.project_id === score.project_id
        ? items.findIndex((t) => t.track.id === previous.track.id && t.index === previous.index)
        : -1;
    const next = same >= 0 && (first < 0 || trackId === previous.track.id) ? same : Math.max(0, first);
    observer = new ResizeObserver(draw);
    observer.observe($('Wave'));
    pick(next);
  }
  return { show, stop, close, hasRecording: () => Boolean(mic || take) };
}
