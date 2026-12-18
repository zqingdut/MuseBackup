"""Local Muse filesystem scanner, exporter, new-account importer, and checksum verifier."""

from __future__ import annotations

import hashlib
import json
import shutil
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .config import CORE_FILE_NAMES

MAX_TEXT_FILE_BYTES = 512 * 1024  # 512 KB cap per text file to avoid huge binaries/caches
TEXT_EXTENSIONS = {".md", ".txt", ".json", ".yaml", ".yml", ".py", ".sh", ".js", ".ts", ".toml", ".ini", ".cfg"}


def _sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _safe_read_text(path: Path) -> str | None:
    try:
        if not path.is_file() or path.stat().st_size > MAX_TEXT_FILE_BYTES:
            return None
        return path.read_text(encoding="utf-8")
    except (UnicodeDecodeError, OSError):
        return None


def _is_safe_relpath(rel: str) -> bool:
    p = Path(rel)
    return not p.is_absolute() and ".." not in p.parts


def scan_muse_home(home_dir: Path, extra_skills_dir: Path | None = None) -> dict[str, Any]:
    """Scan a Muse account home directory and build a complete export bundle."""
    home = home_dir.expanduser().resolve()
    core_files: list[dict[str, Any]] = []
    skills: list[dict[str, Any]] = []
    memories: list[dict[str, Any]] = []
    todos: list[dict[str, Any]] = []
    todo_files: list[dict[str, Any]] = []

    # 1. Core Muse Markdown files
    for fname in CORE_FILE_NAMES:
        fpath = home / fname
        content = _safe_read_text(fpath)
        if content is not None:
            core_files.append({"name": fname, "content": content, "sha256": _sha256_text(content)})

    # 2. Skills (home/skills/<slug>/SKILL.md + companion text files)
    skill_roots = [home / "skills"]
    if extra_skills_dir:
        skill_roots.append(extra_skills_dir.expanduser().resolve())
    seen_slugs: set[str] = set()
    for root in skill_roots:
        if not root.is_dir():
            continue
        for child in sorted(root.iterdir()):
            if not child.is_dir() or child.name.startswith("."):
                continue
            skill_md_path = child / "SKILL.md"
            skill_md = _safe_read_text(skill_md_path)
            if skill_md is None or child.name in seen_slugs:
                continue
            seen_slugs.add(child.name)
            extra_files: list[dict[str, Any]] = []
            for sub in sorted(child.rglob("*")):
                if not sub.is_file() or sub == skill_md_path:
                    continue
                if sub.suffix.lower() not in TEXT_EXTENSIONS:
                    continue
                rel = sub.relative_to(child).as_posix()
                txt = _safe_read_text(sub)
                if txt is not None:
                    extra_files.append({"path": rel, "content": txt, "sha256": _sha256_text(txt)})
            skills.append(
                {
                    "slug": child.name,
                    "name": child.name,
                    "skill_md": skill_md,
                    "files": extra_files,
                }
            )

    # 3. Memories (memory/, dreams/, bank/)
    for mem_dir_name in ("memory", "dreams", "bank"):
        mdir = home / mem_dir_name
        if not mdir.is_dir():
            continue
        for sub in sorted(mdir.rglob("*")):
            if not sub.is_file() or sub.suffix.lower() not in TEXT_EXTENSIONS:
                continue
            rel = f"{mem_dir_name}/{sub.relative_to(mdir).as_posix()}"
            txt = _safe_read_text(sub)
            if txt is not None:
                memories.append({"path": rel, "content": txt, "sha256": _sha256_text(txt)})

    # 4. Todos, active context & progress (TODO.md, TASKS.md, TODOS_CONTEXT.md, todos/, tasks/)
    for tname in ("TODO.md", "TASKS.md", "TODOS_CONTEXT.md"):
        tpath = home / tname
        txt = _safe_read_text(tpath)
        if txt is not None:
            todo_files.append({"path": tname, "content": txt, "sha256": _sha256_text(txt)})

    for tdir_name in ("todos", "tasks"):
        tdir = home / tdir_name
        if not tdir.is_dir():
            continue
        for sub in sorted(tdir.rglob("*")):
            if not sub.is_file() or sub.suffix.lower() not in TEXT_EXTENSIONS:
                continue
            rel = f"{tdir_name}/{sub.relative_to(tdir).as_posix()}"
            txt = _safe_read_text(sub)
            if txt is None:
                continue
            if sub.name == "todos.json":
                try:
                    parsed = json.loads(txt)
                    if isinstance(parsed, list):
                        for item in parsed:
                            if isinstance(item, dict) and item.get("title"):
                                todos.append(item)
                        continue
                except Exception:
                    pass
            todo_files.append({"path": rel, "content": txt, "sha256": _sha256_text(txt)})

    return {
        "core_files": core_files,
        "skills": skills,
        "memories": memories,
        "todos": todos,
        "todo_files": todo_files,
    }


def render_todos_context_markdown(todos: list[dict[str, Any]], snapshot_id: str) -> str:
    """Render structured todos with full context and progress for immediate resume on a new Muse account."""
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
        status = td.get("status", "in_progress")
        prio = td.get("priority", "medium")
        lines.append(f"## [{status.upper()} | {prio}] {td.get('title', 'Untitled')}")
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


