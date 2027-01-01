// One monitoring graph per editor. Only instrument strips can be retained across sessions.
import { scoreClock } from './composer-clock.mjs';

const db = (value) => 10 ** (value / 20);
const seconds = (score, ticks) => scoreClock(score).seconds(ticks);
const duration = (score) => scoreClock(score).duration;
// Apply attack and gate once, leaving the recorded performance editable.
export function attack(gesture, velocity, length) {
  const boost = { accent: 18, tenuto: 6, marcato: 26 }[gesture] || 0;
  const factor = { staccato: 0.42, tenuto: 0.96, marcato: 0.68 }[gesture] || 1;
  return {
    velocity: Math.min(127, velocity + boost),
    length: Math.max(1, Math.round(length * factor)) + (gesture === 'legato' ? 35 : 0),
  };
}

// The slot layout and its velocity references are part of the download format.
// V2 downloads are a last resort when disconnected, never a substitute for V3.
const cacheName = 'sound-composer-keys-v3';
const legacyCache = 'sound-composer-keys-v2';
const cacheKey = (id) => new URL('/assets/monitor/' + encodeURIComponent(id), location.origin).href;
export async function savedKeys() {
  if (!globalThis.caches) return new Set();
  const existing = await (await caches.open(cacheName)).keys();
  return new Set(existing.map((r) => decodeURIComponent(new URL(r.url).pathname.split('/').at(-1))));
}

const sampleNumber = ({ pitch, velocity }) => pitch * 128 + velocity;
const strengths = [40, 76, 108];
// Sample the two crossfade bands between Iowa's three recorded dynamics.
const dynamics = (id) => (id?.startsWith('iowa_') ? [40, 58, 76, 95, 108] : strengths);
const pairedBows = (id) => id === 'iowa_cello' || id === 'iowa_violin';
const bothBows = (id, slots) => (pairedBows(id) ? slots.flatMap((s) => [s, s]) : slots);
const roots = (drum) => Array.from({ length: drum ? 47 : 19 }, (_, i) => (drum ? 35 + i : 24 + 4 * i));

function layer(id, pitch, velocity) {
  if (id?.startsWith('iowa_'))
    return velocity < 49 ? 40 : velocity < 67 ? 58 : velocity < 86 ? 76 : velocity < 102 ? 95 : 108;
  // VSCO's three-layer horn regions switch at 42 and 84. The C4 and D3
  // regions use four layers, and Bigcat splits at 65 and 97.
  if (id === 'bigcat_cello') return velocity <= 64 ? 40 : velocity <= 96 ? 76 : 108;
  if (id === 'vsco_horn_stac' || (id === 'vsco_horn' && pitch < 59 && pitch !== 48))
    return velocity <= 41 ? 40 : velocity <= 83 ? 76 : 108;
  return velocity <= 62 ? 40 : velocity <= 94 ? 76 : 108;
}

export function keyboardSamples(info) {
  const pitches = roots(info.percussion).filter((p) => info.percussion || (p >= info.low && p <= info.high));
  const slots = dynamics(info.id).flatMap((velocity) => pitches.map((pitch) => ({ pitch, velocity })));
  return bothBows(info.id, slots);
}

function slot(bank, pitch, velocity) {
  if (bank.drum) {
    if (pitch < 35 || pitch > 81) return;
  } else {
    const lo = Math.max(24, Math.ceil(bank.info.low / 4) * 4);
    const hi = Math.min(96, Math.floor(bank.info.high / 4) * 4);
    pitch = Math.max(lo, Math.min(hi, Math.round(pitch / 4) * 4));
  }
  return { pitch, velocity: bank.legacy ? 96 : layer(bank.id, pitch, velocity) };
}

// A score needs only the attacks it actually plays. Group by resolved patch
// so shared instruments and per-note articulations each take a single request.
function playedKeys(tracks, voiceId) {
  const instruments = new Map();
  for (const t of tracks)
    for (const note of t.notes) {
      const id = voiceId(t, note);
      if (!instruments.has(id)) instruments.set(id, []);
      const { velocity } = attack(note.articulation ?? t.articulation, note.velocity, note.length);
      instruments.get(id).push({ pitch: note.pitch, velocity });
    }
  return instruments;
}

