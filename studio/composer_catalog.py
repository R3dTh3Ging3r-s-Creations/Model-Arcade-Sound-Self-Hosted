"""Fixed instruments, playable ranges, timbre descriptions and credit lines.

All IDs are server-owned. The original GM and SFZ instruments retain their IDs.
Additional GM programs use the existing SoundFont. Optional patches use separate
operator-installed packs, with no sample paths in project data or client input.
"""

import hashlib
import os
from functools import lru_cache
from pathlib import Path
from typing import NamedTuple, TypedDict


class InstrumentInfo(TypedDict):
    category: str
    tags: list[str]
    description: str
    pack: str
    engine: str
    license: str
    attribution: str
    source: str
    installed: bool
    low: int
    high: int
    preview_pitch: int


class Voice(NamedTuple):
    category: str
    tone: str
    low: int
    high: int
    preview: int


# Character and suggested register of the playable part. GM players can
# transpose beyond these ranges. SFZ samples have explicit key boundaries.
_VOICES = {
    "piano": Voice("Keys", "acoustic balanced grand", 21, 108, 60),
    "epiano": Voice("Keys", "electric warm mellow", 28, 96, 60),
    "organ": Voice("Keys", "church pipe majestic", 36, 96, 60),
    "cello": Voice("Strings", "solo bowed expressive", 36, 84, 48),
    "violin": Voice("Strings", "solo bowed bright", 55, 96, 69),
    "viola": Voice("Strings", "solo bowed warm", 48, 86, 60),
    "bass": Voice("Strings", "solo bowed low", 24, 60, 36),
    "strings": Voice("Strings", "ensemble sustained warm", 36, 96, 60),
    "harp": Voice("Strings", "plucked orchestral delicate", 28, 101, 64),
    "timpani": Voice("Orchestra", "percussion tuned resonant", 36, 60, 43),
    "flute": Voice("Orchestra", "woodwind light airy", 60, 96, 72),
    "piccolo": Voice("Orchestra", "woodwind bright high", 72, 102, 84),
    "oboe": Voice("Orchestra", "woodwind double-reed lyrical", 58, 89, 69),
    "clarinet": Voice("Orchestra", "woodwind dark round", 50, 90, 64),
    "bassoon": Voice("Orchestra", "woodwind double-reed low", 34, 75, 48),
    "horn": Voice("Orchestra", "brass mellow broad", 33, 77, 53),
    "trumpet": Voice("Orchestra", "brass bright focused", 52, 84, 67),
    "trombone": Voice("Orchestra", "brass full resonant", 34, 70, 48),
    "tuba": Voice("Orchestra", "brass bass deep", 29, 62, 36),
    "choir": Voice("Orchestra", "vocal choir sustained", 36, 84, 60),
    "marimba": Voice("Orchestra", "percussion mallets wood", 41, 96, 64),
    "vibes": Voice("Orchestra", "percussion mallets metal", 53, 89, 69),
    "bells": Voice("Orchestra", "percussion bells chimes", 60, 79, 67),
    "sax": Voice("Band", "tenor reed jazz", 40, 76, 56),
    "electric_bass": Voice("Band", "bass electric finger", 28, 64, 36),
    "guitar": Voice("Band", "electric guitar clean", 40, 86, 52),
    "nylon": Voice("Band", "acoustic guitar nylon", 40, 86, 52),
    "lead": Voice("Electronic", "analog synth sawtooth lead", 36, 96, 67),
    "pad": Voice("Electronic", "synth pad warm soft", 36, 96, 60),
    "audio": Voice("Library", "original retained audio", 0, 127, 60),
}

