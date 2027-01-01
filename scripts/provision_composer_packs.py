"""Install or manage optional Composer instruments outside Sound. Operator CLI only."""

import argparse
import fcntl
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
from contextlib import contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.request import urlopen

from studio.composer_catalog import (
    PACK_PATCHES,
    SALAMANDER_CREDIT,
    SURGE_BINARY_SHA256,
    SURGE_PLUGIN,
)

from .provision_composer_sfz import prepare_patch

ORCHESTRA = "6dd651d55dde97fd4028699be9d4481f26917891"
PIANO = "3382bf9496bba2486f5ab0de55a264d1dfc38404"
SURGE_DEB = "https://github.com/surge-synthesizer/surge/releases/download/v1.4.2/surge-xt-linux-x64-1.4.2.deb"
SURGE_HASH = "88443cfc665f05f76c8be08a3f1c529c092819a4f2478dd7a27bbc65fc2c2ea1"
LICENSE_URL = "https://raw.githubusercontent.com/surge-synthesizer/surge/v1.4.2/LICENSE"
LICENSE_HASH = "d4c0fe570b3750d909691ce5f494c9cd11ee047bbbedda9a5d75cc548e4df06b"
WHEELS = """
dawdreamer==0.9.0 --hash=sha256:9daf556b0f49b65d14f0504cc3a118c85f0c034eeb51b02e5a267bf42779c6f7
numpy==1.26.4 --hash=sha256:675d61ffbfa78604709862923189bad94014bef562cc35cf61d3a07bba02a7ed
"""
PACKS = ("vsco", "salamander", "surge")
RECEIPT = "composer-pack.json"


def run(*args, cwd=None):
    return subprocess.run(args, cwd=cwd, check=True, timeout=1200, stdout=subprocess.PIPE).stdout.decode()


