import { savedKeys, keyboardSamples, keyVoice } from './composer-live.mjs';
const pitch = (n) =>
  ['C', 'C♯', 'D', 'D♯', 'E', 'F', 'F♯', 'G', 'G♯', 'A', 'A♯', 'B'][n % 12] + (Math.floor(n / 12) - 1);
export function instrumentBrowser({
  root,
  api,
  audio,
  library,
  marketplace,
  catalog,
  dialog,
  part,
  patch,
  esc,
  tell,
  add,
}) {
  const $ = root.getElementById;
  const style = root.host.ownerDocument.createElement('style');
  style.textContent = `
    dialog:has(#voices){width:min(820px,96vw);padding:18px;max-height:92dvh}
    #voices{display:grid;grid-template-columns:minmax(0,1.2fr) minmax(235px,1fr);border:1px solid var(--line);border-radius:9px;overflow:hidden}
    #voiceList{height:min(54dvh,460px);overflow:auto;background:var(--bg);border-right:1px solid var(--line)}
    #voiceList button{border:0;border-radius:0;border-bottom:1px solid var(--line);display:flex;align-items:center;justify-content:space-between;text-align:left;width:100%;padding:11px 14px;white-space:normal;background:transparent}
    #voiceList button:hover{background:var(--surface)}#voiceList button[aria-current=true]{background:var(--hot);box-shadow:inset 3px 0 var(--good)}
    #voiceList b{display:block;color:var(--ink);margin-bottom:2px}
    #voiceList em{font-style:normal;font-size:16px;color:var(--peach)}
    #voiceCard{align-content:start;padding:15px;max-height:min(54dvh,460px);overflow:auto}
    #voiceCard p{margin:0;line-height:1.5;font-size:13px}#voiceCard a{color:var(--good)}
    #voiceCard .keybed{display:flex;gap:1px;position:relative;height:70px}
    #voiceCard .keybed button{background:#e6eaf1;color:#293038;border:0;flex:1;padding:2px;align-items:end;font-size:10px;touch-action:none}
    #voiceCard .keybed button[data-sharp]{background:#222b38;color:white;position:absolute;height:60%;width:9%;z-index:1;transform:translateX(-50%)}
    #voiceCard .keybed button:active{background:var(--peach)}
    #voiceFilters>*{flex:auto}#voiceFilters input{flex:2;min-width:150px}
    #voiceStatus{font-variant-numeric:tabular-nums;min-height:18px}
    @media(max-width:640px){#voices{grid-template-columns:1fr}#voiceList{height:24dvh}#voiceCard{max-height:40dvh}#voiceCard .keybed{height:54px}}
  `;
  root.append(style);
  let ticket = 0,
    velocity = 76,
    current,
    voice,
    cache = new Set();
  const stop = () => {
    ticket++;
    voice?.release(undefined, true);
    voice = null;
  };
  const status = (text) => {
    if ($('voiceStatus')) $('voiceStatus').textContent = text;
  };
  async function preview(i, note = i.preview_pitch) {
    stop();
    const version = ticket;
    try {
      const ctx = audio();
      await ctx.resume();
      status('Loading ' + i.name + '…');
      const bank = await library.keys(i.id, [{ pitch: note, velocity }]);
      if (version !== ticket || !$('dialog').open) return;
      voice = keyVoice(ctx, bank, note, velocity, ctx.destination);
      voice?.release(ctx.currentTime + 1);
      status('Playing ' + i.name + ' · ' + pitch(note) + ' · velocity ' + velocity);
    } catch (e) {
      if (version === ticket) status(e.message);
    }
  }

  function open() {
    const store = catalog();
    const choices = store.instruments.filter((i) => i.id !== 'audio' && i.category);
    const categories = [...new Set(choices.map((i) => i.category))].sort();
    const packs = [...new Set(choices.map((i) => i.pack))].sort();
    const starred = (id) => store.favorites.includes(id);
    let selected = choices.find((i) => i.id === part()?.instrument) || choices[0];
    let running = false,
      abort = false;
    dialog(
      'Instruments',
      `<div class="flex" id="voiceFilters">
    <input type="search" id="voiceSearch" aria-label="Search instruments and characteristics" placeholder="Search by name or sound…">
    <select id="voiceType" aria-label="Instrument family"><option value="">All families</option>${categories.map((k) => `<option>${esc(k)}</option>`).join('')}</select>
    <select id="voicePack" aria-label="Collection"><option value="">All collections</option>${packs.map((k) => `<option>${esc(k)}</option>`).join('')}</select>
    <select id="voiceFilter" aria-label="Show instruments"><option value="">All sounds</option><option value="favorite">★ Favorites</option><option value="download">Downloaded</option></select></div>
    <div id="voices"><div id="voiceList"></div><div id="voiceCard" class="stack"></div></div>
    <div class="pair"><small id="voiceCount"></small><div class="flex"><button id="findPacks">Get instruments</button><button id="downloadList">Cache previews</button><button id="cancelList" hidden>Cancel</button></div></div>
    <small id="voiceStatus" role="status">Downloads keep keyboard previews in this browser. Full instruments stay on the server.</small>`,
    );
    if (!$('voices')) return;
    $('findPacks').onclick = () => {
      stop();
      $('dialog').close();
      marketplace();
    };
    const session = (current = {});
    $('dialog').addEventListener(
      'close',
      () => {
        abort = true;
        if (session === current) {
          stop();
          current = null;
        }
      },
      { once: true },
    );
    function matches() {
      const words = $('voiceSearch').value.toLowerCase().split(/\s+/);
      const filter = $('voiceFilter').value;
      return choices.filter(
        (i) =>
          (!$('voiceType').value || i.category === $('voiceType').value) &&
          (!$('voicePack').value || i.pack === $('voicePack').value) &&
          (!filter || (filter === 'favorite' ? starred(i.id) : cache.has(i.id))) &&
          words.every((w) =>
            [i.name, i.category, i.pack, i.description, i.license, i.engine, ...i.tags]
              .join(' ')
              .toLowerCase()
              .includes(w),
          ),
      );
    }
    async function download(items, keep) {
      if (running || !items.length) return;
      running = true;
      abort = false;
      draw();
      let n = 0;
      try {
        for (const i of items) {
          if (session !== current || abort) break;
          status((keep ? 'Downloading ' : 'Removing ') + i.name + ' · ' + (n + 1) + ' / ' + items.length);
          await library.download(i.id, keep);
          if (keep) cache.add(i.id);
          else cache.delete(i.id);
          ++n;
        }
        if (session === current) status((keep ? 'Downloaded ' : 'Removed ') + n + ' keyboard banks.');
      } catch (e) {
        if (session === current) status(e.message);
      } finally {
        running = false;
        if (session === current) draw();
      }
    }
    $('cancelList').onclick = () => (abort = true);
    $('downloadList').onclick = () =>
      download(
        matches().filter((i) => i.installed && !cache.has(i.id)),
        true,
      );

    function draw() {
      const items = matches(),
        list = $('voiceList'),
        offset = list.scrollTop;
      if (!items.includes(selected)) selected = items[0];
      list.innerHTML = items
        .map(
          (i) => `<button data-voice="${i.id}" aria-current="${selected === i}">
      <span><b>${esc(i.name)}</b><small>${esc(i.pack)} · ${esc(i.category)}</small></span><em>${cache.has(i.id) ? '↓ ' : ''}${starred(i.id) ? '★' : ''}</em></button>`,
        )
        .join('');
      list.scrollTop = offset;
      $('voiceCount').textContent =
        items.length + ' of ' + choices.length + ' instruments · ' + cache.size + ' downloaded';
      $('cancelList').hidden = !running;
      const bytes = items
        .filter((i) => i.installed && !cache.has(i.id))
        .reduce((n, i) => n + keyboardSamples(i).length * 88200 + 44, 0);
      $('downloadList').textContent = 'Cache previews · ' + (bytes / 1e6).toFixed(1) + ' MB';
      $('downloadList').disabled = running || !bytes;
      const i = selected;
      if (!i) {
        $('voiceCard').textContent = 'No matches. Try a sound like warm or plucked.';
        return;
      }
      const base = 12 * Math.floor(i.preview_pitch / 12);
      let w = 0;
      const bed = Array.from({ length: 13 }, (_, j) => {
        const n = base + j,
          k = pitch(n),
          sharp = k.includes('♯');
        const attrs = sharp ? `data-sharp style="left:${(100 * w) / 8}%"` : '';
        if (!sharp) w++;
        return `<button data-preview="${n}" aria-label="Play ${k}" ${attrs} ${n < i.low || n > i.high || !i.installed ? 'disabled' : ''}>${!j || j === 12 ? k : ''}</button>`;
      }).join('');
      $('voiceCard').innerHTML =
        `<div class="pair"><h2>${esc(i.name)}</h2><button id="star" aria-label="Favorite" aria-pressed="${starred(i.id)}">${starred(i.id) ? '★' : '☆'}</button></div>
      <p>${esc(i.description)}</p><small>${esc(i.engine)} · ${pitch(i.low)} – ${pitch(i.high)}</small>
      <div class="strip" role="group" aria-label="Preview velocity">${[
        [40, 'Soft'],
        [76, 'Medium'],
        [108, 'Strong'],
      ]
        .map(
          ([v, label]) =>
            `<button data-strike="${v}" aria-pressed="${v === velocity}" ${i.installed ? '' : 'disabled'}>${label}</button>`,
        )
        .join('')}</div>
      <div class="keybed">${bed}</div>
      <div class="flex"><button id="sampleVoice">▶ Preview</button><button id="keepVoice">${cache.has(i.id) ? 'Remove download' : 'Download keys'}</button></div>
      <div class="flex"><button class="primary" id="useVoice">Use on track</button><button id="newVoice">+ New track</button></div>
      <small>${esc(i.pack)} · ${esc(i.license)}<br>${esc(i.attribution)} ${i.source ? `<a href="${esc(i.source)}" target="_blank" rel="noopener noreferrer">Source</a>` : ''}</small>`;
      $('star').onclick = async () => {
        try {
          $('star').disabled = true;
          const result = await api('favorite', { instrument: i.id, favorite: !starred(i.id) });
          store.favorites = result.favorites;
          if (session === current) draw();
        } catch (e) {
          if (session === current) tell(e.message, true);
        }
      };
      for (const btn of root.querySelectorAll('[data-preview]'))
        btn.onclick = () => preview(i, +btn.dataset.preview);
      for (const btn of root.querySelectorAll('[data-strike]'))
        btn.onclick = () => {
          velocity = +btn.dataset.strike;
          for (const b of root.querySelectorAll('[data-strike]')) b.setAttribute('aria-pressed', b === btn);
          preview(i);
        };
      $('sampleVoice').onclick = () => preview(i);
      $('keepVoice').onclick = () => download([i], !cache.has(i.id));
      $('keepVoice').disabled = running || !i.installed;
      $('useVoice').disabled = !part() || !i.installed;
      $('useVoice').onclick = () =>
        patch({
          instrument: i.id,
          articulation: 'natural',
          ...(part().name === choices.find((p) => p.id === part().instrument)?.name ? { name: i.name } : {}),
        });
      $('newVoice').onclick = () => add(i);
      $('newVoice').disabled = $('sampleVoice').disabled = !i.installed;
    }
    $('voiceFilters').oninput = () => {
      $('voiceList').scrollTop = 0;
      draw();
    };
    $('voiceList').onclick = (e) => {
      const id = e.target.closest('button')?.dataset.voice;
      if (!id) return;
      selected = choices.find((i) => i.id === id);
      draw();
      if (selected.installed) preview(selected);
    };
    draw();
    $('voiceSearch').focus();
    savedKeys()
      .then((keys) => {
        if (session === current) {
          cache = keys;
          draw();
        }
      })
      .catch(() => {});
  }
  return { open, stop };
}
