// Model Arcade Composer. UI state is local. Every score edit is a revision on Sound.
import { soundLibrary, liveSession, attack, controlScale, keyVoice } from './composer-live.mjs';
import { scoreClock } from './composer-clock.mjs';
import { createAudition } from './composer-audition.mjs';
import { createWriting } from './composer-writing.mjs';
import { barLines, noteOverview, createTimeline } from './composer-timeline.mjs';
import { panelManager } from './composer-panels.mjs';
import { instrumentMarket } from './composer-market.mjs';
import { instrumentBrowser } from './composer-library.mjs';
import { audioEditor } from './composer-editor.mjs';
import { masteringPanel } from './composer-master.mjs';
import { libraryHub, trackId, uploadAudio } from './composer-library-hub.mjs';
const lightTitle = 'The Light We Leave On';
const chamberTitle = lightTitle + ' · Chamber';
const performances = {
  light: [lightTitle, '5 min orchestra'],
  light_chamber: [chamberTitle, '20 parts'],
  light_rephrased: [lightTitle + ' · Rephrased', '20 parts'],
  light_at_the_door: [lightTitle + ' · At the Door', '22 parts'],
};
const rooms = {
  composer: 'Composer',
  'audio-editor': 'Audio Editor',
  'mix-master': 'Mix & Master',
  'sound-library': 'Library',
};
const names = ['C', 'C♯', 'D', 'D♯', 'E', 'F', 'F♯', 'G', 'G♯', 'A', 'A♯', 'B'];
const noteName = (pitch) => names[pitch % 12] + (Math.floor(pitch / 12) - 1);
const colors = ['#72dec6', '#ffa477', '#baa3ff', '#f5ce75', '#8bc8ff', '#ed91bf'];
const esc = (s) =>
  String(s)
    .replaceAll('&', '&amp;')
    .replaceAll('<', '&lt;')
    .replaceAll('>', '&gt;')
    .replaceAll('"', '&quot;');
const cap = (x, lo, hi) => Math.max(lo, Math.min(hi, x));
const options = (items, selected) =>
  items
    .map(([k, v]) => `<option value="${esc(k)}" ${k === selected ? 'selected' : ''}>${esc(v)}</option>`)
    .join('');
const paths = {
  click: 'M4 20L9 4h6l5 16zM12 16l6-12M7 16h10',
  play: 'M7 4l13 8-13 8z',
  pause: 'M7 5h3v14H7zM14 5h3v14h-3z',
  stop: 'M5 5h14v14H5z',
  record: 'M12 4a8 8 0 1 0 .01 0z',
  undo: 'M4 11h10a6 6 0 0 1 0 12M10 5l-6 6 6 6',
  loop: 'M5 7h14l-3-3m3 3-3 3M19 17H5l3 3m-3-3 3-3',
  home: 'M5 5v14M19 5L8 12l11 7z',
  download: 'M12 3v12m-5-5 5 5 5-5M4 16v4h16v-4',
  history: 'M3 12a9 9 0 1 0 3-7L3 8m0-5v5h5M12 7v5l3 2',
  plus: 'M5 12h14M12 5v14',
  reload: 'M20 10a8 8 0 1 0-1 7M20 4v6h-6',
  close: 'M5 5l14 14M5 19 19 5',
  midi: 'M3 4h18v16H3zM9 4v16m6-16v16M8 4v9h2V4m4 0v9h2V4',
  piano: 'M4 4h16v16H4zM8 4v16m8-16v16M7 4v9h2V4m6 0v9h2V4',
  cello: 'M15 8l5-6m-1 0 3 3M7 20l-3 2m4-12c-5 0-6 7-2 9 3 3 9 1 9-4-1-4 5-4 2-8-4-4-6 3-9 3zm0 6L19 4',
  strings: 'M5 16V6l14-3v12M5 9l14-3M5 16c-4-2-6 4-2 4 2 0 2-2 2-4m14-1c-4-2-6 4-2 4 2 0 2-2 2-4',
  drums: 'M3 11c0-4 18-4 18 0s-18 4-18 0zm0 0v7c0 4 18 4 18 0v-7M5 2l6 8M19 2l-6 8M7 14l3 6 4-6 3 6',
  audio: 'M3 10v4m4-8v12m5-15v18m5-15v12m4-8v4',
  view: 'M3 4h18v16H3zM3 9h18m-6 0v11',
  inspect: 'M5 5h14M5 12h14M5 19h14M9 3v4m6 3v4m-6 3v4',
  library: 'M4 4v16M9 4v16M14 5l6 14',
};
const icon = (name) =>
  `<svg width="17" height="17" viewBox="0 0 24 24" fill="${['play', 'stop', 'record', 'pause'].includes(name) ? 'currentColor' : 'none'}" stroke="currentColor" stroke-width="1.7" stroke-linejoin="round" stroke-linecap="round" aria-hidden="true"><path d="${paths[name] || paths.strings}"/></svg>`;
const button = (id, symbol, text = '', title = text) =>
  `<button id="${id}" title="${title}" aria-label="${title}">${symbol ? icon(symbol) : ''}${text}</button>`;
