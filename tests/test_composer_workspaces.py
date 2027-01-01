"""Workspace edits, uploads and retained mixes share one owner-scoped score and Library."""

import base64
import unittest
import wave
from importlib.util import find_spec
from io import BytesIO
from pathlib import Path
from struct import pack
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch

from studio.composer import ScoreError, command, ticks
from studio.composer_assets import BLOCK
from studio.library import Library


def wav(rate=16000, frames=16000, channels=1, width=2):
    output = BytesIO()
    with wave.open(output, "wb") as audio:
        audio.setparams((channels, width, rate, 0, "NONE", ""))
        audio.writeframes(b"\x0c" * (frames * channels * width))
    return output.getvalue()


def riff(chunks):
    return b"RIFF" + pack("<I", 4 + len(chunks)) + b"WAVE" + chunks


def upload(audio, **overrides):
    return {
        "title": "Vocal guide",
        "kind": "recording",
        "upload_id": "a" * 32,
        "offset_bytes": 0,
        "audio_base64": base64.b64encode(audio).decode("ascii"),
        "final": True,
    } | overrides


class ComposerWorkspaces(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.store = Library(Path(temp.name) / "studio.sqlite")
        self.initial = self.call("create", template="empty", title="Rehearsal")
        self.project = self.initial["project_id"]

    def call(self, action, *, owner="artist", author="Studio", authorized=lambda: True, **body):
        if action in {"get", "edit", "add_audio", "undo", "render", "keep_mix"}:
            body.setdefault("project_id", self.project)
        return command(self.store, owner, author, {"action": action, **body}, authorized=authorized)

    def reject(self, status, action, **body):
        with self.assertRaises(ScoreError) as caught:
            self.call(action, **body)
        self.assertEqual(caught.exception.status, status)

    def test_pcm_validation_and_canonical_source(self):
        pcm = wav(rate=8000, frames=80)
        for label, data in {
            "empty container": b"RIFF",
            "short payload": wav()[:-1],
            "too many channels": wav(channels=3),
            "8 bit": wav(width=1),
            "24 bit": wav(width=3),
            "low rate": wav(rate=7999),
            "high rate": wav(rate=48001),
            "too short": wav(rate=8000, frames=79),
            "fraction below 10 ms": wav(rate=11025, frames=110),
            "12 bits in two bytes": pcm[:34] + pack("<H", 12) + pcm[36:],
            "partial last frame": riff(pcm[12:40] + pack("<I", 161) + pcm[44:] + b"\x0c\x00"),
            "mono frame stride": pcm[:32] + pack("<H", 4) + pcm[34:],
            "duplicate data": riff(pcm[12:] + pcm[36:]),
            "duplicate format": riff(pcm[12:36] + pcm[12:]),
            "data before format": riff(pcm[36:] + pcm[12:36]),
            "missing data": riff(pcm[12:36] + b"JUNK" + pack("<I", 0)),
        }.items():
            with self.subTest(label=label):
                self.reject(422, "import_audio", **upload(data))
        self.assertEqual(self.call("list")["assets"], [])
        # Strip optional metadata when copying PCM to the Library.
        junk = b"JUNK" + pack("<I", 3) + b"tag\x00"
        tagged = riff(junk + pcm[12:])
        asset = self.call("import_audio", **upload(tagged, kind="sample"))["asset"]
        self.assertEqual(asset["duration"], 0.01)
        self.assertEqual(self.call("source", take_id=asset["take_id"]), pcm)
        self.assertEqual(self.call("list")["assets"], [asset])

    def test_extensible_pcm_requires_pcm_subtype_and_16_valid_bits(self):
        pcm = wav(channels=2, rate=48000)

        def extended(bits, subtype):
            fmt = pack("<H", 0xFFFE) + pcm[22:36] + pack("<HHI", 22, bits, 3)
            fmt += pack("<I", subtype) + bytes.fromhex("00001000800000aa00389b71")
            return riff(b"fmt " + pack("<I", len(fmt)) + fmt + pcm[36:])

        self.reject(422, "import_audio", **upload(extended(12, 1)))
        self.reject(422, "import_audio", **upload(extended(16, 3)))
        asset = self.call("import_audio", **upload(extended(16, 1)))["asset"]
        self.assertEqual(self.call("source", take_id=asset["take_id"]), pcm)

    def test_invalid_upload_fields_and_block_sizes(self):
        linked = {"project_id": self.project, "revision": 1, "track_id": "lead"}
        body = upload(wav())
        for changes in [
            {"upload_id": "bad"},
            {"kind": "master"},
            {"title": " "},
            {"offset_bytes": -1},
            {"offset_bytes": False},
            {"final": 1},
            {"audio_base64": ""},
            {"audio_base64": "AA!B"},
            {"audio_base64": "ÀA=="},
            {"audio_base64": "A" * (BLOCK * 4 // 3 + 4)},
            {"track_id": "lead"},
            {**linked, "final": False},
            upload(b"x" * 16383, final=False),
        ]:
            with self.subTest(fields=list(changes)):
                self.reject(400, "import_audio", **(body | changes))
        self.assertEqual(self.call("get"), self.initial)
        self.assertEqual(self.call("list")["assets"], [])

    def test_chunks_are_ordered_owner_specific_and_retryable(self):
        data = wav(rate=48000, channels=2)
        cut = 16384
        start = upload(data[:cut], final=False)
        end = upload(data[cut:], offset_bytes=cut)
        self.reject(403, "import_audio", **start, authorized=lambda: False)
        self.assertEqual(
            self.call("import_audio", **start), {"upload_id": start["upload_id"], "offset_bytes": cut}
        )
        self.reject(409, "import_audio", **start)
        self.reject(409, "import_audio", **end, owner="other")
        for changes in [
            {"offset_bytes": cut - 1},
            {"offset_bytes": cut + 1},
            {"kind": "sample"},
            {"title": "New"},
        ]:
            with self.subTest(changes=changes):
                self.reject(409, "import_audio", **(end | changes))
        # Reusing an ID on another account must leave this partial upload alone.
        other = self.call("import_audio", owner="other", **upload(wav()))["asset"]
        self.reject(422, "import_audio", **upload(data[cut:-1], offset_bytes=cut))
        mine = self.call("import_audio", **end)["asset"]
        self.reject(409, "import_audio", **end)
        self.assertEqual(self.call("source", take_id=mine["take_id"]), data)
        self.assertEqual(self.call("list")["assets"], [mine])
        self.assertEqual(self.call("list", owner="other")["assets"], [other])

    def test_upload_duration_limit_with_full_size_blocks(self):
        for extra in (1, 0):
            data = wav(rate=8000, frames=8000 * 240 + extra)
            key = str(extra) * 32
            offset = 0
            while len(data) - offset > BLOCK:
                block = upload(data[offset : offset + BLOCK], offset_bytes=offset, upload_id=key, final=False)
                result = self.call("import_audio", **block)
                offset += BLOCK
                self.assertEqual(result["offset_bytes"], offset)
            final = upload(data[offset:], offset_bytes=offset, upload_id=key)
            if extra:
                self.reject(422, "import_audio", **final)
                self.assertEqual(self.call("list")["assets"], [])
            else:
                retained = self.call("import_audio", **final)["asset"]
                self.assertEqual(retained["duration"], 240)
                self.assertEqual(self.call("source", take_id=retained["take_id"]), data)

    def test_final_block_rolls_back_with_stale_project_or_revoked_access(self):
        audio = wav()
        block = self.call("import_audio", **upload(audio[:16384], final=False))
        end = upload(audio[16384:], **block, project_id=self.project, track_id="guide")
        changed = self.call("edit", author="MCP", revision=1, settings={"title": "Duet"})
        self.reject(409, "import_audio", **end, revision=1)
        self.assertEqual(self.call("list")["assets"], [])
        self.reject(403, "import_audio", **end, revision=2, authorized=lambda: False)
        self.assertEqual(self.call("list")["assets"], [])
        self.assertEqual(self.call("get"), changed)
        saved = self.call("import_audio", **end, revision=2)
        self.assertEqual(saved["project"]["revision"], 3)
        self.assertEqual(saved["project"]["title"], "Duet")
        self.assertEqual(saved["project"]["tracks"][0]["clips"][0]["take_id"], saved["asset"]["take_id"])
        self.assertEqual(self.call("list")["assets"], [saved["asset"]])
        self.assertEqual(self.call("source", take_id=saved["asset"]["take_id"]), audio)
        self.reject(409, "import_audio", **end, revision=3)
        self.assertEqual(self.call("get"), saved["project"])

    def test_foreign_assets_and_projects_cannot_be_used_or_linked(self):
        other = self.call("create", owner="other", template="empty", title="Other")
        asset = self.call("import_audio", **upload(wav()))["asset"]
        take = asset["take_id"]
        link = {"project_id": self.project, "revision": 1, "track_id": "voice"}
        self.reject(404, "source", owner="other", take_id=take)
        self.reject(
            404, "add_audio", owner="other", take_id=take, **(link | {"project_id": other["project_id"]})
        )
        self.reject(404, "import_audio", owner="other", **upload(wav(), **link))
        self.reject(404, "keep_mix", owner="other", revision=1)
        self.reject(404, "preset", owner="other", name="Copy", project_id=self.project, revision=1)
        self.assertEqual(self.call("list", owner="other")["assets"], [])
        self.assertEqual(self.call("get", owner="other", project_id=other["project_id"]), other)
        self.assertEqual(self.call("get"), self.initial)

    def test_storage_limits_prevent_partial_library_or_project_changes(self):
        data = wav()
        linked = upload(data, project_id=self.project, revision=1, track_id="voice")
        with patch.object(self.store, "retained_bytes", len(data) - 1):
            self.reject(429, "import_audio", **linked)
        with patch.object(self.store, "stored_limit", 0):
            self.reject(429, "import_audio", **linked)
        self.assertEqual(self.call("get"), self.initial)
        self.assertEqual(self.call("list")["assets"], [])
        self.assertEqual(self.call("import_audio", **linked)["project"]["revision"], 2)

    def test_keep_mix_late_revocation_rolls_back_then_repeats_idempotently(self):
        audio = wav(rate=44100, channels=2)
        access = Mock(side_effect=[True, False])
        with patch("studio.composer_audio.render", return_value=audio):
            self.reject(403, "keep_mix", revision=1, authorized=access)
            self.assertEqual(access.call_count, 2)
            self.assertEqual(self.call("list")["assets"], [])
            saved = self.call("keep_mix", revision=1)
            again = self.call("keep_mix", revision=1, author="MCP")
        self.assertEqual(again, saved | {"existing": True})
        self.assertEqual(saved["kind"], "master")
        self.assertEqual(self.call("source", take_id=saved["take_id"]), audio)
        self.assertEqual(
            self.call("list")["assets"], [saved | {"source_project": self.project, "source_revision": 1}]
        )
        self.assertEqual(self.call("get"), self.initial)

    def test_presets_round_trip_mix_only_and_stay_private(self):
        master = {
            "ceiling_db": -2,
            "master_db": 3,
            "mastering": {"enabled": True, "target_lufs": -16, "compression": 42},
        }
        channel = {
            "gain_db": -4,
            "low_db": 2,
            "mid_db": -3,
            "high_db": 1,
            "pan": 10,
            "delay": 12,
            "reverb": 20,
        }
        base = self.call(
            "edit",
            revision=1,
            settings=master,
            track_id="guide",
            track={"instrument": "audio", "mute": True, **channel},
        )
        address = {"project_id": self.project, "revision": 2}
        self.call("preset", name="Wide", **address)
        catalog = self.call("preset", name="close", track_id="guide", **address)
        expected = [
            {"name": "close", "kind": "channel", "settings": channel},
            {"name": "Wide", "kind": "master", "settings": master},
        ]
        self.assertEqual(catalog["presets"], expected)
        self.assertEqual(self.call("get"), base)
        self.assertEqual(self.call("list", owner="other")["presets"], [])
        self.reject(404, "preset", owner="other", name="close", remove=True)
        self.reject(400, "preset", name="close", remove=True, **address)
        self.reject(404, "preset", name="close", track_id="unknown", **address)
        self.call("edit", revision=2, settings={"ceiling_db": -4}, track_id="guide", track={"pan": 55})
        channel_preset, master_preset = self.call("list", author="MCP")["presets"]
        restored = self.call(
            "edit",
            author="MCP",
            revision=3,
            settings=master_preset["settings"],
            track_id="guide",
            track=channel_preset["settings"],
        )
        self.assertEqual(restored, base | {"revision": 4})
        updated = self.call("preset", name="Wide", project_id=self.project, revision=3)
        self.assertEqual(len(updated["presets"]), 2)
        self.assertEqual(updated["presets"][1]["settings"]["ceiling_db"], -4)
        self.assertEqual(self.call("preset", name="Wide", remove=True)["presets"], expected[:1])
        original = self.call("preset", name="Wide", project_id=self.project, revision=1)["presets"][1]
        self.assertEqual(
            original["settings"]["mastering"], {"enabled": False, "target_lufs": -14, "compression": 30}
        )

    def test_place_clip_extends_to_next_bar_and_rejects_invalid_ranges(self):
        asset = self.call("import_audio", **upload(wav()))["asset"]
        body = {"revision": 1, "take_id": asset["take_id"], "track_id": "sample"}
        for changes in [{"duration_ms": 1001}, {"duration_ms": False}, {"start": -1}, {"start": 2**31 - 1}]:
            with self.subTest(changes=changes):
                self.reject(400, "add_audio", **(body | changes))
        self.assertEqual(self.call("get"), self.initial)
        start = ticks(self.initial)
        placed = self.call("add_audio", **body, start=start, duration_ms=300)
        self.assertEqual(placed["bars"], self.initial["bars"] + 1)
        self.assertEqual(
            placed["tracks"][0]["clips"],
            [{"take_id": asset["take_id"], "start": start, "duration_ms": 300, "offset_ms": 0, "gain_db": 0}],
        )
        self.reject(409, "add_audio", **(body | {"revision": 2}))
        self.assertEqual(self.call("get"), placed)

    @unittest.skipUnless(find_spec("numpy") and find_spec("scipy"), "Rendering needs NumPy and SciPy")
    def test_clip_edit_and_undo_preserve_other_stem_and_original_recording(self):
        self.call("edit", revision=1, settings={"bars": 1})
        audio = wav()
        first = self.call(
            "import_audio", **upload(audio, project_id=self.project, revision=2, track_id="voice")
        )
        take = first["asset"]["take_id"]
        project = self.call("add_audio", revision=3, track_id="response", take_id=take, start=960)

        def stem(track, revision):
            return self.call("render", revision=revision, track_id=track)

        voice = stem("voice", 4)
        response = stem("response", 4)
        original = project["tracks"][0]["clips"][0]
        clip = original | {
            "offset_ms": 80,
            "duration_ms": 600,
            "gain_db": -6,
            "processing": {"fade_out_ms": 100},
        }
        edited = self.call("edit", author="MCP", revision=4, track_id="voice", track={"clips": [clip]})
        self.assertEqual(edited["tracks"][1], project["tracks"][1])
        self.assertNotEqual(stem("voice", 5), voice)
        self.assertEqual(stem("response", 5), response)
        self.assertEqual(self.call("source", take_id=take), audio)
        self.assertEqual(self.call("undo", revision=5), project | {"revision": 6})
        self.assertEqual(stem("voice", 6), voice)
        self.assertEqual(stem("response", 6), response)
        self.assertEqual(self.call("get", revision=5), edited)
        self.assertEqual(self.call("source", take_id=take), audio)
