"""The Light We Leave On. Original chamber symphony for Model Arcade Composer."""

from random import Random

from .composer_clock import Clock


def settings():
    return dict(
        bpm=72,
        beats=6,
        unit=8,
        bars=140,
        master_db=9,
        ceiling_db=-2,
        mastering=dict(enabled=True, target_lufs=-17, compression=12),
        sections=[
            dict(bar=bar, name=name)
            for bar, name in [
                (1, "I  ·  One window"),
                (9, "The question"),
                (17, "Two voices"),
                (25, "Upstairs"),
                (33, "Leave it burning"),
                (41, "II  ·  The last crossing"),
                (49, "Under the tracks"),
                (57, "Headlights"),
                (65, "Between trains"),
                (73, "The river"),
                (81, "Running"),
                (89, "A door swings open"),
                (97, "III  ·  Someone is awake"),
                (105, "Familiar steps"),
                (113, "The answer"),
                (121, "All the windows"),
                (129, "The landing"),
                (133, "One light"),
            ]
        ],
        keys=[
            dict(bar=bar, tonic=tonic, mode=mode)
            for bar, tonic, mode in [
                (1, 2, "major"),
                (41, 11, "minor"),
                (73, 7, "major"),
                (89, 11, "minor"),
                (97, 2, "major"),
            ]
        ],
        conductor=[
            dict(bar=bar, bpm=v, beats=n, unit=u, ramp=bool(r))
            for bar, v, n, u, r in [
                (9, 72, 6, 8, 0),
                (17, 86, 6, 8, 1),
                (33, 79, 6, 8, 1),
                (39, 64, 6, 8, 1),
                (41, 112, 7, 8, 0),
                (57, 126, 7, 8, 1),
                (73, 126, 6, 8, 0),
                (89, 138, 7, 8, 1),
                (93, 136, 7, 8, 0),
                (97, 90, 4, 4, 0),
                (113, 98, 4, 4, 1),
                (121, 94, 4, 4, 0),
                (129, 92, 4, 4, 0),
                (133, 74, 6, 8, 0),
                (138, 64, 6, 8, 1),
                (140, 49, 6, 8, 1),
            ]
        ],
    )


# Chord stacks retain common tones where possible. Each entry is bass, cello,
# viola, lower violin, upper violin. The leading tone of B minor is A sharp.
H = {
    "D": (38, 45, 54, 62, 69),
    "D9": (38, 45, 54, 61, 64),
    "DF": (42, 50, 57, 62, 69),
    "DA": (33, 50, 54, 62, 69),
    "G": (31, 43, 55, 59, 62),
    "G6": (31, 43, 52, 59, 62),
    "GB": (35, 43, 55, 62, 67),
    "B": (35, 47, 54, 62, 69),
    "Bm": (35, 47, 54, 62, 66),
    "A": (33, 45, 52, 61, 69),
    "A7": (33, 45, 55, 61, 64),
    "As": (33, 45, 52, 62, 69),
    "AC": (37, 45, 52, 61, 69),
    "F": (30, 42, 52, 57, 61),
    "F7": (30, 42, 52, 58, 61),
    "Fx": (34, 42, 52, 58, 61),
    "Fs": (30, 42, 54, 59, 61),
    "E": (28, 40, 55, 59, 64),
    "E7": (28, 40, 56, 62, 64),
    "Em": (28, 47, 52, 62, 67),
    "C": (36, 43, 52, 60, 67),
    "CG": (31, 48, 52, 60, 67),
    "Gm": (31, 43, 55, 58, 62),
    "Bs": (35, 47, 54, 61, 66),
    "D7": (38, 45, 54, 60, 69),
    "D6": (38, 45, 54, 59, 64),
}
seq = """
D A B G DF E As A
D AC B G DF G6 Em A
B F G D E B As A7
G A F B E G As A
D A B G Em F7 Fs F7
Bm Bm G Fx Bm A G F7
Bm DA E Fx G E Fs F7
Bm A G D E G F7 F7
Bm DA E AC G A D D7
G DF E D C G6 Em A
B A G DF E G6 As A7
Bm G E F7 G E As A
D AC B G DF G6 Em A
B A G D E F G A
G A F B E G As A7
D AC B G DF Em Gm DA
G6 Em As A
D A B G Gm DA A D6
""".split()
assert len(seq) == 140

