// The same take IDs are used in the Studio Library, local monitoring and printed scores.
const randomId = () => crypto.randomUUID().replaceAll('-', '');
export const trackId = () => 't' + randomId().slice(0, 16);

async function playbackWav(blob) {
  if (!blob.size || blob.size > 64 * 1024 ** 2)
    throw Error('Choose audio up to 64 MiB and four minutes long.');
  const raw = await blob.arrayBuffer();
  // Keep a standard PCM recording at its source rate and depth.
  if (raw.byteLength >= 44) {
    const header = new DataView(raw);
    if (
      header.getUint32(0) === 0x52494646 &&
      header.getUint32(8) === 0x57415645 &&
      header.getUint32(12) === 0x666d7420 &&
      header.getUint16(20, true) === 1 &&
      header.getUint16(34, true) === 16 &&
      header.getUint32(36) === 0x64617461 &&
      header.getUint32(24, true) <= 48000 &&
      header.getUint32(24, true) >= 8000
    )
      return new Uint8Array(raw);
  }
  let buffer;
  try {
    buffer = await new OfflineAudioContext(2, 1, 44100).decodeAudioData(raw);
  } catch {
    throw Error('This file could not be decoded. Try a PCM WAV.');
  }
  const c = buffer.numberOfChannels;
  if (c > 2 || buffer.duration > 240) throw Error('Choose mono or stereo audio up to four minutes.');
  const bytes = new Uint8Array(44 + buffer.length * c * 2),
    d = new DataView(bytes.buffer);
  const text = (index, str) => bytes.set(new TextEncoder().encode(str), index);
  const u16 = (index, n) => d.setUint16(index, n, true);
  const u32 = (index, n) => d.setUint32(index, n, true);
  text(0, 'RIFF');
  u32(4, bytes.length - 8);
  text(8, 'WAVEfmt ');
  u32(16, 16);
  u16(20, 1);
  u16(22, c);
  u32(24, 44100);
  u32(28, 44100 * 2 * c);
  u16(32, 2 * c);
  u16(34, 16);
  text(36, 'data');
  u32(40, bytes.length - 44);
  for (let i = 0; i < c; i++) {
    const data = buffer.getChannelData(i);
    for (let n = 0; n < data.length; n++)
      d.setInt16(44 + 2 * (n * c + i), Math.round(Math.max(-1, Math.min(1, data[n])) * 32767), true);
  }
  return bytes;
}

export async function uploadAudio(api, blob, label, link, progress) {
  const bytes = await playbackWav(blob);
  const kind = blob instanceof File ? 'sample' : 'recording';
  const upload_id = randomId();
  const title = Array.from((label || blob.name || 'Recording').trim())
    .slice(0, 80)
    .join('');
  if (bytes.byteLength > 46080044) throw Error('Choose a recording up to four minutes long.');
  for (let offset = 0; offset < bytes.length;) {
    const end = Math.min(bytes.length, offset + 900000),
      final = end === bytes.length;
    let data = '';
    for (let n = offset; n < end; n += 8192)
      data += String.fromCharCode(...bytes.subarray(n, Math.min(end, n + 8192)));
    progress('Saving ' + title + ' · ' + Math.round((100 * end) / bytes.length) + '%');
    const result = await api('import_audio', {
      upload_id,
      kind,
      title,
      final,
      offset_bytes: offset,
      audio_base64: btoa(data),
      ...(final ? link : {}),
    });
    if (final) return result;
    if (result.offset_bytes !== end) throw Error('Upload interrupted. Try again.');
    offset = end;
  }
}

