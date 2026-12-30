"""Duration and pre-existing resource buckets for the pinned ACE profiles."""
from types import MappingProxyType

ACE_MODEL = "ace-step-cpu"
ACE_XL_MODEL = "ace-step-xl-gpu"
ACE_SFT_MODEL = "ace-step-sft-gpu"
ACE_BASE_MODEL = "ace-step-base-gpu"
ACE_XL_Q6_MODEL = "ace-step-xl-q6-gpu"
ACE_SFT_Q8_MODEL = "ace-step-sft-q8-gpu"
ACE_XL_VARIANTS = (ACE_XL_MODEL, ACE_XL_Q6_MODEL)
ACE_FULL_STEP_MODELS = (ACE_SFT_MODEL, ACE_BASE_MODEL, ACE_SFT_Q8_MODEL)
ACE_XL_Q6_PCM24_MAX_SECONDS = 60
ACE_DURATIONS = MappingProxyType({ACE_MODEL: range(10, 31), ACE_XL_MODEL: range(10, 241), ACE_SFT_MODEL: range(30, 61), ACE_BASE_MODEL: range(30, 121), ACE_XL_Q6_MODEL: range(10, 241), ACE_SFT_Q8_MODEL: range(30, 61)})
ACE_MODELS = tuple(ACE_DURATIONS)
ACE_GPU_MODELS = tuple(model for model in ACE_MODELS if model != ACE_MODEL)
ACE_DEFAULT_SEED = 391
ACE_MAX_SEED = (1 << 31) - 1
ACE_BPM = MappingProxyType({"min": 30, "max": 300, "default": 100})


def accepts_bpm(value):
    return type(value) is int and ACE_BPM["min"] <= value <= ACE_BPM["max"]


ACE_FIXED_MUSIC = MappingProxyType({"bpm": ACE_BPM["default"], "keyscale": "C major", "timesignature": "4"})
RATE = 48_000


def music_modes(model):
    return ("lyrics", "instrumental") if model in (*ACE_XL_VARIANTS, ACE_SFT_MODEL, ACE_SFT_Q8_MODEL, ACE_BASE_MODEL) else ("lyrics",)

# Existing upper buckets in MiB: delivered PCM16, native float WAV.
_AUDIO_BUCKETS = ((30,6,16),(60,12,24),(120,24,48),(180,36,72),(240,48,96))


def duration_lengths(model, mode=None):
    if mode == "lyrics":
        if model == ACE_BASE_MODEL:
            return range(30, 61)
    return ACE_DURATIONS.get(model, ())


def accepts_duration(model, seconds, mode=None):
    return type(seconds) is int and seconds in duration_lengths(model, mode)


def accepts_seed(model, seed):
    return model in ACE_XL_VARIANTS and type(seed) is int and 0 <= seed <= ACE_MAX_SEED


def expected_frames(model, seconds):
    if not accepts_duration(model, seconds):
        raise ValueError("Unsupported private ACE-Step duration")
    # The pinned DiT emits 25 latent frames/sec and rounds up to patch=2.
    # The pinned VAE emits 1920 stereo PCM frames for every latent frame.
    return ((seconds * 25 + 1) // 2) * 2 * 1920


def supports_ace_pcm24(model, seconds):
    """Select sidecar policy independently of generation mode and step count."""
    return accepts_duration(model, seconds) and (
        model in ACE_FULL_STEP_MODELS
        or (model == ACE_XL_Q6_MODEL and seconds <= ACE_XL_Q6_PCM24_MAX_SECONDS)
    )


def ace_pcm24_byte_limit(model, seconds):
    if not supports_ace_pcm24(model, seconds):
        raise ValueError("No native ACE-Step PCM24 profile")
    return expected_frames(model, seconds) * 6 + 4096


def audio_limits(model, seconds):
    if not accepts_duration(model, seconds):
        raise ValueError("Unsupported private ACE-Step duration")
    return next((pcm, raw) for cap, pcm, raw in _AUDIO_BUCKETS if seconds <= cap)
