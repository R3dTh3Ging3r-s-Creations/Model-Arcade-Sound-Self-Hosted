"""Exercise the actual launcher, local HTTP service and stdio tool adapter."""
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch
import wave

from experiments.studio_mcp.adapter import Studio, ToolError
from studio import self_hosted


class RendererCheckTest(unittest.TestCase):
    def check_cli(self, data, *options):
        return subprocess.run([sys.executable, "launch.py", "--data", str(data),
                               "--check-renderers", *options],
                              text=True, capture_output=True, timeout=10)

    def test_check_never_creates_data_or_recovers_the_queue(self):
        with tempfile.TemporaryDirectory() as folder:
            data = Path(folder) / "studio"
            result = self.check_cli(data)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn("one-second in-memory", result.stdout)
            self.assertFalse(data.exists())
            data.mkdir(mode=0o700)
            db = data / "studio.sqlite"
            db.write_bytes(b"leave existing state alone")
            self.assertEqual(self.check_cli(data).returncode, 0)
            self.assertEqual(list(data.iterdir()), [db])
            self.assertEqual(db.read_bytes(), b"leave existing state alone")

    def test_check_fails_without_fallback_or_credential_changes(self):
        with tempfile.TemporaryDirectory() as folder:
            data = Path(folder) / "studio"
            missing = str(Path(folder) / "missing-model")
            result = self.check_cli(data, "--stable-audio", missing)
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("Renderer check failed", result.stderr)
            self.assertNotIn(missing, result.stderr)
            self.assertNotIn("synthesizer passed", result.stdout)
            for flags in [("--issue-mcp-key",), ("--revoke-mcp-key", "id"),
                          ("--device", "cuda"), ("--ace-cpu", "--ace-xl-gpu", "0")]:
                self.assertNotEqual(self.check_cli(data, *flags).returncode, 0)
            self.assertFalse(data.exists())

    def test_check_uses_startup_verification_for_each_ace_profile(self):
        from argparse import ArgumentParser, Namespace
        for index in (None, 0, 1):
            args = Namespace(ace_cpu=index is None, ace_xl_gpu=index,
                             stable_audio=None, check_renderers=True)
            with self.subTest(index=index), patch("builtins.print"), \
                    patch.object(Path, "is_file", return_value=True), \
                    patch("os.access", return_value=True), \
                    patch("subprocess.run") as run, \
                    patch.object(self_hosted.AceRuntime, "verified") as verify:
                self_hosted._check_renderers(args, ArgumentParser())
                self.assertEqual(run.call_args.args[0][:3], ["/usr/bin/systemctl", "--user", "show"])
                verify.assert_called_once_with(gpu_index=index)
                verify.return_value.recover_queue.assert_not_called()


class LocalServerTest(unittest.TestCase):
    def test_generate_download_revoke(self):
        with tempfile.TemporaryDirectory() as folder:
            data = Path(folder)
            cli = [sys.executable, "launch.py", "--data", folder]
            with subprocess.Popen([*cli, "--port", "0"], stdout=subprocess.PIPE, text=True) as server:
                try:
                    url = server.stdout.readline().strip().removeprefix("Open ").rstrip("/")
                    self.assertTrue(url.startswith("http://127.0.0.1:"))
                    self.assertEqual((data / "browser.token").stat().st_mode & 0o777, 0o600)
                    info = subprocess.check_output([*cli, "--issue-mcp-key"], text=True).splitlines()
                    key_id, secret = (line.split()[-1] for line in info)
                    client = Studio(url, secret, folder)
                    self.assertEqual(client.call("list_models", {})["models"][0]["id"], "fixture")
                    downloads = set()
                    for kind, mode, seed in [("music", "instrumental", 42),
                                             ("music", "instrumental", 43), ("sfx", "one-shot", 44)]:
                        args = dict(model="fixture", kind=kind, mode=mode, prompt="Dark brass bell",
                                    seed=seed, duration=2, idempotency_key=f"example-render-{seed}")
                        job_id = client.call("generate_recipe", args)["job_id"]
                        self.assertEqual(job_id, client.call("generate_recipe", args)["job_id"])
                        job = {"job_id": job_id}
                        for _ in range(100):
                            state = client.call("get_job_status", job)["status"]
                            if state not in ("queued", "running"):
                                break
                            time.sleep(.1)
                        self.assertEqual(state, "ready")
                        download = client.call("download_wav", job)
                        self.assertNotIn(download["sha256"], downloads)
                        downloads.add(download["sha256"])
                        with wave.open(download["path"], "rb") as wav:
                            self.assertEqual(wav.getnframes(), 2 * wav.getframerate())
                            self.assertTrue(any(wav.readframes(wav.getnframes())))
                    subprocess.check_output([*cli, "--revoke-mcp-key", key_id])
                    with self.assertRaises(ToolError):
                        client.call("list_models", {})
                finally:
                    server.terminate()
