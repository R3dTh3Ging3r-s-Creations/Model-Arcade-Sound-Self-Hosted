"""Run the actual client, API and catalog together in a disposable directory."""

from base64 import b64decode, b64encode
from hashlib import sha256
from importlib.util import find_spec
from io import BytesIO
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import threading
import unittest
from time import sleep
from unittest.mock import patch
import wave

from adapter import Studio
from studio.http import make_server, run_one
from studio.integration_keys import IntegrationKeys
from studio.library import Library


ROOT = Path(__file__).resolve().parents[2]
SCOPES = {"composer:write", "artifact:download"}


class ComposerStdioTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.keys = IntegrationKeys(
            str(self.root / "keys.sqlite"), owner_eligible={"owner", "peer"}.__contains__
        )
        self.owner = self.issue("owner", SCOPES)
        server = make_server(0, self.root / "catalog.sqlite", lambda: {}, integration_keys=self.keys)
        thread = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.01})
        thread.start()
        self.addCleanup(server.server_close)
        self.addCleanup(thread.join)
        self.addCleanup(server.shutdown)
        self.origin = f"http://127.0.0.1:{server.server_port}"
        self.first = self.call("create", title="Keyboard check", template="quartet")
        self.project = self.first["project_id"]

    def issue(self, owner, scopes):
        return self.keys.issue(owner, "Composer test", ttl_seconds=300, scopes=scopes).secret

    def call(self, action, *, secret=None, error=None, content=False, **args):
        if not action.startswith("instrument_") and action not in {
            "create",
            "status",
            "list",
            "bank",
            "import_midi",
            "transcribe",
            "source",
            "preview_clip",
            "import_audio",
        }:
            args["project_id"] = self.project
        name = action if action.startswith("instrument_") else "composer_" + action
        messages = [
            {"method": "initialize", "params": {"protocolVersion": "2025-06-18"}, "id": 1},
            {"method": "notifications/initialized"},
            {"method": "tools/call", "params": {"name": name, "arguments": args}, "id": 2},
        ]
        key = secret or self.owner
        proc = subprocess.run(
            [sys.executable, "-B", "-m", "experiments.studio_mcp"],
            cwd=ROOT,
            input="".join(json.dumps(dict(m, jsonrpc="2.0")) + "\n" for m in messages),
            capture_output=True,
            text=True,
            timeout=95,
            check=True,
            env={
                "STUDIO_API_ORIGIN": self.origin,
                "STUDIO_API_KEY": key,
                "STUDIO_DOWNLOAD_DIR": str(self.root),
            },
        )
        self.assertNotIn(key, proc.stdout)
        self.assertEqual(proc.stderr, "")
        result = json.loads(proc.stdout.splitlines()[-1])["result"]
        text = result["content"][0]["text"]
        if error:
            self.assertTrue(result.get("isError"))
            self.assertIn(error, text)
            return
        self.assertFalse(result.get("isError"), text)
        return result["content"] if content else json.loads(text)

    def change_cello(self):
        patch = {"articulation": "pizzicato", "pan": -6}
        changed = self.call("edit", revision=1, track_id="cello", track=patch)
        expected = [dict(part, **patch) if part["id"] == "cello" else part for part in self.first["tracks"]]
        self.assertEqual(changed, dict(self.first, revision=2, tracks=expected))
        return changed

    def test_permissions_and_revisions_survive_reconnecting_clients(self):
        self.call(
            "list", secret=self.issue("owner", {"project:write", "artifact:download"}), error="authorization"
        )
        self.call("list", secret=self.issue("owner", {"composer:write"}), error="authorization")
        self.call("get", secret=self.issue("peer", SCOPES), error="not found")
        self.assertEqual(self.call("list")["projects"][0]["project_id"], self.project)
        changed = self.change_cello()
        self.call("undo", revision=1, error="composer_get")
        self.assertEqual(self.call("get"), changed)
        self.assertEqual(self.call("get", revision=1), self.first)
        self.assertEqual(self.call("undo", revision=2), dict(self.first, revision=3))
        restored = self.call("restore", revision=3, source_revision=2, track_id="cello")
        self.assertEqual(restored, dict(changed, revision=4))
        versions = self.call("history")["versions"]
        self.assertEqual([v["revision"] for v in versions], [4, 3, 2, 1])
        self.assertTrue(all(v["author"] == "MCP" for v in versions))

    def test_writing_tools_share_the_browser_score_and_undo(self):
        # Start on an actual Studio-authored score, then connect fresh stdio
        # clients to the integration endpoint for every operation.
        from studio.composer import command

        library = Library(self.root / "catalog.sqlite")
        settings = {
            "bars": 10,
            "conductor": [dict(bar=9, bpm=120, beats=3, unit=4, ramp=True)],
            "keys": [dict(bar=9, tonic=2, mode="minor")],
            "sections": [dict(bar=1, name="Theme"), dict(bar=9, name="Coda")],
        }
        initial = command(
            library,
            "owner",
            "Studio",
            dict(project_id=self.project, action="edit", revision=1, settings=settings),
        )
        chords = dict(
            track_id="piano", bar=9, chords=[dict(degree=1, inversion=1), dict(degree=5, quality="7")]
        )
        self.call("chords", revision=1, error="composer_get", **chords)
        self.call("chords", revision=2, secret=self.issue("peer", SCOPES), error="not found", **chords)
        written = self.call("chords", revision=2, **chords)
        self.assertEqual(
            [n["pitch"] for n in written["tracks"][0]["notes"][-7:]], [65, 69, 74, 69, 73, 76, 79]
        )
        section = dict(bar=9, destination=11, name="Coda II")
        row = {"pitch": 36, "hits": [96, 0, 77, 0, 0, 0]}
        pattern = dict(track_id="drums", bar=9, repeats=2, steps=6, rows=[row], swing=25, fill=True)
        self.call("drums", revision=3, **dict(pattern, rows=[dict(row, hits=[0] * 5)]), error="per step")
        self.call("drums", revision=3, **dict(pattern, rows=[dict(row, hits=[True] * 6)]), error="Invalid")
        beat = self.call("drums", revision=3, **pattern)
        self.assertEqual(len(beat["tracks"][3]["notes"]), len(initial["tracks"][3]["notes"]) + 7)
        varied = self.call(
            "humanize", revision=4, track_id="drums", first=9, last=10, timing=15, velocity=10, seed=7
        )
        self.assertNotEqual(varied["tracks"][3], beat["tracks"][3])
        reprise = self.call("repeat_section", revision=5, **section)
        self.assertEqual(reprise["bars"], 12)
        self.assertEqual(reprise["sections"][-1], {"bar": 11, "name": "Coda II"})
        self.assertEqual(reprise["tracks"][1:3], initial["tracks"][1:3])
        self.assertEqual(
            command(library, "owner", "Studio", dict(action="get", project_id=self.project)), reprise
        )
        undone = command(library,"owner","Studio",dict(action="undo",revision=6,project_id=self.project))
        self.assertEqual(undone,dict(varied,revision=7))
        self.assertEqual(self.call("get"),undone)
        for field in ("conductor", "keys", "sections"):
            self.assertEqual(reprise[field][:len(settings[field])],settings[field])

    def test_library_grant_is_separate_from_edit_and_audition(self):
        writer = self.issue("owner", SCOPES | {"library:write"})
        wav = BytesIO()
        with wave.open(wav, "wb") as stream:
            stream.setparams((1, 2, 8000, 0, "NONE", ""))
            stream.writeframes(b"\x80\x03" * 8000)
        data = wav.getvalue()
        upload = dict(
            upload_id="e" * 32,
            kind="recording",
            title="Mic",
            offset_bytes=0,
            final=True,
            audio_base64=b64encode(data).decode(),
        )
        self.call("import_audio", error="library:write", **upload)
        self.call("keep_mix", error="library:write", revision=1)
        self.assertFalse(self.call("list")["assets"])
        saved = self.call("import_audio", secret=writer, **upload)["asset"]
        self.assertEqual(self.call("source", take_id=saved["take_id"])["sha256"], sha256(data).hexdigest())
        track = self.call("add_audio", track_id="mic", revision=1, take_id=saved["take_id"])["tracks"][-1]
        clip = dict(track["clips"][0], processing={"fade_in_ms": 200})
        if find_spec("numpy") and find_spec("scipy"):
            preview = self.call("preview_clip", clip=clip)
            self.assertNotEqual(preview["sha256"], sha256(data).hexdigest())
        score = self.call("edit", revision=2, track_id="mic", track={"clips": [clip]})
        self.assertEqual(score["tracks"][:-1], self.first["tracks"])
        self.assertEqual(score["tracks"][-1]["clips"], [clip])
        channel = self.call("preset", revision=3, name="Voice", track_id="mic")["presets"][0]
        self.assertEqual(channel["kind"], "channel")
        self.assertEqual(self.call("list")["presets"], [channel])
        self.assertFalse(self.call("list", secret=self.issue("peer", SCOPES))["assets"])

    def test_scoped_instrument_tools_across_clients(self):
        from studio import composer_market as market
        from studio.composer_offers import OFFERS
        from studio.composer import command
        from studio.queue import Store

        data = BytesIO()
        with wave.open(data, "wb") as f:
            f.setparams((1, 2, 8000, 0, "NONE", ""))
            f.writeframes(b"\x80\x03" * 8000)
        wav = data.getvalue()
        key = "fp_ukulele"
        arg = dict(instrument=key)
        root = self.root / "installed"
        root.mkdir(mode=0o700)
        self.enterContext(
            patch.dict(os.environ, SOUND_COMPOSER_MARKET=str(root), SOUND_COMPOSER_MANAGER="owner")
        )
        self.enterContext(patch.object(market, "sfizz_root", return_value=root))
        sample = OFFERS[key].samples[0]._replace(size=len(wav), sha256=sha256(wav).hexdigest())
        self.enterContext(patch.dict(OFFERS, {key: OFFERS[key]._replace(samples=(sample,))}))
        self.enterContext(patch.object(market, "_audition", return_value=wav))
        self.enterContext(
            patch.object(market, "_download", side_effect=lambda o, s, p, d: p.write_bytes(wav))
        )
        rendered = BytesIO()
        with wave.open(rendered, "wb") as f:
            f.setparams((2, 2, 44100, 0, "NONE", ""))
            f.writeframes(b"\x80\x03" * 8820)
        with patch.object(market, "_audition", return_value=rendered.getvalue()):
            heard = self.call("instrument_preview", listen=True, content=True, **arg)
            self.assertEqual(heard[1]["type"], "audio")
            self.assertEqual(heard[1]["mimeType"], "audio/wav")
            self.assertTrue(b64decode(heard[1]["data"]).startswith(b"RIFF"))
        report = self.call("status")
        self.assertFalse(report["storage"]["can_manage"])
        self.assertNotIn(str(self.root), str(report))
        writer = self.issue("owner", SCOPES | {"instruments:write"})
        peer = self.issue("peer", SCOPES | {"instruments:write"})
        found = self.call("instrument_search", query="ukulele", availability="downloadable")
        self.assertEqual(found["instruments"], [self.call("instrument_details", **arg)["instrument"]])
        self.assertEqual(self.call("instrument_preview", **arg)["sha256"], sha256(wav).hexdigest())
        self.call("instrument_install", secret=writer, error="instruments:write", **arg)
        command(
            Store(self.root / "catalog.sqlite"),
            "owner",
            "Studio",
            dict(action="instrument_policy", limit_mb=8, allow_mcp=True),
        )
        for secret in (peer, self.owner):
            self.call("instrument_install", secret=secret, error="instruments:write", **arg)
        self.call("instrument_install", secret=writer, **arg)
        for _ in range(10):
            result = self.call("instrument_status", **arg)
            if not result["active"]:
                break
            sleep(0.03)
        self.assertTrue(result["instrument"]["installed"])
        self.assertIn(key, {i["id"] for i in self.call("list", secret=peer)["instruments"]})
        self.call("instrument_remove", secret=peer, error="instruments:write", **arg)
        self.assertFalse(self.call("instrument_remove", secret=writer, **arg)["instrument"]["installed"])
        self.assertEqual(self.call("get"), self.first)

    def keep_tone(self):
        creator = Studio(self.origin, self.issue("owner", {"generation:create", "library:write"}))
        job = creator.call(
            "generate_sound",
            dict(
                model="fixture",
                mode="music",
                duration_seconds=2,
                prompt="Piano test tone",
                idempotency_key="tone",
            ),
        )
        self.assertTrue(run_one(self.root / "catalog.sqlite"))
        take = creator.call("save_to_library", dict(job_id=job["job_id"], title="Test tone"))
        self.assertEqual(self.call("list")["assets"][0]["take_id"], take["take_id"])
        return take["take_id"]

    @unittest.skipUnless(os.environ.get("SOUND_COMPOSER_PITCH_PYTHON"), "Optional Basic Pitch runtime")
    def test_review_transcription_before_adding_notes(self):
        if not (os.environ.get("SOUND_COMPOSER_FLUID") and os.environ.get("SOUND_COMPOSER_BANK")):
            self.skipTest("Enable the sampled piano for this round trip.")
        # Use the first two bars of the original piano part as a kept performance.
        piano = self.call("render", revision=1, track_id="piano")
        clip = BytesIO()
        with wave.open(piano["path"], "rb") as source, wave.open(clip, "wb") as excerpt:
            excerpt.setparams(source.getparams())
            excerpt.writeframes(source.readframes(5 * source.getframerate()))
        studio = Library(self.root / "catalog.sqlite")
        job = studio.submit("owner", "piano", dict(model="fixture", kind="music", duration=5, prompt="Piano"))
        self.assertTrue(studio.complete(job["id"], studio.claim()["attempt"], clip.getvalue()))
        kept, take = studio.keep("owner", job["id"], dict(title="Piano excerpt"))
        self.assertTrue(kept)
        take_id = take["id"]
        self.call("transcribe", secret=self.issue("peer", SCOPES), take_id=take_id, bpm=96, error="not found")
        proposed = self.call("transcribe", take_id=take_id, bpm=96)
        self.assertEqual(self.call("get"), self.first)
        pitches = {n["pitch"] for n in proposed["notes"]}
        self.assertTrue({57, 62, 65} <= pitches, proposed)
        updated = self.call(
            "edit",
            revision=1,
            track_id="transcribed",
            track=dict(instrument="piano", notes=proposed["notes"]),
        )
        self.assertEqual(updated["tracks"][:-1], self.first["tracks"])
        self.assertEqual(updated["tracks"][-1]["notes"], proposed["notes"])

    def test_listen_returns_bounded_inline_audio_and_untouched_stereo_path(self):
        if not (os.environ.get("SOUND_COMPOSER_FLUID") and os.environ.get("SOUND_COMPOSER_BANK")):
            self.skipTest("Enable the sampled piano for the passage check.")
        params = dict(revision=1, start_tick=0, end_tick=960, track_id="piano")
        text, audio = self.call("render", content=True, listen=True, **params)
        metadata = json.loads(text["text"])
        self.assertNotIn("audio", metadata)
        self.assertEqual((audio["type"], audio["mimeType"]), ("audio", "audio/wav"))
        with wave.open(BytesIO(b64decode(audio["data"], validate=True))) as clip:
            self.assertEqual(clip.getparams()[:4], (1, 2, 22050, 27563))
            self.assertTrue(any(clip.readframes(clip.getnframes())))
        raw = Path(metadata["path"]).read_bytes()
        with wave.open(BytesIO(raw)) as wav:
            self.assertEqual(wav.getparams()[:4], (2, 2, 44100, 55125))
        self.assertEqual(sha256(raw).hexdigest(), self.call("render", **params)["sha256"])
        self.assertEqual(self.call("get"), self.first)

    def test_sampled_stems_and_in_context_audition(self):
        if not (os.environ.get("SOUND_COMPOSER_FLUID") and os.environ.get("SOUND_COMPOSER_BANK")):
            self.skipTest("Set SOUND_COMPOSER_FLUID and SOUND_COMPOSER_BANK for the real audio check.")

        def print_wav(revision, **settings):
            result = self.call("render", revision=revision, **settings)
            with wave.open(result["path"], "rb") as wav:
                self.assertEqual(wav.getnchannels(), 2)
                self.assertEqual(wav.getnframes(), 22 * wav.getframerate())
                self.assertTrue(any(wav.readframes(wav.getnframes())))
            self.assertEqual(sha256(Path(result["path"]).read_bytes()).hexdigest(), result["sha256"])
            return result["sha256"]

        with wave.open(self.call("bank", instrument="piano")["path"], "rb") as bank:
            self.assertTrue(any(bank.readframes(bank.getnframes())))
        original = print_wav(1)
        stems = {t["id"]: print_wav(1, track_id=t["id"]) for t in self.first["tracks"]}
        changed = self.change_cello()
        for track_id, digest in stems.items():
            self.assertEqual(print_wav(2, track_id=track_id) == digest, track_id != "cello")
        self.assertNotEqual(print_wav(2), original)
        self.assertEqual(print_wav(2, track_id="cello", source_revision=1), original)
        self.assertEqual(self.call("get"), changed)
        clip = dict(take_id=self.keep_tone(), start=480, offset_ms=100, duration_ms=900, gain_db=-6)
        self.call("edit", revision=2, track_id="tone", track={"instrument": "audio", "clips": [clip]})
        with wave.open(self.call("render", revision=3, track_id="tone")["path"], "rb") as wav:
            self.assertFalse(any(wav.readframes(round(0.625 * wav.getframerate()))))
            self.assertTrue(any(wav.readframes(round(0.9 * wav.getframerate()))))
            self.assertFalse(any(wav.readframes(wav.getnframes())))

    def test_import_midi_creates_a_separate_editable_score(self):
        result = self.call("midi", revision=1)
        data = b64encode(Path(result["path"]).read_bytes()).decode("ascii")
        imported = self.call("import_midi", title="Copy", midi_base64=data)
        self.assertNotEqual(imported["project_id"], self.project)
        self.assertEqual(self.call("get"), self.first)
        self.project = imported["project_id"]
        self.assertEqual(self.call("get"), imported)
        edited = self.call("edit", revision=1, track_id=imported["tracks"][0]["id"], track={"pan": 20})
        self.assertEqual(edited["tracks"][0]["pan"], 20)
        self.assertEqual(edited["tracks"][1:], imported["tracks"][1:])

    def test_tonejs_imports_all_quartet_events(self):
        node = shutil.which("node")
        if (
            not node
            or subprocess.run(
                [node, "-e", "require.resolve('@tonejs/midi')"], capture_output=True, timeout=10
            ).returncode
        ):
            self.skipTest("Provide @tonejs/midi via NODE_PATH for independent MIDI checks.")
        result = self.call("midi", revision=1)
        script = """
            const {Midi} = require('@tonejs/midi');
            const midi = new Midi(require('fs').readFileSync(process.argv[1]));
            console.log(JSON.stringify({
                bpm: midi.header.tempos[0].bpm, meter: midi.header.timeSignatures[0].timeSignature,
                ppq: midi.header.ppq, tracks: midi.tracks.map(t => ({
                    name: t.name, channel: t.channel, program: t.instrument.number,
                    notes: t.notes.map(n => [n.ticks, n.midi, n.durationTicks, Math.round(n.velocity * 127)])
                }))
            }));
        """
        parsed = json.loads(subprocess.check_output([node, "-e", script, result["path"]], timeout=10))
        self.assertEqual((parsed["bpm"], parsed["meter"], parsed["ppq"]), (96, [4, 4], 480))
        self.assertEqual(
            [(t["channel"], t["program"]) for t in parsed["tracks"]], [(0, 0), (1, 42), (2, 48), (9, 0)]
        )
        for received, expected in zip(parsed["tracks"], self.first["tracks"], strict=True):
            self.assertEqual(received["name"], expected["name"])
            events = [[n["start"], n["pitch"], n["length"], n["velocity"]] for n in expected["notes"]]
            self.assertEqual(sorted(received["notes"]), sorted(events))
