// Move existing controls when undocking. Every view shares the editor, clock and API client.
const names = { editorPanel: 'Editor', inspector: 'Inspector', keysPanel: 'Keyboard' };
export function panelManager(host) {
  const shadow = host.attachShadow({ mode: 'open' }),
    detached = new Map(),
    events = [];
  const scopes = () => [shadow, ...Array.from(detached.values(), (r) => r.root)];
  const root = {
    host,
    append: (...nodes) => shadow.append(...nodes),
    set innerHTML(html) {
      shadow.innerHTML = html;
    },
    get activeElement() {
      return scopes().find((s) => s.host.ownerDocument.hasFocus())?.activeElement || shadow.activeElement;
    },
    getElementById: (id) =>
      scopes()
        .map((s) => s.getElementById(id))
        .find(Boolean),
    querySelector: (q) =>
      scopes()
        .map((s) => s.querySelector(q))
        .find(Boolean),
    querySelectorAll: (q) => scopes().flatMap((s) => Array.from(s.querySelectorAll(q))),
    addEventListener(...args) {
      events.push(args);
      for (const s of scopes()) s.addEventListener(...args);
    },
  };
  const $ = root.getElementById;
  const style = `
    .channel meter{width:100%;height:12px;accent-color:var(--accent)}
    .channel.bus{background:var(--panel)}
    #tools{flex-wrap:wrap}#transport{gap:9px}
    #arrangement{max-height:var(--arr-h,310px)}
    #roll{height:var(--roll-h,clamp(205px,calc(100dvh - 655px),455px))}
    .separator{height:7px;background:var(--panel);cursor:row-resize;touch-action:none;display:flex;align-items:center;justify-content:center}
    .separator:after{content:'';display:block;background:var(--edge);width:40px;height:2px;border-radius:1px}
    .separator:hover:after,.separator:focus-visible:after{background:var(--peach)}
    #board{position:relative;grid-template-columns:minmax(0,1fr) var(--inspector-w,248px)}
    #board[data-wide]{display:block}
    #board>div:first-child{min-width:0}
    #inspector{max-height:calc(100dvh - 185px);overflow:auto}
    #sideGrip{position:absolute;right:calc(var(--inspector-w,248px) - 3px);inset-block:0;width:7px;touch-action:none;cursor:col-resize;z-index:3}
    #sideGrip:hover,#sideGrip:focus-visible{background:var(--peach);opacity:.55}
    #board[data-wide] #sideGrip{display:none}
    #panel{min-width:0}#tabs{overflow-x:auto}
    #tools #tabs button{flex-shrink:0}
    :host(:fullscreen),:host(.focus){background:var(--bg);overflow:auto}
    :host(.focus){position:fixed;inset:0;z-index:9999}
    .docknote{padding:8px 12px;border-block:1px solid var(--line);font-size:12px}
    @media(max-width:810px){#board{display:flex}#inspector{max-height:none}#sideGrip{display:none}#transport{flex-wrap:wrap}#transport .strip:first-child{flex-wrap:wrap}}
    @media(max-width:520px){#tools .strip{overflow-x:auto}#transport{gap:6px}#roll{height:var(--roll-h,240px)}}
  `;

  function grip(label, id, variable, vertical, min, max) {
    const node = document.createElement('div');
    node.id = id;
    node.tabIndex = 0;
    node.setAttribute('aria-label', label);
    node.setAttribute('role', 'separator');
    node.setAttribute('aria-orientation', vertical ? 'vertical' : 'horizontal');
    node.className = vertical ? '' : 'separator';
    const measure = () =>
      vertical
        ? $('inspector').offsetWidth
        : $(id === 'arrGrip' ? 'arrangement' : 'roll')?.offsetHeight || 245;
    const resize = (v) => {
      const value = Math.max(min, Math.min(max, v));
      host.style.setProperty(variable, value + 'px');
      if (id === 'arrGrip') $('arrangement').style.height = value + 'px';
      node.setAttribute('aria-valuenow', value);
    };
    node.onpointerdown = (e) => {
      const at = vertical ? e.clientX : e.clientY,
        size = measure();
      node.setPointerCapture(e.pointerId);
      node.onpointermove = (ev) => resize(size + (vertical ? at - ev.clientX : ev.clientY - at));
      node.onlostpointercapture = () => (node.onpointermove = null);
    };
    node.onkeydown = (e) => {
      if (!['ArrowRight', 'ArrowDown', 'ArrowLeft', 'ArrowUp'].includes(e.key)) return;
      e.preventDefault();
      resize(measure() + (/Right|Down/.test(e.key) ? 16 : -16) * (vertical ? -1 : 1));
    };
    node.ondblclick = () => {
      host.style.removeProperty(variable);
      if (id === 'arrGrip') $('arrangement').style.height = '';
    };
    return node;
  }
  function start() {
    const css = document.createElement('style');
    css.textContent = style;
    shadow.append(css);
    $('arrangement').after(grip('Track height', 'arrGrip', '--arr-h', false, 96, 900));
    $('panel').after(grip('Piano roll height', 'rollGrip', '--roll-h', false, 140, 1100));
    $('board').append(grip('Inspector width', 'sideGrip', '--inspector-w', true, 182, 520));
  }
  function refresh() {
    $('rollGrip').hidden = !$('roll') || detached.has('editorPanel');
    $('board').toggleAttribute('data-wide', detached.has('inspector'));
    for (const d of detached.values()) {
      d.root.host.style.setProperty(
        '--accent',
        $('session').style.getPropertyValue('--accent') || 'var(--good)',
      );
    }
  }
  function dock(id, close = true) {
    const d = detached.get(id);
    if (!d) return;
    detached.delete(id);
    d.marker.replaceWith(d.panel);
    if (close && !d.win.closed) d.win.close();
    refresh();
  }
  function dockAll() {
    for (const id of detached.keys()) dock(id);
    host.classList.remove('focus');
    if (document.fullscreenElement === host) document.exitFullscreen().catch(() => {});
  }
  window.addEventListener('pagehide', dockAll);
  window.addEventListener('keydown', (e) => {
    if (e.key === 'Escape') host.classList.remove('focus');
  });

  function pop(id) {
    const win = window.open(
      '',
      '_blank',
      `popup,width=${id === 'inspector' ? 380 : 980},height=${id === 'keysPanel' ? 220 : 740}`,
    );
    if (!win) {
      $('layoutHint').textContent = 'Allow pop-up windows to detach panels.';
      return;
    }
    const doc = win.document;
    doc.title = names[id] + ' · Model Arcade Composer';
    const mount = doc.createElement('div');
    doc.body.append(mount);
    const styles = getComputedStyle(host);
    for (let key of [
      'ink',
      'bg',
      'panel',
      'surface',
      'control',
      'line',
      'muted',
      'hot',
      'edge',
      'good',
      'peach',
    ]) {
      mount.style.setProperty('--' + key, styles.getPropertyValue('--' + key));
    }
    doc.body.style.cssText = 'margin:0;background:' + styles.getPropertyValue('--bg');
    const other = mount.attachShadow({ mode: 'open' });
    for (const s of shadow.querySelectorAll('style')) other.append(s.cloneNode(true));
    const extra = doc.createElement('style');
    extra.textContent =
      '#roll{height:calc(100dvh - 150px)}#inspector{display:grid;grid-template-columns:1fr;max-height:none}.keys{min-height:calc(100dvh - 52px)}#keyboard{height:100px}';
    const back = doc.createElement('button');
    back.textContent = 'Dock ' + names[id];
    back.onclick = () => dock(id);
    const marker = document.createElement('button');
    marker.className = 'docknote';
    marker.onclick = () => dock(id);
    marker.textContent = '↙ Dock ' + names[id];
    const panel = $(id);
    panel.replaceWith(marker);
    other.append(extra, back, panel);
    for (const args of events) other.addEventListener(...args);
    detached.set(id, { root: other, marker, panel, win });
    win.addEventListener('pagehide', () => dock(id, false), { once: true });
    for (const type of ['keydown', 'keyup'])
      win.addEventListener(type, (e) => {
        if (other.activeElement?.matches('input,textarea,select')) return;
        const forwarded = new KeyboardEvent(type, {
          key: e.key,
          code: e.code,
          ctrlKey: e.ctrlKey,
          metaKey: e.metaKey,
          repeat: e.repeat,
          altKey: e.altKey,
          shiftKey: e.shiftKey,
          cancelable: true,
        });
        if (!window.dispatchEvent(forwarded)) e.preventDefault();
      });
    $('dialog').close();
    refresh();
  }
  function menu(dialog) {
    dialog(
      'Workspace',
      `<button id="full">${document.fullscreenElement || host.classList.contains('focus') ? 'Exit full screen' : 'Full screen'}</button>
    <div class="flex">${Object.entries(names)
      .map(
        ([k, name]) => `<button data-detach="${k}">${detached.has(k) ? 'Dock' : 'Detach'} ${name}</button>`,
      )
      .join('')}</div>
    <small id="layoutHint">Drag the separators to resize. Double-click one to reset it.</small>
    <h3>Shortcuts</h3>
    <div class="pair">Play or pause <b>Space</b></div><div class="pair">Record · Stop · Rewind <b>R · X · Home</b></div>
    <div class="pair">Loop · Click · Instruments <b>Z · C · B</b></div>
    <div class="pair">Editor tabs <b>1 – 5</b></div>
    <div class="pair">Write · Score <b>6 · 7</b></div>
    <div class="pair">White keys <b>A S D F G H J K</b></div><div class="pair">Sharps <b>W E T Y U</b></div>
    <div class="pair">Undo · Delete note <b>Ctrl/⌘ Z · Del</b></div>
    <div class="pair">Workspace · Quick actions <b>V · Ctrl/⌘ K</b></div>`,
    );
    if (!$('full')) return;
    $('full').onclick = async () => {
      $('dialog').close();
      if (document.fullscreenElement) await document.exitFullscreen();
      else if (host.classList.contains('focus')) host.classList.remove('focus');
      else
        try {
          await host.requestFullscreen();
        } catch {
          host.classList.add('focus');
        }
    };
    for (const b of root.querySelectorAll('[data-detach]'))
      b.onclick = () => {
        const id = b.dataset.detach;
        if (detached.has(id)) {
          dock(id);
          $('dialog').close();
        } else pop(id);
      };
  }
  return {
    root,
    menu,
    refresh,
    start,
    dockAll,
    // Keep frame-by-frame changes off the thousands of nodes in a full piano roll.
    position: (pct) => {
      for (const head of root.querySelectorAll('.playhead:not(#clipHead)')) head.style.left = pct;
    },
  };
}