// Time to the nearest sounding note, including held notes at a seek point
// and notes at the start of a possible next pass.
function firstSound(score, track, offset) {
  if (track.clips.length) return 0;
  const clock = scoreClock(score);
  const now = clock.seconds(offset);
  let next = Infinity;
  for (const n of track.notes) {
    const start = clock.seconds(n.start);
    if (n.start >= offset) next = Math.min(next, start - now);
    else {
      const held = attack(n.articulation ?? track.articulation, n.velocity, n.length).length;
      if (n.start + held > offset) return 0;
      next = Math.min(next, clock.duration - now + start);
    }
  }
  return next;
}

async function warm(jobs) {
  const worker = async () => {
    while (jobs.length) await jobs.shift()();
  };
  await Promise.all([worker(), worker()]);
}

// Compact banks always come from composer_audio._wav. Read its fixed mono
// PCM16 layout directly into each root at 22.05 kHz instead of materializing
// a second full strip resampled to the device rate. User clips use Web Audio.
function unpack(ctx, bank, bytes, slots, wanted) {
  const pcm = new DataView(bytes);
  const hz = 22050;
  if (
    bytes.byteLength !== 44 + slots.length * 4 * hz ||
    pcm.getUint32(0) !== 0x52494646 || // RIFF
    pcm.getUint32(8) !== 0x57415645 || // WAVE
    pcm.getUint32(12) !== 0x666d7420 || // fmt
    pcm.getUint32(16, true) !== 16 ||
    pcm.getUint16(20, true) !== 1 ||
    pcm.getUint16(22, true) !== 1 ||
    pcm.getUint32(24, true) !== hz ||
    pcm.getUint16(34, true) !== 16 ||
    pcm.getUint32(36) !== 0x64617461 || // data
    pcm.getUint32(40, true) !== bytes.byteLength - 44
  )
    throw Error('Invalid keyboard bank.');
  const end = Math.round((bank.drum ? 1.89 : 1.38) * hz),
    begin = Math.round(0.72 * hz),
    fade = Math.round(0.09 * hz);
  for (const [i, pair] of slots.entries()) {
    if (wanted && !wanted.has(sampleNumber(pair))) continue;
    const root = ctx.createBuffer(1, end, hz);
    const samples = root.getChannelData(0);
    const offset = 44 + i * 4 * hz;
    for (let j = 0; j < end; j++) samples[j] = pcm.getInt16(offset + 2 * j, true) / 32768;
    if (!bank.drum)
      for (let j = 0; j < fade; j++) {
        const w = 0.5 - 0.5 * Math.cos((Math.PI * j) / fade);
        samples[end - fade + j] = samples[end - fade + j] * (1 - w) + samples[begin - fade + j] * w;
      }
    const alternate = pairedBows(bank.id) && i % 2 === 1;
    (alternate ? bank.alternates : bank.roots).set(sampleNumber(pair), root);
  }
}

