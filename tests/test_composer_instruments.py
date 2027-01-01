"""Instruments use server-owned sources. Optional system tests exercise real patches."""

import importlib.util
import json
import os
import tempfile
import unittest
from hashlib import sha256
from pathlib import Path
from unittest.mock import patch

from scripts import provision_composer_packs as packs
from scripts.composer import surge
from studio.composer import PROGRAMS, new_track
from studio.composer_audio import _cache, _synth
from studio.composer_catalog import DRUM_KITS, EXTRA_GM, PACK_PATCHES, SURGE, metadata
from studio.composer_sfz import PATCHES, is_available, render

NUMPY = importlib.util.find_spec("numpy") is not None


class CatalogTests(unittest.TestCase):
    def test_every_voice_has_a_register_engine_and_credit(self):
        ids = (PROGRAMS.keys() | PATCHES.keys()) - {"audio"}
        self.assertEqual(len(ids), 201)
        for key in ids:
            with self.subTest(key=key):
                self.assertRegex(key, r"^[a-z][a-z_0-9]{0,31}$")
                item = metadata(key)
                self.assertTrue(0 <= item["low"] <= item["preview_pitch"] <= item["high"] <= 127)
                self.assertTrue(item["tags"] and item["category"] and item["attribution"] and item["license"])
                self.assertIs(type(item["installed"]), bool)
                if key in PATCHES:
                    self.assertTrue(item["source"].startswith("https://"))
        self.assertEqual(set(surge.PATCHES), set(SURGE))
        self.assertEqual(metadata("salamander")["license"], "CC BY 3.0")
        self.assertIn("Alexander Holm", metadata("salamander")["attribution"])
        self.assertIn("creativecommons.org/licenses/by/3.0/", metadata("salamander")["attribution"])
        self.assertEqual(len([k for k in PACK_PATCHES if k.startswith("vsco_")]), 52)
        self.assertEqual(EXTRA_GM["pizzicato"][1], 45)

    def test_complete_gm_map_and_kit_interchange(self):
        from studio.composer_audio import midi
        from studio.composer_midi import parse_midi

        melodic = [v[1] for k, v in PROGRAMS.items() if k not in PATCHES and v[1] is not None]
        self.assertCountEqual(melodic, range(120))
        self.assertEqual(len(set(DRUM_KITS.values())), 8)
        for key in DRUM_KITS:
            with self.subTest(key=key):
                lane = new_track("kit", "Drums", key)
                lane["notes"] = [dict(pitch=38, start=0, length=120, velocity=112)]
                raw = midi(dict(bpm=120, beats=4, unit=4, bars=1, tracks=[lane]))
                self.assertEqual(parse_midi(raw)["tracks"][0]["instrument"], key)

    def test_no_misattribution_for_an_unknown_soundfont(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "FluidR3_GM.sf2"
            path.write_bytes(b"an operator's bank")
            with patch.dict(os.environ, SOUND_COMPOSER_BANK=str(path)):
                self.assertNotEqual(metadata("piano")["license"], "MIT")

    def test_missing_pack_cannot_be_resolved_from_the_current_directory(self):
        with patch.dict(os.environ, SOUND_COMPOSER_PACKS="."):
            self.assertFalse(is_available("surge_pad"))
            self.assertFalse(metadata("salamander")["installed"])
            self.assertFalse(is_available("../path"))
            with self.assertRaises(RuntimeError):
                render("../path", b"", 100)
            with self.assertRaises(RuntimeError):
                render("surge_pad", b"", 100)

    @unittest.skipUnless(NUMPY, "Audio renderer needs NumPy")
    def test_a_substituted_vst_is_refused_before_it_starts(self):
        with tempfile.TemporaryDirectory() as folder, patch.dict(os.environ, SOUND_COMPOSER_PACKS=folder):
            root = Path(folder)
            plugin = root / PATCHES["surge_lead"][2]
            plugin.parent.mkdir(parents=True)
            plugin.write_bytes(b"unverified")
            with patch("subprocess.run") as run:
                with self.assertRaisesRegex(RuntimeError, "Unexpected Surge"):
                    render("surge_lead", b"midi", 100)
                run.assert_not_called()

    def test_installation_uses_separate_staging_and_verified_disable_before_removal(self):
        with tempfile.TemporaryDirectory() as folder, packs.locked_root(Path(folder)) as root:

            def install(dest):
                dest.mkdir()
                (dest / "map.sfz").write_text("map")
                return "tested"

            with patch.object(packs, "install_vsco", side_effect=install):
                self.assertEqual(packs.manage(root, "install", "vsco"), "Installed vsco")
            self.assertIn("Verified vsco", packs.manage(root, "verify", "vsco"))
            self.assertEqual(json.loads((root / "vsco" / packs.RECEIPT).read_text())["revision"], "tested")
            for action in ("install", "remove"):
                with self.assertRaises(ValueError):
                    packs.manage(root, action, "vsco")
            packs.manage(root, "disable", "vsco")
            self.assertEqual(packs.manage(root, "list", "vsco"), "vsco disabled")
            packs.manage(root, "enable", "vsco")
            packs.manage(root, "disable", "vsco")
            extra = root / ".vsco-disabled" / "unmanaged"
            extra.write_text("keep this file")
            with self.assertRaises(ValueError):
                packs.manage(root, "remove", "vsco")
            self.assertEqual(extra.read_text(), "keep this file")
            extra.unlink()
            packs.manage(root, "remove", "vsco")
            self.assertEqual(packs.manage(root, "list", "vsco"), "vsco absent")
            with self.assertRaises(ValueError):
                packs.manage(root, "remove", "../path")

    def test_failed_install_leaves_no_half_published_bank(self):
        with tempfile.TemporaryDirectory() as folder, packs.locked_root(Path(folder)) as root:
            with (
                patch.object(packs, "install_vsco", side_effect=RuntimeError),
                self.assertRaises(RuntimeError),
            ):
                packs.manage(root, "install", "vsco")
            self.assertFalse((root / "vsco").exists())


@unittest.skipUnless(NUMPY, "Real instruments need NumPy")
class RealInstrumentTests(unittest.TestCase):
    def synth(self, key, notes):
        import numpy as np

        part = new_track("test", "Test", key)
        part["notes"] = [
            dict(pitch=pitch, start=i * 480, length=420, velocity=velocity)
            for i, (pitch, velocity) in enumerate(notes)
        ]
        _cache.clear()
        self.addCleanup(_cache.clear)
        audio = _synth(dict(bpm=120, beats=4, unit=4), part, 44100 * 4)
        self.assertEqual(audio.shape, (44100 * 4, 2))
        self.assertTrue(np.isfinite(audio).all())
        self.assertGreater(np.abs(audio).max(), 0.0003)
        return audio

    @unittest.skipUnless(
        metadata("drums")["pack"] == "FluidR3 GM" and metadata("drums")["installed"], "FluidR3"
    )
    def test_all_drum_programs_sound_different(self):
        notes = [(36, 60), (38, 92), (42, 112), (46, 60), (48, 92), (51, 112)]
        self.assertEqual(len({sha256(self.synth(k, notes).tobytes()).digest() for k in DRUM_KITS}), 8)

    @unittest.skipUnless("surge_lead" in PROGRAMS, "Local Surge XT pack")
    def test_actual_surge_programs_reset_phase_and_have_distinct_timbres(self):
        hashes = set()
        for key in SURGE:
            with self.subTest(key=key):
                notes = [(60, 60), (63, 92), (67, 112)]
                a = self.synth(key, notes).tobytes()
                b = self.synth(key, notes).tobytes()
                self.assertEqual(sha256(a).digest(), sha256(b).digest())
                hashes.add(sha256(a).digest())
        self.assertEqual(len(hashes), len(SURGE))

    @unittest.skipUnless("salamander" in PROGRAMS, "Salamander and sfizz")
    def test_piano_respects_dynamics_and_release(self):
        import numpy as np

        notes = [(60, 45), (60, 95), (67, 65), (63, 90), (65, 85), (60, 70)]
        output = self.synth("salamander", notes)
        self.assertTrue(np.array_equal(output, self.synth("salamander", notes)))
        self.assertGreater(np.std(output[22050:40000]), 2 * np.std(output[:17950]))

    @unittest.skipUnless("vsco_violin_vib" in PROGRAMS, "Extended VSCO and sfizz")
    def test_section_and_solo_articulations_are_independent_recordings(self):
        keys = ("vsco_violin_vib", "vsco_violin_spic", "vsco_violin_trem", "vsco_violin_pizz", "vsco_violins")
        self.assertEqual(len({sha256(self.synth(k, [(69, 92)]).tobytes()).digest() for k in keys}), len(keys))