# Zero-based MIDI programs completing the original melodic GM selection.
_EXTRA = {
    "bright_piano": (1, "Bright grand", "Keys", "acoustic brilliant"),
    "electric_grand": (2, "Electric grand", "Keys", "electric present"),
    "honky_tonk": (3, "Honky-tonk piano", "Keys", "detuned saloon"),
    "electric_tines": (5, "Electric tines", "Keys", "electric glassy FM"),
    "harpsichord": (6, "Harpsichord", "Keys", "baroque plucked"),
    "clavinet": (7, "Clavinet", "Keys", "electric percussive funk"),
    "celesta": (8, "Celesta", "Keys", "delicate bells"),
    "glockenspiel": (9, "Glockenspiel", "Orchestra", "percussion mallets metal", 67, 96, 79),
    "music_box": (10, "Music box", "Keys", "small bright chiming"),
    "xylophone": (13, "Xylophone", "Orchestra", "percussion mallets dry", 55, 96, 72),
    "dulcimer": (15, "Dulcimer", "World", "hammered strings metallic"),
    "drawbar": (16, "Drawbar organ", "Keys", "electric smooth jazz"),
    "perc_organ": (17, "Percussive organ", "Keys", "electric attack jazz"),
    "rock_organ": (18, "Rock organ", "Keys", "electric gritty"),
    "reed_organ": (20, "Reed organ", "Keys", "sustained harmonium"),
    "accordion": (21, "Accordion", "World", "folk reeds"),
    "harmonica": (22, "Harmonica", "Band", "blues reeds breathy"),
    "bandoneon": (23, "Bandoneon", "World", "tango reeds"),
    "steel_guitar": (25, "Steel-string guitar", "Band", "acoustic guitar bright", 40, 86, 52),
    "jazz_guitar": (26, "Jazz guitar", "Band", "electric guitar round", 40, 86, 52),
    "muted_guitar": (28, "Muted guitar", "Band", "electric guitar short rhythm", 40, 86, 52),
    "overdrive": (29, "Overdriven guitar", "Band", "electric guitar rock crunchy", 40, 86, 52),
    "distortion": (30, "Distorted guitar", "Band", "electric guitar rock heavy", 40, 86, 52),
    "guitar_harmonics": (31, "Guitar harmonics", "Band", "electric guitar chime", 40, 86, 64),
    "upright_bass": (32, "Upright bass", "Band", "bass acoustic jazz plucked", 28, 62, 36),
    "picked_bass": (34, "Pick bass", "Band", "bass electric attack", 28, 64, 36),
    "fretless": (35, "Fretless bass", "Band", "bass electric smooth", 28, 64, 36),
    "slap_bass": (36, "Slap bass", "Band", "bass electric funk", 28, 64, 36),
    "pop_bass": (37, "Pop bass", "Band", "bass electric snap", 28, 64, 36),
    "synth_bass": (38, "Synth bass", "Electronic", "synth bass analog", 24, 60, 36),
    "synth_bass_2": (39, "Synth bass II", "Electronic", "synth bass digital", 24, 60, 36),
    "tremolo": (44, "Tremolo strings", "Strings", "bowed ensemble tremolo", 36, 96, 60),
    "pizzicato": (45, "Pizzicato strings", "Strings", "plucked ensemble pizzicato", 36, 96, 60),
    "slow_strings": (49, "Slow strings", "Strings", "bowed ensemble swell", 36, 96, 60),
    "synth_strings": (50, "Synth strings", "Electronic", "synth ensemble lush"),
    "synth_strings_2": (51, "Synth strings II", "Electronic", "synth ensemble soft"),
    "oohs": (53, "Voice oohs", "Orchestra", "vocal choir soft"),
    "synth_voice": (54, "Synth voice", "Electronic", "synth choir airy"),
    "orchestra_hit": (55, "Orchestra hit", "Orchestra", "tutti accent short"),
    "muted_trumpet": (59, "Muted trumpet", "Orchestra", "brass soft jazz", 52, 84, 67),
    "brass": (61, "Brass section", "Orchestra", "brass ensemble strong"),
    "synth_brass": (62, "Synth brass", "Electronic", "synth brass bright"),
    "synth_brass_2": (63, "Synth brass II", "Electronic", "synth brass broad"),
    "soprano_sax": (64, "Soprano sax", "Band", "reeds high jazz", 56, 89, 69),
    "alto_sax": (65, "Alto sax", "Band", "reeds lyrical jazz", 49, 81, 64),
    "baritone_sax": (67, "Baritone sax", "Band", "reeds low jazz", 36, 69, 48),
    "english_horn": (69, "English horn", "Orchestra", "woodwind double-reed mellow", 52, 81, 60),
    "recorder": (74, "Recorder", "World", "woodwind folk", 60, 91, 72),
    "pan_flute": (75, "Pan flute", "World", "woodwind breathy", 55, 89, 67),
    "bottle": (76, "Blown bottle", "World", "hollow airy"),
    "shakuhachi": (77, "Shakuhachi", "World", "bamboo flute breathy", 50, 84, 62),
    "whistle": (78, "Whistle", "World", "high clear"),
    "ocarina": (79, "Ocarina", "World", "vessel flute soft"),
    "square": (80, "Square lead", "Electronic", "synth pulse retro"),
    "calliope": (82, "Calliope lead", "Electronic", "synth hollow"),
    "chiff": (83, "Chiff lead", "Electronic", "synth attack"),
    "charang": (84, "Charang lead", "Electronic", "synth biting"),
    "voice_lead": (85, "Vocal lead", "Electronic", "synth vocal"),
    "fifths": (86, "Fifths lead", "Electronic", "synth harmonic"),
    "bass_lead": (87, "Bass and lead", "Electronic", "synth octave bass"),
    "new_age": (88, "New age pad", "Electronic", "synth airy"),
    "polysynth": (90, "Polysynth pad", "Electronic", "synth chord"),
    "choir_pad": (91, "Choir pad", "Electronic", "synth vocal"),
    "bowed_pad": (92, "Bowed pad", "Electronic", "synth sustained"),
    "metallic_pad": (93, "Metallic pad", "Electronic", "synth glassy"),
    "halo": (94, "Halo pad", "Electronic", "synth luminous"),
    "sweep": (95, "Sweep pad", "Electronic", "synth evolving"),
    "rain": (96, "Rain", "Electronic", "synth fx falling"),
    "soundtrack": (97, "Soundtrack", "Electronic", "synth cinematic"),
    "crystal": (98, "Crystal", "Electronic", "synth fx shimmering"),
    "atmosphere": (99, "Atmosphere", "Electronic", "synth fx ambient"),
    "brightness": (100, "Brightness", "Electronic", "synth fx sparkling"),
    "goblins": (101, "Goblins", "Electronic", "synth fx dark"),
    "echoes": (102, "Echoes", "Electronic", "synth fx pulsing"),
    "star": (103, "Star theme", "Electronic", "synth fx spacious"),
    "sitar": (104, "Sitar", "World", "plucked strings resonant"),
    "banjo": (105, "Banjo", "World", "plucked strings twang"),
    "shamisen": (106, "Shamisen", "World", "plucked strings percussive"),
    "koto": (107, "Koto", "World", "zither plucked"),
    "kalimba": (108, "Kalimba", "World", "thumb piano tines"),
    "bagpipe": (109, "Bagpipe", "World", "reeds sustained"),
    "fiddle": (110, "Fiddle", "World", "bowed strings folk", 55, 96, 69),
    "shanai": (111, "Shanai", "World", "double-reed bright"),
    "tinkle": (112, "Tinkle bell", "World", "percussion chiming"),
    "agogo": (113, "Agogô", "World", "percussion bell"),
    "steel_drums": (114, "Steel drums", "World", "percussion tuned metal"),
    "woodblock": (115, "Woodblock", "World", "percussion wood"),
    "taiko": (116, "Taiko", "World", "percussion deep drum"),
    "tom": (117, "Melodic tom", "Band", "percussion tuned tom"),
    "synth_drum": (118, "Synth drum", "Electronic", "percussion tuned drum"),
    "reverse_cymbal": (119, "Reverse cymbal", "Band", "percussion swell"),
}
EXTRA_GM = {key: (spec[1], spec[0]) for key, spec in _EXTRA.items()}
for _id, (_, _, category, tone, *register) in _EXTRA.items():
    _VOICES[_id] = Voice(category, tone, *(register or [36, 96, 60]))

