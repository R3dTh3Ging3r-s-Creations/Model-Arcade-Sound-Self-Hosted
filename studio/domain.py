"""Validate local generation recipes and describe engine capabilities."""

import hashlib
import io
import json
import math
import struct
import wave
from dataclasses import asdict, dataclass

from . import stable_open_small_profile as small_open
from .ace_duration import ACE_BASE_MODEL, ACE_BPM, ACE_DURATIONS, ACE_FIXED_MUSIC, ACE_MODEL, ACE_MODELS, ACE_SFT_MODEL, ACE_XL_MODEL, ACE_XL_Q6_MODEL, ACE_SFT_Q8_MODEL, ACE_XL_VARIANTS, accepts_bpm, accepts_duration, accepts_seed, duration_lengths, music_modes
from .song_profiles import SONG_PROFILES
from . import stable_medium_sfx as medium_sfx
from .stable_open_job_contract import (Recipe as StableOpenRecipe, STABLE_OPEN_MODEL,
    MAX_DURATION_STUDY_SECONDS, PRIVATE_BASE_SECONDS)
from .sfx_master import (INLINE_SECONDS, MAX_SFX_SECONDS, SMALL_SFX_MODEL,
                         STABLE_OPEN_AMBIENCE_MAX, STABLE_OPEN_AMBIENCE_PROBE, is_long_sfx)

from .small_music_24 import DEFAULT_SECONDS as SMALL_MUSIC_24_DEFAULT, DURATIONS as SMALL_MUSIC_24_DURATIONS, MODEL as SMALL_MUSIC_24_MODEL, SECONDS as SMALL_MUSIC_24_SECONDS

MODEL = "fixture"
WOOSH_MODEL = "woosh-dflow-cpu"
LOCAL_MODELS = {
    "small-sfx-cpu": ("sfx", ("one-shot", "ambience"), "Stable Audio 3 Small-SFX"),
    "small-music-cpu": ("music", ("instrumental",), "Stable Audio 3 Small-Music"),
}
SAMPLE_RATE = 24_000
DURATION_MIN = 1
DURATION_MAX = 10
MODES = {
    "music": ("instrumental",),
    "sfx": ("one-shot", "ambience", "loop"),
}
FIELDS = {"kind", "prompt", "model", "duration", "mode", "lyrics", "seed", "negative_prompt", "bpm"}


@dataclass(frozen=True)
class Recipe:
    kind: str
    prompt: str
    model: str
    duration: int
    mode: str
    lyrics: str | None


