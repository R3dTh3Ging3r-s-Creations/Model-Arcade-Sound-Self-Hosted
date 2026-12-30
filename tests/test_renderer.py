from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase, mock
import wave

from studio import local_renderer
from studio.domain import render, validate


class LocalRendererTest(TestCase):
    def setUp(self):
        self.recipe = dict(kind="sfx", mode="one-shot", model="fixture", prompt="Brass bell",
                           seed=31, duration=1)

    def test_music_and_effects(self):
        for prompt in ("metal chime", "wind and rain", "kick drum", "rising sweep"):
            self.check_pcm(render(dict(self.recipe, prompt=prompt)))
        self.check_pcm(render(dict(self.recipe, kind="music", mode="instrumental", prompt="Minor 96 bpm")))

    def check_pcm(self, raw):
        with wave.open(BytesIO(raw)) as clip:
            self.assertEqual(clip.getparams()[:4], (1, 2, 24000, 24000))
            self.assertTrue(any(clip.readframes(24000)))

    def test_same_seed_reproduces_a_take(self):
        first = render(self.recipe)
        self.assertEqual(first, render(self.recipe))
        self.assertNotEqual(first, render(dict(self.recipe, seed=32)))

    def test_validate_local_controls(self):
        for change in ({"seed": True}, {"seed": -1}, {"duration": 11}, {"duration": 0}, {"mode": "lyrics"}):
            with self.assertRaises(ValueError):
                validate(dict(self.recipe, **change))

    def test_missing_weights_stop_startup(self):
        with TemporaryDirectory() as folder, self.assertRaises(ValueError):
            local_renderer.configure(Path(folder), "cpu")

    def test_model_failure_does_not_substitute_synthetic_audio(self):
        with mock.patch.object(local_renderer, "_pipeline", (object(), "cpu")), \
                mock.patch.object(local_renderer, "_inference", side_effect=RuntimeError):
            with self.assertRaises(RuntimeError):
                render(self.recipe)

    def test_stereo_model_wav_container(self):
        samples = b"\x01\x00\xff\xff" * 44100
        with mock.patch.object(local_renderer, "_pipeline", (object(), "cuda")), \
                mock.patch.object(local_renderer, "_inference", return_value=(44100, 2, samples)) as infer:
            with wave.open(BytesIO(render(self.recipe))) as wav:
                self.assertEqual(wav.getparams()[:4], (2, 2, 44100, 44100))
                self.assertEqual(wav.readframes(44100), samples)
            self.assertEqual(infer.call_args.args[1], 31)