# Leave program 0 on the original GM drum channel. These are bank 128
# program numbers in FluidR3, not melodic patch numbers.
DRUM_KITS = {
    "drums": 0,
    "room_kit": 8,
    "power_kit": 16,
    "electronic_kit": 24,
    "kit_808": 25,
    "jazz_kit": 32,
    "brush_kit": 40,
    "orchestra_kit": 48,
}
for _id, name, tone in (
    ("drums", "Studio drums", "standard acoustic"),
    ("room_kit", "Room drums", "room acoustic"),
    ("power_kit", "Power drums", "rock heavy"),
    ("electronic_kit", "Electronic drums", "synth dance"),
    ("kit_808", "808 drums", "electronic analog bass"),
    ("jazz_kit", "Jazz drums", "acoustic jazz"),
    ("brush_kit", "Brush drums", "brushes jazz soft"),
    ("orchestra_kit", "Orchestra drums", "orchestral percussion"),
):
    if _id != "drums":
        EXTRA_GM[_id] = (name, None)
    _VOICES[_id] = Voice("Drums", "kit " + tone, 35, 81, 38)

_VOICES.update(
    {
        "vsco_piano": Voice("Keys", "upright acoustic", 21, 108, 60),
        "vsco_violins": Voice("Strings", "violin section bowed vibrato", 55, 86, 69),
        "vsco_violas": Voice("Strings", "viola section bowed vibrato", 48, 86, 60),
        "vsco_celli": Voice("Strings", "cello section bowed vibrato", 36, 77, 48),
        "vsco_pizzicato": Voice("Strings", "violin section pizzicato plucked", 55, 86, 69),
        "vsco_perc": Voice("Drums", "orchestral cymbal snare gong", 36, 81, 38),
        "bigcat_cello": Voice("Strings", "solo bowed staccato cello", 36, 77, 48),
        "bigcat_plucked": Voice("Strings", "solo plucked pizzicato cello", 36, 77, 48),
        "fp_piano": Voice("Keys", "upright acoustic bright", 21, 108, 60),
        "fp_guitar": Voice("Band", "electric guitar clean bridge", 35, 86, 52),
        "fp_finger": Voice("Band", "finger bass electric", 26, 45, 36),
        "fp_picked": Voice("Band", "picked bass electric", 26, 46, 36),
        "fp_timpani": Voice("Orchestra", "percussion timpani tuned", 36, 60, 43),
        "fp_world": Voice("World", "percussion cajón bongo shaker darbuka", 48, 71, 52),
        "salamander": Voice("Keys", "grand Yamaha C5 acoustic dynamic", 21, 108, 60),
    }
)

