"""Deterministic marketplace tests with no connection to external hosts."""

from contextlib import contextmanager
from hashlib import sha256
import io
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import threading
from time import monotonic, sleep
import unittest
from unittest.mock import patch

from studio import composer_market as market
from studio.composer import command, ScoreError, PROGRAMS
from studio.composer_offers import OFFERS, Sample, ScaleOffer
from studio.composer_sfz import PATCHES
from studio.queue import Store


class Response(io.BytesIO):
    status = 200

    def getheader(self, name):
        return None


class ManifestTests(unittest.TestCase):
    def test_sources_registers_and_nonoverlapping_stable_ids(self):
        self.assertTrue(OFFERS)
        self.assertFalse(set(OFFERS) & (set(PROGRAMS) | set(PATCHES)))
        for key, offer in OFFERS.items():
            with self.subTest(key=key):
                self.assertRegex(key, r"^[a-z][a-z0-9_]{0,31}$")
                if isinstance(offer, ScaleOffer):
                    self.assertTrue(key.startswith("iowa_"))
                    self.assertEqual(offer.source, "https://theremin.music.uiowa.edu/MIS.html")
                    # Multisample scales have overlapping keys by design. The
                    # per-dynamic and round robin coverage tests check each one.
                    continue
                self.assertRegex(offer.repo, r"^(freepats|sgossner|sfzinstruments)/[a-zA-Z0-9_.-]+$")
                self.assertRegex(offer.commit, r"^[a-f0-9]{40}$")
                self.assertTrue(offer.name and offer.attribution and offer.tone and offer.category)
                self.assertTrue(0 <= offer.program < 128)
                self.assertTrue(1 <= len(offer.samples) <= 64)
                notes = set()
                for sample in offer.samples:
                    self.assertTrue(0 <= sample.low <= sample.high <= 127 and 0 <= sample.pitch <= 127)
                    keys = set(range(sample.low, sample.high + 1))
                    self.assertFalse(notes & keys)
                    notes.update(keys)
                    self.assertRegex(sample.sha256, r"^[a-f0-9]{64}$")
                    self.assertTrue(0 < sample.size <= 32 * market.MIB)
                    self.assertRegex(sample.path.lower(), r"\.(wav|flac)$")
                self.assertIn(market._middle(offer).pitch, notes)
                self.assertTrue(set(range(min(notes), max(notes) + 1)) <= notes)
                self.assertTrue(any(n in notes for n in range(24, 97, 4)))
                self.assertIn(b"hint_ram_based=1", market._map(offer, offer.samples))


class MarketTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name) / "market"
        self.root.mkdir(mode=0o700)
        self.store = Store(Path(tmp.name) / "score.sqlite")
        self.enterContext(
            patch.dict(os.environ, SOUND_COMPOSER_MARKET=str(self.root), SOUND_COMPOSER_MANAGER="owner")
        )
        self.enterContext(patch.object(market, "sfizz_root", return_value=Path(tmp.name)))
        self.key = "fp_ukulele"
        self.audio = b"test recording" * 100
        sample = Sample("C#4 sample.flac", len(self.audio), sha256(self.audio).hexdigest(), 61, 50, 80)
        self.offer = OFFERS[self.key]._replace(samples=(sample,))
        self.enterContext(patch.dict(OFFERS, {self.key: self.offer}))
        self.http = self.enterContext(patch.object(market, "HTTPSConnection")).return_value
        self.http.getresponse.side_effect = lambda: Response(self.audio)
        self.play = self.enterContext(patch.object(market, "_audition", return_value=b"preview"))
        self.folder = self.root / self.key

    def call(self, action, owner="owner", author="Studio", access=None, **args):
        if action.startswith("instrument_") and action not in ("instrument_policy", "instrument_search"):
            args.setdefault("instrument", self.key)
        return command(self.store, owner, author, {"action": action, **args}, instrument_access=access)

    def status(self):
        return self.call("instrument_status")["instrument"]

    def wait(self):
        end = monotonic() + 5
        while monotonic() < end:
            with closing_lock(self.root) as locked:
                if locked:
                    return self.status()
            sleep(0.01)
        self.fail("Installer did not release its transfer lock")

    def install(self):
        self.call("instrument_install")
        self.assertTrue(self.wait()["installed"])

    def test_shared_installation_does_not_modify_scores_or_midi_import(self):
        score = self.call("create", owner="peer", title="Original", template="quartet")
        self.assertFalse(self.status()["installed"])
        self.install()
        self.assertEqual(self.call("get", owner="peer", project_id=score["project_id"]), score)
        listing = self.call("list", owner="peer")
        self.assertIn(self.key, {i["id"] for i in listing["instruments"]})
        self.assertTrue((self.folder / "receipt.json").is_file())
        self.call("instrument_install")
        self.assertEqual(self.http.request.call_count, 1)
        self.assertNotIn(self.key, PROGRAMS)
        self.call("instrument_remove")
        self.call("instrument_remove")
        self.assertEqual(self.status()["state"], "available")
        self.assertFalse(self.folder.exists())

    def test_referenced_by_neighbor_history_even_after_undo(self):
        self.install()
        score = self.call("create", owner="peer", title="Private song name", template="empty")
        project = score["project_id"]
        self.call(
            "edit",
            owner="peer",
            project_id=project,
            revision=1,
            track_id="one",
            track={"instrument": self.key},
        )
        self.call("undo", owner="peer", project_id=project, revision=2)
        row = self.status()
        self.assertTrue(row["protected"])
        self.assertNotIn("Private song name", str(row))
        with self.assertRaisesRegex(ScoreError, "saved project"):
            self.call("instrument_remove")
        self.assertTrue(market.installed(self.key))

    def test_preview_never_installs_and_uses_only_pinned_escaped_path(self):
        self.assertEqual(self.call("instrument_preview", owner="peer"), b"preview")
        self.assertFalse(self.folder.exists())
        self.assertEqual(
            self.http.request.call_args.args[1], f"/{self.offer.repo}/{self.offer.commit}/C%234%20sample.flac"
        )
        self.assertEqual(self.play.call_count, 1)

    def test_queries_have_consistent_metadata(self):
        body = self.call("instrument_search", query="UKUleLE", availability="downloadable")
        self.assertEqual(body["instruments"], [self.status()])
        self.assertGreater(self.status()["storage_bytes"], self.status()["download_bytes"])
        self.assertEqual(
            self.call("instrument_search", query="ukulele", availability="installed")["instruments"], []
        )
        self.assertFalse(self.call("instrument_search", owner="peer")["policy"]["can_manage"])
        for params in [dict(instrument="../piano"), dict(url="https://example.invalid"), dict(instrument=[])]:
            with self.assertRaises(ScoreError):
                self.call("instrument_install", **params)
        self.http.request.assert_not_called()

    def test_reject_redirect_short_oversized_and_same_length_modified_blobs(self):
        for data in [self.audio[:-1], self.audio + b"!", b"x" * len(self.audio), self.audio]:
            response = Response(data)
            if data == self.audio:
                response.status = 302
            self.http.getresponse.side_effect = lambda: response
            self.call("instrument_install")
            self.assertEqual(self.wait()["state"], "failed")
            self.play.assert_not_called()
            self.assertFalse(self.folder.exists())
            self.assertFalse((self.root / ".partial").exists())

    def test_bad_map_sample_or_link_does_not_play(self):
        self.install()
        patch_file = self.folder / "instrument.sfz"
        patch_file.write_text("unexpected content")
        self.assertFalse(market.installed(self.key))
        self.install()
        sample = self.folder / "note000.flac"
        sample.write_bytes(bytes(len(self.audio)))
        self.assertFalse(market.installed(self.key))
        sample.unlink()
        sample.symlink_to(self.root / "transfer.json")
        self.assertFalse(market.installed(self.key))
        with self.assertRaises(ScoreError):
            self.call("instrument_remove")
        self.assertTrue((self.root / "transfer.json").exists())

    def test_settings_are_private_default_off_and_cannot_be_self_granted_by_mcp(self):
        approve = lambda: True
        options = dict(limit_mb=4, allow_mcp=True)
        for who, author, permission in [
            ("peer", "Studio", approve),
            ("owner", "MCP", approve),
            ("owner", "Studio", lambda: False),
        ]:
            with self.assertRaises(ScoreError):
                self.call("instrument_policy", owner=who, author=author, access=permission, **options)
            with self.assertRaises(ScoreError):
                self.call("instrument_install", owner=who, author=author, access=permission)
        self.call("instrument_policy", **options)
        with self.assertRaises(ScoreError):
            self.call("instrument_install", author="MCP")
        self.call("instrument_install", author="MCP", access=approve)
        self.assertTrue(self.wait()["installed"])
        with self.assertRaises(ScoreError):
            self.call("instrument_remove", owner="peer", author="MCP", access=approve)
        with self.assertRaises(ScoreError):
            self.call("instrument_remove", instrument="piano")
        self.assertTrue(self.call("instrument_status", author="MCP", access=approve)["policy"]["allow_mcp"])

    def test_late_revocation_blocks_publish_and_leaves_no_partial_pack(self):
        self.call("instrument_policy", limit_mb=8, allow_mcp=True)
        ready, release = threading.Event(), threading.Event()

        def stop_at_check(*_):
            ready.set()
            release.wait(4)

        self.play.side_effect = stop_at_check
        try:
            self.call("instrument_install", author="MCP", access=lambda: True)
            self.assertTrue(ready.wait(3))
            self.assertEqual(self.status()["state"], "checking")
            self.call("instrument_install")
            with self.assertRaisesRegex(ScoreError, "download"):
                self.call("instrument_install", instrument="fp_bagpipe")
            self.assertEqual(self.http.request.call_count, 1)
            self.call("instrument_policy", limit_mb=8, allow_mcp=False)
        finally:
            release.set()
        self.assertEqual(self.wait()["state"], "failed")
        self.assertFalse(self.folder.exists())
        self.assertFalse((self.root / ".partial").exists())

    def storage(self, **settings):
        return command(
            self.store,
            "owner",
            "Studio",
            {"action": "instrument_storage", **({"settings": settings} if settings else {})},
        )

    def policy(self, **overrides):
        return (
            dict(
                expected_revision=0,
                allow_mcp=True,
                limit_mb=2048,
                upload_mb=4,
                reserve_mb=0,
                folder="Orchestra",
            )
            | overrides
        )

    def test_locations_preserve_patches_and_share_budget(self):
        self.assertEqual(self.storage()["policy"]["revision"], 0)
        view = self.storage(**self.policy())
        self.assertEqual(view["policy"]["revision"], 1)
        self.install()
        base = self.root / "locations" / "Orchestra"
        self.assertTrue((base / self.key / "receipt.json").is_file())
        size = self.storage()["locations"][1]["used_bytes"]
        self.assertGreater(size, len(self.audio))
        with self.assertRaisesRegex(ScoreError, "elsewhere"):
            self.storage(**self.policy())
        self.storage(**self.policy(expected_revision=1, folder=""))
        self.install()
        self.assertEqual(self.http.request.call_count, 1)
        self.assertEqual(self.storage()["policy"]["used_bytes"], size)
        self.call("instrument_policy", limit_mb=128, allow_mcp=False, expected_revision=2)
        self.assertEqual(market.upload_limit(), 4 * market.MIB)
        with self.assertRaisesRegex(ScoreError, "elsewhere"):
            self.call("instrument_policy", limit_mb=256, allow_mcp=True, expected_revision=2)
        self.call("instrument_remove")
        self.assertFalse((base / self.key).exists())
        self.assertEqual(self.storage()["policy"]["used_bytes"], 0)

    def test_removed_mount_does_not_redirect_downloads_to_underlying_directory(self):
        self.storage(**self.policy())
        base = self.root / "locations" / "Orchestra"
        base.rename(self.root / "detached")
        base.mkdir(mode=0o700)
        with self.assertRaisesRegex(ScoreError, "mount"):
            self.storage()
        with self.assertRaisesRegex(ScoreError, "mount"):
            self.install()
        self.assertFalse(any(base.iterdir()))

    def test_storage_rejects_unsafe_locations_and_other_principals(self):
        for who, actor in [("peer", "Studio"), ("owner", "MCP")]:
            with self.assertRaises(ScoreError) as caught:
                command(
                    self.store, who, actor, {"action": "instrument_storage"}, instrument_access=lambda: True
                )
            self.assertEqual(caught.exception.status, 403)
        for field, value in [
            ("folder", ".."),
            ("folder", "/tmp"),
            ("folder", "a/b"),
            ("folder", False),
            ("upload_mb", 45),
            ("reserve_mb", -1),
            ("expected_revision", True),
        ]:
            with self.assertRaises(ScoreError):
                self.storage(**self.policy(**{field: value}))
        locations = self.root / "locations"
        locations.mkdir(mode=0o700)
        (locations / "Redirect").symlink_to(self.root)
        with self.assertRaises(ScoreError):
            self.storage(**self.policy(folder="Redirect"))
        other = locations / "Other"
        other.mkdir(mode=0o700)
        (other / "kept").touch()
        with self.assertRaisesRegex(ScoreError, "empty"):
            self.storage(**self.policy(folder="Other"))
        self.assertTrue((other / "kept").exists())
        with market._exclusive(self.root, "transfer"), self.assertRaises(ScoreError):
            self.storage(**self.policy())
        self.assertEqual(self.storage()["policy"]["revision"], 0)

    def test_reserve_and_import_limit_apply_to_both_clients(self):
        from base64 import b64encode

        self.storage(**self.policy(upload_mb=1, reserve_mb=16384))
        for actor in ("Studio", "MCP"):
            status = command(self.store, "owner", actor, {"action": "status"})
            self.assertNotIn(str(self.root), str(status))
            self.assertNotIn("Orchestra", str(status))
            self.assertEqual(status["limits"]["upload_bytes"], market.MIB)
            self.assertEqual(status["storage"]["reserve_bytes"], 16384 * market.MIB)
            self.assertEqual(status["storage"]["can_manage"], actor == "Studio")
            payload = dict(
                action="import_audio",
                title="Take",
                kind="recording",
                upload_id="1" * 32,
                offset_bytes=0,
                audio_base64=b64encode(b"x" * 600000).decode(),
                final=False,
            )
            command(self.store, "owner", actor, payload)
            with self.assertRaises(ScoreError) as caught:
                command(self.store, "owner", actor, dict(payload, offset_bytes=600000))
            self.assertEqual(caught.exception.status, 413)
            with self.store._write() as db:
                db.execute("DELETE FROM composer_uploads")

    def test_storage_limit_and_invalid_settings(self):
        for value in [0, False, 1.5, market.MAX_LIMIT_MB + 1]:
            with self.assertRaises(ScoreError):
                self.call("instrument_policy", limit_mb=value, allow_mcp=True)
        self.call("instrument_policy", limit_mb=1, allow_mcp=False)
        with self.assertRaisesRegex(ScoreError, "limit"):
            self.call("instrument_install", instrument="fp_bagpipe")
        self.http.request.assert_not_called()

    def test_large_and_legacy_budgets_honor_disk_headroom(self):
        self.assertEqual(self.call("instrument_search")["policy"]["limit_mb"], 16384)
        for limit in (1024, 4096, 4097, 16384, 1024**2):
            self.call("instrument_policy", limit_mb=limit, allow_mcp=False)
            self.assertEqual(self.call("instrument_search")["policy"]["limit_mb"], limit)
        with patch.object(market.shutil, "disk_usage") as usage:
            disk = usage.return_value
            disk.total = 800 * 1024 * market.MIB
            disk.free = 12 * 1024 * market.MIB + 123
            p = self.call("instrument_search")["policy"]
            self.assertEqual(p["available_bytes"], 123)
            self.assertEqual(p["reserve_bytes"], 12 * 1024 * market.MIB)
            with self.assertRaisesRegex(ScoreError, "Insufficient disk space"):
                self.call("instrument_install")
            self.http.request.assert_not_called()
            disk.total = 1024 * market.MIB
            disk.free = 100 * market.MIB
            self.assertEqual(self.call("instrument_search")["policy"]["available_bytes"], 0)

    def test_failed_playback_check_is_recoverable_after_restart(self):
        self.play.side_effect = RuntimeError("private path")
        self.call("instrument_install")
        row = self.wait()
        self.assertEqual(row["state"], "failed")
        self.assertNotIn("private path", row["error"])
        self.play.side_effect = None
        market._progress(self.root, self.key, "checking")
        (self.root / ".partial").mkdir()
        self.assertEqual(self.status()["state"], "failed")
        self.install()
        self.assertFalse((self.root / ".partial").exists())

    def test_manager_file_private_permissions_and_disabled_root(self):
        os.environ.pop("SOUND_COMPOSER_MANAGER")
        path = self.root / "manager"
        path.write_text("owner\n")
        path.chmod(0o644)
        with self.assertRaises(ScoreError):
            self.call("instrument_install")
        path.chmod(0o600)
        self.install()
        self.root.chmod(0o755)
        self.assertFalse(self.call("instrument_status")["policy"]["enabled"])
        with self.assertRaises(ScoreError):
            self.call("instrument_remove")


@contextmanager
def closing_lock(root):
    lock = market._lock(root)
    if not lock:
        yield False
        return
    with lock:
        yield True