const style = `
:host{display:block;color:var(--ink);font:13px/1.4 "Segoe UI",system-ui,sans-serif;--accent:var(--good);--rail:216px;--bed:#111720;--row:17px;--well:color-mix(in srgb,var(--bg) 72%,var(--panel))}
*{box-sizing:border-box;scrollbar-width:thin;scrollbar-color:var(--edge) transparent}
[hidden]{display:none!important}
button,input,select{font:inherit;color:inherit;background:var(--surface);border:1px solid var(--line);border-radius:6px;min-height:32px;padding:5px 9px;min-width:0;max-width:100%}
button,select{cursor:pointer}button{font-weight:530;display:inline-flex;align-items:center;justify-content:center;gap:6px;white-space:nowrap}
select{padding-right:4px;text-overflow:ellipsis}
@media(prefers-reduced-motion:no-preference){button{transition:background-color .12s,border-color .12s,color .12s}}
button:hover:enabled,select:hover{background:var(--hot);border-color:var(--edge)}
button:disabled{opacity:.45;cursor:default}button[aria-pressed=true],button.primary,#export,#play{background:var(--peach);border-color:transparent;color:var(--bg);font-weight:680}
:focus-visible{outline:2px solid var(--focus);outline-offset:2px}svg{flex-shrink:0}
p,h1,h2,h3{margin:0}h1{font-size:1.38rem;letter-spacing:-.04em}h2{font-size:16px}h3,.label{font-size:10.5px;color:var(--muted);letter-spacing:.12em;font-weight:700;text-transform:uppercase}
small,.subtle{color:var(--muted);font-size:12px}label{min-width:0;display:flex;flex-direction:column;gap:5px;color:var(--muted);font-size:12px}
label input,label select{color:var(--ink);font-size:13px}input[type=number]{font-variant-numeric:tabular-nums;padding-right:2px}
input[type=range]{padding:0;accent-color:var(--accent);cursor:pointer;min-height:18px;width:100%;margin:0}
meter{appearance:none;border:0;background:none}
meter::-webkit-meter-bar{height:6px;border:none;background:var(--line);border-radius:3px}
meter::-webkit-meter-optimum-value{background:var(--accent)}
meter::-webkit-meter-suboptimum-value{background:var(--peach)}
meter::-webkit-meter-even-less-good-value{background:#ef646d}
.flex,.bar,.pair,.strip{display:flex;align-items:center;gap:8px;min-width:0;flex-wrap:wrap}
.bar{padding:11px 18px;border-bottom:1px solid var(--line);background:var(--panel);gap:12px}
.pair{justify-content:space-between}.grow{flex:1}.stack{display:grid;min-width:0;gap:12px;grid-template-columns:minmax(0,1fr)}.strip{gap:4px;flex-wrap:nowrap}
#projectBar{justify-content:space-between;gap:8px}
#projectBar .strip{gap:6px}
#projectInfo{flex:1}
#projectTools button:not(#export){background:transparent;border-color:transparent;color:var(--muted)}
#projectTools button:not(#export):hover:enabled{background:var(--hot);color:var(--ink)}
#projectTools #reload{margin-right:4px}
#roomName{font-size:18px;letter-spacing:-.035em;font-weight:650;border-right:1px solid var(--edge);padding-right:16px;margin-right:4px;white-space:nowrap}
#projects{font-weight:600;font-size:15px;field-sizing:content;max-width:min(35vw,390px);letter-spacing:-.015em;background:var(--well);border-color:var(--line)}
#projects:empty{display:none}
#revision{color:var(--good);font:12px ui-monospace,monospace;text-align:center}
#revision:not(:empty){border-radius:4px;background:color-mix(in srgb,var(--good) 9%,transparent);padding:3px 6px}
#projectInfo button,#projectTools button{flex:none}
#projectInfo #new{margin-left:4px}
#message{color:var(--muted);font-size:12px}#message.warn{color:var(--peach)}
#transport{background:var(--well);padding-block:9px;gap:10px}
#transport button{height:34px;min-width:34px}
#transport #movement button{border-color:transparent;padding-inline:8px}
#movement button:not([aria-pressed=true],#play,#recordMode){background:transparent}
#movement button:not([aria-pressed=true],#play,#recordMode):hover:enabled{background:var(--hot)}
#movement #home,#movement #stop{color:var(--muted)}
#transport #play{width:40px}
#movement #record[aria-pressed=false]{background:#ff798116}
#readout{display:grid;gap:2px;text-align:center;min-width:96px}
#timestamp{font:11px ui-monospace,monospace;font-variant-numeric:tabular-nums;white-space:nowrap}
#tempoNow{font:600 15px ui-monospace,monospace}
#timing{padding-inline:10px;border-left:1px solid var(--line);font-weight:600;font-variant-numeric:tabular-nums}
#transport #setup{background:transparent;border-color:transparent;padding:0 4px;gap:12px}
#transport #setup:hover{background:var(--surface)}
#timing b{font-weight:550}
#timing small{font-size:10px;font-weight:500;letter-spacing:.04em}
#outputLevel{display:flex;gap:6px;align-items:center;margin-inline:auto 5px;min-width:0}
#peak{font-size:11px}
#vu{width:clamp(54px,7vw,125px);height:14px;--accent:var(--good)}
#renderTools{gap:6px;margin-left:auto}
#transport #audition{color:var(--good);border-color:color-mix(in srgb,var(--good) 40%,var(--line));background:color-mix(in srgb,var(--good) 8%,var(--well));font-weight:600}
#transport #audition:hover:enabled{background:var(--good);color:var(--bg)}
#record{color:#fa797b}#record[aria-pressed=true]{color:white;background:#ba3942}
#counter{font:600 17px ui-monospace,monospace;color:var(--good);letter-spacing:.04em}
#board{display:grid;grid-template-columns:minmax(0,1fr) 256px}
#board>div{min-width:0}
#arrangement{max-height:310px;overflow:auto;scroll-padding-left:var(--rail)}
#arrangement .line{min-width:calc(var(--rail) + var(--min-length))}
#arrangement .track,#ruler>div:first-child{position:sticky;left:0;z-index:3}
#ruler>div:first-child{background:var(--surface)}
.line{display:grid;grid-template-columns:var(--rail) minmax(0,1fr);border-bottom:1px solid var(--line)}
.line.selected{background:color-mix(in srgb,var(--accent) 6%,transparent)}
.line.selected .track{box-shadow:inset 3px 0 var(--accent);background:color-mix(in srgb,var(--accent) 10%,var(--panel))}
.line:hover .track{background:color-mix(in srgb,var(--accent) 7%,var(--panel))}
.line[data-id]:not(.selected):hover .lane{background:color-mix(in srgb,var(--accent) 4%,transparent)}
#ruler{position:sticky;top:0;z-index:4;background:var(--surface)}
#ruler>div:first-child{padding:5px 12px}
#ruler .sections{display:grid;grid-template-columns:1fr auto;gap:3px;padding-block:3px}
#ruler .sections select{grid-column:1 / -1;min-height:23px;height:23px;width:100%;padding:0 4px;font-size:11px;background:var(--well);color:var(--ink)}
#ruler .sections h3{letter-spacing:.04em}
#ruler .sections button{padding-inline:4px}
#ruler button{padding:2px 7px;min-height:22px;font-size:12px}
.timeline,.lane{position:relative;cursor:pointer;border-left:1px solid var(--line);overflow:hidden}
.timeline span{position:absolute;top:7px;padding-left:7px;font:11px ui-monospace,monospace;color:var(--muted)}
.timeline:has([data-section]){min-height:47px}
#ruler [data-section]{position:absolute;bottom:2px;height:21px;min-height:21px;justify-content:flex-start;padding:2px 6px;border-radius:0 3px 3px 0;border:none;border-left:2px solid var(--section);background:color-mix(in srgb,var(--section) 10%,var(--surface));color:var(--section);font-size:11px;display:block;overflow:hidden;text-align:left;text-overflow:ellipsis;white-space:nowrap}
#ruler [data-section]{color:light-dark(color-mix(in srgb,var(--section) 42%,black),var(--section))}
#ruler [data-section]:is(:hover,:focus-visible){background:var(--section);color:#111720}
.timeline [data-change]{color:var(--ink);pointer-events:none}
.track{height:54px;display:flex;align-items:center;padding:6px 10px;gap:5px;background:var(--panel)}
.track button{padding:0;background:none;border:0}.track button:first-child{flex:1;justify-content:start;gap:9px;text-align:left}
.track svg{color:light-dark(color-mix(in srgb,var(--accent) 48%,black),var(--accent));width:21px;height:21px}.track span,.crop,.track small{overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.track small{display:block;font-size:11px;font-weight:400}
.track button.toggle{font-size:11px;color:var(--muted);font-weight:650;min-height:23px;width:23px;border:1px solid var(--line);background:var(--control);border-radius:4px}
.track button[aria-pressed=true],.channel button[aria-pressed=true]{color:#161c23;background:var(--accent)}
.track button[aria-pressed=true][data-toggle=mute],.channel button[aria-pressed=true][data-mix=mute]{background:#faa48d}
.muted .lane{opacity:.4}
.playhead{position:absolute;inset-block:0;left:0;will-change:transform;width:1.5px;background:var(--peach);z-index:2;pointer-events:none}
.timeline .playhead:before{content:"";display:block;margin-left:-4px;width:10px;height:10px;background:var(--peach);clip-path:polygon(0 0,100% 0,100% 50%,50% 100%,0 50%)}
#tools{flex-wrap:wrap;padding:6px 12px;gap:7px;border-block:1px solid var(--line)}
#tools button,#tools select{font-size:12px;min-height:29px}
#tabs button{background:none;border:0;color:var(--muted)}
#tabs button[aria-pressed=true]{color:var(--ink);background:color-mix(in srgb,var(--accent) 11%,var(--well));box-shadow:inset 0 -2px var(--accent);border-radius:5px 5px 0 0}
#rollTools{gap:5px}
#perform{color:light-dark(color-mix(in srgb,var(--accent) 42%,black),var(--accent))}
#zoomIn,#zoomOut{min-width:29px}
#roll{overflow:auto;height:clamp(205px,calc(100dvh - 655px),455px);position:relative;background:var(--bed);color:#d8e1ed;overscroll-behavior:contain}
.sheet{display:grid;grid-template-columns:48px 1fr}
#rollBars,#rollCorner{position:sticky;top:0;z-index:3;height:21px;background:#1d2430;color:#bac9db;font:11px/20px ui-monospace,monospace;border-bottom:1px solid #425065}
#rollBars{cursor:pointer;overflow:hidden}
#rollBars span{position:absolute;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;border-left:1px solid var(--edge);padding-left:4px;pointer-events:none}
#rollCorner{z-index:4;left:0;text-align:center}
.pitch,.row{height:var(--row);font:10px/16px ui-monospace,monospace;border-bottom:1px solid #27303e}
.pitch{background:#252e3a;text-align:right;padding-right:7px;cursor:pointer}
.black{background:#0a0d1538}.pitch.black{background:#19202a}
.pitch[data-root]{color:var(--accent);font-weight:650}
.row[data-root],.pitch[data-root]{border-bottom:1px solid #48546b}
.pitch:hover,.row:hover{background:color-mix(in srgb,var(--accent) 17%,#162131)}
#pitchNames{position:sticky;left:0;z-index:2}
.grid{position:relative;cursor:crosshair;touch-action:pan-x pan-y;--line:#57657c87}
.grid:not(:has(.division)):before,.division{position:absolute;inset-block:0;pointer-events:none;background:linear-gradient(to right,#52607442 1px,transparent 1px) 0 0/var(--sub) 100%}
.grid:not(:has(.division)):before{content:"";inset-inline:0}
.note{position:absolute;padding:0;min-height:0;height:calc(var(--row) - 2px);border-radius:3px;border:0;cursor:grab;font-size:10px;color:#0f1a21;background:var(--accent);overflow:hidden;justify-content:flex-start;touch-action:none;container-type:inline-size;transition:none}
.note span{padding-left:3px;pointer-events:none}
@container(max-width:26px){.note span{display:none}}
.note:hover:enabled,.note.active{background:white;outline:1px solid var(--accent);box-shadow:0 0 6px #ffffff44;opacity:1!important}
.note b{position:absolute;right:0;top:0;bottom:0;width:7px;cursor:ew-resize;border-right:3px solid #0003}
.note[data-gesture]{box-shadow:inset 3px 0 #fff4b5;background:#ffb37d}
dialog:has(#phraseRange){width:min(560px,94vw);max-height:92dvh}
#dialogBody form:has(#phraseRange){gap:10px}
#phraseChoices{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(150px,100%),1fr));gap:8px}
#phraseChoices select{width:100%;min-width:0}
#phraseDynamics{display:grid;gap:9px}
#peakLevel{display:grid;gap:10px;grid-template-columns:1fr 1.35fr;align-items:end}
#peakLevel input{width:100%}
#rampLabel,#phraseDynamics label.flex{flex-direction:row;align-items:center;gap:8px;color:var(--ink)}
#swell,#ramp{width:16px;min-height:16px;height:16px;accent-color:var(--peach)}
#gestureReadout{display:grid;gap:4px;padding:10px 12px;border-radius:6px;background:var(--well);font-variant-numeric:tabular-nums;overflow-wrap:anywhere}
#gestureSummary{color:var(--good)}
#phraseRange{row-gap:8px}
#phraseRange input{width:100%}
#gestureHint,#trackOverrides{line-height:1.5}
@media(max-width:520px){#dialogBody form:has(#phraseRange){gap:9px}#gestureReadout{padding:8px}#phraseRange label{justify-content:space-between}}
#velocityLane{display:grid;grid-template-columns:48px 1fr;background:#151b24;border-top:1px solid #344153}
#velocityLane small{font:10px ui-monospace,monospace;align-self:center;text-align:center;color:#b1c2d3}
#velocity{height:38px;position:relative;cursor:ns-resize;overflow:hidden;background:linear-gradient(transparent 49%,#354155 50%,transparent 51%)}
#velocityNotes{position:absolute;inset:0}
#velocity i{position:absolute;bottom:0;width:4px;min-width:2px;background:var(--accent);border-radius:2px;cursor:ns-resize}
#keyboard{display:flex;position:relative;flex:1;min-width:245px;height:68px;gap:1px;touch-action:none;user-select:none}
#keyboard button{background:#ebeeef;border:none;color:#414858;display:flex;align-items:flex-end;font-size:10px;flex:1;border-radius:0 0 4px 4px;padding:0 0 3px;box-shadow:inset 0 -3px #0003}
#keyboard .sharp{position:absolute;top:0;z-index:1;height:60%;background:#242934;border:1px solid #0a101a;transform:translateX(-50%);color:#ddd}
#keyboard button.down,#keyboard button:active{background:var(--accent)}
#keyboard .keycap{font:600 10px/1 ui-monospace,monospace;position:absolute;bottom:16px;color:#4a5669;pointer-events:none}
#keyboard .sharp .keycap{color:#c3ccdc;bottom:6px}
#keyboard button.down .keycap{color:#111720}
@media(max-width:640px){#keyboard .keycap{display:none}}
.keys{padding:10px 14px;display:flex;align-items:center;gap:14px;border-top:1px solid var(--line);background:var(--panel)}
#wheels{display:grid;gap:1px;min-width:128px}
#wheels label{display:grid;grid-template-columns:34px minmax(68px,1fr);align-items:center;gap:6px;font-size:11px}
#wheels input{height:18px;accent-color:var(--peach)}
#wheels .strike{grid-template-columns:34px minmax(68px,1fr) 22px}
#strikeValue{text-align:right;font-variant-numeric:tabular-nums;color:var(--peach)}
.keys .stack{gap:4px}.keys button{padding:3px 8px;min-height:26px}
#inspector{border-left:1px solid var(--line);background:var(--panel);padding:15px 16px;min-height:100%;display:flex;flex-direction:column;gap:15px}
.block{border-top:1px solid var(--line);padding-top:12px;display:grid;gap:9px}
.two{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:8px}
#inspector h2{color:light-dark(color-mix(in srgb,var(--accent) 45%,black),var(--accent));overflow-wrap:anywhere}.danger{color:light-dark(#ad2f42,#fc8689)}output{font-size:12px;font-variant-numeric:tabular-nums;color:var(--ink)}
#inspector .stack{gap:9px}
#inspector .pair>button{min-height:26px;padding:2px 8px;font-size:12px}
#inspector .block{gap:8px}
#inspector .block>label,#inspector .block>label .pair,.channel>label{gap:2px}
#inspector #trackOverrides{border-left:2px solid var(--accent);padding-left:8px;font-size:11px}
#inspector .trackSelection{display:flex;gap:8px;align-items:center;min-width:0;font-size:15px;white-space:normal}
#inspector select{width:100%}
#inspector #removeTrack{background:transparent;align-self:start}
#inspector #editNote button{background:var(--accent);color:#111720}
#inspector>:last-child{align-content:start}
#inspector #removeTrack:hover{background:#fc868915}
#panel{min-height:250px}.page{padding:16px}.mixers{display:flex;overflow:auto;align-items:start}
.channel{min-width:158px;max-width:158px;display:grid;gap:11px;padding:14px;border-right:1px solid var(--line);border-top:2px solid var(--accent)}
.channel.selected{background:color-mix(in srgb,var(--accent) 6%,var(--bg))}
.channel.selected [data-focus]{color:var(--ink);border-color:var(--accent)}
.channel .strip button{flex:1;min-height:27px;padding:2px 4px}
.channel .strip button[aria-pressed=false]{color:var(--muted)}
.channel:last-child{background:var(--panel)}
.channel small{line-height:1.5}
.channel h2{font-weight:620}
#mixJump{min-width:0;max-width:230px}
#modeActions label{align-items:center;flex-direction:row}
.channel h2{font-size:14px}.channel button{font-size:12px}
#blank{min-height:50vh;display:grid;place-content:center;gap:15px;padding:24px}
dialog{background:var(--panel);color:var(--ink);border-radius:14px;border:1px solid var(--edge);padding:20px;width:min(460px,92vw);max-height:86dvh;box-shadow:0 16px 70px #0006}
dialog::backdrop{background:#050914aa}dialog h2{font-size:18px;letter-spacing:-.025em;flex:1;min-width:0;overflow-wrap:anywhere}dialog form{margin:0}dialog .stack{margin-top:15px}
dialog #dismiss{border:0;color:var(--muted)}
dialog label select,dialog input:not([type=range],[type=checkbox],[type=radio]){background:var(--well)}
dialog #heading{font-weight:650}
dialog button{white-space:normal;overflow-wrap:anywhere}
dialog .primary{min-height:36px}
dialog:has(#phraseRange) .phraseActions{display:grid;grid-template-columns:1fr 1fr;gap:8px;position:sticky;bottom:-20px;background:var(--panel);padding-block:8px}
#applyCompare:not(:disabled){color:var(--good);border-color:color-mix(in srgb,var(--good) 50%,var(--line))}
#gestureEdges{font:12px/1.4 ui-monospace,monospace;white-space:pre-wrap;color:var(--ink)}
#gestureReadout .pair{gap:4px}
#gestureLength{font-size:12px}
#gestureChart{width:100%;height:44px;display:block;background:#111720;border-radius:4px}
#blank .startScore{display:grid;gap:14px;max-width:550px;line-height:1.5}
.startScore h1{font-size:clamp(26px,4vw,38px);line-height:1.1}
.startScore h3{color:var(--good)}
.startScore p,.startScore b{color:var(--muted)}
.startScore .primary{justify-self:start;padding:10px 16px}
.scoreChoices{display:grid;gap:8px;margin-top:10px}
.scoreChoices button{justify-content:start;text-align:left;padding:13px 16px;gap:14px;white-space:normal;font-weight:650;font-size:15px}
.scoreChoices button svg{color:var(--peach);height:22px;width:22px}
.scoreChoices button small{display:block;font-weight:400;margin-top:4px}
.scoreChoices button:nth-child(2) svg{color:var(--good)}
#statusbar{padding:8px 16px;min-height:34px;border-top:1px solid var(--line);display:flex;justify-content:space-between;gap:12px;flex-wrap:wrap;font-size:12px}
#statusbar strong{color:var(--accent)}#message.warn{font-weight:600}
@media(max-width:1020px){:host{--rail:185px}#board{grid-template-columns:minmax(0,1fr) 215px}#inspector{padding:12px}#transport{gap:8px}#timing{padding:0 8px;gap:6px}.bar{padding:8px 10px}.stack{gap:8px}}
@media(max-width:810px){#board{display:flex;flex-direction:column}#inspector{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));border-top:1px solid var(--line)}.bar{gap:6px}.track{padding-inline:6px}.track svg{display:none}#tools{flex-wrap:wrap;padding:6px}.keys{flex-wrap:wrap;gap:6px}.keys .stack{display:flex;align-items:center}.keys #keyboard{min-width:100%}#timing{padding:0;border:none}.keys{padding:6px}#roll{height:240px}}
@media(max-width:520px){#vu{display:none}#transport #connect,#transport #stem{font-size:11px;padding:4px 6px}#transport #timing{font-size:11px}:host{--rail:145px}.track button:first-child{font-size:11px}.track{gap:2px}.track small{font-size:10px}#projects{font-size:14px}#counter{font-size:14px}#inspector{gap:10px}#tabs button{padding-inline:6px}.line .track button.toggle{min-height:27px}#ruler>div:first-child{padding-inline:5px}.bar .grow{display:none}#ruler h3{font-size:10px;white-space:nowrap}#ruler .sections #add svg{display:none}#tools #tabs{width:100%}#transport{gap:6px}.bar{padding:7px}.bar:first-of-type{gap:5px}.bar:first-of-type>button{padding-inline:7px;font-size:11px}.bar:first-of-type>button svg{width:14px}#statusbar{padding:6px}}

:host(:not([data-room=composer])) :is(#keysPanel,#layout,#record,#recordMode,#connect,#click,#loop){display:none}
:host([data-room=mix-master]) :is(#tools,#arrangement,.separator){display:none}
:host([data-room=mix-master]) #inspector{max-height:530px}
:host([data-room=mix-master]) .mixers{min-height:320px}
:host([data-room=sound-library]) #browse{display:none}
:host([data-room=audio-editor]) :is(#stem,#audition){display:none}
#modeActions{padding:9px 15px;display:flex;align-items:center;border-bottom:1px solid var(--line);gap:10px;flex-wrap:wrap}
#modeActions #channelPreset{margin-left:auto}
#modeActions button{color:var(--good)}
@media(max-width:1320px){
 #projectTools button{padding-inline:6px}
 #projectTools #reload{margin:0}
 #peak:not(:empty){max-width:118px}
 #tools button{padding-inline:6px}
}
@media(max-width:1120px){
 #projectTools #history,#projectTools #undo{gap:0;font-size:0;min-width:32px}
 #renderTools button{font-size:12px;padding-inline:6px}
 #transport #setup{gap:6px}#timing{padding-inline:6px}
 #transport #movement button{padding-inline:5px}
 #movement{gap:2px}
 #vu{width:48px}
}
@media(max-width:960px){
 #projectBar{display:grid;grid-template-columns:minmax(0,1fr);gap:6px}
 #projects{flex:1;max-width:none}
 #projectBar .strip{justify-content:start}
 #projectBar #export,#movement #loop{margin-left:auto}
 #projectTools #history,#projectTools #undo{gap:5px;font-size:12px}
 #renderTools{margin-left:auto}#transport{gap:6px}
 #transport #movement button{padding-inline:6px}
 #movement{flex:none}#transport #setup{gap:9px}
}
@media(max-width:675px){
 #projectBar #projectTools{gap:3px}
 #projectTools button{font-size:12px;padding-inline:5px}
 #projectTools button svg{width:15px;height:15px}
 #projectTools #history,#projectTools #undo{gap:0;font-size:0;min-width:32px}
 #projects{font-size:13px}#roomName{font-size:15px}
 #movement{flex:1 1 auto}#readout{min-width:82px}
 :host([data-room=composer]) #movement{flex-basis:100%}
 #outputLevel{margin-left:auto}#peak{flex:none}
 #transport #timing{margin-right:auto;padding:0;border:0}
 #renderTools{gap:6px}#renderTools button{font-size:12px;padding-inline:8px}
 #ruler #add svg{display:none}
 #ruler .pair{gap:4px}
 #rollTools{width:100%;max-width:100%}
 #rollTools button,#rollTools select{flex-shrink:0}
 #rollTools #zoomOut{margin-left:auto}
 #tabs{width:100%}
 #mixJump{max-width:145px}
 #modeActions{padding:8px;gap:5px}
 #modeActions label span{display:none}
 #modeActions button{font-size:12px}
}
@media(max-width:510px){
 #roomName{display:none}
 #projectBar #projectTools{justify-content:space-between}
 #projectTools #browse svg,#projectTools #layout svg{display:none}
 #movement{gap:3px}
 #transport #movement #recordMode{padding-inline:4px}
 #transport #renderTools{width:100%;justify-content:end}
 #transport #renderTools button{flex:1;padding-inline:4px}
 :host(:not([data-room=composer])) #movement{flex:none}
 :host(:not([data-room=composer])) #timing{margin-right:0}
 :host(:not([data-room=composer])) #readout{margin-left:auto}
 :host(:not([data-room=composer])) #outputLevel:has(#peak:empty){display:none}
 :host(:not([data-room=composer])) #outputLevel #peak{max-width:none}
 #transport #renderTools:empty,:host([data-room=audio-editor]) #renderTools{display:none}
 #outputLevel{margin-right:0}
 #vu{display:block;width:54px}#peak:not(:empty)+#vu{display:none}
 #peak{font-size:10px}#rollTools small{display:none}
 #tools #rollTools{gap:3px}
 #rollTools #snap,#tools #rollTools button{padding-inline:5px;font-size:11px}
 #rollTools #snap{width:58px}
 #tools #rollTools #zoomOut,#tools #rollTools #zoomIn{min-width:25px}
 #statusbar{display:grid;gap:3px}
 dialog{padding:14px}
 dialog:has(#phraseRange) .phraseActions{bottom:-14px}
}
@media(max-width:365px){
 #projectTools #export svg,#modeActions h3{display:none}
 #projectBar #projectTools{gap:1px}
 #projectBar #projectTools button{padding-inline:3px;font-size:11px}
 #projectBar #projectTools #history,#projectBar #projectTools #undo{font-size:0}
 #movement #recordMode{font-size:11px}
 :host(:not([data-room=composer])) #timing b{display:none}
 :host(:not([data-room=composer])) #transport #setup{gap:4px}
 #transport #movement button{min-width:30px}
 #tools #rollTools{gap:2px}
 #rollTools #snap,#tools #rollTools button{padding-inline:3px}
 #tools #rollTools #zoomOut,#tools #rollTools #zoomIn{min-width:22px}
 #mixJump{max-width:132px}
 #transport #renderTools button{font-size:11px}
}
`;