def capabilities(*, local_cpu=False, ace_cpu=False, ace_xl_gpu=False, ace_sft_gpu=False, ace_base_gpu=False, ace_xl_q6_gpu=False, ace_sft_q8_gpu=False, song_models=(), stable_open_private=False,
                 stable_open_private_max=PRIVATE_BASE_SECONDS, stable_open_ambience_preview=False, stable_open_ambience_range=False, woosh=False, small_music_24=False, stable_open_small=False, stable_medium_sfx=False) -> dict:
    from .local_renderer import label, device_label
    models = [{
        "id": MODEL,
        "label": label(),
        "fixture_only": False,
        "device": device_label(),
        "seed_max": 2147483647,
        "duration_seconds": {"min": DURATION_MIN, "max": DURATION_MAX, "default": 2},
        "modes": {kind: list(modes) for kind, modes in MODES.items()},
    }]
    if local_cpu:
        models.extend({
            "id": model, "label": label + " (private CPU test)", "fixture_only": False,
            "device": "cpu", "preview_only": True,
            "duration_seconds": {"min": 3, "max": MAX_SFX_SECONDS if model == SMALL_SFX_MODEL else INLINE_SECONDS, "default": 3},
            "modes": {kind: list(modes)},
            **({"mode_duration_max": {"one-shot": INLINE_SECONDS, "ambience": MAX_SFX_SECONDS},
                "negative_prompt_max_seconds": INLINE_SECONDS}
               if model == SMALL_SFX_MODEL else {}),
        } for model, (kind, modes, label) in LOCAL_MODELS.items())
    if local_cpu and small_music_24:
        models.append({"id": SMALL_MUSIC_24_MODEL,
                       "label": "Stable Audio 3 Small-Music · duration study (private CPU)",
                       "fixture_only": False, "device": "cpu", "preview_only": True,
                       "duration_seconds": {"min": SMALL_MUSIC_24_DURATIONS[0], "max": SMALL_MUSIC_24_SECONDS,
                                            "default": SMALL_MUSIC_24_DEFAULT},
                       "modes": {"music": ["instrumental"]}})
    for enabled, model, label, device in (
            (ace_cpu, ACE_MODEL, "ACE-Step 1.5 Turbo (private CPU test)", "cpu"),
            (ace_xl_gpu, ACE_XL_MODEL, "ACE-Step 1.5 XL Turbo (private GPU test)", "gpu"),
            (ace_sft_gpu, ACE_SFT_MODEL, "ACE-Step 1.5 SFT (private GPU test)", "gpu"),
            (ace_base_gpu, ACE_BASE_MODEL, "ACE-Step 1.5 Base (private GPU test)", "gpu"),
            (ace_xl_q6_gpu, ACE_XL_Q6_MODEL, "ACE-Step 1.5 XL Turbo · Q6", "gpu"),
            (ace_sft_q8_gpu, ACE_SFT_Q8_MODEL, "ACE-Step 1.5 SFT · Q8", "gpu"),
    ):
        if enabled:
            lengths=ACE_DURATIONS[model]
            duration={"min":lengths[0],"max":lengths[-1],"default":30}
            mode_durations = {
                mode: {"min": allowed[0], "max": allowed[-1], "default": 30}
                for mode in music_modes(model)
                if (allowed := duration_lengths(model, mode)) != lengths
            }
            models.append({"id":model,"label":label,
                           "fixture_only":False,"device":device,"preview_only":True,
                           "duration_seconds":duration, "fixed_music": {k:v for k,v in ACE_FIXED_MUSIC.items() if k != "bpm"},
                           "bpm_target": dict(ACE_BPM),
                           "modes":{"music":list(music_modes(model))},
                           **({"mode_duration_seconds": mode_durations} if mode_durations else {}),
                           **({"seed_variation": True} if model in ACE_XL_VARIANTS else {})})
    models.extend(profile.card(model) for model, profile in SONG_PROFILES.items() if model in song_models)
    _check_study_cap(stable_open_private, stable_open_private_max)
    if stable_open_private:
        models.append({
            "id": STABLE_OPEN_MODEL, "label": "Stable Audio Open 1.0 (private GPU test)",
            "fixture_only": False, "device": "gpu", "preview_only": True,
            "duration_seconds": {"min": PRIVATE_BASE_SECONDS, "max": stable_open_private_max,
                                 "default": PRIVATE_BASE_SECONDS},
            "modes": {"sfx": ["one-shot", "ambience"] if stable_open_ambience_preview else ["one-shot"]},
            **({"mode_duration_seconds": {"ambience": {
                "min": PRIVATE_BASE_SECONDS if stable_open_ambience_range else STABLE_OPEN_AMBIENCE_PROBE,
                "max": STABLE_OPEN_AMBIENCE_MAX if stable_open_ambience_range else STABLE_OPEN_AMBIENCE_PROBE,
                "default": STABLE_OPEN_AMBIENCE_PROBE,
            }}} if stable_open_ambience_preview else {}),
        })
    if stable_medium_sfx is True:
        models.append(medium_sfx.card())
    if woosh:
        models.append({"id":WOOSH_MODEL,"label":"Sony Woosh DFlow (private CPU preview)",
                       "fixture_only":False,"preview_only":True,"device":"cpu",
                       "duration_seconds":{"min":5,"max":5,"default":5},
                       "modes":{"sfx":["one-shot"]},"prompt_max_length":500})
    if stable_open_small is True:
        models.append(small_open.card())
    return {"models": models}


