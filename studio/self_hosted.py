"""Local single-user entry point. No remote listeners or implicit model downloads."""
import argparse
import fcntl
import io
import json
import os
from pathlib import Path
import secrets
import subprocess
import threading
import wave

from . import local_renderer
from .ace_runtime import AceRuntime
from .domain import MODEL, render
from .integration_keys import IntegrationKeys, SCOPES, DEFAULT_SCOPES


def _load_renderers(args):
    if args.stable_audio:
        if args.check_renderers:
            print(f"Loading Stable Audio Open on {args.device} from local files.", flush=True)
        local_renderer.configure(args.stable_audio, args.device)
    if args.ace_cpu or args.ace_xl_gpu is not None:
        if args.check_renderers:
            print("Verifying the ACE-Step device and pinned bundle.", flush=True)
        return AceRuntime.verified(gpu_index=args.ace_xl_gpu)
    return None


def _check_renderers(args, parser):
    """Use startup's model checks without opening the store or claiming work."""
    if not args.stable_audio:
        wav = render(dict(model=MODEL, kind="music", mode="instrumental",
                          prompt="Minor 96 bpm", duration=1, seed=42))
        with wave.open(io.BytesIO(wav)) as clip:
            frames = clip.readframes(24000)
            if (clip.getparams()[:4] != (1, 2, 24000, 24000)
                    or len(frames) != 48000 or not any(frames)):
                parser.error("Local synthesizer returned invalid audio")
        print("Local synthesizer passed a one-second in-memory audio check.", flush=True)

    if args.ace_cpu or args.ace_xl_gpu is not None:
        for tool in ("systemctl", "systemd-run", "ffmpeg", "ffprobe", "env", "python3"):
            path = Path("/usr/bin") / tool
            if not path.is_file() or not os.access(path, os.X_OK):
                parser.error(f"ACE-Step needs an executable {path}")
        try:
            subprocess.run(["/usr/bin/systemctl", "--user", "show", "--property=Version"],
                           timeout=5, check=True, capture_output=True)
        except (OSError, subprocess.SubprocessError):
            parser.error("ACE-Step could not reach the systemd user manager")
    try:
        ace = _load_renderers(args)
    except (ImportError, OSError, RuntimeError, ValueError, KeyError, TypeError,
            AttributeError, subprocess.SubprocessError):
        parser.error("Renderer check failed. Check local model files, dependencies and device settings.")
    if args.stable_audio:
        print(f"Stable Audio Open loaded on {args.device}.")
    if ace:
        print(f"ACE-Step profile {ace.model} passed startup verification.")
    print("Renderer checks complete. No jobs submitted or recovered.")


def main():
    from .http import make_server, run_one, Store, run_ace_once
    from .worker_lanes import running_worker_lanes, worker_lanes
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data", type=Path, default=Path.home()/".local/share/model-arcade-sound")
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--stable-audio", type=Path, help="Local Stable Audio Open Diffusers directory")
    parser.add_argument("--device", choices=("cpu", "cuda"), default="cpu")
    parser.add_argument("--ace-cpu", action="store_true", help="Add the verified ACE CPU profile")
    parser.add_argument("--ace-xl-gpu", type=int, choices=(0, 1))
    parser.add_argument("--tokens", type=Path, help="Advanced owner-only browser token JSON")
    parser.add_argument("--db", type=Path, help="Advanced database path paired with --tokens")
    actions = parser.add_mutually_exclusive_group()
    actions.add_argument("--issue-mcp-key", action="store_true")
    actions.add_argument("--revoke-mcp-key", metavar="ID")
    actions.add_argument("--check-renderers", action="store_true",
                         help="Check the selected renderers and exit without opening Studio data")
    parser.add_argument("--all-scopes", action="store_true", help="Allow project and library writes, cancellation and advanced generation tools")
    args = parser.parse_args()
    os.umask(0o077)
    if (args.db is None) != (args.tokens is None):
        parser.error("--db and --tokens must be supplied together")
    if args.ace_cpu and args.ace_xl_gpu is not None:
        parser.error("Use one ACE bundle per installation")
    if args.check_renderers:
        if args.device == "cuda" and not args.stable_audio:
            parser.error("--device cuda requires --stable-audio. Use --ace-xl-gpu for ACE-Step.")
        return _check_renderers(args, parser)
    data = (args.db.parent if args.db else args.data).expanduser().absolute()
    if data.resolve().is_relative_to(Path(__file__).resolve().parents[1]):
        parser.error("Use a private data directory outside the checkout")
    data.mkdir(parents=True, exist_ok=True, mode=0o700)
    if data.is_symlink() or data.stat().st_uid != os.getuid() or data.stat().st_mode & 0o077:
        parser.error("Use an owner-only data directory with mode 0700")
    db = args.db or data / "studio.sqlite"
    token_file = args.tokens or data / "browser.token"
    owner = "local"
    keys = IntegrationKeys(str(data / "integrations.sqlite"), owner_eligible=lambda user: user == owner)
    if args.issue_mcp_key:
        key = keys.issue(owner, "Local MCP", scopes=SCOPES if args.all_scopes else DEFAULT_SCOPES, ttl_seconds=30 * 86400)
        print("Key ID", key.info.key_id)
        print("Store this 30-day secret privately", key.secret)
        return
    if args.revoke_mcp_key:
        if not keys.revoke(owner, args.revoke_mcp_key):
            parser.error("Unknown or inactive key")
        print("Key revoked")
        return
    if not args.tokens and not token_file.exists():
        with token_file.open("x") as output:
            output.write(secrets.token_urlsafe(32) + "\n")

    def tokens():
        try:
            if token_file.is_symlink() or token_file.stat().st_mode & 0o077 or token_file.stat().st_uid != os.getuid():
                return {}
            raw = token_file.read_text().strip()
            if not args.tokens:
                return {raw: (owner, frozenset(("read", "submit", "cancel")))} if len(raw) >= 32 else {}
            return {k: (v["owner"], frozenset(v["scopes"])) for k, v in json.loads(raw).items() if k}
        except (OSError, ValueError, TypeError, AttributeError, KeyError):
            return {}

    if not tokens():
        parser.error("Missing or invalid private browser credential")
    if not args.tokens:
        # Installable sample data lives outside the source checkout.
        library = data / "instruments"
        library.mkdir(mode=0o700, exist_ok=True)
        if library.is_symlink() or library.stat().st_uid != os.getuid() or library.stat().st_mode & 0o077:
            parser.error("Use a private instruments folder with mode 0700")
        os.environ["SOUND_COMPOSER_MARKET"] = str(library.resolve())
        os.environ["SOUND_COMPOSER_MANAGER"] = owner
    with Path(str(db)+".lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        ace = _load_renderers(args)
        store = Store(db)
        store.recover()
        if ace:
            ace.recover_queue(store)

        def music(stopping):
            return ace.can_claim() and run_ace_once(store, ace.render, model=ace.model, stopping=stopping)

        lanes = worker_lanes(lambda stopping: run_one(db, stopping=stopping),
                             ace_cpu=music if ace else None)
        with make_server(args.port, db, tokens, ace_cpu=args.ace_cpu,
                         ace_xl_gpu=args.ace_xl_gpu is not None,
                         integration_keys=keys, sfx_loop_repeat=True, local_admin=not args.tokens) as server:
            print(f"Open http://127.0.0.1:{server.server_port}/", flush=True)
            print(f"Create → Local access · browser credential file {token_file}", flush=True)
            with running_worker_lanes(lanes, threading.Event()):
                try:
                    server.serve_forever()
                except KeyboardInterrupt:
                    pass
