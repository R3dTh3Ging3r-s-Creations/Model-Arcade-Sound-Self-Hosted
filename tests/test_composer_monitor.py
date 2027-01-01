"""The same velocity-aware keyboard strip is available to Web and MCP."""

import unittest
import wave
from importlib.util import find_spec
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from experiments.studio_mcp import adapter
from studio import composer_audio
from studio.composer import PROGRAMS, ScoreError, command
from studio.queue import Store


def key(pitch, velocity):
    return {"pitch": pitch, "velocity": velocity}


class KeyboardBanks(unittest.TestCase):
    def setUp(self):
        directory = self.enterContext(TemporaryDirectory())
        self.store = Store(Path(directory) / "store.sqlite")

    def request(self, **args):
        return command(self.store, "musician", "Studio", dict(action="bank", **args))

    def test_strict_bounds_are_shared_with_the_adapter(self):
        for samples in (
            None,
            0,
            [],
            [key(60, 80)] * 142,
            [{}],
            [{"pitch": 60}],
            [key(60, True)],
            [key(60, 1.5)],
            [key(60, 0)],
            [key(60, 128)],
            [key(False, 80)],
            [key(-1, 80)],
            [key(128, 80)],
            [dict(key(60, 80), sample="file")],
        ):
            args = {"instrument": "piano", "samples": samples}
            with self.subTest(samples=samples):
                with self.assertRaises(ScoreError):
                    self.request(**args)
                with self.assertRaises(adapter.ToolError):
                    adapter.validate("composer_bank", args)
        with patch.object(composer_audio, "bank", return_value=b"strip") as render:
            args = {"instrument": "drums", "compact": True, "samples": [key(0, 1)] * 140 + [key(127, 127)]}
            adapter.validate("composer_bank", args)
            self.assertEqual(self.request(**args), b"strip")
            render.assert_called_once_with("drums", compact=True, samples=args["samples"])

    @unittest.skipUnless(find_spec("numpy"), "needs NumPy")
    def test_order_repeat_and_legacy_slots(self):
        import numpy as np

        for inst, requested, expected in (
            ("piano", None, [key(i, 96) for i in range(24, 97, 4)]),
            ("drums", None, [key(i, 96) for i in range(35, 82)]),
            ("piano", [key(67, 103), key(52, 41), key(67, 103)], None),
        ):
            expected = requested or expected
            with (
                self.subTest(instrument=inst, slots=len(expected)),
                patch.object(composer_audio, "_synth") as synth,
            ):
                synth.return_value = np.zeros((88200 * len(expected), 2), dtype="f")
                result = self.request(instrument=inst, **({"samples": requested} if requested else {}))
                score, track, frames = synth.call_args.args
                self.assertTrue(synth.call_args.kwargs["monitor"])
                self.assertEqual(score["bpm"], 120)
                self.assertEqual(frames, 88200 * len(expected))
                self.assertEqual(
                    track["notes"],
                    [dict(pair, length=1440, start=i * 1920) for i, pair in enumerate(expected)],
                )
                with wave.open(BytesIO(result)) as wav:
                    self.assertEqual(wav.getparams()[:4], (2, 2, 44100, frames))

    @unittest.skipUnless(
        "vsco_horn" in PROGRAMS and find_spec("numpy") and find_spec("scipy"),
        "needs the local VSCO horn, sfizz, NumPy and SciPy",
    )
    def test_three_horn_attacks_are_distinct_recordings(self):
        import numpy as np

        args = {"instrument": "vsco_horn", "compact": True, "samples": [key(60, v) for v in (40, 76, 108)]}
        adapter.validate("composer_bank", args)
        with wave.open(BytesIO(self.request(**args))) as wav:
            self.assertEqual(wav.getparams()[:4], (1, 2, 22050, 132300))
            slots = np.frombuffer(wav.readframes(132300), "<i2").reshape(3, 44100)
        # Gain-only playback, even with an inverted channel, cannot pass.
        window = slots[:, 1100:22050]
        self.assertTrue((np.max(abs(window), axis=1) > 10).all())
        correlation = np.abs(np.corrcoef(window) - np.eye(3))
        self.assertLess(correlation.max(), 0.98)