def _check_study_cap(enabled, cap):
    if (type(cap) is not int or not PRIVATE_BASE_SECONDS <= cap <= MAX_DURATION_STUDY_SECONDS
            or (not enabled and cap != PRIVATE_BASE_SECONDS)):
        raise ValueError("Invalid private Stable Audio Open duration study cap")


def _text(value: object, name: str, limit: int) -> str:
    if not isinstance(value, str) or not value.strip() or len(value) > limit:
        raise ValueError(f"{name} must be nonempty text up to {limit} characters")
    return value.strip()


def validate(body: object, *, local_cpu=False, ace_cpu=False, ace_xl_gpu=False, ace_sft_gpu=False, ace_base_gpu=False, ace_xl_q6_gpu=False, ace_sft_q8_gpu=False, song_models=(), stable_open_private=False,
                 stable_open_private_max=PRIVATE_BASE_SECONDS, stable_open_ambience_proof=False, stable_open_ambience_range=False, woosh=False, small_music_24=False, stable_open_small=False, stable_medium_sfx=False) -> dict:
    """Normalize a JSON object before queueing; reject unsupported inputs."""
    if not isinstance(body, dict) or body.keys() - FIELDS:
        raise ValueError("recipe must be an object using supported fields")
    kind = body.get("kind")
    if not isinstance(kind, str) or kind not in MODES:
        raise ValueError("kind must be music or sfx")
    model = body.get("model")
    if not isinstance(model, str):
        raise ValueError("select an available model")
    if "bpm" in body and (kind != "music" or model not in ACE_MODELS or not accepts_bpm(body["bpm"])):
        raise ValueError("Tempo target is available on supported music engines as a whole number from 30 to 300 BPM")
    if "negative_prompt" in body and model != SMALL_SFX_MODEL:
        raise ValueError("Avoid sounds is available only with Small-SFX")
    if model == medium_sfx.MODEL:
        mode = body.get("mode", "one-shot")
        duration = body.get("duration", medium_sfx.DEFAULTS.get(mode) if isinstance(mode, str) else None)
        prompt = _text(body.get("prompt"), "prompt", 1000)
        recipe = asdict(Recipe(kind, prompt, model, duration, mode, None))
        if (stable_medium_sfx is not True or not medium_sfx.is_medium_sfx(recipe)
                or body.get("lyrics") is not None or "seed" in body or not prompt.isprintable()):
            raise ValueError("Medium SFX supports 3–10 seconds for one-shots and 3–120 seconds for ambience when enabled")
        return recipe
    if model == WOOSH_MODEL:
        mode=body.get("mode","one-shot")
        duration=body.get("duration",5)
        prompt=_text(body.get("prompt"),"prompt",500)
        if (not woosh or kind!="sfx" or mode!="one-shot" or type(duration) is not int
                or duration!=5 or body.get("lyrics") is not None or "seed" in body or not prompt.isprintable()):
            raise ValueError("Woosh supports private five-second sound effects only")
        return asdict(Recipe(kind,prompt,model,duration,mode,None))
    if model == small_open.MODEL:
        prompt = _text(body.get("prompt"), "prompt", 512)
        mode = body.get("mode", "one-shot")
        duration = body.get("duration", small_open.DURATIONS["default"])
        seed = body.get("seed", 0)
        recipe = dict(kind=kind, prompt=prompt, model=model, duration=duration,
                      mode=mode, lyrics=None, seed=seed)
        if (stable_open_small is not True or not small_open.is_small_open(recipe)
                or body.get("lyrics") is not None or not prompt.isprintable()
                or type(seed) is not int or not 0 <= seed <= 2**32 - 1):
            raise ValueError("Select an available private short SFX model")
        return recipe
    if model == STABLE_OPEN_MODEL:
        _check_study_cap(stable_open_private, stable_open_private_max)
        mode = body.get("mode", "one-shot")
        if (not stable_open_private or kind != "sfx" or body.get("lyrics") is not None
                or (mode != "one-shot" and (mode != "ambience" or stable_open_ambience_proof is not True))):
            raise ValueError("Select an available sound effects model")
        default_seconds = STABLE_OPEN_AMBIENCE_PROBE if mode == "ambience" else PRIVATE_BASE_SECONDS
        stable = StableOpenRecipe(body.get("prompt"), body.get("duration", default_seconds),
                                  body.get("seed", 0), 32)
        if ((mode == "one-shot" and stable.seconds > stable_open_private_max)
                or (mode == "ambience" and not stable_open_ambience_range
                    and stable.seconds != STABLE_OPEN_AMBIENCE_PROBE)):
            raise ValueError("Duration is outside the enabled private study")
        return dict(kind="sfx", prompt=stable.prompt, model=model, duration=stable.seconds,
                    mode=mode, lyrics=None, seed=stable.seed, steps=stable.steps)
    bounds = (DURATION_MIN, DURATION_MAX, 2)
    modes = MODES[kind]
    if model in SONG_PROFILES:
        if model not in song_models or kind != "music":
            raise ValueError("select an available model for this workflow")
        profile = SONG_PROFILES[model]
        modes = (profile.mode,)
        bounds = (profile.durations[0], profile.durations[-1], profile.default_duration)
    elif model in ACE_MODELS:
        enabled = {ACE_MODEL:ace_cpu, ACE_XL_MODEL:ace_xl_gpu, ACE_SFT_MODEL:ace_sft_gpu, ACE_BASE_MODEL:ace_base_gpu, ACE_XL_Q6_MODEL:ace_xl_q6_gpu, ACE_SFT_Q8_MODEL:ace_sft_q8_gpu}[model]
        if not enabled or kind != "music":
            raise ValueError("select an available model for this workflow")
        modes=music_modes(model)
        lengths=ACE_DURATIONS[model]
        bounds=(lengths[0],lengths[-1],30)
    elif model == SMALL_MUSIC_24_MODEL:
        if not local_cpu or not small_music_24 or kind != "music":
            raise ValueError("Select an available model for this workflow")
        modes = ("instrumental",)
        bounds = (SMALL_MUSIC_24_DURATIONS[0], SMALL_MUSIC_24_SECONDS, SMALL_MUSIC_24_DEFAULT)
    elif model != MODEL:
        if not local_cpu or model not in LOCAL_MODELS or LOCAL_MODELS[model][0] != kind:
            raise ValueError("select an available model for this workflow")
        modes = LOCAL_MODELS[model][1]
        bounds = (3, MAX_SFX_SECONDS if model == SMALL_SFX_MODEL else INLINE_SECONDS, 3)
    prompt = _text(body.get("prompt"), "prompt", 1_000 if model in ACE_MODELS or model in SONG_PROFILES else 2_000)
    if model != MODEL and (len(prompt.splitlines()) != 1 or "\x00" in prompt):
        raise ValueError("local model prompt must be one line")
    lo, hi, default = bounds
    duration = body.get("duration", default)
    if type(duration) is not int or not lo <= duration <= hi:
        raise ValueError(f"duration must be an integer from {lo} to {hi} seconds")
    if model in SONG_PROFILES and duration not in SONG_PROFILES[model].durations:
        raise ValueError("Unsupported private song duration")
    mode = body.get("mode", modes[0])
    if mode not in modes:
        raise ValueError(f"unsupported {kind} mode")
    if model in ACE_DURATIONS and not accepts_duration(model, duration, mode):
        raise ValueError("Unsupported private ACE-Step duration for this mode")
    if model == SMALL_SFX_MODEL and duration > INLINE_SECONDS and not is_long_sfx(
            {"kind": kind, "model": model, "duration": duration, "mode": mode}):
        raise ValueError("Only Small-SFX ambience can exceed 10 seconds")
    lyrics = body.get("lyrics")
    if mode == "lyrics":
        lyrics = _text(lyrics, "lyrics", 4_000)
    elif lyrics is not None:
        raise ValueError("lyrics are only available in music lyrics mode")
    if model in ACE_MODELS and any(not char.isprintable() and char not in "\n\t"
                                  for char in prompt+(lyrics or "")):
        raise ValueError("Invalid ACE-Step characters")
    if model in SONG_PROFILES and any(not char.isprintable() and char not in "\n\t"
                                      for char in prompt+(lyrics or "")):
        raise ValueError("Invalid song input characters")
    recipe = asdict(Recipe(kind, prompt, model, duration, mode, lyrics))
    if "negative_prompt" in body:
        negative = _text(body["negative_prompt"], "Avoid sounds", 240)
        if duration > INLINE_SECONDS:
            raise ValueError(f"Avoid sounds is available up to {INLINE_SECONDS} seconds")
        if not negative.isprintable():
            raise ValueError("Avoid sounds must be one line of printable text")
        recipe["negative_prompt"] = negative
    if "bpm" in body and body["bpm"] != ACE_BPM["default"]:
        recipe["bpm"] = body["bpm"]
    if "seed" in body:
        if model == MODEL:
            if type(body["seed"]) is not int or not 0 <= body["seed"] <= 2147483647:
                raise ValueError("Unsupported local seed")
        elif not accepts_seed(model, body["seed"]):
            raise ValueError("Unsupported generation seed")
        recipe["seed"] = body["seed"]
    return recipe