export function soundLibrary({ api, audio, info }) {
  function voiceId(track, note) {
    const gesture = note?.articulation ?? track.articulation;
    const choice = info(track.instrument)?.articulations?.find((a) => a.id === gesture);
    return choice?.instrument ?? track.instrument;
  }
  let generation = 0;
  const decoded = new Map(),
    privateWavs = new Map();
  let wanted = new Set();
  function evictPreviews() {
    const extras = [...decoded.keys()].filter((id) => !wanted.has(id));
    for (const id of extras.slice(0, -6)) decoded.delete(id);
  }
  const memo = (map, key, fetcher) => {
    const ticket = generation;
    if (!map.has(key))
      map.set(
        key,
        fetcher()
          .then((value) => {
            if (ticket !== generation) throw new DOMException('Session ended', 'AbortError');
            return value;
          })
          .catch((e) => {
            if (ticket === generation) map.delete(key);
            throw e;
          }),
      );
    return map.get(key);
  };
  const decode = async (blob) => audio().decodeAudioData(await blob.arrayBuffer());
  async function cached(id, cache) {
    try {
      return await globalThis.caches?.match(cacheKey(id), { cacheName: cache });
    } catch {
      return undefined;
    }
  }
  const fetchStrip = (instrument, samples) => api('bank', { instrument, samples, compact: true });
  async function fill(bank, slots) {
    const ticket = generation;
    const { id } = bank;
    // A saved bank may have been added after the first preview. Expand
    // just the new keys, even when the entire strip is available offline.
    let blob,
      wanted,
      legacy = false;
    const hit = await cached(id, cacheName);
    if (hit) {
      const all = keyboardSamples(bank.info);
      if (hit.headers.get('X-Composer-Keys') === all.map(sampleNumber).join(',')) {
        wanted = new Set(slots.map(sampleNumber));
        slots = all;
        blob = await hit.blob();
      }
    }
    if (!blob) {
      try {
        slots = bothBows(id, slots);
        blob = await fetchStrip(id, slots);
      } catch (e) {
        const old = await cached(id, legacyCache);
        if (!old) throw e;
        slots = roots(bank.drum).map((pitch) => ({ pitch, velocity: 96 }));
        blob = await old.blob();
        legacy = true;
      }
    }
    const strip = await blob.arrayBuffer();
    if (ticket !== generation) throw new DOMException('Session ended', 'AbortError');
    unpack(audio(), bank, strip, slots, wanted);
    bank.legacy = legacy;
  }
  async function keys(id, notes) {
    const details = info(id);
    if (!details || !Number.isFinite(details.low) || !Number.isFinite(details.high))
      throw Error('Install a sample bank or choose an available instrument for playback. MIDI editing still works.');
    const bank = decoded.get(id) || {
      id,
      drum: details.percussion,
      info: details,
      roots: new Map(),
      alternates: new Map(),
      lastBow: new Set(),
    };
    decoded.delete(id);
    decoded.set(id, bank);
    evictPreviews();
    const requested = notes ?? keyboardSamples(details);
    // Simultaneous keyboard and transport warmups can overlap. Recheck after
    // the first request so the next fetch contains only the still-missing slots.
    while (true) {
      const missing = new Map();
      for (const note of requested) {
        const pair = slot(bank, note.pitch, note.velocity);
        if (pair && !bank.roots.has(sampleNumber(pair))) missing.set(sampleNumber(pair), pair);
      }
      if (!missing.size) return bank;
      if (bank.loading) {
        await bank.loading;
        continue;
      }
      bank.loading = fill(bank, [...missing.values()]).finally(() => {
        bank.loading = null;
      });
      await bank.loading;
    }
  }

  const clipKey = (c) =>
    Object.keys(c.processing || {}).length
      ? JSON.stringify([c.take_id, c.offset_ms, c.duration_ms, c.processing])
      : c.take_id;
  const source = (id) => memo(privateWavs, id, async () => decode(await api('source', { take_id: id })));
  // Prepare only the edited segment. The channel applies its own gain once.
  const clipBuffer = (c) =>
    clipKey(c) === c.take_id
      ? source(c.take_id)
      : memo(privateWavs, clipKey(c), async () =>
          decode(await api('preview_clip', { clip: { ...c, gain_db: 0 } })),
        );
  return {
    keys,
    keyboard(id, first) {
      if (first === undefined) return keys(id);
      // Without a connected MIDI keyboard only two octaves are playable
      // at once. Keep those responsive and fill new octaves on demand.
      const notes = dynamics(id).flatMap((velocity) =>
        Array.from({ length: 25 }, (_, i) => ({ pitch: first + i, velocity })),
      );
      return keys(id, notes);
    },
    voiceId,
    source,
    clipBuffer,
    async download(id, retain) {
      if (!globalThis.caches) throw Error('This browser cannot keep samples offline.');
      const ticket = generation;
      const store = await caches.open(cacheName);
      if (retain) {
        const samples = keyboardSamples(info(id));
        const blob = await fetchStrip(id, samples);
        if (ticket !== generation) throw new DOMException('Session ended', 'AbortError');
        const headers = {
          'content-type': 'audio/wav',
          'X-Composer-Keys': samples.map(sampleNumber).join(','),
        };
        await store.put(cacheKey(id), new Response(blob, { headers }));
        const bank = decoded.get(id);
        if (bank?.legacy) {
          const bytes = await blob.arrayBuffer();
          if (ticket !== generation) throw new DOMException('Session ended', 'AbortError');
          unpack(audio(), bank, bytes, samples);
          bank.legacy = false;
        }
      } else await store.delete(cacheKey(id));
      if (await caches.has(legacyCache)) await (await caches.open(legacyCache)).delete(cacheKey(id));
    },
    async prepare(score, progress, offset) {
      // Keep the entire score ready for recording. In larger arrangements
      // the scheduler can load later entrances during the opening passage.
      const early = score.tracks.filter(
        (t) => offset == null || score.tracks.length < 8 || firstSound(score, t, offset) <= 8,
      );
      const instruments = playedKeys(early, voiceId);
      const clips = new Map();
      for (const t of score.tracks) for (const c of t.clips) clips.set(clipKey(c), c);
      const jobs = [
        ...Array.from(
          instruments,
          ([id, notes]) =>
            () =>
              keys(id, notes),
        ),
        ...Array.from(clips.values(), (c) => () => clipBuffer(c)),
      ];
      const total = jobs.length,
        ticket = generation;
      let finished = 0;
      await warm(
        jobs.map((job) => async () => {
          if (ticket !== generation) return;
          await job();
          progress?.(++finished, total);
        }),
      );
    },
    trim(score) {
      wanted = new Set();
      for (const t of score.tracks) {
        wanted.add(voiceId(t));
        for (const note of t.notes) wanted.add(voiceId(t, note));
      }
      const sources = new Set(score.tracks.flatMap((t) => t.clips.flatMap((c) => [clipKey(c), c.take_id])));
      for (const id of privateWavs.keys()) if (!sources.has(id)) privateWavs.delete(id);
      evictPreviews();
    },
    clear() {
      generation++;
      wanted.clear();
      decoded.clear();
      privateWavs.clear();
    },
  };
}

