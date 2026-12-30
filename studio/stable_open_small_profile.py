"""Default-off, exact-length Stable Audio Open Small SFX profile."""
from .gpu_contention import SharedGpuLockBusy

MODEL = "stable-audio-open-small-private"
RATE = 44100
DURATIONS = {"min": 1, "max": 11, "default": 6}
MODES = ("one-shot", "ambience")


def is_small_open(recipe):
    return (recipe.get("model") == MODEL and recipe.get("kind") == "sfx"
            and recipe.get("mode") in MODES and type(recipe.get("duration")) is int
            and DURATIONS["min"] <= recipe["duration"] <= DURATIONS["max"])


def card():
    return {"id": MODEL, "label": "Stable Audio Open Small (private GPU test)",
            "device": "gpu", "preview_only": True, "fixture_only": False,
            "duration_seconds": DURATIONS.copy(), "modes": {"sfx": list(MODES)},
            "prompt_max_length": 512}


def run_once(store, renderer, *, stopping=lambda: False):
    from .domain import validate

    if stopping():
        return False
    job = store.claim_file_model(model=MODEL)
    if job is None:
        return False
    job_id, attempt = job["id"], job["attempt"]

    def cancelled():
        return stopping() or not store.running(job_id, attempt)

    try:
        request = validate(job["recipe"], stable_open_small=True)
        if not cancelled():
            with renderer(request, cancelled) as source:
                if store.complete_sfx_master(job_id, attempt, source,
                                             pcm24=source.native_pcm24, stopping=cancelled):
                    return True
    except SharedGpuLockBusy:
        if not stopping():
            store.defer_private_gpu(job_id, attempt, model=MODEL)
            return False
    except Exception:
        # Do not expose private prompts or raw model logs.
        pass
    store.fail(job_id, attempt)
    return True
