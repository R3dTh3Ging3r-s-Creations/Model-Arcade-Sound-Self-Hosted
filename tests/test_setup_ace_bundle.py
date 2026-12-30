import hashlib
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from scripts import setup_ace_bundle as setup


class SetupAceBundleTest(unittest.TestCase):
    def setUp(self):
        outer = tempfile.TemporaryDirectory()
        self.addCleanup(outer.cleanup)
        self.root = Path(outer.name)
        self.checkout, self.source, self.parent = (
            self.root / item for item in ("checkout", "input", "bundles")
        )
        for path in (self.checkout, self.source, self.parent):
            path.mkdir(mode=0o700)
        self.data = b"pinned file bytes"
        self.pin = setup.Pin("libtest.so.1.0.0", Path("test/libtest.so.1.0.0"),
                             hashlib.sha256(self.data).hexdigest())
        self.plan = patch.object(setup, "plan", return_value=(self.pin,))
        self.plan.start()
        self.addCleanup(self.plan.stop)
        (self.source / self.pin.source).write_bytes(self.data)

    def test_setup_publishes_only_complete_private_bundle_and_relative_aliases(self):
        result = setup.install(self.source, self.parent, self.checkout, "ace-xl")
        self.assertEqual((self.checkout / ".venv").resolve(), result)
        self.assertEqual(result.stat().st_mode & 0o777, 0o700)
        exact = result / self.pin.destination
        self.assertEqual(exact.read_bytes(), self.data)
        self.assertEqual(exact.stat().st_mode & 0o777, 0o400)
        for alias in ("libtest.so", "libtest.so.1"):
            self.assertEqual((exact.parent / alias).readlink(), Path(exact.name))
        with self.assertRaisesRegex(ValueError, "already has .venv"):
            setup.install(self.source, self.parent, self.checkout, "ace-xl")
        self.assertEqual(list(self.parent.iterdir()), [result])

    def test_bad_hash_leaves_original_checkout_and_bundle_parent_untouched(self):
        (self.source / self.pin.source).write_bytes(b"mismatch")
        with self.assertRaisesRegex(ValueError, "SHA256 mismatch"):
            setup.install(self.source, self.parent, self.checkout, "ace-xl")
        self.assertEqual(list(self.parent.iterdir()), [])
        self.assertEqual(list(self.checkout.iterdir()), [])

    def test_mapped_source_symlink_and_non_private_parent_are_rejected(self):
        src = self.source / self.pin.source
        src.unlink()
        actual = self.root / "other-input"
        actual.write_bytes(self.data)
        src.symlink_to(actual)
        with self.assertRaisesRegex(ValueError, "symlinked"):
            setup.install(self.source, self.parent, self.checkout, "ace-xl")
        src.unlink()
        src.write_bytes(self.data)
        self.parent.chmod(0o755)
        with self.assertRaisesRegex(ValueError, "0700"):
            setup.install(self.source, self.parent, self.checkout, "ace-xl")

    def test_losing_publication_race_only_removes_its_own_stage(self):
        link = self.checkout / ".venv"
        winner = self.root / "competing-installation"
        winner.mkdir(mode=0o700)
        sentinel = winner / "asset"
        sentinel.write_bytes(b"other install")
        original = Path.symlink_to
        losing_stage = None

        def competing_publish(path, target, target_is_directory=False):
            nonlocal losing_stage
            if path == link:
                losing_stage = target
                self.assertEqual((target / self.pin.destination).read_bytes(), self.data)
                original(path, winner, target_is_directory=True)
            return original(path, target, target_is_directory=target_is_directory)

        with patch.object(Path, "symlink_to", competing_publish):
            with self.assertRaises(FileExistsError):
                setup.install(self.source, self.parent, self.checkout, "ace-xl")

        self.assertEqual(link.readlink(), winner)
        self.assertEqual(sentinel.read_bytes(), b"other install")
        self.assertIsNotNone(losing_stage)
        self.assertFalse(losing_stage.exists())
        self.assertEqual(list(self.parent.iterdir()), [])

    def test_interrupt_after_publication_preserves_complete_active_bundle(self):
        link = self.checkout / ".venv"
        original = Path.symlink_to

        def interrupted_publish(path, target, target_is_directory=False):
            original(path, target, target_is_directory=target_is_directory)
            if path == link:
                raise KeyboardInterrupt

        with patch.object(Path, "symlink_to", interrupted_publish):
            with self.assertRaises(KeyboardInterrupt):
                setup.install(self.source, self.parent, self.checkout, "ace-xl")

        published = link.resolve(strict=True)
        self.assertEqual(list(self.parent.iterdir()), [published])
        artifact = published / self.pin.destination
        self.assertEqual(artifact.read_bytes(), self.data)
        self.assertEqual(artifact.stat().st_mode & 0o777, 0o400)
        self.assertEqual((artifact.parent / "libtest.so.1").resolve(strict=True), artifact)

    def test_existing_dangling_bundle_link_is_not_replaced(self):
        link = self.checkout / ".venv"
        link.symlink_to(self.root / "not-present")
        with self.assertRaisesRegex(ValueError, "already has .venv"):
            setup.install(self.source, self.parent, self.checkout, "ace-xl")
        self.assertEqual(link.readlink(), self.root / "not-present")


class ProfilePlanTest(unittest.TestCase):
    def test_exact_runtime_plans_use_relative_layout_and_unique_input_names(self):
        for profile in ("ace-xl", "ace-cpu"):
            pins = setup.plan(profile)
            self.assertEqual(len({entry.source for entry in pins}), len(pins))
            self.assertEqual(sum(pin.executable for pin in pins), 1)
            self.assertTrue(all(not pin.destination.is_absolute() and ".." not in pin.destination.parts
                                for pin in pins))
        self.assertEqual(set(setup.GPU_PINS), {p.source for p in setup.plan("ace-xl")
                                               if p.executable or p.source.endswith(".so.1.0.0")})


if __name__ == "__main__":
    unittest.main()