export function keyVoice(ctx, bank, n, velocity, to, at = ctx.currentTime, elapsed = 0) {
  const pair = slot(bank, n, velocity);
  const code = pair && sampleNumber(pair);
  let buffer = pair && bank.roots.get(code);
  if (!buffer) return;
  if (bank.alternates?.has(code)) {
    if (bank.lastBow.delete(code)) buffer = bank.alternates.get(code);
    else bank.lastBow.add(code);
  }
  const rate = bank.drum ? 1 : 2 ** ((n - pair.pitch) / 12);
  const source = ctx.createBufferSource(),
    level = ctx.createGain();
  source.buffer = buffer;
  source.playbackRate.value = rate;
  source.loop = !bank.drum;
  source.loopStart = 0.72;
  source.loopEnd = buffer.duration;
  const offset = elapsed * rate;
  if (bank.drum && offset >= source.buffer.duration) return;
  const decay = /piano|salamander|pluck|harp|guitar|vibes|marimba|bass|plucked|pizz|bells|nylon|timpani/.test(
    bank.id,
  );
  // The sampler already played the layer at its own dynamic. Scale only
  // the remaining distance from that velocity, never the full attack twice.
  const power = bank.id.startsWith('iowa_') ? 1.48 : 2;
  const amp = bank.legacy ? Math.min(1.6, (velocity / 96) ** 1.4) : (velocity / pair.velocity) ** power;
  level.gain.setValueAtTime(amp * Math.exp(-Math.max(0, elapsed - 1.15) * (decay ? 0.46 : 0)), at);
  if (decay && !bank.drum) level.gain.setTargetAtTime(0.00001, at + Math.max(0, 1.15 - elapsed), 2.18);
  const expression = ctx.createGain();
  source.connect(level).connect(expression).connect(to);
  let oscillator, depth;
  function modulation() {
    if (!depth) {
      depth = ctx.createGain();
      depth.gain.value = 0;
      oscillator = ctx.createOscillator();
      oscillator.frequency.value = 5.5;
      oscillator.connect(depth).connect(source.detune);
      oscillator.start(at);
      source.addEventListener('ended', () => oscillator.stop(), { once: true });
    }
    return depth.gain;
  }
  source.start(at, offset < source.loopEnd ? offset : 0.72 + ((offset - 0.72) % (source.loopEnd - 0.72)));
  return {
    source,
    level,
    control(lane) {
      if (lane === 'expression') return expression.gain;
      return lane === 'pitch_bend' ? source.detune : modulation();
    },
    release(time = ctx.currentTime, force = false) {
      if (bank.drum && !force) return;
      const ramp = force ? 0.008 : 0.038;
      if (level.gain.cancelAndHoldAtTime) level.gain.cancelAndHoldAtTime(time);
      else level.gain.cancelScheduledValues(time);
      level.gain.setTargetAtTime(0, time, ramp);
      source.stop(time + ramp * 6);
    },
  };
}
function peakMeter(ctx) {
  const analyser = ctx.createAnalyser();
  analyser.fftSize = 1024;
  const samples = new Float32Array(analyser.fftSize);
  let level = 0;
  return {
    node: analyser,
    read() {
      analyser.getFloatTimeDomainData(samples);
      level *= 0.86;
      for (const value of samples) level = Math.max(level, Math.abs(value));
      return Math.max(0, 1 + Math.log10(Math.max(level, 1e-5)) / 3);
    },
  };
}
function roomResponse(ctx) {
  const buffer = ctx.createBuffer(2, Math.round(ctx.sampleRate * 0.78), ctx.sampleRate);
  let n = 1957;
  for (let c = 0; c < 2; c++) {
    const lane = buffer.getChannelData(c);
    for (let i = 540; i < lane.length; i++) {
      n = (Math.imul(n, 1664525) + 1013904223) >>> 0;
      lane[i] = (n / 2147483648 - 1) * Math.exp((-7 * i) / ctx.sampleRate) * 0.025;
    }
  }
  return buffer;
}

