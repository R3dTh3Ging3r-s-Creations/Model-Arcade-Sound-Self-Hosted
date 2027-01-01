// The Library installs samples on the Sound host. Keyboard preview caches are device-local.
const style = `
#market{max-width:1520px;margin:auto;padding:22px clamp(16px,3vw,48px);min-width:0;--divider:1px solid var(--line);font-variant-numeric:tabular-nums}
#market :is(button,input,select){min-height:35px}
#market button.primary:hover:enabled{background:#ffbf9c;color:#151a21}
#market button.danger:hover:enabled{background:#723744;color:white}
#market :is(h2,h4){margin:0;letter-spacing:-.035em;font-weight:640;font-size:23px;line-height:1.25}
#market :is(p,small,h4,b,a){overflow-wrap:anywhere}
#market a{color:var(--good);text-underline-offset:3px}
#market .mkHeading{gap:16px;margin-bottom:18px}
#marketBack{padding-inline:8px 12px}
#marketStorage{display:inline-grid;gap:3px 14px;text-align:left;min-width:205px;grid-template-columns:minmax(0,1fr) auto;font-size:12px}
#marketStorage progress{grid-column:1/-1;width:100%;height:6px}
#market progress{accent-color:var(--good)}
#market #marketPolicy{display:grid;grid-template-columns:minmax(380px,1fr) minmax(235px,.75fr) minmax(234px,.65fr);margin-bottom:16px;background:var(--panel);padding:18px;border:var(--divider);border-radius:8px;gap:22px;align-items:center}
#marketPolicy .stack{gap:7px}
#marketPolicy strong{font-size:15px}
#marketPolicy dl{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:8px;margin:0}
#marketPolicy :is(dt,dd){margin:0}
#marketPolicy dt{font-size:12px;color:var(--muted)}
#marketPolicy dd{font-weight:590;font-size:14px}
#marketFree{color:var(--good)}
#marketPolicy .two{grid-template-columns:minmax(0,1.3fr) minmax(0,1fr)}
#marketPolicy input[type=number]{width:100%}
#marketBudgetHint[data-error]{color:var(--peach)}
@media(max-width:1020px){
#market #marketPolicy{grid-template-columns:repeat(2,minmax(0,1fr));gap:16px}
#marketPolicy .mkMeter{grid-column:1/-1}
}
@media(max-width:560px){
#market #marketPolicy{grid-template-columns:minmax(0,1fr);padding:14px}
#marketPolicy dl{grid-template-columns:repeat(2,minmax(0,1fr))}
}
#market .mkAllow{display:flex;align-items:center;flex-direction:row;color:var(--ink);font-size:13px}
#marketAllowMcp{accent-color:var(--good);width:17px}
#market .mkFilter{gap:10px}
#market .mkTabs{display:flex;min-width:0;gap:5px;margin-right:auto}
#market .mkTabs button{background:none;border:0;color:var(--muted);font-weight:560;gap:8px}
#market .mkTabs button[aria-pressed=true]{background:var(--hot);color:var(--ink)}
#market .mkTabs button:hover{color:var(--ink)}
#market .mkTabs span{font-size:12px;color:var(--muted)}
#market .mkTabs [aria-pressed=true] span{color:var(--good)}
#marketSearch{width:clamp(190px,21vw,325px);padding-inline:32px 10px}
#market .mkSearch{position:relative}
#market .mkSearch svg{position:absolute;left:10px;top:9px;pointer-events:none}
#market .mkFilter select{max-width:190px}
#market .mkBar{padding:10px 12px;background:var(--panel);border:var(--divider);margin-top:14px;border-radius:6px;gap:12px}
#marketTransfer progress{flex:1 1 130px;min-width:70px;height:11px}
#market .mkGrid{display:grid;grid-template-columns:minmax(0,1fr) clamp(310px,28vw,395px);gap:24px;align-items:start;margin-top:18px}
#market .mkHead{font-size:10.5px;color:var(--muted);letter-spacing:.1em;text-transform:uppercase;min-height:36px;font-weight:670;border-top:var(--divider)}
#market .mkFields{display:grid;grid-template-columns:40px minmax(0,1.5fr) minmax(0,1fr) minmax(0,.7fr) 100px;gap:12px;align-items:center;padding-inline:12px}
#marketList{height:clamp(330px,calc(100dvh - 380px),800px);overflow:auto;overscroll-behavior:contain;border-block:var(--divider)}
#market .mkRow{display:flex;align-items:center;gap:0;padding-left:12px;position:relative;border-bottom:var(--divider)}
#market .mkRow:hover{background:var(--panel)}
#market .mkRow[data-current]{background:var(--hot);box-shadow:inset 3px 0 var(--good)}
#market .mkRow button:focus-visible{outline-offset:-2px}
#market .mkRow .mkItem{grid-template-columns:minmax(0,1.5fr) minmax(0,1fr) minmax(0,.7fr) 100px;text-align:left;white-space:normal;border:0;background:none;border-radius:0;padding-block:13px;font-weight:450;flex:1;min-width:0}
#market .mkRow .mkItem>span{min-width:0}
#market .mkItem b,#market .mkItem small,#market .mkItem .mkClip{display:block;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
#market .mkItem b{font-size:14px;font-weight:580;margin-bottom:2px}
#market .mkItem small{line-height:1.5}
#market .mkTry{color:var(--tone);width:40px;height:40px;padding:5px;border:0;background:color-mix(in srgb,var(--tone) 11%,transparent)}
#market .mkTry svg{width:17px;height:17px}
#market .mkTry[aria-pressed=true],#market .mkTry:hover:enabled{background:var(--tone);color:#10151d}
#market .mkState{display:flex;align-items:center;gap:6px;font-size:12px;line-height:1.35;color:var(--muted)}
#market .mkState svg{height:15px;width:15px}
#market .mkReady{color:var(--good)}
#market .mkNew{color:var(--peach)}
#market .mkEmpty{display:grid;text-align:center;justify-items:center;gap:16px;padding:52px 16px}
#market .mkInfo{min-width:0;background:var(--panel);border:var(--divider);border-radius:10px;overflow:hidden}
#market .mkHero{background:linear-gradient(135deg,color-mix(in srgb,var(--tone) 10%,transparent),transparent 95%);border-bottom:var(--divider);padding:18px 18px 16px}
#market .mkHero h3{color:var(--tone)}
#market .mkHero small{line-height:1.45}
#market .mkHero h4{margin-bottom:4px}
#market .mkReg{margin-top:5px}
#market .mkReg svg{display:block;width:100%;margin-bottom:6px}
#market .mkControls{padding:16px 18px;gap:15px}
#market .mkControls .block{gap:8px}
#market .mkControls p{font-size:12px;color:var(--muted);line-height:1.5}
#market .mkAction{display:flex;align-items:center;gap:8px;flex-wrap:wrap;min-width:0}
#marketTrack{flex:1 1 120px;min-width:90px}
#market .mkAction button{flex:1 1 auto}
#market #marketListen{display:flex;gap:10px;padding:9px 12px;background:var(--bg);color:var(--tone);border-color:var(--edge)}
#market #marketListen span:first-of-type{color:var(--ink)}
#market #marketListen:hover:enabled{border-color:var(--tone)}
#marketListen progress{flex:1 1 100px;height:7px;width:45px;accent-color:var(--tone)}
#market #marketCopy{min-height:26px;padding:3px 7px;font-size:12px}
#marketStatus{display:block;font-size:12px;margin-top:12px;min-height:18px;color:var(--muted)}
#marketStatus[data-urgent]{color:var(--peach)}
#marketResults{display:none}
@media(max-width:1160px){
#market .mkGrid{gap:16px}
#market .mkFields{grid-template-columns:40px minmax(0,1fr) minmax(0,.88fr) 95px}
#market .mkRow .mkItem{grid-template-columns:minmax(0,1fr) minmax(0,.88fr) 95px}
#market .mkFields>.mkLicense{display:none}
#market .mkFilter .mkTabs{flex:1 1 100%}
#market .mkFilter .mkSearch{flex:auto}
#marketSearch{width:100%}
}
@media(max-width:920px){
#market .mkFields{grid-template-columns:40px minmax(0,1fr) 95px}
#market .mkRow .mkItem{grid-template-columns:minmax(0,1fr) 95px}
#market .mkFields>.mkPack{display:none}
}
@media(max-width:760px){
#market{padding:14px}
#market .mkHeading{gap:10px;justify-content:space-between;margin-bottom:14px}
#market .mkHeading h2{order:4;flex:1 1 100%;font-size:21px}
#market .mkHeading .grow{display:none}
#marketStorage{min-width:0}
#market .mkFilter .mkSearch{flex:1 1 100%}
#market .mkTabs{gap:4px;justify-content:space-between}
#market .mkTabs button{font-size:12px;padding-inline:6px;gap:4px}
#market .mkGrid{display:block;margin-top:12px}
#market .mkFilter select{flex:1;max-width:none;width:110px}
#marketList{height:auto;max-height:none;overflow:visible}
#market .mkFields{gap:9px;padding-inline:7px}
#market .mkRow{padding-left:7px}
#market .mkRow .mkItem{padding-block:12px}
#market:not([data-open]) .mkInfo,#market[data-open] :is(.mkCollection,.mkFilter){display:none}
#market[data-open] #marketResults{display:inline-flex;margin-bottom:12px}

}
@media(max-width:375px){
#market .mkFields{grid-template-columns:40px minmax(0,1fr) 83px}
#market .mkRow .mkItem{grid-template-columns:minmax(0,1fr) 83px}
#market .mkTabs button{white-space:normal}
#market .mkTabs span{display:none}
#market .mkState{font-size:11px;gap:3px}
}
`;