DESKS = [
    ("glass", "Grand piano", "salamander", -6, 29),
    ("solo", "Solo cello", "bigcat_cello", 9, 33),
    ("reed", "Oboe", "vsco_oboe", 15, 27),
    ("wood", "Clarinet", "vsco_clarinet", -12, 34),
    ("air", "Flute", "vsco_flute", -28, 34),
    ("pluck", "Harp", "vsco_harp", -42, 27),
    ("first", "Violins", "vsco_violins", -35, 31),
    ("inner", "Violas", "vsco_violas", -12, 25),
    ("low", "Cellos", "vsco_celli", 29, 23),
    ("ground", "Basses", "vsco_bass", 22, 19),
    ("brass", "Horns", "vsco_horn", -18, 37),
    ("call", "Trumpet", "vsco_trumpet", 33, 33),
    ("spark", "Glockenspiel", "vsco_glockenspiel", 38, 34),
    ("roll", "Timpani", "vsco_timpani", -16, 23),
    ("pulse", "Percussion", "vsco_perc", 13, 33),
]
REQUIRED = {row[2] for row in DESKS} | {
    "vsco_violas_spic",
    "vsco_violas_pizz",
    "vsco_violas_trem",
    "vsco_bass_pizz",
    "vsco_celli_spic",
    "vsco_horn_stac",
    "vsco_timpani_roll",
}


CHAMBER_REQUIRED = {
    "bigcat_cello",
    "horn",
    "oboe",
    "salamander",
    "vsco_bass",
    "vsco_bass_pizz",
    "vsco_celli",
    "vsco_celli_spic",
    "vsco_clarinet",
    "vsco_clarinet_stac",
    "vsco_flute_stac",
    "vsco_flute_vib",
    "vsco_glockenspiel",
    "vsco_harp",
    "vsco_horn",
    "vsco_horn_stac",
    "vsco_oboe",
    "vsco_perc",
    "vsco_timpani",
    "vsco_timpani_roll",
    "vsco_trumpet_vib",
    "vsco_violas",
    "vsco_violas_pizz",
    "vsco_violas_spic",
    "vsco_violas_trem",
    "vsco_violin_vib",
    "vsco_violins",
    "vsco_violins_spic",
}


IOWA_SOLOISTS = ("iowa_cello", "iowa_horn", "iowa_oboe", "iowa_violin")


def rephrased(*, soloists=False):
    from . import composer_soloists
    from .composer import program, require

    parts = chamber_tracks()
    if soloists:
        require(
            all(program(key) for key in IOWA_SOLOISTS),
            "Install the Iowa cello, violin, oboe and horn for At the Door.",
            422,
        )
    return composer_soloists.apply(parts, soloists=soloists)


def chamber_tracks():
    """The separate, hand-balanced Chamber performance. Keep its original wheel scaling."""
    from . import composer_chamber
    from .composer import PROGRAMS, require

    require(
        CHAMBER_REQUIRED <= PROGRAMS.keys(),
        "Install the complete Chamber instrument set for this piece.",
        422,
    )
    return composer_chamber.tracks()