const styles = `
#hub{max-width:1460px;margin:auto;display:grid;grid-template-columns:198px minmax(0,1fr);gap:32px;padding:25px clamp(16px,4vw,54px);min-height:65vh;align-items:start}
#hub aside{display:grid;gap:5px}#hub aside h3{padding:0 12px 8px}#hub aside button{border:1px solid transparent;background:transparent;justify-content:space-between;padding:11px 13px;gap:16px;text-align:left;color:var(--muted)}
#hub aside button:hover{background:var(--surface)}#hub aside button[aria-pressed=true]{background:var(--hot);color:var(--ink);border-color:var(--edge);box-shadow:inset 3px 0 var(--good)}
#hub aside .number{font-size:12px;font-variant-numeric:tabular-nums;color:var(--muted)}#hub aside button[aria-pressed=true] .number{color:var(--good)}
#hub .hubHead{display:flex;align-items:center;gap:12px;flex-wrap:wrap;margin-bottom:18px}
#hub h2{font-size:21px;font-weight:620;letter-spacing:-.03em}
#hubSearch{width:min(230px,100%);margin-left:auto;background:var(--well)}
#hubSort{max-width:150px}
#hubList{border-top:1px solid var(--line);max-height:65dvh;overflow:auto}
#hub .asset{display:flex;gap:14px;align-items:center;border-bottom:1px solid var(--line);padding:14px 10px}
#hub .asset:hover{background:var(--panel)}
#hub .asset b{font-size:14px;font-weight:580;display:block;margin-bottom:3px;overflow-wrap:anywhere}
#hub .asset .meta{flex:1;min-width:105px}
#hub .asset svg{flex:none;color:var(--good);width:33px;height:33px;background:color-mix(in srgb,currentColor 9%,transparent);padding:7px;border-radius:8px}
#hub .asset[data-kind=recording] svg{color:var(--peach)}
#hub .asset[data-kind=master] svg{color:var(--lavender,var(--good))}
#hub .asset button[data-action=play]{color:var(--good)}
#hub .asset .actions{display:flex;gap:7px;flex-wrap:wrap}
#hub .asset[data-open=true]{background:var(--panel);box-shadow:inset 2px 0 var(--peach)}
#hub .empty{padding-block:60px;text-align:center;color:var(--muted)}
#hub .empty h2{color:var(--ink);margin-bottom:7px}
#hub .hubFoot{margin-top:20px;display:flex;gap:10px;flex-wrap:wrap;align-items:center}
#hub .hubFoot small{margin-right:auto}
@media(max-width:780px){#hub{display:block;padding:14px}#hub aside{display:flex;gap:6px;flex-wrap:wrap;margin-bottom:18px}#hub aside h3{display:none}#hub aside button{padding:6px 9px;gap:5px;background:var(--panel)}
#hub .asset{gap:8px;flex-wrap:wrap;padding-inline:0}#hub .asset .actions{flex-basis:100%}#hub .asset .actions button{flex:1;font-size:12px;padding-inline:6px}
#hub .hubHead{display:grid;grid-template-columns:minmax(0,1fr) auto}#hubSearch{width:100%;grid-row:2}#hubSort{grid-row:2;grid-column:2;max-width:133px}
#hubList{max-height:none}}
@media(max-width:430px){#hub aside{display:grid;grid-template-columns:repeat(2,minmax(0,1fr))}#hub #hubVoices{grid-column:1/-1}#hub aside button{padding:7px 10px}
#hub .hubHead:has(#saveMaster) h2{grid-column:1/-1}#hub .hubHead:has(#saveMaster) button{grid-row:3}}
`;
const types = {
  projects: 'Projects',
  audio: 'All audio',
  recording: 'Recordings',
  sample: 'Samples',
  master: 'Mixes',
  presets: 'Presets',
};
const labels = {
  sample: 'Sample',
  recording: 'Recording',
  music: 'Music',
  sfx: 'Sound effect',
  master: 'Stereo mix',
};
export function libraryHub({
  getCatalog,
  getScore,
  openProject,
  esc,
  icon,
  preview,
  endListening,
  place,
  upload,
  choosePreset,
  removePreset,
  savePreset,
  instruments,
  go,
  newProject,
}) {
  let tab = 'projects',
    query = '',
    order = '',
    search;
  function reset() {
    tab = 'projects';
    query = '';
    order = '';
    search = null;
  }
  function show(container) {
    const catalog = getCatalog(),
      score = getScore();
    const rows = (k) =>
      k === 'projects'
        ? catalog.projects
        : k === 'presets'
          ? catalog.presets
          : k === 'audio'
            ? catalog.assets
            : catalog.assets.filter((a) => a.kind === k);
    const current = rows(tab);
    container.innerHTML = `<style>${styles}</style><section id="hub">
    <aside><h3>Browse</h3>${Object.entries(types)
      .map(
        ([id, name]) =>
          `<button data-collection="${id}" aria-pressed="${id === tab}">${name}<span class="number">${rows(id).length}</span></button>`,
      )
      .join('')}
    <button id="hubVoices" title="Browse, hear and install instruments">Instruments ${icon('download')}</button></aside>
    <div><div class="hubHead"><h2>${types[tab]}</h2>
      <input id="hubSearch" type="search" autocomplete="off" aria-label="Search ${types[tab]}" placeholder="Search ${types[tab].toLowerCase()}">
      <select id="hubSort" aria-label="Sort ${types[tab]}"><option value="">Library order</option><option value="name">Name · A to Z</option>${['projects', 'presets'].includes(tab) ? '' : '<option value="long">Longest first</option><option value="short">Shortest first</option>'}</select>
      ${tab === 'projects' ? '<button id="hubCreate" class="primary">+ New project</button>' : tab === 'presets' ? '<button id="saveChannel">Save channel</button><button id="saveMaster" class="primary">Save master</button>' : '<button id="libraryImport" class="primary">Import audio</button><input type="file" accept="audio/*" id="hubFile" hidden>'}
    </div>
    <div id="hubList"></div>
    <div class="hubFoot"><small>${score ? 'Current project · ' + esc(score.title) + ' · v' + score.revision : 'Choose a project or start a new one'}</small>
    <button id="allTakes">Manage saved takes</button><button id="hubRecord">Record audio</button></div>
    </div></section>`;
    const find = (q) => container.querySelector(q);
    for (const el of container.querySelectorAll('[data-collection]'))
      el.onclick = () => {
        tab = el.dataset.collection;
        query = '';
        order = '';
        show(container);
      };
    find('#hubVoices').onclick = instruments;
    find('#allTakes').onclick = () => go('library-title');
    find('#hubRecord').onclick = () => go('audio-editor');
    if (find('#hubCreate')) find('#hubCreate').onclick = newProject;
    if (find('#saveChannel')) {
      find('#saveChannel').disabled = !score?.tracks.length;
      find('#saveMaster').disabled = !score;
      find('#saveChannel').onclick = () => savePreset('channel');
      find('#saveMaster').onclick = () => savePreset('master');
    }
    if (find('#libraryImport')) {
      find('#libraryImport').onclick = () => find('#hubFile').click();
      find('#hubFile').onchange = (e) => {
        const file = e.target.files[0];
        if (file) upload(file);
        e.target.value = '';
      };
    }
    const render = () => {
      endListening();
      const list = find('#hubList');
      const filtered = current.filter((r) =>
        (r.title || r.name).toLowerCase().includes(query.trim().toLowerCase()),
      );
      if (order === 'name')
        filtered.sort((a, b) =>
          (a.title || a.name).localeCompare(b.title || b.name, undefined, { numeric: true }),
        );
      if (order === 'long' || order === 'short')
        filtered.sort((a, b) => (order === 'long' ? -1 : 1) * (a.duration - b.duration));
      const button = (k, label, primary = false) =>
        `<button data-action="${k}"${primary ? ' class="primary"' : ''}>${label}</button>`;
      list.innerHTML =
        filtered
          .map((r, i) => {
            const active = score && score.project_id === r.project_id;
            const meta = r.project_id
              ? `Version ${r.revision}${active ? ' · Current project' : ''}`
              : r.settings
                ? r.kind === 'channel'
                  ? 'Channel · gain, pan, EQ and effects'
                  : 'Master · loudness and ceiling'
                : `${labels[r.kind] || 'Audio'} · ${r.duration.toFixed(2)} s`;
            const actions = r.project_id
              ? button('open', 'Open', true) + button('mix', 'Mix & Master')
              : r.settings
                ? button('apply', 'Apply') + button('delete', 'Remove')
                : button('play', 'Listen') + button('place', 'Add to project') + button('edit', 'Edit audio');
            return `<div class="asset" data-row="${i}" data-kind="${esc(r.kind || 'project')}" data-open="${!!active}">${icon(r.project_id ? 'piano' : r.settings ? 'midi' : 'audio')}
          <div class="meta"><b>${esc(r.title || r.name)}</b><small>${meta}</small></div>
          <div class="actions">${actions}</div></div>`;
          })
          .join('') ||
        `<div class="empty"><h2>${query ? 'No matches' : 'No ' + types[tab].toLowerCase() + ' yet'}</h2>${query ? 'Try another name.' : tab === 'projects' ? 'Start with a blank score or an arrangement.' : tab === 'presets' ? 'Save the current channel or master settings to reuse them.' : 'Import a sample, record a performance or keep a generated take.'}</div>`;
      list.onclick = (e) => {
        const el = e.target.closest('[data-action]');
        if (!el) return;
        const row = filtered[+el.closest('[data-row]').dataset.row];
        switch (el.dataset.action) {
          case 'open':
            return openProject(row.project_id, 'composer');
          case 'mix':
            return openProject(row.project_id, 'mix-master');
          case 'play':
            return preview(row, el);
          case 'place':
            return place(row.take_id, false);
          case 'edit':
            return place(row.take_id, true);
          case 'apply':
            return choosePreset(row);
          case 'delete':
            return removePreset(row);
        }
      };
    };
    const sort = find('#hubSort');
    sort.value = order;
    sort.onchange = () => {
      order = sort.value;
      render();
    };
    search = find('#hubSearch');
    search.value = query;
    search.oninput = () => {
      query = search.value;
      render();
    };
    render();
  }
  return {
    show,
    reset,
    choose: (k) => {
      tab = k;
      query = '';
      order = '';
    },
    search: () => search?.focus(),
  };
}
