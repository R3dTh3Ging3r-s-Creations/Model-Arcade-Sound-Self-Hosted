// Rendered comparisons are local to the open dialog. Both sides use the same
// track, clock and mix revision. Only A substitutes the earlier performance.
import { scoreClock } from './composer-clock.mjs';

const styles = `
#dialog:has(#auditionPanel){width:min(544px,94vw);max-height:92dvh;padding:18px}
#dialog:has(#auditionPanel) #heading{overflow-wrap:anywhere;flex:1;min-width:0}
#auditionPanel{display:grid;grid-template-columns:minmax(0,1fr);gap:12px;font-variant-numeric:tabular-nums}
#auditionPanel .pair{gap:6px}
#auditionPanel .strip{gap:5px}
#auditionPanel button{font-size:12px;min-height:33px}
#auditionPanel input[type=number]{width:100%}
#auditionPanel .au-switch{display:flex;gap:0;background:var(--well);border-radius:7px;padding:3px}
#auditionPanel .au-switch button{border:0;min-height:27px;padding:3px 10px}
#auditionPanel .au-switch button[aria-pressed=false]{background:transparent}
#auditionPanel button[aria-pressed=true]{background:var(--good);color:var(--bg)}
#auditionPanel .au-check{display:flex;align-items:center;gap:6px;flex-direction:row;cursor:pointer}
#auditionPanel input[type=checkbox]{min-height:0;width:16px;height:16px;margin:0;accent-color:var(--good)}
#auHistory{width:100%;text-overflow:ellipsis}
#auTakes{display:grid;gap:6px}
#auTakes button{padding:8px 10px;display:grid;grid-template-columns:64px minmax(0,1fr) 54px;gap:10px;min-height:54px;width:100%;text-align:left;background:var(--well);border-color:var(--line);color:var(--muted)}
#auTakes #auA{--take:var(--peach)}
#auTakes #auB{--take:var(--good)}
#auTakes button[aria-pressed=true]{background:color-mix(in srgb,var(--take) 7%,var(--well));border-color:var(--take);color:var(--take)}
#auRange{padding-block:10px;border-block:1px solid var(--line)}
#auTakes .au-wave{color:var(--take)}
#auTakes button[aria-pressed=false] .au-wave{opacity:.65}
#auStatus{min-height:2.8em}
@media(min-width:560px){#auRange{grid-template-columns:repeat(4,minmax(0,1fr))}#auRange label{justify-content:space-between}}
#auTakes svg{display:block;width:100%;height:34px}
#auTakes .au-wave{position:relative;overflow:hidden}
#auTakes .au-wave:after{content:'';position:absolute;inset-block:0;left:var(--progress,0%);width:2px;background:var(--ink)}
#auTakes small{font-size:11px;color:inherit;text-align:right}
#auTakes b{display:block;font-size:13px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
#auTime{font:12px ui-monospace,monospace;white-space:nowrap;color:var(--muted)}
#auSeek{flex:1;min-width:50px}
#auStatus[data-warning]{color:var(--peach)}
#auStatus{line-height:1.5;overflow-wrap:anywhere}
#auActions #auPlay{flex:1;min-width:0}
@media(max-width:460px){
 #dialog:has(#auditionPanel){padding:14px}
 #auditionPanel{gap:9px}
 #auditionPanel button{padding-inline:7px}
 #auditionPanel #auTakes button{gap:8px}
 #auditionPanel #auActions{gap:5px}
 #auActions button svg{width:14px}
}
`;

// Start at the playhead's bar. An exceptionally slow, long bar can itself exceed 30 s.
export function listeningRange(clock, cursor) {
  cursor = Math.min(cursor, clock.length - 1);
  const bar = clock.barAt(cursor);
  const start = clock.barStart(bar);
  const end = Math.min(clock.length, clock.barStart(bar + 2));
  if (clock.msBetween(start, end) <= 30000) return { start, end };
  const next = clock.barStart(bar + 1);
  if (clock.msBetween(start, next) <= 30000) return { start, end: next };
  return { start: cursor, end: Math.min(clock.length, Math.floor(clock.after(cursor, 30000))) };
}