def sha(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def download(url, path, expected):
    with urlopen(url, timeout=120) as response, path.open("xb") as output:
        shutil.copyfileobj(response, output)
    if sha(path) != expected:
        raise ValueError("Unexpected upstream package")


def git_bank(folder, repo, revision):
    run("git", "init", "-q", folder)
    run("git", "remote", "add", "origin", f"https://github.com/{repo}.git", cwd=folder)
    run("git", "fetch", "--depth=1", "--filter=blob:none", "origin", revision, cwd=folder)


def checkout(folder, revision):
    """Check out files at the pinned commit in batches, avoiding one request per blob."""
    objects = {
        line.partition("\t")[2]: line.split()[2]
        for line in run(
            "git", "-c", "core.quotePath=false", "ls-tree", "-r", revision, cwd=folder
        ).splitlines()
    }

    def select(paths):
        files = sorted(paths)
        run(
            "git",
            "fetch",
            "--no-tags",
            "--no-write-fetch-head",
            "origin",
            *[objects[f] for f in files],
            cwd=folder,
        )
        run("git", "checkout", revision, "--", *files, cwd=folder)

    return objects, select


def install_vsco(dest):
    git_bank(dest, "sgossner/VSCO-2-CE", ORCHESTRA)
    _, select = checkout(dest, ORCHESTRA)
    names = [path.removeprefix("vsco/") for _, _, path in PACK_PATCHES.values() if path.startswith("vsco/")]
    select(["LICENSE", "README.md", "Readme.txt", *names])
    samples = set()
    for name in names:
        patch = dest / name
        text = patch.read_text().replace("\\", "/")
        (prefix,) = re.findall("^default_path=(.+)$", text, re.M)
        samples.update(prefix + s for s in re.findall("^sample=(.+)$", text, re.M))
        prepare_patch(patch, False)
    if len(samples) != 1540:
        raise ValueError("Unexpected map in VSCO sample set")
    select(samples)
    shutil.rmtree(dest / ".git")
    return ORCHESTRA


def install_salamander(dest):
    git_bank(dest, "sfzinstruments/SalamanderGrandPiano", PIANO)
    objects, select = checkout(dest, PIANO)
    names = [p for p in objects if p.startswith(("Data/", "Samples/"))]
    if len([p for p in names if p.startswith("Samples/")]) != 641:
        raise ValueError("Unexpected Salamander sample count")
    patch = "Salamander Grand Piano V3.sfz"
    select(["LICENSE", "README.md", patch, *names])
    shutil.rmtree(dest / ".git")
    prepare_patch(dest / patch, False)
    (dest / "Composer-Credit.txt").write_text(
        SALAMANDER_CREDIT + "\n"
        "Derived from https://github.com/sfzinstruments/SalamanderGrandPiano/tree/" + PIANO + "\n"
        "The recordings are unmodified. The SFZ map enables RAM preload. Composer selects played regions at render time.\n"
    )
    return PIANO


def install_surge(dest):
    if sys.version_info[:2] != (3, 12) or os.uname().machine != "x86_64":
        raise ValueError("This Surge XT host targets Linux x86-64 with Python 3.12")
    dest.mkdir()
    archive = dest.parent / "surge.deb"
    download(SURGE_DEB, archive, SURGE_HASH)
    download(LICENSE_URL, dest / "LICENSE.Surge", LICENSE_HASH)
    # Unpack only the pinned instrument, never install the system package or its sound library.
    with subprocess.Popen(["dpkg-deb", "--fsys-tarfile", archive], stdout=subprocess.PIPE) as dpkg:
        subprocess.run(
            ["tar", "-xf", "-", "--strip-components=4", "-C", dest, "./usr/lib/vst3/Surge XT.vst3"],
            stdin=dpkg.stdout,
            timeout=120,
            check=True,
        )
        if dpkg.wait(timeout=30):
            raise ValueError("Surge extraction failed")
    plugin = dest / Path(SURGE_PLUGIN).relative_to("surge")
    if sha(plugin) != SURGE_BINARY_SHA256:
        raise ValueError("Unexpected Surge instrument")
    env = dest / "env"
    run(sys.executable, "-m", "venv", "--without-pip", env)
    (dest / "requirements.txt").write_text(WHEELS)
    run(
        sys.executable,
        "-m",
        "pip",
        "--python",
        env / "bin/python",
        "--disable-pip-version-check",
        "install",
        "--only-binary=:all:",
        "--require-hashes",
        "--no-deps",
        "--no-compile",
        "-r",
        dest / "requirements.txt",
    )
    run(env / "bin/python", "-IB", "-c", "import dawdreamer,numpy")
    return SURGE_BINARY_SHA256


def manifest(pack, folder, revision):
    files = {}
    for p in folder.rglob("*"):
        if p == folder / RECEIPT or p.is_dir() and not p.is_symlink():
            continue
        files[str(p.relative_to(folder))] = ("link:" + os.readlink(p)) if p.is_symlink() else sha(p)
    return dict(name=pack, revision=revision, files=files)


def verify(pack, folder):
    if folder.is_symlink() or not (folder / RECEIPT).is_file():
        raise ValueError("Expected a managed pack with receipt")
    receipt = json.loads((folder / RECEIPT).read_text())
    if receipt != manifest(pack, folder, receipt["revision"]):
        raise ValueError("Files changed since installation")
    return len(receipt["files"])


def manage(root, action, pack):
    if pack not in PACKS:
        raise ValueError("Unknown instrument pack")
    active = root / pack
    held = root / ("." + pack + "-disabled")
    if action == "list":
        state = "active" if active.exists() else "disabled" if held.exists() else "absent"
        return f"{pack} {state}"
    if action == "install":
        if any(p.exists() or p.is_symlink() for p in (active, held)):
            raise ValueError("Already installed. Use verify or enable.")
        with TemporaryDirectory(dir=root) as scratch:
            path = Path(scratch) / pack
            revision = {"vsco": install_vsco, "salamander": install_salamander, "surge": install_surge}[pack](
                path
            )
            receipt = manifest(pack, path, revision)
            (path / RECEIPT).write_text(json.dumps(receipt, sort_keys=True, indent=2) + "\n")
            path.rename(active)
        return f"Installed {pack}"
    if action == "verify":
        count = verify(pack, active if active.exists() else held)
        return f"Verified {pack} ({count} entries)"
    if action in ("disable", "enable"):
        src, dest = (active, held) if action == "disable" else (held, active)
        verify(pack, src)
        if dest.exists() or dest.is_symlink():
            raise ValueError("Move destination exists")
        src.rename(dest)
        return f"{pack} {action}d"
    if action == "remove":
        verify(pack, held)
        shutil.rmtree(held)
        return f"Removed disabled {pack}"
    raise ValueError("Unknown pack operation")


@contextmanager
def locked_root(path):
    root = path.resolve()
    if root.is_relative_to(Path(__file__).resolve().parents[1]):
        raise ValueError("Choose private storage outside the source checkout")
    root.mkdir(mode=0o700, parents=True, exist_ok=True)
    if root.stat().st_uid != os.getuid() or root.stat().st_mode & 0o022:
        raise ValueError("Choose a pack directory controlled only by this operator")
    with (root / ".composer-pack.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        yield root


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    parser.add_argument("action", choices=("install", "disable", "enable", "verify", "remove", "list"))
    parser.add_argument("pack", nargs="*", choices=PACKS)
    args = parser.parse_args()
    if not args.pack and args.action != "list":
        parser.error("Specify one or more instrument packs")
    os.umask(0o077)
    with locked_root(args.directory) as root:
        for pack in args.pack or PACKS:
            print(manage(root, args.action, pack), flush=True)


if __name__ == "__main__":
    main()
