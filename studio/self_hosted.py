"""Local single-user entry point. No remote listeners or implicit model downloads."""
import argparse
import fcntl
import json
import os
from pathlib import Path
import secrets
import threading

from . import local_renderer
from .integration_keys import IntegrationKeys, SCOPES, DEFAULT_SCOPES


def main():
    from .http import make_server, run_one, Store, AceRuntime, run_ace_once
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
    keys_group = parser.add_mutually_exclusive_group()
    keys_group.add_argument("--issue-mcp-key", action="store_true")
    keys_group.add_argument("--revoke-mcp-key", metavar="ID")
    parser.add_argument("--all-scopes", action="store_true", help="Allow project and library writes, cancellation and advanced generation tools")
    args = parser.parse_args()
    os.umask(0o077)
    if (args.db is None) != (args.tokens is None):
        parser.error("--db and --tokens must be supplied together")
    if args.ace_cpu and args.ace_xl_gpu is not None:
        parser.error("Use one ACE bundle per installation")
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
    with Path(str(db)+".lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        if args.stable_audio:
            local_renderer.configure(args.stable_audio, args.device)
        ace = None
        if args.ace_cpu or args.ace_xl_gpu is not None:
            ace = AceRuntime.verified(gpu_index=args.ace_xl_gpu)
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
                         integration_keys=keys, sfx_loop_repeat=True) as server:
            print(f"Open http://127.0.0.1:{server.server_port}/", flush=True)
            print(f"Create → Local access · browser credential file {token_file}", flush=True)
            with running_worker_lanes(lanes, threading.Event()):
                try:
                    server.serve_forever()
                except KeyboardInterrupt:
                    pass
