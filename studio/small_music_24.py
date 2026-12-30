"""Narrow optional duration contract for the pinned Small-Music CPU runner."""

MODEL = "small-music-24-cpu"
SECONDS = 120
DEFAULT_SECONDS = 24
DURATIONS = range(1, SECONDS + 1)
RATE = 44_100
CHANNELS = 2
FRAMES = SECONDS * RATE
PCM_BYTES = FRAMES * CHANNELS * 2
# Even a same-duration RIFF cannot allocate beyond this small header allowance.
BYTE_LIMIT = PCM_BYTES + 4096


def matches_recipe(recipe: dict) -> bool:
    return (recipe.get("model") == MODEL and recipe.get("kind") == "music"
            and recipe.get("mode") == "instrumental" and recipe.get("lyrics") is None
            and type(recipe.get("duration")) is int and recipe["duration"] in DURATIONS
            and ("seed" not in recipe or type(recipe["seed"]) is int and 0 <= recipe["seed"] < 2**31)
            and "negative_prompt" not in recipe)


def byte_limit(seconds: int, *, sample_width: int = 2) -> int:
    if type(seconds) is not int or seconds not in DURATIONS or sample_width not in (2, 3):
        raise ValueError("Unsupported Small-Music duration")
    return seconds * RATE * CHANNELS * sample_width + 4096


def check_shape(size: int, channels: int, rate: int, frames: int, *, seconds: int = SECONDS) -> None:
    target_frames = seconds * RATE
    if ((channels, rate, frames) != (CHANNELS, RATE, target_frames)
            or not target_frames * CHANNELS * 2 + 44 <= size <= byte_limit(seconds)):
        raise ValueError("Small-Music requires the requested length of 44.1 kHz stereo PCM16")
