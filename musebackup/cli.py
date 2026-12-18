"""Command-line interface for MuseBackup server and local operations."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from .config import load_config
from .server import run_server
from .snapshot_engine import restore_bundle_to_home, scan_muse_home, verify_home_against_bundle
from .vault import MuseVault


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="musebackup", description="MuseBackup — Server-side Muse backup & migration engine")
    sub = p.add_subparsers(dest="cmd", required=True)

    s_serve = sub.add_parser("serve", help="Run MuseBackup HTTP + MCP server")
    s_serve.add_argument("--host", default=None)
    s_serve.add_argument("--port", type=int, default=None)
    s_serve.add_argument("--vault", default=None)
    s_serve.add_argument("--public-url", default=None)

    s_status = sub.add_parser("status", help="Show vault status")
    s_status.add_argument("--vault", default=None)

    s_exp = sub.add_parser("export-local", help="Scan a local Muse home directory and save a snapshot")
    s_exp.add_argument("--home", required=True, help="Path to Muse home directory")
    s_exp.add_argument("--label", default="muse-local")
    s_exp.add_argument("--redact", action="store_true")
    s_exp.add_argument("--vault", default=None)

    s_imp = sub.add_parser("import-local", help="Restore a snapshot into a target Muse home directory")
    s_imp.add_argument("--home", required=True, help="Target new Muse home directory")
    s_imp.add_argument("--snapshot", default="latest")
    s_imp.add_argument("--mode", choices=["merge", "overwrite"], default="merge")
    s_imp.add_argument("--dry-run", action="store_true")
    s_imp.add_argument("--vault", default=None)

    s_ver = sub.add_parser("verify-local", help="Verify a restored Muse home directory against a snapshot")
    s_ver.add_argument("--home", required=True)
    s_ver.add_argument("--snapshot", default="latest")
    s_ver.add_argument("--vault", default=None)

    return p


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    cfg = load_config(
        host=getattr(args, "host", None),
        port=getattr(args, "port", None),
        vault=getattr(args, "vault", None),
        public_url=getattr(args, "public_url", None),
    )

    if args.cmd == "serve":
        run_server(cfg)
        return 0

    vault = MuseVault(cfg)

    if args.cmd == "status":
        print(json.dumps(vault.get_status(), ensure_ascii=False, indent=2))
        return 0

    if args.cmd == "export-local":
        bundle = scan_muse_home(Path(args.home))
        manifest = vault.save_snapshot(bundle, source_label=args.label, redact_secrets=args.redact)
        print(json.dumps(manifest, ensure_ascii=False, indent=2))
        return 0

    if args.cmd == "import-local":
        bundle = vault.get_bundle(args.snapshot)
        if not bundle:
            print(json.dumps({"ok": False, "error": f"Snapshot not found: {args.snapshot}"}))
            return 1
        report = restore_bundle_to_home(bundle, Path(args.home), mode=args.mode, dry_run=args.dry_run)
        print(json.dumps(report, ensure_ascii=False, indent=2))
        return 0 if report["ok"] else 1

    if args.cmd == "verify-local":
        bundle = vault.get_bundle(args.snapshot)
        if not bundle:
            print(json.dumps({"ok": False, "error": f"Snapshot not found: {args.snapshot}"}))
            return 1
        report = verify_home_against_bundle(bundle, Path(args.home))
        print(json.dumps(report, ensure_ascii=False, indent=2))
        return 0 if report["ok"] else 1

    return 1