def tracks():
    from .composer import PROGRAMS, new_track, require

    require(
        REQUIRED <= PROGRAMS.keys(), "Install the complete orchestral and piano packs for this piece.", 422
    )
    clock = Clock(settings())
    parts = {}
    for k, label, inst, pan, room in DESKS:
        t = parts[k] = new_track(k, label, inst)
        t.update(pan=pan, reverb=room)
    rng = Random(272)

    def put(k, bar, u, p, d, v, art=None, offset=0):
        # u and d measured in eighth notes, expressive microtiming in ticks
        start = max(0, clock.bar_start(bar) + round(240 * u) + offset + rng.randint(-4, 4))
        ln = min(clock.length - start, max(12, round(240 * d)))
        if k == "inner" and p < 48:
            p += 12
        if k == "roll" and p < 36:
            p += 12
        if k == "air" and p < 60:
            p += 12
        if k == "spark" and p < 67:
            p += 12
        if k == "first" and p < 55:
            p += 12
        if k == "solo" and p > 77:
            p -= 12
        n = dict(pitch=p, start=start, length=ln, velocity=max(1, min(125, round(v) + rng.randint(-3, 3))))
        if art:
            n["articulation"] = art
        parts[k]["notes"].append(n)

    def phrase(k, bar, lines, v, transpose=0, stretch=1, art=None):
        for j, m in enumerate(lines):
            pos = 0
            for token in m.split():
                p, sep, num = token.partition("/")
                duration = (float(num) if sep else 1) * stretch
                if p != "-":
                    emphasis = 5 if pos == 0 else 2 if pos == 3 * stretch else -3
                    vel = v + emphasis + (2 if j % 4 in (1, 2) else -3)
                    put(
                        k,
                        bar + j,
                        pos,
                        int(p) + transpose,
                        duration * (0.95 if duration >= 2 else 0.87),
                        vel,
                        art,
                    )
                pos += duration
            assert pos <= (clock.bar_start(bar + j + 1) - clock.bar_start(bar + j)) / 240 + 0.01, (
                bar + j,
                pos,
            )

    # An upbeat after the first bass note. The fifth of the chord rises to the
    # tonic, leans onto the ninth and slips down past it to the leading tone.
    theme = [
        "- 69 74/2 76 73",
        "71/2 69/3 -",
        "66 69 74/2 76 78",
        "74/3 71/2 -",
        "69 74 78/2 81 78",
        "76/2 74 71/2 67",
        "69/3 71 74 76",
        "73/4 -/2",
    ]
    answer = [
        "78/2 76 74/2 73",
        "69/3 66/2 -",
        "67 71 74 78/2 76",
        "74/5 -",
        "71/2 69 67 66 64",
        "66/3 62/2 66",
        "69 71 74/2 76 74",
        "73/3 69/2 -",
    ]
    rise = [
        "71/2 74 79/2 78",
        "76/3 73 74 76",
        "81/2 78 76/2 73",
        "74/4 71 69",
        "67/2 71 76/2 78",
        "79/3 78 76 74",
        "76/2 74 71/3",
        "69/4 -/2",
    ]
    phrase("glass", 1, theme, 73)
    phrase("solo", 9, theme, 77, -12)
    phrase("reed", 17, answer, 77)
    phrase("first", 25, rise, 80)
    phrase("glass", 33, theme[:4] + ["- 67 71/2 73 74", "73/3 70/2 66", "71/4 73 71", "70/3 -/3"], 64)
    phrase("wood", 5, ["- 57/2 62/2 66", "67/3 64/2 -", "62/2 64 66/2 64", "61/4 -/2"], 61)
    phrase("air", 13, ["-/3 69 74 78", "79/3 76/2 -", "71/2 74 76/2 79", "76/4 -/2"], 57)
    phrase(
        "solo",
        17,
        [
            "59/3 62/3",
            "61/4 -/2",
            "59/3 55/2 59",
            "57/5 -",
            "55/2 59 62/3",
            "62/3 59/2 -",
            "57/6",
            "-/2 52/2 57/2",
        ],
        68,
    )
    phrase(
        "brass",
        25,
        ["55/5 -", "57/4 -/2", "54/4 -/2", "59/5 -", "55/4 -/2", "59/3 62/2 -", "64/5 -", "61/4 -/2"],
        61,
    )
    phrase(
        "air", 27, ["-/3 69 73 76", "78/5 -", "76/2 74 71/2 -", "67 71 74 78/3", "76/4 74/2", "73/4 -/2"], 70
    )
    for b in range(1, 41):
        root, cell, vi, ln, hi = H[seq[b - 1]]
        soft = b <= 4 or b >= 33
        v = 53 if soft else 61 if b < 25 else 71
        if b < 39:
            put("glass", b, 0, root + 12 if b <= 4 else root, 3.9, v + 3)
            if b >= 5:
                put("glass", b, 0.055, cell, 3.9, v - 5)
            if b <= 8 or b >= 33:
                put("glass", b, 3, vi, 2.5, v - 1)
                if b not in (1, 2, 3, 4):
                    put("glass", b, 3.09, ln, 2.4, v - 6)
            else:
                for i, p in enumerate([vi, ln, hi, ln, vi]):
                    put("glass", b, i + 1, p, 1.4, v - 8 + (5 if i == 2 else 0))
        if 9 <= b <= 16:
            put("glass", b, 3.06, hi + 12, 1.65, 57)
        if 5 <= b <= 36:
            put("low", b, 0, root + 12, 5.8, v - 2)
            put("inner", b, 0.03, vi, 5.86, v - 5)
        if 13 <= b <= 32:
            put("ground", b, 0, root, 4.8, v - 4)
        if 9 <= b <= 24:
            put("first", b, 0.06, ln if b < 17 else hi, 5.8, v - 6)
        if b in (4, 8, 12, 16, 20, 24, 28, 32, 36):
            for j, p in enumerate((cell, vi, ln, hi, vi + 12, ln + 12)):
                put("pluck", b, j * 0.55 + 2.3, p, 2.0, 48 + j * 4)
        if b in (4, 12, 20, 32):
            put("spark", b, 3, hi + 12, 2.8, 52)
    phrase(
        "solo", 35, ["-/3 54 59 62", "59/5 -", "55/2 59 64/2 62", "61/4 58/2", "59/3 54/2 52", "54/4 -/2"], 66
    )
    for b in (39, 40):
        put("pulse", b, 0, 36, 3, 40 if b == 39 else 51)
        put("ground", b, 0, 30, 5.95, 52)
        put("inner", b, 0, 54, 5.9, 50 if b == 39 else 65, "tremolo")

    # II. A 2+2+3 pulse. The fourth in the opening tune now begins on a weak beat.
    cross = [
        "66 71/2 73 74/2 73",
        "71/2 66/2 62 64 66",
        "67 71/2 74 78 76 74",
        "73/2 70 66/2 -/2",
        "66 71 73 74 78/2 76",
        "73/2 69 64 69/2 -",
        "67 71 74/2 71 69 67",
        "66/4 -/2 70",
    ]
    shadow = [
        "71/2 74 78 76 74 73",
        "74/4 - 69 66",
        "67/2 71 76 79/2 78",
        "76/2 73/2 70/2 -",
        "71/3 69 67/2 66",
        "64/2 67 71 76/2 74",
        "73/3 71 66/3",
        "70/4 -/3",
    ]
    chase = [
        "78/2 74 71 73 74 78",
        "76/2 73 69 73 76 81",
        "79/2 78 76 74 71 67",
        "69/3 74 78/2 74",
        "76/2 71 67 71 74 76",
        "79/3 78 74 71 67",
        "66/2 70 73 78 76 73",
        "70/3 - 66 70 73",
    ]
    phrase("wood", 41, cross, 76)
    phrase("first", 49, shadow, 82)
    phrase("air", 57, chase, 85)
    phrase("first", 57, chase, 73, -12)
    phrase(
        "solo",
        65,
        shadow[:3]
        + ["76/3 73/2 69/2", "71 74/2 79 78 74 71", "69/2 73 76 81/2 79", "78/3 76 74/3", "72/3 69/2 66/2"],
        84,
        -12,
    )
    phrase(
        "reed",
        65,
        [
            "-/2 71/2 74/3",
            "-/2 69/2 74/3",
            "-/2 67/2 71/3",
            "-/2 69/2 73/3",
            "74/4 71/3",
            "73/4 76/3",
            "74/6 -",
            "72/4 -/3",
        ],
        66,
    )
    phrase(
        "brass",
        49,
        ["59/3 -/4", "57/3 -/4", "55/3 -/4", "54/3 -/4", "55/3 59/3 -", "64/3 59/3 -", "61/3 59/4", "58/6 -"],
        71,
    )
    for b in [45, 49, 53, 57, 61, 65, 69]:
        put("spark", b, 0, H[seq[b - 1]][3] + 12, 2, 57)
    phrase(
        "glass",
        73,
        [
            "- 74 79/2 81 78",
            "76/2 74/3 -",
            "71 74 79/2 81 83",
            "78/3 74/3",
            "76/2 79 84/2 83",
            "79/3 76/2 74",
            "71 74 76/2 79 78",
            "76/5 -",
        ],
        77,
    )
    phrase(
        "air",
        73,
        ["74/3 71/3", "69/5 -", "67/3 71/3", "69/4 -/2", "72/3 76/3", "74/3 71/3", "67/3 71/3", "73/4 -/2"],
        66,
    )
    phrase(
        "wood",
        81,
        answer[:2]
        + [
            "71/2 74 79/2 78",
            "76/2 74 69/2 66",
            "67 71 76 79/2 76",
            "74/2 71 67/2 71",
            "69 71 74 76/2 74",
            "73/3 69/2 -",
        ],
        84,
    )
    phrase(
        "first",
        81,
        [
            "78/3 74/2 71",
            "73/3 76/3",
            "79/3 78/3",
            "74/5 -",
            "71/3 76/3",
            "79/2 83 81/2 79",
            "76/2 74 71/2 69",
            "73/5 -",
        ],
        84,
    )
    phrase(
        "brass",
        89,
        [
            "66 71/2 73 74/3",
            "71/3 67 62/3",
            "64/2 67 71 76/2 74",
            "73/4 70/2 -",
            "71/2 74 79 78/2 74",
            "76/2 74 71 67/2 64",
            "69/2 71 74/2 76 74",
            "73/3 -/4",
        ],
        91,
        -12,
    )
    phrase(
        "call",
        89,
        [
            "-/4 66/3",
            "-/4 67/3",
            "-/4 71/3",
            "70/3 -/4",
            "-/2 71/2 74/3",
            "76/2 74/2 71/3",
            "69/4 74/3",
            "73/3 -/4",
        ],
        74,
    )
    phrase(
        "first",
        89,
        cross[:4] + ["67 71 74/2 79/2 78", "76/2 74/2 71 67 64", "69 71 74 76 81/2 79", "76/3 -/4"],
        86,
    )

    for b in range(41, 97):
        root, cell, vi, ln, hi = H[seq[b - 1]]
        seven = b < 73 or b >= 89
        w = 7 if seven else 6
        big = 57 <= b <= 64 or b >= 89
        v = (64 + ((b - 41) % 8) * 2) if not big else 83
        if b == 96:
            for k, p in [
                ("low", cell),
                ("inner", vi),
                ("ground", root),
                ("glass", root),
                ("pulse", 36),
                ("roll", root),
            ]:
                put(k, b, 0, p, 2.3, 88)
            put("glass", b, 6, 69, 0.8, 54)
            continue
        if 73 <= b <= 80:
            put("pluck", b, 0, cell, 2.7, 70)
            for i, p in enumerate((vi, ln, hi, ln, vi)):
                put("pluck", b, i + 1, p, 1.3, 61 - i)
            put("glass", b, 0, root + 12, 4.9, 57)
            put("glass", b, 3, vi, 1.95, 54)
            put("inner", b, 0, vi, 5.92, 61)
            put("low", b, 0, cell, 5.9, 64)
            continue
        accents = [0, 2, 4] if seven else [0, 3]
        put("ground", b, 0, root, 1.65 if b < 65 else 3.8, v + 4, "pizzicato" if b < 57 else None)
        if seven:
            put("ground", b, 4, root + 12, 1.95, v - 6, "pizzicato")
        put("low", b, 0, root + 12, w * 0.45, v)
        put("low", b, 4 if seven else 3, cell, 1.9, v - 5, "spiccato" if b < 65 else None)
        if b <= 48:
            for j, p in enumerate((root + 12, cell + 12, ln, vi, hi, ln, vi)):
                put("glass", b, j, p, 0.71, v - (2 if j in accents else 14))
        if b >= 81 or b in (48, 52, 56, 64, 72):
            for j, p in enumerate((vi, ln, hi, vi + 12, ln + 12, hi + 12)):
                put("pluck", b, j * 0.7 + 0.3, p, 1.2, v - 10)
        for i in range(w):
            if b < 45 and i not in accents:
                continue
            art = "pizzicato" if b <= 48 or 65 <= b <= 72 else "spiccato"
            p = [vi, ln, vi, ln, hi, ln, vi][i]
            put("inner", b, i, p, 0.63, v - (2 if i in accents else 16), art)
        if (b >= 49 and b < 65) or b >= 81:
            for i in accents:
                put("glass", b, i, root + 12 if i == 0 else vi, 1.4, v - 7)
                if big:
                    put("glass", b, i + 0.06, ln, 1.6, v - 10)
            put("pulse", b, 0, 36, 2, v - 7)
            if b % 2 == 0 or big:
                put("pulse", b, 4 if seven else 3, 38, 1, v - 17)
        if (41 <= b <= 56 or 65 <= b <= 72) and b % 4 != 0:
            for i in accents:
                put("pulse", b, i, 37, 0.9, v - 20 + (5 if i == 0 else 0))
        if b in (48, 56, 64, 88, 92, 95):
            for j in range(6):
                put("pulse", b, w - 3 + j * 0.5, 38, 0.36, 46 + 6 * j)
        if b in (49, 57, 65, 89, 93):
            put("pulse", b, 0, 49, 4.2, 67 if b != 89 else 81)
        if big or b in (48, 56, 72, 88):
            put("roll", b, 0, root, 2.5, v)
            if b % 2 == 0 or b == 95:
                put("roll", b, w - 2, root, 1.7, v - 9)
        if 57 <= b <= 64 or 81 <= b <= 88:
            for i, p in [(0, vi), (2 if seven else 3, ln)]:
                put("brass", b, i, p, 1.47, v - 9, "short")
        if 57 <= b <= 64 and b % 2 == 0:
            put("call", b, 4, ln + 12, 2.55, 70)

    # III. The opening pickup is now the downbeat. The persistent C sharp finally
    # rises to D. At the end the first bar returns with just one note changed.
    home = [
        "69/2 74/3 76 73/2",
        "74/2 73 71 69/3 -",
        "66/2 69 74 76/2 78/2",
        "74/3 71 67/3 -",
        "69 74 78/3 76 74/2",
        "71/3 67 69/2 71/2",
        "76/2 74/2 71/2 67/2",
        "69/5 -/3",
    ]
    returning = [
        "78/3 76 74 73 71/2",
        "73/2 69/2 64/4",
        "67/2 71 74 78/3 76",
        "74/7 -",
        "71/2 76/2 79/2 76/2",
        "78/3 76 73/3 -",
        "74/3 71 67/2 71/2",
        "73/4 76/3 -",
    ]
    broad = [
        "79/3 78 74/2 71/2",
        "76/2 73 69 73/2 76/2",
        "81/3 78 76/2 73/2",
        "74/5 71 69/2",
        "67/2 71/2 76/3 78",
        "79/2 78 76 74/3 71",
        "69/2 74/2 76/2 74/2",
        "73/4 69/3 -",
    ]
    finale = [
        "69/2 74/3 76 78/2",
        "76/2 73 71 69/4",
        "78/3 74 76/2 78/2",
        "79/3 78 74/2 71/2",
        "69 74 78/3 81 78/2",
        "76/2 74 71 67/2 71/2",
        "70/3 74 79/2 77/2",
        "78/6 -/2",
    ]
    phrase("solo", 97, home, 74, -12)
    phrase("reed", 101, ["-/2 69/2 74/3 76", "79/4 76/3 -", "74/3 71 67/2 64/2", "73/5 -/3"], 67)
    phrase("wood", 105, returning, 76, -12)
    phrase("glass", 105, returning, 65)
    phrase("first", 113, broad, 83)
    phrase(
        "air",
        113,
        [
            "71/4 74/3 -",
            "73/5 -/3",
            "76/4 73/4",
            "71/5 -/3",
            "76/3 79 83/3 -",
            "79/4 74/3 -",
            "74/3 76 81/4",
            "76/6 -/2",
        ],
        72,
    )
    phrase(
        "brass",
        113,
        ["55/4 59/4", "57/6 -/2", "54/4 57/4", "59/6 -/2", "64/5 62/3", "59/5 62/3", "57/4 62/4", "61/6 -/2"],
        72,
    )
    phrase("first", 121, finale, 94)
    phrase("brass", 121, finale, 88, -12)
    phrase("air", 121, finale[:6], 74)
    phrase(
        "solo",
        121,
        [
            "54/4 57/2 62/2",
            "61/3 59 57/3 -",
            "62/4 66/3 64",
            "62/3 59 55/4",
            "57/4 62/2 66/2",
            "67/3 64 59/4",
            "58/4 62/2 67/2",
            "66/6 -/2",
        ],
        82,
    )
    phrase(
        "call",
        121,
        [
            "74/5 -/3",
            "73/4 76/3 -",
            "74/4 71/4",
            "67/5 -/3",
            "69/4 74/3 -",
            "71/4 67/3 -",
            "70/4 74/3 -",
            "69/5 -/3",
        ],
        75,
    )
    phrase("reed", 129, ["71/2 74/2 78/3 76", "76/4 71/3 -", "69/2 71 74 76/2 74/2", "73/5 -/3"], 63)
    phrase("solo", 129, ["55/3 59 62/4", "64/4 59/4", "62/5 59/3", "57/5 -/3"], 68)
    for b in range(97, 133):
        root, cell, vi, ln, hi = H[seq[b - 1]]
        v = 53 + min(b - 97, 26) * 1.19 if b <= 128 else 67 - (b - 129) * 4
        put("glass", b, 0, root, 4.75, v + 3)
        put("glass", b, 0.09, cell, 4.2, v - 2)
        for j, p in enumerate((vi, ln, hi, ln, vi, ln)):
            if (b > 104 and b < 113) and j % 2:
                continue
            if b > 128 and j >= 4:
                continue
            put("glass", b, j + 1 + (0.045 if j % 2 else 0), p, 2.4, v - 12 + 5 * (j == 3))
        if b > 100:
            put("low", b, 0, root + 12, 7.85, v + 3)
            put("inner", b, 0.05, vi, 7.78, v - 3)
        if 105 <= b <= 128:
            put("ground", b, 0, root, 7.72, v + 2)
        if 101 <= b <= 112:
            put("first", b, 0.06, hi, 7.77, v - 4)
        if b >= 113 and b <= 128:
            put("glass", b, 4, root + 12, 3.9, v - 2)
            for j, p in enumerate((cell, vi, ln, hi, vi + 12, ln + 12, hi + 12)):
                put("pluck", b, 1 + j * 0.83, p, 2.3, round(v - 7 + j * 1.3))
            if b % 2 or b >= 121:
                put("roll", b, 0, root, 2.9, v + 6)
                put("pulse", b, 0, 36, 3, v - 6)
            if b in (113, 121, 125):
                put("pulse", b, 0, 49, 5, v - 6)
        if b in (112, 120, 124):
            put("roll", b, 4, root, 3.7, 66 if b == 112 else 83, "roll")
        if b in (104, 112, 120, 124):
            put("spark", b, 4, hi + 12, 2.2, 59)
        if b in (121, 125):
            put("spark", b, 2, 86, 3, 67)
    phrase(
        "glass", 133, theme[:4] + ["70/2 74 79/2 77", "78/2 74 69/2 66", "- 69 74/2 76 73", "74/4 -/2"], 62
    )
    phrase("solo", 133, ["54/5 -", "52/4 -/2", "54/3 57 62/2", "59/5 -", "58/4 55/2", "54/5 -"], 58)
    for b in range(133, 141):
        root, cell, vi, ln, hi = H[seq[b - 1]]
        put("glass", b, 0, root + 12 if b in (134, 135, 136, 137, 139) else root, 4.35, 50 - (b - 133))
        if b != 139:
            put("glass", b, 0.09, vi, 4.2, 49)
            put("glass", b, 0.17, ln, 4.1, 45)
        if b == 140:
            put("glass", b, 0.28, 69, 3.4, 41)
            put("glass", b, 0.36, 66, 3.6, 37)

    # Give sustaining sections a breath at the end of phrases, then draw the
    # swells around their arrivals. Use phrasing independent of keyboard velocity.
    for k, track in parts.items():
        notes = track["notes"]
        notes.sort(key=lambda n: (n["start"], n["pitch"]))
        if k in ("first", "inner", "low", "ground", "brass", "air", "reed", "wood", "solo", "call"):
            curve = {}
            for b in sorted(set(clock.bar_at(n["start"] + 5) for n in notes)):
                start, end = clock.bar_start(b), clock.bar_start(b + 1)
                loud = 119 if 113 <= b <= 127 or 57 <= b <= 64 or 89 <= b < 96 or 25 <= b < 33 else 106
                if b >= 129:
                    loud -= min(40, (b - 129) * 4)
                depth = 27 if k in ("first", "inner", "low", "brass") and not 41 <= b <= 96 else 13
                curve[start] = loud - depth
                curve[start + round((end - start) * 0.47)] = loud
                curve[end - 38] = loud - depth - (20 if b % 4 == 0 else 1)
            track["expression"] = [dict(tick=t, value=v) for t, v in sorted(curve.items())]
        if k == "solo":
            track["pitch_bend"] = [
                dict(tick=clock.bar_start(b) + i, value=v)
                for b in [9, 21, 65, 97, 129]
                for i, v in [(0, 0), (216, -18), (342, 0)]
            ]
            track["modulation"] = [
                dict(tick=clock.bar_start(b) + i, value=v)
                for b in [10, 12, 16, 20, 39, 67, 71, 100, 104, 124, 128, 136]
                for i, v in [(0, 0), (616, 21), (1260, 0)]
            ]
        if k in ("glass", "spark"):
            track["high_db"] = -1
        if k in ("ground", "pulse", "roll"):
            track["low_db"] = -1

    # Fader rides let the principal voice pass between desks. The piano only
    # carries the melody at the beginning and around the bridge and the coda.
    def ride(key, gain, *levels):
        parts[key]["gain_db"] = gain
        if levels:
            parts[key]["automation"] = [dict(tick=clock.bar_start(b), db=db) for b, db in levels]

    ride(
        "glass",
        2,
        (1, 0),
        (7, 0),
        (9, -7),
        (25, -7),
        (32, -5),
        (33, 0),
        (41, -2),
        (49, -4),
        (65, -6),
        (73, 0),
        (80, 0),
        (81, -4),
        (97, -6),
        (105, -2),
        (113, -7),
        (128, -6),
        (133, 1),
        (139, 1),
        (140, -1),
    )
    ride(
        "solo",
        5,
        (9, 0),
        (16, 0),
        (17, -7),
        (25, -7),
        (35, -2),
        (65, 2),
        (97, 0),
        (105, -2),
        (121, -6),
        (129, -2),
        (134, -3),
        (138, -6),
    )
    ride("reed", 12, (17, 1), (25, 2), (65, -1), (97, 0), (129, 0))
    ride("wood", 1, (5, 0), (41, 2), (48, 2), (81, 0), (105, 0))
    ride("air", 4, (13, 1), (27, -2), (57, 2), (64, 2), (73, -2), (113, -1), (121, -3))
    ride("pluck", 5, (1, 2), (41, 2), (73, 3), (81, -2), (97, -3), (113, -2))
    ride(
        "first",
        10,
        (9, -1),
        (16, -2),
        (24, -2),
        (25, 1),
        (33, 1),
        (49, 1),
        (57, 0),
        (89, 2),
        (97, -2),
        (112, -2),
        (113, 2),
        (121, 2),
        (128, 2),
    )
    ride("inner", 1, (5, 1), (17, 0), (33, -3), (41, -2), (65, -2), (73, 0), (113, 0), (121, 1), (128, 1))
    ride(
        "low",
        -3,
        (5, 3),
        (17, 1),
        (25, -1),
        (41, 0),
        (49, -1),
        (57, -3),
        (65, 0),
        (97, 0),
        (113, -2),
        (121, -1),
    )
    ride("ground", 4)
    ride("brass", 0, (25, 1), (49, -2), (65, -2), (89, 2), (97, 0), (113, -2), (121, 1))
    ride("call", -5, (57, -1), (89, 1), (121, -1))
    ride("spark", 12, (1, 5), (41, 5), (89, 3), (121, 5))
    ride("roll", 4)
    ride("pulse", -7, (39, 1), (41, 2), (49, -1), (57, -1), (65, 1), (81, -1), (89, 0), (97, -1), (113, 0))
    return list(parts.values())