const tones = {
  Keys: '#83baff',
  Strings: '#72dec6',
  Orchestra: '#f5ce75',
  Band: '#ffa477',
  Electronic: '#baa3ff',
  World: '#ed91bf',
  Percussion: '#e6cb7e',
};
const tint = (i) => tones[i.category] || 'var(--good)';
function collection(i) {
  if (i.pack === 'freepats') return 'FreePats';
  if (i.pack === 'sfzinstruments') return 'SFZ Instruments';
  if (i.pack === 'sgossner' && i.source.includes('/VCSL/')) return 'Versilian Studios · VCSL';
  return i.pack;
}
const busy = (i) => i?.state === 'checking' || i?.state === 'downloading';
const words = (s) => s.toLowerCase().normalize('NFD').replace(/\p{M}/gu, '');
const unit = 1024 ** 2;
function size(n) {
  if (!n) return '0 MiB';
  if (n < unit) return Math.ceil(n / 1024) + ' KiB';
  return (n / unit).toFixed(n < 10 * unit ? 1 : 0) + ' MiB';
}
function storageSize(bytes) {
  if (bytes < 1024 * unit) return size(bytes);
  return Number((bytes / (1024 * unit)).toFixed(2)) + ' GiB';
}
function limitSize(mib) {
  return mib % 1024 ? mib.toLocaleString('en-US') + ' MiB' : mib / 1024 + ' GiB';
}
function pitch(n) {
  return ['C', 'C♯', 'D', 'D♯', 'E', 'F', 'F♯', 'G', 'G♯', 'A', 'A♯', 'B'][n % 12] + (Math.floor(n / 12) - 1);
}

