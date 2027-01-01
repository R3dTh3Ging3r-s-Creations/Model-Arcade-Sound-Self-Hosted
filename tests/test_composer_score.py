"""The score is shared across clients, isolated by owner and edited by revision."""

from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from importlib.util import find_spec
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Barrier
import unittest
from unittest.mock import patch
import wave

from studio.composer import ScoreError, command
from studio.library import Library
from studio.song_profiles import HEART_MODEL


NOTE = dict(pitch=60, velocity=80, start=0, length=480)


class ComposerScore(unittest.TestCase):
    def setUp(self):
        work = TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.store = Library(Path(work.name) / "studio.sqlite")
        self.initial = self.call("create", title="Lanterns at Low Tide", template="quartet")
        self.project = self.initial["project_id"]

    def call(self, action, *, owner="artist", author="Studio", **fields):
        if action not in ("create", "list", "bank"):
            fields.setdefault("project_id", self.project)
        return command(self.store, owner, author, dict(action=action, **fields))

    def reject(self, status, action, **fields):
        with self.assertRaises(ScoreError) as cm:
            self.call(action, **fields)
        self.assertEqual(cm.exception.status, status)

    def keep(self, key, owner="artist", archived=False):
        output = BytesIO()
        with wave.open(output, "wb") as wav:
            wav.setparams((1, 2, 44100, 0, "NONE", ""))
            wav.writeframes(b"\x00\x20" * 44100)
        job = self.store.submit(
            owner, key, dict(kind="music", model="fixture", mode="instrumental", duration=1, prompt="phrase")
        )
        claim = self.store.claim()
        self.assertTrue(self.store.complete(job["id"], claim["attempt"], output.getvalue()))
        made, take = self.store.keep(owner, job["id"], dict(title=key, archived=archived))
        self.assertTrue(made)
        return job["id"], take["id"]

    def test_scoped_read_and_write(self):
        self.assertEqual(self.call("list", owner="stranger")["projects"], [])
        for action, fields in [
            ("get", {}),
            ("history", {}),
            ("edit", dict(revision=1, remove_id="piano")),
            ("undo", dict(revision=1)),
            ("restore", dict(revision=1, source_revision=1)),
            ("midi", dict(revision=1)),
            ("render", dict(revision=1, track_id="strings")),
        ]:
            with self.subTest(action=action):
                self.reject(404, action, owner="stranger", **fields)
        self.assertEqual(self.call("get", author="MCP"), self.initial)
        with self.assertRaises(ScoreError):
            command(
                self.store, "stranger", "MCP", dict(action="get", project_id=self.project, owner="artist")
            )

    def test_concurrent_writers_and_stale_history_actions(self):
        barrier = Barrier(2)

        def edit(author, value):
            barrier.wait(timeout=5)
            try:
                return self.call("edit", author=author, revision=1, track_id="cello", track={"pan": value})
            except ScoreError as exc:
                return exc.status

        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(edit, ["MCP", "Studio"], [-24, 26]))
        self.assertEqual(results.count(409), 1)
        winner = 1 - results.index(409)
        saved = self.call("get")
        self.assertEqual(saved, results[winner])
        self.assertEqual(saved["tracks"][1]["pan"], [-24, 26][winner])
        self.reject(409, "undo", revision=1)
        self.reject(409, "restore", revision=1, source_revision=1)
        versions = self.call("history")["versions"]
        self.assertEqual([v["revision"] for v in versions], [2, 1])
        self.assertEqual(versions[0]["author"], ["MCP", "Studio"][winner])

    def test_audition_then_restore_one_part_and_walk_back(self):
        self.assertEqual([t["id"] for t in self.initial["tracks"]], ["piano", "cello", "strings", "drums"])
        second = self.call(
            "edit",
            author="MCP",
            revision=1,
            track_id="cello",
            track=dict(notes=[NOTE], articulation="pizzicato", pan=-35),
        )
        third = self.call(
            "edit",
            revision=2,
            track_id="drums",
            track=dict(mute=True),
            settings=dict(title="Take three", bpm=100),
        )
        expected = deepcopy(third)
        expected["tracks"][1] = self.initial["tracks"][1]
        with patch("studio.composer_audio.render", return_value=b"preview") as render:
            self.assertEqual(self.call("render", revision=3, track_id="cello", source_revision=1), b"preview")
            render.assert_called_once_with(self.store, "artist", expected, stem=False)
            self.call("render", revision=2, track_id="cello")
            render.assert_called_with(
                self.store, "artist", dict(second, tracks=[second["tracks"][1]]), stem=True
            )
        self.assertEqual(self.call("get"), third)
        self.assertEqual(
            self.call("list")["projects"], [dict(project_id=self.project, revision=3, title="Take three")]
        )
        fourth = self.call("restore", revision=3, track_id="cello", source_revision=1)
        self.assertEqual(fourth, dict(expected, revision=4))
        for version, previous in [(4, third), (5, second), (6, self.initial)]:
            undone = self.call("undo", revision=version)
            self.assertEqual(undone, dict(previous, revision=version + 1))
        self.reject(422, "undo", revision=7)
        self.assertEqual(self.call("restore", revision=7, source_revision=3), dict(third, revision=8))
        reopened = Library(self.store.path)
        self.assertEqual(
            command(reopened, "artist", "MCP", dict(action="get", project_id=self.project, revision=2)),
            second,
        )
        self.assertEqual(len(self.call("history")["versions"]), 8)

    def test_removal_and_recovery_of_one_part(self):
        trimmed = self.call("edit", revision=1, remove_id="cello")
        self.assertEqual(trimmed["tracks"], [t for t in self.initial["tracks"] if t["id"] != "cello"])
        self.reject(404, "midi", revision=2, track_id="cello")
        self.reject(404, "edit", revision=2, remove_id="cello")
        restored = self.call("restore", revision=2, source_revision=1, track_id="cello")
        self.assertCountEqual(restored["tracks"], self.initial["tracks"])
        self.assertEqual(self.call("get", revision=2), trimmed)

    def test_unavailable_bank_does_not_trap_a_score(self):
        from studio.composer import PROGRAMS

        with patch.dict(PROGRAMS):
            PROGRAMS["fp_piano"] = ("FreePats", 0)
            PROGRAMS["bigcat_cello"] = ("Bigcat", 42)
            self.call("edit", revision=1, track_id="piano", track=dict(instrument="fp_piano"))
            self.call("edit", revision=2, track_id="cello", track=dict(instrument="bigcat_cello"))
            del PROGRAMS["fp_piano"], PROGRAMS["bigcat_cello"]
            if find_spec("numpy"):
                self.reject(503, "render", revision=3)
            self.reject(400, "edit", revision=3, track_id="extra", track=dict(instrument="fp_piano"))
            self.assertTrue(self.call("midi", revision=3).startswith(b"MThd"))
            self.call("edit", revision=3, track_id="piano", track=dict(instrument="piano"))
            result = self.call("edit", revision=4, track_id="cello", track=dict(instrument="cello"))
            self.assertEqual(result["tracks"], self.initial["tracks"])

    def test_invalid_changes_do_not_append_a_revision(self):
        bad_patches = [
            {"pan": 101},
            {"solo": 1},
            {"gain_db": True},
            {"high_db": -13},
            {"name": "\n"},
            {"instrument": "audio"},
            {"instrument": "../bank.sfz"},
            {"articulation": "pizzicato"},
            {"notes": None},
            {"notes": [dict(NOTE, velocity=0)]},
            {"notes": [dict(NOTE, pitch=128)]},
            {"notes": [dict(NOTE, length=False)]},
            {"notes": [dict(NOTE, start=15359)]},
            {"notes": [dict(NOTE, path="test.wav")]},
            {"notes": [NOTE] * 8193},
            {"automation": [dict(tick=10, db=-1), dict(tick=10, db=1)]},
            {"automation": [dict(tick=15361, db=0)]},
            {"automation": [dict(tick=0, db=-61)]},
            {"clips": [dict(path="test.wav")]},
            {"id": "other"},
        ]
        for index, track in enumerate(bad_patches):
            with self.subTest(index=index):
                self.reject(
                    400,
                    "edit",
                    revision=1,
                    track_id="piano",
                    track=track,
                    settings={"title": "Must roll back"},
                )
        for fields in [
            dict(track_id="piano"),
            dict(track={}),
            dict(track_id="../piano", track={"pan": 1}),
            dict(remove_id="piano", track_id="cello", track={"mute": True}),
            dict(settings={"unit": 3}),
            dict(settings={"bars": 7}),
            dict(settings={"bpm": True}),
            dict(settings={"bars": 512}),
            dict(settings={"tracks": []}),
        ]:
            self.reject(400, "edit", revision=1, **fields)
        self.reject(400, "get", revision=True)
        self.reject(400, "render", revision=1, source_revision=1)
        self.reject(404, "get", revision=2)
        self.assertEqual(self.call("get"), self.initial)
        self.assertEqual(len(self.call("history")["versions"]), 1)

    def test_meter_boundaries_and_midi_export(self):
        project = self.call("create", title="Seven", template="empty")["project_id"]
        self.reject(400, "midi", project_id=project, revision=1)
        self.call(
            "edit",
            project_id=project,
            revision=1,
            track_id="flute",
            track=dict(
                instrument="flute",
                notes=[dict(NOTE, start=1679, length=1)],
                automation=[dict(tick=0, db=-60), dict(tick=1680, db=12)],
            ),
            settings=dict(bpm=120, bars=1, unit=8, beats=7),
        )
        self.reject(400, "edit", project_id=project, revision=2, settings={"beats": 6})
        self.reject(
            400,
            "edit",
            project_id=project,
            revision=2,
            track_id="flute",
            track={"notes": [dict(NOTE, start=1679, length=2)]},
        )
        midi = self.call("midi", project_id=project, revision=2, track_id="flute")
        self.assertEqual(midi[:14], bytes.fromhex("4d546864 00000006 0001 0002 01e0"))
        self.assertIn(bytes.fromhex("ff51 03 07a120"), midi)
        self.assertIn(bytes.fromhex("ff58 04 0703 1808"), midi)
        self.assertIn(bytes.fromhex("903c50 01 803c00"), midi)

    def test_whole_score_duration_and_note_limits(self):
        project = self.call("create", title="Study", template="empty")["project_id"]
        notes = [dict(NOTE, start=i * 14, length=14) for i in range(8192)]
        self.call(
            "edit",
            project_id=project,
            revision=1,
            settings=dict(bars=120, bpm=60),
            track_id="keys",
            track=dict(instrument="piano", notes=notes),
        )
        self.reject(400, "edit", project_id=project, revision=2, settings={"bars": 121})
        self.reject(
            400,
            "edit",
            project_id=project,
            revision=2,
            track_id="new",
            track=dict(instrument="violin", notes=[NOTE]),
        )
        saved = self.call("get", project_id=project)
        self.assertEqual(saved["revision"], 2)
        self.assertEqual(saved["tracks"][0]["notes"], notes)

    def test_library_ownership_and_excluded_origins(self):
        _, own = self.keep("own")
        _, foreign = self.keep("another", owner="stranger")
        self.keep("old", archived=True)
        private_job, private = self.keep("dedicated")
        browser_job, browser = self.keep("restricted")
        with self.store._write() as db:
            db.execute("CREATE TABLE stable_open_owner_range_receipts(job_id TEXT)")
            db.execute("INSERT INTO stable_open_owner_range_receipts VALUES (?)", (browser_job,))
            db.execute("CREATE TABLE stable_open_owner_mcp_receipts(job_id TEXT)")
            db.execute("INSERT INTO stable_open_owner_mcp_receipts VALUES (?)", (private_job,))
        assets = self.call("list", author="MCP")["assets"]
        self.assertEqual([a["take_id"] for a in assets], [own])
        for take in (foreign, private, browser, "f" * 32):
            clip = dict(start=0, duration_ms=500, offset_ms=0, gain_db=0, take_id=take)
            self.reject(
                404, "edit", revision=1, track_id="voice", track=dict(instrument="audio", clips=[clip])
            )
        self.assertEqual(self.call("get"), self.initial)

    def test_source_and_score_time_bounds_both_apply_to_clips(self):
        _, take = self.keep("voice")
        clip = dict(start=0, duration_ms=900, offset_ms=0, gain_db=0, take_id=take)
        for invalid in (dict(start=15359), dict(duration_ms=0), dict(offset_ms=-1), dict(offset_ms=950)):
            with self.subTest(invalid=invalid):
                self.reject(
                    400,
                    "edit",
                    revision=1,
                    track_id="voice",
                    track=dict(instrument="audio", clips=[clip | invalid]),
                )
        self.assertEqual(self.call("get"), self.initial)

    def test_early_ending_song_uses_actual_master_duration(self):
        # Exercise the accepted early-end contract without starting a GPU worker.
        job = self.store.submit(
            "artist",
            "early",
            dict(
                kind="music",
                mode="lyrics",
                model=HEART_MODEL,
                duration=30,
                prompt="ballad",
                lyrics="Test line",
            ),
        )
        claim = self.store.claim_file_model(model=HEART_MODEL)
        source = BytesIO()
        with wave.open(source, "wb") as wav:
            wav.setparams((1, 2, 48000, 0, "NONE", ""))
            wav.writeframes(b"\x00\x10" * 60000)
        source.seek(0)
        self.assertTrue(self.store.complete_master(job["id"], claim["attempt"], source))
        _, take = self.store.keep("artist", job["id"], dict(title="Early ending"))
        clip = dict(take_id=take["id"], start=0, duration_ms=1250, offset_ms=0, gain_db=0)
        self.reject(
            400,
            "edit",
            revision=1,
            track_id="voice",
            track=dict(instrument="audio", clips=[dict(clip, duration_ms=1251)]),
        )
        self.call("edit", revision=1, track_id="voice", track=dict(instrument="audio", clips=[clip]))
        (asset,) = self.call("list")["assets"]
        self.assertEqual(asset["duration"], 1.25)
        self.assertEqual(self.store.get("artist", job["id"])["recipe"]["duration"], 30)

    @unittest.skipUnless(find_spec("numpy") and find_spec("scipy"), "Composer audio dependencies")
    def test_retained_clip_renders_after_original_job_pruning(self):
        job, take = self.keep("vocal")
        source = self.store.export_source("artist", take)[0]
        with self.store._write() as db:
            db.execute("DELETE FROM jobs WHERE id=?", (job,))
        clip = dict(take_id=take, start=480, duration_ms=500, offset_ms=500, gain_db=-6)
        self.call(
            "edit",
            author="MCP",
            revision=1,
            settings={"bpm": 120},
            track_id="voice",
            track=dict(instrument="audio", clips=[clip], mute=True),
        )
        rendered = self.call("render", revision=2, track_id="voice")
        with wave.open(BytesIO(rendered), "rb") as wav:
            self.assertEqual(wav.getparams()[:3], (2, 2, 44100))
            self.assertFalse(any(wav.readframes(22050)))
            self.assertTrue(any(wav.readframes(22050)))
            self.assertFalse(any(wav.readframes(wav.getnframes())))
        self.assertEqual(self.store.export_source("artist", take)[0], source)
        self.assertEqual(self.call("get")["revision"], 2)
