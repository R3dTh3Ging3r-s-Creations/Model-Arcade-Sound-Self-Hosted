"""Live loopback contract for the local owner's settings and scoped MCP keys."""

from contextlib import closing
from http.client import HTTPConnection
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from urllib.parse import urlsplit

from experiments.studio_mcp.adapter import Studio


class LocalSettingsTest(unittest.TestCase):
    def setUp(self):
        data = tempfile.TemporaryDirectory()
        self.addCleanup(data.cleanup)
        self.folder = Path(data.name)
        server = subprocess.Popen(
            [sys.executable, "launch.py", "--data", data.name, "--port", "0"],
            text=True,
            stdout=subprocess.PIPE,
        )
        self.addCleanup(server.stdout.close)
        self.addCleanup(server.wait, timeout=10)
        self.addCleanup(server.terminate)
        self.url = server.stdout.readline().strip().removeprefix("Open ").rstrip("/")
        self.port = urlsplit(self.url).port
        self.token = (self.folder / "browser.token").read_text().strip()

    def request(self, path, data=None, *, status=200, token=None, **headers):
        auth = "Bearer " + (self.token if token is None else token)
        with closing(HTTPConnection("127.0.0.1", self.port, timeout=8)) as conn:
            conn.request(
                "POST" if data is not None else "GET",
                path,
                None if data is None else json.dumps(data),
                {"Authorization": auth, "Content-Type": "application/json", **headers},
            )
            response = conn.getresponse()
            result = response.read()
            self.assertEqual(response.status, status)
            return json.loads(result) if path.startswith("/api") else result.decode()

    def test_local_owner_and_mcp_are_distinct(self):
        admin = "/api/v1/admin/keys"
        self.assertIn('id="local-settings">', self.request("/"))
        for page in ("/integrations", "/admin/accounts"):
            self.assertNotIn(self.token, self.request(page))
        self.request(admin, token="wrong", status=403)
        self.request(admin, Origin="https://different.example", status=403)
        self.request(admin, Host="different.example", status=403)
        self.request(admin, status=403, **{"Sec-Fetch-Site": "cross-site"})
        self.assertEqual(self.request(admin, Origin=self.url)["keys"], [])
        scopes = ["composer:write", "artifact:download", "instruments:write"]
        issue = dict(name="Local library", scopes=scopes, expires_days=1)
        secret = self.request(admin, issue, status=201)["secret"]
        self.request(admin, token=secret, status=403)
        self.request("/api/composer", {"action": "instrument_storage"}, token=secret, status=401)
        client = Studio(self.url, secret, str(self.folder))
        status = client.call("composer_status", {})
        self.assertNotIn(str(self.folder), json.dumps(status))
        self.assertFalse(status["storage"]["can_manage"])
        self.request("/api/v1/composer", {"action": "instrument_storage"}, token=secret, status=403)
        storage = {"action": "instrument_storage"}
        policy = self.request("/api/composer", storage)["policy"]
        settings = dict(
            expected_revision=policy["revision"], folder="Soloists", limit_mb=40960,
            allow_mcp=True, reserve_mb=500, upload_mb=16,
        )
        saved = self.request("/api/composer", dict(storage, settings=settings))
        self.assertEqual(saved["policy"]["folder"], "Soloists")
        self.request("/api/composer", dict(storage, settings=settings), status=409)
        status = client.call("composer_status", {})
        self.assertTrue(status["storage"]["can_manage"])
        self.assertEqual(status["limits"]["upload_bytes"], 16 * 1024**2)
        key_id = self.request(admin)["keys"][0]["id"]
        self.request(f"{admin}/{key_id}/revoke", {})
        self.request("/api/v1/composer", {"action": "status"}, token=secret, status=401)