// The tint shows the recommended register in the full MIDI range, including sharps.
function register(i) {
  if (i.percussion || !Number.isInteger(i.low) || !Number.isInteger(i.high)) return '';
  let white = '',
    black = '',
    x = 0;
  for (let n = 0; n < 128; n++) {
    const active = n >= i.low && n <= i.high;
    if ([1, 3, 6, 8, 10].includes(n % 12)) {
      black += `<rect x="${x - 3.6}" width="6" height="39" fill="${active ? '#121b24' : '#161c25'}"/>`;
    } else {
      white += `<rect x="${x}" width="9" height="64" rx="1.1" fill="${active ? 'var(--tone)' : '#414b5a'}" />`;
      x += 10;
    }
  }
  return `<div class="mkReg">
   <svg viewBox="0 0 750 64" aria-hidden="true">${white + black}</svg>
   <div class="pair"><small>Suggested register</small><b>${pitch(i.low)} – ${pitch(i.high)}</b></div></div>`;
}
function layout(icon) {
  return `<style>${style}</style>
 <section id="market" aria-labelledby="marketHeading">
 <div class="flex mkHeading">
 <button id="marketBack"><svg aria-hidden="true" width="15" height="15" stroke="currentColor" fill="none" stroke-width="1.9" viewBox="0 0 20 20"><path d="M13 4L7 10L13 16"/></svg>Library</button>
 <h2 id="marketHeading">Instrument Marketplace</h2><span class="grow"></span>
 <button id="marketStorage" aria-controls="marketPolicy" aria-expanded="false" hidden>
   <span>Storage</span><span id="marketUsage"></span><progress aria-label="Instrument storage used"></progress>
 </button>
 </div>
 <form id="marketPolicy" hidden>
 <div class="stack mkMeter">
   <strong>Server storage</strong>
   <dl>
     <div><dt>Installed</dt><dd id="marketUsed"></dd></div>
     <div><dt>Budget left</dt><dd id="marketBudgetRemaining"></dd></div>
     <div><dt>Available now</dt><dd id="marketFree"></dd></div>
     <div><dt>Disk reserve</dt><dd id="marketReserve"></dd></div>
   </dl>
   <small id="marketCapacityNote"></small>
 </div>
 <div class="stack">
   <strong>Instrument budget</strong>
   <div class="two">
     <label>GiB<input id="marketGiB" type="number" inputmode="decimal" step="any" aria-describedby="marketBudgetHint" required></label>
     <label>Exact MiB<input id="marketLimit" type="number" inputmode="numeric" step="1" aria-describedby="marketBudgetHint" required></label>
   </div>
   <small id="marketBudgetHint" aria-live="polite"></small>
 </div>
 <div class="stack">
   <label class="mkAllow"><input id="marketAllowMcp" type="checkbox">Allow MCP installs and removals</label>
   <small>A manager key needs the instruments:write permission.</small>
   <button class="primary" id="marketSavePolicy">Save policy</button>
 </div>
 </form>
 <div class="flex mkFilter">
 <div class="mkTabs" role="group" aria-label="Availability">
 <button data-scope="all" aria-pressed="true">All <span></span></button>
 <button data-scope="download" aria-pressed="false">Free downloads <span></span></button>
 <button data-scope="installed" aria-pressed="false">Installed <span></span></button>
 </div>
 <label class="mkSearch"><svg aria-hidden="true" viewBox="0 0 20 20" width="17" height="17" stroke="currentColor" stroke-width="1.7" fill="none"><circle cx="8.5" cy="8.5" r="6"/><path d="M13 13l5 5"/></svg>
 <input id="marketSearch" type="search" aria-label="Search instruments" autocomplete="off" placeholder="Search name, tone or maker"></label>
 <select id="marketFamily" aria-label="Instrument family"></select><select id="marketPack" aria-label="Collection"></select>
 <button id="marketRefresh" aria-label="Refresh instruments" title="Refresh instruments">${icon('reload')}</button>
 </div>
 <div class="mkBar flex" id="marketTransfer" hidden>
   <b></b><progress aria-label="Download progress"></progress><small></small><button id="marketLocate">Show</button>
 </div>
 <div id="marketStatus" role="status" aria-live="polite">Loading instruments…</div>
 <div class="mkGrid">
  <div class="mkCollection">
    <div class="mkFields mkHead" aria-hidden="true"><span></span><span id="marketCount">Instrument</span><span class="mkPack">Collection</span><span class="mkLicense">License</span><span>Availability</span></div>
    <div id="marketList" role="group" aria-label="Instrument results. Use arrow keys to select and Space to preview."></div>
  </div>
  <button id="marketResults">Back to results</button>
  <section class="mkInfo" id="marketInfo" aria-label="Selected instrument" hidden></section>
 </div>
 </section>`;
}