# These 52 mappings each have a single default_path in the pinned SFZ tree.
# Names and bounds have been checked against the actual installed regions.
_VSCO = (
    ("bassoon_stac", "BassoonStac", 70, "Bassoon staccato", 34, 72),
    ("bassoon", "BassoonSus", 70, "Bassoon sustained", 34, 75),
    ("bassoon_vib", "BassoonVib", 70, "Bassoon vibrato", 36, 72),
    ("celli_pizz", "CelloEnsPizz", 45, "Cellos pizzicato", 36, 77),
    ("celli_spic", "CelloEnsSpic", 42, "Cellos spiccato", 36, 77),
    ("celli_trem", "CelloEnsTrem", 44, "Cellos tremolo", 36, 77),
    ("clarinet_stac", "ClarinetStac", 71, "Clarinet staccato", 50, 89),
    ("clarinet", "ClarinetSus", 71, "Clarinet sustained", 50, 90),
    ("bass_pizz", "ContrabassPizz", 45, "Contrabass pizzicato", 24, 60),
    ("bass_spic", "ContrabassSpic", 43, "Contrabass spiccato", 24, 60),
    ("bass", "ContrabassSusNV", 43, "Contrabass sustained", 24, 60),
    ("bass_vib", "ContrabassSusVB", 43, "Contrabass vibrato", 24, 60),
    ("bass_trem", "ContrabassTrem", 44, "Contrabass tremolo", 24, 60),
    ("horn_mute", "FHornMute", 60, "Muted horn", 46, 77),
    ("horn_stac", "FHornStac", 60, "Horn staccato", 33, 77),
    ("horn", "FHornSus", 60, "Horn sustained", 33, 77),
    ("flute_exp", "FluteExpVib", 73, "Expressive flute", 60, 96),
    ("flute_stac", "FluteStac", 73, "Flute staccato", 65, 96),
    ("flute", "FluteSusNV", 73, "Flute sustained", 60, 96),
    ("flute_vib", "FluteSusVib", 73, "Flute vibrato", 60, 96),
    ("glockenspiel", "Glockenspiel", 9, "Glockenspiel", 67, 96),
    ("harp", "Harp", 46, "Concert harp", 28, 101),
    ("marimba", "Marimba", 12, "Marimba", 41, 96),
    ("oboe_stac", "OboeStac", 68, "Oboe staccato", 58, 89),
    ("oboe", "OboeSusNV", 68, "Oboe sustained", 58, 89),
    ("oboe_vib", "OboeSusVib", 68, "Oboe vibrato", 58, 89),
    ("organ", "OrganLoud", 19, "Full organ", 36, 96),
    ("piccolo_stac", "PiccoloStac", 72, "Piccolo staccato", 70, 94),
    ("piccolo", "PiccoloSus", 72, "Piccolo sustained", 67, 91),
    ("violin_pizz", "SViolinPizz", 45, "Solo violin pizzicato", 55, 96),
    ("violin_spic", "SViolinSpic", 40, "Solo violin spiccato", 55, 96),
    ("violin_trem", "SViolinTrem", 44, "Solo violin tremolo", 55, 96),
    ("violin_vib", "SViolinVib", 40, "Solo violin vibrato", 55, 96),
    ("timpani", "Timpani", 47, "Timpani", 36, 60),
    ("timpani_roll", "TimpaniRolls", 47, "Timpani rolls", 36, 60),
    ("trombone_stac", "TromboneStac", 57, "Trombone staccato", 34, 70),
    ("trombone", "TromboneSus", 57, "Trombone sustained", 34, 65),
    ("trombone_vib", "TromboneVib", 57, "Trombone vibrato", 41, 67),
    ("trumpet_harmon", "TrumpetHarmonMuteSus", 59, "Trumpet Harmon mute", 58, 84),
    ("trumpet_stac", "TrumpetStac", 56, "Trumpet staccato", 52, 84),
    ("trumpet_mute", "TrumpetStraightMuteSus", 59, "Trumpet straight mute", 58, 84),
    ("trumpet", "TrumpetSus", 56, "Trumpet sustained", 52, 84),
    ("trumpet_vib", "TrumpetSusVib", 56, "Trumpet vibrato", 52, 84),
    ("tuba_stac", "TubaStac", 58, "Tuba staccato", 29, 62),
    ("tuba", "TubaSus", 58, "Tuba sustained", 29, 62),
    ("bells", "TubularBells", 14, "Tubular bells", 60, 79),
    ("violas_pizz", "ViolaEnsPizz", 45, "Violas pizzicato", 48, 86),
    ("violas_spic", "ViolaEnsSpic", 41, "Violas spiccato", 48, 86),
    ("violas_trem", "ViolaEnsTrem", 44, "Violas tremolo", 48, 86),
    ("violins_spic", "ViolinEnsSpic", 40, "Violins spiccato", 55, 86),
    ("violins_trem", "ViolinEnsTrem", 44, "Violins tremolo", 55, 86),
    ("xylophone", "Xylophone", 13, "Xylophone", 55, 96),
)
PACK_PATCHES = {"salamander": ("Salamander Grand Piano v3", 0, "salamander/Salamander Grand Piano V3.sfz")}
for _id, patch, program, name, low, high in _VSCO:
    key = "vsco_" + _id
    PACK_PATCHES[key] = ("VSCO " + name, program, "vsco/" + patch + ".sfz")
    if program == 19:
        category, timbre = "Keys", "pipe"
    elif 40 <= program <= 46:
        category, timbre = "Strings", "section" if "Ens" in patch else "strings"
    else:
        category = "Orchestra"
        timbre = "brass" if 56 <= program <= 60 else "woodwind" if 68 <= program <= 73 else "percussion"
    _VOICES[key] = Voice(category, name.lower() + " " + timbre, low, high, round((low + high) / 2))

