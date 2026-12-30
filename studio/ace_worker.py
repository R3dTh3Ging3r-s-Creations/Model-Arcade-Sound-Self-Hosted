"""Queue worker for locally supplied ACE-Step builds."""
from struct import iter_unpack
import wave

from .gpu_contention import SharedGpuLockBusy

from .ace_duration import ACE_MODEL, ACE_MODELS, supports_ace_pcm24, RATE, accepts_bpm, accepts_duration, accepts_seed, expected_frames, music_modes


DURATION = 30
FRAMES = DURATION * RATE
_MAX_PROMPT = 1000
_MAX_LYRICS = 4000


def _validate_recipe(recipe, model):
    if (recipe.keys() - {"seed", "bpm"} != {"model","kind","mode","duration","prompt","lyrics"}
            or recipe["model"] != model or recipe["kind"] != "music"
            or recipe["mode"] not in music_modes(model) or not accepts_duration(model, recipe["duration"], recipe["mode"])):
        raise ValueError("Unsupported private ACE-Step profile")
    if "bpm" in recipe and not accepts_bpm(recipe["bpm"]):
        raise ValueError("Unsupported private ACE-Step tempo target")
    if "seed" in recipe and not accepts_seed(model, recipe["seed"]):
        raise ValueError("Unsupported private ACE-Step seed")
    if recipe["mode"] == "instrumental" and recipe["lyrics"] is not None:
        raise ValueError("Instrumental ACE-Step recipes must not contain lyrics")
    fields = (("prompt", _MAX_PROMPT),)
    if recipe["mode"] == "lyrics":
        fields += (("lyrics", _MAX_LYRICS),)
    for label, limit in fields:
        text = recipe[label]
        if (not isinstance(text,str) or not 0 < len(text) <= limit or not text.strip()
                or any(not char.isprintable() and char not in "\n\t" for char in text)):
            raise ValueError("Invalid private ACE-Step input")


def _validate_audio(handle,cancelled,frames=FRAMES):
    handle.seek(0)
    with wave.open(handle,"rb") as wav:
        if (wav.getnchannels(),wav.getsampwidth(),wav.getframerate(),wav.getnframes()) != (2,2,RATE,frames):
            raise ValueError("Invalid private ACE-Step WAV profile")
        remaining=frames
        while remaining:
            if cancelled():
                return False
            count=min(remaining,32_768)
            data=wav.readframes(count)
            if len(data)!=count*4:
                raise ValueError("Incomplete private ACE-Step WAV")
            if any(value in (-32768,32767) for (value,) in iter_unpack("<h",data)):
                raise ValueError("Unexpected full-scale PCM samples")
            remaining-=count
    handle.seek(0)
    return not cancelled()


def run_ace_once(store, renderer, *, model=ACE_MODEL, stopping=lambda:False):
    """Process one trusted ACE job. Never hand it to the existing preview renderer."""
    if stopping():
        return False
    job=store.claim_ace(model=model)
    if job is None:
        return False
    job_id,attempt=job["id"],job["attempt"]
    def cancelled():
        return stopping() or not store.running(job_id,attempt)
    try:
        if not cancelled():
            _validate_recipe(job["recipe"],model)
            with renderer(job["recipe"],cancelled) as source:
                if not cancelled() and _validate_audio(source,cancelled,expected_frames(model,job["recipe"]["duration"])):
                    precision = getattr(source,"native_pcm24",None) if supports_ace_pcm24(model,job["recipe"]["duration"]) else None
                    options = {"pcm24": precision} if precision is not None else {}
                    if store.complete_master(job_id,attempt,source,stopping=cancelled,**options):
                        return True
    except SharedGpuLockBusy:
        if model in ACE_MODELS and not stopping():
            store.defer_private_gpu(job_id, attempt, model=model)
            # Yield to the worker loop's normal 250 ms idle backoff.
            return False
    except Exception:
        # Private recipe contents never enter status responses or runtime logs.
        pass
    store.fail(job_id,attempt)
    return True
