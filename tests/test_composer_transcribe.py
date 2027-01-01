"""Library PCM and note bounds, plus an opt-in real ONNX transcription."""

from array import array
from io import BytesIO
import json
import math
import os
from pathlib import Path
import subprocess
import sys
import unittest
from unittest.mock import patch
import wave

from scripts.composer import transcribe as worker


def recording(pcm, rate=8000, channels=1, width=2):
    buf = BytesIO()
    with wave.open(buf, "wb") as output:
        output.setparams((channels, width, rate, 0, "NONE", ""))
        output.writeframes(pcm)
    return buf.getvalue()


def run_worker(python, args, raw):
    return subprocess.run(
        [python, "-IB", str(Path(worker.__file__).resolve()), *args],
        input=raw,
        capture_output=True,
        timeout=60,
    )


class Transcription(unittest.TestCase):
    def test_wav_and_tempo(self):
        pcm = b"\x01\x00" * 16000
        raw = recording(pcm, channels=2)

        def inspect_source(source):
            with wave.open(source, "rb") as wav:
                self.assertEqual(wav.getparams()[:4], (2, 2, 8000, 8000))
                self.assertEqual(wav.readframes(8000), pcm)
            return [(0.75, 1.01, 65, 1, None), (0, 0.5, 64, 0.5, None), (0, 0.0001, 60, 0, None)]

        with patch.object(worker, "predict", side_effect=inspect_source):
            self.assertEqual(
                worker.transcribe(raw, 120),
                [
                    dict(pitch=60, start=0, length=1, velocity=1),
                    dict(pitch=64, start=0, length=480, velocity=64),
                    dict(pitch=65, start=720, length=240, velocity=127),
                ],
            )
            self.assertEqual(worker.transcribe(raw, 30)[2]["start"], 180)

    def test_invalid_input_rejected_before_inference(self):
        pcm = b"\x01\x00" * 8000
        raw = recording(pcm)
        truncated = raw[:-2]
        truncated = truncated[:4] + (len(truncated) - 8).to_bytes(4, "little") + truncated[8:]
        with patch.object(worker, "predict") as infer:
            for data in (
                b"",
                raw[:-1],
                raw + b"x",
                truncated,
                recording(b""),
                recording(pcm, 7999),
                recording(pcm, 48001),
                recording(pcm, width=1),
                recording(pcm, channels=3),
                recording(pcm * 60 + b"\x00\x00"),
            ):
                with self.assertRaises(ValueError):
                    worker.transcribe(data, 120)
            for bpm in (29, 241, 120.0, "120"):
                with self.assertRaises(ValueError):
                    worker.transcribe(raw, bpm)
            self.assertEqual(worker.transcribe(recording(pcm[:2]), 30), [])
            self.assertEqual(worker.transcribe(recording(bytes(len(pcm) * 60)), 240), [])
            infer.assert_not_called()

    def test_detection_bounds(self):
        for event in (
            (0, float("inf"), 60, 1, None),
            (0.5, 0.1, 60, 1, None),
            (0, 1, 129, 1, None),
            (0, 1, 60.5, 1, None),
            (0, 1, 60, math.nan, None),
        ):
            with self.assertRaises(ValueError):
                worker.score_notes([event], 96, 1)
        with self.assertRaises(ValueError):
            worker.score_notes([(0, 0.3, 64, 1, None)] * 8193, 96, 1)

    def test_cli_accepts_only_tempo_and_uses_stdout_for_json(self):
        raw = recording(bytes(16000))
        for args in ([], ["120", "file.wav"], ["https://example.org"], ["30.0"], ["0"]):
            proc = run_worker(sys.executable, args, raw)
            self.assertNotEqual(proc.returncode, 0)
            self.assertEqual(proc.stdout, b"")
        proc = run_worker(sys.executable, ["96"], raw)
        self.assertEqual(proc.returncode, 0)
        self.assertEqual(json.loads(proc.stdout), [])

    @unittest.skipUnless(os.environ.get("SOUND_COMPOSER_PITCH_PYTHON"), "Optional Basic Pitch runtime")
    def test_actual_onnx_notes(self):
        rate = 48000
        pcm = array("h")
        pitches = [60, 64, 67, 62]
        for pitch in pitches:
            f = 440 * 2 ** ((pitch - 69) / 12)
            for i in range(rate):
                t = i / rate
                envelope = min(1, t / 0.012, max(0, (0.835 - t) / 0.06)) * math.exp(-1.25 * t)
                sample = sum(
                    a * math.sin(2 * math.pi * k * f * t)
                    for k, a in enumerate((0.35, 0.15, 0.07, 0.045, 0.03), start=1)
                )
                pcm.append(int(32767 * envelope * sample))
        if sys.byteorder == "big":
            pcm.byteswap()
        proc = run_worker(os.environ["SOUND_COMPOSER_PITCH_PYTHON"], ["120"], recording(pcm.tobytes(), rate))
        self.assertEqual(proc.returncode, 0, proc.stderr.decode())
        notes = json.loads(proc.stdout)
        self.assertEqual([n["pitch"] for n in notes], pitches)
        for i, note in enumerate(notes):
            self.assertLess(abs(note["start"] - 960 * i), 48)
            self.assertTrue(1 <= note["velocity"] <= 127)
            self.assertTrue(600 <= note["length"] <= 960)
