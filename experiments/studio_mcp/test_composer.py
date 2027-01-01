"""Composer transport, version and local artifact contracts through the stdio adapter."""

from base64 import b64decode, b64encode
from hashlib import sha256
from http.server import BaseHTTPRequestHandler, HTTPServer
from io import BytesIO
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch
import wave

from adapter import Studio, ToolError


KEY = "ezs1." + ("1" * 32) + "." + ("a" * 43)
PROJECT = {"project_id": "3" * 32}
HEAD = {**PROJECT, "revision": 2}
NOTE = {"pitch": 52, "velocity": 90, "start": 480, "length": 240}
CLIP = {"take_id": "a" * 32, "start": 960, "offset_ms": 40, "duration_ms": 1000, "gain_db": -2}
TRACK = {
    "name": "Cello",
    "instrument": "cello",
    "articulation": "pizzicato",
    "gain_db": -4,
    "pan": -15,
    "mute": False,
    "solo": True,
    "low_db": 3,
    "mid_db": -2,
    "high_db": 4,
    "reverb": 23,
    "delay": 19,
    "notes": [NOTE],
    "automation": [{"tick": 480, "db": 0}],
    "clips": [CLIP],
}
SETTINGS = {
    "title": "Andante",
    "bpm": 108,
    "beats": 6,
    "unit": 8,
    "bars": 32,
    "conductor": [{"bar": 5, "beats": 4, "unit": 4, "bpm": 120, "ramp": True}],
    "keys": [{"bar": 1, "tonic": 5, "mode": "major"}],
    "sections": [{"bar": 2, "name": "First verse"}],
    "master_db": 1,
    "ceiling_db": -2,
}
MIDI = b"MThd\x00\x00\x00\x06\x00\x00\x00\x01\x01\xe0MTrk\x00\x00\x00\x04\x00\xff\x2f\x00"
WAV = (
    b"RIFF"
    + (38).to_bytes(4, "little")
    + b"WAVEfmt "
    + bytes.fromhex("10000000 0100 0100 80bb0000 00770100 0200 1000")
    + b"data\x02\0\0\0\0\0"
)


class Endpoint(BaseHTTPRequestHandler):
    def log_message(self, *_):
        pass

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        self.server.calls.append((self.path, self.headers["Authorization"], self.headers["Accept"], body))
        self.send_response(self.server.status)
        self.send_header("Content-Type", self.server.mime)
        self.send_header("Content-Length", str(len(self.server.data)))
        self.send_header("Content-Disposition", 'attachment; filename="../unsafe"')
        self.end_headers()
        self.wfile.write(self.server.data)


class ComposerAdapterTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.downloads = Path(tmp.name)
        self.server = HTTPServer(("127.0.0.1", 0), Endpoint)
        self.server.calls = []
        self.server.status = 200
        self.server.mime = "application/json"
        self.server.data = json.dumps(HEAD).encode()
        thread = threading.Thread(target=self.server.serve_forever, kwargs={"poll_interval": 0.01})
        thread.start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(thread.join)
        self.addCleanup(self.server.shutdown)
        self.origin = f"http://127.0.0.1:{self.server.server_port}"
        self.studio = Studio(self.origin, KEY, self.downloads)

    def test_actions_and_partial_updates_preserve_identity(self):
        for action, args in [
            ("list", {}),
            ("create", {"title": "Winter", "template": "quartet"}),
            ("create", {"title": "Orchestral study", "template": "light"}),
            ("create", {"title": "Chamber study", "template": "light_chamber"}),
            ("create", {"title": "Rephrased", "template": "light_rephrased"}),
            ("create", {"title": "At the Door", "template": "light_at_the_door"}),
            ("perform", dict(HEAD, track_id="lead", start=0, end=960, phrasing="bow", expression_peak=95)),
            ("edit", dict(HEAD, track_id="lead", track={"pitch_mode": "cents", "articulation": "slur"})),
            ("get", PROJECT),
            ("get", HEAD),
            ("history", PROJECT),
            ("edit", dict(HEAD, settings=SETTINGS)),
            ("edit", dict(HEAD, track_id="cello", track=TRACK)),
            ("edit", dict(HEAD, track_id="cello", track={"notes": []})),
            ("edit", dict(HEAD, remove_id="cello")),
            ("undo", HEAD),
            ("restore", dict(HEAD, source_revision=1, track_id="cello")),
            ("restore", dict(HEAD, source_revision=1)),
        ]:
            with self.subTest(action=action):
                self.assertEqual(self.studio.call("composer_" + action, args), HEAD)
                self.assertEqual(
                    self.server.calls[-1],
                    ("/api/v1/composer", "Bearer " + KEY, "application/json", dict(args, action=action)),
                )

    def test_invalid_phrasing_never_reaches_server(self):
        args = dict(HEAD, track_id="lead", start=0, end=480, phrasing="connect")
        for bad in (dict(pitch=50), dict(phrasing="smooth"), dict(expression_peak=0), dict(expression_peak=True)):
            with self.subTest(bad=bad), self.assertRaises(ToolError):
                self.studio.call("composer_perform", args | bad)
        with self.assertRaises(ToolError):
            self.studio.call("composer_perform", dict(HEAD, track_id="lead", start=0, end=480,
                                                       articulation="natural", expression_peak=81))
        self.assertFalse(self.server.calls)

    def test_import_accepts_inline_midi_only(self):
        args = dict(title="Autumn", midi_base64=b64encode(MIDI).decode("ascii"))
        self.assertEqual(self.studio.call("composer_import_midi", args), HEAD)
        self.assertEqual(self.server.calls[-1][-1], dict(args, action="import_midi"))
        for bad in [
            dict(args, path="/score.mid"),
            dict(args, midi_base64="file:///private/score.mid"),
            dict(args, midi_base64="A" * 500004),
            dict(args, midi_base64="A" * 39),
        ]:
            with self.assertRaises(ToolError):
                self.studio.call("composer_import_midi", bad)
        self.assertEqual(len(self.server.calls), 1)

    def test_transcription_is_a_read_only_suggestion(self):
        args = {"take_id": CLIP["take_id"], "bpm": 120}
        self.server.data = json.dumps({"notes": [NOTE]}).encode()
        with patch.object(self.studio, "connect", wraps=self.studio.connect) as connect:
            self.assertEqual(self.studio.call("composer_transcribe", args), {"notes": [NOTE]})
            connect.assert_called_once_with(210)
        self.assertEqual(self.server.calls[-1][-1], dict(args, action="transcribe"))
        with self.assertRaises(ToolError):
            self.studio.call("composer_transcribe", dict(args, bpm=29))
        self.assertEqual(len(self.server.calls), 1)
        self.server.data = json.dumps({"notes": [dict(NOTE, velocity=0)]}).encode()
        with self.assertRaises(ToolError):
            self.studio.call("composer_transcribe", args)

    def test_invalid_edits_never_reach_server(self):
        for bad in [
            HEAD,
            dict(HEAD, track=TRACK),
            dict(HEAD, track_id="cello"),
            dict(HEAD, settings={"unit": 3}),
            dict(HEAD, settings={"master_db": 25}),
            dict(HEAD, settings={"owner": "someone"}),
            dict(HEAD, settings={"conductor": [dict(SETTINGS["conductor"][0], ramp=1)]}),
            dict(HEAD, settings={"conductor": [dict(SETTINGS["conductor"][0], bar=1)]}),
            dict(HEAD, settings={"sections": [dict(bar=1, name="Repeat")] * 129}),
            dict(HEAD, settings={"keys": [dict(bar=1, tonic=12, mode="major")]}),
            dict(HEAD, remove_id="../cell"),
            dict(HEAD, revision=True, remove_id="cello"),
            dict(HEAD, settings={}),
        ]:
            with self.subTest(args=bad), self.assertRaises(ToolError):
                self.studio.call("composer_edit", bad)
        for bad in [
            {},
            {"solo": 1},
            {"pan": 105},
            {"reverb": -5},
            {"articulation": "other"},
            {"notes": [dict(NOTE, velocity=0)]},
            {"notes": [dict(NOTE, pitch=128)]},
            {"notes": [dict(NOTE, start=True)]},
            {"notes": ["42"]},
            {"notes": [NOTE] * 8193},
            {"clips": [dict(CLIP, path="test.wav")]},
            {"automation": [{"tick": 0, "db": -62}]},
        ]:
            with self.subTest(fields=list(bad)), self.assertRaises(ToolError):
                self.studio.call("composer_edit", dict(HEAD, track_id="cello", track=bad))
        with self.assertRaises(ToolError):
            self.studio.call("composer_render", dict(HEAD, source_revision=1))
        self.assertFalse(self.server.calls)

    def test_binary_formats_routing_and_immutable_downloads(self):
        paths = []
        for action, args, data, mime, suffix in [
            ("render", HEAD, WAV, "audio/wav", ".wav"),
            ("render", dict(HEAD, track_id="cello"), WAV, "audio/wav", ".wav"),
            ("render", dict(HEAD, track_id="cello", source_revision=1), WAV, "audio/wav", ".wav"),
            ("midi", dict(HEAD, track_id="cello"), MIDI, "audio/midi", ".mid"),
            ("bank", {"instrument": "piano"}, WAV, "audio/wav", ".wav"),
        ]:
            self.server.mime, self.server.data = mime, data
            result = self.studio.call("composer_" + action, args)
            self.assertEqual(
                self.server.calls[-1], ("/api/v1/composer", "Bearer " + KEY, mime, dict(args, action=action))
            )
            path = Path(result["path"])
            self.assertEqual((path.parent, path.suffix), (self.downloads, suffix))
            self.assertNotIn("job_id", result)
            self.assertEqual({k: result[k] for k in args}, args)
            self.assertEqual(result["sha256"], sha256(data).hexdigest())
            self.assertEqual(path.read_bytes(), data)
            paths.append(path)
        self.assertEqual(len(paths), len(set(paths)))
        self.assertCountEqual(self.downloads.iterdir(), paths)

    def test_passage_arguments_rejected_before_network_access(self):
        for bad in [
            dict(listen=True),
            dict(start_tick=0),
            dict(end_tick=1),
            dict(start_tick=1, end_tick=1),
            dict(start_tick=2, end_tick=1),
            dict(start_tick=False, end_tick=1),
            dict(start_tick=0, end_tick=1, listen=1),
            dict(start_tick=0, end_tick=1, solo=False),
            dict(track_id="cello", solo=True),
            dict(start_tick=0, end_tick=1, path="local.wav", listen=True),
        ]:
            with self.subTest(bad=bad), self.assertRaises(ToolError):
                self.studio.call("composer_render", dict(HEAD, **bad))
        self.assertFalse(self.server.calls)

    def test_listen_decodes_response_only_and_never_forwards_listen(self):
        data = BytesIO()
        with wave.open(data, "wb") as wav:
            wav.setparams((2, 2, 44100, 0, "NONE", ""))
            wav.writeframes(b"\x00\x40\x00\x00" * (8 * 44100))
        self.server.mime, self.server.data = "audio/wav", data.getvalue()
        args = dict(HEAD, track_id="cello", source_revision=1, start_tick=10, end_tick=6154, solo=True)
        with patch.object(Path, "read_bytes", side_effect=AssertionError("Do not reopen a path")):
            result = self.studio.call("composer_render", dict(args, listen=True))
        self.assertEqual(self.server.calls[-1][-1], dict(args, action="render"))
        self.assertEqual(Path(result["path"]).read_bytes(), self.server.data)
        with wave.open(BytesIO(b64decode(result["audio"]["data"], validate=True))) as wav:
            self.assertEqual(wav.getparams()[:4], (1, 2, 22050, 8 * 22050))
            self.assertEqual(wav.readframes(1), b"\x00\x20")
        for invalid in (WAV, data.getvalue()[:-4]):
            self.server.data = invalid
            with self.assertRaises(ToolError):
                self.studio.call("composer_render", dict(args, listen=True))
        with patch.object(self.studio, "connect") as connect:
            response = connect.return_value.getresponse.return_value
            response.status = 200
            response.getheader.return_value = "audio/wav"
            response.getheaders.return_value = [("Content-Length", str(len(data.getvalue()) + 4))]
            with self.assertRaisesRegex(ToolError, "8 seconds"):
                self.studio.call("composer_render", dict(args, listen=True))
            response.read.assert_not_called()
        self.assertEqual(list(self.downloads.iterdir()), [Path(result["path"])])

    def test_invalid_or_refused_export_never_writes_output(self):
        for mime, data in [("audio/wav", MIDI), ("audio/midi", WAV), ("audio/midi", MIDI[:15])]:
            self.server.mime, self.server.data = mime, data
            with self.assertRaises(ToolError):
                self.studio.call("composer_midi", HEAD)
        with self.assertRaisesRegex(ToolError, "STUDIO_DOWNLOAD_DIR"):
            Studio(self.origin, KEY).call("composer_render", HEAD)
        self.assertFalse(list(self.downloads.iterdir()))

    def test_conflict_prompts_refresh_and_never_replays(self):
        self.server.data = KEY.encode()
        self.server.status = 409
        with self.assertRaisesRegex(ToolError, "composer_get"):
            self.studio.call("composer_undo", HEAD)
        self.assertEqual(len(self.server.calls), 1)
        with patch.object(self.studio, "connect") as connect:
            connect.return_value.request.side_effect = TimeoutError(KEY)
            with self.assertRaisesRegex(ToolError, "^Studio download failed[.]$"):
                self.studio.call("composer_render", HEAD)
            connect.assert_called_once_with(420)

    def test_large_score_survives_both_stdio_directions(self):
        notes = [dict(NOTE, start=i * 60) for i in range(8192)]
        edit = dict(HEAD, track_id="cello", track={"notes": notes})
        score = dict(PROJECT, revision=3, tracks=[dict(TRACK, notes=notes)])
        self.server.data = json.dumps(score).encode()
        messages = [
            {"method": "initialize", "params": {"protocolVersion": "2025-06-18"}, "id": 1},
            {"method": "notifications/initialized"},
            {"method": "tools/list", "id": 2},
            {"method": "tools/call", "id": 3, "params": {"name": "composer_edit", "arguments": edit}},
        ]

        def rpc():
            return subprocess.run(
                [sys.executable, "-m", "experiments.studio_mcp"],
                cwd=Path(__file__).resolve().parents[2],
                capture_output=True,
                timeout=10,
                env={**os.environ, "STUDIO_API_KEY": KEY, "STUDIO_API_ORIGIN": self.origin},
                text=True,
                input="".join(json.dumps(dict(m, jsonrpc="2.0")) + "\n" for m in messages),
            )

        reply = rpc()
        self.assertEqual((reply.returncode, reply.stderr), (0, ""))
        self.assertNotIn(KEY, reply.stdout)
        _, listed, edited = map(json.loads, reply.stdout.splitlines())
        tools = {t["name"]: t for t in listed["result"]["tools"]}
        for action in ("list", "get", "history", "transcribe"):
            self.assertTrue(tools["composer_" + action]["annotations"]["readOnlyHint"])
        self.assertFalse(tools["composer_edit"]["annotations"]["readOnlyHint"])
        self.assertEqual(json.loads(edited["result"]["content"][0]["text"]), score)
        self.assertEqual(self.server.calls[0][-1], dict(edit, action="edit"))
        messages[-1]["params"]["name"] = "list_models"
        self.assertEqual(rpc().returncode, 2)
        self.assertEqual(len(self.server.calls), 1)
