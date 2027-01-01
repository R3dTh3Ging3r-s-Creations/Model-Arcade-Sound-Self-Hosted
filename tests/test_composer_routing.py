"""Composer edits, route cleanup and isolated audio stems across project revisions."""

from importlib.util import find_spec
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
import wave

from studio.composer import ScoreError, command
from studio.library import Library


class ComposerRouting(unittest.TestCase):
    def setUp(self):
        work = TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.store = Library(Path(work.name) / "studio.sqlite")
        self.project = command(
            self.store, "artist", "Studio", dict(action="create", title="Echoes", template="empty")
        )["project_id"]
        self.call("bus", revision=1, bus_id="group", bus=dict(gain_db=-6))
        self.base = self.call("bus", revision=2, bus_id="space", bus=dict(wet_only=True, delay=100))
        self.send = dict(bus_id="space", level=50)

    def call(self, action, *, owner="artist", author="MCP", **fields):
        return command(self.store, owner, author, dict(action=action, project_id=self.project, **fields))

    def reject(self, status, action, **fields):
        with self.assertRaises(ScoreError) as cm:
            self.call(action, **fields)
        self.assertEqual(cm.exception.status, status)

    def test_invalid_edits_never_commit_partial_changes(self):
        history = self.call("history")
        region = dict(name="Verse", start=480, length=480)
        note = dict(start=480, length=480, pitch=60, velocity=90)
        take = dict(region, notes=[note])
        for patch in [
            dict(regions=[region, dict(region, start=959)]),
            dict(regions=[region, dict(region, start=0)]),
            dict(regions=[dict(region, length=0)]),
            dict(regions=[dict(region, start=1000000)]),
            dict(takes=[dict(take, notes=[])]),
            dict(takes=[dict(take, notes=[dict(note, start=479)])]),
            dict(takes=[dict(take, notes=[dict(note, length=481)])]),
            dict(takes=[dict(take, notes=[dict(note, velocity=128)])]),
            dict(takes=[take] * 33),
            dict(output="absent"),
            dict(output="space", sends=[self.send]),
            dict(sends=[self.send, self.send]),
            dict(sends=[dict(self.send, bus_id="absent")]),
            dict(sends=[dict(self.send, level=True)]),
            dict(sends=[dict(self.send, level=101)]),
        ]:
            with self.subTest(patch=patch):
                self.reject(
                    400,
                    "edit",
                    revision=3,
                    settings=dict(title="Uncommitted"),
                    track_id="part",
                    track=dict(instrument="piano", **patch),
                )
        for bus_id, patch in [
            ("master", dict(pan=1)),
            ("space", dict(pan=-101)),
            ("space", dict(mute=1)),
            ("group", dict(output="space")),
        ]:
            with self.subTest(bus=bus_id, patch=patch):
                self.reject(400, "bus", revision=3, bus_id=bus_id, bus=patch)
        self.assertEqual(self.call("get"), self.base)
        self.assertEqual(self.call("history"), history)

        saved = self.call(
            "edit",
            revision=3,
            track_id="part",
            track=dict(instrument="piano", regions=[dict(region, start=0), region], takes=[take]),
        )
        self.assertEqual(self.call("get", author="Studio"), saved)
        self.assertEqual(saved["tracks"][0]["takes"], [take])
        self.assertEqual(saved["tracks"][0]["notes"], [])

    def test_project_limits_allow_full_takes_and_regions_independently_of_active_notes(self):
        notes = [dict(pitch=60, velocity=100, start=i, length=1) for i in range(8192)]
        take = dict(name="Long take", start=0, length=8192, notes=notes)
        regions = [dict(name="Beat", start=i * 30, length=30) for i in range(257)]
        saved = self.call(
            "edit",
            revision=3,
            settings=dict(bars=8),
            track_id="keys",
            track=dict(instrument="piano", notes=notes, takes=[take], regions=regions[:256]),
        )
        self.reject(400, "edit", revision=4, track_id="keys", track=dict(regions=regions))
        self.reject(
            400,
            "edit",
            revision=4,
            track_id="bass",
            track=dict(instrument="cello", takes=[dict(take, notes=notes[:1])]),
        )
        self.assertEqual(self.call("get"), saved)

    def test_bus_limit_allows_updates_and_reuse_after_removal(self):
        for i in range(6):
            self.call("bus", revision=i + 3, bus_id=f"aux{i}", bus=dict(pan=i))
        full = self.call("bus", revision=9, bus_id="group", bus=dict(pan=42))
        self.reject(400, "bus", revision=10, bus_id="overflow", bus=dict(solo=True))
        self.assertEqual(self.call("get"), full)
        self.call("bus", revision=10, bus_id="aux0", remove=True)
        saved = self.call("bus", revision=11, bus_id="overflow", bus=dict(solo=True))
        self.assertEqual(len(saved["buses"]), 8)
        self.assertEqual(saved["buses"][0]["pan"], 42)

    def test_remove_bus_cleans_every_reference_and_undo_restores_exact_routing(self):
        self.call(
            "edit",
            revision=3,
            track_id="keys",
            track=dict(instrument="piano", output="group", sends=[self.send]),
        )
        routed = self.call(
            "edit",
            revision=4,
            track_id="bass",
            track=dict(instrument="cello", sends=[dict(bus_id="group", level=15), self.send]),
        )
        self.reject(404, "bus", owner="other", revision=5, bus_id="group", remove=True)
        self.reject(409, "bus", revision=4, bus_id="group", remove=True)
        self.reject(400, "render", revision=5, bus_id="group", track_id="keys")
        removed = self.call("bus", author="Studio", revision=5, bus_id="group", remove=True)
        self.assertEqual(removed["buses"], routed["buses"][1:])
        self.assertEqual(removed["tracks"][0].get("output", "master"), "master")
        self.assertEqual([track["sends"] for track in removed["tracks"]], [[self.send], [self.send]])
        self.reject(404, "render", revision=6, bus_id="group")
        self.assertEqual(self.call("get", revision=5), routed)
        self.assertEqual(self.call("undo", revision=6), dict(routed, revision=7))

    @unittest.skipUnless(find_spec("numpy") and find_spec("scipy"), "Composer audio dependencies")
    def test_delay_return_group_track_and_master_stems(self):
        import numpy as np

        output = BytesIO()
        with wave.open(output, "wb") as wav:
            wav.setparams((1, 2, 44100, 0, "NONE", ""))
            wav.writeframes(b"\x00\x10" * 44100)
        job = self.store.submit(
            "artist",
            "tone",
            dict(kind="music", model="fixture", mode="instrumental", duration=1, prompt="phrase"),
        )
        claim = self.store.claim()
        self.assertTrue(self.store.complete(job["id"], claim["attempt"], output.getvalue()))
        _, take = self.store.keep("artist", job["id"], dict(title="Tone"))
        clip = dict(take_id=take["id"], start=0, offset_ms=0, duration_ms=250, gain_db=0)
        self.call(
            "edit",
            revision=3,
            track_id="tone",
            settings=dict(bars=1, bpm=120, master_db=0),
            track=dict(instrument="audio", output="group", sends=[self.send], clips=[clip]),
        )

        def samples(revision=4, **target):
            with wave.open(BytesIO(self.call("render", revision=revision, **target)), "rb") as wav:
                frames = wav.readframes(wav.getnframes())
                return np.frombuffer(frames, "<i2").reshape(-1, 2).astype(float), wav.getframerate()

        dry, rate = samples(track_id="tone")
        group, _ = samples(bus_id="group")
        space, _ = samples(bus_id="space")
        master, _ = samples()
        self.assertGreater(dry.max(), 100)
        np.testing.assert_allclose(group, dry * 10 ** (-6 / 20), atol=1)
        # At 120 BPM the first dotted eighth echo follows the 250 ms source.
        offset = round(rate * 0.375)
        self.assertFalse(space[:offset].any())
        self.assertAlmostEqual(space[offset : 2 * offset].max(), dry.max() * 0.5 * 0.53, delta=1)
        np.testing.assert_allclose(master, group + space, atol=1)
        self.call("bus", revision=4, bus_id="space", bus=dict(mute=True))
        np.testing.assert_array_equal(samples(5)[0], group)
        np.testing.assert_array_equal(samples(5, track_id="tone")[0], dry)
        self.call("bus", revision=5, bus_id="space", bus=dict(mute=False, solo=True))
        np.testing.assert_array_equal(samples(6)[0], space)
        np.testing.assert_array_equal(samples(4)[0], master)
