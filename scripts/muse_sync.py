#!/usr/bin/env python3
"""
MuseBackup Portable Agent Sync Client (Zero External Dependencies, Python 3.10+).

Run directly inside any Muse cloud sandbox to:
  1) Export core files (SOUL/IDENTITY/USER/MEMORY/AGENTS/TOOLS/HEARTBEAT), skills, memories, and todos/progress
  2) Import a snapshot into a brand-new Muse account (with automatic pre-restore backup & SHA-256 verification)
  3) Verify restored files byte-for-byte against the server snapshot
  4) Push an active todo's context and progress to the server
"""

from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import sys
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

CORE_FILE_NAMES = [
    "SOUL.md",
    "IDENTITY.md",
    "USER.md",
    "MEMORY.md",
    "AGENTS.md",
    "TOOLS.md",
    "HEARTBEAT.md",
]
MAX_TEXT_FILE_BYTES = 512 * 1024
TEXT_EXTENSIONS = {".md", ".txt", ".json", ".yaml", ".yml", ".py", ".sh", ".js", ".ts", ".toml", ".ini", ".cfg"}
USER_AGENT = "MuseBackup-SyncClient/1.0"


def _sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _safe_read(path: Path) -> str | None:
    try:
        if not path.is_file() or path.stat().st_size > MAX_TEXT_FILE_BYTES:
            return None
        return path.read_text(encoding="utf-8")
    except (UnicodeDecodeError, OSError):
        return None


def _is_safe_rel(rel: str) -> bool:
    p = Path(rel)
    return not p.is_absolute() and ".." not in p.parts


