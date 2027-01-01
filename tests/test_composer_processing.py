"""Clip edits use the same DSP for audition, printing and shared Studio commands."""

import base64
from io import BytesIO
from pathlib import Path
import shutil
from tempfile import TemporaryDirectory
import wave
import subprocess
import unittest
from unittest.mock import patch

from studio.composer import ScoreError, command
from studio.queue import Store
from studio.composer_processing import process, validate_processing

try:
    import numpy as np
    import scipy.signal  # noqa: F401
except ImportError:
    np = None


class ParameterTests(unittest.TestCase):
    def test_settings_are_optional_and_bounded(self):
        validate_processing({})
        validate_processing(
            {"processing": dict(pitch_cents=-1200, fade_in_ms=240000, highpass_hz=0, gate_db=-80, hum_hz=60)}
        )
        for bad in (
            None,
            [],
            {"filter": "custom"},
            {"pitch_cents": False},
            {"gate_db": -81},
            {"pitch_cents": -1201},
            {"pitch_cents": 1201},
            {"highpass_hz": 301},
            {"hum_hz": 55},
            {"hum_hz": 50.0},
            {"gate_db": -19},
            {"fade_in_ms": 240001},
            {"fade_out_ms": -1},
        ):
            with self.subTest(bad=bad), self.assertRaises(ScoreError):
                validate_processing({"processing": bad})


