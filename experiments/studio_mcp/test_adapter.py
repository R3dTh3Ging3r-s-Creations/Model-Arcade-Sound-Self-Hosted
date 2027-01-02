import json
import os
import subprocess
import sys
import threading
import unittest
from unittest.mock import Mock, patch, call
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

from adapter import Studio, ToolError

KEY = "ezs1." + ("1" * 32) + "." + ("a" * 43)
REPO = Path(__file__).resolve().parents[2]
ENTRY = [sys.executable, "-m", "experiments.studio_mcp"]
JOB = {"id": "a" * 32, "status": "queued", "path": "/private/tmp/audio.wav"}
ARGS = {"model": "example", "mode": "music", "prompt": "Instrumental dance",
        "duration_seconds": 30, "idempotency_key": "attempt-1"}


class Fake(BaseHTTPRequestHandler):
    def log_message(self, *_args):
        pass

    def handle_request(self):
        length = int(self.headers.get("Content-Length", 0))
        body = json.loads(self.rfile.read(length)) if length else None
        self.server.calls.append((self.command, self.path, self.headers.get("Authorization"),
                                  self.headers.get("Idempotency-Key"), body))
        if getattr(self.server, "drop_response", False):
            self.server.drop_response = False
            self.close_connection = True
            return
        code = self.server.status
        default = ({"models": [{"id": "example", "modes": {"music": ["instrumental"]}, "path": "internal"}]}
                   if self.path.endswith("/capabilities") else JOB)
        payload = self.server.payload if self.server.payload is not None else default
        self.send_response(code)
        if code == 307:
            self.send_header("Location", "/forbidden-redirect")
        self.end_headers()
        self.wfile.write(json.dumps(payload).encode())

    do_GET = do_POST = handle_request