export function mount(host, request, navigate, changed) {
  let mode = 'composer',
    preMixView,
    targetProject;
  const panels = panelManager(host);
  const root = panels.root;
  const $ = (id) => root.getElementById(id);
  root.innerHTML = `<style>${style}</style>
  <div class="bar" id="projectBar">
   <div class="strip" id="projectInfo">
    <h1 id="roomName">Composer</h1><select aria-label="Project" id="projects"></select>
    <span id="revision"></span>${button('new', 'plus', 'New')}
   </div>
   <div class="strip" id="projectTools">
    <button id="browse">${icon('library')}Instruments</button><button id="layout" title="Workspace panels and shortcuts">${icon('view')}View</button>
    ${button('reload', 'reload', '', 'Reload from Sound')}
    ${button('undo', 'undo', 'Undo')}${button('history', 'history', 'History')}${button('export', 'download', 'Export')}
   </div>
  </div>
  <div id="hubSpace" hidden></div><div id="blank"></div>
  <div id="session" hidden>
    <div id="transport" class="bar">
      <div id="movement" class="strip" role="group" aria-label="Playback and recording">${button('home', 'home', '', 'Back to start')}${button('play', 'play', '', 'Play mix')}
      ${button('stop', 'stop', '', 'Stop')}${button('record', 'record', '', 'Record MIDI')}${button('loop', 'loop', '', 'Loop arrangement')}${button('click', 'click', '', 'Metronome and one-bar recording count-in')}</div>
      <span id="readout"><span id="counter">01.01.000</span><small id="timestamp" title="Position and score duration"></small></span><div id="timing" class="strip"></div>
      <div id="outputLevel"><small id="peak"></small><meter id="vu" min="0" max="1" low=".8" high=".97" optimum=".5" value="0" aria-label="Playback level"></meter></div>
      <div id="renderTools" class="strip">${button('connect', 'midi', 'USB MIDI')}${button('stem', 'play', 'Play part')}${button('audition', 'audio', 'Audition', 'Audition a rendered range and compare versions')}</div>
    </div>
    <div id="editSpace" hidden></div><div id="masterSpace" hidden></div><div id="board">
      <div><div id="arrangement"></div><div id="editorPanel"><div class="bar" id="tools"></div>
        <div id="modeActions" hidden><h3>Channels</h3><button id="channelPreset">Save channel preset</button></div><div id="panel"></div></div>
        <div id="keysPanel" class="keys"><div class="stack"><div class="strip"><button id="lower" aria-label="Octave down">−</button><span id="octave"></span><button id="higher" aria-label="Octave up">+</button></div>
        <small id="bankState">Keyboard</small></div>
        <div id="wheels">
          <label class="strike" title="Velocity for the on-screen and computer keys. MIDI uses your playing velocity.">Vel<input type="range" id="keyVelocity" aria-label="Keyboard velocity" min="1" max="127" value="96"><output for="keyVelocity" id="strikeValue">96</output></label>
          <label>Bend<input type="range" id="wheel-pitch_bend" aria-label="Pitch bend in cents" min="-200" max="200" value="0"></label>
          <label>Mod<input type="range" id="wheel-modulation" aria-label="Modulation CC1" min="0" max="127" value="0"></label>
          <label>Expr<input type="range" id="wheel-expression" aria-label="Expression CC11" min="0" max="127" value="127"></label>
        </div><div id="keyboard"></div></div>
      </div><aside id="inspector"></aside>
    </div>
  </div>
  <div id="statusbar"><span id="message" role="status" aria-live="polite"></span><small id="help"></small></div>
  <dialog id="dialog"><div class="pair"><h2 id="heading"></h2>${button('dismiss', 'close', '', 'Close')}</div><div id="dialogBody"></div></dialog>`;

  let catalog,
    score,
    selected,
    noteIndex = -1,
    view = 'Piano roll',
    octave = 3,
    snap = 120,
    zoom = 1;
  let epoch = 0,
    active = false,
    busy = false,
    playing = null,
    recording = null,
    loop = false,
    click = false,
    cursor = 0;
  let context,
    bank,
    bankName,
    midi,
    pending = 0,
    run = 0,
    dirtyNotes,
    tickFrame;
  const voices = new Map(),
    sustained = new Set();
  let pedal = false;
  const clock = () => scoreClock(score);
  const part = () => score?.tracks.find((t) => t.id === selected);
  let instruments, voicesById;
  const info = (id) => {
    if (instruments !== catalog.instruments || voicesById.size !== instruments.length) {
      instruments = catalog.instruments;
      voicesById = new Map(instruments.map((i) => [i.id, i]));
    }
    return voicesById.get(id);
  };
  const state = () => ({ project_id: score.project_id, revision: score.revision });
  const length = () => clock().length;
  const seconds = (tick) => clock().seconds(tick);
  const barStart = (bar) => clock().barStart(bar);
  const quant = (t) => clock().snap(t, snap);
  const timestamp = (time) => Math.floor(time / 60) + ':' + String(Math.floor(time % 60)).padStart(2, '0');
  const pct = (t) => (100 * t) / length() + '%';
  const color = (i) => colors[(i + colors.length) % colors.length];
  const tell = (message, warn = false) => {
    $('message').textContent = message;
    $('message').classList.toggle('warn', warn);
    if (warn && $('dialog').open) {
      const error = $('issue') || document.createElement('p');
      error.id = 'issue';
      error.className = 'danger';
      error.textContent = message;
      $('dialogBody').append(error);
    }
  };
  async function api(action, body = {}) {
    const current = epoch;
    const response = await request({ action, ...body });
    const data = await (response.headers.get('content-type').startsWith('application/json')
      ? response.json()
      : response.blob());
    if (!active || current !== epoch) throw new DOMException('Session changed', 'AbortError');
    if (action === 'render' && body.start_tick == null) {
      const peak = response.headers.get('X-Audio-Peak-dBFS');
      const rms = response.headers.get('X-Audio-RMS-dBFS');
      $('peak').textContent = peak ? `Peak ${peak} · RMS ${rms} dBFS` : 'Silent';
    }
    return data;
  }
  function disableScoreControls() {
    for (const id of ['new', 'projects', 'browse', 'undo', 'history', 'export']) $(id).disabled = true;
  }
  disableScoreControls();
  async function work(task) {
    if (!active) return;
    if (busy) {
      tell('Finishing the current request. Try again shortly.', true);
      return;
    }
    const current = epoch;
    busy = true;
    $('new').disabled = true;
    $('projects').disabled = true;
    try {
      await task();
    } catch (e) {
      if (current === epoch && active && e.name !== 'AbortError') {
        if (playing?.live && score) playing.live.update(score);
        const exhausted = e.status === 422 && e.message === 'Already at the first version.';
        if (exhausted) $('undo').disabled = true;
        tell(
          e.status === 409 ? 'A newer revision is available. Reload from Sound before editing.' : e.message,
          true,
        );
        if (!score) $('blank').textContent = e.message;
      }
    } finally {
      if (current === epoch) {
        busy = false;
        $('new').disabled = !catalog;
        $('projects').disabled = !!recording || !score;
        if (score) $('projects').value = score.project_id;
      }
    }
  }
  function show(project, refocus = false) {
    score = project;
    changed?.(project);
    library.trim(project);
    $('peak').textContent = '';
    if (!part()) selected = score.tracks[0]?.id;
    if (refocus) {
      $('arrangement').scrollLeft = 0;
      cursor = 0;
      noteIndex = -1;
    }
    if (noteIndex >= (part()?.notes.length || 0)) noteIndex = -1;
    cursor = cap(cursor, 0, length() - 1);
    for (const track of score.tracks)
      if (!info(track.instrument)) {
        catalog.instruments.push({ id: track.instrument, name: track.instrument + ' (unavailable)' });
      }
    const projects = catalog.projects.filter((p) => p.project_id !== score.project_id);
    catalog.projects = [
      { project_id: score.project_id, revision: score.revision, title: score.title },
      ...projects,
    ];
    $('projects').innerHTML = options(
      catalog.projects.map((p) => [p.project_id, p.title]),
      score.project_id,
    );
    $('revision').textContent = 'v' + score.revision;
    $('session').hidden = false;
    $('blank').hidden = true;
    for (const id of ['history', 'projects', 'browse', 'undo', 'export'])
      $(id).disabled = id === 'undo' && score.revision === 1;
    $('timing').innerHTML =
      `<button id="setup" title="Project settings · opening tempo and meter"><span><span id="tempoNow"></span> <small>BPM</small></span><span id="meterNow"></span><b>${score.bars} ${score.bars === 1 ? 'bar' : 'bars'}</b></button>`;
    $('setup').onclick = settings;
    draw(refocus);
    tell('Saved in Sound · v' + score.revision);
  }
  async function load(projectId) {
    if (recording) return;
    stopAudio();
    tell('Opening Composer…');
    catalog = await api('list');
    const id = projectId || catalog.projects[0]?.project_id;
    if (id) {
      show(await api('get', { project_id: id }), true);
      return;
    }
    disableScoreControls();
    if (mode === 'sound-library') {
      $('blank').hidden = true;
      hub.show($('hubSpace'));
      tell('Your projects and sounds');
      return;
    }
    $('blank').hidden = false;
    $('blank').innerHTML = `<div class="startScore">
       <h3>Model Arcade Composer</h3>
       <h1>Start a score</h1>
       <p>Write from scratch or open your own editable copy of a piece.</p>
       <button id="empty" class="primary">${icon('plus')} New score</button>
       <div class="scoreChoices">
        <button id="sample">${icon('piano')}<span>Lanterns at Low Tide<small>Quartet · 8 bars · Piano, cello, strings and drums</small></span></button>
        ${catalog.light_chamber ? `<button id="openChamber">${icon('cello')}<span>${chamberTitle}<small>20 parts · 5 min · Layered strings, winds and horns</small></span></button>` : ''}
        ${catalog.light ? `<button id="openLight">${icon('strings')}<span>${lightTitle}<small>15 parts · 5 min · Original orchestration</small></span></button>` : ''}
       </div></div>`;
    if ($('openChamber')) $('openChamber').onclick = () => create('light_chamber', chamberTitle);
    if ($('openLight')) $('openLight').onclick = () => create('light', lightTitle);
    $('sample').onclick = () => create('quartet', 'Lanterns at Low Tide');
    $('empty').onclick = () => newProject();
    if (mode === 'audio-editor') {
      $('blank').innerHTML =
        '<h1>Record or import audio</h1><p>Save your first take in a new project.</p><button class="primary" id="startAudio">Start an audio project</button>';
      $('startAudio').onclick = () => create('empty', 'Audio session');
    }
    tell('Projects are shared with your authorized MCP clients.');
  }
  const create = (template, title) =>
    work(async () => {
      stopAudio();
      const project = await api('create', { template, title });
      $('dialog').close();
      show(project, true);
    });
  function change(body, action = 'edit', after) {
    if (recording) {
      tell('Stop recording before editing.', true);
      return;
    }
    const head = state();
    return work(async () => {
      const next = await api(action, { ...head, ...body });
      if (action === 'perform') auditionPanel.remember(next, body);
      const live = playing?.live;
      const timingChanged =
        ['bpm', 'unit', 'bars', 'beats'].some((k) => score[k] !== next[k]) ||
        JSON.stringify(score.conductor) !== JSON.stringify(next.conductor);
      const resume = live && timingChanged;
      if (playing && (!live || timingChanged)) stopAudio();
      if (live && !timingChanged) live.update(next);
      $('dialog').close();
      after?.();
      show(next);
      if (resume)
        setTimeout(() => {
          if (active && score === next && !playing) play();
        }, 0);
    });
  }
  const patch = (track, after, key = selected) => change({ track_id: key, track }, 'edit', after);
  function choose(key) {
    if (recording || busy || key === selected) return;
    selected = key;
    noteIndex = -1;
    if (view !== 'Mixer') {
      if (part().instrument === 'audio') view = 'Clips';
      else if (view === 'Clips') view = 'Piano roll';
    }
    draw(true);
  }
  function dialog(heading, content, onSubmit) {
    if (recording) return;
    if (root.activeElement?.ownerDocument !== document) window.focus();
    $('heading').textContent = heading;
    $('dialogBody').innerHTML = onSubmit
      ? `<form class="stack">${content}<button class="primary" type="submit">${onSubmit.label || 'Apply'}</button></form>`
      : `<div class="stack">${content}</div>`;
    if (onSubmit) {
      const form = $('dialogBody').querySelector('form');
      form.onsubmit = (e) => {
        e.preventDefault();
        onSubmit(Object.fromEntries(new FormData(form)), e.submitter);
      };
    }
    $('dialog').showModal();
  }
  const field = (name, label, value, lo, hi) =>
    `<label>${label}<input name="${name}" type="number" value="${value}" min="${lo}" max="${hi}" required></label>`;
  const input = (name, label, value) =>
    `<label>${label}<input name="${name}" value="${esc(value)}" maxlength="80" required></label>`;
  const menu = (name, label, items, value) =>
    `<label>${label}<select name="${name}" id="select-${name}">${options(items, value)}</select></label>`;
  function newProject() {
    if (!catalog || busy) return;
    dialog(
      'New project',
      input('title', 'Project name', 'Untitled score') +
        menu(
          'template',
          'Start with',
          [
            ['empty', 'Blank arrangement'],
            ...Object.entries(performances)
              .filter(([id]) => catalog[id])
              .map(([id, [title, detail]]) => [id, title + ' · ' + detail]),
            ['quartet', 'Lanterns at Low Tide · quartet'],
            ...(catalog.chamber ? [['chamber', 'Lanterns · CC0 chamber quartet']] : []),
            ['orchestra', 'Lanterns · 18-part orchestra'],
            ...(catalog.session ? [['session', 'Lanterns · Studio session']] : []),
            ['midi', 'Import MIDI notes'],
          ],
          'empty',
        ) +
        '<small id="lightHint" hidden></small>' +
        '<label id="midiFile" hidden>MIDI file<input type="file" id="midiInput" accept=".mid,.midi,audio/midi"><small>Type 0 or 1 · 375 KB max. Place tempo and meter changes at bar boundaries. Review the mapped instruments and mix after import.</small></label>',
      (v) => {
        if (v.template !== 'midi') return create(v.template, v.title);
        const file = $('midiInput').files[0];
        if (!file || file.size > 375000) {
          tell('Choose a MIDI file up to 375 KB.', true);
          return;
        }
        const current = epoch;
        work(async () => {
          const raw = new Uint8Array(await file.arrayBuffer());
          let data = '';
          for (let i = 0; i < raw.length; i += 8192)
            data += String.fromCharCode(...raw.subarray(i, i + 8192));
          if (current !== epoch) return;
          const project = await api('import_midi', { title: v.title, midi_base64: btoa(data) });
          $('dialog').close();
          stopAudio();
          show(project, true);
        });
      },
    );
    if (!$('select-template')) return;
    const title = $('dialogBody').querySelector('[name=title]');
    let edited = false;
    title.oninput = () => {
      edited = true;
    };
    $('select-template').onchange = (e) => {
      const id = e.target.value;
      const performance = performances[id];
      $('midiFile').hidden = id !== 'midi';
      $('lightHint').hidden = !performance;
      $('lightHint').textContent =
        id === 'light_at_the_door'
          ? 'Four Iowa soloists answer the original players. Try the returning cello at 3:03.'
          : id === 'light_rephrased'
            ? 'Shaped bows, breath and horn attacks. ' +
              (catalog.light_at_the_door
                ? 'Compare the same score with At the Door.'
                : 'Install the four Iowa soloists in Library to unlock At the Door.')
            : 'Three movements for chamber orchestra. Jump to any section from the track ruler.';
      if (!edited) title.value = performance ? performance[0] : title.defaultValue;
    };
  }
  function settings() {
    dialog(
      'Project settings',
      input('title', 'Project name', score.title) +
        `<div class="two">
      ${field('bpm', 'Tempo · BPM', score.bpm, 30, 240)}${field('bars', 'Bars', score.bars, 1, 512)}
      ${field('beats', 'Beats per bar', score.beats, 1, 12)}${menu(
        'unit',
        'Beat unit',
        [2, 4, 8, 16].map((v) => [v, '1/' + v]),
        score.unit,
      )}
      ${field('master_db', 'Master gain · dB', score.master_db, -24, 24)}${field('ceiling_db', 'Peak ceiling · dBFS', score.ceiling_db, -12, 0)}
    </div><small>Up to eight minutes and 512 bars. Tempo and meter start at bar 1. Use Write for later changes. Notes keep their tick positions.</small>`,
      (v) => {
        for (const k of Object.keys(v)) if (k !== 'title') v[k] = Number(v[k]);
        change({ settings: v });
      },
    );
  }
  function addTrack() {
    dialog(
      'Add track',
      menu(
        'instrument',
        'Instrument',
        catalog.instruments.map((i) => [i.id, i.name]),
        'piano',
      ) + '<label>Track name<input name="name" maxlength="80" placeholder="Use instrument name"></label>',
      (v) => {
        const id = 't' + crypto.randomUUID().replaceAll('-', '').slice(0, 16);
        patch(
          { instrument: v.instrument, name: v.name.trim() || info(v.instrument).name },
          () => {
            selected = id;
            noteIndex = -1;
            view = v.instrument === 'audio' ? 'Clips' : 'Piano roll';
            requestAnimationFrame(() => {
              $('arrangement').scrollTop = $('arrangement').scrollHeight;
            });
          },
          id,
        );
      },
    );
  }
  function draw(center = false) {
    const current = part();
    roomView();
    if (mode === 'sound-library' || mode === 'audio-editor') {
      position(cursor);
      return;
    }
    if (mode === 'mix-master') view = 'Mixer';
    $('modeActions').hidden = mode !== 'mix-master';
    $('channelPreset').disabled = !current;
    $('channelPreset').onclick = () => savePreset('channel');
    const tint = color(score.tracks.indexOf(current));
    $('session').style.setProperty('--accent', tint);
    const minLength = score.bars * (score.sections?.length ? 18 : 12);
    const arrangement = $('arrangement');
    arrangement.style.setProperty('--min-length', minLength + 'px');
    const rail = parseFloat(getComputedStyle(root.host).getPropertyValue('--rail'));
    const timelineWidth = Math.max(minLength, arrangement.clientWidth - rail);
    const boundaries = Array.from({ length: score.bars }, (_, i) => barStart(i + 1));
    const changes = new Map((score.conductor || []).map((p) => [p.bar, p]));
    const lines = barLines(score);
    $('record').disabled = !current || current.instrument === 'audio';
    $('stem').disabled = $('audition').disabled = !current;
    $('record').setAttribute('aria-pressed', !!recording);
    $('loop').setAttribute('aria-pressed', loop);
    $('click').setAttribute('aria-pressed', click);
    let right = 0;
    const ruler = boundaries
      .map((t, i) => {
        const x = (timelineWidth * t) / length();
        const event = changes.get(i + 1);
        if (x < right) return '';
        const next = score.conductor?.find((p) => p.bar > i + 1);
        const space = (next ? (barStart(next.bar) / length()) * timelineWidth : timelineWidth) - x;
        const numberWidth = 9 + String(i + 1).length * 7;
        if (!event && space < numberWidth && i > 0) return '';
        const meter = event && space > 95 ? ' · ' + event.beats + '/' + event.unit + ' ' + event.bpm : '';
        right = x + (meter ? 95 : event ? numberWidth : 34);
        return `<span ${event ? 'data-change' : ''} style="left:${pct(t)}">${i + 1}${meter}</span>`;
      })
      .join('');
    const sections = (score.sections || [])
      .map(({ bar, name }, i, list) => {
        const t = barStart(bar),
          until = barStart(list[i + 1]?.bar ?? score.bars + 1);
        const label = esc(name) + ' · Bar ' + bar + ' · ' + timestamp(seconds(t));
        return `<button data-section="${bar}" style="left:${pct(t)};width:calc(${pct(until - t)} - 1px);--section:${color(i)}" title="${label}" aria-label="Seek to ${label}">${esc(name)}</button>`;
      })
      .join('');
    const jump = sections
      ? `<select id="jumpSection" aria-label="Jump to section"><option value="">Jump to section</option>${options(score.sections.map((p) => [p.bar, p.bar + ' · ' + p.name]))}</select>`
      : '';
    const head = '<div class="playhead"></div>';
    $('arrangement').innerHTML =
      `<div class="line" id="ruler"><div class="pair ${sections ? 'sections' : ''}"><h3>Tracks · ${score.tracks.length}</h3>${button('add', 'plus', 'Track', 'Add track')}${jump}</div><div class="timeline" id="rulerTime">${lines}${ruler}${sections}${head}</div></div>` +
      score.tracks
        .map((track, i) => {
          const notes = track.notes;
          const muted = track.mute || (!track.solo && score.tracks.some((t) => t.solo));
          return `<div class="line ${current === track ? 'selected' : ''} ${muted ? 'muted' : ''}" style="--accent:${color(i)}" data-id="${track.id}">
          <div class="track"><button data-select="${track.id}" title="${esc(track.name)}">${icon(track.instrument)}<span>${esc(track.name)}<small>${notes.length} notes${track.clips.length ? ' · ' + track.clips.length + ' clips' : ''}</small></span></button>
          ${['mute', 'solo'].map((k) => `<button class="toggle" data-toggle="${k}" aria-label="${k} ${esc(track.name)}" aria-pressed="${track[k]}">${k[0].toUpperCase()}</button>`).join('')}</div>
          <div class="lane">${lines}${noteOverview(notes, length())}${head}</div></div>`;
        })
        .join('');
    $('add').onclick = addTrack;
    if (jump)
      $('jumpSection').onchange = (e) => {
        const bar = Number(e.target.value);
        e.target.value = '';
        if (bar) seek(barStart(bar));
      };
    $('tools').innerHTML =
      `<div id="tabs" class="strip">${['Piano roll', 'Write', 'Score', 'Regions', 'Mixer', 'Clips', 'Automation'].map((tab) => `<button data-tab="${tab}" aria-pressed="${tab === view}">${tab}</button>`).join('')}</div><div class="grow"></div>`;
    const activeTab = $('tabs').querySelector('[aria-pressed=true]');
    if (activeTab)
      $('tabs').scrollLeft = Math.max(
        0,
        activeTab.offsetLeft - $('tabs').offsetLeft - ($('tabs').clientWidth - activeTab.offsetWidth) / 2,
      );
    if (!current) {
      $('panel').innerHTML =
        '<div class="page stack"><h2>Choose your first instrument</h2><button id="first">Add a track</button></div>';
      $('first').onclick = addTrack;
      $('inspector').innerHTML = '<h3>Track settings</h3><small>Add a track to start writing.</small>';
    } else {
      $('help').textContent = '';
      if (view === 'Piano roll') roll(center);
      else if (view === 'Write' || view === 'Score') writing.show(view);
      else if (view === 'Mixer') mixer();
      else if (view === 'Clips') clips();
      else if (view === 'Regions') timeline.show();
      inspector();
    }
    keyboard();
    timeline.draw(view);
    position(cursor);
    panels.refresh();
    if (mode === 'composer' && current && bankName !== library.voiceId(current))
      void prepareBank(library.voiceId(current));
    if (!current) {
      pending++;
      bankName = null;
      bank = null;
      $('bankState').textContent = 'No track';
    }
  }
  $('arrangement').onclick = (e) => {
    const line = e.target.closest('[data-id]');
    if (e.target.closest('.timeline') && !recording) {
      const rect = $('rulerTime').getBoundingClientRect();
      const bar = e.target.closest('[data-section]')?.dataset.section;
      seek(
        bar ? barStart(+bar) : cap(quant(((e.clientX - rect.left) / rect.width) * length()), 0, length() - 1),
      );
    } else if (line) {
      const key = line.dataset.id,
        op = e.target.closest('[data-toggle]')?.dataset.toggle;
      if (op) patch({ [op]: !score.tracks.find((t) => t.id === key)[op] }, null, key);
      else choose(key);
    }
  };
  $('tools').onclick = (e) => {
    if (e.target.dataset.tab && !recording) {
      view = e.target.dataset.tab;
      draw(true);
    }
  };
  function slider(key, label, value, min, max, trackId = null) {
    return `<label><span class="pair">${label}<output>${value}</output></span><input type="range" data-track-id="${trackId ?? ''}" data-param="${key}" min="${min}" max="${max}" value="${value}"></label>`;
  }
  root.addEventListener('input', (e) => {
    const { param, trackId, bus, send } = e.target.dataset;
    if (!param) return;
    e.target.closest('label').querySelector('output').value = e.target.value;
    if (playing?.live && !recording) {
      const value = +e.target.value;
      let draft;
      if (bus)
        draft = { ...score, buses: score.buses.map((b) => (b.id === bus ? { ...b, [param]: value } : b)) };
      else if (['master_db', 'ceiling_db'].includes(param)) draft = { ...score, [param]: value };
      else
        draft = {
          ...score,
          tracks: score.tracks.map((t) =>
            t.id === (trackId || selected)
              ? { ...t, ...(send ? sendPatch(t, send, value) : { [param]: value }) }
              : t,
          ),
        };
      playing.live.update(draft);
    }
  });
  root.addEventListener('change', (e) => {
    const { param, trackId, bus, send } = e.target.dataset;
    if (!param) return;
    const update = { [param]: +e.target.value };
    if (bus) return change({ bus_id: bus, bus: update }, 'bus');
    if (send) return patch(sendPatch(part(), send, +e.target.value));
    if (['master_db', 'ceiling_db'].includes(param)) change({ settings: update });
    else patch(update, null, trackId || selected);
  });
  function sendPatch(t, id, level) {
    const sends = (t.sends || []).filter((s) => s.bus_id !== id);
    if (level) sends.push({ bus_id: id, level });
    return { sends };
  }
  const gestureName = (name) => name[0].toUpperCase() + name.slice(1).replaceAll('_', ' ');
  function articulations(instrument) {
    return (instrument?.articulations || [])
      .filter((a) => a.installed !== false)
      .map((a) => [a.id, gestureName(a.id) + (a.instrument !== instrument.id ? ' · sampled' : '')]);
  }
  function changeVoice(track, instrument) {
    const supported = new Set(articulations(info(instrument)).map(([id]) => id));
    const patch = { instrument };
    if (!supported.has(track.articulation)) patch.articulation = 'natural';
    // Retain every compatible technique and the original timing of incompatible ones.
    const changed = (n) => n.articulation && !supported.has(n.articulation);
    const reset = (n) => {
      if (!changed(n)) return n;
      const note = { ...n };
      delete note.articulation;
      return note;
    };
    if (track.notes.some(changed)) patch.notes = track.notes.map(reset);
    if (track.takes?.some((t) => t.notes.some(changed)))
      patch.takes = track.takes.map((t) => ({ ...t, notes: t.notes.map(reset) }));
    return patch;
  }
  function shapePhrase(track) {
    const styles = info(track.instrument)?.phrasings || [];
    const names = { connect: 'Connect notes', bow: 'Bow changes', breath: 'Breath breaks' };
    const phrasing = styles.length
      ? menu(
          'phrasing',
          'Melody',
          [['keep', 'Keep note lengths'], ...styles.map((key) => [key, names[key]])],
          'keep',
        )
      : '';
    const dynamics = styles.length
      ? '<div id="phraseDynamics" hidden><small id="phraseDetail"></small>' +
        '<label class="flex"><input type="checkbox" name="swell" id="swell">Redraw expression as swells</label>' +
        '<div id="peakLevel" hidden>' +
        field('peak', 'Peak expression · CC11', 108, 1, 127) +
        '<small>Replaces expression over the shaped notes. Undo restores the original curve.</small></div></div>'
      : '';
    const bar = Math.min(clock().barAt(track.notes[noteIndex]?.start ?? cursor), score.bars);
    dialog(
      'Shape phrase · ' + track.name,
      '<div class="two" id="phraseRange">' +
        field('first', 'First bar', bar, 1, score.bars) +
        field('last', 'Through bar', bar, 1, score.bars) +
        field('start', 'Start tick', barStart(bar), 0, length() - 1) +
        field('end', 'End tick (excluded)', barStart(bar + 1), 1, length()) +
        '</div><small>Change a bar to reset that edge to the bar line. Edit ticks for precise attacks.</small>' +
        '<div role="status" id="gestureReadout"><div class="pair"><strong id="gestureSummary"></strong><output id="gestureLength"></output></div>' +
        '<svg id="gestureChart" viewBox="0 0 480 44" preserveAspectRatio="none" aria-hidden="true"></svg>' +
        '<small id="gestureEdges"></small><small id="gestureOutside"></small></div>' +
        '<div id="phraseChoices">' +
        menu(
          'technique',
          'Articulation',
          [['keep', 'Keep existing'], ['inherit', 'Follow track'], ...articulations(info(track.instrument))],
          'keep',
        ) +
        menu(
          'pitch',
          'Apply to',
          [
            ['all', 'All pitches'],
            ...Array.from(new Set(track.notes.map((n) => n.pitch)))
              .sort((a, b) => a - b)
              .map((n) => [String(n), noteName(n)]),
          ],
          'all',
        ) +
        phrasing +
        '</div>' +
        dynamics +
        '<label class="flex" id="rampLabel"><input type="checkbox" name="ramp" id="ramp">Shape velocity across the phrase</label>' +
        '<div class="two" id="velocityRange" hidden>' +
        field('low', 'First attack', 68, 1, 127) +
        field('high', 'Last attack', 106, 1, 127) +
        '</div><small id="gestureHint">Play uses a fast preview. Apply &amp; compare renders up to 30 seconds. Play part and Mixer → Hear master render the full length.</small>',
      async (v, submitter) => {
        const body = { track_id: track.id, start: +v.start, end: +v.end };
        if (v.technique !== 'keep') body.articulation = v.technique;
        if (v.phrasing && v.phrasing !== 'keep') {
          body.phrasing = v.phrasing;
          if (v.swell) body.expression_peak = +v.peak;
        } else if (v.pitch !== 'all') body.pitch = +v.pitch;
        if (v.ramp) Object.assign(body, { velocity_start: +v.low, velocity_end: +v.high });
        const before = score;
        const compare = submitter === listen;
        if (compare)
          audio()
            .resume()
            .catch(() => {});
        await change(body, 'perform');
        if (
          compare &&
          active &&
          score !== before &&
          part()?.id === track.id &&
          score.project_id === before.project_id
        ) {
          stopAudio();
          auditionPanel.open({ autoplay: true });
        }
      },
    );
    const form = $('dialogBody').querySelector('form');
    const fields = form.elements;
    const submit = form.querySelector('button.primary');
    const actions = document.createElement('div');
    actions.className = 'phraseActions';
    submit.replaceWith(actions);
    actions.append(submit);
    actions.insertAdjacentHTML(
      'beforeend',
      '<button id="applyCompare" type="submit">Apply &amp; compare</button>',
    );
    const listen = $('applyCompare');
    const notes = track.notes.toSorted((a, b) => a.start - b.start || a.pitch - b.pitch);
    const attackLabel = (n) => `${noteName(n.pitch)} · tick ${n.start}`;
    function count(event) {
      // Only the edited edge moves. Keep the other exact tick across meter changes.
      const edge = event?.target;
      if (edge?.validity.valid) {
        const n = edge.valueAsNumber;
        if (edge.name === 'first') fields.start.value = barStart(n);
        if (edge.name === 'last') fields.end.value = barStart(n + 1);
        if (edge.name === 'start') fields.first.value = clock().barAt(n);
        if (edge.name === 'end') fields.last.value = clock().barAt(n - 1);
      }
      const shaping = styles.includes(fields.phrasing?.value);
      if (styles.length) {
        $('phraseDynamics').hidden = !shaping;
        if (shaping) fields.pitch.value = 'all';
        fields.pitch.disabled = shaping;
        fields.peak.disabled = !shaping || !fields.swell.checked;
        $('peakLevel').hidden = fields.peak.disabled;
        $('phraseDetail').textContent =
          'One melody, all pitches. ' +
          ({
            connect: 'Join nearby notes and separate repeated pitches.',
            bow: 'Change bow on leaps and long lines.',
            breath: 'Leave room to breathe at the end of each line.',
          }[fields.phrasing.value] || '') +
          (track.instrument === 'bigcat_cello' ? ' Uses the cello’s solo slur.' : '');
      }
      const v = Object.fromEntries(new FormData(form));
      if (shaping) v.pitch = 'all';
      $('velocityRange').hidden = !v.ramp;
      fields.low.disabled = fields.high.disabled = !v.ramp;
      const valid =
        [fields.start, fields.end, fields.first, fields.last].every((el) => el.validity.valid) &&
        +v.start < +v.end;
      const matches = notes.filter((n) => v.pitch === 'all' || n.pitch === +v.pitch);
      const selected = valid ? matches.filter((n) => n.start >= +v.start && n.start < +v.end) : [];
      const overrides = selected.filter((n) => n.articulation).length;
      const clearing = v.technique === 'inherit';
      const summary = `${selected.length} ${selected.length === 1 ? 'attack' : 'attacks'} selected · ${overrides} ${overrides === 1 ? 'override' : 'overrides'}`;
      $('gestureSummary').textContent = valid
        ? summary
        : 'Choose a valid range with the end after the start.';
      const duration = valid ? clock().msBetween(+v.start, +v.end) / 1000 : 0;
      $('gestureLength').textContent = valid ? duration.toFixed(2) + ' s' : '';
      const chart = $('gestureChart');
      chart.toggleAttribute('hidden', !selected.length);
      if (selected.length) {
        const x = (tick) => (476 * (Math.min(tick, +v.end) - v.start)) / (v.end - v.start) + 2;
        const pitches = selected.map((n) => n.pitch);
        const low = Math.min(...pitches),
          high = Math.max(...pitches);
        const marks = selected.map((n) => {
          const y = high === low ? 22 : 4 + (36 * (high - n.pitch)) / (high - low);
          return `M${x(n.start)} ${y}H${Math.max(x(n.start) + 1, x(n.start + n.length) - 2)}`;
        });
        chart.innerHTML = `<path fill="none" vector-effect="non-scaling-stroke" stroke="var(--accent)" stroke-width="3" stroke-linecap="round" d="${marks.join('')}"/>`;
      }
      $('gestureEdges').textContent = selected.length
        ? `First   ${attackLabel(selected[0])}\nLast    ${attackLabel(selected.at(-1))}`
        : '';
      const before = matches.findLast((n) => n.start < +v.start);
      const after = matches.find((n) => n.start >= +v.end);
      $('gestureOutside').textContent = valid
        ? [
            before && 'Before   ' + attackLabel(before),
            after && 'After   ' + attackLabel(after),
            clearing &&
              `Follow track clears the selected overrides and uses ${gestureName(track.articulation)}.`,
          ]
            .filter(Boolean)
            .join('  •  ')
        : '';
      const unsupported =
        shaping &&
        selected.some((note) => {
          const art =
            v.technique === 'keep'
              ? (note.articulation ?? track.articulation)
              : clearing
                ? track.articulation
                : v.technique;
          return !['natural', 'legato', 'slur', 'vibrato', 'expressive', 'sustain', 'bowed'].includes(art);
        });
      if (unsupported)
        $('phraseDetail').textContent = 'Choose Natural or another sustained articulation first.';
      submit.disabled =
        !selected.length ||
        unsupported ||
        (!shaping && !v.ramp && (v.technique === 'keep' || (clearing && !overrides)));
      listen.disabled = submit.disabled || duration > 30;
      listen.title =
        duration > 30
          ? 'Choose up to 30 seconds to compare'
          : 'Save and play the change against the previous version';
    }
    form.oninput = count;
    count();
  }

  function inspector() {
    const p = part(),
      instrument = info(p.instrument),
      n = p.notes[noteIndex];
    const arts = articulations(instrument);
    const overrides = p.notes.filter((n) => n.articulation).length;
    const missing = instrument?.articulations?.filter((a) => a.installed === false) || [];
    const technique = instrument?.articulations?.find((a) => a.id === (n?.articulation ?? p.articulation));
    $('inspector').innerHTML = `<div class="stack">
      <div class="pair"><h3>Inspector</h3><button id="rename">Rename</button></div>
      <h2 class="trackSelection">${icon(p.instrument)}${esc(p.name)}</h2>
      ${menu(
        'instrument',
        'Instrument',
        catalog.instruments.map((i) => [i.id, i.name]),
        p.instrument,
      )}
      ${p.instrument === 'audio' ? '' : menu('art', 'Articulation', arts, p.articulation)}
      ${
        ['bigcat_cello', 'bigcat_plucked'].includes(p.instrument)
          ? menu(
              'pitchMode',
              'Rendered bends and vibrato',
              [
                ['cents', 'Calibrated · cents'],
                ['legacy', 'Legacy · 6× depth'],
              ],
              p.pitch_mode || 'legacy',
            )
          : ''
      }
      ${overrides ? `<small id="trackOverrides">${overrides} ${overrides === 1 ? 'note overrides' : 'notes override'} the track articulation. Choose Shape phrase → Follow track to clear overrides in a range.</small>` : ''}
      ${technique?.low != null ? `<small>${esc(info(technique.instrument)?.name || technique.instrument)} · ${noteName(technique.low)} – ${noteName(technique.high)}</small>` : ''}
      ${missing.map((a) => `<button data-get-technique="${esc(a.instrument)}">Get ${esc(gestureName(a.id))} ↗</button>`).join('')}</div>
      ${
        n && view === 'Piano roll'
          ? `<div class="block"><div class="pair"><h3>Note · ${noteName(n.pitch)}</h3><button id="removeNote">Delete</button></div>
        <form id="editNote" class="stack"><div class="two">${field('pitch', 'Pitch', n.pitch, 0, 127)}${field('velocity', 'Velocity', n.velocity, 1, 127)}
        ${field('start', 'Start · ticks', n.start, 0, length() - 1)}${field('length', 'Length', n.length, 1, length())}</div>
        ${menu('noteArt', 'Note articulation', [['inherit', 'Follow track'], ...arts], n.articulation || 'inherit')}
        <button>Update note</button></form></div>`
          : ''
      }
      <div class="block"><h3>Mix</h3>${slider('gain_db', 'Gain · dB', p.gain_db, -60, 12)}${slider('pan', 'Pan · L / R', p.pan, -100, 100)}</div>
      <div class="block"><h3>Equalizer</h3>${['low', 'mid', 'high'].map((k, i) => slider(k + '_db', ['Low', 'Mid', 'High'][i] + ' · dB', p[k + '_db'], -12, 12)).join('')}</div>
      <div class="block"><h3>Effects</h3>${slider('reverb', 'Room · %', p.reverb, 0, 100)}${slider('delay', 'Delay · %', p.delay, 0, 100)}</div>
      <div class="block"><div class="pair"><h3>Routing</h3><button id="newBus">+ Bus</button></div>
      ${menu('output', 'Output', [['master', 'Master'], ...(score.buses || []).map((b) => [b.id, b.name])], p.output || 'master')}
      ${(score.buses || [])
        .filter((b) => b.id !== p.output)
        .map((b) =>
          slider(
            'send',
            'Send · ' + esc(b.name) + ' %',
            p.sends?.find((s) => s.bus_id === b.id)?.level ?? 0,
            0,
            100,
          ).replace('type="range"', `type="range" data-send="${b.id}"`),
        )
        .join('')}</div>
      <div class="block"><button id="removeTrack" class="danger">Remove track</button></div>`;
    $('newBus').onclick = () => editBus();
    $('select-output').onchange = (e) =>
      patch({ output: e.target.value, sends: (p.sends || []).filter((s) => s.bus_id !== e.target.value) });
    $('select-instrument').onchange = (e) => patch(changeVoice(p, e.target.value));
    for (const button of root.querySelectorAll('[data-get-technique]')) {
      button.onclick = () => {
        openMarketAfterLoad = button.dataset.getTechnique;
        navigate('sound-library');
      };
    }
    if ($('select-pitchMode')) $('select-pitchMode').onchange = (e) => patch({ pitch_mode: e.target.value });
    if ($('select-art')) $('select-art').onchange = (e) => patch({ articulation: e.target.value });
    $('rename').onclick = () => dialog('Track name', input('name', 'Name', p.name), (v) => patch(v));
    $('removeTrack').onclick = () =>
      dialog(
        'Remove track?',
        `<p>Remove ${esc(p.name)} from this arrangement? Earlier versions keep the part.</p>`,
        () => change({ remove_id: p.id }, 'edit', () => (noteIndex = -1)),
      );
    if ($('editNote')) {
      $('removeNote').onclick = removeNote;
      $('editNote').onsubmit = (e) => {
        e.preventDefault();
        const { noteArt, ...note } = Object.fromEntries(new FormData(e.target));
        for (const k in note) note[k] = Number(note[k]);
        if (noteArt && noteArt !== 'inherit') note.articulation = noteArt;
        patch({ notes: p.notes.with(noteIndex, note) });
      };
    }
  }
  const removeNote = () =>
    patch({ notes: part().notes.filter((_, i) => i !== noteIndex) }, () => (noteIndex = -1));
  function editBus(bus) {
    const id = bus?.id || 'b' + crypto.randomUUID().slice(0, 10);
    dialog(
      bus ? 'Group and return' : 'New bus',
      input('name', 'Bus name', bus?.name || 'Strings') +
        menu(
          'mode',
          'Routing',
          [
            ['group', 'Group · dry and effects'],
            ['fx', 'Effects return · wet only'],
          ],
          bus?.wet_only ? 'fx' : 'group',
        ) +
        '<small>Choose this output on each track to group them. For a shared effect, use a send instead.</small>' +
        (bus
          ? '<button type="button" class="danger" id="deleteBus">Remove bus and reconnect to master</button>'
          : ''),
      (v) =>
        change(
          {
            bus_id: id,
            bus: {
              name: v.name,
              wet_only: v.mode === 'fx',
              ...(!bus && v.mode === 'fx' ? { reverb: 50 } : {}),
            },
          },
          'bus',
        ),
    );
    if (bus) $('deleteBus').onclick = () => change({ bus_id: id, remove: true }, 'bus');
  }
  function mixer() {
    const offset = root.querySelector('.mixers')?.scrollLeft ?? 0;
    $('panel').innerHTML =
      '<div class="mixers">' +
      score.tracks
        .map(
          (
            t,
            i,
          ) => `<div class="channel ${t.id === selected ? 'selected' : ''}" data-channel="${t.id}" style="--accent:${color(i)}">
      <h2 class="crop" title="${esc(t.name)}">${esc(t.name)}</h2><meter aria-label="${esc(t.name)} level" data-meter="${t.id}"></meter>
      <div class="strip">${['mute', 'solo'].map((k) => `<button data-mix="${k}" aria-label="${gestureName(k)} ${esc(t.name)}" aria-pressed="${t[k]}">${gestureName(k)}</button>`).join('')}</div>
      <small class="crop">→ ${esc(score.buses?.find((b) => b.id === t.output)?.name || 'Master')}</small>${slider('gain_db', 'Gain · dB', t.gain_db, -60, 12, t.id)}${slider('pan', 'Pan', t.pan, -100, 100, t.id)}
      ${slider('reverb', 'Room · %', t.reverb, 0, 100, t.id)}${slider('delay', 'Delay · %', t.delay, 0, 100, t.id)}
      <button data-focus="${t.id}" aria-label="Inspect ${esc(t.name)}">${icon('inspect')}Inspect</button></div>`,
        )
        .join('') +
      (score.buses || [])
        .map(
          (b) => `<div class="channel bus" style="--accent:#9bbeff"><h2 class="crop">${esc(b.name)}</h2>
      <meter data-bus="true" data-meter="${b.id}" aria-label="${esc(b.name)} level"></meter>
      <small>${b.wet_only ? 'Return' : 'Group'} → Master</small>
      ${[['gain_db', 'Gain · dB', -60, 12], ['pan', 'Pan', -100, 100], ['reverb', 'Room · %', 0, 100], ['delay', 'Delay · %', 0, 100], ...['low', 'mid', 'high'].map((k) => [k + '_db', k + ' · dB', -12, 12])].map(([k, label, min, max]) => slider(k, label, b[k], min, max).replace('type="range"', 'type="range" data-bus="' + b.id + '"')).join('')}
      <div class="pair">${['mute', 'solo'].map((k) => `<button data-bus-toggle="${b.id}" data-flag="${k}" aria-pressed="${b[k]}">${k}</button>`).join('')}</div>
      <button data-edit-bus="${b.id}">Routing</button><button data-listen-bus="${b.id}">Play bus</button>
      </div>`,
        )
        .join('') +
      `<div class="channel" style="--accent:var(--peach)">
      <h2>Master</h2>${slider('master_db', 'Gain · dB', score.master_db, -24, 24)}${slider('ceiling_db', score.mastering?.enabled ? 'Ceiling · dBTP' : 'Ceiling · dBFS', score.ceiling_db, -12, 0)}
      <button id="addBus">+ Bus</button><button id="printMix">Hear master</button>
      <small>Peak protection reduces level only when needed. Stems bypass the master.</small></div></div>`;
    $('addBus').onclick = () => editBus();
    $('printMix').onclick = () => play({ print: true });
    for (const btn of root.querySelectorAll('[data-bus-toggle]'))
      btn.onclick = () => {
        const id = btn.dataset.busToggle,
          key = btn.dataset.flag;
        change({ bus_id: id, bus: { [key]: !score.buses.find((b) => b.id === id)[key] } }, 'bus');
      };
    for (const btn of root.querySelectorAll('[data-edit-bus]'))
      btn.onclick = () => editBus(score.buses.find((b) => b.id === btn.dataset.editBus));
    for (const btn of root.querySelectorAll('[data-listen-bus]'))
      btn.onclick = () => play({ bus_id: btn.dataset.listenBus });
    for (const el of root.querySelectorAll('[data-mix]'))
      el.onclick = () => {
        const id = el.closest('[data-channel]').dataset.channel;
        const key = el.dataset.mix;
        patch({ [key]: !score.tracks.find((t) => t.id === id)[key] }, null, id);
      };
    const channels = root.querySelector('.mixers');
    channels.scrollLeft = offset;
    const jump = document.createElement('select');
    jump.id = 'mixJump';
    jump.setAttribute('aria-label', 'Jump to channel');
    jump.innerHTML =
      '<option value="">Jump to channel</option>' +
      options(
        [...score.tracks, ...(score.buses || []), { name: 'Master' }].map((t, i) => [String(i), t.name]),
      );
    $('mixJump')?.remove();
    if (mode === 'mix-master') $('channelPreset').before(jump);
    else $('tools').append(jump);
    jump.onchange = () => {
      if (!jump.value) return;
      const node = channels.children[Number(jump.value)];
      channels.scrollLeft += node.getBoundingClientRect().left - channels.getBoundingClientRect().left;
      jump.value = '';
      node.querySelector('button')?.focus({ preventScroll: true });
    };
    for (const el of root.querySelectorAll('[data-focus]'))
      el.onclick = () => {
        const stacked = $('inspector').getBoundingClientRect().top >= channels.getBoundingClientRect().bottom;
        choose(el.dataset.focus);
        if (stacked) $('inspector').scrollIntoView({ block: 'start' });
      };
  }

  function roll(center) {
    const p = part(),
      notes = p.notes;
    if (p.instrument === 'audio') {
      $('panel').innerHTML =
        '<div class="page">Use Clips for Library audio or choose an instrument to write notes.</div>';
      return;
    }
    $('tools').insertAdjacentHTML(
      'beforeend',
      `<div class="strip" id="rollTools"><small>Snap</small><select id="snap" aria-label="Grid">${options(
        [
          [480, '1/4'],
          [240, '1/8'],
          [160, '1/8 T'],
          [120, '1/16'],
          [60, '1/32'],
          [1, 'Off'],
        ],
        snap,
      )}</select>
      <button id="phrase">Arrange</button><button id="perform" ${notes.length ? '' : 'disabled'}>Shape phrase</button><button id="quantize">Quantize</button><button id="zoomOut" aria-label="Zoom out" ${zoom === 1 ? 'disabled' : ''}>−</button><button id="zoomIn" aria-label="Zoom in" ${zoom === 8 ? 'disabled' : ''}>+</button></div>`,
    );
    $('snap').onchange = (e) => {
      snap = Number(e.target.value);
      draw(false);
    };
    $('perform').onclick = () => shapePhrase(p);
    $('phrase').onclick = () => {
      const bar = Math.min(clock().barAt(cursor), score.bars);
      dialog(
        'Arrange ' + p.name,
        menu(
          'operation',
          'Action',
          [
            ['copy', 'Copy'],
            ['move', 'Move or transpose'],
            ['erase', 'Erase'],
          ],
          'copy',
        ) +
          `<div class="two">${field('from', 'First bar', bar, 1, score.bars)}${field('count', 'Number of bars', 1, 1, score.bars)}
        ${field('to', 'Destination bar', bar + 1, 1, 512)}${field('semitones', 'Semitones', 0, -48, 48)}</div>
        <small>Uses notes starting in these bars on the selected track. Existing destination notes stay in place. The score expands if needed.</small>`,
        (v) => {
          const start = barStart(+v.from),
            end = barStart(+v.from + +v.count);
          const includes = (n) => n.start >= start && n.start < end;
          const phrase = notes.filter(includes);
          if (!phrase.length) {
            tell('Choose bars containing notes.', true);
            return;
          }
          const remaining = v.operation === 'copy' ? [...notes] : notes.filter((n) => !includes(n));
          if (v.operation !== 'erase') {
            for (const n of phrase)
              remaining.push({
                ...n,
                start: n.start + barStart(+v.to) - start,
                pitch: n.pitch + +v.semitones,
              });
          }
          const bars = Math.max(score.bars, ...remaining.map((n) => clock().barsThrough(n.start + n.length)));
          change(
            { track_id: selected, track: { notes: remaining }, settings: { bars } },
            'edit',
            () => (noteIndex = -1),
          );
        },
      );
    };
    $('quantize').onclick = () =>
      patch({ notes: notes.map((n) => ({ ...n, start: cap(quant(n.start), 0, length() - n.length) })) });
    function zoomTo(value) {
      const left = scroller.scrollLeft;
      const visible = scroller.clientWidth - 48;
      const playhead = (grid.clientWidth * cursor) / length() - left;
      const anchor = playhead >= 0 && playhead <= visible ? playhead : visible / 2;
      const relative = (left + anchor) / grid.clientWidth;
      zoom = value;
      draw(false);
      $('roll').scrollLeft = relative * $('grid').clientWidth - anchor;
    }
    $('zoomIn').onclick = () => zoomTo(Math.min(8, zoom * 2));
    $('zoomOut').onclick = () => zoomTo(Math.max(1, zoom / 2));
    const last = $('roll'),
      pos = last?.scrollTop,
      left = last?.scrollLeft || 0;
    const pitches = Array.from({ length: 128 }, (_, i) => 127 - i);
    const row = (pitch) => (names[pitch % 12].includes('♯') ? 'black' : '');
    const unit = snap === 1 ? 120 : snap;
    const resetGrid = [score, ...(score.conductor || [])].some(
      (p) => ((p.beats * 1920) / p.unit) % unit !== 0,
    );
    const divisions = resetGrid
      ? Array.from({ length: score.bars }, (_, i) => {
          const start = barStart(i + 1),
            width = barStart(i + 2) - start;
          return `<div class="division" style="left:${pct(start)};width:${pct(width)};--sub:${(unit * 100) / width}%"></div>`;
        }).join('')
      : '';
    let guide = '';
    if (score.bars > 12 || score.conductor?.length || score.sections?.length) {
      const sections = new Map(score.sections?.map((p, i) => [p.bar, { name: p.name, color: color(i) }]));
      guide =
        '<div id="rollCorner">BAR</div><div id="rollBars" title="Click to seek">' +
        Array.from({ length: score.bars }, (_, i) => {
          const from = barStart(i + 1),
            width = barStart(i + 2) - from;
          const section = sections.get(i + 1);
          return `<span style="left:${pct(from)};width:${pct(width)};${section ? 'color:' + section.color : ''}">${i + 1}${section ? ' · ' + esc(section.name) : ''}</span>`;
        }).join('') +
        '<div class="playhead"></div></div>';
    }
    const fields = pitches
      .map((n) => `<div class="row ${row(n)}" ${n % 12 === 0 ? 'data-root' : ''}></div>`)
      .join('');
    const keys = pitches
      .map(
        (n) =>
          `<div data-pitch="${n}" ${n % 12 === 0 ? 'data-root' : ''} class="pitch ${row(n)}">${noteName(n)}</div>`,
      )
      .join('');
    const marks = notes
      .map(
        (n, i) => `<button class="note ${i === noteIndex ? 'active' : ''}" data-n="${i}"
      ${n.articulation ? `data-gesture="${esc(n.articulation)}"` : ''}
      title="${noteName(n.pitch)} · ${n.start} · vel ${n.velocity} · ${gestureName(n.articulation || p.articulation)}" aria-label="${noteName(n.pitch)} at ${n.start}"
      style="left:${pct(n.start)};width:max(6px,${pct(n.length)});top:${(127 - n.pitch) * 17 + 1}px;opacity:${0.55 + n.velocity / 285}"><span>${noteName(n.pitch)}</span><b></b></button>`,
      )
      .join('');
    const velocities = notes
      .map(
        (n, i) =>
          `<i data-vel="${i}" style="left:${pct(n.start)};height:${(100 * n.velocity) / 127}%;opacity:${i === noteIndex ? 1 : 0.65}"></i>`,
      )
      .join('');
    const sheetWidth = Math.max(410, Math.min(50000, score.bars * 100 * zoom));
    $('panel').innerHTML = `<div id="roll"><div class="sheet" style="min-width:${sheetWidth}px">
      ${guide}<div id="pitchNames">${keys}</div>
      <div id="grid" class="grid" style="--sub:${pct(unit)}">${barLines(score)}${divisions}${fields}${marks}<div class="playhead"></div></div></div></div>
      <div id="velocityLane"><small>VEL</small><div id="velocity" title="Drag to change velocity"><div id="velocityNotes" style="min-width:${sheetWidth - 48}px">${velocities}</div></div></div>`;
    const grid = $('grid'),
      scroller = $('roll');
    if (guide)
      $('rollBars').onclick = (e) => {
        const rect = e.currentTarget.getBoundingClientRect();
        seek(cap(quant(((e.clientX - rect.left) * length()) / rect.width), 0, length() - 1));
      };
    const focus = notes[noteIndex]?.start ?? cursor;
    scroller.scrollLeft = center
      ? Math.max(0, (focus * grid.clientWidth) / length() - scroller.clientWidth / 3)
      : left;
    const pitch =
      notes[noteIndex]?.pitch ?? (notes.length ? notes.reduce((s, n) => s + n.pitch, 0) / notes.length : 60);
    scroller.scrollTop =
      !center && pos != null ? pos : Math.round(127 - pitch) * 17 - scroller.clientHeight / 2;
    const velocityLane = $('velocityNotes');
    function align() {
      velocityLane.style.transform = `translateX(${-scroller.scrollLeft}px)`;
    }
    scroller.onscroll = align;
    align();
    function select(i) {
      noteIndex = i;
      grid.querySelector('.active')?.classList.remove('active');
      grid.querySelector(`[data-n="${i}"]`)?.classList.add('active');
      inspector();
      void hearNote(notes[i]);
    }
    grid.oncontextmenu = (e) => {
      const el = e.target.closest('[data-n]');
      if (el) {
        e.preventDefault();
        noteIndex = Number(el.dataset.n);
        removeNote();
      }
    };
    grid.onkeydown = (e) => {
      const button = e.target.closest('[data-n]');
      if (!button) return;
      if (e.key === 'Enter') {
        e.preventDefault();
        select(Number(button.dataset.n));
      }
      if (e.key === 'Delete') {
        e.preventDefault();
        noteIndex = +button.dataset.n;
        removeNote();
      }
    };
    grid.onpointerdown = (e) => {
      if (recording || busy || e.button !== 0) return;
      const el = e.target.closest('[data-n]');
      const rect = grid.getBoundingClientRect(),
        x = (t) => (t / rect.width) * length();
      if (!el) {
        const pitch = cap(127 - Math.floor((e.clientY - rect.top) / 17), 0, 127);
        const start = cap(clock().snap(x(e.clientX - rect.left), snap, false), 0, length() - 1);
        const note = { pitch, start, length: clock().cell(start, Math.max(snap, 120)), velocity: 92 };
        touch(pitch);
        patch({ notes: [...notes, note] }, () => (noteIndex = notes.length));
        return;
      }
      const i = Number(el.dataset.n),
        old = notes[i],
        resize = e.target.tagName === 'B';
      select(i);
      if (e.shiftKey) {
        removeNote();
        return;
      }
      el.setPointerCapture(e.pointerId);
      const changeNote = { ...old };
      el.onpointermove = (m) => {
        if (Math.abs(m.clientX - e.clientX) + Math.abs(m.clientY - e.clientY) < 3) return;
        const delta = clock().shift(old.start + (resize ? old.length : 0), x(m.clientX - e.clientX), snap);
        if (resize) {
          changeNote.length = cap(old.length + delta, 1, length() - old.start);
          el.style.width = pct(changeNote.length);
        } else {
          changeNote.start = cap(old.start + delta, 0, length() - old.length);
          changeNote.pitch = cap(old.pitch - Math.round((m.clientY - e.clientY) / 17), 0, 127);
          el.style.left = pct(changeNote.start);
          el.style.top = (127 - changeNote.pitch) * 17 + 1 + 'px';
        }
      };
      el.onpointerup = () => {
        el.onpointermove = null;
        if (JSON.stringify(changeNote) !== JSON.stringify(old)) patch({ notes: notes.with(i, changeNote) });
      };
      el.onpointercancel = () => draw(false);
    };
    $('pitchNames').onpointerdown = (e) => {
      if (e.target.dataset.pitch) touch(Number(e.target.dataset.pitch));
    };
    $('velocity').onpointerdown = (e) => {
      if (e.target.dataset.vel == null) return;
      const i = Number(e.target.dataset.vel),
        el = e.target,
        rect = $('velocity').getBoundingClientRect();
      el.setPointerCapture(e.pointerId);
      let velocity;
      el.onpointermove = (m) => {
        velocity = cap(Math.round(((rect.bottom - m.clientY) / rect.height) * 127), 1, 127);
        el.style.height = (100 * velocity) / 127 + '%';
      };
      el.onpointermove(e);
      el.onpointerup = () => {
        el.onpointermove = null;
        patch({ notes: notes.with(i, { ...notes[i], velocity }) }, () => (noteIndex = i));
      };
    };
    $('help').textContent =
      'Click to write · Drag to move or resize · Right-click to remove · 480 ticks per quarter';
  }
  function clips() {
    const p = part(),
      assets = [...catalog.assets];
    for (const c of p.clips)
      if (!assets.some((a) => a.take_id === c.take_id)) {
        assets.push({
          take_id: c.take_id,
          title: 'Archived original ' + c.take_id.slice(0, 8),
          duration: (c.offset_ms + c.duration_ms) / 1000,
        });
      }
    $('panel').innerHTML =
      `<div class="page stack"><div class="pair"><h2>Library clips</h2><button id="addClip">${icon('plus')} Clip</button></div>
      <p class="subtle">Keep a generated take or vocal in Production Studio to use its audio here. Clips stay linked to the original.</p>
      ${p.clips
        .map(
          (
            clip,
            i,
          ) => `<div class="pair block" style="display:flex"><span>${esc(assets.find((a) => a.take_id === clip.take_id)?.title || 'Retained original')} · ${(clip.duration_ms / 1000).toFixed(2)} s at tick ${clip.start}</span>
        <div class="strip"><button data-clip="${i}">Edit</button><button data-deleteclip="${i}">Remove</button></div></div>`,
        )
        .join('')}
      ${catalog.transcription ? '<button id="transcribe">Transcribe a Library take to MIDI</button>' : ''}</div>`;
    const chooseSource = (value) =>
      menu(
        'take_id',
        'Kept original',
        assets.map((a) => [a.take_id, a.title + ' · ' + a.duration + ' s']),
        value,
      );
    function editClip(i) {
      if (!assets.length) {
        tell('Keep an original in the Library first.', true);
        return;
      }
      const c = p.clips[i] || {
        start: cursor,
        offset_ms: 0,
        duration_ms: Math.min(
          Math.round(assets[0].duration * 1000),
          Math.floor(clock().msBetween(cursor, length())),
        ),
        gain_db: 0,
      };
      dialog(
        'Audio clip',
        chooseSource(c.take_id) +
          `<div class="two">${field('start', 'Start · ticks', c.start, 0, length() - 1)}
        ${field('offset_ms', 'Trim start · ms', c.offset_ms, 0, 240000)}${field('duration_ms', 'Length · ms', c.duration_ms, 1, 240000)}
        ${field('gain_db', 'Gain · dB', c.gain_db, -60, 12)}</div>`,
        (v) => {
          for (const k of Object.keys(v)) if (k !== 'take_id') v[k] = Number(v[k]);
          patch({ clips: i == null ? [...p.clips, v] : p.clips.with(i, { ...c, ...v }) });
        },
      );
    }
    $('addClip').onclick = () => editClip(null);
    for (const el of root.querySelectorAll('[data-clip]')) el.onclick = () => editClip(+el.dataset.clip);
    for (const el of root.querySelectorAll('[data-deleteclip]'))
      el.onclick = () => patch({ clips: p.clips.filter((_, i) => i !== Number(el.dataset.deleteclip)) });
    if ($('transcribe'))
      $('transcribe').onclick = () => {
        if (!assets.length) {
          tell('Keep an original in the Library first.', true);
          return;
        }
        dialog(
          'Audio to MIDI',
          chooseSource() +
            '<small>Choose a take up to 60 seconds long. Basic Pitch will suggest notes for a new piano track.</small>',
          (v) =>
            work(async () => {
              tell('Transcribing on this host…');
              const draft = await api('transcribe', { take_id: v.take_id, bpm: score.bpm });
              // Transcription returns ticks at a single tempo. Preserve source elapsed time.
              const notes = clock().retime(draft.notes, score.bpm);
              $('dialog').close();
              if (!notes.length) {
                tell('No notes detected.');
                return;
              }
              const id = 't' + crypto.randomUUID().slice(0, 8);
              const bars = Math.max(
                score.bars,
                clock().barsThrough(Math.max(...notes.map((n) => n.start + n.length))),
              );
              dialog(
                'Review transcription',
                `<p>${notes.length} suggested notes · ${bars} bars</p><small>${notes
                  .slice(0, 24)
                  .map((n) => noteName(n.pitch))
                  .join(' ')}</small>`,
                () =>
                  change(
                    {
                      track_id: id,
                      settings: { bars },
                      track: { instrument: 'piano', name: 'Transcription', notes },
                    },
                    'edit',
                    () => {
                      selected = id;
                      view = 'Piano roll';
                    },
                  ),
              );
            }),
        );
      };
    $('help').textContent = 'Clip starts follow the score. Trim and duration use source milliseconds.';
  }
  function seek(t) {
    if (recording) return;
    const resume = !!playing;
    stopAudio();
    position(t);
    followPlayhead();
    if (resume) play();
  }
  function switchView(name) {
    if (recording || !part()) return;
    view = name;
    draw(true);
  }
  const audio = () => (context ??= new AudioContext({ latencyHint: 'interactive' }));
  const auditionPanel = createAudition({
    root,
    dialog,
    api,
    audio,
    field,
    icon,
    getScore: () => score,
    part,
    cursor: () => cursor,
    reload: reopen,
  });
  const library = soundLibrary({ api, audio, info });
  const writing = createWriting({
    root,
    score: () => score,
    part,
    info,
    cursor: () => cursor,
    change,
    tell,
    seek,
    edit: () => !recording && !busy,
    focusNote: (index) => {
      noteIndex = index;
      switchView('Piano roll');
      void hearNote(part().notes[index]);
    },
    preview: (pitch, velocity) => touch(pitch, velocity),
    clearSelection: () => {
      noteIndex = -1;
    },
  });
  const timeline = createTimeline({
    root,
    score: () => score,
    part,
    catalog: () => catalog,
    cursor: () => cursor,
    snap: () => snap,
    change,
    patch,
    tell,
    dialog,
    field,
    edit: () => !recording && !busy,
    audioFor: library.source,
    seek,
    view: switchView,
    clearSelection: () => {
      noteIndex = -1;
    },
  });
  let openMarketAfterLoad = false;
  const browser = instrumentBrowser({
    marketplace: () => {
      openMarketAfterLoad = true;
      navigate('sound-library');
    },
    root,
    api,
    audio,
    library,
    catalog: () => catalog,
    dialog,
    part,
    patch: (values) => patch({ ...changeVoice(part(), values.instrument), ...values }),
    esc,
    tell,
    add: (i) => {
      if (!score) return tell('Start a project first.', true);
      const key = 't' + crypto.randomUUID().replaceAll('-', '').slice(0, 16);
      return patch(
        { name: i.name, instrument: i.id },
        () => {
          selected = key;
          view = 'Piano roll';
          noteIndex = -1;
        },
        key,
      );
    },
  });
  $('browse').onclick = () => {
    if (catalog && score && !recording) browser.open();
  };
  $('layout').onclick = () => panels.menu(dialog);
  panels.start();
  // All score views share this state. The Studio shell owns route and login changes.
  let listening,
    listenTicket = 0;
  function endListening() {
    listenTicket++;
    if (!listening) return;
    listening.node?.stop();
    listening.button.textContent = 'Listen';
    listening = null;
  }
  async function listen(row, button) {
    const same = listening?.button === button;
    endListening();
    if (same) return;
    stopAudio();
    const id = listenTicket;
    listening = { button };
    button.textContent = 'Loading…';
    try {
      const ctx = audio();
      await ctx.resume();
      if (id !== listenTicket) return;
      const buffer = await library.source(row.take_id);
      if (id !== listenTicket) return;
      const node = ctx.createBufferSource();
      node.buffer = buffer;
      node.connect(ctx.destination);
      node.onended = () => {
        if (id === listenTicket) endListening();
      };
      listening.node = node;
      button.textContent = 'Stop';
      node.start();
    } catch (e) {
      if (id === listenTicket) {
        endListening();
        tell(e.message, true);
      }
    }
  }
  function openProject(projectId, workspace) {
    targetProject = projectId;
    navigate(workspace);
  }
  function showImported(project, id, edit) {
    stopAudio();
    selected = id;
    noteIndex = -1;
    view = 'Clips';
    show(project, true);
    if (edit && mode !== 'audio-editor') openProject(project.project_id, 'audio-editor');
  }
  function place(takeId, edit = false) {
    if (!score) {
      return dialog('Start an arrangement', input('title', 'Project name', 'New arrangement'), (v) =>
        work(async () => {
          const project = await api('create', { title: v.title, template: 'empty' });
          $('dialog').close();
          show(project, true);
          await addToScore(takeId, edit);
        }),
      );
    }
    return work(() => addToScore(takeId, edit));
  }
  async function addToScore(takeId, edit) {
    const existing = edit && score.tracks.find((t) => t.clips.some((c) => c.take_id === takeId));
    if (existing) {
      selected = existing.id;
      return openProject(score.project_id, 'audio-editor');
    }
    const id = trackId();
    const updated = await api('add_audio', { ...state(), track_id: id, take_id: takeId });
    showImported(updated, id, edit);
  }
  function importTake(blob, title, attach) {
    return work(async () => {
      const generation = epoch;
      const id = trackId();
      const check = () => {
        if (!active || generation !== epoch) throw new DOMException('Session ended', 'AbortError');
      };
      const result = await uploadAudio(
        (action, fields) => {
          check();
          return api(action, fields);
        },
        blob,
        title,
        attach ? { ...state(), track_id: id } : {},
        (msg) => {
          check();
          tell(msg);
        },
      );
      check();
      catalog.assets.unshift(result.asset);
      if (attach) showImported(result.project, id, false);
      else {
        hub.choose('audio');
        hub.show($('hubSpace'));
        tell('Saved in Library · ' + result.asset.title);
      }
    });
  }
  function keepMix() {
    return work(async () => {
      tell('Printing mix to the Library…');
      const asset = await api('keep_mix', state());
      if (!catalog.assets.some((a) => a.take_id === asset.take_id)) catalog.assets.unshift(asset);
      tell((asset.existing ? 'Already saved' : 'Saved') + ' in Library · ' + asset.title);
    });
  }

  function savePreset(kind = 'master') {
    const channel = kind === 'channel';
    const tracks = score.tracks.map((t) => [t.id, t.name]);
    dialog(
      channel ? 'Save channel preset' : 'Save mastering preset',
      (channel ? menu('track', 'Channel', tracks, selected) : '') +
        input(
          'name',
          'Preset name',
          Array.from((channel ? part().name : score.title) + ' · v' + score.revision)
            .slice(0, 80)
            .join(''),
        ) +
        '<small>A preset with the same name will be replaced. Existing projects keep their settings.</small>',
      (v) =>
        work(async () => {
          const result = await api('preset', {
            name: v.name,
            ...state(),
            ...(channel ? { track_id: v.track } : {}),
          });
          catalog.presets = result.presets;
          $('dialog').close();
          if (mode === 'sound-library') hub.show($('hubSpace'));
          tell('Saved preset · ' + v.name);
        }),
    );
  }
  function removePreset(row) {
    dialog(
      'Remove preset',
      '<p>Remove ' + esc(row.name) + ' from this Library? Projects using it keep their current mix.</p>',
      () =>
        work(async () => {
          catalog.presets = (await api('preset', { name: row.name, remove: true })).presets;
          $('dialog').close();
          hub.show($('hubSpace'));
        }),
    );
  }
  function applyPreset(row) {
    if (!score) return tell('Open a project first.', true);
    if (row.kind === 'channel' && !score.tracks.length) return tell('Add a track first.', true);
    dialog(
      'Apply ' + row.name,
      row.kind === 'master'
        ? '<p>Apply these mastering settings to ' + esc(score.title) + '?</p>'
        : menu(
            'track',
            'Destination channel',
            score.tracks.map((t) => [t.id, t.name]),
            selected,
          ),
      (v) =>
        v.track
          ? patch(
              row.settings,
              () => {
                selected = v.track;
              },
              v.track,
            )
          : change({ settings: row.settings }),
    );
  }
  const shared = {
    root,
    audio,
    api,
    tell,
    esc,
    dialog,
    stop: stopAudio,
    getScore: () => score,
    getCatalog: () => catalog,
  };
  const editor = audioEditor({
    ...shared,
    save: (key, update) =>
      patch(
        update,
        () => {
          selected = key;
        },
        key,
      ),
    importAudio: (file, title) => importTake(file, title, true),
    addAsset: (take) => place(take),
  });
  const masterPanel = masteringPanel({
    ...shared,
    play,
    keepMix,
    savePreset: () => savePreset(),
    download: () => {
      $('export').click();
      $('mixWav')?.click();
    },
    saveSettings: (settings) => change({ settings }),
  });
  async function updateInstruments() {
    const result = await api('list');
    catalog.instruments = result.instruments;
    catalog.favorites = result.favorites;
    for (const id of Object.keys(performances)) catalog[id] = result[id];
  }
  function useInstrument(instrument, destination) {
    const use = async () => {
      await updateInstruments();
      const voice = info(instrument);
      if (!voice?.installed) throw Error('Reload and choose an installed instrument.');
      const id = destination || trackId();
      const old = score.tracks.find((t) => t.id === destination);
      const track = old ? changeVoice(old, instrument) : { instrument, name: voice.name };
      const next = await api('edit', { ...state(), track_id: id, track });
      selected = id;
      noteIndex = -1;
      view = 'Piano roll';
      preMixView = null;
      market.close();
      show(next, true);
      openProject(next.project_id, 'composer');
    };
    if (score) return work(use);
    dialog('Start a score', input('title', 'Project name', 'New arrangement'), (v) =>
      work(async () => {
        const project = await api('create', { title: v.title, template: 'empty' });
        $('dialog').close();
        show(project, true);
        await use();
      }),
    );
  }
  function openMarket(preferred) {
    endListening();
    market.show($('hubSpace'), typeof preferred === 'string' ? preferred : null);
    $('help').textContent = 'Installed sounds are shared across this Sound server';
  }
  const market = instrumentMarket({
    ...shared,
    icon,
    endListening,
    useInstrument,
    updateCatalog: updateInstruments,
    back: () => roomView(),
  });
  const hub = libraryHub({
    ...shared,
    icon,
    openProject,
    preview: listen,
    endListening,
    place,
    choosePreset: applyPreset,
    savePreset,
    removePreset,
    upload: (file) => importTake(file, file.name, false),
    instruments: openMarket,
    go: navigate,
    newProject,
  });
  function setupMode(next) {
    if (next === 'mix-master' && mode !== 'mix-master') preMixView = view;
    mode = next;
    host.dataset.room = mode;
    $('roomName').textContent = rooms[mode];
    $('hubSpace').hidden = mode !== 'sound-library';
    $('editSpace').hidden = mode !== 'audio-editor';
    $('masterSpace').hidden = mode !== 'mix-master';
    $('board').hidden = !['composer', 'mix-master'].includes(mode);
    $('transport').hidden = mode === 'sound-library';
    if (mode === 'mix-master') view = 'Mixer';
    else if (mode === 'composer' && preMixView) {
      view = preMixView;
      preMixView = null;
    }
  }
  function roomView() {
    if (mode === 'sound-library') {
      market.close();
      hub.show($('hubSpace'));
      $('help').textContent = 'Shared with Production Studio';
    } else if (mode === 'audio-editor') {
      editor.show($('editSpace'), selected);
      $('help').textContent = 'Source recordings stay in the Library';
    } else if (mode === 'mix-master') {
      masterPanel.show($('masterSpace'));
      $('help').textContent = 'Play monitors channels · Before and After use printed audio';
    }
  }

  async function prepareBank(instrument) {
    const ticket = ++pending;
    bank = null;
    bankName = instrument;
    if (instrument === 'audio') {
      $('bankState').textContent = 'Audio track';
      return;
    }
    $('bankState').textContent = 'Loading keys…';
    try {
      const full = midi?.inputs.size || info(instrument)?.percussion;
      const decoded = await library.keyboard(instrument, full ? undefined : (octave + 1) * 12);
      if (ticket !== pending) return;
      bank = decoded;
      $('bankState').textContent = decoded.legacy ? 'Keys ready · offline' : 'Keys ready';
      $('bankState').title = 'Play with A S D F G H J K, W E T Y U for sharps';
    } catch (e) {
      if (ticket === pending) {
        bankName = null;
        $('bankState').textContent = 'Keys offline';
        tell(e.message, true);
      }
    }
  }
  $('keyVelocity').oninput = () => {
    $('strikeValue').value = $('keyVelocity').value;
  };
  // ASDF is the lower row of white keys. Web MIDI can span the full range.
  const typing = new Map();
  const keyMap = 'awsedftgyhujkolp';
  window.addEventListener('keydown', (e) => {
    if (
      !active ||
      mode !== 'composer' ||
      !score ||
      busy ||
      e.altKey ||
      e.ctrlKey ||
      e.metaKey ||
      e.repeat ||
      $('dialog').open ||
      document.querySelector('dialog[open]') ||
      root.activeElement?.matches('input:not(#keyVelocity),select,textarea')
    )
      return;
    const offset = keyMap.indexOf(e.key.toLowerCase());
    if (offset < 0 || e.key.length !== 1) return;
    e.preventDefault();
    const note = (octave + 1) * 12 + offset;
    typing.set(e.code, note);
    noteOn(note);
  });
  window.addEventListener('keyup', (e) => {
    if (typing.has(e.code)) {
      noteOff(typing.get(e.code));
      typing.delete(e.code);
    }
  });
  window.addEventListener('blur', () => {
    for (const n of typing.values()) noteOff(n);
    typing.clear();
  });
  function keyboard() {
    const base = (octave + 1) * 12,
      numbers = Array.from({ length: 25 }, (_, i) => base + i);
    let whites = 0;
    $('octave').textContent = noteName(base);
    $('keyboard').innerHTML = numbers
      .map((n) => {
        const sharp = names[n % 12].includes('♯');
        const style = sharp ? `class="sharp" style="left:${(100 * whites) / 15}%;width:4%"` : '';
        if (!sharp) whites++;
        const label = keyMap[n - base]?.toUpperCase();
        const hint = label ? `<span class="keycap" aria-hidden="true">${label}</span>` : '';
        return `<button data-key="${n}" aria-label="Play ${noteName(n)}" ${label ? `aria-keyshortcuts="${label}"` : ''} ${style}>${hint}${n % 12 === 0 ? noteName(n) : ''}</button>`;
      })
      .join('');
  }
  const neutral = { pitch_bend: 0, modulation: 0, expression: 127 };
  const wheels = { ...neutral };
  function controller(name, value) {
    wheels[name] = value;
    const field = $('wheel-' + name);
    field.value = value;
    field.title = field.getAttribute('aria-label') + ' · ' + value;
    for (const v of voices.values())
      v.sound?.control(name).setTargetAtTime(value * controlScale[name], audio().currentTime, 0.008);
    if (!recording || audio().currentTime < playing.at) return;
    const { controls, range } = recording;
    const tick = cap(Math.round(now()), range.start, range.end);
    const curve = (controls[name] ??= []);
    const last = curve.at(-1);
    if (last?.value === value) return;
    if (last && tick - last.tick < 4) curve.pop();
    curve.push({ tick, value });
    if (curve.length > 2048) controls[name] = curve.filter((p, i) => !(i % 2) || p === curve.at(-1));
  }
  for (const name of Object.keys(wheels)) {
    const field = $('wheel-' + name);
    field.oninput = () => controller(name, +field.value);
    field.ondblclick = () => controller(name, neutral[name]);
  }
  $('wheel-pitch_bend').onchange = () => controller('pitch_bend', 0);

  function capturedCurves(track, controls, range, stop) {
    const result = {};
    for (const [key, captured] of Object.entries(controls)) {
      const from = range.start,
        to = Math.min(length(), range.end, Math.max(Math.round(stop), from + 1));
      const points = captured.filter((p) => p.tick >= from && p.tick <= to);
      if (!points.length) continue;
      const old = track[key] || [];
      const current = (tick) => {
        const i = old.findIndex((p) => p.tick >= tick);
        if (i === -1) return old.at(-1)?.value ?? neutral[key];
        if (!i) return old[i].value;
        const a = old[i - 1],
          b = old[i];
        return Math.round(a.value + ((b.value - a.value) * (tick - a.tick)) / (b.tick - a.tick));
      };
      if (points[0].tick > from) points.unshift({ tick: from, value: current(from) });
      if (points.at(-1).tick < to) points.push({ tick: to, value: points.at(-1).value });
      const before = old.filter((p) => p.tick < from);
      const after = old.filter((p) => p.tick > to);
      if (from > 0 && before.at(-1)?.tick !== from - 1)
        before.push({ tick: from - 1, value: current(from - 1) });
      if (to < length() && after[0]?.tick !== to + 1) after.unshift({ tick: to + 1, value: current(to + 1) });
      const available = 1024 - before.length - after.length;
      if (available < 2) {
        tell('This controller lane is full. Clear some points before recording another gesture.', true);
        return null;
      }
      const keep =
        points.length <= available
          ? points
          : Array.from(
              { length: available },
              (_, i) => points[Math.round((i * (points.length - 1)) / (available - 1))],
            );
      result[key] = [...before, ...keep, ...after];
    }
    return result;
  }

  async function hearNote(note) {
    if (recording) return;
    const source = part(),
      ctx = audio(),
      current = epoch;
    try {
      await ctx.resume();
      const a = attack(note.articulation ?? source.articulation, note.velocity, note.length);
      const patch = await library.keys(library.voiceId(source, note), [
        { pitch: note.pitch, velocity: a.velocity },
      ]);
      if (!active || epoch !== current || source !== part() || source.notes[noteIndex] !== note) return;
      const output = ctx.createGain();
      output.gain.value = Math.min(2.5, 10 ** (source.gain_db / 20));
      output.connect(ctx.destination);
      keyVoice(ctx, patch, note.pitch, a.velocity, output)?.release(
        ctx.currentTime + cap(seconds(note.start + a.length) - seconds(note.start), 0.07, 0.85),
      );
    } catch (error) {
      if (current === epoch) tell(error.message, true);
    }
  }

  function noteOn(n, velocity = +$('keyVelocity').value) {
    if (!active || !part() || part().instrument === 'audio' || !score) return;
    sustained.delete(n);
    if (voices.has(n)) noteOff(n);
    const voice = {
      at: recording && audio().currentTime >= playing.at - 0.06 ? cap(quant(now()), 0, length() - 1) : null,
      velocity,
    };
    voices.set(n, voice);
    root.querySelector(`[data-key="${n}"]`)?.classList.add('down');
    const ctx = audio();
    void ctx.resume();
    const soundVelocity = attack(part().articulation, velocity, 480).velocity;
    if (!bank) {
      if (!bankName) void prepareBank(library.voiceId(part()));
      tell('Loading sampled keys…');
      const ticket = pending;
      library
        .keys(bankName, [{ pitch: n, velocity: soundVelocity }])
        .then((ready) => {
          if (ticket === pending && voices.get(n) === voice) strike(ready, n, voice, soundVelocity);
        })
        .catch(() => {}); // prepareBank reports the error
      return;
    }
    strike(bank, n, voice, soundVelocity);
  }
  function strike(ready, n, voice, soundVelocity) {
    const ctx = audio();
    const direct = playing?.live?.input(selected);
    const gain = direct ? null : ctx.createGain();
    if (gain) {
      gain.gain.value = Math.min(2.5, 10 ** (part().gain_db / 20));
      gain.connect(ctx.destination);
    }
    voice.sound = keyVoice(ctx, ready, n, soundVelocity, direct || gain);
    for (const [name, value] of Object.entries(wheels))
      if (value !== neutral[name])
        voice.sound?.control(name).setValueAtTime(value * controlScale[name], ctx.currentTime);
    if (!voice.sound) tell('Use MIDI keys 35–81 for the drum monitor.');
  }
  function noteOff(n) {
    const v = voices.get(n);
    if (!v) return;
    voices.delete(n);
    root.querySelector(`[data-key="${n}"]`)?.classList.remove('down');
    v.sound?.release();
    if (recording && v.at !== null) {
      recording.notes.push({
        pitch: n,
        start: v.at,
        velocity: v.velocity,
        length: cap(quant(now()) - v.at, clock().cell(v.at, snap), length() - v.at),
      });
    }
  }
  async function touch(n, v = 92) {
    // Chord and piano-roll previews can reach beyond the visible octaves.
    if (!part() || part().instrument === 'audio') return;
    const ticket = pending;
    try {
      const velocity = attack(part().articulation, v, 480).velocity;
      await library.keys(library.voiceId(part()), [{ pitch: n, velocity }]);
    } catch (e) {
      if (ticket === pending) tell(e.message, true);
      return;
    }
    if (ticket !== pending) return;
    noteOn(n, v);
    const voice = voices.get(n);
    setTimeout(() => {
      if (voice === voices.get(n)) noteOff(n);
    }, 280);
  }
  $('keyboard').onpointerdown = (e) => {
    const el = e.target.closest('[data-key]');
    if (!el) return;
    el.setPointerCapture(e.pointerId);
    noteOn(+el.dataset.key);
    el.onlostpointercapture = () => noteOff(+el.dataset.key);
  };
  $('keyboard').onclick = (e) => {
    if (e.detail === 0 && e.target.dataset.key) touch(+e.target.dataset.key, +$('keyVelocity').value);
  };
  $('lower').onclick = () => {
    octave = Math.max(0, octave - 1);
    keyboard();
    if (part()) void prepareBank(library.voiceId(part()));
  };
  $('higher').onclick = () => {
    octave = Math.min(7, octave + 1);
    keyboard();
    if (part()) void prepareBank(library.voiceId(part()));
  };
  function allNotesOff() {
    pedal = false;
    sustained.clear();
    for (const n of voices.keys()) noteOff(n);
  }
  function attachMidi(event) {
    if (event?.port?.type === 'input' && event.port.state === 'disconnected') {
      allNotesOff();
      for (const [key, value] of Object.entries(neutral)) controller(key, value);
    }
    let count = 0;
    for (const device of midi.inputs.values()) {
      count++;
      device.onmidimessage = ({ data }) => {
        const [command, pitch, velocity] = data;
        if ((command & 240) === 144 && velocity > 0) noteOn(pitch, velocity);
        else if ([128, 144].includes(command & 240)) {
          if (pedal) sustained.add(pitch);
          else noteOff(pitch);
        } else if ((command & 240) === 224) {
          controller('pitch_bend', Math.round((((velocity << 7) + pitch - 8192) * 200) / 8192));
        } else if ((command & 240) === 176 && (pitch === 11 || pitch === 1)) {
          controller(pitch === 11 ? 'expression' : 'modulation', velocity);
        } else if ((command & 240) === 176 && pitch === 64) {
          pedal = velocity >= 64;
          if (!pedal) {
            for (const n of sustained) noteOff(n);
            sustained.clear();
          }
        } else if ((command & 240) === 176 && [120, 123].includes(pitch)) {
          allNotesOff();
        }
      };
    }
    $('connect').textContent = count ? count + ' MIDI input' + (count === 1 ? '' : 's') : 'USB MIDI';
    if (count && part()) void prepareBank(library.voiceId(part()));
    tell(
      count ? 'MIDI input active.' : 'No MIDI keyboard detected. Connect a device or use the on-screen keys.',
    );
  }
  $('connect').onclick = async () => {
    if (!navigator.requestMIDIAccess) {
      tell('Web MIDI needs a compatible browser on localhost or HTTPS.', true);
      return;
    }
    const current = epoch;
    try {
      await audio().resume();
      const devices = await navigator.requestMIDIAccess({ sysex: false });
      if (current !== epoch || !active) return;
      midi = devices;
      midi.onstatechange = attachMidi;
      attachMidi();
    } catch {
      tell('MIDI permission unavailable. The on-screen keys still work.', true);
    }
  };
  function position(t) {
    cursor = cap(Math.round(t), 0, length());
    const meter = clock().at(cursor);
    const tempo = String(Math.round(meter.bpm)),
      signature = meter.beats + '/' + meter.unit;
    if ($('tempoNow').textContent !== tempo) $('tempoNow').textContent = tempo;
    if ($('meterNow').textContent !== signature) $('meterNow').textContent = signature;
    const time = timestamp(seconds(cursor)) + ' / ' + timestamp(clock().duration);
    if ($('timestamp').textContent !== time) $('timestamp').textContent = time;
    $('counter').textContent = clock()
      .position(cursor)
      .map((x, i) => String(x).padStart(i === 2 ? 3 : 2, '0'))
      .join('.');
    if (view === 'Clips') $('editorPanel').style.setProperty('--cursor-ms', String(seconds(cursor) * 1000));
    panels.position(pct(cursor));
    if (mode === 'composer' && (view === 'Write' || view === 'Score') && part()) writing.position(cursor);
  }
  function followPlayhead(last) {
    if (mode !== 'composer') return;
    for (const [scroller, grid] of [
      [$('arrangement'), $('rulerTime')],
      [$('roll'), $('grid')],
    ]) {
      if (!scroller || !grid || scroller.scrollWidth <= scroller.clientWidth) continue;
      const visible = scroller.clientWidth - (scroller.scrollWidth - grid.clientWidth);
      const x = (cursor * grid.clientWidth) / length();
      // While playing, turn the page only when the playhead crosses its edge.
      // Manual scrolling to edit a later passage must remain under the user's control.
      const previous = (last * grid.clientWidth) / length();
      if (
        last != null &&
        cursor >= last &&
        (previous < scroller.scrollLeft || previous > scroller.scrollLeft + visible - 8)
      )
        continue;
      if (x < scroller.scrollLeft || x > scroller.scrollLeft + visible - 8)
        scroller.scrollLeft = Math.max(0, x - visible / 5);
    }
  }
  function now() {
    if (!playing) return cursor;
    const time = seconds(playing.offset) + Math.max(0, audio().currentTime - playing.at);
    return Math.min(length(), Math.round(clock().tick(playing.loop ? time % clock().duration : time)));
  }
  function stopAudio() {
    auditionPanel.close();
    endListening();
    run++;
    cancelAnimationFrame(tickFrame);
    pedal = false;
    sustained.clear();
    typing.clear();
    for (const n of voices.keys()) noteOff(n);
    if (playing) {
      playing.click?.stop();
      playing.live?.stop();
      if (playing.source) {
        playing.source.onended = null;
        playing.source.stop();
      }
      for (const meter of root.querySelectorAll('[data-meter]')) meter.value = 0;
      playing = null;
    }
    $('vu').value = 0;
    $('play').innerHTML = icon('play');
    $('play').title = 'Play mix';
    $('play').setAttribute('aria-label', 'Play mix');
    $('record').setAttribute('aria-pressed', 'false');
  }
  function finish() {
    const stoppedAt = now();
    const start = playing?.offset ?? cursor;
    stopAudio();
    position(start >= length() ? 0 : start);
    followPlayhead();
    if (recording) {
      const { notes, range, controls } = recording;
      recording = null;
      $('projects').disabled = false;
      if (notes.length || Object.keys(controls).length) {
        const updated = notes.length ? timeline.captured(part(), notes, range, stoppedAt) : null;
        const curves = capturedCurves(part(), controls, range, stoppedAt);
        if (!updated && curves && !Object.keys(curves).length) {
          tell('No notes inside the selected bars.');
          return;
        }
        dirtyNotes = { notes, controls, range, stoppedAt, project: score.project_id, track: selected };
        if (!curves) return;
        return patch({ ...updated, ...curves }, () => {
          dirtyNotes = null;
        });
      }
    }
    tell('Stopped');
  }
  // Keep the click on the audio clock, separate from the analyser and the exported mix.
  function metronome(ctx, transport, counting) {
    const beatSound = (frequency) => {
      const buffer = ctx.createBuffer(1, Math.ceil(ctx.sampleRate * 0.04), ctx.sampleRate);
      const data = buffer.getChannelData(0);
      for (let i = 0; i < data.length; i++) {
        const t = i / ctx.sampleRate;
        data[i] = 0.18 * Math.sin(2 * Math.PI * frequency * t) * Math.exp(-150 * t);
      }
      return buffer;
    };
    const down = beatSound(1500),
      beat = beatSound(1000);
    const voices = new Set();
    const pulse = (at, first) => {
      const source = ctx.createBufferSource();
      source.buffer = first ? down : beat;
      source.connect(ctx.destination);
      source.start(at);
      voices.add(source);
      source.onended = () => voices.delete(source);
    };
    const map = clock(),
      events = map.pulses();
    if (counting) {
      const meter = map.at(transport.offset);
      const period = 240 / (meter.unit * meter.bpm);
      for (let i = 0; i < meter.beats; i++) pulse(transport.at - (meter.beats - i) * period, i === 0);
    }
    // Schedule short pulses in a sliding window instead of allocating an
    // eight-minute audio buffer. Use score time for the next pass after a seek.
    let start = transport.at - map.seconds(transport.offset),
      index = 0;
    while (index < events.length && events[index].tick < transport.offset) index++;
    function schedule() {
      const now = ctx.currentTime,
        horizon = now + (document.hidden ? 1.5 : 0.35);
      while (true) {
        if (index >= events.length) {
          if (!transport.loop) return;
          index = 0;
          start += map.duration;
        }
        const event = events[index],
          at = start + event.time;
        if (at > horizon) return;
        if (at >= now - 0.02) pulse(at, event.downbeat);
        index++;
      }
    }
    schedule();
    const timer = setInterval(schedule, 75);
    document.addEventListener('visibilitychange', schedule);
    return {
      stop() {
        clearInterval(timer);
        document.removeEventListener('visibilitychange', schedule);
        for (const source of voices) source.stop();
        voices.clear();
      },
    };
  }
  $('click').onclick = () => {
    if (playing) {
      tell('Stop before changing the metronome.');
      return;
    }
    click = !click;
    $('click').setAttribute('aria-pressed', click);
    tell(click ? 'Metronome on · one bar before recording' : 'Metronome off');
  };
  function play(args = {}, record = false) {
    editor.stop();
    if (recording) return finish();
    stopAudio();
    const ticket = run;
    const ctx = audio();
    void ctx.resume();
    return work(async () => {
      $('dialog').close();
      const audition = !!(args.track_id || args.bus_id || args.print);
      let source, analyser, meter;
      if (audition) {
        const { print, ...renderArgs } = args;
        tell('Rendering v' + score.revision + '…');
        const blob = await api('render', { ...state(), ...renderArgs });
        const buffer = await ctx.decodeAudioData(await blob.arrayBuffer());
        if (ticket !== run || !active) return;
        source = ctx.createBufferSource();
        source.buffer = buffer;
        analyser = ctx.createAnalyser();
        analyser.fftSize = 1024;
        meter = new Float32Array(analyser.fftSize);
        source.connect(analyser).connect(ctx.destination);
        source.loop = loop;
        source.loopEnd = seconds(length());
      } else {
        tell('Preparing live instruments…');
        await library.prepare(
          score,
          (n, total) => {
            if (ticket === run && active) tell(`Preparing live instruments · ${n} / ${total}`);
          },
          record ? undefined : cursor >= length() ? 0 : cursor,
        );
        if (ticket !== run || !active) return;
        $('peak').textContent = 'Live';
      }
      const range = record ? timeline.recording() : null;
      if (range) position(range.start);
      if (cursor >= length()) position(0);
      followPlayhead();
      const start = ctx.currentTime + 0.06;
      let counting = record && click;
      const startMeter = clock().at(cursor);
      playing = {
        source,
        at: start + (counting ? (startMeter.beats * 240) / (startMeter.unit * startMeter.bpm) : 0),
        offset: cursor,
        loop: loop && !record,
        punch: range && range.mode !== 'overdub' ? { ...range, id: selected } : null,
      };
      if (click) {
        playing.click = metronome(ctx, playing, counting);
      }
      if (record) {
        const controls = {};
        for (const [name, value] of Object.entries(wheels))
          if (value !== neutral[name]) controls[name] = [{ tick: range.start, value }];
        recording = { notes: [], range, controls };
        $('record').setAttribute('aria-pressed', 'true');
      }
      $('play').innerHTML = icon('pause');
      $('play').title = 'Pause';
      $('play').setAttribute('aria-label', 'Pause');
      tell(
        counting
          ? 'Count in · one bar'
          : record
            ? 'Recording MIDI · Stop to save'
            : args.source_revision
              ? 'Playing the earlier part against the current mix'
              : args.track_id
                ? 'Playing ' + part().name
                : args.bus_id
                  ? 'Playing bus'
                  : args.print
                    ? 'Playing master · v' + score.revision
                    : 'Playing mix · v' + score.revision,
      );
      const follow = () => {
        if (ticket !== run) return;
        if (counting && ctx.currentTime >= playing.at) {
          counting = false;
          tell('Recording MIDI · Stop to save');
        }
        if (playing.click && !playing.loop && now() >= length()) {
          playing.click.stop();
          playing.click = null;
        }
        const previous = cursor;
        position(now());
        followPlayhead(previous);
        if (playing.live) playing.live.read(root);
        else {
          analyser.getFloatTimeDomainData(meter);
          let peak = 0;
          for (const value of meter) peak = Math.max(peak, Math.abs(value));
          $('vu').value = Math.max(0, 1 + Math.log10(Math.max(peak, 1e-5)) / 3);
        }
        if (
          (record && cursor >= range.end) ||
          (!source &&
            !playing.loop &&
            ctx.currentTime - playing.at > seconds(length()) - seconds(playing.offset) + 1.6)
        ) {
          finish();
          return;
        }
        tickFrame = requestAnimationFrame(follow);
      };
      if (source) {
        source.onended = () => {
          if (ticket === run) finish();
        };
        source.start(playing.at, seconds(cursor));
      } else {
        playing.live = liveSession(ctx, library, playing, (e) => tell(e.message, true));
        playing.live.start(score);
      }
      follow();
    });
  }
  $('home').onclick = () => {
    if (recording) finish();
    else stopAudio();
    position(0);
    followPlayhead();
  };
  $('play').onclick = () => {
    if (!playing) return play();
    if (recording) return finish();
    const t = now();
    stopAudio();
    position(t);
    tell('Paused');
  };
  $('stop').onclick = () => {
    editor.stop();
    finish();
  };
  $('loop').onclick = () => {
    loop = !loop;
    $('loop').setAttribute('aria-pressed', loop);
    if (playing && !recording) {
      if (playing.source) playing.loop = playing.source.loop = loop;
      else if (!loop) {
        const t = now();
        stopAudio();
        position(t);
        play();
      } else playing.loop = true;
    }
  };
  $('record').onclick = () => (recording ? finish() : play({}, true));
  $('stem').onclick = () => play({ track_id: selected });
  $('audition').onclick = () => {
    if (recording || busy || !part()) return tell('Finish recording or wait for the current request.');
    stopAudio();
    auditionPanel.open();
  };
  $('new').onclick = newProject;
  $('undo').onclick = () => change({}, 'undo', () => (noteIndex = -1));
  // Project changes rebuild the editor. Keep its unsaved microphone buffer
  // until the musician decides to keep or discard it.
  function guardRecording(e) {
    if (!editor.hasRecording()) return;
    e.stopImmediatePropagation();
    e.preventDefault();
    if (score) $('projects').value = score.project_id;
    tell('Keep or discard your microphone take before changing the project.', true);
  }
  root.addEventListener(
    'click',
    (e) => {
      if (e.target.closest('#new,#setup,#reload,#browse,#undo,#history')) guardRecording(e);
    },
    true,
  );
  $('projects').onchange = (e) =>
    editor.hasRecording() ? guardRecording(e) : work(() => load(e.target.value));
  function reopen() {
    return work(async () => {
      const projectId = targetProject || score?.project_id;
      targetProject = null;
      await load(projectId);
      if (
        dirtyNotes &&
        score?.project_id === dirtyNotes.project &&
        score.tracks.some((p) => p.id === dirtyNotes.track)
      ) {
        const track = score.tracks.find((p) => p.id === dirtyNotes.track);
        dialog(
          'Recover recording',
          `<p>Recover ${dirtyNotes.notes.length} notes and recorded controllers on ${esc(track.name)} on the latest version?</p>`,
          () => {
            const curves = capturedCurves(track, dirtyNotes.controls, dirtyNotes.range, dirtyNotes.stoppedAt);
            if (!curves) return;
            return patch(
              {
                ...timeline.captured(track, dirtyNotes.notes, { mode: 'overdub', start: 0, end: length() }),
                ...curves,
              },
              () => {
                dirtyNotes = null;
              },
              track.id,
            );
          },
        );
      }
    });
  }
  $('reload').onclick = reopen;
  $('dismiss').onclick = () => $('dialog').close();
  $('history').onclick = () =>
    work(async () => {
      const { versions } = await api('history', { project_id: score.project_id });
      dialog(
        'Version history',
        `<small>Try an earlier part over this mix or restore a saved version. A restore creates another version.</small>` +
          versions
            .map(
              (
                v,
              ) => `<div class="block"><div class="pair"><strong>v${v.revision} · ${esc(v.summary)}</strong><small>${esc(v.author)}</small></div>
      <div class="flex">${selected ? `<button data-try="${v.revision}">${icon('play')} Try part</button><button data-keep="${v.revision}">Restore part</button>` : ''}<button data-restore="${v.revision}">Restore all</button></div></div>`,
            )
            .join(''),
      );
      for (const el of root.querySelectorAll('[data-try]'))
        el.onclick = () => play({ track_id: selected, source_revision: +el.dataset.try });
      for (const el of root.querySelectorAll('[data-keep]'))
        el.onclick = () => change({ track_id: selected, source_revision: +el.dataset.keep }, 'restore');
      for (const el of root.querySelectorAll('[data-restore]'))
        el.onclick = () => change({ source_revision: +el.dataset.restore }, 'restore');
    });
  $('export').onclick = () => {
    dialog(
      'Export v' + score.revision,
      `<button id="mixWav" class="primary">Full mix · WAV</button>
      ${selected ? `<button id="partWav">${esc(part().name)} · WAV stem</button><button id="partMid">${esc(part().name)} · MIDI</button>` : ''}
      ${(score.buses || []).map((b) => `<button id="bus-${b.id}">${esc(b.name)} · WAV bus</button>`).join('')}
      <button id="scoreMid">All instrument tracks · MIDI</button><small>Stereo WAV · 44.1 kHz · 16-bit. Stems include track effects and bypass the master, mute and solo. MIDI contains instrument notes and timing.</small>`,
    );
    for (const [id, action, single, bus] of [
      ...(score.buses || []).map((b) => ['bus-' + b.id, 'render', false, b.id]),
      ['mixWav', 'render', false],
      ['partWav', 'render', true],
      ['partMid', 'midi', true],
      ['scoreMid', 'midi', false],
    ]) {
      if (!$(id)) continue;
      $(id).onclick = () =>
        work(async () => {
          $('dialog').close();
          tell('Preparing export…');
          const blob = await api(action, {
            ...state(),
            ...(single ? { track_id: selected } : bus ? { bus_id: bus } : {}),
          });
          const a = document.createElement('a');
          a.href = URL.createObjectURL(blob);
          a.download = `score-v${score.revision}-${single ? selected : bus || 'mix'}.${action === 'midi' ? 'mid' : 'wav'}`;
          a.click();
          setTimeout(() => URL.revokeObjectURL(a.href), 15000);
          tell('Export ready · v' + score.revision);
        });
    }
  };
  window.addEventListener('keydown', (e) => {
    if (
      !active ||
      !score ||
      $('dialog').open ||
      e.repeat ||
      e.defaultPrevented ||
      document.querySelector('dialog[open]') ||
      root.activeElement?.matches('input,select,textarea')
    )
      return;
    if (mode === 'audio-editor') return;
    if (e.ctrlKey || e.metaKey) {
      if (e.code === 'KeyZ') {
        e.preventDefault();
        $('undo').click();
      }
      return;
    }
    if (mode === 'sound-library') return;
    if (mode === 'mix-master' && !['Space', 'Home', 'KeyX'].includes(e.code)) return;
    const actions = {
      KeyR: 'record',
      KeyX: 'stop',
      Home: 'home',
      KeyZ: 'loop',
      KeyC: 'click',
      KeyB: 'browse',
      KeyV: 'layout',
      Digit1: 'Piano roll',
      Digit2: 'Regions',
      Digit3: 'Mixer',
      Digit4: 'Clips',
      Digit5: 'Automation',
      Digit6: 'Write',
      Digit7: 'Score',
    };
    if (!e.altKey && !e.shiftKey && actions[e.code]) {
      e.preventDefault();
      const action = actions[e.code];
      if ($(action)) $(action).click();
      else switchView(action);
      return;
    }
    if (e.code === 'Space') {
      if (root.activeElement?.matches('[data-section]')) return;
      e.preventDefault();
      $('play').click();
    } else if (e.code === 'Delete' && noteIndex >= 0 && view === 'Piano roll') {
      e.preventDefault();
      removeNote();
    }
  });
  function close() {
    const stoppedAt = recording ? now() : 0;
    stopAudio();
    if (recording && (recording.notes.length || Object.keys(recording.controls).length))
      dirtyNotes = { ...recording, stoppedAt, project: score.project_id, track: selected };
    recording = null;
    for (const [name, value] of Object.entries(neutral)) controller(name, value);
    active = false;
    epoch++;
    pending++;
    panels.dockAll();
    editor.close();
    masterPanel.close();
    market.close();
    $('masterSpace').replaceChildren();
    $('hubSpace').replaceChildren();
    browser.stop();
    library.clear();
    busy = false;
    recording = null;
    $('dialog').close();
    if (midi) {
      midi.onstatechange = null;
      for (const d of midi.inputs.values()) d.onmidimessage = null;
      midi = null;
    }
    $('connect').innerHTML = icon('midi') + ' USB MIDI';
    bank = null;
    bankName = null;
  }
  function reset() {
    close();
    timeline.reset();
    writing.reset();
    auditionPanel.reset();
    market.reset();
    openMarketAfterLoad = false;
    hub.reset();
    preMixView = targetProject = null;
    changed?.(null);
    disableScoreControls();
    instruments = voicesById = null;
    catalog = score = selected = dirtyNotes = null;
    noteIndex = -1;
    view = 'Piano roll';
    $('blank').hidden = false;
    $('session').hidden = true;
    for (const id of ['arrangement', 'inspector', 'projects', 'panel', 'message', 'revision', 'dialogBody'])
      $(id).replaceChildren();
    $('blank').textContent = 'Open Profile and sign in to use Composer.';
  }
  function addOriginal(id) {
    const asset = catalog.assets.find((a) => a.take_id === id);
    if (!asset) {
      tell('This original is unavailable in Composer.', true);
      return;
    }
    const duration_ms = Math.round(asset.duration * 1000);
    const prompt = score ? 'Add to ' + score.title : 'Create a new score';
    dialog(
      'Use in Composer',
      `<p>${esc(asset.title)} · ${asset.duration} s</p>
      <small>${esc(prompt)}. This adds an audio track at the start of the project and extends the arrangement if needed.</small>`,
      async () => {
        if (!score) {
          await create('empty', 'Studio arrangement');
          if (!score) return;
        }
        const bars = Math.max(score.bars, clock().barsThrough(clock().tick(duration_ms / 1000)));
        const id = 't' + crypto.randomUUID().slice(0, 10);
        change(
          {
            settings: { bars },
            track_id: id,
            track: {
              name: Array.from(asset.title).slice(0, 80).join(''),
              instrument: 'audio',
              clips: [{ take_id: asset.take_id, duration_ms, start: 0, offset_ms: 0, gain_db: 0 }],
            },
          },
          'edit',
          () => {
            selected = id;
            noteIndex = -1;
            view = 'Clips';
          },
        );
      },
    );
  }
  return {
    hasRecording: () => Boolean(editor.hasRecording?.()),
    async open(take, workspace = 'composer') {
      if (active) close();
      setupMode(workspace);
      active = true;
      await reopen();
      if (active && catalog && mode === 'sound-library' && openMarketAfterLoad) {
        const target = openMarketAfterLoad;
        openMarketAfterLoad = false;
        openMarket(target);
      }
      if (active && take && catalog) {
        if (mode === 'audio-editor') void place(take, true);
        else addOriginal(take);
      }
    },
    close,
    reset,
  };
}
