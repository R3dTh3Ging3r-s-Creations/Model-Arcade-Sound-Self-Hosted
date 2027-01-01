"""Deterministic, offline Surge XT programs. One bounded Studio MIDI file in a private directory."""

import resource
import sys
from pathlib import Path

# Normalized values for the pinned 1.4.2 VST3. Trigger the oscillator from a
# consistent phase on every attack. No presets, external samples or IRs.
PARAMETERS = {
    259: "A Osc 1 Shape",
    260: "A Osc 1 Width 1",
    262: "A Osc 1 Sub Mix",
    264: "A Osc 1 Unison Detune",
    265: "A Osc 1 Unison Voices",
    267: "A Osc 1 Retrigger",
    317: "A Filter 1 Type",
    319: "A Filter 1 Cutoff",
    320: "A Filter 1 Resonance",
    321: "A Filter 1 FEG Mod Amount",
    322: "A Filter 1 Keytrack",
    329: "A Amp EG Attack",
    331: "A Amp EG Decay",
    333: "A Amp EG Sustain",
    334: "A Amp EG Release",
    339: "A Filter EG Decay",
    341: "A Filter EG Sustain",
}
PATCHES = {
    "surge_lead": {259: 0.56, 317: 0.023, 319: 0.78, 320: 0.15, 322: 0.75, 334: 0.33},
    "surge_pulse": {259: 0.97, 260: 0.31, 317: 0.023, 319: 0.72, 320: 0.18, 322: 0.77, 334: 0.32},
    "surge_pad": {
        259: 0.63,
        265: 0.22,
        264: 0.06,
        317: 0.023,
        319: 0.54,
        320: 0.20,
        322: 0.88,
        329: 0.44,
        334: 0.57,
    },
    "surge_air": {
        259: 0.76,
        260: 0.6,
        265: 0.28,
        264: 0.09,
        317: 0.023,
        319: 0.69,
        320: 0.19,
        322: 0.73,
        329: 0.51,
        334: 0.61,
    },
    "surge_bass": {
        259: 0.13,
        317: 0.023,
        319: 0.43,
        320: 0.13,
        322: 0.9,
        321: 0.66,
        339: 0.38,
        341: 0.09,
        334: 0.27,
    },
    "surge_pluck": {
        259: 0.31,
        317: 0.023,
        319: 0.61,
        320: 0.21,
        322: 0.77,
        331: 0.48,
        333: 0.12,
        334: 0.42,
        321: 0.7,
        339: 0.41,
        341: 0.11,
    },
}


def render(patch, frames):
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    resource.setrlimit(resource.RLIMIT_CPU, (23, 24))
    resource.setrlimit(resource.RLIMIT_FSIZE, (frames * 8 + 65536, frames * 8 + 65536))
    resource.setrlimit(resource.RLIMIT_AS, (2 * 1024**3, 2 * 1024**3))
    import dawdreamer
    import numpy as np

    engine = dawdreamer.RenderEngine(44100, 128)
    instrument = engine.make_plugin_processor("xt", str(Path(sys.prefix).parent / "Surge XT.vst3"))
    params = instrument.get_parameters_description()
    for key, value in {267: 1, **PATCHES[patch]}.items():
        if params[key]["name"] != PARAMETERS[key]:
            raise ValueError("Unexpected plugin parameter")
        instrument.set_parameter(key, value)
    # The score compiler omits program changes for Surge. Retain pitch-wheel events.
    if not instrument.load_midi("part.mid", beats=False, all_events=True):
        raise ValueError("Could not read the generated MIDI")
    engine.load_graph([(instrument, [])])
    engine.render((frames + 1) / 44100)
    result = engine.get_audio()[:, :frames].T
    if result.shape != (frames, 2) or not np.isfinite(result).all():
        raise ValueError("Bad plugin output")
    result.astype("<f4", copy=False).tofile("part.f32")


if __name__ == "__main__":
    if len(sys.argv) != 3 or sys.argv[1] not in PATCHES or not sys.argv[2].isdigit():
        sys.exit("Expected one built-in program and length")
    frames = int(sys.argv[2])
    if not 0 < frames <= 44100 * 486 or not 0 < Path("part.mid").stat().st_size <= 1024 * 1024:
        sys.exit("Invalid input")
    render(sys.argv[1], frames)
