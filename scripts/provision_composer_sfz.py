"""Build an optional local sfizz runtime. Run with python3 -m scripts.provision_composer_sfz."""

import argparse
import hashlib
from pathlib import Path
import re
import shutil
import subprocess
import tarfile
from tempfile import TemporaryDirectory
from urllib.request import urlopen

from studio.composer_sfz import BIN, PATCHES


RELEASE = "https://github.com/sfztools/sfizz/releases/download/1.2.3/sfizz-1.2.3.tar.gz"
DIGEST = "a9339eac7620d7f0f6b44bdfe860680fab73e66efad4b5f15b21198dd9436822"
BANKS = {
    "sgossner/VSCO-2-CE": "6dd651d55dde97fd4028699be9d4481f26917891",
    "sfzinstruments/karoryfer-bigcat.cello": "6fd75fbfc1dbb3109bf26220ba1adea46188a18b",
    "freepats/upright-piano-KW": "570f6c60ed2eff67accad3b85d5b452e57a3ad28",
    "freepats/electric-guitar-FSBS-clean": "192cf0d9bf2c4ba6ead8e3524ba3f78818e4fe91",
    "freepats/electric-bass-YR": "8dcb7ea9116f417273ef8c030d15e7b3aa654301",
    "freepats/world-percussion": "e54eb2912a0d6d4444ab205d52f778e27da0fc96",
    "freepats/timpani": "21e505407fc6c43bdaa801ce57ff6a3a16dbe8b0",
}


def build(work, runtime):
    archive = work / "source.tar.gz"
    with urlopen(RELEASE, timeout=90) as response, archive.open("wb") as output:
        shutil.copyfileobj(response, output)
    with archive.open("rb") as source:
        if hashlib.file_digest(source, "sha256").hexdigest() != DIGEST:
            raise ValueError("Unexpected sfizz source digest")
    with tarfile.open(archive) as tar:
        tar.extractall(work, filter="data")
    src = work / "sfizz-1.2.3"
    build_dir = work / "build"
    subprocess.run(
        [
            "cmake",
            "-S",
            src,
            "-B",
            build_dir,
            "-GNinja",
            "-DSFIZZ_JACK=OFF",
            "-DSFIZZ_RENDER=ON",
            "-DCMAKE_BUILD_TYPE=Release",
        ],
        check=True,
    )
    subprocess.run(["cmake", "--build", build_dir, "--target", "sfizz_render", "-j2"], check=True)
    (runtime / "bin").mkdir()
    shutil.copy2(build_dir / "library/bin/sfizz_render", runtime / BIN)
    for notice in ("LICENSE", "AUTHORS.md", "README.md"):
        shutil.copy2(src / notice, runtime / ("sfizz-" + notice))


def install_bank(runtime, repo, commit):
    name = repo.split("/")[1]
    bank = runtime / name
    bank.mkdir()
    patches = [
        Path(patch).relative_to(name) for _, _, patch in PATCHES.values() if patch.startswith(name + "/")
    ]

    def git(*args):
        subprocess.run(["git", *args], cwd=bank, check=True, timeout=900)

    git("init", "-q")
    git("remote", "add", "origin", f"https://github.com/{repo}.git")
    filters = ["--filter=blob:none"] if name == "VSCO-2-CE" else []
    git("fetch", "--depth=1", *filters, "origin", commit)
    if name == "VSCO-2-CE":
        git("checkout", commit, "--", "LICENSE", "README.md", "Readme.txt", *patches)
        # Only these six flat maps in the pinned SFZ branch have this layout.
        samples = set()
        for patch in patches:
            lines = (bank / patch).read_text().replace("\\", "/")
            prefix = re.search(r"^default_path=(.+)$", lines, re.M)[1]
            samples.update(prefix + f for f in re.findall(r"^sample=(.+)$", lines, re.M))
        if len(samples) != 372:
            raise ValueError("Unexpected VSCO sample list")
        # Batch the lazy fetch. Checking out paths directly opens a transfer per file.
        listing = subprocess.check_output(["git", "ls-tree", "-r", commit], cwd=bank, text=True, timeout=30)
        objects = [line.split()[2] for line in listing.splitlines() if line.partition("\t")[2] in samples]
        if len(objects) != len(samples):
            raise ValueError("Missing VSCO samples")
        git("fetch", "--no-tags", "--no-write-fetch-head", "origin", *objects)
        git("checkout", commit, "--", *sorted(samples))
    elif name == "karoryfer-bigcat.cello":
        git("checkout", commit, "--", "LICENSE", "readme.txt", "Programs", "Samples")
    else:
        notices = ("LICENSE", "README.md") if name == "upright-piano-KW" else ("LICENSE.txt", "README.txt")
        git("checkout", commit, "--", *notices, "samples", *patches)
    shutil.rmtree(bank / ".git")
    for patch in patches:
        prepare_patch(bank / patch, name == "karoryfer-bigcat.cello")


def prepare_patch(path, cello):
    # Streaming varied between otherwise identical offline bounces.
    controls = "<control>\nhint_ram_based=1"
    if cello:
        # The source maps a recorded concert C2 to MIDI 24. Move it to 36.
        controls += "\noctave_offset=1"
    text = path.read_text()
    if "<control>" in text:
        text = text.replace("<control>", controls, 1)
    else:
        text = controls + "\n" + text
    path.write_text(text)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("destination", type=Path, help="New runtime directory outside the checkout")
    args = parser.parse_args()
    dest = args.destination.absolute()
    if (
        dest.exists()
        or dest.is_symlink()
        or dest.resolve().is_relative_to(Path(__file__).resolve().parents[1])
    ):
        parser.error("Choose an unused path outside the checkout")
    with TemporaryDirectory(dir=dest.parent) as temp:
        work = Path(temp)
        runtime = work / "runtime"
        runtime.mkdir(mode=0o700)
        build(work, runtime)
        for repo, commit in BANKS.items():
            install_bank(runtime, repo, commit)
        runtime.rename(dest)
    print(f"Set SOUND_COMPOSER_SFZ={dest} in the Studio environment.")


if __name__ == "__main__":
    main()
