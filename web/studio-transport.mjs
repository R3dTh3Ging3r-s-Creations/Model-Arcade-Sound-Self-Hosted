
/** One owner-scoped preview transport. The injected request still authorizes every read. */
const ID = /^[a-f0-9]{32}$/;
const SAMPLE_ID = /^(cup|latch|gate|leaves|avoid)-[ab]$/;
const STARTER_ID = /^(drive|rain)$/;
const GUIDE_ID = /^(rain|folk|gate)$/;
const WAV_TYPES = new Set(['audio/wav','audio/x-wav','audio/wave','audio/vnd.wave']);

function describe(source) {
  const {kind,id,versionId,label} = source;
  if (!['job','library','edit','sample','starter','guide'].includes(kind) || typeof id !== 'string' || !(kind==='sample' ? SAMPLE_ID : kind==='starter' ? STARTER_ID : kind==='guide' ? GUIDE_ID : ID).test(id) ||
      typeof label !== 'string' || !label.trim() || label.length > 1000) {
    throw new TypeError('Invalid Studio audio selection');
  }
  let path = '/api/jobs/'+id+'/audio', options;
  if (kind==='library') {
    if (versionId !== undefined && (typeof versionId !== 'string' || !ID.test(versionId))) {
      throw new TypeError('Invalid Studio audio version');
    }
    path = '/api/library/'+id+(versionId ? '/versions/'+versionId : '')+'/audio';
  } else if (versionId !== undefined) {
    throw new TypeError('Unexpected Studio audio version');
  }
  if (kind==='starter') path='/studio-starter/'+id;
  if (kind==='guide') path='/studio-guide-example/'+id;
  if (kind==='sample') path='/api/sfx-auditions/'+id;
  if (kind==='edit') {
    const input = source.edit;
    const edit = Object.fromEntries(
      ['start_frame','end_frame','fade_in_frames','fade_out_frames','repeats','overlap_frames']
        .filter(key=>input && Object.hasOwn(input,key)).map(key=>[key,input[key]]));
    if (![edit.start_frame,edit.end_frame,edit.fade_in_frames,edit.fade_out_frames].every(
      value=>Number.isSafeInteger(value) && value >= 0) || edit.end_frame<=edit.start_frame ||
      edit.fade_in_frames+edit.fade_out_frames>edit.end_frame-edit.start_frame ||
      (edit.repeats!==undefined && edit.repeats!==1 && edit.repeats!==3) ||
      (edit.overlap_frames!==undefined && (!Number.isSafeInteger(edit.overlap_frames) ||
        edit.overlap_frames<2 || edit.repeats!==3 ||
        2*edit.overlap_frames>edit.end_frame-edit.start_frame))) {
      throw new TypeError('Invalid Studio preview timing');
    }
    path='/api/jobs/'+id+'/edit-preview';
    options={method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(edit)};
  }
  return {source:Object.freeze({kind,id,versionId,label}),path,options};
}