class AdapterTests(unittest.TestCase):
    def setUp(self):
        self.fake = HTTPServer(("127.0.0.1", 0), Fake)
        self.fake.calls, self.fake.status, self.fake.payload = [], 200, None
        self.thread = threading.Thread(target=self.fake.serve_forever, kwargs={"poll_interval": 0.01})
        self.thread.start()
        self.origin = f"http://127.0.0.1:{self.fake.server_port}"
        self.studio = Studio(self.origin, KEY)

    def tearDown(self):
        self.fake.shutdown()
        self.thread.join()
        self.fake.server_close()

    def test_interrupted_status_uses_one_fresh_connection(self):
        first = Mock()
        first.getresponse.side_effect = TimeoutError("private response")
        real_connect = self.studio.connect
        with patch.object(self.studio, "connect", side_effect=[first, real_connect(10)]) as connect:
            result = self.studio.call("get_job_status", {"job_id": JOB["id"]})
        self.assertEqual(result["status"], "queued")
        self.assertEqual(connect.call_args_list, [call(3), call(10)])
        first.close.assert_called_once()
        self.assertEqual(len(self.fake.calls), 1)

    def test_dropped_response_retries_only_the_same_status_read(self):
        self.fake.drop_response = True
        status = self.studio.call("get_job_status", {"job_id": JOB["id"]})
        self.assertEqual(status["job_id"], JOB["id"])
        self.assertEqual([c[:2] for c in self.fake.calls], [("GET", "/api/v1/jobs/" + JOB["id"])] * 2)

        self.fake.calls.clear()
        self.fake.drop_response = True
        with self.assertRaisesRegex(ToolError, "^Studio request failed[.]$"):
            self.studio.call("generate_sound", ARGS)
        self.assertEqual([c[:2] for c in self.fake.calls], [("POST", "/api/v1/jobs")])

    def test_status_failure_is_bounded_and_never_retries_writes(self):
        for method, path, count in [("GET", "/jobs/abc", 2), ("GET", "/capabilities", 1),
                                    ("GET", "/jobs/abc/artifact", 1), ("POST", "/jobs", 1),
                                    ("POST", "/jobs/abc/cancel", 1), ("POST", "/batches", 1)]:
            with self.subTest(method=method, path=path), patch.object(self.studio, "connect") as connect:
                connect.return_value.request.side_effect = ConnectionResetError(KEY)
                with self.assertRaisesRegex(ToolError, "^Studio request failed[.]$"):
                    self.studio.request(method, path)
                self.assertEqual(connect.call_count, count)
                self.assertEqual(connect.return_value.close.call_count, count)

    def test_status_denial_and_malformed_json_are_not_retried(self):
        for status, payload in [(403, {}), (200, [])]:
            self.fake.calls.clear()
            self.fake.status, self.fake.payload = status, payload
            with self.assertRaises(ToolError):
                self.studio.call("get_job_status", {"job_id": JOB["id"]})
            self.assertEqual(len(self.fake.calls), 1)

    def test_stdio_workflow(self):
        def msg(method, rid=None, params=None):
            return {"jsonrpc": "2.0", "method": method,
                    **({} if rid is None else {"id": rid}),
                    **({} if params is None else {"params": params})}
        def call(rid, name, **arguments):
            return msg("tools/call", rid, {"name": name, "arguments": arguments})

        messages = [
            msg("tools/list", 0), msg("initialize", 1, {"protocolVersion": "2025-06-18"}),
            msg("notifications/initialized"), msg("tools/list", 2),
            call(3, "list_models"), call(4, "generate_sound", **ARGS),
            call(5, "generate_sound", **ARGS), call(6, "get_job_status", job_id=JOB["id"]),
            call(7, "get_job_status", job_id="../x"), call(8, "anything_else"),
        ]
        proc = subprocess.run(ENTRY, cwd=REPO, text=True, capture_output=True, timeout=10,
                              input="\n".join(map(json.dumps, messages)) + "\n",
                              env={**os.environ, "STUDIO_API_ORIGIN": self.origin, "STUDIO_API_KEY": KEY})
        self.assertEqual(proc.returncode, 0)
        self.assertEqual(proc.stderr, "")
        self.assertNotIn(KEY, proc.stdout)
        self.assertNotIn(JOB["path"], proc.stdout)
        results = {line["id"]: line for line in map(json.loads, proc.stdout.splitlines())}
        self.assertEqual(set(results), set(range(9)))
        self.assertEqual(results[0]["error"]["code"], -32002)
        self.assertEqual(results[1]["result"]["protocolVersion"], "2025-06-18")
        server = results[1]["result"]["serverInfo"]
        self.assertEqual(server["name"], "model-arcade-studio-local")
        self.assertEqual(server["title"], "Model Arcade: Sound & Music")
        self.assertEqual([tool["name"] for tool in results[2]["result"]["tools"]],
                         ["list_models", "generate_sound", "generate_recipe", "get_job_status",
                          "save_to_library", "add_to_current_project", "retry_batch_take", "cancel_job", "render_loop", "download_mp3", "download_wav", "generate_batch",
                          "composer_list", "composer_create", "composer_get", "composer_edit",
                          "composer_perform", "composer_chords", "composer_drums",
                          "composer_humanize", "composer_repeat_section", "composer_undo", "composer_history", "composer_restore", "composer_render",
                          "composer_midi", "composer_bank", "composer_transcribe", "composer_import_midi",
                          "composer_bus", "composer_favorite", "composer_source", "composer_preview_clip",
                          "composer_analyze", "composer_keep_mix", "composer_import_audio",
                          "composer_add_audio", "composer_preset", "instrument_search", "instrument_details",
                          "instrument_preview","instrument_install","instrument_status","instrument_remove","composer_status","soundscape_guide"])
        self.assertIn("example", results[3]["result"]["content"][0]["text"])
        self.assertEqual([json.loads(results[i]["result"]["content"][0]["text"])
                          for i in (4, 5, 6)], [{"job_id": JOB["id"], "status": "queued"}] * 3)
        self.assertTrue(results[7]["result"]["isError"])
        self.assertEqual(results[8]["error"]["code"], -32602)
        self.assertEqual(self.fake.calls, [
            ("GET", "/api/v1/capabilities", f"Bearer {KEY}", None, None),
            *[("POST", "/api/v1/jobs", f"Bearer {KEY}", "attempt-1",
               {"model": "example", "prompt": "Instrumental dance", "duration": 30,
                "kind": "music", "mode": "instrumental"})] * 2,
            ("GET", f"/api/v1/jobs/{JOB['id']}", f"Bearer {KEY}", None, None),
        ])

    def test_entry_point_missing_key_only_reports_configuration_hint_to_stderr(self):
        env = dict(os.environ, STUDIO_API_ORIGIN=self.origin)
        env.pop("STUDIO_API_KEY", None)
        proc = subprocess.run(ENTRY, cwd=REPO, text=True, capture_output=True, timeout=10, env=env)
        self.assertEqual(proc.returncode, 2)
        self.assertEqual(proc.stdout, "")
        self.assertIn("inject STUDIO_API_KEY", proc.stderr)
        self.assertFalse(self.fake.calls)

    def test_example_cannot_ship_a_key_or_remote_origin(self):
        example = json.loads(Path(__file__).with_name("client-example.json").read_text(encoding="utf-8"))
        self.assertEqual(example["args"], ["-m", "experiments.studio_mcp"])
        self.assertEqual(example["env"], {"STUDIO_API_ORIGIN": "http://127.0.0.1:8765"})
        self.assertNotIn("STUDIO_API_KEY", json.dumps(example))
        self.assertTrue(Path(example["cwd"]).is_absolute() if os.name != "nt" else example["cwd"].startswith("/"))

    def test_redirection_is_not_followed(self):
        self.fake.status = 307
        with self.assertRaisesRegex(ToolError, "unexpected response"):
            self.studio.call("list_models", {})
        self.assertEqual(len(self.fake.calls), 1)

    def test_error_body_not_propagated(self):
        self.fake.status, self.fake.payload = 403, {"detail": KEY + "/private"}
        with self.assertRaisesRegex(ToolError, "^Studio authorization failed\\.$"):
            self.studio.call("list_models", {})

    def test_oversize_and_secret_echo_refused(self):
        for payload in [{"models": [], "unexpected": KEY}, {"models": [], "large": "x" * 65537}]:
            self.fake.payload = payload
            with self.assertRaisesRegex(ToolError, "^Studio returned an unexpected response\\.$"):
                self.studio.call("list_models", {})

    def test_refuses_non_loopback_origins_and_missing_key(self):
        for origin in ["https://127.0.0.1:1234", "http://127.0.0.1:1234/api",
                       "http://localhost:1234", "http://user@127.0.0.1:1234",
                       "http://example.com:1234", "http://127.0.0.1:1234?key=abc"]:
            with self.subTest(origin=origin), self.assertRaises(ValueError):
                Studio(origin, KEY)
        with self.assertRaises(ValueError):
            Studio(self.origin, "")
        self.assertFalse(self.fake.calls)

    def test_policy_and_invalid_argument_fail_without_network(self):
        for args in [{**ARGS, "owner": "other"}, {**ARGS, "duration_seconds": True},
                     {**ARGS, "mode": "ambience", "duration_seconds": 61}]:
            with self.assertRaises(ToolError):
                self.studio.call("generate_sound", args)
        self.assertFalse(self.fake.calls)

    def test_wrong_job_identity_refused(self):
        with self.assertRaisesRegex(ToolError, "unexpected response"):
            self.studio.call("get_job_status", {"job_id": "b" * 32})


if __name__ == "__main__":
    unittest.main()
