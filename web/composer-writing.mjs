import { scoreClock } from './composer-clock.mjs';
import { engrave, keyAt, keyName, spell } from './composer-notation.mjs';

const esc = (s) =>
  String(s)
    .replaceAll('&', '&amp;')
    .replaceAll('<', '&lt;')
    .replaceAll('>', '&gt;')
    .replaceAll('"', '&quot;');
const modes = ['Harmony', 'Drums', 'Humanize', 'Tempo & key', 'Sections'];
const stepNames = [
  'Acoustic kick',
  'Kick',
  'Side stick',
  'Snare',
  'Clap',
  'Electric snare',
  'Floor tom',
  'Closed hat',
  'High floor',
  'Pedal hat',
  'Low tom',
  'Open hat',
  'Low mid tom',
  'High mid tom',
  'Crash',
  'High tom',
  'Ride',
  'China',
  'Ride bell',
  'Tambourine',
  'Splash',
  'Cowbell',
  'Crash 2',
  'Vibraslap',
  'Ride 2',
  'High bongo',
  'Low bongo',
  'Muted conga',
  'Open conga',
  'Low conga',
  'High timbale',
  'Low timbale',
  'High agogo',
  'Low agogo',
  'Cabasa',
  'Maracas',
  'Short whistle',
  'Long whistle',
  'Short güiro',
  'Long güiro',
  'Claves',
  'High woodblock',
  'Low woodblock',
  'Muted cuíca',
  'Open cuíca',
  'Muted triangle',
  'Triangle',
];
const drumName = (pitch) => stepNames[pitch - 35];
const kits = [
  'drums',
  'room_kit',
  'power_kit',
  'electronic_kit',
  'kit_808',
  'jazz_kit',
  'brush_kit',
  'orchestra_kit',
];
const quality = {
  major: [0, 4, 7],
  minor: [0, 3, 7],
  diminished: [0, 3, 6],
  augmented: [0, 4, 8],
  sus2: [0, 2, 7],
  sus4: [0, 5, 7],
  7: [0, 4, 7, 10],
  maj7: [0, 4, 7, 11],
  min7: [0, 3, 7, 10],
};
const suffix = {
  major: '',
  minor: 'm',
  diminished: '°',
  augmented: '+',
  sus2: 'sus2',
  sus4: 'sus4',
  7: '7',
  maj7: 'maj7',
  min7: 'm7',
};
const scales = { major: [0, 2, 4, 5, 7, 9, 11], minor: [0, 2, 3, 5, 7, 8, 10] };
const degrees = ['I', 'II', 'III', 'IV', 'V', 'VI', 'VII'];
export function stepTick(begin, end, i, steps, swing) {
  const a = begin + Math.floor((i * (end - begin)) / steps),
    b = begin + Math.floor(((i + 1) * (end - begin)) / steps);
  return i % 2 ? a + Math.floor(((b - a) * swing) / 100) : a;
}
const field = (id, title, value, min, max) =>
  `<label>${title}<input id="${id}" type="number" min="${min}" max="${max}" value="${value}" required></label>`;
const option = (items, current) =>
  items
    .map((item) => {
      const [val, name] = Array.isArray(item) ? item : [item, item];
      return `<option value="${esc(val)}" ${val === current ? 'selected' : ''}>${esc(name)}</option>`;
    })
    .join('');
const menu = (id, title, items, current) =>
  `<label>${title}<select id="${id}">${option(items, current)}</select></label>`;
const toggle = (id, title, value) =>
  `<label class="ws-check"><input id="${id}" type="checkbox" ${value ? 'checked' : ''}>${title}</label>`;
const range = (id, title, value, min, max, unit = '') =>
  `<label class="ws-range"><span class="pair">${title}<output for="${id}">${value}${unit}</output></span><input id="${id}" type="range" min="${min}" max="${max}" value="${value}"></label>`;
const timing = (seconds) =>
  Math.floor(seconds / 60) + ':' + String(Math.floor(seconds) % 60).padStart(2, '0');
