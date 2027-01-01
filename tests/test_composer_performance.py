"""Studio and MCP performance edits, saved gestures and offline sample playback."""

import math
import os
import struct
import unittest
import wave
from base64 import b64encode
from collections import OrderedDict
from hashlib import sha256
from importlib.util import find_spec
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from studio import composer_audio, composer_sfz
from studio import composer_market as market
from studio.composer import ScoreError, command
from studio.composer_offers import OFFERS, Sample
from studio.queue import Store


def note(tick, pitch=60, **extras):
    return dict(start=tick, pitch=pitch, length=360, velocity=90, **extras)


def points(*events):
    return [{"tick": tick, "value": value} for tick, value in events]


class Performance(unittest.TestCase):
    def setUp(self):
        work = self.enterContext(TemporaryDirectory())
        self.store = Store(Path(work) / "studio.sqlite")
        self.root = Path(work) / "instruments"
        self.root.mkdir(mode=0o700)
        self.enterContext(
            patch.dict(os.environ, SOUND_COMPOSER_MARKET=str(self.root), SOUND_COMPOSER_MANAGER="operator")
        )
        self.enterContext(patch.object(composer_audio, "_cache", OrderedDict()))
        self.project = self.call("create", title="Morning", template="empty")["project_id"]

    def call(self, action, *, author="Studio", owner="player", **fields):
        if action not in ("create", "import_midi") and not action.startswith("instrument_"):
            fields["project_id"] = self.project
        return command(self.store, owner, author, dict(action=action, **fields))

    def start(self, notes, instrument="cello", **settings):
        return self.call(
            "edit",
            revision=1,
            track_id="lead",
            settings={"bars": 1, "bpm": 120},
            track=dict(instrument=instrument, notes=notes, **settings),
        )

    def perform(self, revision, **fields):
        return self.call("perform", author="MCP", revision=revision, track_id="lead", **fields)

    def test_phrase_filters_attacks_pitch_and_chords_without_rewriting_the_score(self):
        notes = [note(0), note(240), note(240, 64), note(480), note(960), note(1440)]
        self.start(notes, articulation="legato")
        original = self.call(
            "edit", revision=2, track_id="bass", track={"instrument": "bass", "notes": [note(0, 40)]}
        )
        saved = self.perform(
            3, start=240, end=1440, pitch=60, articulation="pizzicato", velocity_start=30, velocity_end=120
        )
        expected = list(notes)
        for index, velocity in ((1, 30), (3, 60), (4, 120)):
            expected[index] = dict(notes[index], articulation="pizzicato", velocity=velocity)
        self.assertEqual(
            saved["tracks"], [dict(original["tracks"][0], notes=expected), original["tracks"][1]]
        )
        self.assertEqual(self.call("get"), saved)
        self.assertEqual(self.call("get", revision=3), original)
        self.assertEqual(self.call("history")["versions"][0]["author"], "MCP")
        chord = self.perform(4, start=240, end=241, articulation="inherit", velocity_start=95, velocity_end=1)
        self.assertEqual(chord["tracks"][0]["notes"][1:3], [dict(n, velocity=95) for n in notes[1:3]])
        self.assertEqual(self.call("undo", revision=5)["tracks"], saved["tracks"])

    def test_velocity_only_fade_keeps_overrides_and_exact_song_bounds(self):
        notes = [note(0), note(780, articulation="tenuto"), note(780, 64), note(1560)]
        self.start(notes)
        saved = self.perform(2, start=0, end=1920, velocity_start=127, velocity_end=1)
        self.assertEqual(
            saved["tracks"][0]["notes"],
            [dict(n, velocity=v) for n, v in zip(notes, (127, 64, 64, 1), strict=True)],
        )

    def test_invalid_or_stale_phrase_never_advances_history(self):
        saved = self.start([note(0)])
        valid = {"start": 0, "end": 1920, "articulation": "accent"}
        for override in [
            {"start": -1},
            {"start": 0.0},
            {"start": True},
            {"end": 0},
            {"end": 1921},
            {"pitch": False},
            {"pitch": 128},
            {"articulation": []},
            {"articulation": None},
            {"articulation": "vibrato"},
            {"velocity_end": 1},
            {"velocity_start": 0, "velocity_end": 127},
            {"velocity_start": 1, "velocity_end": 128},
            {"velocity_start": True, "velocity_end": 1},
            {"notes": []},
        ]:
            with self.subTest(override=override):
                with self.assertRaises(ScoreError) as error:
                    self.perform(2, **(valid | override))
                self.assertEqual(error.exception.status, 400)
        with self.assertRaises(ScoreError):
            self.perform(2, start=0, end=100)
        for status, override in [
            (422, {"pitch": 62}),
            (422, {"start": 1}),
            (409, {"revision": 1}),
            (404, {"owner": "other"}),
            (404, {"track_id": "absent"}),
        ]:
            with self.subTest(override=override):
                with self.assertRaises(ScoreError) as error:
                    self.call("perform", **(valid | {"track_id": "lead", "revision": 2} | override))
                self.assertEqual(error.exception.status, status)
        self.assertEqual(self.call("get"), saved)

    def test_invalid_per_note_and_recorded_data_fail_atomically(self):
        saved = self.start([note(0)])
        for track in [
            {"notes": [note(0, articulation=None)]},
            {"notes": [note(0, articulation="inherit")]},
            {"notes": [note(0, articulation={"patch": "piano"})]},
            {"notes": [note(0, patch="piano")]},
            {
                "takes": [
                    {"name": "First", "start": 0, "length": 480, "notes": [note(0, articulation="short")]}
                ]
            },
            {"expression": None},
            {"expression": [{"tick": 0}]},
            {"expression": points((0, 128))},
            {"modulation": points((0, -1))},
            {"modulation": points((20, 5), (20, 6))},
            {"pitch_bend": points((0, -201))},
            {"pitch_bend": points((0, 201))},
            {"expression": points((0, False))},
            {"expression": points((1921, 1))},
            {"expression": points((120, 3), (100, 4))},
            {"expression": [{"tick": 0, "value": 1, "extra": 1}]},
            {"modulation": points(*((t, 1) for t in range(1025)))},
            {"instrument": "audio", "notes": [], "expression": points((0, 64))},
        ]:
            with self.subTest(field=next(iter(track))):
                with self.assertRaises(ScoreError) as error:
                    self.call("edit", revision=2, track_id="lead", track=track)
                self.assertEqual(error.exception.status, 400)
        self.assertEqual(self.call("get"), saved)

    def test_capture_curves_and_take_in_one_edit_then_round_trip_midi(self):
        notes = [note(0, articulation="staccato"), note(480, articulation="marcato"), note(960)]
        take = {"name": "Pass one", "start": 0, "length": 1440, "notes": notes}
        lanes = {
            "expression": points((0, 127), (240, 0), (1920, 78)),
            "modulation": points((15, 0), (79, 127)),
            "pitch_bend": points((0, -200), (481, 17), (959, 200), (1440, 0)),
        }
        captured = self.start(notes, takes=[take], **lanes)
        self.assertEqual(self.call("get", author="MCP"), captured)
        edited = self.perform(2, start=0, end=1920, articulation="natural")
        self.assertEqual(edited["tracks"][0]["takes"], [take])
        self.assertEqual(self.call("undo", revision=3)["tracks"], captured["tracks"])
        data = self.call("midi", author="MCP", revision=4)
        imported = self.call("import_midi", title="Playback", midi_base64=b64encode(data).decode())
        (part,) = imported["tracks"]
        for lane, curve in lanes.items():
            self.assertEqual(part[lane], curve)
        self.assertEqual(
            part["notes"], [dict(note(0), length=151), dict(note(480), length=245, velocity=116), note(960)]
        )
        self.assertEqual(self.call("get")["tracks"], captured["tracks"])

    def add_sample(self, key, hz):
        """A tiny local sample with a known frequency and a verifiable market receipt."""
        audio = BytesIO()
        with wave.open(audio, "wb") as sound:
            sound.setparams((1, 2, 44100, 0, "NONE", ""))
            sound.writeframes(
                b"".join(
                    struct.pack("<h", round(9000 * math.sin(math.tau * hz * i / 44100))) for i in range(22050)
                )
            )
        data = audio.getvalue()
        sample = Sample("key.wav", len(data), sha256(data).hexdigest(), 60, 48, 84)
        offer = OFFERS[key]._replace(samples=(sample,))
        self.enterContext(patch.dict(OFFERS, {key: offer}))
        folder = self.root / key
        folder.mkdir()
        (folder / "note000.wav").write_bytes(data)
        (folder / "instrument.sfz").write_bytes(market._map(offer, offer.samples))
        (folder / "receipt.json").write_bytes(market._receipt(key))
        self.assertTrue(market.installed(key))

    def test_missing_technique_and_history_protect_active_and_archived_patches(self):
        self.enterContext(patch.object(market, "sfizz_root", return_value=self.root))
        self.add_sample("vcsl_vibes_soft", 220)
        self.start([note(0)], "vcsl_vibes_soft")

        def status(key):
            return self.call("instrument_status", owner="operator", instrument=key)["instrument"]

        def hard_choice():
            return next(a for a in status("vcsl_vibes_soft")["articulations"] if a["id"] == "hard")

        self.assertFalse(hard_choice()["installed"])
        with self.assertRaises(ScoreError) as error:
            self.perform(2, start=0, end=480, articulation="hard")
        self.assertEqual(error.exception.status, 422)
        self.add_sample("vcsl_vibes_hard", 440)
        self.add_sample("vcsl_vibes_bowed", 880)
        self.assertTrue(hard_choice()["installed"])
        self.assertFalse(status("vcsl_vibes_bowed")["protected"])
        self.perform(2, start=0, end=480, articulation="hard")
        take = {"name": "Alternate", "start": 0, "length": 480, "notes": [note(0, articulation="bowed")]}
        used = self.call("edit", revision=3, track_id="lead", track={"takes": [take]})
        self.call("edit", revision=4, remove_id="lead")
        for key in ("vcsl_vibes_soft", "vcsl_vibes_hard", "vcsl_vibes_bowed"):
            with self.subTest(voice=key):
                self.assertTrue(status(key)["protected"])
                with self.assertRaisesRegex(ScoreError, "saved project"):
                    self.call("instrument_remove", owner="operator", instrument=key)
        recovered = self.call("restore", revision=5, source_revision=4, track_id="lead")
        self.assertEqual(recovered["tracks"], used["tracks"])

    def stem(self, revision):
        import numpy as np

        with wave.open(
            BytesIO(self.call("render", author="MCP", revision=revision, track_id="lead")), "rb"
        ) as wav:
            self.assertEqual(wav.getparams()[:3], (2, 2, 44100))
            return np.frombuffer(wav.readframes(wav.getnframes()), "<i2").reshape(-1, 2)

    @unittest.skipUnless(find_spec("numpy") and composer_sfz._root(), "needs NumPy and sfizz_render")
    def test_sfizz_later_technique_leaves_the_entire_prior_stem_bit_identical(self):
        import numpy as np

        self.add_sample("vcsl_vibes_soft", 220)
        self.add_sample("vcsl_vibes_hard", 440)
        self.start([note(0), note(960)], "vcsl_vibes_soft")
        before = self.stem(2)
        self.perform(2, start=960, end=1920, articulation="hard")
        after = self.stem(3)
        self.assertGreater(np.max(before[:44100]), 100)
        np.testing.assert_array_equal(after[:44100], before[:44100])
        for signal, hz in ((before, 220), (after, 440)):
            spectrum = np.abs(np.fft.rfft(signal[45000:56025, 0]))
            self.assertAlmostEqual(spectrum.argmax() * 4, hz, delta=4)
        self.call("undo", revision=3)
        np.testing.assert_array_equal(self.stem(4), before)

    @unittest.skipUnless(find_spec("numpy") and composer_sfz._root(), "needs NumPy and sfizz_render")
    def test_sfizz_bend_and_expression_reach_both_techniques(self):
        import numpy as np

        self.add_sample("vcsl_vibes_soft", 220)
        self.add_sample("vcsl_vibes_hard", 440)
        self.start([note(0), note(960, articulation="hard")], "vcsl_vibes_soft", pitch_bend=points((0, 200)))
        bent = self.stem(2)
        for start, hz in ((0, 220), (44100, 440)):
            spectrum = np.abs(np.fft.rfft(bent[start + 900 : start + 11925, 0]))
            self.assertAlmostEqual(spectrum.argmax() * 4, hz * 2 ** (2 / 12), delta=4)
        self.call(
            "edit", revision=2, track_id="lead", track={"expression": points((0, 0), (479, 0), (960, 127))}
        )
        shaped = self.stem(3)
        self.assertFalse(shaped[:18000].any())
        np.testing.assert_array_equal(shaped[44100:], bent[44100:])

    @unittest.skipUnless(find_spec("numpy"), "needs NumPy")
    def test_fluidsynth_expression_bend_and_modulation_change_the_stem(self):
        import numpy as np

        synth = Path(os.environ.get("SOUND_COMPOSER_FLUID", "/usr/bin/fluidsynth"))
        bank = Path(os.environ.get("SOUND_COMPOSER_BANK", "/usr/share/sounds/sf2/FluidR3_GM.sf2"))
        if not (synth.is_file() and bank.is_file()):
            self.skipTest("needs FluidSynth and a General MIDI SoundFont")
        self.start([note(0), note(960)], gain_db=-6)
        original = self.stem(2)
        self.assertGreater(np.max(original), 100)
        for lane, value in (("pitch_bend", 200), ("modulation", 127), ("expression", 0)):
            with self.subTest(lane=lane):
                rev = self.call("get")["revision"]
                self.call("edit", revision=rev, track_id="lead", track={lane: points((0, value))})
                changed = self.stem(rev + 1)
                self.assertFalse(np.array_equal(changed, original))
                if lane == "expression":
                    self.assertFalse(changed.any())
                self.call("undo", revision=rev + 1)
                np.testing.assert_array_equal(self.stem(rev + 2), original)

    def test_new_chamber_copy_and_undo_preserve_all_twenty_desks(self):
        from studio.composer_light import CHAMBER_REQUIRED, settings
        from studio.composer_performance import patches

        with patch.dict("studio.composer.PROGRAMS", {i: (i, 0) for i in CHAMBER_REQUIRED}):
            s = self.call("create", template="light_chamber", title="Chamber")
            self.project = s["project_id"]
            self.assertEqual(len(s["tracks"]), 20)
            self.assertEqual(sum(len(t["notes"]) for t in s["tracks"]), 3479)
            self.assertEqual(set.union(*(patches(t) for t in s["tracks"])), CHAMBER_REQUIRED)
            self.assertEqual(s["conductor"], settings()["conductor"])
            self.assertNotIn("pitch_mode", s["tracks"][15])
            edit = self.call("perform", revision=1, track_id="detail", start=11578, end=16250, phrasing="bow")
            self.assertNotEqual(edit["tracks"][15]["notes"], s["tracks"][15]["notes"])
            for i, track in enumerate(s["tracks"]):
                if i != 15:
                    self.assertEqual(track, edit["tracks"][i])
            self.assertEqual(self.call("undo", revision=2)["tracks"], s["tracks"])
            self.assertEqual(self.call("get", revision=1), s)
        with patch.dict("studio.composer.PROGRAMS", {}, clear=True), self.assertRaises(ScoreError):
            self.call("create", template="light_chamber", title="Missing")

    def test_rephrased_and_iowa_performances_create_independent_copies(self):
        from studio.composer_light import CHAMBER_REQUIRED, IOWA_SOLOISTS

        def catalog():
            return command(self.store, "player", "MCP", {"action": "list"})

        def pitches(score):
            return sorted(
                (n["pitch"], n["start"], n["length"])
                for t in score["tracks"] for n in t["notes"]
            )

        ready = set(IOWA_SOLOISTS) - {"iowa_horn"}
        required = {key: (key, 0) for key in CHAMBER_REQUIRED}
        with patch.dict("studio.composer.PROGRAMS", required), patch.object(
            market, "installed", side_effect=ready.__contains__
        ):
            available = catalog()
            self.assertTrue(available["light_rephrased"])
            self.assertFalse(available["light_at_the_door"])
            with self.assertRaisesRegex(ScoreError, "Iowa"):
                self.call("create", template="light_at_the_door", title="Missing")
            first = self.call("create", author="MCP", template="light_rephrased", title="Rephrased")
            ready.add("iowa_horn")
            self.assertTrue(catalog()["light_at_the_door"])
            second = self.call("create", template="light_at_the_door", title="At the Door")
            self.assertEqual((len(first["tracks"]), len(second["tracks"])), (20, 22))
            self.assertEqual(len(pitches(first)), 3479)
            self.assertEqual(pitches(first), pitches(second))
            self.assertEqual(first["conductor"], second["conductor"])
            self.assertNotEqual(first["project_id"], second["project_id"])
            self.assertTrue(ready <= {t["instrument"] for t in second["tracks"]})
            self.project = first["project_id"]
            self.assertEqual(self.call("get"), first)

    def melody(self, inst, notes, **extra):
        return self.call(
            "edit",
            revision=1,
            track_id="lead",
            track=dict(instrument=inst, notes=notes, **extra),
            settings=dict(bars=5, bpm=90, conductor=[dict(bar=3, bpm=145, beats=3, unit=4, ramp=True)]),
        )

    def test_bow_changes_follow_time_and_preserve_reattacks_and_rests(self):
        from studio.composer_clock import Clock
        from studio.composer_midi import parse_midi

        notes = [dict(note(i * 480, p), length=480) for i, p in enumerate([52, 54, 54, 65, 63, 57])]
        notes[4]["length"] = 140
        clock = Clock(self.melody("violin", notes[::-1]))
        body = dict(start=0, end=2400, phrasing="bow")
        s = self.perform(2, **body)
        played = s["tracks"][-1]["notes"]
        self.assertEqual([n["start"] for n in played], [n["start"] for n in notes[::-1]])

        def gap(index):
            n = played[::-1][index]
            return clock.seconds(notes[index + 1]["start"]) - clock.seconds(n["start"] + n["length"])

        self.assertAlmostEqual(gap(0), -0.028, delta=0.002)
        self.assertAlmostEqual(gap(1), 0.035, delta=0.002)
        self.assertAlmostEqual(gap(2), 0.054, delta=0.002)
        self.assertEqual(played[:2], notes[::-1][:2])
        self.assertEqual(self.perform(3, **body)["tracks"], s["tracks"])
        self.assertEqual(parse_midi(composer_audio.midi(s))["tracks"][0]["notes"], played[::-1])

    @unittest.skipUnless(find_spec("numpy"), "Needs NumPy")
    def test_breath_break_and_optional_expression_across_tempo_changes(self):
        from studio.composer_clock import Clock
        from studio.composer_midi import parse_midi

        notes = [dict(note(i * 480, 60 + i % 5), length=480) for i in range(14)]
        curve = points((0, 101), (240, 118), (1300, 91), (6300, 83))
        before = self.melody("oboe", notes, expression=curve)
        body = dict(start=480, end=6240, phrasing="breath")
        dry = self.perform(2, **body)["tracks"][-1]
        self.assertEqual(dry["expression"], curve)
        clock = Clock(before)
        gaps = [
            clock.seconds(n["start"] + 480) - clock.seconds(n["start"] + n["length"]) for n in dry["notes"]
        ]
        self.assertEqual(sum(abs(g - 0.145) < 0.002 for g in gaps), 2)
        shaped = self.perform(3, **body, expression_peak=103)
        part = shaped["tracks"][-1]
        self.assertEqual(part["notes"], dry["notes"])
        lane = part["expression"]
        self.assertEqual(lane[:2], curve[:2])
        self.assertEqual(lane[-1], curve[-1])
        self.assertNotIn(curve[2], lane)
        self.assertIn(103, [p["value"] for p in lane])
        self.assertEqual(self.perform(4, **body, expression_peak=103)["tracks"], shaped["tracks"])
        self.assertEqual(parse_midi(composer_audio.midi(shaped))["tracks"][-1]["expression"], lane)

    def test_wrong_voice_conflicts_chords_and_stale_writes_leave_history_unchanged(self):
        initial = self.start([note(0, 52), note(480, 56), note(480, 61)], "horn")
        base = dict(start=0, end=480, phrasing="breath")
        for changes in (
            dict(phrasing="bow"),
            dict(phrasing={}),
            dict(phrasing=True),
            dict(expression_peak=128),
            dict(expression_peak=True),
            dict(expression_peak=0),
            dict(pitch=52),
            dict(articulation="staccato"),
            dict(articulation="slur"),
            dict(end=960),
        ):
            with self.subTest(changes=changes), self.assertRaises(ScoreError):
                self.perform(2, **(base | changes))
        with self.assertRaises(ScoreError):
            self.perform(1, **base)
        with self.assertRaises(ScoreError):
            self.perform(2, start=0, end=480, articulation="accent", expression_peak=88)
        with self.assertRaises(ScoreError):
            self.call("edit", revision=2, track_id="lead", track=dict(pitch_mode="legacy"))
        self.assertEqual(self.call("get"), initial)

    @unittest.skipUnless(find_spec("numpy"), "Needs NumPy")
    def test_bigcat_scaling_changes_sampler_only_and_native_mode_is_isolated(self):
        from studio import composer_performance as performance

        with (
            patch.dict("studio.composer.PROGRAMS", {"bigcat_cello": ("Cello", 42)}),
            patch.object(composer_sfz, "is_available", return_value=True),
        ):
            s = self.start(
                [note(0, 54), note(480, 55), note(960, 59)], "bigcat_cello", pitch_bend=points((0, 50))
            )
            t = s["tracks"][-1]
            self.assertEqual(t["pitch_mode"], "cents")

            def wheel(track):
                msg = next(performance.pitch_events(track, 0, 960, 90))[2]
                return msg[1] + 128 * msg[2] - 8192

            legacy = dict(t)
            del legacy["pitch_mode"]
            self.assertEqual(wheel(legacy), 2048)
            self.assertEqual(wheel(t), 341)
            self.assertEqual(wheel(dict(t, instrument="bigcat_plucked")), 341)
            events = composer_audio._events
            self.assertEqual(events(t, 0, 1440, export=True), events(legacy, 0, 1440, export=True))
            edit = self.perform(2, start=0, end=960, phrasing="connect")["tracks"][-1]
            slur, plain = performance.voices(edit, 1440)
            self.assertGreater(slur["notes"][0]["length"], 480)
            self.assertEqual(len(slur["notes"]), 2)
            control = bytes([176, 107, 20])
            self.assertIn((0, 4, control), events(slur, 0, 1440))
            self.assertNotIn((0, 4, control), events(plain, 0, 1440))
            self.assertNotIn((0, 4, control), events(edit, 0, 1440, export=True))
            changed = self.call(
                "edit", revision=3, track_id="lead", track=dict(instrument="violin", notes=t["notes"])
            )
            self.assertNotIn("pitch_mode", changed["tracks"][-1])

    @unittest.skipUnless(
        find_spec("numpy") and composer_sfz.is_available("bigcat_cello"), "Needs Bigcat and sfizz"
    )
    def test_actual_bigcat_pitch_and_legato_on_a_sounding_note(self):
        import numpy as np
        from studio.composer import new_track

        t = new_track("line", "Open G", "bigcat_cello")
        t["notes"] = [dict(note(0, 55), length=1020), dict(note(960, 57), length=840)]

        def render(track):
            return composer_audio._synth(dict(bpm=120, beats=4, unit=4), track, 2 * 44100)[:, 0]

        def f0(wave):
            window = wave[7500:26300].astype(float)
            spectrum = abs(np.fft.rfft(np.hanning(len(window)) * window, 131072))
            return (450 + int(spectrum[450:650].argmax())) * 44100 / 131072

        plain = render(t)
        bent = render(dict(t, pitch_bend=points((0, 50))))
        self.assertAlmostEqual(1200 * math.log2(f0(bent) / f0(plain)), 50, delta=5)
        native = render(dict(t, native_legato=True))
        np.testing.assert_array_equal(native[:43500], plain[:43500])
        self.assertGreater(np.std(native[48000:71000]), 1e-4)
        self.assertGreater(np.std(native[44200:47200] - plain[44200:47200]), 1e-4)