function channel(ctx, room) {
  const input = ctx.createGain(),
    out = peakMeter(ctx),
    fader = ctx.createGain(),
    automated = ctx.createGain();
  const low = ctx.createBiquadFilter(),
    mid = ctx.createBiquadFilter(),
    high = ctx.createBiquadFilter();
  low.type = 'lowshelf';
  low.frequency.value = 180;
  mid.type = 'peaking';
  mid.frequency.value = 960;
  mid.Q.value = 0.43;
  high.type = 'highshelf';
  high.frequency.value = 5000;
  const pan = ctx.createStereoPanner(),
    dry = ctx.createGain(),
    fx = ctx.createGain(),
    sum = ctx.createGain();
  input.connect(low).connect(mid).connect(high).connect(dry).connect(sum);
  high.connect(fx);
  sum.connect(automated).connect(pan).connect(fader).connect(out.node);
  const move = (p, v) => {
    p.setTargetAtTime(v, ctx.currentTime, 0.008);
  };
  let reverb,
    delay,
    convolver,
    roomLevel = 0,
    active = false;
  // A native convolver is relatively large. Allocate it on the first
  // scheduled entrance (or keyboard input), not when creating silent tracks.
  function ensureRoom() {
    if (!active || !roomLevel || reverb) return;
    convolver = ctx.createConvolver();
    convolver.normalize = false;
    convolver.buffer = room;
    reverb = ctx.createGain();
    reverb.gain.value = roomLevel;
    fx.connect(convolver).connect(reverb).connect(sum);
  }
  const links = new Map();
  return {
    get input() {
      active = true;
      ensureRoom();
      return input;
    },
    out,
    automated,
    links,
    update(t, enabled, bpm) {
      move(fader.gain, enabled ? db(t.gain_db) : 0);
      move(pan.pan, t.pan / 100);
      move(dry.gain, t.wet_only ? 0 : 1);
      for (const [filter, k] of [
        [low, 'low_db'],
        [mid, 'mid_db'],
        [high, 'high_db'],
      ])
        move(filter.gain, t[k]);
      roomLevel = t.reverb * 0.008;
      ensureRoom();
      if (reverb) move(reverb.gain, roomLevel);
      if (t.delay && !delay) {
        delay = ctx.createGain();
        delay.gain.value = 0;
        for (let i = 1; i <= 4; i++) {
          const tap = ctx.createDelay(7),
            gain = ctx.createGain();
          tap.delayTime.value = (i * 45) / bpm;
          gain.gain.value = 0.53 ** i;
          high.connect(tap).connect(gain).connect(delay);
        }
        delay.connect(fx);
        delay.connect(sum);
      }
      if (delay) move(delay.gain, t.delay / 100);
    },
    route(paths) {
      for (const [id, link] of links)
        if (!paths.has(id) || paths.get(id)[0] !== link.target) {
          out.node.disconnect(link.gain);
          link.gain.disconnect();
          links.delete(id);
        }
      for (const [id, [target, level]] of paths) {
        if (!links.has(id)) {
          const gain = ctx.createGain();
          gain.gain.value = level;
          out.node.connect(gain).connect(target);
          links.set(id, { gain, target });
        } else move(links.get(id).gain.gain, level);
      }
    },
    retire() {
      if (convolver) {
        fx.disconnect(convolver);
        convolver.disconnect();
        convolver.buffer = null;
      }
      out.node.disconnect();
      input.disconnect();
      links.clear();
    },
  };
}

