"""Exercise the local listening CLI without a service, credentials or sample packs."""

import base64
import io
import json
import math
import unittest
import wave
from array import array
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from tempfile import TemporaryDirectory

from scripts.composer import audition


class Audition(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.source = self.render("mix.wav")

    def render(self, name, values=(2000, -1000), rate=8000, seconds=2, width=2):
        path = self.root / name
        with wave.open(str(path), "wb") as wav:
            wav.setparams((len(values), width, rate, 0, "NONE", ""))
            wav.writeframes(array("h", values).tobytes() * (rate * seconds))
        return path

    def run_cli(self, *args, error=False):
        output, errors = io.StringIO(), io.StringIO()
        with redirect_stdout(output), redirect_stderr(errors):
            if error:
                with self.assertRaises(SystemExit) as raised:
                    audition.main(list(map(str, args)))
                self.assertEqual(raised.exception.code, 2)
                self.assertFalse(output.getvalue())
                return errors.getvalue()
            audition.main(list(map(str, args)))
        self.assertFalse(errors.getvalue())
        return output.getvalue()

    def decode(self, raw, channels=2, rate=8000):
        with wave.open(io.BytesIO(raw), "rb") as wav:
            self.assertEqual(
                (wav.getnchannels(), wav.getsampwidth(), wav.getframerate()),
                (channels, 2, rate),
            )
            return array("h", wav.readframes(wav.getnframes()))

    def audio(self, *args):
        line = self.run_cli(*args, "--json")
        self.assertEqual(len(line.splitlines()), 1)
        item = json.loads(line)
        payload = item.pop("data")
        self.assertEqual(item, {"type": "audio", "mimeType": "audio/wav"})
        return base64.b64decode(payload, validate=True)

    def test_fractional_seek_duration_fades_and_stereo_position(self):
        with wave.open(str(self.source), "wb") as wav:
            wav.setparams((2, 2, 44100, 0, "NONE", ""))
            wav.writeframes(
                array(
                    "h", (v for i in range(88200) for v in (i % 20000, -1000))
                ).tobytes()
            )
        raw = self.audio(self.source, "--start", "0.125", "--length", "1.25")
        data = self.decode(raw, rate=44100)
        self.assertEqual(len(data), 55125 * 2)
        self.assertEqual(list(data[:2]) + list(data[-2:]), [0] * 4)
        # 0.125 seconds is 5512.5 frames. The center of this sample rounds up.
        self.assertEqual(data[1000:1002].tolist(), [5513 + 500, -1000])
        self.assertTrue(-1000 < data[3] < 0)

    def test_matched_ab_with_gap_and_common_peak_guard(self):
        a = self.render("loud.wav", (-32768, 16384))
        b = self.render("quiet.wav", (-16384, 8192))
        args = (a, "--start", 1, "--length", 1, "--compare", b)
        matched = self.decode(self.audio(*args))
        self.assertEqual(len(matched), 40000)
        self.assertFalse(any(matched[16000:24000]))
        self.assertEqual(matched[200:202].tolist(), matched[24200:24202].tolist())
        self.assertEqual(matched[200], -16384)
        original = self.decode(self.audio(*args, "--raw-levels"))
        self.assertEqual(original[200], -math.floor(32768 * 10 ** (-1 / 20)))
        self.assertAlmostEqual(original[24200] * 2, original[200], delta=1)
        self.assertAlmostEqual(original[201] * 2, -original[200], delta=1)

    def test_silence_and_mono_phase_cancellation(self):
        other = self.render("sides.wav", (1200, -1200))
        data = self.decode(
            self.audio(
                self.source, "--compare", other, "--mono", "--start", 0, "--length", 1
            ),
            channels=1,
        )
        self.assertEqual(data[500], 500)
        self.assertFalse(any(data[8000:]))
        self.assertFalse(
            any(
                self.decode(self.audio(other, "--start", 0, "--length", 1, "--mono"), 1)
            )
        )

    def test_fifteen_second_file_output_preserves_original_and_refuses_overwrite(self):
        source = self.render("long.wav", seconds=16)
        target = self.root / "excerpt.wav"
        before = source.read_bytes()
        args = (source, "--start", 1, "--length", 15, "-o")
        self.assertEqual(self.run_cli(*args, target), "")
        self.assertEqual(len(self.decode(target.read_bytes())), 8000 * 15 * 2)
        self.run_cli(*args, target, error=True)
        self.run_cli(*args, source, error=True)
        self.assertEqual(before, source.read_bytes())

    def test_invalid_limits_and_out_of_range_reject_instead_of_truncating(self):
        for start, length in (
            ("-1", 1),
            ("NaN", 1),
            (0, "inf"),
            (0, "0.99"),
            (0, "15.01"),
            ("1.001", 1),
        ):
            with self.subTest(start=start, length=length):
                self.run_cli(
                    self.source,
                    "--start",
                    start,
                    "--length",
                    length,
                    "--json",
                    error=True,
                )
        self.run_cli(
            self.source,
            "--start",
            0,
            "--length",
            1,
            "--raw-levels",
            "--json",
            error=True,
        )

    def test_invalid_inputs_and_mismatched_rates(self):
        shorter = self.render("short.wav", seconds=1)
        mismatched = self.render("rate.wav", rate=48000)
        mono = self.render("voice.wav", (250,))
        wrong_width = self.render("wide.wav", width=4)
        broken = self.root / "broken.wav"
        broken.write_bytes(self.source.read_bytes()[:-10])
        oversized = self.root / "huge.wav"
        with oversized.open("wb") as stream:
            stream.truncate(audition.MAX_BYTES + 1)
        for path in (
            shorter,
            mismatched,
            mono,
            wrong_width,
            broken,
            oversized,
            self.root,
            self.root / "absent.wav",
        ):
            with self.subTest(path=path.name):
                self.run_cli(
                    self.source,
                    "--start",
                    1,
                    "--length",
                    1,
                    "--compare",
                    path,
                    "--json",
                    error=True,
                )
