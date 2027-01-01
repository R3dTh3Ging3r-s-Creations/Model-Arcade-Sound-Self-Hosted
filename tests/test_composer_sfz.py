"""Exercise the optional instrument boundary without downloading any samples."""

import importlib.util
import os
import subprocess
import tempfile
import unittest
import wave
from pathlib import Path
from unittest.mock import patch

from studio import composer_sfz as sfz


class ComposerSFZTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        config = patch.dict(os.environ, SOUND_COMPOSER_SFZ=folder.name, SOUND_COMPOSER_PACKS="")
        config.start()
        self.addCleanup(config.stop)
        self.synth = self.root / sfz.BIN
        self.synth.parent.mkdir()
        self.synth.touch()
        self.patch = self.root / sfz.PATCHES["fp_finger"][2]
        self.patch.parent.mkdir()
        self.patch.touch()

    def test_catalog_requires_absolute_executable_and_known_patch(self):
        self.assertEqual(sfz.available(), {})
        self.synth.chmod(0o700)
        (self.patch.parent / "extra.sfz").touch()
        self.assertEqual(sfz.available(), {"fp_finger": sfz.PATCHES["fp_finger"][:2]})
        with patch("subprocess.run") as process:
            with self.assertRaises(RuntimeError):
                sfz.render("../extra.sfz", b"", 12)
            process.assert_not_called()
        self.patch.unlink()
        self.assertEqual(sfz.available(), {})
        for path in ["", "relative"]:
            os.environ["SOUND_COMPOSER_SFZ"] = path
            self.assertEqual(sfz.available(), {})

    @unittest.skipUnless(importlib.util.find_spec("numpy"), "requires Composer audio dependencies")
    def test_isolated_bounded_output_and_missing_sample_detection(self):
        self.synth.chmod(0o700)

        def runner(args, *, cwd, **options):
            self.assertEqual(args[:3], [self.synth, "--sfz", self.patch])
            self.assertEqual((cwd / "part.mid").read_bytes(), b"test MIDI")
            self.assertEqual(options["timeout"], 30)
            with wave.open(str(cwd / "part.wav"), "wb") as wav:
                wav.setparams((2, 2, 44100, 0, "NONE", ""))
                wav.writeframes(bytes.fromhex("0040008000200020"))
            return subprocess.CompletedProcess(args, 0, stdout=b"")

        with patch("subprocess.run", side_effect=runner):
            for frames in [1, 3]:
                out = sfz.render("fp_finger", b"test MIDI", frames)
                self.assertEqual(out.shape, (frames, 2))
                self.assertEqual(str(out.dtype), "float32")
                self.assertEqual(out[0].tolist(), [0.5, -1])
            self.assertEqual(out[-1].tolist(), [0, 0])
        with patch("subprocess.run") as process:
            process.return_value.stdout = b"File not found, could not resolve sample.wav"
            with self.assertRaisesRegex(RuntimeError, "missing samples"):
                sfz.render("fp_finger", b"test MIDI", 1)
            process.side_effect = subprocess.TimeoutExpired("sfizz_render", 30)
            with self.assertRaisesRegex(RuntimeError, "render failed"):
                sfz.render("fp_finger", b"test MIDI", 1)


class ProvisionedPatchTests(unittest.TestCase):
    def test_preload_and_concert_register(self):
        from scripts.provision_composer_sfz import prepare_patch

        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "test.sfz"
            path.write_text("<control>\nset_cc1=50\n<region> key=24\n")
            prepare_patch(path, cello=True)
            self.assertEqual(
                path.read_text(),
                "<control>\nhint_ram_based=1\noctave_offset=1\nset_cc1=50\n<region> key=24\n",
            )
            path.write_text("<global> ampeg_release=1\n")
            prepare_patch(path, cello=False)
            self.assertEqual(path.read_text(), "<control>\nhint_ram_based=1\n<global> ampeg_release=1\n")

    @unittest.skipUnless(
        "bigcat_cello" in sfz.available() and importlib.util.find_spec("numpy"),
        "requires the optional local Composer SFZ bank and NumPy",
    )
    def test_rendered_cello_pitch_and_repeatability(self):
        import numpy as np

        from studio.composer import new_track
        from studio.composer_audio import midi

        part = new_track("part", "Cello", "bigcat_cello")
        part["notes"] = [dict(pitch=48, velocity=99, start=0, length=440)]
        data = midi(dict(bpm=60, beats=4, unit=4, bars=1, tracks=[part]))
        out = sfz.render("bigcat_cello", data, 44100)
        self.assertTrue(np.array_equal(out, sfz.render("bigcat_cello", data, 44100)))
        # C3 has a third harmonic near 392 Hz. The uncorrected C4 recording lacks it.
        segment = out[3800:30000].mean(axis=1)
        spectrum = np.abs(np.fft.rfft(segment * np.hanning(len(segment)), 44100))
        self.assertGreater(spectrum[388:397].max(), 0.05 * spectrum.max())