export function inspectTake(buffer) {
  const peaks = new Float32Array(144);
  let sum = 0;
  for (let channel = 0; channel < buffer.numberOfChannels; channel++) {
    const samples = buffer.getChannelData(channel);
    for (let i = 0; i < samples.length; i++) {
      const x = samples[i],
        bin = Math.floor((i * peaks.length) / samples.length);
      peaks[bin] = Math.max(peaks[bin], Math.abs(x));
      sum += x * x;
    }
  }
  return { buffer, peaks, rms: Math.sqrt(sum / (buffer.length * buffer.numberOfChannels)) };
}
// Never boost a quiet source or turn the other side down to silence.
const silent = (take) => take.rms < 1e-5;
export function levelMatch(a, b) {
  if (!a || !b || silent(a) || silent(b)) return [1, 1];
  const ref = Math.min(a.rms, b.rms);
  return [ref / a.rms, ref / b.rms];
}

export function createAudition({ root, dialog, api, audio, field, icon, getScore, part, cursor, reload }) {
  const $ = root.getElementById;
  let phrase, dispose;
  const close = () => dispose?.();
  function remember(score, { track_id, start, end }) {
    phrase = { project: score.project_id, revision: score.revision, track_id, start, end };
  }
  function open({ autoplay = false } = {}) {
    close();
    const score = getScore(),
      track = part(),
      clock = scoreClock(score);
    const { project_id, revision } = score;
    const address = { project_id, revision, track_id: track.id };
    const saved =
      phrase?.project === project_id && phrase.revision === revision && phrase.track_id === track.id
        ? phrase
        : null;
    const here = listeningRange(clock, cursor());
    const initial = saved || here;
    const row = (
      key,
      label,
    ) => `<button id="au${key}" aria-pressed="false" title="Listen to ${label} (${key})">
      <span><b>${key} · <span data-version></span></b>${label}</span>
      <span class="au-wave"><svg aria-hidden="true" viewBox="0 0 288 40" preserveAspectRatio="none"><path stroke="currentColor" fill="none" stroke-width="1.45"/></svg></span>
      <small></small></button>`;
    dialog(
      'Audition · ' + track.name,
      `<style>${styles}</style>
    <section id="auditionPanel">
     <div class="pair">
       <div class="au-switch" role="group" aria-label="Listen to">
        <button id="auMix" aria-pressed="true">In mix</button><button id="auSolo" aria-pressed="false">Solo</button>
       </div>
       <div class="strip"><button id="auHere">At playhead</button>${saved ? '<button id="auPhrase">Last phrase</button>' : ''}</div>
     </div>
     <div class="two" id="auRange">
       ${field('first', 'First bar', clock.barAt(initial.start), 1, score.bars)}
       ${field('last', 'Through bar', clock.barAt(initial.end - 1), 1, score.bars)}
       ${field('start', 'Start tick', initial.start, 0, clock.length - 1)}
       ${field('end', 'End tick (excluded)', initial.end, 1, clock.length)}
     </div>
     <div class="pair"><label for="auHistory">Compare this part with</label>
       <label class="au-check" id="auLevels" title="Reduce the louder side to match the quieter side by RMS">
        <input type="checkbox" id="auMatch" checked>Match levels
       </label>
     </div>
     <select id="auHistory"><option value="">Current only · v${revision}</option></select>
     <small id="auScope"></small>
     <div id="auTakes" role="group" aria-label="Switch versions" hidden>${row('A', 'Earlier')}${row('B', 'Current')}</div>
     <div class="strip"><input id="auSeek" type="range" step=".001" min="0" value="0" aria-label="Position in rendered audio" disabled>
      <output id="auTime" for="auSeek"></output>
     </div>
     <div class="strip" id="auActions">
       <button id="auPlay" class="primary" disabled>Render &amp; play</button>
       <button id="auStop" aria-label="Stop audition" title="Stop audition" disabled>${icon('stop')}</button>
       <button id="auLoop" aria-pressed="false">${icon('loop')}Loop</button>
     </div>
     <small id="auStatus" role="status">Checking project history…</small>
     <button id="auReload" hidden>Reload from Sound</button>
    </section>`,
    );
    const panel = $('auditionPanel'),
      modal = $('dialog');
    const el = (id) => panel.querySelector('#au' + id);
    const history = el('History'),
      time = el('Time'),
      play = el('Play'),
      stop = el('Stop'),
      seek = el('Seek'),
      status = el('Status');
    const range = Object.fromEntries(
      [...el('Range').querySelectorAll('input')].map((input) => [input.name, input]),
    );
    let solo = false,
      loop = false,
      selected = 'B',
      offset = 0,
      duration = 0,
      playback,
      frame,
      rendering = true,
      stale = false;
    let takes = {},
      scrubContext;
    const current = () =>
      dispose === release && modal.open && panel.isConnected && getScore() === score && part() === track;
    function message(text, warn = false) {
      status.textContent = text;
      status.toggleAttribute('data-warning', warn);
    }
    function checkRevision(versions) {
      if (versions[0]?.revision === revision) return true;
      stale = true;
      rendering = false;
      halt();
      el('Reload').hidden = false;
      message('The project has changed. Reload before comparing versions.', true);
      return false;
    }
    el('Reload').onclick = () => {
      modal.close();
      reload();
    };
    function release() {
      if (dispose !== release) return;
      dispose = null;
      halt();
      takes = {};
      modal.removeEventListener('close', onclose);
      if (modal.open && panel.isConnected) modal.close();
      panel.remove();
    }
    const onclose = () => {
      if (!modal.open) release();
    };
    dispose = release;
    modal.addEventListener('close', onclose);

    function when() {
      if (!playback) return offset;
      const elapsed = Math.max(0, playback.ctx.currentTime - playback.at) + offset;
      return loop ? elapsed % duration : Math.min(duration, elapsed);
    }
    function position(t) {
      seek.value = t;
      time.value = `${t.toFixed(2)} / ${duration.toFixed(2)} s`;
      el('Takes').style.setProperty('--progress', duration ? (100 * t) / duration + '%' : '0%');
    }
    function follow() {
      if (!current()) return release();
      position(when());
      frame = requestAnimationFrame(follow);
    }
    function halt(keep = false) {
      scrubContext = null;
      cancelAnimationFrame(frame);
      offset = keep ? when() : 0;
      if (playback) {
        for (const { source, gain } of playback.nodes) {
          source.onended = null;
          const now = playback.ctx.currentTime;
          gain.gain.cancelScheduledValues(now);
          gain.gain.setTargetAtTime(0, now, 0.003);
          source.stop(now + 0.018);
        }
        playback = null;
      }
      position(offset);
      refresh();
    }
    function levels() {
      const [A, B] = el('Match').checked ? levelMatch(takes.A, takes.B) : [1, 1];
      return { A, B };
    }
    function select(key) {
      selected = key;
      const volume = levels();
      for (const [label, take] of Object.entries(takes)) {
        const row = el(label);
        row.setAttribute('aria-pressed', key === label);
        row.querySelector('small').textContent = silent(take)
          ? 'Silent'
          : (Math.round(200 * Math.log10(volume[label])) / 10).toFixed(1) + ' dB';
      }
      if (!playback) return;
      // Both sources stay on the same audio clock. Swap by crossfading their gains.
      for (const { gain, key: side } of playback.nodes) {
        gain.gain.setTargetAtTime(side === key ? volume[side] : 0, playback.ctx.currentTime, 0.004);
      }
    }
    function start(ctx) {
      const at = ctx.currentTime + 0.025,
        volume = levels();
      if (offset >= duration) offset = 0;
      const nodes = Object.entries(takes).map(([key, take]) => {
        const source = ctx.createBufferSource(),
          gain = ctx.createGain();
        source.buffer = take.buffer;
        source.loop = loop;
        gain.gain.value = selected === key ? volume[key] : 0;
        source.connect(gain).connect(ctx.destination);
        source.start(at, offset);
        return { key, source, gain };
      });
      playback = { ctx, at, nodes };
      nodes[0].source.onended = () => {
        if (playback?.nodes === nodes) halt();
      };
      follow();
      refresh();
    }
    el('Loop').onclick = () => {
      if (playback && loop) {
        offset = when();
        playback.at = playback.ctx.currentTime;
      }
      loop = !loop;
      el('Loop').setAttribute('aria-pressed', loop);
      for (const n of playback?.nodes || []) n.source.loop = loop;
    };
    stop.onclick = () => halt();
    seek.oninput = () => {
      const value = seek.valueAsNumber;
      // Pause during the drag. Allocate new sources only when the position is committed.
      if (playback) {
        const ctx = playback.ctx;
        halt();
        scrubContext = ctx;
      }
      offset = value;
      position(offset);
      refresh();
    };
    seek.onchange = () => {
      const ctx = scrubContext;
      scrubContext = null;
      if (ctx && current() && offset < duration) start(ctx);
    };
    el('Match').oninput = () => select(selected);
    for (const key of ['A', 'B']) el(key).onclick = () => select(key);
    panel.onkeydown = (e) => {
      if (e.altKey || e.ctrlKey || e.metaKey || e.target.matches('select,input[type=number]')) return;
      const key = e.key.toUpperCase();
      if ((key === 'A' || key === 'B') && takes.A) {
        e.preventDefault();
        select(key);
      }
    };
    function waveforms(pick = selected) {
      const top = Math.max(1e-6, ...Object.values(takes).map((t) => Math.max(...t.peaks)));
      el('Takes').hidden = !takes.B;
      el('A').hidden = !takes.A;
      for (const [key, take] of Object.entries(takes)) {
        const row = el(key);
        row.querySelector('[data-version]').textContent = 'v' + (key === 'B' ? revision : history.value);
        const path = Array.from(take.peaks, (peak, i) => {
          const h = Math.max(0.4, (18 * peak) / top);
          return `M${2 * i + 1} ${20 - h}v${2 * h}`;
        }).join('');
        row.querySelector('path').setAttribute('d', path);
      }
      select(pick);
    }

    function refresh() {
      const ready = takes.B && (!history.value || takes.A);
      const valid = duration > 0 && duration <= 30 + 1e-9;
      play.disabled = rendering || stale || !valid;
      play.innerHTML = stale
        ? 'Out of date'
        : rendering
          ? 'Preparing…'
          : playback
            ? icon('pause') + 'Pause'
            : icon('play') + (ready ? (offset ? 'Resume' : 'Play') : 'Render &amp; play');
      stop.disabled = !playback && !offset;
      seek.disabled = !ready || rendering || stale;
      el('Levels').hidden = !history.value;
      el('Match').disabled = Object.values(takes).some(silent);
      const locked = stale || rendering;
      for (const input of Object.values(range)) input.disabled = locked;
      for (const name of ['Mix', 'Solo', 'Here', 'Phrase']) if (el(name)) el(name).disabled = locked;
      history.disabled = locked || history.options.length === 1;
      el('Scope').textContent = solo
        ? 'Hear this part with its track effects, before mastering.'
        : history.value
          ? `Only this part changes. The rest of the mix stays at v${revision}.`
          : `Hear the saved mix at v${revision}, including mastering if enabled.`;
    }
    function changed(keepCurrent = false) {
      halt();
      takes = keepCurrent && takes.B ? { B: takes.B } : {};
      waveforms('B');
      const valid =
        Object.values(range).every((n) => n.validity.valid) && +range.end.value > +range.start.value;
      duration = valid ? clock.msBetween(+range.start.value, +range.end.value) / 1000 : 0;
      seek.max = duration;
      position(0);
      if (!valid) message('Choose a valid range. The end tick must follow the start.', true);
      else if (duration > 30 + 1e-9)
        message('Choose up to 30 seconds. Shorten the range by bar or tick.', true);
      else if (!solo && (track.mute || (!track.solo && score.tracks.some((t) => t.solo))))
        message('This part is muted in the mix. Choose Solo to hear it.', true);
      else
        message(
          history.value
            ? 'Render both versions, then switch with A and B while listening.'
            : 'Render up to 30 seconds from this saved version.',
        );
      refresh();
    }
    history.onchange = () => changed(true);
    el('Range').oninput = ({ target }) => {
      if (target.validity.valid) {
        const n = target.valueAsNumber;
        if (target.name === 'first') range.start.value = clock.barStart(n);
        if (target.name === 'last') range.end.value = clock.barStart(n + 1);
        if (target.name === 'start') range.first.value = clock.barAt(n);
        if (target.name === 'end') range.last.value = clock.barAt(n - 1);
      }
      changed();
    };
    function use(span) {
      range.start.value = span.start;
      range.end.value = span.end;
      range.first.value = clock.barAt(span.start);
      range.last.value = clock.barAt(span.end - 1);
      changed();
    }
    el('Here').onclick = () => use(here);
    if (saved) el('Phrase').onclick = () => use(saved);
    function mode(value) {
      if (solo === value) return;
      solo = value;
      el('Solo').setAttribute('aria-pressed', solo);
      el('Mix').setAttribute('aria-pressed', !solo);
      changed();
    }
    el('Solo').onclick = () => mode(true);
    el('Mix').onclick = () => mode(false);

    play.onclick = async () => {
      if (playback) return halt(true);
      if (rendering || stale) return;
      rendering = true;
      refresh();
      const request = { ...address, start_tick: +range.start.value, end_tick: +range.end.value, solo };
      const previous = +history.value;
      let ctx;
      async function render(source) {
        message(`Rendering ${solo ? 'solo' : 'mix'} · v${source || revision}…`);
        const blob = await api('render', source ? { ...request, source_revision: source } : request);
        if (!current()) return;
        return inspectTake(await ctx.decodeAudioData(await blob.arrayBuffer()));
      }
      try {
        ctx = audio();
        await ctx.resume();
        if (!current()) return;
        if (!takes.B) takes.B = await render();
        if (!current()) return;
        if (previous && !takes.A) takes.A = await render(previous);
        if (!current()) return;
        const { versions } = await api('history', { project_id });
        if (!current() || !checkRevision(versions)) return;
        if (takes.A && takes.A.buffer.length !== takes.B.buffer.length) {
          takes = {};
          waveforms('B');
          throw Error('Rendered versions have different durations. Try again.');
        }
        duration = takes.B.buffer.duration;
        seek.max = duration;
        waveforms();
        if (Object.values(takes).some(silent))
          message(
            'A rendered part is silent. Check the range, mutes and routing. Level matching is off.',
            true,
          );
        else
          message(
            previous
              ? 'Switch with A and B during playback. Level matching affects listening only.'
              : 'Rendered audio · the saved project is unchanged.',
          );
        start(ctx);
      } catch (error) {
        if (!current()) return;
        if (error.status === 409) {
          checkRevision([]);
          return;
        }
        if (error.status === 404 && previous && takes.B && !takes.A) {
          history.value = '';
          changed(true);
          message(
            `This part is unavailable in v${previous}. Choose another version or play the current one.`,
            true,
          );
        } else message(error.message || 'Could not render this range. Try again.', true);
      } finally {
        if (current()) {
          rendering = false;
          refresh();
          // Disabling Play during the render sheds focus and would swallow A/B shortcuts.
          if (playback && !panel.contains(root.activeElement)) play.focus({ preventScroll: true });
        }
      }
    };
    refresh();
    api('history', { project_id })
      .then(({ versions }) => {
        if (!current() || !checkRevision(versions)) return;
        for (const item of versions) {
          if (item.revision >= revision) continue;
          history.add(new Option(`v${item.revision} · ${item.summary}`, String(item.revision)));
        }
        if (saved && history.options.length > 1) history.selectedIndex = 1;
        rendering = false;
        changed();
        if (autoplay && saved && history.value) play.click();
      })
      .catch((error) => {
        if (!current()) return;
        rendering = false;
        changed();
        message('History unavailable. ' + error.message, true);
      });
  }
  return {
    open,
    close,
    remember,
    reset() {
      close();
      phrase = null;
    },
  };
}
