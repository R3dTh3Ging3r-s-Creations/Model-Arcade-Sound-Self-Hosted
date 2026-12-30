"""Private full-length model profiles; no model is enabled by default."""
from dataclasses import dataclass
from types import MappingProxyType


HEART_MODEL = "heartmula-3b-gpu"
HEART_RL_MODEL = "heartmula-rl-3b-gpu"
HEART_RL_Q6_MODEL = "heartmula-rl-3b-q6-gpu"
HEART_RL_VARIANTS = (HEART_RL_MODEL, HEART_RL_Q6_MODEL)
STABLE_MODEL = "stable-audio-3-medium-cpu"
YUE_MODEL = "yue2-3b-gpu"
RATE = 48_000
STABLE_DURATIONS = range(23, 241)


@dataclass(frozen=True)
class SongProfile:
    label: str
    mode: str
    durations: tuple[int, ...] | range
    can_end_early: bool = False
    device: str = "gpu"
    default: int | None = None

    @property
    def default_duration(self):
        return self.durations[0] if self.default is None else self.default

    def card(self, model):
        duration = {"min": self.durations[0], "max": self.durations[-1],
                    "default": self.default_duration, "is_limit": self.can_end_early}
        if not isinstance(self.durations, range):
            duration["choices"] = list(self.durations)
        return {"id": model, "label": self.label, "fixture_only": False,
                "device": self.device, "preview_only": True,
                "duration_seconds": duration,
                "modes": {"music": [self.mode]},
                **({"tempo_prompt_hint": True} if model in (HEART_MODEL, HEART_RL_MODEL, HEART_RL_Q6_MODEL) else {})}


SONG_PROFILES = MappingProxyType({
    HEART_MODEL: SongProfile("HeartMuLa 3B (private GPU test)", "lyrics", (30, 60, 120, 180, 240), True),
    HEART_RL_MODEL: SongProfile("HeartMuLa RL 3B (private GPU test)", "lyrics", (30, 60), True),
    HEART_RL_Q6_MODEL: SongProfile("HeartMuLa RL 3B · Q6", "lyrics", (30, 60), True),
    STABLE_MODEL: SongProfile("Stable Audio 3 Medium (private CPU test)", "instrumental", STABLE_DURATIONS, device="cpu", default=30),
    YUE_MODEL: SongProfile("YuE2 3B (private GPU test)", "lyrics", (30, 60), True),
})


def supports_heart_pcm24(model, seconds):
    """The pinned RL Q6 worker emits float audio for its qualified durations."""
    return (model == HEART_RL_Q6_MODEL and type(seconds) is int
            and seconds in SONG_PROFILES[HEART_RL_Q6_MODEL].durations)