const triad = (degree) => ({ degree, quality: 'diatonic', octave: 3, velocity: 84, inversion: 0 });
export function voicing(chord, key) {
  const base = (chord.octave + 1) * 12 + key.tonic;
  const note = (i) => base + 12 * Math.floor(i / 7) + scales[key.mode][i % 7];
  const degree = chord.degree - 1;
  const tones =
    chord.quality === 'diatonic'
      ? [0, 2, 4].map((i) => note(i + degree))
      : quality[chord.quality].map((i) => note(degree) + i);
  const pitches = tones.slice(chord.inversion).concat(tones.slice(0, chord.inversion).map((p) => p + 12));
  const triadType = tones[1] - tones[0] === 4 ? 'major' : tones[2] - tones[0] === 7 ? 'minor' : 'diminished';
  const name = (p) => spell(p, key).name;
  return {
    pitches,
    label:
      name(tones[0]) +
      suffix[chord.quality === 'diatonic' ? triadType : chord.quality] +
      (chord.inversion ? '/' + name(pitches[0]) : ''),
    roman:
      triadType === 'major'
        ? degrees[degree]
        : degrees[degree].toLowerCase() + (triadType === 'diminished' ? '°' : ''),
  };
}
const styles = `
#writing{container-type:inline-size;display:grid;gap:12px;grid-template-columns:minmax(0,1fr);padding:12px 15px 15px;background:var(--bg)}
#writing button{min-height:30px;font-size:12px}
#writing .ws-tabs{display:flex;gap:4px;overflow:auto;max-width:100%;padding:3px;border:1px solid var(--line);border-radius:8px;background:var(--panel)}
#writing .ws-tabs button{border:none;background:none;color:var(--muted);padding:3px 12px;flex:none}
#writing .ws-tabs button[aria-pressed=true]{background:var(--surface);color:var(--accent);box-shadow:0 1px 3px #03060940}
#writing .ws-tabs button:hover{color:var(--ink);background:var(--hot)}
#writing .ws-tabline{display:flex;gap:10px;justify-content:space-between;align-items:center;flex-wrap:wrap}
#writing .ws-note{font-size:12px;color:var(--muted)}
#writing .ws-tabline h2{font-size:14px}
#writing label{gap:4px}
#writing .ws-controls{display:flex;flex-wrap:wrap;align-items:end;gap:9px}
#writing .ws-check{flex-direction:row;gap:6px;align-items:center;min-height:30px;cursor:pointer;color:var(--ink)}
#writing .ws-check input{width:15px;height:15px;min-height:0;margin:0;accent-color:var(--accent)}
#writing .ws-range{min-width:115px;max-width:195px;flex:1}
#writing .ws-bar label{flex-direction:row;align-items:center}
#writing .ws-bar input{width:62px}
#writing .ws-bar button{min-width:30px}
#writing .ws-tabline .ws-stamp{font:12px ui-monospace,monospace;color:var(--accent)}
#writing form{margin:0}
#writing .ws-foot{border-top:1px solid var(--line);padding-top:10px}
#writing .ws-flow{display:flex;gap:6px;min-width:0;overflow:auto;align-items:stretch;padding:3px 1px}
#writing .ws-flow button{background:var(--panel);text-align:left;display:flex;align-items:start;flex-direction:column;gap:2px;flex:1 0 auto;padding:8px 12px}
#writing .ws-flow button:hover{background:var(--surface)}
#writing .ws-flow b{font-size:17px;line-height:1.32}
#writing .ws-flow button[aria-pressed=true]{color:var(--accent);border-color:var(--accent);background:color-mix(in srgb,var(--accent) 10%,var(--panel))}
#writing .ws-flow button[aria-current=true]{box-shadow:inset 0 -3px var(--peach)}
#writing .ws-flow small{font-size:11px}
#writing .ws-flow .ws-add{flex:0 0 auto;min-width:46px;align-items:center;font-size:19px;color:var(--muted);border-style:dashed}
#writing .ws-scale{display:grid;grid-template-columns:repeat(7,minmax(0,1fr));gap:6px}
#writing .ws-scale button{background:var(--surface);color:var(--ink);gap:7px;min-height:38px}
#writing .ws-scale button:hover{border-color:var(--accent)}
#writing .ws-scale button[aria-pressed=true]{color:var(--bg);background:var(--accent)}
#writing .ws-scale button[aria-pressed=true] small{color:inherit}
#writing .ws-scale strong{font-size:15px}
#writing .ws-ink{color:var(--accent)}
#writing .ws-sequence{display:grid;grid-template-columns:108px repeat(var(--steps),minmax(26px,1fr));gap:4px;min-width:0;overflow:auto;padding:3px 3px 6px 0}
#writing .ws-sequence>button{padding:0;position:relative;border-radius:4px;min-height:28px}
#writing .ws-sequence .ws-cell{background:var(--panel);color:var(--ink);border-color:var(--line);font:11px ui-monospace,monospace}
#writing .ws-sequence .ws-cell:hover{border-color:var(--ink)}
#writing .ws-sequence .ws-cell.beat{background:var(--surface)}
#writing .ws-sequence .ws-cell[aria-pressed=true]{background:color-mix(in srgb,var(--row-tint) var(--level),var(--panel));color:var(--bg);font-weight:700;border-color:transparent}
#writing .ws-sequence .ws-current{box-shadow:inset 0 0 0 2px var(--peach)}
#writing .ws-sequence .ws-step{text-align:center;color:var(--muted);font:11px ui-monospace,monospace}
#writing .ws-sequence .ws-drum{display:flex;align-items:center;gap:2px;position:sticky;left:0;background:var(--bg);z-index:1}
#writing .ws-drum button{padding:2px;border:0;min-height:26px;background:none}
#writing .ws-drum button:first-child{justify-content:start;color:var(--row-tint);flex:1;overflow:hidden}
#writing .ws-drum button:last-child{color:var(--muted);font-size:16px}
#writing .ws-drum button:hover{background:var(--hot)}
#writing .ws-drum-grid{min-width:0;max-height:310px;overflow:auto}
#writing .ws-plot{background:var(--panel);border:1px solid var(--line);border-radius:6px;min-width:0;position:relative;color:var(--accent);cursor:crosshair;overflow:hidden}
#writing .ws-plot svg{display:block;width:100%;height:62px}
#writing .ws-plot b{position:absolute;background:var(--peach);pointer-events:none;inset-block:0;width:1px}
#writing .ws-plot .ws-selection{border:1px dashed var(--muted);background:transparent}
#writing .ws-points button{max-width:195px;flex-basis:130px}
#writing .ws-points b{font-size:13px}
#writing .ws-points span{color:var(--good);font-size:12px}
#writing .ws-points .crop{max-width:100%}
#writing .ws-paper{--paper:#fcf8ed;overflow:auto;min-width:0;background:var(--paper);color:#172838;border-radius:6px}
#writing .notation{display:block;cursor:pointer;width:100%;margin-inline:auto}
#writing .notation .folio{font:600 12px system-ui,sans-serif;fill:#42685f}
#writing .notation .engraved:is(:focus-visible,:hover){color:#0a8270;fill:currentColor;stroke:#0a8270;outline-color:#0a8270}
#writing .notation .engraved[data-sounding]{color:#bf481a;fill:currentColor}
#writing #activeMeasure{fill:#519f8a20}
#writing #inkCursor{stroke:#dc5828}
#writing button.primary:hover:enabled{background:color-mix(in srgb,var(--peach) 90%,white);color:var(--bg)}
#writing .ws-kicker{font-size:11px;text-transform:uppercase;font-weight:650;letter-spacing:.09em;color:var(--muted)}
@container(max-width:640px){
#writing .ws-tabs{width:100%;flex-wrap:wrap}
#writing .ws-tabs button{flex:1 0 auto}
#writing .ws-tabs button{padding-inline:9px}
#writing .ws-scale button{flex-direction:column;gap:2px;font-size:12px;padding:4px 1px;min-height:45px}
#writing .ws-scale strong{font-size:13px}
#writing .ws-sequence{grid-template-columns:96px repeat(var(--steps),34px)}
#writing .ws-sequence>button{min-height:34px}
#writing .ws-plot svg{height:49px}
}
`;