SURGE = {
    "surge_lead": ("Copper lead", 81, "bright classic saw lead"),
    "surge_pulse": ("Narrow pulse", 80, "focused pulse lead"),
    "surge_pad": ("Harbor pad", 89, "warm detuned stereo pad"),
    "surge_air": ("High tide", 90, "slow shimmering stereo pad"),
    "surge_bass": ("Low current", 38, "round filtered bass"),
    "surge_pluck": ("Signal pluck", 98, "percussive pluck"),
}
SURGE_BINARY_SHA256 = "7f389d805836f806676c1403340c5ac4c1ee9d0982d70bf5608c022395aa5999"
SURGE_PLUGIN = "surge/Surge XT.vst3/Contents/x86_64-linux/Surge XT.so"
for key, (name, program, timbre) in SURGE.items():
    PACK_PATCHES[key] = ("Surge XT · " + name, program, SURGE_PLUGIN)
    _VOICES[key] = Voice("Electronic", "synth " + timbre, 24, 96, 36 if key == "surge_bass" else 60)

_FREESOURCES = {
    "fp_piano": ("upright-piano-KW", "Gonzalo and Roberto"),
    "fp_guitar": ("electric-guitar-FSBS-clean", "FreePats Project"),
    "fp_finger": ("electric-bass-YR", "Andrea Biasior and Roberto"),
    "fp_picked": ("electric-bass-YR", "Andrea Biasior and Roberto"),
    "fp_timpani": ("timpani", "Versilian Studios and Roberto"),
    "fp_world": ("world-percussion", "Xavimart, Gonzalo, Roberto and Versilian Studios"),
}
SALAMANDER_CREDIT = (
    "Salamander Grand Piano v3 by Alexander Holm, https://archive.org/details/SalamanderGrandPianoV3. "
    "SFZ map by kinwie, retuning by Markus Fiedler. Composer preloads the played samples with sfizz. "
    "https://creativecommons.org/licenses/by/3.0/"
)
FLUID_DIGEST = "74594e8f4250680adf590507a306655a299935343583256f3b722c48a1bc1cb0"