@unittest.skipUnless(np is not None, "Audio processing requires NumPy and SciPy")
class ClipProcessingTests(unittest.TestCase):
    rate = 44100

    def apply(self, x, **p):
        return process(x, self.rate, {"processing": p})

    def test_baseline_unchanged_and_cpu_only_when_requested(self):
        x = np.ones((44100, 2), dtype="f")
        with patch("subprocess.run", side_effect=AssertionError("Unexpected pitch engine call")):
            self.assertIs(process(x, self.rate, {"gain_db": -20}), x)
            np.testing.assert_array_equal(self.apply(x, gate_db=-80, pitch_cents=0), x)
            y = self.apply(x, fade_in_ms=200, fade_out_ms=400)
            np.testing.assert_array_equal(x, 1)
            np.testing.assert_array_equal(y[[0, -1]], 0)
            np.testing.assert_array_equal(y[8820:26460], 1)
            np.testing.assert_allclose(y[[4410, -8821]], 0.5, atol=0.0001)
            # Crossed fades multiply after later trims, with no index overrun.
            z = self.apply(x[:80], fade_in_ms=5000, fade_out_ms=5000)
            self.assertLess(z.max(), 0.251)
            self.assertGreater(z.max(), 0.249)

    def test_gate_respects_stereo_and_has_release(self):
        x = np.ones((12 * self.rate, 2), dtype="f") * 0.0001
        x[self.rate : 2 * self.rate, 1] = 0.1
        y = self.apply(x, gate_db=-40)
        self.assertLess(abs(y[0, 0]), 2e-8)
        np.testing.assert_allclose(y[self.rate : 2 * self.rate], x[self.rate : 2 * self.rate])
        self.assertGreater(y[2 * self.rate + 100, 0], 5e-5)
        self.assertLess(y[-1, 0], 2e-8)

    def test_hum_and_rumble_removal(self):
        t = np.arange(2 * self.rate) / self.rate
        for hz in [50, 60]:
            x = sum(np.sin(t * f * 2 * np.pi) for f in (hz, 2 * hz, 3 * hz, 440, 10))[:, None]
            out = self.apply(x, hum_hz=hz, highpass_hz=80)
            peaks = np.abs(np.fft.rfft(out[-self.rate :, 0])) * 2 / self.rate
            self.assertGreater(peaks[440], 0.99)
            self.assertLess(max(peaks[hz], peaks[2 * hz], peaks[3 * hz]), 0.001)
            self.assertLess(peaks[10], 0.02)

    def test_ffmpeg_unavailable_is_an_explicit_error(self):
        with patch("subprocess.run", side_effect=FileNotFoundError):
            with self.assertRaises(ScoreError) as cm:
                self.apply(np.ones((440, 1)), pitch_cents=-100)
            self.assertEqual(cm.exception.status, 503)

    def test_edited_preview_matches_saved_stem_and_leaves_library_intact(self):
        with TemporaryDirectory() as temp:
            store = Store(Path(temp) / "studio.sqlite")

            def run(action, *, owner="sam", author="Studio", **kwargs):
                return command(store, owner, author, {"action": action, **kwargs})

            score = run("create", template="empty", title="Audio study")
            address = dict(project_id=score["project_id"], track_id="voice")
            original = BytesIO()
            with wave.open(original, "wb") as w:
                w.setparams((1, 2, self.rate, 0, "NONE", ""))
                pcm = (np.sin(2 * np.pi * 440 * np.arange(self.rate) / self.rate) * 0.6 * 32767).astype("<i2")
                w.writeframes(pcm.tobytes())
            upload = run(
                "import_audio",
                **address,
                revision=1,
                kind="recording",
                title="A4",
                upload_id="a" * 32,
                offset_bytes=0,
                final=True,
                audio_base64=base64.b64encode(original.getvalue()).decode(),
            )
            clip = upload["project"]["tracks"][0]["clips"][0]
            edited = dict(
                clip,
                gain_db=-3,
                offset_ms=20,
                duration_ms=880,
                processing=dict(fade_in_ms=260, fade_out_ms=160, hum_hz=60, highpass_hz=70, gate_db=-52),
            )
            preview = run("preview_clip", clip=edited)
            with self.assertRaises(ScoreError) as err:
                run("preview_clip", owner="other", clip=edited)
            self.assertEqual(err.exception.status, 404)
            with self.assertRaises(ScoreError):
                run(
                    "edit",
                    **address,
                    revision=2,
                    track={"clips": [dict(edited, processing={"pitch_cents": 1201})]},
                )
            self.assertEqual(run("get", project_id=score["project_id"])["revision"], 2)
            saved = run("edit", author="MCP", **address, revision=2, track={"clips": [edited]})
            self.assertEqual(saved["tracks"][0]["clips"], [edited])
            stem = run("render", **address, revision=3)
            self.assertEqual(stem[44 : len(preview)], preview[44:])
            self.assertEqual(run("source", take_id=clip["take_id"]), original.getvalue())
            restored = run("undo", project_id=score["project_id"], revision=3)
            self.assertEqual(restored["tracks"][0]["clips"], [clip])
            self.assertEqual(run("render", **address, revision=4), run("render", **address, revision=2))

    def test_real_shift_preserves_alignment_length_and_silence(self):
        if (
            shutil.which("/usr/bin/ffmpeg") is None
            or b"rubberband"
            not in subprocess.run(["/usr/bin/ffmpeg", "-hide_banner", "-filters"], capture_output=True).stdout
        ):
            self.skipTest("Optional Rubber Band filter unavailable")
        n = self.rate
        x = 0.3 * np.sin(2 * np.pi * 440 * np.arange(2 * n) / n)
        x = np.stack([x, x], axis=1)
        for cents in [-1200, -300, 100, 1200]:
            y = self.apply(x, pitch_cents=cents)
            self.assertEqual(y.shape, x.shape)
            window = y[n // 2 : n // 2 + n, 0]
            measured = np.abs(np.fft.rfft(window)).argmax()
            self.assertAlmostEqual(measured, 440 * 2 ** (cents / 1200), delta=0.6)
            np.testing.assert_allclose(y[:, 0], y[:, 1], atol=1e-5)
            # The latency calibration pulse stays entirely in the preroll.
            np.testing.assert_array_equal(self.apply(np.zeros((n, 1)), pitch_cents=cents), 0)
        x = np.zeros((n, 1))
        x[n // 2] = 1
        impulse = self.apply(x, pitch_cents=300)
        self.assertLess(abs(np.argmax(np.abs(impulse)) - n // 2), 0.004 * n)


if __name__ == "__main__":
    unittest.main()