export function createStudioTransport({
  media, request, onState = () => {},
  createURL = blob => URL.createObjectURL(blob), revokeURL = url => URL.revokeObjectURL(url),
}) {
  let serial = 0, controller, objectUrl, selected;
  let state = Object.freeze({phase:'idle',source:null});
  let destroyed = false;
  const publish = phase => {
    const source=selected || null;
    if (state.phase===phase && state.source===source) return;
    state=Object.freeze({phase,source});
    onState(state);
  };
  function clearSource() {
    const previous=objectUrl;
    objectUrl=undefined;
    media.pause();
    media.removeAttribute('src');
    media.load();
    if (previous) revokeURL(previous);
  }
  function reset() {
    ++serial;
    controller?.abort();
    controller=undefined;
    selected=undefined;
    clearSource();
    publish('idle');
  }
  const hasCurrentURL = () => objectUrl && media.getAttribute('src')===objectUrl;
  const onPlay = () => {
    if (hasCurrentURL() && !media.paused) publish('playing');
  };
  const onPause = () => {
    if (!hasCurrentURL() || !media.paused || state.phase==='manual-play') return;
    publish(media.ended ? 'ended' : 'paused');
  };
  const onError = () => {
    if (hasCurrentURL() && media.error) {
      clearSource();
      publish('unavailable');
    }
  };
  const listeners = {playing:onPlay, pause:onPause, ended:onPause, error:onError};
  for (const [event,handler] of Object.entries(listeners)) media.addEventListener(event,handler);

  async function select(source, {autoplay = false} = {}) {
    if (destroyed) return false;
    // Validate before disturbing the current, valid selection.
    const next = describe(source);
    const epoch=++serial;
    controller?.abort();
    clearSource();
    const pending=new AbortController();
    controller=pending;
    selected=next.source;
    publish('loading');
    try {
      if (epoch!==serial) return false;
      const response=await request(next.path,{...next.options,signal:pending.signal,
        mode:'same-origin',redirect:'error',cache:'no-store'});
      if (epoch!==serial) return false;
      const blob=await response.blob();
      if (epoch!==serial) return false;
      if (!(blob instanceof Blob) || !blob.size || !WAV_TYPES.has(blob.type)) {
        throw new Error('Audio response is missing or has an unexpected format');
      }
      objectUrl=createURL(blob);
      media.src=objectUrl;
      publish('paused');
      if (autoplay && epoch===serial && hasCurrentURL()) {
        try {
          await media.play();
          if (epoch===serial && hasCurrentURL() && !media.paused) publish('playing');
        } catch {
          // An expired user gesture is normal after an authenticated asynchronous fetch.
          if (epoch===serial && hasCurrentURL() && media.paused) publish('manual-play');
        }
      }
      return epoch===serial && !!hasCurrentURL();
    } catch {
      if (epoch!==serial) return false;
      clearSource();
      publish('unavailable');
      return false;
    } finally {
      if (controller===pending) controller=undefined;
    }
  }
  function destroy() {
    if (destroyed) return;
    destroyed=true;
    for (const [event,handler] of Object.entries(listeners)) media.removeEventListener(event,handler);
    reset();
  }
  // A save gesture may reuse the loaded bytes, but never a stale selection.
  const currentURL = source => source && source===state.source && hasCurrentURL() ? objectUrl : undefined;
  return Object.freeze({select,reset,destroy,getState:()=>state,currentURL});
}

// Lossless, curated listening examples; decoded only on deliberate playback.
export function createTakeHistory(read) {
  const active = job => job.status==='queued'||job.status==='running';
  let rows=new Map(), cursor=null, archive=false;
  const reset=(archived=false)=>{rows=new Map(); cursor=null; archive=archived;};
  async function load({signal,background=false,more=false}={}) {
    const current=rows;
    const get=async path=>{
      const response=await read(path,{signal});
      const data=await response.json();
      if(signal?.aborted||current!==rows) throw new DOMException('Stale history','AbortError');
      return data;
    };
    const route=archive?'/api/takes/archive':'/api/takes/page';
    let data;
    if(background&&!archive && rows.size){
      data=await get('/api/takes/state');
      const states=new Map(data.active.map(s=>[s.id,s]));
      const changed=[...rows.values()].filter(job=>active(job)&&!states.has(job.id));
      if(!data.active.some(s=>!rows.has(s.id))){
        const completed=await Promise.all(changed.map(job=>get('/api/jobs/'+job.id)));
        for(const job of completed)rows.set(job.id,job);
        for(const s of states.values())rows.set(s.id,{...rows.get(s.id),...s});
        return {jobs:[...rows.values()],usage:data.usage,more:cursor};
      }
    }
    data=await get(route+(more&&cursor?'/'+cursor:''));
    if(!more)rows.clear();
    for(const job of data.jobs)rows.set(job.id,job);
    cursor=data.more;
    return {...data,jobs:[...rows.values()]};
  }
  return {reset,load,get archived(){return archive;}};
}