export function instrumentMarket({
  api,
  audio,
  icon,
  esc,
  getScore,
  stop,
  endListening,
  useInstrument,
  updateCatalog,
  back,
}) {
  let current;
  let filters = {},
    selected;
  function close() {
    current?.dispose();
    current = null;
  }
  function reset() {
    close();
    filters = {};
    selected = null;
  }
  function show(host, preferred = null) {
    close();
    if (preferred) {
      selected = preferred;
      filters = { scope: 'all' };
    }
    endListening();
    host.innerHTML = layout(icon);
    const view = (current = { dispose, host });
    const $ = (id) => host.querySelector('#market' + id);
    const all = (q) => host.querySelectorAll(q);
    const open = () => current === view && host.contains(panel);
    const panel = $('');
    let rows = [],
      policy,
      active,
      transferTimer,
      pending = false,
      progressFrame,
      playback,
      clip,
      destination = '';
    const mobile = window.matchMedia('(max-width:760px)');
    function dispose() {
      clearTimeout(transferTimer);
      window.removeEventListener('pagehide', stopPreview);
      stopPreview();
      if (host.contains(panel)) host.replaceChildren();
    }
    function message(text, urgent = false) {
      if (!open()) return;
      $('Status').textContent = text;
      $('Status').toggleAttribute('data-urgent', urgent);
    }
    function options(id, label, values, selected) {
      const choices = [...new Set(values.filter(Boolean))].sort();
      $(id).innerHTML =
        `<option value="">${label}</option>` + choices.map((v) => `<option>${esc(v)}</option>`).join('');
      $(id).value = choices.includes(selected) ? selected : '';
    }
    const row = (id) => rows.find((i) => i.id === id);
    function matches() {
      const terms = words($('Search').value).trim().split(/\s+/);
      const family = $('Family').value,
        pack = $('Pack').value;
      const match = rows.filter(
        (i) =>
          (!family || family === i.category) &&
          (!pack || pack === collection(i)) &&
          terms.every((w) => i.index.includes(w)),
      );
      const scopes = {
        all: match,
        download: match.filter((i) => i.managed && !i.installed && i.state !== 'unavailable'),
        installed: match.filter((i) => i.installed),
      };
      for (const el of all('[data-scope]')) {
        const key = el.dataset.scope;
        el.querySelector('span').textContent = scopes[key].length;
        el.setAttribute('aria-pressed', String(key === (filters.scope || 'all')));
      }
      return { items: scopes[filters.scope || 'all'], total: match.length };
    }
    function state(i) {
      if (i.installed) return '<span class="mkState mkReady">✓ Installed</span>';
      if (busy(i))
        return `<span class="mkState mkNew">${i.state === 'downloading' ? 'Installing' : 'Checking'}</span>`;
      if (i.state === 'failed') return '<span class="mkState danger">Retry</span>';
      if (!i.managed || i.state === 'unavailable') return '<span class="mkState">Unavailable</span>';
      return `<span class="mkState mkNew">${icon('download')}${size(i.download_bytes)}</span>`;
    }
    function listing() {
      const { items, total } = matches();
      if (!items.some((i) => i.id === selected)) {
        stopPreview();
        selected = items[0]?.id;
        clip = null;
        panel.removeAttribute('data-open');
      }
      $('Count').textContent = 'Instrument · ' + items.length;
      const target = $('List');
      const offset = target.scrollTop;
      target.innerHTML =
        items
          .map(
            (i) => `<div class="mkRow" style="--tone:${tint(i)}" ${i.id === selected ? 'data-current' : ''}>
       <button class="mkTry" tabindex="${i.id === selected ? 0 : -1}" data-preview="${esc(i.id)}" aria-pressed="false" ${i.preview ? '' : 'disabled'}
         title="${i.preview ? 'Preview' : 'No preview for'} ${esc(i.name)}" aria-label="Preview ${esc(i.name)}">${icon('play')}</button>
       <button tabindex="${i.id === selected ? 0 : -1}" data-instrument="${esc(i.id)}" aria-current="${selected === i.id}" class="mkItem mkFields">
         <span><b title="${esc(i.name)}">${esc(i.name)}</b><small>${esc(i.category)} · ${esc(i.description)}</small></span>
         <span class="mkPack"><span class="mkClip">${esc(collection(i))}</span><small>${esc(i.engine)}</small></span>
         <span class="mkLicense mkClip">${esc(i.license)}</span>${state(i)}
       </button></div>`,
          )
          .join('') ||
        `<div class="mkEmpty"><b>${rows.length ? 'No matching instruments' : 'No instruments available'}</b>
       <small>${total ? 'There are matches in another tab.' : rows.length ? 'Try a different family, collection or sound.' : 'Refresh to check the server again.'}</small>
       <button id="marketClear">${total ? 'Show all matches · ' + total : rows.length ? 'Clear filters' : 'Refresh'}</button></div>`;
      target.scrollTop = offset;
      if ($('Clear'))
        $('Clear').onclick = () => {
          if (total) {
            filters.scope = 'all';
            filter();
          } else if (rows.length) clearFilters();
          else refresh();
        };
      details();
    }
    function select(id, reveal = true) {
      const i = row(id);
      if (!i) return;
      if (selected !== id) {
        stopPreview();
        selected = id;
        clip = null;
        for (const el of all('[data-instrument]')) {
          const yes = el.dataset.instrument === id;
          el.setAttribute('aria-current', String(yes));
          el.tabIndex = el.previousElementSibling.tabIndex = yes ? 0 : -1;
          el.parentElement.toggleAttribute('data-current', yes);
        }
        details();
      }
      if (reveal && mobile.matches) {
        panel.setAttribute('data-open', '');
        $('Results').focus({ preventScroll: true });
        panel.scrollIntoView({ block: 'start' });
      }
    }

    function details() {
      const i = row(selected),
        container = $('Info');
      container.hidden = !i;
      if (!i) {
        container.replaceChildren();
        return;
      }
      const score = getScore();
      const managed = policy.enabled && policy.can_manage;
      const ready = i.installed && !busy(i);
      const need = !!i.managed && i.state !== 'unavailable' && !i.installed;
      const blocked = (i.storage_bytes ?? i.download_bytes) > policy.available_bytes;
      const source = /^https:\/\//i.test(i.source || '')
        ? `<a href="${esc(i.source)}" target="_blank" rel="noopener noreferrer">Source</a>`
        : '';
      const tracks = score?.tracks || [];
      const disabled = !policy.enabled
        ? 'Server downloads are disabled.'
        : !policy.can_manage
          ? 'A server manager can install this instrument.'
          : blocked
            ? 'This download exceeds available storage.'
            : '';
      const credit = [i.name, i.attribution, i.license, i.source].filter(Boolean).join(' · ');
      container.style.setProperty('--tone', tint(i));
      container.innerHTML = `<div class="mkHero stack">
     <div class="pair"><h3>${esc(i.category)}</h3>${state(i)}</div>
     <div><h4 id="marketTitle">${esc(i.name)}</h4><small>${esc(i.description)}</small></div>
     ${register(i)}
     <button id="marketListen" aria-pressed="false" ${i.preview ? '' : 'disabled'}>
       ${icon('play')}<span>${i.preview ? 'Preview' : 'No preview'}</span>
       <progress max="1" value="0" aria-label="Preview playback"></progress>
       <small>${i.preview_bytes ? size(i.preview_bytes) : ''}</small>
     </button></div>
     <div class="mkControls stack">
     ${
       ready
         ? `<div class="stack">
       <small>${score ? 'Project · ' + esc(score.title) : 'Start a project with this sound.'}</small>
       <div class="mkAction">
       <select id="marketTrack" aria-label="Destination track" ${score ? '' : 'disabled'}>
         <option value="">New track</option>
         ${tracks.map((t) => `<option value="${esc(t.id)}" ${destination === t.id ? 'selected' : ''}>${esc(t.name)}</option>`).join('')}
       </select><button class="primary" id="marketUse">${icon('plus')}Add track</button>
       </div></div>`
         : need
           ? `<div class="stack">
         ${i.state === 'failed' ? `<span class="danger">${esc(i.error || 'Installation failed.')}</span>` : ''}
         <button id="marketInstall" class="primary">${icon('download')}${busy(i) ? 'Installing…' : i.state === 'failed' ? 'Retry' : 'Install'} · ${size(i.download_bytes)}</button>
         <p>${disabled || 'Free download to this Sound server.'}</p>
       </div>`
           : `<small>${esc(i.error || 'This instrument is unavailable on the server.')}</small>`
     }
     <div class="block"><div class="pair"><h3>Collection</h3><small>${esc(i.engine)}</small></div>
        <b>${esc(collection(i))}</b>
        <div class="pair"><span>${esc(i.license)}</span><div class="flex">${source}<button id="marketCopy">Copy credit</button></div></div>
        <p>${esc(i.attribution)}</p>
     </div>
     ${
       ready && i.managed
         ? `<div class="block">
        <div class="pair"><small>${size(i.storage_bytes ?? i.download_bytes)} on server</small>
        ${managed ? `<button class="danger" id="marketRemove" ${i.protected ? 'disabled' : ''}>Remove</button>` : ''}</div>
        ${i.protected ? '<small>Protected by saved projects or their history.</small>' : ''}
        <div id="marketConfirmRow" class="stack" hidden>
          <b>Remove ${esc(i.name)} from this server?</b>
          <p>Everyone will need to install it again before using it.</p>
          <div class="mkAction"><button id="marketCancel">Cancel</button><button class="danger" id="marketConfirm">Remove for everyone</button></div>
        </div></div>`
         : ''
     }
     </div>`;
      $('Listen').onclick = () => listen(i);
      $('Copy').onclick = async () => {
        try {
          await navigator.clipboard.writeText(credit);
          if (open() && selected === i.id) $('Copy').textContent = 'Copied';
        } catch {
          if (!open() || selected !== i.id) return;
          const input = document.createElement('textarea');
          input.setAttribute('aria-label', 'Instrument credit');
          input.readOnly = true;
          input.value = credit;
          $('Copy').parentElement.replaceChildren(input);
          input.select();
        }
      };
      if ($('Install')) $('Install').onclick = () => transfer('install', i);
      if ($('Remove')) {
        $('Remove').onclick = () => {
          $('ConfirmRow').hidden = false;
          $('Remove').hidden = true;
          $('Cancel').focus();
        };
        $('Cancel').onclick = () => {
          $('ConfirmRow').hidden = true;
          $('Remove').hidden = false;
          $('Remove').focus();
        };
        $('Confirm').onclick = () => transfer('remove', i);
      }
      if ($('Track')) {
        $('Track').onchange = () => {
          destination = $('Track').value;
          controls();
        };
        $('Use').onclick = async () => {
          const trackId = $('Track').value || null;
          if (pending) return;
          stopPreview();
          pending = true;
          controls();
          try {
            await useInstrument(i.id, trackId);
          } catch (error) {
            message(error.message, true);
          } finally {
            if (open()) {
              pending = false;
              controls();
            }
          }
        };
      }
      controls();
      playbackUI();
    }
    function controls() {
      if (!open() || !policy) return;
      const locked = pending || !!active;
      $('Refresh').disabled = pending;
      $('SavePolicy').disabled = locked || !$('Policy').matches(':valid');
      if ($('Use')) {
        const score = getScore();
        const track = score?.tracks.find((t) => t.id === $('Track').value);
        const full = !track && score?.tracks.length >= 64;
        const same = track?.instrument === selected;
        $('Use').disabled = pending || full || same;
        $('Use').innerHTML = same
          ? 'In use'
          : full
            ? 'Track limit'
            : track
              ? 'Use on track'
              : icon('plus') + 'Add track';
      }
      if ($('Install'))
        $('Install').disabled =
          locked ||
          !policy.can_manage ||
          !policy.enabled ||
          (row(selected).storage_bytes ?? row(selected).download_bytes) > policy.available_bytes;
      if ($('Remove')) {
        $('Remove').disabled = $('Confirm').disabled = locked || row(selected).protected;
      }
    }

    function stopPreview() {
      const node = playback?.node;
      playback = null;
      if (node) {
        node.onended = null;
        node.stop();
        node.disconnect();
      }
      cancelAnimationFrame(progressFrame);
      if (open()) playbackUI();
    }
    function playbackUI() {
      for (const button of all('[data-preview]')) {
        const playing = button.dataset.preview === playback?.id;
        if (button.getAttribute('aria-pressed') !== String(playing)) {
          button.innerHTML = icon(playing ? 'stop' : 'play');
          button.setAttribute('aria-pressed', String(playing));
        }
      }
      const speaker = $('Listen');
      if (!speaker || speaker.disabled) return;
      const playing = !!playback && playback.id === selected;
      speaker.setAttribute('aria-pressed', String(playing));
      speaker.querySelector('svg').outerHTML = icon(playing ? 'stop' : 'play');
      speaker.querySelector('span').textContent = playing ? (playback.node ? 'Stop' : 'Loading…') : 'Preview';
      const duration = clip?.id === selected ? clip.buffer.duration : 0;
      speaker.querySelector('small').textContent = duration
        ? duration.toFixed(1) + ' s'
        : row(selected)?.preview_bytes
          ? size(row(selected).preview_bytes)
          : '';
      const bar = speaker.querySelector('progress');
      if (playing && !playback.node) bar.removeAttribute('value');
      else if (!playing) bar.value = 0;
    }
    async function listen(i) {
      const again = playback?.id === i.id;
      stopPreview();
      if (again || !i.preview) return;
      endListening();
      stop();
      const audition = (playback = { id: i.id });
      const live = () => open() && audition === playback;
      playbackUI();
      try {
        const ctx = audio();
        await ctx.resume();
        if (!live()) return;
        if (clip?.id !== i.id) {
          const wav = await api('instrument_preview', { instrument: i.id });
          if (!live()) return;
          const buffer = await ctx.decodeAudioData(await wav.arrayBuffer());
          if (!live()) return;
          clip = { id: i.id, buffer };
        }
        const buffer = clip.buffer;
        const node = (audition.node = ctx.createBufferSource());
        node.buffer = buffer;
        node.connect(ctx.destination);
        node.onended = () => {
          if (live()) stopPreview();
        };
        const started = ctx.currentTime;
        node.start();
        playbackUI();
        function tick() {
          if (!live()) return;
          if ($('Listen'))
            $('Listen').querySelector('progress').value = (ctx.currentTime - started) / buffer.duration;
          progressFrame = requestAnimationFrame(tick);
        }
        tick();
      } catch (error) {
        if (live()) {
          stopPreview();
          message(error.message, true);
        }
      }
    }

    function showPolicy(p, prefill = false) {
      const previous = policy;
      policy = p;
      const manager = p.enabled && p.can_manage;
      $('Storage').hidden = !manager;
      if (!manager || prefill) togglePolicy(false);
      if (!manager) return;
      const remaining = Math.max(0, p.limit_mb * unit - p.used_bytes);
      $('Usage').textContent = storageSize(p.used_bytes) + ' / ' + limitSize(p.limit_mb);
      const bar = $('Storage').querySelector('progress');
      bar.max = p.limit_mb * unit;
      bar.value = p.used_bytes;
      for (const [id, bytes] of Object.entries({
        Used: p.used_bytes,
        BudgetRemaining: remaining,
        Free: p.available_bytes,
        Reserve: p.reserve_bytes,
      })) {
        $(id).textContent = storageSize(bytes);
        $(id).title = bytes.toLocaleString('en-US') + ' bytes';
      }
      $('CapacityNote').textContent =
        p.available_bytes < remaining
          ? 'Disk space limits new installs. Sound keeps the reserve free for project audio and backups.'
          : 'Available space follows the saved budget. Sound keeps the disk reserve free for project audio and backups.';
      const min = Math.max(1, Math.ceil(p.used_bytes / unit));
      $('Limit').min = min;
      $('Limit').max = p.max_limit_mb;
      $('GiB').min = min / 1024;
      $('GiB').max = p.max_limit_mb / 1024;
      // A transfer can refresh storage while the manager is changing the other setting.
      if (!$('Policy').hidden) {
        if ($('Limit').valueAsNumber === previous.limit_mb) setBudget(p.limit_mb);
        if ($('AllowMcp').checked === previous.allow_mcp) $('AllowMcp').checked = p.allow_mcp;
        budgetHint();
      }
    }
    function setBudget(mib) {
      $('Limit').value = mib;
      $('GiB').value = mib / 1024;
    }
    function budgetHint() {
      const valid = $('Limit').validity.valid && $('GiB').validity.valid;
      const range = limitSize(+$('Limit').min) + ' to ' + limitSize(+$('Limit').max);
      $('BudgetHint').textContent = valid
        ? range + ' · Saved in whole MiB.'
        : 'Choose ' + range + ' in whole MiB.';
      $('BudgetHint').toggleAttribute('data-error', !valid);
      controls();
    }
    function togglePolicy(expand) {
      $('Policy').hidden = !expand;
      $('Storage').setAttribute('aria-expanded', String(expand));
      if (expand) {
        setBudget(policy.limit_mb);
        $('AllowMcp').checked = policy.allow_mcp;
        budgetHint();
        $('GiB').focus();
      }
    }
    // Keep integer MiB authoritative. Editing the access checkbox never rounds a saved limit.
    $('GiB').oninput = (event) => {
      const value = event.target.valueAsNumber;
      $('Limit').value = Number.isFinite(value) ? Math.round(value * 1024) : '';
      budgetHint();
    };
    $('Limit').oninput = (event) => {
      const value = event.target.valueAsNumber;
      $('GiB').value = Number.isFinite(value) ? value / 1024 : '';
      budgetHint();
    };
    async function savePolicy(event) {
      event.preventDefault();
      if (!policy.can_manage || pending || active) return;
      pending = true;
      controls();
      try {
        const result = await api('instrument_policy', {
          expected_revision: policy.revision,
          limit_mb: $('Limit').valueAsNumber,
          allow_mcp: $('AllowMcp').checked,
        });
        if (!open()) return;
        showPolicy(result.policy, true);
        details();
        message('Server storage policy saved.');
        $('Storage').focus();
      } catch (error) {
        message(error.message, true);
      } finally {
        if (open()) {
          pending = false;
          controls();
        }
      }
    }
    function showTransfer() {
      clearTimeout(transferTimer);
      const i = row(active);
      $('Transfer').hidden = !i;
      if (!i) return;
      const bar = $('Transfer').querySelector('progress');
      bar.max = Math.max(i.download_bytes, 1);
      if (i.state === 'checking') bar.removeAttribute('value');
      else bar.value = i.received_bytes;
      $('Transfer').querySelector('b').textContent =
        (i.state === 'checking' ? 'Checking ' : 'Downloading ') + i.name;
      $('Transfer').querySelector('small').textContent =
        size(i.received_bytes) + ' / ' + size(i.download_bytes);
      transferTimer = setTimeout(() => transfer('status', i), 900);
    }
    async function transfer(action, instrument) {
      if (pending) {
        if (action === 'status') showTransfer();
        return;
      }
      if (action !== 'status') {
        if (active || !policy.can_manage || !policy.enabled || (action === 'remove' && instrument.protected))
          return;
        stopPreview();
        message((action === 'install' ? 'Starting download for ' : 'Removing ') + instrument.name + '…');
      }
      pending = true;
      controls();
      try {
        const info = await api('instrument_' + action, { instrument: instrument.id });
        if (!open()) return;
        const i = info.instrument;
        Object.assign(instrument, i);
        active = info.active;
        showPolicy(info.policy);
        showTransfer();
        if (busy(i)) {
          if (action !== 'status') {
            message('You can browse while the server installs this instrument.');
            listing();
          }
        } else {
          if (
            selected === i.id &&
            ((i.installed && filters.scope === 'download') || (!i.installed && filters.scope === 'installed'))
          )
            filters.scope = 'all';
          listing();
          if (i.state === 'failed') message(i.error || 'The download failed. Try installing again.', true);
          else {
            message(i.name + (i.installed ? ' is ready to use.' : ' was removed from this server.'));
            await updateCatalog();
          }
        }
      } catch (error) {
        if (!open()) return;
        message(error.message + ' Refresh to check the server.', true);
        if (action === 'status') {
          clearTimeout(transferTimer);
          $('Transfer').hidden = true;
        }
      } finally {
        if (open()) {
          pending = false;
          controls();
        }
      }
    }
    async function refresh() {
      if (pending) return;
      clearTimeout(transferTimer);
      pending = true;
      $('Refresh').disabled = true;
      controls();
      message('Loading instruments…');
      try {
        const result = await api('instrument_search', {});
        if (!open()) return;
        active = result.active;
        rows = result.instruments.map((i) => ({
          ...i,
          index: words(
            [
              i.id,
              i.name,
              i.description,
              i.category,
              i.pack,
              collection(i),
              i.engine,
              i.license,
              i.attribution,
              ...i.tags,
            ].join(' '),
          ),
        }));
        filters.scope ??= rows.some((i) => i.managed && !i.installed && i.state !== 'unavailable')
          ? 'download'
          : 'installed';
        const rank = (i) => (i.state === 'unavailable' ? 2 : i.managed ? 0 : 1);
        rows.sort((a, b) => rank(a) - rank(b) || a.name.localeCompare(b.name));
        options(
          'Family',
          'All families',
          rows.map((i) => i.category),
          filters.family,
        );
        options('Pack', 'All collections', rows.map(collection), filters.pack);
        showPolicy(result.policy, true);
        showTransfer();
        const target = row(preferred);
        if (target) {
          filters.query = $('Search').value = target.name;
          preferred = null;
        }
        listing();
        if (target) select(target.id);
        message(
          !policy.enabled
            ? 'Server downloads are disabled. Installed instruments are still available.'
            : 'Preview any available sound. ' +
                (policy.can_manage
                  ? 'Install once for everyone on this server.'
                  : 'Ask a server manager to install new instruments.'),
        );
      } catch (error) {
        message(error.message + ' Refresh to try again.', true);
      } finally {
        if (open()) {
          pending = false;
          $('Refresh').disabled = false;
          controls();
        }
      }
    }
    function filter() {
      filters.query = $('Search').value;
      filters.family = $('Family').value;
      filters.pack = $('Pack').value;
      $('List').scrollTop = 0;
      listing();
    }
    function clearFilters() {
      filters.scope = 'all';
      $('Family').value = $('Pack').value = $('Search').value = '';
      filter();
    }
    function revealSelected() {
      for (const el of all('[data-instrument]')) {
        if (el.dataset.instrument === selected) {
          el.focus({ preventScroll: true });
          el.scrollIntoView({ block: 'nearest' });
          break;
        }
      }
    }
    $('Search').value = filters.query || '';
    $('Search').oninput = filter;
    $('Family').onchange = $('Pack').onchange = filter;
    for (const el of all('[data-scope]')) {
      el.onclick = () => {
        filters.scope = el.dataset.scope;
        filter();
      };
    }
    $('List').onclick = (e) => {
      const target = e.target.closest('button');
      if (target?.dataset.preview) {
        const i = row(target.dataset.preview);
        select(i.id, false);
        listen(i);
      } else if (target?.dataset.instrument) select(target.dataset.instrument);
    };
    $('List').onkeydown = (e) => {
      const button = e.target.closest('button[data-instrument]');
      if (!button || e.ctrlKey || e.metaKey || e.altKey) return;
      if (e.key === ' ') {
        e.preventDefault();
        if (!e.repeat) {
          select(button.dataset.instrument, false);
          listen(row(button.dataset.instrument));
        }
        return;
      }
      if (!['ArrowDown', 'ArrowUp'].includes(e.key)) return;
      e.preventDefault();
      const next =
        e.key === 'ArrowDown'
          ? button.parentElement.nextElementSibling
          : button.parentElement.previousElementSibling;
      if (!next) return;
      const item = next.querySelector('[data-instrument]');
      select(item.dataset.instrument, false);
      item.focus();
    };
    $('Results').onclick = () => {
      panel.removeAttribute('data-open');
      revealSelected();
    };
    $('Back').onclick = () => {
      close();
      back();
    };
    $('Locate').onclick = () => {
      clearFilters();
      select(active);
      if (!mobile.matches) revealSelected();
    };
    $('Storage').onclick = () => togglePolicy($('Policy').hidden);
    $('Policy').onsubmit = savePolicy;
    $('Refresh').onclick = refresh;
    window.addEventListener('pagehide', stopPreview);
    return refresh();
  }
  function search() {
    const field = current?.host.querySelector('#marketSearch');
    if (!field) return;
    current.host.querySelector('#market').removeAttribute('data-open');
    field.focus();
  }
  return { show, close, reset, search };
}
