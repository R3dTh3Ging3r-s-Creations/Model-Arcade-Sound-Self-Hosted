"""Exercise the actual launcher, local HTTP service and stdio tool adapter."""
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import unittest
import wave

from experiments.studio_mcp.adapter import Studio, ToolError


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
                    for kind, mode in [("music", "instrumental"), ("sfx", "one-shot")]:
                        args = dict(model="fixture", kind=kind, mode=mode, prompt="Dark brass bell",
                                    seed=42, duration=2, idempotency_key="example-render-" + kind)
                        job_id = client.call("generate_recipe", args)["job_id"]
                        self.assertEqual(job_id, client.call("generate_recipe", args)["job_id"])
                        job = {"job_id": job_id}
                        for _ in range(100):
                            state = client.call("get_job_status", job)["status"]
                            if state not in ("queued", "running"):
                                break
                            time.sleep(.1)
                        self.assertEqual(state, "ready")
                        with wave.open(client.call("download_wav", job)["path"], "rb") as wav:
                            self.assertEqual(wav.getnframes(), 2 * wav.getframerate())
                            self.assertTrue(any(wav.readframes(wav.getnframes())))
                    subprocess.check_output([*cli, "--revoke-mcp-key", key_id])
                    with self.assertRaises(ToolError):
                        client.call("list_models", {})
                finally:
                    server.terminate()