def _http_json(method: str, url: str, token: str, payload: dict[str, Any] | None = None) -> dict[str, Any]:
    data = json.dumps(payload, ensure_ascii=False).encode("utf-8") if payload is not None else None
    req = urllib.request.Request(
        url,
        data=data,
        method=method,
        headers={
            "Authorization": f"Bearer {token}",
            "Content-Type": "application/json",
            "Accept": "application/json",
            "User-Agent": USER_AGENT,
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        body = exc.read().decode("utf-8", "replace")
        raise RuntimeError(f"HTTP {exc.code} from {url}: {body}") from exc


def scan_home(home_dir: Path) -> dict[str, Any]:
    home = home_dir.expanduser().resolve()
    core_files: list[dict[str, Any]] = []
    skills: list[dict[str, Any]] = []
    memories: list[dict[str, Any]] = []
    todos: list[dict[str, Any]] = []
    todo_files: list[dict[str, Any]] = []

    for fname in CORE_FILE_NAMES:
        txt = _safe_read(home / fname)
        if txt is not None:
            core_files.append({"name": fname, "content": txt, "sha256": _sha256_text(txt)})

    skills_root = home / "skills"
    if skills_root.is_dir():
        for child in sorted(skills_root.iterdir()):
            if not child.is_dir() or child.name.startswith("."):
                continue
            skill_md_path = child / "SKILL.md"
            skill_md = _safe_read(skill_md_path)
            if skill_md is None:
                continue
            extra_files: list[dict[str, Any]] = []
            for sub in sorted(child.rglob("*")):
                if not sub.is_file() or sub == skill_md_path or sub.suffix.lower() not in TEXT_EXTENSIONS:
                    continue
                txt = _safe_read(sub)
                if txt is not None:
                    extra_files.append(
                        {"path": sub.relative_to(child).as_posix(), "content": txt, "sha256": _sha256_text(txt)}
                    )
            skills.append({"slug": child.name, "name": child.name, "skill_md": skill_md, "files": extra_files})

    for mname in ("memory", "dreams", "bank"):
        mdir = home / mname
        if not mdir.is_dir():
            continue
        for sub in sorted(mdir.rglob("*")):
            if not sub.is_file() or sub.suffix.lower() not in TEXT_EXTENSIONS:
                continue
            txt = _safe_read(sub)
            if txt is not None:
                memories.append({"path": f"{mname}/{sub.relative_to(mdir).as_posix()}", "content": txt, "sha256": _sha256_text(txt)})

    for tname in ("TODO.md", "TASKS.md", "TODOS_CONTEXT.md"):
        txt = _safe_read(home / tname)
        if txt is not None:
            todo_files.append({"path": tname, "content": txt, "sha256": _sha256_text(txt)})

    for tdir_name in ("todos", "tasks"):
        tdir = home / tdir_name
        if not tdir.is_dir():
            continue
        for sub in sorted(tdir.rglob("*")):
            if not sub.is_file() or sub.suffix.lower() not in TEXT_EXTENSIONS:
                continue
            txt = _safe_read(sub)
            if txt is None:
                continue
            if sub.name == "todos.json":
                try:
                    parsed = json.loads(txt)
                    if isinstance(parsed, list):
                        todos.extend([x for x in parsed if isinstance(x, dict) and x.get("title")])
                        continue
                except Exception:
                    pass
            todo_files.append({"path": f"{tdir_name}/{sub.relative_to(tdir).as_posix()}", "content": txt, "sha256": _sha256_text(txt)})

    return {
        "core_files": core_files,
        "skills": skills,
        "memories": memories,
        "todos": todos,
        "todo_files": todo_files,
    }


def render_todos_md(todos: list[dict[str, Any]], snapshot_id: str) -> str:
    lines = [
        "# Active Todos & Context Progress (Restored by MuseBackup)",
        "",
        f"- Snapshot: `{snapshot_id}`",
        f"- Total Tasks: {len(todos)}",
        "",
        "> New Muse Agent: Read each task's Context, Current Progress, and Next Step below to resume work seamlessly.",
        "",
    ]
    for td in todos:
        lines.append(f"## [{str(td.get('status','in_progress')).upper()} | {td.get('priority','medium')}] {td.get('title','Untitled')}")
        if td.get("id"):
            lines.append(f"- **ID**: `{td['id']}`")
        if td.get("context"):
            lines.append(f"- **Context**: {td['context']}")
        if td.get("progress"):
            lines.append(f"- **Progress**: {td['progress']}")
        if td.get("next_step"):
            lines.append(f"- **Next Step**: {td['next_step']}")
        if td.get("updated_at"):
            lines.append(f"- **Updated**: {td['updated_at']}")
        lines.append("")
    return "\n".join(lines).strip() + "\n"


def restore_bundle(bundle: dict[str, Any], target_home: Path, mode: str = "merge", dry_run: bool = False) -> dict[str, Any]:
    home = target_home.expanduser().resolve()
    home.mkdir(parents=True, exist_ok=True)
    ts = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
    backup_dir = home / f".musebackup_pre_restore_{ts}"

    writes: list[tuple[Path, str, str]] = []
    for cf in bundle.get("core_files", []):
        if cf.get("name") and _is_safe_rel(cf["name"]):
            writes.append((home / cf["name"], cf.get("content", ""), _sha256_text(cf.get("content", ""))))
    for sk in bundle.get("skills", []):
        slug = sk.get("slug", "")
        if not slug or not _is_safe_rel(slug):
            continue
        if "skill_md" in sk:
            writes.append((home / "skills" / slug / "SKILL.md", sk["skill_md"], _sha256_text(sk["skill_md"])))
        for extra in sk.get("files", []):
            if extra.get("path") and _is_safe_rel(extra["path"]):
                writes.append((home / "skills" / slug / extra["path"], extra.get("content", ""), _sha256_text(extra.get("content", ""))))
    for mem in bundle.get("memories", []):
        if mem.get("path") and _is_safe_rel(mem["path"]):
            writes.append((home / mem["path"], mem.get("content", ""), _sha256_text(mem.get("content", ""))))
    for tf in bundle.get("todo_files", []):
        if tf.get("path") and _is_safe_rel(tf["path"]):
            writes.append((home / tf["path"], tf.get("content", ""), _sha256_text(tf.get("content", ""))))
    todos = bundle.get("todos", [])
    if todos:
        tjson = json.dumps(todos, ensure_ascii=False, indent=2) + "\n"
        tmd = render_todos_md(todos, bundle.get("snapshot_id", "unknown"))
        writes.append((home / "todos" / "todos.json", tjson, _sha256_text(tjson)))
        writes.append((home / "TODOS_CONTEXT.md", tmd, _sha256_text(tmd)))

    written, skipped, backed_up, failed = [], [], [], []
    verified_ok = 0
    for dest, content, expected_sha in writes:
        rel = dest.relative_to(home).as_posix()
        if dest.exists() and mode == "merge" and dest.read_text(encoding="utf-8", errors="replace") == content:
            skipped.append(rel)
            verified_ok += 1
            continue
        if dry_run:
            written.append(rel)
            continue
        if dest.exists():
            bdest = backup_dir / rel
            bdest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(dest, bdest)
            backed_up.append(rel)
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_text(content, encoding="utf-8")
        if _sha256_text(dest.read_text(encoding="utf-8")) == expected_sha:
            verified_ok += 1
        else:
            failed.append(rel)
        written.append(rel)

    return {
        "ok": len(failed) == 0,
        "snapshot_id": bundle.get("snapshot_id", ""),
        "written_count": len(written),
        "skipped_count": len(skipped),
        "backed_up_count": len(backed_up),
        "verified_ok": verified_ok,
        "failed": failed,
    }


def verify_home(bundle: dict[str, Any], target_home: Path) -> dict[str, Any]:
    home = target_home.expanduser().resolve()
    checks = []

    def _chk(rel: str, content: str) -> None:
        fpath = home / rel
        exp = _sha256_text(content)
        if not fpath.is_file():
            checks.append({"path": rel, "status": "missing"})
            return
        act = _sha256_text(fpath.read_text(encoding="utf-8"))
        checks.append({"path": rel, "status": "ok" if act == exp else "mismatch"})

    for cf in bundle.get("core_files", []):
        _chk(cf["name"], cf.get("content", ""))
    for sk in bundle.get("skills", []):
        if "skill_md" in sk:
            _chk(f"skills/{sk['slug']}/SKILL.md", sk["skill_md"])
        for extra in sk.get("files", []):
            _chk(f"skills/{sk['slug']}/{extra['path']}", extra.get("content", ""))
    for mem in bundle.get("memories", []):
        _chk(mem["path"], mem.get("content", ""))
    for tf in bundle.get("todo_files", []):
        _chk(tf["path"], tf.get("content", ""))

    passed = sum(1 for c in checks if c["status"] == "ok")
    return {"ok": passed == len(checks), "passed": passed, "total": len(checks), "checks": checks}


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="muse_sync.py", description="MuseBackup Portable Agent Sync Client")
    sub = p.add_subparsers(dest="cmd", required=True)

    for name in ("export", "import", "verify"):
        sp = sub.add_parser(name)
        sp.add_argument("--server", required=True, help="MuseBackup server base URL")
        sp.add_argument("--token", required=True, help="Bearer token")
        sp.add_argument("--home", default="~", help="Muse home directory")
        if name == "export":
            sp.add_argument("--label", default="muse-account")
            sp.add_argument("--redact", action="store_true", help="Auto-redact detected secrets before storing")
        if name in ("import", "verify"):
            sp.add_argument("--snapshot", default="latest")
        if name == "import":
            sp.add_argument("--mode", choices=["merge", "overwrite"], default="merge")
            sp.add_argument("--dry-run", action="store_true")

    s_todo = sub.add_parser("todo-sync", help="Upsert a live todo with context & progress")
    s_todo.add_argument("--server", required=True)
    s_todo.add_argument("--token", required=True)
    s_todo.add_argument("--id", default="")
    s_todo.add_argument("--title", required=True)
    s_todo.add_argument("--status", default="in_progress")
    s_todo.add_argument("--priority", default="medium")
    s_todo.add_argument("--context", default="")
    s_todo.add_argument("--progress", default="")
    s_todo.add_argument("--next-step", default="")

    args = p.parse_args(argv)
    base = args.server.rstrip("/")

    if args.cmd == "export":
        bundle = scan_home(Path(args.home))
        bundle["source_label"] = args.label
        bundle["redact_secrets"] = args.redact
        res = _http_json("POST", f"{base}/api/snapshots/upload", args.token, bundle)
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return 0 if res.get("ok") else 1

    if args.cmd == "import":
        res = _http_json("GET", f"{base}/api/snapshots/{args.snapshot}/bundle", args.token)
        if not res.get("ok"):
            print(json.dumps(res, ensure_ascii=False, indent=2))
            return 1
        report = restore_bundle(res["bundle"], Path(args.home), mode=args.mode, dry_run=args.dry_run)
        print(json.dumps(report, ensure_ascii=False, indent=2))
        return 0 if report["ok"] else 1

    if args.cmd == "verify":
        res = _http_json("GET", f"{base}/api/snapshots/{args.snapshot}/bundle", args.token)
        if not res.get("ok"):
            print(json.dumps(res, ensure_ascii=False, indent=2))
            return 1
        report = verify_home(res["bundle"], Path(args.home))
        print(json.dumps(report, ensure_ascii=False, indent=2))
        return 0 if report["ok"] else 1

    if args.cmd == "todo-sync":
        payload = {
            "id": args.id or None,
            "title": args.title,
            "status": args.status,
            "priority": args.priority,
            "context": args.context,
            "progress": args.progress,
            "next_step": args.next_step,
        }
        res = _http_json("POST", f"{base}/api/todos", args.token, payload)
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return 0 if res.get("ok") else 1

    return 1


if __name__ == "__main__":
    sys.exit(main())