def render(recipe: dict) -> bytes:
    from .local_renderer import render_clip
    return render_clip(validate(recipe))


# Named release controls are applied after the hardware catalog is bound.
# No additional engine, duration or role is granted by these settings.
RENDER_MODELS = frozenset((*ACE_MODELS, *LOCAL_MODELS, SMALL_MUSIC_24_MODEL,
                           *SONG_PROFILES, WOOSH_MODEL, medium_sfx.MODEL)) - {"yue2-3b-gpu"}
MUSIC_FIELDS = {
    "keyscale": [key+" "+scale for scale in ("major", "minor")
                 for key in ("C", "C#", "D", "Eb", "E", "F", "F#", "G", "Ab", "A", "Bb", "B")],
    "timesignature": ["4", "3", "2", "6"],
    "vocal_language": ["en", "es", "fr", "de", "it", "pt", "ja", "ko", "zh", "unknown"],
}


def studio_controls(card):
    model = card["id"]
    if model not in RENDER_MODELS:
        return card
    from .ace_duration import ACE_MAX_SEED
    card = {**card, "seed_max": ACE_MAX_SEED, "seed_variation": True}
    if model in ACE_MODELS:
        card.pop("fixed_music", None)
        card["music_controls"] = MUSIC_FIELDS
    return card


def validate_studio(body, **options):
    """Keep non-retained preview workers on their original seed contracts."""
    if not isinstance(body, dict) or not isinstance(body.get("model"), str):
        raise ValueError("Select a model")
    if body["model"] not in RENDER_MODELS:
        return validate(body, **options)
    from .ace_duration import ACE_MAX_SEED
    core = {k: v for k, v in body.items() if k != "seed" and k not in MUSIC_FIELDS}
    recipe = validate(core, **options)
    if "seed" in body:
        seed = body["seed"]
        if type(seed) is not int or not 0 <= seed <= ACE_MAX_SEED:
            raise ValueError("Expected a whole-number generation seed")
        recipe["seed"] = seed
    for field, values in MUSIC_FIELDS.items():
        if field in body:
            if (recipe["model"] not in ACE_MODELS or body[field] not in values
                    or field == "vocal_language" and recipe["mode"] != "lyrics"):
                raise ValueError("Unsupported music control")
            recipe[field] = body[field]
    return recipe
