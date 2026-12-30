#!/usr/bin/env python3
"""Stage supplied ACE-Step components into a fresh, private host bundle."""
import argparse
from dataclasses import dataclass
import hashlib
import json
import os
from pathlib import Path
import shutil
import stat
import sys
import tempfile

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))
from studio.ace_runtime import BUNDLES, GPU_BUILD, GPU_PINS, GPU_WEIGHTS, ROOT, PINS, SHARED_WEIGHTS
from studio.ace_duration import ACE_XL_MODEL


@dataclass(frozen=True)
class Pin:
    source: str
    destination: Path
    digest: str
    executable: bool = False


def plan(profile):
    # Derive from the exact pins checked by the runtime. No second manifest
    # to update when a reviewed worker or publisher revision changes.
    if profile == "ace-cpu":
        return tuple(Pin(Path(item).name, (ROOT / item).relative_to(BUNDLES),
                         digest, Path(item).name == "ace-synth")
                     for item, digest in PINS.items())
    if profile != "ace-xl":
        raise ValueError("Unsupported setup profile")
    weight, digest = GPU_WEIGHTS[ACE_XL_MODEL]
    return (
        *(Pin(item, (GPU_BUILD / item).relative_to(BUNDLES), value,
              item == "ace-synth") for item, value in GPU_PINS.items()),
        *(Pin(Path(item).name, (ROOT / item).relative_to(BUNDLES),
              PINS[item]) for item in SHARED_WEIGHTS),
        Pin(weight.name, weight.relative_to(BUNDLES), digest),
    )


def copy_pin(source_file, target, pin):
    target.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    fd = os.open(source_file, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, "rb") as src:
        before = os.fstat(src.fileno())
        if not stat.S_ISREG(before.st_mode) or before.st_size <= 0:
            raise ValueError(f"Expected a regular supplied file: {pin.source}")
        digest = hashlib.sha256()
        with target.open("xb") as dst:
            for chunk in iter(lambda: src.read(1024 * 1024), b""):
                digest.update(chunk)
                dst.write(chunk)
            dst.flush()
            os.fsync(dst.fileno())
        after = os.fstat(src.fileno())
        if (before.st_size, before.st_mtime_ns) != (after.st_size, after.st_mtime_ns):
            raise ValueError(f"Source changed while copying: {pin.source}")
    if digest.hexdigest() != pin.digest:
        raise ValueError(f"SHA256 mismatch: {pin.source}")
    target.chmod(0o500 if pin.executable else 0o400)
    if target.name.endswith(".so.1.0.0"):
        stem = target.name.removesuffix(".1.0.0")
        for alias in (stem, stem + ".1"):
            (target.parent / alias).symlink_to(target.name)


def checked_private_parent(parent, checkout):
    raw = Path(parent).absolute()
    info = raw.lstat()
    path = raw.resolve(strict=True)
    if (not stat.S_ISDIR(info.st_mode) or info.st_uid != os.getuid()
            or info.st_mode & 0o077 or path.is_relative_to(checkout)):
        raise ValueError("Use an existing, owned 0700 bundle parent outside the checkout")
    return path


def install(source, parent, checkout, profile, *, input_layout="flat"):
    checkout = checkout.resolve(strict=True)
    if os.getuid() == 0:
        raise ValueError("Run as the unprivileged Studio service user")
    link = checkout / ".venv"
    if os.path.lexists(link):
        raise ValueError("Checkout already has .venv; refusing to replace existing models or state")
    source = Path(source).resolve(strict=True)
    if not source.is_dir():
        raise ValueError("Provide a directory of the pinned inputs")
    parent = checked_private_parent(parent, checkout)
    pins = plan(profile)
    if input_layout not in ("flat", "pinned"):
        raise ValueError("Unsupported supplied file layout")
    inputs = tuple((pin, source / (pin.source if input_layout == "flat" else pin.destination))
                   for pin in pins)
    if any(not path.is_file() or path.is_symlink() for _, path in inputs):
        raise ValueError("Required supplied inputs are missing or symlinked; see --manifest")
    required = sum(path.stat().st_size for _, path in inputs)
    if required > shutil.disk_usage(parent).free:
        raise ValueError(f"Insufficient space to stage {required} bytes")
    staged = Path(tempfile.mkdtemp(prefix=f"studio-{profile}-", dir=parent))
    try:
        for pin, path in inputs:
            copy_pin(path, staged / pin.destination, pin)
        # Publication is atomic and refuses an existing path, even if another
        # invocation created it after the initial check. No partial bundle can
        # be selected by the app.
        link.symlink_to(staged, target_is_directory=True)
    except BaseException:
        # A signal immediately after publication must not remove the now
        # active bundle. Another installer can only publish a different path.
        try:
            published = link.is_symlink() and link.readlink() == staged
        except FileNotFoundError:
            published = False
        if not published:
            shutil.rmtree(staged)
        raise
    return staged


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--profile", choices=("ace-xl", "ace-cpu"), default="ace-xl")
    parser.add_argument("--manifest", action="store_true", help="Print required file names and SHA256 pins only")
    parser.add_argument("--input-dir", type=Path, help="Local user-provided files named as in --manifest")
    parser.add_argument("--input-layout", choices=("flat", "pinned"), default="flat",
                        help="Use pinned to import only required assets from an existing trusted bundle")
    parser.add_argument("--bundle-parent", type=Path, help="Existing 0700 directory outside this checkout")
    args = parser.parse_args()
    if args.manifest:
        if args.input_dir or args.bundle_parent or args.input_layout != "flat":
            parser.error("--manifest does not accept installation locations")
        print(json.dumps({entry.source: entry.digest for entry in plan(args.profile)}, indent=2))
        return 0
    if not args.input_dir or not args.bundle_parent:
        parser.error("Provide --input-dir and --bundle-parent, or use --manifest")
    try:
        path = install(args.input_dir, args.bundle_parent, REPO, args.profile, input_layout=args.input_layout)
    except KeyboardInterrupt:
        print("ACE setup interrupted; check whether publication completed before retrying.", file=sys.stderr)
        return 130
    except (OSError, ValueError) as error:
        print(f"ACE setup refused: {error}", file=sys.stderr)
        return 2
    print(f"Verified {args.profile} inputs staged in {path}; no engine started.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