function envelope(ctx, strip, points, score, time, base) {
  const g = strip.automated.gain;
  const now = Math.max(ctx.currentTime, time),
    offset = now - base;
  g.cancelScheduledValues(now);
  if (!points.length) {
    g.setValueAtTime(1, now);
    return;
  }
  points = scoreClock(score).curve(points, 'db');
  let prev = points[0],
    next = points.find((p) => seconds(score, p.tick) > offset);
  for (const pt of points) if (seconds(score, pt.tick) <= offset) prev = pt;
  const t = seconds(score, prev.tick);
  const value =
    !next || prev === next
      ? prev.db
      : prev.db + ((next.db - prev.db) * (offset - t)) / (seconds(score, next.tick) - t);
  g.setValueAtTime(db(value), now);
  for (const pt of points) {
    const at = base + seconds(score, pt.tick);
    if (at > now) g.exponentialRampToValueAtTime(db(pt.db), at);
  }
}
function clipVoice(ctx, buffer, clip, to, at, elapsed, until) {
  const source = ctx.createBufferSource(),
    level = ctx.createGain();
  source.buffer = buffer;
  source.connect(level).connect(to);
  const end = at + until;
  const gain = db(clip.gain_db),
    fade = Math.min(0.004, until / 2);
  level.gain.setValueAtTime(0, at);
  level.gain.linearRampToValueAtTime(gain, at + fade);
  level.gain.setValueAtTime(gain, end - fade);
  level.gain.linearRampToValueAtTime(0, end);
  source.start(at, (Object.keys(clip.processing || {}).length ? 0 : clip.offset_ms / 1000) + elapsed, until);
  return {
    source,
    release(time) {
      level.gain.cancelScheduledValues(time);
      level.gain.setTargetAtTime(0, time, 0.005);
      source.stop(time + 0.03);
    },
  };
}

// Mix, timing and voices have separate lifetimes. A fader edit never restarts a note.
export const controlScale = { expression: 1 / 127, pitch_bend: 1, modulation: 35 / 127 };

// Start partway through a gesture when seeking or replacing a playing lane.
function perform(voice, track, score, origin, at, until) {
  for (const [name, normal] of Object.entries(controlScale)) {
    const points = track[name];
    if (!points?.length) continue;
    const scale = name === 'expression' ? normal : normal * track.wheel;
    const param = voice.control(name);
    const start = scoreClock(score).tick(at - origin);
    let left = 0,
      right = points.length;
    while (left < right) {
      const mid = (left + right) >> 1;
      if (points[mid].tick <= start) left = mid + 1;
      else right = mid;
    }
    const previous = points[Math.max(0, left - 1)],
      next = points[left];
    const value =
      !left || !next
        ? previous.value
        : previous.value +
          ((next.value - previous.value) * (start - previous.tick)) / (next.tick - previous.tick);
    param.setValueAtTime(scale * value, at);
    for (let i = left; i < points.length; i++) {
      const time = origin + seconds(score, points[i].tick);
      param.linearRampToValueAtTime(scale * points[i].value, time);
      if (time >= until) break;
    }
  }
}