def restore_bundle_to_home(
    bundle: dict[str, Any],
    target_home: Path,
    mode: str = "merge",
    dry_run: bool = False,
) -> dict[str, Any]:
    """Restore a MuseBackup bundle into a new Muse home directory with pre-restore backup and SHA-256 verification."""
    home = target_home.expanduser().resolve()
    home.mkdir(parents=True, exist_ok=True)
    ts = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
    backup_dir = home / f".musebackup_pre_restore_{ts}"

    planned_writes: list[tuple[Path, str, str]] = []  # (dest_path, content, expected_sha)

    for cf in bundle.get("core_files", []):
        name = cf.get("name", "")
        if not name or not _is_safe_relpath(name):
            continue
        content = cf.get("content", "")
        planned_writes.append((home / name, content, _sha256_text(content)))

    for sk in bundle.get("skills", []):
        slug = sk.get("slug", "")
        if not slug or not _is_safe_relpath(slug):
            continue
        if "skill_md" in sk:
            content = sk.get("skill_md", "")
            planned_writes.append((home / "skills" / slug / "SKILL.md", content, _sha256_text(content)))
        for extra in sk.get("files", []):
            rel = extra.get("path", "")
            if not rel or not _is_safe_relpath(rel):
                continue
            content = extra.get("content", "")
            planned_writes.append((home / "skills" / slug / rel, content, _sha256_text(content)))

    for mem in bundle.get("memories", []):
        rel = mem.get("path", "")
        if not rel or not _is_safe_relpath(rel):
            continue
        content = mem.get("content", "")
        planned_writes.append((home / rel, content, _sha256_text(content)))

    for tf in bundle.get("todo_files", []):
        rel = tf.get("path", "")
        if not rel or not _is_safe_relpath(rel):
            continue
        content = tf.get("content", "")
        planned_writes.append((home / rel, content, _sha256_text(content)))

    todos = bundle.get("todos", [])
    if todos:
        todos_json = json.dumps(todos, ensure_ascii=False, indent=2) + "\n"
        planned_writes.append((home / "todos" / "todos.json", todos_json, _sha256_text(todos_json)))
        todos_md = render_todos_context_markdown(todos, bundle.get("snapshot_id", "unknown"))
        planned_writes.append((home / "TODOS_CONTEXT.md", todos_md, _sha256_text(todos_md)))

    written: list[str] = []
    skipped: list[str] = []
    backed_up: list[str] = []
    verified_ok = 0
    verified_failed: list[str] = []

    for dest, content, expected_sha in planned_writes:
        rel_str = dest.relative_to(home).as_posix()
        if dest.exists() and mode == "merge" and dest.read_text(encoding="utf-8", errors="replace") == content:
            skipped.append(rel_str)
            verified_ok += 1
            continue
        if dry_run:
            written.append(rel_str)
            continue
        if dest.exists():
            bdest = backup_dir / rel_str
            bdest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(dest, bdest)
            backed_up.append(rel_str)
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_text(content, encoding="utf-8")
        actual_sha = _sha256_text(dest.read_text(encoding="utf-8"))
        if actual_sha == expected_sha:
            verified_ok += 1
        else:
            verified_failed.append(rel_str)
        written.append(rel_str)

    return {
        "ok": len(verified_failed) == 0,
        "snapshot_id": bundle.get("snapshot_id", ""),
        "target_home": str(home),
        "mode": mode,
        "dry_run": dry_run,
        "written_count": len(written),
        "skipped_count": len(skipped),
        "backed_up_count": len(backed_up),
        "backup_dir": str(backup_dir) if backed_up else None,
        "verified_ok": verified_ok,
        "verified_failed": verified_failed,
        "written_files": written,
    }


def verify_home_against_bundle(bundle: dict[str, Any], target_home: Path) -> dict[str, Any]:
    """Verify every file in a bundle matches the target Muse home directory by SHA-256."""
    home = target_home.expanduser().resolve()
    checks: list[dict[str, Any]] = []

    def _check(rel: str, expected_content: str) -> None:
        fpath = home / rel
        expected_sha = _sha256_text(expected_content)
        if not fpath.is_file():
            checks.append({"path": rel, "status": "missing", "expected": expected_sha[:12], "actual": None})
            return
        actual_sha = _sha256_text(fpath.read_text(encoding="utf-8"))
        checks.append(
            {
                "path": rel,
                "status": "ok" if actual_sha == expected_sha else "mismatch",
                "expected": expected_sha[:12],
                "actual": actual_sha[:12],
            }
        )

    for cf in bundle.get("core_files", []):
        _check(cf["name"], cf.get("content", ""))
    for sk in bundle.get("skills", []):
        slug = sk["slug"]
        if "skill_md" in sk:
            _check(f"skills/{slug}/SKILL.md", sk.get("skill_md", ""))
        for extra in sk.get("files", []):
            _check(f"skills/{slug}/{extra['path']}", extra.get("content", ""))
    for mem in bundle.get("memories", []):
        _check(mem["path"], mem.get("content", ""))
    for tf in bundle.get("todo_files", []):
        _check(tf["path"], tf.get("content", ""))

    passed = sum(1 for c in checks if c["status"] == "ok")
    return {
        "ok": passed == len(checks),
        "passed": passed,
        "total": len(checks),
        "checks": checks,
    }
