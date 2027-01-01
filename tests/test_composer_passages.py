"""Audition a passage in place. No second score, saved mix or project edits."""

import base64
import unittest
import wave
from copy import deepcopy
from importlib.util import find_spec
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from studio import composer_audio as audio
from studio.composer import ScoreError, command, new_track
from studio.composer_clock import Clock
from studio.library import Library


class Passages(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.store = Library(Path(temp.name) / "composer.sqlite")
        self.initial = command(
            self.store,
            "artist",
            "Studio",
            {"action": "create", "title": "Song", "template": "quartet"},
        )

    def call(self, action, owner="artist", **body):
        return command(
            self.store,
            owner,
            "MCP",
            dict(project_id=self.initial["project_id"], action=action, **body),
        )

    def test_bad_passages_and_private_versions_never_launch_a_sampler(self):
        args = {"start_tick": 0, "end_tick": 100}
        with patch.object(audio, "render") as render:
            for fields in [
                {"start_tick": 0},
                {"end_tick": 1},
                {"start_tick": 0, "end_tick": 0},
                {"start_tick": -1, "end_tick": 1},
                {"start_tick": True, "end_tick": 200},
                {"start_tick": 1, "end_tick": 1.5},
                {"start_tick": 0, "end_tick": 10**8},
                {"solo": True, "track_id": "piano"},
                dict(args, solo=False),
                dict(args, track_id="piano", solo=1),
                dict(args, listen=True),
                dict(args, source_revision=1),
                dict(args, track_id="missing", solo=False),
                dict(args, track_id="piano", bus_id="group"),
            ]:
                with self.subTest(fields=fields), self.assertRaises(ScoreError):
                    self.call("render", revision=1, **fields)
            with self.assertRaises(ScoreError) as error:
                self.call("render", owner="peer", revision=1, **args)
            self.assertEqual(error.exception.status, 404)
            render.assert_not_called()
        self.assertEqual(self.call("get"), self.initial)

    @unittest.skipUnless(find_spec("numpy"), "Requires the Composer mixer.")
    def test_cold_orchestral_mix_has_extra_time_but_short_scores_stay_bounded(self):
        score = dict(self.initial, bars=120)
        with patch.object(audio, "RATE", 128), patch.object(audio, "time") as timer, patch.object(
            audio, "_perform", return_value=None
        ):
            # Budget is checked before each track, including the last one.
            timer.monotonic.side_effect = [0, 1, 100, 188, 231]
            self.assertTrue(audio.render(self.store, "artist", score).startswith(b"RIFF"))
            for bars, elapsed in [(120, 361), (8, 61)]:
                timer.monotonic.side_effect = [0, elapsed]
                with self.assertRaisesRegex(ScoreError, "too long"):
                    audio.render(self.store, "artist", dict(score, bars=bars))

    def test_elapsed_limit_uses_conductor(self):
        score = self.call(
            "edit",
            revision=1,
            settings={
                "bpm": 240,
                "bars": 20,
                "conductor": [{"bar": 2, "bpm": 60, "beats": 4, "unit": 4, "ramp": False}],
            },
        )
        with patch.object(audio, "render", return_value=b"preview") as render:
            # One bar at 240, then 29 quarters at 60 = exactly 30s.
            self.call("render", revision=2, start_tick=0, end_tick=15840)
            render.assert_called_once_with(self.store, "artist", score, stem=False, window=(0, 15840))
            with self.assertRaisesRegex(ScoreError, "30 seconds"):
                self.call("render", revision=2, start_tick=0, end_tick=15841)

    def test_old_solo_switch_cannot_mute_the_current_accompaniment(self):
        self.call("edit", revision=1, track_id="piano", track={"solo": True, "pan": 17})
        current = self.call("edit", revision=2, track_id="piano", track={"solo": False, "pan": 45})
        with patch.object(audio, "render", return_value=b"preview") as render:
            self.call(
                "render",
                revision=3,
                track_id="piano",
                source_revision=2,
                start_tick=0,
                end_tick=480,
                solo=False,
            )
            expected = deepcopy(current)
            expected["tracks"][0]["pan"] = 17
            render.assert_called_once_with(self.store, "artist", expected, stem=False, window=(0, 480))
        self.assertTrue(self.call("get", revision=2)["tracks"][0]["solo"])

    def test_switch_between_context_and_solo_without_overwriting_other_parts(self):
        second = self.call("edit", revision=1, track_id="piano", track={"pan": 70})
        current = self.call("edit", revision=2, track_id="cello", track={"gain_db": -9})
        args = {"revision": 3, "track_id": "piano", "start_tick": 60, "end_tick": 1100}
        old = dict(args, source_revision=1)
        self.assertEqual(second["tracks"][0]["pan"], 70)
        with patch.object(audio, "render", return_value=b"preview") as render:
            for fields, stem in [
                (args, True),
                (dict(args, solo=False), False),
                (old, False),
                (dict(old, solo=True), True),
            ]:
                expected = deepcopy(current)
                if "source_revision" in fields:
                    expected["tracks"][0] = self.initial["tracks"][0]
                if stem:
                    expected["tracks"] = expected["tracks"][:1]
                self.call("render", **fields)
                render.assert_called_with(self.store, "artist", expected, stem=stem, window=(60, 1100))
        self.assertEqual(self.call("get"), current)
        self.assertEqual(len(self.call("history")["versions"]), 3)

    @unittest.skipUnless(find_spec("numpy"), "Needs NumPy")
    def test_sampler_rebases_held_voices_without_moving_curves(self):
        import numpy as np

        clock = Clock(self.initial)
        start, end = 9600, 11520
        length = clock.length
        part = new_track("held", "Hold", "strings")
        part.update(
            notes=[
                {"start": 0, "length": length, "pitch": 60, "velocity": 90},
                {"start": 0, "length": 100, "pitch": 67, "velocity": 84},
                {"start": start - 80, "length": 20, "pitch": 62, "velocity": 81},
                {"start": end, "length": 480, "pitch": 70, "velocity": 72},
            ],
            expression=[{"tick": 0, "value": 0}, {"tick": length, "value": 127}],
            pitch_bend=[{"tick": 0, "value": 0}, {"tick": length, "value": 200}],
            modulation=[{"tick": 11000, "value": 40}],
            automation=[{"tick": 0, "db": -12}, {"tick": length, "db": 0}],
        )
        score = dict(self.initial, tracks=[part])
        prior = deepcopy(score)

        def synth(score, voice, frames, *, clock):
            self.assertLess(frames, 6 * audio.RATE)
            self.assertEqual([n["pitch"] for n in voice["notes"]], [60, 62])
            self.assertEqual(voice["notes"][0]["start"], 0)
            self.assertEqual(
                sum(voice["notes"][0][k] for k in ("start", "length")),
                end - clock.origin,
            )
            self.assertAlmostEqual(voice["pitch_bend"][0]["value"], clock.origin / length * 200)
            self.assertAlmostEqual(voice["pitch_bend"][-1]["value"], end / length * 200)
            self.assertEqual([p["value"] for p in voice["modulation"]], [40] * 3)
            return np.full((frames, 2), 0.25, dtype="f")

        with patch.object(audio, "_synth", side_effect=synth):
            cut = audio.render(self.store, "artist", score, stem=True, window=(start, end))
        with wave.open(BytesIO(cut)) as wav:
            samples = np.frombuffer(wav.readframes(wav.getnframes()), "<i2")[::2]
        self.assertEqual(
            len(samples),
            round((clock.seconds(end) - clock.seconds(start)) * audio.RATE),
        )
        self.assertEqual((samples[0], samples[-1]), (0, 0))
        at = (start + end) / 2 / length
        self.assertAlmostEqual(
            samples[len(samples) // 2],
            round(0.25 * 32767 * at * 10 ** ((-12 + 12 * at) / 20)),
            delta=1,
        )
        self.assertEqual(prior, score)

    @unittest.skipUnless(find_spec("numpy") and find_spec("scipy"), "Needs a local audio runtime")
    def test_routed_audio_clips_and_automation_keep_their_place_across_a_ramp(self):
        import numpy as np

        result = self.call(
            "edit",
            revision=1,
            settings={"bars": 9, "conductor": [{"bar": 7, "bpm": 120, "beats": 3, "unit": 4, "ramp": True}]},
        )
        source = BytesIO()
        with wave.open(source, "wb") as wav:
            wav.setparams((1, 2, 16000, 0, "NONE", ""))
            wav.writeframes((np.sin(np.arange(16000 * 11) * 0.085) * 5000).astype("<i2").tobytes())
        clip = self.call(
            "import_audio",
            revision=2,
            upload_id="e" * 32,
            offset_bytes=0,
            final=True,
            audio_base64=base64.b64encode(source.getvalue()).decode(),
            track_id="guide",
            kind="recording",
            title="Guide",
        )
        self.assertEqual(clip["project"]["revision"], 3)
        self.call(
            "bus",
            revision=3,
            bus_id="guidebus",
            bus={
                "gain_db": -4,
            },
        )
        original = clip["project"]["tracks"][-1]["clips"][0]
        cue = dict(
            original,
            start=450,
            offset_ms=500,
            duration_ms=9500,
            gain_db=-4,
            processing={"fade_in_ms": 200},
        )
        here = self.call(
            "edit",
            revision=4,
            track_id="guide",
            track={
                "output": "guidebus",
                "clips": [cue],
                "delay": 30,
                "automation": [{"tick": 0, "db": -15}, {"tick": 9600, "db": 2}],
            },
        )
        clock = Clock(result)

        def signal(**args):
            raw = self.call("render", revision=5, bus_id="guidebus", **args)
            with wave.open(BytesIO(raw)) as wav:
                return np.frombuffer(wav.readframes(wav.getnframes()), "<i2").reshape(-1, 2)

        start, end = 5500, 7000
        a, b = [round(clock.seconds(t) * audio.RATE) for t in (start, end)]
        baseline = signal()[a:b]
        passage = signal(start_tick=start, end_tick=end)
        self.assertTrue(np.any(passage))
        self.assertEqual(passage.shape, baseline.shape)
        np.testing.assert_allclose(passage[200:-200], baseline[200:-200], atol=1)
        self.assertEqual(len(signal(start_tick=0, end_tick=1)), round(clock.seconds(1) * audio.RATE))
        self.assertEqual(self.call("get"), here)