@lru_cache(maxsize=2)
def _is_fluid_r3(path, mtime):
    with open(path, "rb") as source:
        return hashlib.file_digest(source, "sha256").hexdigest() == FLUID_DIGEST


def _provenance(key):
    """Return pack, engine, license, attribution and upstream source."""
    if key == "audio":
        return "Library", "Studio", "Original", "Check the rights on the retained original.", ""
    if key in SURGE:
        return (
            "Surge XT",
            "Surge XT",
            "GPL-3.0 (synth and host)",
            "Surge Synth Team. Original Composer settings using the Classic oscillator.",
            "https://github.com/surge-synthesizer/surge/releases/tag/v1.4.2",
        )
    if key == "salamander":
        return (
            "Salamander",
            "sfizz",
            "CC BY 3.0",
            SALAMANDER_CREDIT,
            "https://github.com/sfzinstruments/SalamanderGrandPiano",
        )
    if key.startswith("vsco_"):
        return (
            "VSCO 2 CE",
            "sfizz",
            "CC0 1.0",
            "Versilian Studios, Sam Gossner, Simon Dalzell of Ivy Audio and Elan Hickler of Soundemote.",
            "https://github.com/sgossner/VSCO-2-CE",
        )
    if key.startswith("bigcat_"):
        return (
            "Karoryfer Bigcat",
            "sfizz",
            "CC0 1.0",
            "Karoryfer and Bigcat. Performed by Kamila Borowiak. Octave corrected for sfizz.",
            "https://github.com/sfzinstruments/karoryfer-bigcat.cello",
        )
    if key in _FREESOURCES:
        repo, artist = _FREESOURCES[key]
        return "FreePats", "sfizz", "CC0 1.0", artist, "https://github.com/freepats/" + repo
    bank = Path(os.environ.get("SOUND_COMPOSER_BANK", "/usr/share/sounds/sf2/FluidR3_GM.sf2"))
    try:
        stat = bank.stat()
        if stat.st_size == 148398306 and _is_fluid_r3(bank, stat.st_mtime_ns):
            return (
                "FluidR3 GM",
                "FluidSynth",
                "MIT",
                "FluidR3 GM © 2000–2002, 2008 Frank Wen and contributors. © 2008 Toby Smithe.",
                "https://metadata.ftp-master.debian.org/changelogs/main/f/fluid-soundfont/fluid-soundfont_3.1-5.3_copyright",
            )
    except OSError:
        pass
    return "General MIDI", "FluidSynth", "Check local bank", "See the installed SoundFont's own notice.", ""


def metadata(key: str) -> InstrumentInfo:
    from .composer_sfz import PATCHES, is_available

    voice = _VOICES[key]
    pack, engine, license, credit, source = _provenance(key)
    installed = True
    if key in PATCHES:
        installed = is_available(key)
    elif key != "audio":
        exe = Path(os.environ.get("SOUND_COMPOSER_FLUID", "/usr/bin/fluidsynth"))
        bank = Path(os.environ.get("SOUND_COMPOSER_BANK", "/usr/share/sounds/sf2/FluidR3_GM.sf2"))
        installed = (
            exe.is_absolute()
            and exe.is_file()
            and os.access(exe, os.X_OK)
            and bank.is_absolute()
            and bank.is_file()
        )
    return InstrumentInfo(
        category=voice.category,
        tags=voice.tone.split(),
        description=voice.tone.capitalize(),
        pack=pack,
        engine=engine,
        license=license,
        attribution=credit,
        source=source,
        installed=installed,
        low=voice.low,
        high=voice.high,
        preview_pitch=voice.preview,
    )