export function liveSession(ctx, library, clock, fail) {
  const master = ctx.createGain(),
    meter = peakMeter(ctx),
    room = roomResponse(ctx);
  const ceiling = ctx.createGain(),
    limiter = ctx.createWaveShaper();
  limiter.curve = new Float32Array([-1, 0, 1]);
  master.connect(limiter).connect(ceiling).connect(meter.node).connect(ctx.destination);
  const tracks = new Map(),
    buses = new Map(),
    lanes = new Map();
  let score,
    timer,
    disposed = false;
  const base = () => clock.at - seconds(score, clock.offset);
  const stopLane = (lane) => {
    lane.cancelled = true;
    for (const voice of lane.playing.values()) voice.release(ctx.currentTime, true);
    lane.playing.clear();
  };
  function schedule() {
    if (disposed) return;
    const now = ctx.currentTime;
    // Leave enough scheduled audio for a busy orchestral score to survive
    // a long main-thread frame. Lane edits still cancel pending voices.
    const until = now + (document.hidden ? 1.5 : score.tracks.length >= 8 ? 0.5 : 0.16);
    const span = duration(score);
    for (const [id, lane] of lanes) {
      if (!lane.ready) continue;
      const strip = tracks.get(id);
      const first = Math.max(0, Math.floor((now - base()) / span));
      const last = clock.loop ? Math.floor((until - base()) / span) : 0;
      if (!clock.loop && first > 0) continue;
      for (let pass = Math.max(first, lane.pass); pass <= last; pass++) {
        const start = base() + span * pass;
        const minTime = pass === 0 ? clock.at : start;
        if (lane.pass !== pass) {
          lane.pass = pass;
          lane.index = 0;
          envelope(ctx, strip, lane.automation, score, minTime, start);
        }
        while (lane.index < lane.events.length) {
          const e = lane.events[lane.index];
          const onset = start + e.begin;
          if (onset > until) break;
          const key = pass + ':' + lane.index++;
          const at = Math.max(onset, minTime, now);
          const remain = Math.min(e.end, span) + start - at;
          if (remain <= 0) continue;
          let voice;
          if (e.clip) voice = clipVoice(ctx, e.buffer, e.clip, strip.input, at, at - onset, remain);
          else {
            voice = keyVoice(ctx, e.bank, e.note.pitch, e.velocity, strip.input, at, at - onset);
            if (voice) perform(voice, lane.gestures, score, start, at, at + remain);
            voice?.release(at + remain);
          }
          if (voice) {
            lane.playing.set(key, voice);
            voice.source.onended = () => lane.playing.delete(key);
          }
        }
      }
    }
  }
  async function loadLane(track, lane) {
    const notes = track.notes.slice().sort((a, b) => b.start - a.start);
    const next = new Map();
    const banks = new Map();
    for (const [id, requests] of playedKeys([track], library.voiceId)) {
      banks.set(id, await library.keys(id, requests));
      if (disposed || lane.cancelled) return;
    }
    for (const n of notes) {
      const id = library.voiceId(track, n);
      const { length, velocity } = attack(n.articulation ?? track.articulation, n.velocity, n.length);
      let stop = Math.min(n.start + length, next.get(n.pitch) ?? Infinity);
      next.set(n.pitch, n.start);
      if (track.id === clock.punch?.id && n.start < clock.punch.end) {
        if (n.start >= clock.punch.start) continue;
        stop = Math.min(stop, clock.punch.start);
      }
      if (stop > n.start)
        lane.events.push({
          note: n,
          velocity,
          bank: banks.get(id),
          begin: seconds(score, n.start),
          end: seconds(score, stop),
        });
    }
    for (const clip of track.clips) {
      const begin = seconds(score, clip.start);
      const buffer = await library.clipBuffer(clip);
      lane.events.push({ clip, buffer, begin, end: begin + clip.duration_ms / 1000 });
    }
    if (disposed || lane.cancelled) return;
    lane.events.sort((a, b) => a.begin - b.begin);
    lane.ready = true;
    schedule();
  }
  function update(next) {
    if (disposed) return;
    score = next;
    master.gain.setTargetAtTime(db(score.master_db - score.ceiling_db), ctx.currentTime, 0.008);
    ceiling.gain.setTargetAtTime(db(score.ceiling_db), ctx.currentTime, 0.008);
    const solo = score.tracks.some((t) => t.solo),
      busSolo = score.buses?.some((b) => b.solo);
    for (const [id, strip] of buses)
      if (!score.buses?.some((b) => b.id === id)) {
        strip.retire();
        buses.delete(id);
      }
    for (const b of score.buses || []) {
      if (!buses.has(b.id)) buses.set(b.id, channel(ctx, room));
      const strip = buses.get(b.id);
      strip.update(b, !b.mute && (!busSolo || b.solo), score.bpm);
      strip.route(new Map([['master', [master, 1]]]));
    }
    for (const [id, strip] of tracks)
      if (!score.tracks.some((t) => t.id === id)) {
        stopLane(lanes.get(id));
        lanes.delete(id);
        strip.retire();
        tracks.delete(id);
      }
    const queue = [];
    for (const t of score.tracks) {
      if (!tracks.has(t.id)) tracks.set(t.id, channel(ctx, room));
      const strip = tracks.get(t.id);
      strip.update(t, !t.mute && (!solo || t.solo), score.bpm);
      const paths = new Map();
      if (t.output && t.output !== 'master') paths.set(t.output, [buses.get(t.output).input, 1]);
      else if (!busSolo) paths.set('master', [master, 1]);
      for (const s of t.sends || []) paths.set(s.bus_id, [buses.get(s.bus_id).input, s.level / 100]);
      strip.route(paths);
      const signature = JSON.stringify([
        t.instrument,
        t.articulation,
        t.pitch_mode,
        t.expression,
        t.modulation,
        t.pitch_bend,
        t.notes,
        t.clips,
        score.bpm,
        score.bars,
        score.beats,
        score.unit,
        score.conductor,
      ]);
      const previous = lanes.get(t.id);
      if (previous?.signature === signature) {
        if (JSON.stringify(previous.automation) !== JSON.stringify(t.automation)) {
          previous.automation = t.automation;
          envelope(
            ctx,
            strip,
            t.automation,
            score,
            ctx.currentTime,
            base() + duration(score) * Math.max(previous.pass, 0),
          );
        }
        continue;
      }
      if (previous) stopLane(previous);
      const legacy = ['bigcat_cello', 'bigcat_plucked'].includes(t.instrument) && t.pitch_mode !== 'cents';
      const gestures = { wheel: legacy ? 6 : 1 };
      for (const key of Object.keys(controlScale)) {
        if (t[key]?.length) gestures[key] = scoreClock(score).curve(t[key], 'value');
      }
      const lane = {
        gestures,
        events: [],
        playing: new Map(),
        automation: t.automation,
        signature,
        pass: -1,
      };
      lanes.set(t.id, lane);
      queue.push({ track: t, lane, due: firstSound(score, t, clock.offset) });
    }
    // Bound background decoding, prioritizing tracks in musical order.
    queue.sort((a, b) => a.due - b.due);
    void warm(
      queue.map(({ track, lane }) => async () => {
        if (disposed || lane.cancelled) return;
        try {
          await loadLane(track, lane);
        } catch (err) {
          if (!disposed && !lane.cancelled) fail(err);
        }
      }),
    );
  }
  return {
    start(initial) {
      update(initial);
      timer = setInterval(schedule, 30);
      document.addEventListener('visibilitychange', schedule);
    },
    update,
    input: (id) => tracks.get(id)?.input,
    read(root) {
      root.getElementById('vu').value = meter.read();
      for (const el of root.querySelectorAll('[data-meter]')) {
        const strip = (el.dataset.bus ? buses : tracks).get(el.dataset.meter);
        el.value = strip?.out.read() ?? 0;
      }
    },
    stop() {
      disposed = true;
      clearInterval(timer);
      document.removeEventListener('visibilitychange', schedule);
      for (const lane of lanes.values()) stopLane(lane);
      meter.node.disconnect();
      for (const strip of [...tracks.values(), ...buses.values()]) strip.retire();
    },
  };
}
