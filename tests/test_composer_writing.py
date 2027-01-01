"""Bar-aware authoring through the same immutable score transaction as manual edits."""

import unittest
import wave
from base64 import b64encode
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory

from studio.composer import ScoreError, command
from studio.library import Library


def note(start, pitch=60, length=240, velocity=90, **kw):
    return dict(start=start, pitch=pitch, length=length, velocity=velocity, **kw)


def conductor(bar, beats=3, unit=4, bpm=108):
    return dict(bar=bar, beats=beats, unit=unit, bpm=bpm, ramp=True)


class Writing(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(TemporaryDirectory()))
        self.store = Library(root / "score.sqlite")
        self.project = self.call("create", title="The bridge", template="empty")["project_id"]

    def call(self, action, *, author="Studio", owner="player", **kw):
        if action not in ("create", "import_audio", "source"):
            kw["project_id"] = self.project
        return command(self.store, owner, author, dict(action=action, **kw))

    def start(self, instrument="piano", *, settings=None, **track):
        return self.call(
            "edit",
            revision=1,
            settings=settings or {},
            track_id="lead",
            track=dict(instrument=instrument, **track),
        )

    def test_progression_adapts_to_new_key_and_meter(self):
        self.start(
            settings=dict(
                keys=[dict(bar=3, tonic=2, mode="minor")],
                conductor=[conductor(3, beats=7, unit=8)],
            )
        )
        before = self.call(
            "edit", revision=2, track_id="other", track=dict(instrument="cello", notes=[note(240)])
        )
        args = dict(
            track_id="lead",
            bar=1,
            repeats=2,
            chords=[
                dict(degree=1, inversion=1),
                dict(degree=5, quality="7", octave=3, inversion=3, velocity=104),
            ],
        )
        after = self.call("chords", author="MCP", revision=3, **args)
        expected = [
            *[note(0, p, 1920, 84) for p in (64, 67, 72)],
            *[note(1920, p, 1920, 104) for p in (65, 67, 71, 74)],
            *[note(3840, p, 1680, 84) for p in (65, 69, 74)],
            *[note(5520, p, 1680, 104) for p in (67, 69, 73, 76)],
        ]
        self.assertEqual(after["tracks"][0], dict(before["tracks"][0], notes=expected))
        self.assertEqual(after["tracks"][1], before["tracks"][1])
        self.assertEqual(self.call("history")["versions"][0]["author"], "MCP")
        with self.assertRaises(ScoreError) as stale:
            self.call("chords", revision=3, **args)
        self.assertEqual(stale.exception.status, 409)
        self.assertEqual(self.call("undo", revision=4), dict(before, revision=5))
        self.assertEqual(self.call("chords", revision=5, **args), dict(after, revision=6))

    def test_triad_degree_wraps_and_replace_is_bar_local(self):
        outside = [note(0), note(3840)]
        self.start(notes=outside + [note(1920, 71)])
        args = dict(track_id="lead", bar=2, chords=[dict(degree=7)])
        with self.assertRaisesRegex(ScoreError, "already exists"):
            self.call("chords", revision=2, **args)
        changed = self.call("chords", revision=2, replace=True, **args)
        self.assertEqual(
            changed["tracks"][0]["notes"], outside + [note(1920, p, 1920, 84) for p in (71, 74, 77)]
        )
        with self.assertRaises(ScoreError) as foreign:
            self.call("chords", owner="peer", revision=3, **args)
        self.assertEqual(foreign.exception.status, 404)

    def test_swing_steps_fill_and_clear_preserve_other_pitches(self):
        other = [note(100, 37), note(140, 50), note(3360, 36)]
        start = self.start(
            "brush_kit", notes=other + [note(520, 36), note(2320, 50)], settings={"conductor": [conductor(2)]}
        )
        args = dict(
            track_id="lead",
            bar=1,
            steps=4,
            repeats=2,
            swing=25,
            rows=[dict(pitch=36, hits=[110, 73, 0, 0]), dict(pitch=42, hits=[0, 0, 0, 65])],
        )
        changed = self.call("drums", revision=2, fill=True, replace=True, **args)
        adds = [
            note(0, 36, 120, 110),
            note(600, 36, 120, 73),
            note(1560, 42, 120, 65),
            note(1920, 36, 120, 110),
            note(2370, 36, 120, 73),
            note(2370, 50, 120, 88),
            note(2640, 47, 120, 100),
            note(3090, 42, 120, 65),
            note(3090, 45, 120, 112),
        ]
        self.assertEqual(changed["tracks"][0], dict(start["tracks"][0], notes=other + adds))
        args["rows"] = [dict(pitch=36, hits=[0] * 4)]
        cleared = self.call("drums", revision=3, replace=True, **args)
        self.assertEqual(cleared["tracks"][0]["notes"], other + [n for n in adds if n["pitch"] != 36])
        self.assertEqual(self.call("undo", revision=4), dict(changed, revision=5))

    def test_densest_bar_keeps_the_final_step_inside_and_limits_expansion(self):
        self.start("drums", settings=dict(beats=1, unit=16, bars=64))
        args = dict(track_id="lead", bar=1, steps=32, rows=[dict(pitch=36, hits=[90] * 32)], swing=75)
        result = self.call("drums", revision=2, **args)
        notes = result["tracks"][0]["notes"]
        self.assertEqual(len({n["start"] for n in notes}), 32)
        self.assertEqual(notes[-1]["start"] + notes[-1]["length"], 120)
        args["rows"] = [dict(pitch=p, hits=[90] * 32) for p in range(36, 68)]
        with self.assertRaises(ScoreError):
            self.call("drums", revision=3, repeats=64, **args)
        self.assertEqual(self.call("get"), result)

    def test_humanize_replays_seed_and_preserves_ties_chords_and_exterior(self):
        notes = [
            note(0),
            note(1920, velocity=1),
            note(1920, 64, velocity=127),
            note(1921),
            note(2250, articulation="legato"),
            note(3330, length=360),
            note(3360),
        ]
        initial = self.start(notes=notes, settings=dict(conductor=[conductor(2)]))
        args = dict(first=2, last=2, timing=120, velocity=32, seed=119, track_id="lead")
        before = self.call("humanize", revision=2, **args)
        values = before["tracks"][0]["notes"]
        self.assertNotEqual(values, notes)
        self.assertEqual((values[0], values[-1]), (notes[0], notes[-1]))
        self.assertEqual(values[1]["start"], values[2]["start"])
        self.assertLess(values[2]["start"], values[3]["start"])
        self.assertEqual(values[4]["articulation"], "legato")
        self.assertEqual(values[-2]["start"] + values[-2]["length"], 3690)
        for source, value in zip(notes[1:-1], values[1:-1], strict=True):
            self.assertTrue(1920 <= value["start"] < 3360)
            self.assertLessEqual(abs(value["start"] - source["start"]), 120)
            self.assertLessEqual(abs(value["velocity"] - source["velocity"]), 32)
        self.assertEqual(self.call("undo", revision=3), dict(initial, revision=4))
        self.assertEqual(self.call("humanize", revision=4, author="MCP", **args), dict(before, revision=5))

    def test_repeat_across_parts_copies_curves_regions_and_whole_audio(self):
        sections = [dict(bar=1, name="Theme"), dict(bar=2, name="Answer")]
        keys = [dict(bar=2, tonic=3, mode="minor")]
        retained_take = dict(name="Take 1", start=0, length=480, notes=[note(0)])
        beginning = [note(120, articulation="accent"), note(1800, 65, 420)]
        initial = self.start(
            notes=beginning + [note(2750)],
            settings=dict(sections=sections, bars=2, keys=keys),
            regions=[dict(name="Theme", start=0, length=1920)],
            takes=[retained_take],
            automation=[dict(tick=0, db=-6), dict(tick=480, db=0), dict(tick=2500, db=-3)],
            expression=[dict(tick=0, value=90), dict(tick=960, value=120)],
        )
        self.call("edit", revision=2, track_id="bass", track=dict(instrument="bass", notes=[note(0, 36)]))
        wav = BytesIO()
        with wave.open(wav, "wb") as f:
            f.setparams((1, 2, 8000, 0, "NONE", ""))
            f.writeframes(b"\x80\x02" * 8000)
        asset = self.call(
            "import_audio",
            title="Guide",
            upload_id="a" * 32,
            kind="recording",
            offset_bytes=0,
            audio_base64=b64encode(wav.getvalue()).decode(),
            final=True,
        )["asset"]
        prior = self.call("add_audio", revision=3, track_id="guide", take_id=asset["take_id"], start=120)
        copied = self.call("repeat_section", revision=4, bar=1, destination=3, name="Reprise", author="MCP")
        self.assertEqual(copied["bars"], 3)
        self.assertEqual(copied["keys"], keys)
        self.assertEqual(copied["sections"], sections + [dict(bar=3, name="Reprise")])
        lead, bass, guide = copied["tracks"]
        self.assertEqual(
            lead["notes"],
            initial["tracks"][0]["notes"] + [note(3960, articulation="accent"), note(5640, 65, 120)],
        )
        self.assertEqual(lead["regions"][-1], dict(name="Theme", start=3840, length=1920))
        self.assertEqual(lead["takes"], [retained_take])
        self.assertEqual(bass["notes"], [note(0, 36), note(3840, 36)])
        self.assertEqual(guide["clips"][1], dict(guide["clips"][0], start=3960))
        self.assertIn(dict(tick=4320, db=0), lead["automation"])
        self.assertIn(dict(tick=4800, value=120), lead["expression"])
        self.assertIn(dict(tick=3839, value=120), lead["expression"])
        self.assertEqual(self.call("undo", revision=5), dict(prior, revision=6))
        self.assertEqual(self.call("source", take_id=asset["take_id"]), wav.getvalue())

    def test_repeat_refuses_collisions_meter_mismatch_and_overflow_atomically(self):
        prior = self.start(
            notes=[note(0), note(4200)],
            settings=dict(
                sections=[dict(bar=1, name="Verse"), dict(bar=2, name="Return")], conductor=[conductor(4)]
            ),
        )
        for fields in [dict(bar=1, destination=d) for d in (1, 2, 3, 4, 513, False)] + [
            dict(bar=3, destination=5),
            dict(bar=1, destination=4, name=""),
            dict(bar=True, destination=4),
        ]:
            with self.subTest(fields=fields), self.assertRaises(ScoreError):
                self.call("repeat_section", revision=2, **fields)
        self.assertEqual(self.call("get"), prior)

    def test_malformed_edits_do_not_write_or_cross_instrument_types(self):
        self.start()
        self.call("edit", revision=2, track_id="kit", track=dict(instrument="drums"))
        before = self.call("edit", revision=3, track_id="audio", track=dict(instrument="audio"))
        beat = dict(pitch=37, hits=[0, 1, 127, 0])
        for action, base, variants in [
            (
                "chords",
                dict(track_id="lead", bar=2, chords=[dict(degree=1)]),
                [
                    dict(track_id="kit"),
                    dict(track_id="audio"),
                    dict(bar=True),
                    dict(repeats=17),
                    dict(replace=1),
                    dict(chords=[]),
                    dict(chords=[dict(degree=True)]),
                    dict(chords=[dict(degree=1, octave=7)]),
                    dict(chords=[dict(degree=2, quality=[])]),
                    dict(chords=[dict(degree=3, inversion=3)]),
                    dict(chords=[dict(degree=5, velocity=128)]),
                ],
            ),
            (
                "drums",
                dict(track_id="kit", bar=2, steps=4, rows=[beat]),
                [
                    dict(track_id="lead"),
                    dict(track_id="audio"),
                    dict(fill=1),
                    dict(swing=-1),
                    dict(steps=3),
                    dict(rows=[beat, beat]),
                    dict(rows=[dict(beat, pitch=[])]),
                    dict(rows=[dict(beat, hits=[0] * 5)]),
                    dict(rows=[dict(beat, hits=[0, True, 0, 0])]),
                    dict(rows=[dict(beat, hits=[0, 1, 128, 0])]),
                ],
            ),
            (
                "humanize",
                dict(track_id="lead", first=1, last=2, seed=1, timing=2, velocity=3),
                [
                    dict(seed=-1),
                    dict(first=3),
                    dict(timing=0, velocity=0),
                    dict(velocity=False),
                    dict(timing=121),
                    dict(track_id="audio"),
                    dict(seed=0),
                ],
            ),
        ]:
            for change in variants:
                with self.subTest(action=action, change=change), self.assertRaises(ScoreError):
                    self.call(action, revision=4, **(base | change))
        self.assertEqual(self.call("get"), before)
