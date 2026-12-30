"""Qualified duration ranges for Medium sound effects."""
from types import MappingProxyType

MODEL = "stable-audio-3-medium-sfx-cpu"
DEFAULTS = MappingProxyType({"one-shot": 3, "ambience": 16})
LENGTHS = MappingProxyType({"one-shot": range(3, 11), "ambience": range(3, 121)})
WORKER_LENGTHS = frozenset(n for lengths in LENGTHS.values() for n in lengths)


def is_medium_sfx(recipe):
    mode, seconds = recipe.get("mode"), recipe.get("duration")
    return (recipe.get("model") == MODEL and recipe.get("kind") == "sfx"
            and isinstance(mode, str) and type(seconds) is int
            and seconds in LENGTHS.get(mode, ()))


def card():
    rules = {mode: {"min": lengths[0], "max": lengths[-1], "default": DEFAULTS[mode]}
             for mode, lengths in LENGTHS.items()}
    return {"id": MODEL, "label": "Stable Audio 3 Medium SFX (private CPU test)",
            "device": "cpu", "preview_only": True, "fixture_only": False,
            "duration_seconds": rules["one-shot"], "modes": {"sfx": list(rules)},
            "mode_duration_seconds": rules}