export function createWriting({
  root,
  score,
  part,
  info,
  cursor,
  change,
  tell,
  seek,
  edit,
  focusNote,
  preview,
  clearSelection,
}) {
  const $ = root.getElementById;
  let cancelPreview, returnToProgression;
  let project,
    track,
    song,
    selected,
    clock,
    panel,
    onTick,
    bar,
    tool,
    clef,
    barsShown,
    progression,
    slot,
    times,
    drums;
  function reset() {
    cancelPreview?.();
    project = track = song = selected = panel = clock = returnToProgression = null;
    bar = 1;
    tool = null;
    onTick = null;
    drums = progression = null;
    barsShown = 0;
    clef = 'auto';
  }
  const kit = (t) => kits.includes(t.instrument);
  const percussion = (t) => !!info(t.instrument)?.percussion;
  function position(tick) {
    if (panel?.isConnected) onTick?.(tick);
  }
  const here = () => Math.min(song.bars, clock.barAt(cursor()));
  function readout(id, unit = '') {
    const field = $(id);
    field.oninput = () => (field.closest('label').querySelector('output').value = field.value + unit);
  }
  function commit(action, body) {
    if (!edit()) return;
    cancelPreview?.();
    return change(body, action, clearSelection);
  }
  function setMap(name, entry) {
    const values = (song[name] || []).filter((row) => row.bar !== bar);
    if (entry) values.push({ bar, ...entry });
    commit('edit', { settings: { [name]: values.sort((a, b) => a.bar - b.bar) } });
  }
  function trackWarning(message, type) {
    const other = song.tracks.find(type);
    $('writeBody').innerHTML =
      `<div class="flex"><p>${message}</p><button id="usePart">${other ? 'Use ' + esc(other.name) : '+ Track'}</button></div>`;
    $('usePart').onclick = () => {
      if (other) root.querySelector(`[data-select="${other.id}"]`).click();
      else $('add').click();
    };
  }
  function move(number) {
    if (!edit()) return;
    returnToProgression = null;
    bar = Math.min(song.bars, Math.max(1, Math.floor(number)));
    seek(clock.barStart(bar));
    write();
  }
  function switchTool(name) {
    if (name === 'Harmony' && returnToProgression) bar = returnToProgression;
    if (name !== 'Tempo & key') returnToProgression = null;
    tool = name;
    write();
  }
  function write() {
    cancelPreview?.();
    onTick = null;
    const meter = clock.at(clock.barStart(bar));
    panel.innerHTML = `<div class="ws-tabline">
      <div class="ws-tabs" role="group" aria-label="Writing tools">${modes.map((m, i) => `<button data-tool="${i}" aria-pressed="${tool === m}">${esc(m)}</button>`).join('')}</div>
      <div class="strip ws-bar"><button id="prevWrite" aria-label="Previous bar" ${bar <= 1 ? 'disabled' : ''}>‹</button>
       ${field('writeBar', 'Bar', bar, 1, song.bars)}
       <button id="nextWrite" aria-label="Next bar" ${bar >= song.bars ? 'disabled' : ''}>›</button>
       <button id="writeHere" title="Use the bar at the playhead">At playhead</button></div>
     </div><div class="stack" id="writeBody"></div>`;
    for (const button of panel.querySelectorAll('[data-tool]'))
      button.onclick = () => switchTool(modes[+button.dataset.tool]);
    $('prevWrite').onclick = () => move(bar - 1);
    $('nextWrite').onclick = () => move(bar + 1);
    $('writeHere').onclick = () => move(here());
    $('writeBar').onchange = (e) => move(+e.target.value);
    const active = panel.querySelector('[data-tool][aria-pressed=true]');
    active.parentElement.scrollLeft = Math.max(0, active.offsetLeft - active.parentElement.offsetLeft - 24);
    const body = $('writeBody');
    $('help').textContent =
      `${selected.name} · ${keyName(keyAt(song, bar))} · ${meter.beats}/${meter.unit} · ${Math.round(meter.bpm)} BPM`;
    if (tool === 'Tempo & key') conductor(body, meter);
    else if (tool === 'Sections') sections(body);
    else if (tool === 'Drums') rhythm(body, meter);
    else if (tool === 'Harmony') harmony(body);
    else humanize(body);
    position(cursor());
  }
  function show(view) {
    cancelPreview?.();
    const next = score(),
      current = part();
    if (next.project_id !== project) {
      reset();
      project = next.project_id;
    }
    song = next;
    selected = current;
    clock = scoreClock(song);
    const id = selected.id + '/' + selected.instrument;
    if (id !== track) {
      track = id;
      returnToProgression = null;
      clef = 'auto';
      drums = null;
      times = 1;
      slot = 0;
      bar = here();
      progression = [triad(1)];
      if (!tool || tool === 'Harmony' || tool === 'Drums')
        tool = kit(selected) ? 'Drums' : selected.instrument === 'audio' ? 'Sections' : 'Harmony';
    }
    bar = Math.min(song.bars, bar);
    onTick = null;
    $('panel').innerHTML = `<style>${styles}</style><div id="writing"></div>`;
    panel = $('writing');
    if (view === 'Score') sheet();
    else write();
  }
  function harmony(body) {
    const pitched = (t) => t.instrument !== 'audio' && !percussion(t);
    if (!pitched(selected)) return trackWarning('Select a pitched instrument for harmony.', pitched);
    const chord = progression[slot],
      selectedBar = bar + slot;
    const key = keyAt(song, selectedBar);
    const tones = voicing(chord, key);
    const pitchedNames = tones.pitches.map((midi) => {
      const p = spell(midi, key);
      return p.name + p.oct;
    });
    const chordSize = quality[chord.quality]?.length || 3;
    const play = (c = chord, k = key) => {
      if (edit()) for (const pitch of voicing(c, k).pitches) preview(pitch, c.velocity);
    };
    const render = () => {
      harmony(body);
      position(cursor());
    };
    const replaced = $('replaceChords')?.checked || false;
    body.innerHTML = `<div class="ws-tabline">
     <div class="flex"><h2>${esc(selected.name)}</h2><button id="changeKey">${keyName(key)} ↗</button><small>One chord per bar</small></div>
     <div class="flex"><select id="progression" aria-label="Start a progression">
     <option value="">Choose progression…</option><option value="1">Single chord</option>
     <option value="1564">1 · 5 · 6 · 4</option><option value="2511">2 · 5 · 1 · 1</option>
     <option value="6415">6 · 4 · 1 · 5</option><option value="1645">1 · 6 · 4 · 5</option>
     <option value="1765">1 · 7 · 6 · 5</option></select>
     <button id="omitChord" ${progression.length === 1 ? 'disabled' : ''}>Remove chord</button></div>
     </div>
     <div class="ws-flow" id="chordStrip" role="group" aria-label="Chord progression">
     ${progression
       .map((c, i) => {
         const v = voicing(c, keyAt(song, bar + i));
         return `<button data-chord="${i}" aria-pressed="${slot === i}"><small>Bar ${bar + i}</small><b>${v.label}</b><small>${v.roman} · ${c.inversion ? ['', '1st', '2nd', '3rd'][c.inversion] + ' inv.' : 'Root'}</small></button>`;
       })
       .join('')}
     <button class="ws-add" id="appendChord" aria-label="Add chord" ${progression.length >= 32 ? 'disabled' : ''}>+</button></div>
     <div class="ws-scale" aria-label="Scale chords">
     ${degrees
       .map((_, i) => {
         const v = voicing(triad(i + 1), key);
         return `<button data-degree="${i + 1}" aria-pressed="${i + 1 === chord.degree}" title="Use scale degree ${i + 1}"><small>${v.roman}</small><strong>${v.label}</strong></button>`;
       })
       .join('')}</div>
     <div class="ws-controls">${menu('quality', 'Chord quality', [['diatonic', 'In key'], ...Object.keys(quality)], chord.quality)}
     ${menu(
       'inversion',
       'Inversion',
       ['Root position', 'First', 'Second', 'Third'].slice(0, chordSize).map((s, i) => [i, s]),
       chord.inversion,
     )}
     ${field('octaveRoot', 'Octave', chord.octave, 2, 6)}
     ${range('attackLevel', 'Velocity', chord.velocity, 1, 127)}
     <button id="hearChord" aria-label="Play selected chord">▶　${pitchedNames.join('  ·  ')}</button></div>
     <form class="ws-controls ws-foot">${field('cycles', 'Cycles', times, 1, 16)}
     ${toggle('replaceChords', 'Replace notes in range', replaced)}
     <small class="grow" id="chordTarget"></small>
     <button id="writeChords" class="primary" type="submit">Write chords</button></form>`;
    $('changeKey').onclick = () => {
      returnToProgression = bar;
      bar = Math.min(song.bars, selectedBar);
      switchTool('Tempo & key');
    };
    const strip = $('chordStrip'),
      active = strip.querySelector('[aria-pressed=true]');
    strip.scrollLeft = Math.max(0, active.offsetLeft - strip.offsetLeft - strip.clientWidth / 2);
    for (const btn of strip.querySelectorAll('[data-chord]'))
      btn.onclick = () => {
        slot = +btn.dataset.chord;
        play(progression[slot], keyAt(song, bar + slot));
        render();
      };
    $('appendChord').onclick = () => {
      progression.push({ ...chord });
      slot = progression.length - 1;
      render();
    };
    $('omitChord').onclick = () => {
      progression.splice(slot, 1);
      slot = Math.min(slot, progression.length - 1);
      render();
    };
    $('progression').onchange = (e) => {
      if (!e.target.value) return;
      progression = Array.from(e.target.value, (n) => triad(+n));
      slot = 0;
      times = 1;
      render();
    };
    for (const btn of body.querySelectorAll('[data-degree]'))
      btn.onclick = () => {
        chord.degree = +btn.dataset.degree;
        play();
        render();
      };
    for (const [id, k] of [
      ['quality', 'quality'],
      ['inversion', 'inversion'],
      ['octaveRoot', 'octave'],
    ])
      $(id).onchange = (e) => {
        if (!e.target.reportValidity()) return;
        chord[k] = id === 'quality' ? e.target.value : +e.target.value;
        chord.inversion = Math.min(chord.inversion, (quality[chord.quality]?.length || 3) - 1);
        play();
        render();
      };
    readout('attackLevel');
    $('attackLevel').onchange = (e) => {
      chord.velocity = +e.target.value;
      play();
    };
    $('hearChord').onclick = () => play();
    const summarize = () => {
      const end = bar + times * progression.length - 1;
      $('chordTarget').textContent =
        end > song.bars
          ? `Extend project to ${end} bars first.`
          : `Bars ${bar}–${end} · ${times * progression.length} chords`;
      $('writeChords').disabled = end > song.bars;
    };
    $('cycles').oninput = (e) => {
      if (e.target.validity.valid) {
        times = +e.target.value;
        summarize();
      }
    };
    summarize();
    body.querySelector('form').onsubmit = (e) => {
      e.preventDefault();
      commit('chords', {
        track_id: selected.id,
        bar,
        chords: progression,
        repeats: times,
        replace: $('replaceChords').checked,
      });
    };
    let previous;
    onTick = (t) => {
      const i = clock.barAt(t) - bar;
      const current = i < 0 || i >= times * progression.length ? -1 : i % progression.length;
      if (previous === current) return;
      previous = current;
      for (const btn of strip.querySelectorAll('[data-chord]'))
        btn.setAttribute('aria-current', +btn.dataset.chord === current);
    };
  }

  function rhythm(body, meter) {
    cancelPreview?.();
    if (!kit(selected)) return trackWarning('Choose a drum kit for step sequencing.', kit);
    const begin = clock.barStart(bar),
      end = clock.barStart(bar + 1);
    const notes = selected.notes.filter(
      (n) => n.start >= begin && n.start < end && n.pitch >= 35 && n.pitch <= 81,
    );
    const load = () => {
      const pitches = [...new Set([...notes.map((n) => n.pitch), 36, 38, 42, 46, 45, 49])]
        .slice(0, 32)
        .sort((a, b) => a - b);
      drums.rows = pitches.map((pitch) => {
        const hits = Array(drums.steps).fill(0);
        for (const note of notes.filter((n) => n.pitch === pitch)) {
          const index = Math.min(
            hits.length - 1,
            Math.round(((note.start - begin) * hits.length) / (end - begin)),
          );
          hits[index] = Math.max(hits[index], note.velocity);
        }
        return { pitch, hits };
      });
      drums.swing = 0;
      drums.fill = false;
    };
    if (!drums) {
      drums = {
        steps: Math.min(32, Math.max(4, Math.round(meter.barTicks / 120))),
        velocity: 94,
        swing: 0,
        cycles: 1,
        fill: false,
        replace: false,
      };
      load();
    }
    const { steps, rows } = drums;
    const hues = ['#f6bd79', '#76dec3', '#85baf8', '#bd9cf8', '#f49dca', '#e5d780'];
    const avail = stepNames
      .map((name, i) => [i + 35, `${i + 35} · ${name}`])
      .filter(([p]) => !rows.some((r) => r.pitch === p));
    const draw = () => {
      rhythm(body, meter);
      position(cursor());
    };
    const beat = (i) => Math.floor((i * meter.beats) / steps) !== Math.floor(((i - 1) * meter.beats) / steps);
    body.innerHTML = `<div class="ws-tabline"><div class="flex"><h2>${esc(selected.name)}</h2><small>${meter.beats}/${meter.unit} · one bar</small></div>
     <div class="flex"><button id="loadGroove" title="Snap existing hits to the nearest straight step in this draft">Read bar ${bar}</button>
       <button id="clearGroove">Clear grid</button>
       <select id="groove" aria-label="Start drum pattern"><option value="">Pattern…</option><option value="backbeat">Backbeat</option><option value="dance">Four on the floor</option><option value="shuffle">Shuffle</option></select></div>
     </div>
     <div class="ws-drum-grid">
     <div class="ws-sequence" style="--steps:${steps}">
      <span class="ws-kicker">Kit</span>${Array.from({ length: steps }, (_, i) => `<span class="ws-step">${i + 1}</span>`).join('')}
      ${rows
        .map(({ pitch, hits }, r) => {
          const tint = hues[r % hues.length];
          const name = drumName(pitch);
          return (
            `<div class="ws-drum" style="--row-tint:${tint}"><button data-pad="${r}" title="${name} · MIDI ${pitch}"><span class="crop">${name}</span></button>
       <button data-drop="${r}" aria-label="Omit ${name} row" title="Omit this row from the edit">×</button></div>` +
            hits
              .map(
                (_, i) =>
                  `<button class="ws-cell ${beat(i) ? 'beat' : ''}" data-row="${r}" data-step="${i}" style="--row-tint:${tint}"></button>`,
              )
              .join('')
          );
        })
        .join('')}</div></div>
     <div class="ws-controls">
     <label>More sounds<select id="addDrum" ${rows.length >= 32 ? 'disabled' : ''}><option value="">+ Add row</option>${option(avail)}</select></label>
     ${field('countSteps', 'Steps', steps, 4, 32)}
     ${range('brush', 'Hit velocity', drums.velocity, 1, 127)}
     ${range('swing', 'Swing', drums.swing, 0, 75, '%')}
     ${field('loops', 'Bars', drums.cycles, 1, 64)}
     ${toggle('tomFill', 'End fill', drums.fill)}
     </div>
     <div class="ws-foot ws-tabline"><div class="flex">${toggle('replaceGroove', 'Replace shown rows', drums.replace)}<small id="grooveCount"></small></div>
     <div class="flex"><button id="auditionPattern" aria-pressed="false">▶ Loop grid</button><button id="writeDrums" class="primary">Write pattern</button></div></div>`;
    $('help').textContent =
      'Click to toggle a hit. Shift-click to accent. Right-click to apply the selected velocity.';
    const summary = () => {
      const last = bar + drums.cycles - 1;
      const n = rows.reduce((a, r) => a + r.hits.filter(Boolean).length, 0);
      $('grooveCount').textContent =
        last > song.bars
          ? `Extend project to ${last} bars first.`
          : `${n} hits/bar · bars ${bar}–${last}${drums.fill ? ' + tom fill' : ''}`;
      $('writeDrums').disabled =
        last > song.bars ||
        !drums.cycles ||
        (!n && !drums.replace && !drums.fill) ||
        !$('countSteps').validity.valid;
    };
    const paint = (btn, n) => {
      const r = +btn.dataset.row,
        i = +btn.dataset.step;
      const name = `${drumName(rows[r].pitch)} · step ${i + 1} · ${n ? 'velocity ' + n : 'rest'}`;
      btn.textContent = n || '';
      btn.setAttribute('aria-label', name);
      btn.title = name;
      btn.setAttribute('aria-pressed', !!n);
      btn.style.setProperty('--level', Math.round(48 + (52 * n) / 127) + '%');
    };
    for (const b of body.querySelectorAll('[data-step]')) {
      const r = rows[+b.dataset.row],
        i = +b.dataset.step;
      paint(b, r.hits[i]);
      b.onclick = b.oncontextmenu = (e) => {
        e.preventDefault();
        const v = e.shiftKey ? 127 : e.type === 'contextmenu' || !r.hits[i] ? drums.velocity : 0;
        r.hits[i] = v;
        paint(b, v);
        summary();
        if (v && edit()) preview(r.pitch, v);
      };
    }
    for (const b of body.querySelectorAll('[data-pad]'))
      b.onclick = () => {
        if (edit()) preview(rows[+b.dataset.pad].pitch, drums.velocity);
      };
    for (const b of body.querySelectorAll('[data-drop]')) {
      b.disabled = rows.length === 1;
      b.onclick = () => {
        rows.splice(+b.dataset.drop, 1);
        draw();
      };
    }
    $('addDrum').onchange = (e) => {
      if (!e.target.value) return;
      rows.push({ pitch: +e.target.value, hits: Array(steps).fill(0) });
      draw();
      const holder = body.querySelector('.ws-drum-grid');
      holder.scrollTop = holder.scrollHeight;
    };
    $('loadGroove').onclick = () => {
      load();
      draw();
    };
    $('clearGroove').onclick = () => {
      for (const r of rows) r.hits.fill(0);
      drums.fill = false;
      draw();
    };
    $('countSteps').oninput = summary;
    $('countSteps').onchange = (e) => {
      if (!e.target.reportValidity()) return;
      drums.steps = +e.target.value;
      for (const r of rows) {
        const hits = Array(drums.steps).fill(0);
        r.hits.forEach((v, i) => {
          const slot = Math.min(hits.length - 1, Math.round((i * hits.length) / steps));
          hits[slot] = Math.max(hits[slot], v);
        });
        r.hits = hits;
      }
      draw();
    };
    $('groove').onchange = (e) => {
      const style = e.target.value;
      if (!style) return;
      drums.steps = 16;
      drums.swing = style === 'shuffle' ? 33 : 0;
      drums.fill = false;
      drums.rows = [36, 38, 42, 46].map((pitch, r) => {
        const hits = Array(16).fill(0);
        if (r === 0)
          for (const i of style === 'dance' ? [0, 4, 8, 12] : [0, 8, 10]) hits[i] = i === 10 ? 80 : 110;
        if (r === 1) hits[4] = hits[12] = 103;
        if (r === 2)
          for (let i = 0; i < 16; i += style === 'shuffle' ? 1 : 2)
            hits[i] = i % 4 === 0 ? 88 : i % 2 ? 42 : 67;
        if (r === 3) hits[14] = 83;
        return { pitch, hits };
      });
      draw();
    };
    readout('brush');
    readout('swing', '%');
    for (const [id, key] of [
      ['brush', 'velocity'],
      ['swing', 'swing'],
      ['loops', 'cycles'],
    ])
      $(id).addEventListener('input', (e) => {
        drums[key] = e.target.validity.valid ? +e.target.value : 0;
        summary();
      });
    for (const [id, key] of [
      ['tomFill', 'fill'],
      ['replaceGroove', 'replace'],
    ])
      $(id).onchange = (e) => {
        drums[key] = e.target.checked;
        summary();
      };
    $('writeDrums').onclick = () =>
      commit('drums', {
        track_id: selected.id,
        bar,
        steps,
        rows,
        repeats: drums.cycles,
        swing: drums.swing,
        fill: drums.fill,
        replace: drums.replace,
      });
    summary();
    let previous = -2;
    const mark = (i) => {
      if (i === previous) return;
      previous = i;
      for (const b of body.querySelectorAll('.ws-current')) b.classList.remove('ws-current');
      for (const b of body.querySelectorAll(`[data-step="${i}"]`)) b.classList.add('ws-current');
    };
    // Preview the editable grid through the same sampled keys as the pads. The
    // transport owns recording and playback. Its controls cancel this local loop.
    const previewButton = $('auditionPattern');
    previewButton.onclick = () => {
      if (cancelPreview) return cancelPreview();
      if (!edit()) return;
      if ($('play').getAttribute('aria-label') === 'Pause')
        return tell('Pause the mix to audition the grid.', true);
      if (!$('bankState').textContent.includes('Keys ready'))
        return tell('Wait for sampled keys to load.', true);
      const start = performance.now();
      const base = clock.seconds(begin),
        duration = clock.seconds(end) - base;
      const exit = new AbortController();
      let timer,
        cycle = 0;
      previewButton.setAttribute('aria-pressed', true);
      previewButton.textContent = '■ Stop grid';
      cancelPreview = () => {
        exit.abort();
        clearTimeout(timer);
        cancelPreview = null;
        previewButton.textContent = '▶ Loop grid';
        previewButton.setAttribute('aria-pressed', false);
        mark(-1);
      };
      for (const el of [$('transport'), $('tabs'), $('arrangement')])
        el.addEventListener('click', cancelPreview, { capture: true, signal: exit.signal });
      function step(i) {
        if (
          !edit() ||
          !previewButton.isConnected ||
          root.host.dataset.room !== 'composer' ||
          $('play').getAttribute('aria-label') === 'Pause' ||
          document.hidden
        )
          return cancelPreview?.();
        mark(i);
        const hits = new Map(rows.map((r) => [r.pitch, r.hits[i]]));
        if (drums.fill && cycle % drums.cycles === drums.cycles - 1 && i >= steps - 3) {
          const index = i - steps + 3,
            pitch = [50, 47, 45][index];
          hits.set(pitch, Math.max(hits.get(pitch) || 0, 88 + index * 12));
        }
        for (const [pitch, v] of hits) if (v) preview(pitch, v);
        const next = (i + 1) % steps;
        if (!next) cycle++;
        const t = stepTick(begin, end, next, steps, drums.swing);
        const wait = start + 1000 * (cycle * duration + clock.seconds(t) - base) - performance.now();
        // Drop the loop if a suspended tab resumes far behind real time.
        if (wait < -200) return cancelPreview?.();
        timer = setTimeout(() => step(next), Math.max(0, wait));
      }
      step(0);
    };
    onTick = (t) => {
      const now = clock.at(t);
      if (cancelPreview) return;
      const i =
        now.bar >= bar && now.bar < bar + drums.cycles
          ? Math.floor(((t - now.start) * steps) / now.barTicks)
          : -1;
      mark(i > 0 && t < stepTick(now.start, now.start + now.barTicks, i, steps, drums.swing) ? i - 1 : i);
    };
  }
  function humanize(body) {
    const playable = (t) => t.instrument !== 'audio';
    if (!playable(selected)) return trackWarning('Choose a part with MIDI notes to humanize.', playable);
    const sectionEnd = (song.sections || []).find((s) => s.bar > bar)?.bar - 1;
    body.innerHTML = `<div class="ws-tabline"><h2>${esc(selected.name)} · Bar ${bar} onward</h2>
     <div class="flex"><button data-amount="6,4">Subtle</button><button data-amount="16,9">Loose</button><button data-amount="30,16">Free</button></div>
     </div><form class="stack">
      <div class="ws-controls">${field('through', 'Through bar', sectionEnd || song.bars, bar, song.bars)}
        ${range('drift', 'Timing', 10, 0, 120, ' ticks')}
        ${range('variation', 'Velocity', 6, 0, 32)}
        ${field('variationSeed', 'Seed', 1, 0, 2147483647)}
        <button type="button" id="newSeed">New seed</button>
      </div>
      <p class="ws-note">Each chord moves together. The seed repeats the same variation when applied to the same notes. Undo before trying a different seed.</p>
      <div class="ws-tabline ws-foot"><span id="humanSummary" class="ws-ink"></span><button type="submit" class="primary" id="applyFeel">Humanize</button></div></form>`;
    const start = clock.barStart(bar);
    const summary = () => {
      const end = clock.barStart(+$('through').value + 1);
      const count = selected.notes.filter((n) => n.start >= start && n.start < end).length;
      const delta = Math.round(1000 * (clock.seconds(start + +$('drift').value) - clock.seconds(start)));
      $('humanSummary').textContent =
        `${count} notes · ±${delta} ms at bar ${bar} · ±${$('variation').value} velocity`;
      $('applyFeel').disabled = !count || !(+$('variation').value || +$('drift').value);
    };
    readout('drift', ' ticks');
    readout('variation');
    body.querySelector('form').oninput = summary;
    for (const btn of body.querySelectorAll('[data-amount]'))
      btn.onclick = () => {
        [$('drift').value, $('variation').value] = btn.dataset.amount.split(',');
        $('drift').oninput();
        $('variation').oninput();
        summary();
      };
    $('newSeed').onclick = () => ($('variationSeed').value = Math.floor(Math.random() * 2147483648));
    body.querySelector('form').onsubmit = (e) => {
      e.preventDefault();
      commit('humanize', {
        track_id: selected.id,
        first: bar,
        last: +$('through').value,
        timing: +$('drift').value,
        velocity: +$('variation').value,
        seed: +$('variationSeed').value,
      });
    };
    summary();
  }

  function markers(body) {
    for (const btn of body.querySelectorAll('[data-marker]')) btn.onclick = () => move(+btn.dataset.marker);
    const selected = body.querySelector('[data-marker][aria-pressed=true]');
    if (selected)
      selected.parentElement.scrollLeft = Math.max(
        0,
        selected.offsetLeft - selected.parentElement.offsetLeft - 16,
      );
  }
  function conductor(body, meter) {
    const key = keyAt(song, bar),
      map = song.conductor || [],
      keys = song.keys || [];
    const points = [{ bar: 1, bpm: song.bpm, beats: song.beats, unit: song.unit }, ...map];
    const rows = [...new Set([...points, ...keys].map((p) => p.bar))].sort((a, b) => a - b);
    const before = points.findLast((p) => p.bar < bar);
    const active = points.find((p) => p.bar === bar);
    const bpm = active?.bpm ?? Math.round(meter.bpm);
    const values = points.map((p) => p.bpm),
      lo = Math.min(...values),
      spanBpm = Math.max(1, Math.max(...values) - lo);
    const pct = (b) => (100 * clock.barStart(b)) / clock.length;
    const y = (v) => (lo === Math.max(...values) ? 31 : 52 - (42 * (v - lo)) / spanBpm);
    const path =
      points
        .map((p, i) => `${!i ? 'M' : p.ramp ? 'L' : 'H'}${pct(p.bar)} ${i && !p.ramp ? 'V' : ''}${y(p.bpm)}`)
        .join(' ') + ' H100';
    body.innerHTML = `<div class="ws-tabline"><div class="flex"><h2>Conductor</h2><small>${song.bars} bars · ${timing(clock.seconds(clock.length))} written</small></div>
    <span class="ws-stamp">Bar ${bar} · ${timing(clock.seconds(clock.barStart(bar)))} · ${meter.beats}/${meter.unit} · ${keyName(key)}</span></div>
    <div class="ws-plot" title="Select a bar to edit tempo, meter or key">
     <svg viewBox="0 0 100 62" preserveAspectRatio="none" aria-label="Tempo · ${lo} to ${Math.max(...values)} BPM" role="img">
     <path d="${path} V62 H0 Z" fill="currentColor" opacity=".09"/>
     <path d="${path}" fill="none" stroke="currentColor" stroke-width="2" vector-effect="non-scaling-stroke"/>
     </svg><b class="ws-selection" style="left:${pct(bar)}%"></b><b id="mapHead"></b></div>
    <div class="ws-flow ws-points">
    ${rows
      .map((b) => {
        const point = points.find((p) => p.bar === b),
          savedKey = keys.find((k) => k.bar === b);
        const direction = point?.ramp
          ? point.bpm > points.findLast((p) => p.bar < b).bpm
            ? ' ↗'
            : ' ↘'
          : '';
        return `<button data-marker="${b}" aria-pressed="${bar === b}"><small>Bar ${b}　${timing(clock.seconds(clock.barStart(b)))}</small>
      <b>${point ? `${point.bpm} BPM${direction} · ${point.beats}/${point.unit}` : keyName(savedKey)}</b>
      ${point && savedKey ? `<span>${keyName(savedKey)}</span>` : ''}</button>`;
      })
      .join('')}</div>
    <form id="tempoMap" class="ws-controls ws-foot">
     ${field('conductorBpm', 'Tempo · BPM', bpm, 30, 240)}
     ${field('meterTop', 'Beats', meter.beats, 1, 12)}
     ${menu(
       'meterBase',
       'Beat unit',
       [2, 4, 8, 16].map((n) => [n, '1/' + n]),
       meter.unit,
     )}
     ${
       bar > 1
         ? menu(
             'tempoShape',
             'Approach',
             [
               [0, 'Step at bar ' + bar],
               [1, 'Ramp from bar ' + before.bar],
             ],
             active?.ramp ? 1 : 0,
           )
         : ''
     }
     <span class="grow"></span>
     ${active && bar > 1 ? '<button type="button" id="forgetTempo">Remove point</button>' : ''}
     <button type="submit" id="writeTempo" class="primary">${active ? 'Update' : 'Set'} bar ${bar}</button>
    </form>
    <form id="keyMap" class="ws-controls ws-foot">
     ${menu(
       'rootNote',
       'Key',
       ['C', 'C♯ / D♭', 'D', 'D♯ / E♭', 'E', 'F', 'F♯ / G♭', 'G', 'G♯ / A♭', 'A', 'A♯ / B♭', 'B'].map(
         (n, i) => [i, n],
       ),
       key.tonic,
     )}
     ${menu(
       'tonality',
       'Scale',
       [
         ['major', 'Major'],
         ['minor', 'Natural minor'],
       ],
       key.mode,
     )}
     <span class="grow ws-ink" id="scaleNames"></span>
     ${keys.some((p) => p.bar === bar) ? '<button type="button" id="forgetKey">Remove key</button>' : ''}
     <button type="submit" id="writeKey">Set key at bar ${bar}</button>
    </form><small>Changing meter moves bar lines around the existing ticks. Changing key updates the score spelling and new chords. Existing pitches stay the same.</small>`;
    markers(body);
    const plot = body.querySelector('.ws-plot');
    plot.onclick = (e) => {
      const rect = plot.getBoundingClientRect();
      move(clock.barAt(((e.clientX - rect.left) * clock.length) / rect.width));
    };
    const pickKey = () => ({ tonic: +$('rootNote').value, mode: $('tonality').value });
    const scale = () => {
      const k = pickKey();
      $('scaleNames').textContent = scales[k.mode].map((n) => spell(k.tonic + n + 60, k).name).join('　');
    };
    scale();
    $('keyMap').onchange = scale;
    $('tempoMap').onsubmit = (e) => {
      e.preventDefault();
      const values = {
        bpm: +$('conductorBpm').value,
        beats: +$('meterTop').value,
        unit: +$('meterBase').value,
      };
      if (bar === 1) commit('edit', { settings: values });
      else setMap('conductor', { ...values, ramp: $('tempoShape').value === '1' });
    };
    $('keyMap').onsubmit = (e) => {
      e.preventDefault();
      setMap('keys', pickKey());
    };
    if ($('forgetTempo')) $('forgetTempo').onclick = () => setMap('conductor', null);
    if ($('forgetKey')) $('forgetKey').onclick = () => setMap('keys', null);
    const head = $('mapHead');
    onTick = (t) => (head.style.left = (100 * t) / clock.length + '%');
  }
  function sections(body) {
    const list = song.sections || [];
    const active = list.find((s) => s.bar === bar);
    const end = (b) => (list.find((p) => p.bar > b)?.bar || song.bars + 1) - 1;
    const count = end(bar) - bar + 1;
    const nameField = (id, title, value) =>
      `<label>${title}<input id="${id}" maxlength="80" value="${esc(value)}" required pattern=".*\\S.*"></label>`;
    body.innerHTML = `<div class="ws-tabline"><h2>Song form</h2><span class="ws-stamp">${song.bars} bars · ${timing(clock.seconds(clock.length))}</span></div>
     ${
       list.length
         ? `<div class="ws-flow ws-points">${list
             .map(
               (s) => `<button data-marker="${s.bar}" aria-pressed="${bar === s.bar}" title="${esc(s.name)}">
       <small>Bars ${s.bar}–${end(s.bar)}</small><b class="crop">${esc(s.name)}</b>
       <span>${timing(clock.seconds(clock.barStart(s.bar)))} · ${end(s.bar) - s.bar + 1} bars</span></button>`,
             )
             .join('')}</div>`
         : '<small>Add a section at its first bar. It ends at the next section or the end of your score.</small>'
     }
     <form class="ws-controls ws-foot" id="sectionMap">${nameField('sectionName', 'Section at bar ' + bar, active?.name || '')}
     <span class="grow"></span>${active ? '<button type="button" id="forgetSection">Remove marker</button>' : ''}
     <button id="writeSection" class="primary" type="submit">${active ? 'Rename' : 'Add section'}</button></form>
     ${
       active
         ? `<form class="ws-controls ws-foot" id="sectionRepeat">
      ${nameField('newName', 'Repeat as', active.name)}
      ${field('destination', 'Start at bar', Math.min(song.bars + 1, 513 - count), 1, 513 - count)}
      <span class="grow"></span><button id="repeatSection" type="submit">Repeat ${count} ${count === 1 ? 'bar' : 'bars'}</button></form>
      <p class="ws-note">Copy the ensemble to empty bars with matching meter. The project grows to fit the repeat. Tempo and key stay with the destination.</p>`
         : '<small>Select a section to rename, repeat or remove its marker.</small>'
     }`;
    markers(body);
    $('sectionMap').onsubmit = (e) => {
      e.preventDefault();
      setMap('sections', { name: $('sectionName').value.trim() });
    };
    if (active) {
      $('forgetSection').onclick = () => setMap('sections', null);
      $('sectionRepeat').onsubmit = (e) => {
        e.preventDefault();
        const destination = +$('destination').value;
        if (edit())
          change({ bar, destination, name: $('newName').value.trim() }, 'repeat_section', () => {
            clearSelection();
            bar = destination;
          });
      };
    }
    let prev;
    onTick = (t) => {
      const current = list.findLast((s) => s.bar <= clock.barAt(t));
      if (prev === current) return;
      prev = current;
      for (const marker of body.querySelectorAll('[data-marker]'))
        marker.setAttribute('aria-current', current?.bar === +marker.dataset.marker);
    };
  }

  function sheet() {
    if (selected.instrument === 'audio') {
      panel.innerHTML =
        '<p>Choose a MIDI part to see notation. Audio waveforms are available under Clips.</p>';
      return;
    }
    const drum = percussion(selected);
    const span = barsShown || Math.max(1, Math.min(4, Math.floor(panel.clientWidth / 235)));
    panel.innerHTML = `<div class="ws-tabline">
     <div class="flex"><h2 class="crop">${esc(selected.name)}</h2><small id="scoreSection" class="crop"></small>
     ${
       drum
         ? '<small>Drum staff</small>'
         : `<select aria-label="Clef" id="staffChoice">${option(
             [
               ['auto', 'Auto clef'],
               ['treble', 'Treble'],
               ['bass', 'Bass'],
               ['grand', 'Grand staff'],
             ],
             clef,
           )}</select>`
     }
     <select id="staffSpan" aria-label="Bars per page">${option(
       [
         [0, 'Fit page'],
         [1, '1 bar'],
         [2, '2 bars'],
         [4, '4 bars'],
         [8, '8 bars'],
       ],
       barsShown,
     )}</select></div>
     <div class="strip ws-bar"><button id="prevPage" aria-label="Previous page">‹</button>${field('staffBar', 'Bar', here(), 1, song.bars)}
     <small>of ${song.bars}</small><button id="nextPage" aria-label="Next page">›</button>
     <button id="playStaff" aria-label="Play selected part">▶ Part</button></div></div>
     <div id="pageMusic" class="ws-paper"></div>
     <div class="ws-tabline"><small>Click a note to edit it in the piano roll. Click a measure to seek.</small><small>Approximate rhythms · concert pitch</small></div>`;
    $('help').textContent = 'The score follows the playhead. Note durations in the piano roll are exact.';
    const holder = $('pageMusic');
    let currentFirst = 0,
      page,
      heads,
      headAt,
      highlight,
      cursorLine,
      prev = null,
      events,
      nextEvent,
      lastTick;
    const render = (t) => {
      const barHere = Math.min(song.bars, clock.barAt(t));
      const first = 1 + Math.floor((barHere - 1) / span) * span;
      if (currentFirst !== first) {
        currentFirst = first;
        page = engrave(song, selected, clock, first, span, clef, drum);
        holder.innerHTML = page.svg;
        const svg = holder.querySelector('svg');
        heads = [...svg.querySelectorAll('[data-head]')].map((node) => ({
          node,
          note: selected.notes[+node.dataset.head],
        }));
        events = heads
          .flatMap(({ node, note }) => [
            { node, tick: note.start, on: true },
            { node, tick: note.start + note.length, on: false },
          ])
          .sort((a, b) => a.tick - b.tick);
        lastTick = -1;
        nextEvent = 0;
        highlight = $('activeMeasure');
        cursorLine = $('inkCursor');
        $('prevPage').disabled = first === 1;
        $('nextPage').disabled = first + span > song.bars;
        const choose = (node) => {
          if (!edit()) return;
          const i = +node.dataset.head;
          seek(selected.notes[i].start);
          focusNote(i);
        };
        svg.onclick = (e) => {
          const note = e.target.closest('[data-head]');
          if (note) return choose(note);
          const x =
            ((e.clientX - svg.getBoundingClientRect().left) * page.width) / svg.getBoundingClientRect().width;
          const b = page.measures.find((m) => m.right >= x) || page.measures.at(-1);
          if (edit()) seek(b.start);
        };
        svg.onkeydown = (e) => {
          if (e.target.hasAttribute('data-head') && ['Enter', ' '].includes(e.key)) {
            e.preventDefault();
            choose(e.target);
          }
        };
      }
      if (prev === t && headAt === first) return;
      prev = t;
      headAt = first;
      const measure = page.measures[barHere - first];
      const section = song.sections?.findLast((s) => s.bar <= barHere)?.name || '';
      const sectionName = $('scoreSection');
      if (sectionName.textContent !== section) sectionName.textContent = section;
      if (root.activeElement !== $('staffBar')) $('staffBar').value = barHere;
      highlight.setAttribute('x', measure.edge);
      highlight.setAttribute('width', measure.right - measure.edge);
      const x = measure.at(t);
      cursorLine.setAttribute('transform', `translate(${x} 0)`);
      if (t < lastTick) {
        for (const { node } of heads) node.removeAttribute('data-sounding');
        nextEvent = 0;
      }
      while (nextEvent < events.length && events[nextEvent].tick <= t) {
        const event = events[nextEvent++];
        event.node.toggleAttribute('data-sounding', event.on);
      }
      lastTick = t;
      const at = (x * holder.firstElementChild.clientWidth) / page.width;
      if (at < holder.scrollLeft + 8 || at > holder.scrollLeft + holder.clientWidth - 15)
        holder.scrollLeft = Math.max(0, at - holder.clientWidth * 0.25);
    };
    if (!drum)
      $('staffChoice').onchange = (e) => {
        clef = e.target.value;
        sheet();
      };
    $('staffSpan').onchange = (e) => {
      barsShown = +e.target.value;
      sheet();
    };
    $('prevPage').onclick = () => seek(clock.barStart(Math.max(1, currentFirst - span)));
    $('nextPage').onclick = () => seek(clock.barStart(currentFirst + span));
    $('staffBar').onchange = (e) => {
      if (e.target.reportValidity()) seek(clock.barStart(+e.target.value));
    };
    $('playStaff').onclick = () => $('stem').click();
    onTick = render;
    render(cursor());
  }
  return { show, position, reset };
}
