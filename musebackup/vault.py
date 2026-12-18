"""SQLite FTS5 vault, versioned snapshot archive, and todo context/progress store."""

from __future__ import annotations

import hashlib
import io
import json
import re
import sqlite3
import tarfile
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .config import Config
from .sanitizer import sanitize_bundle


def utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _cjk_tokenize(text: str) -> str:
    """Split CJK characters with spaces so SQLite FTS5 matches Chinese/Japanese queries cleanly."""
    if not text:
        return ""
    return re.sub(r"([\u4e00-\u9fff\u3040-\u30ff\uac00-\ud7af])", r" \1 ", text)


class MuseVault:
    def __init__(self, config: Config) -> None:
        self.config = config
        self.db_path = config.db_path
        self.snapshots_dir = config.snapshots_dir
        self.snapshots_dir.mkdir(parents=True, exist_ok=True)
        self._init_db()

    def _conn(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.db_path))
        conn.row_factory = sqlite3.Row
        return conn

    def _init_db(self) -> None:
        with self._conn() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS snapshots (
                    snapshot_id TEXT PRIMARY KEY,
                    source_label TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    schema_version INTEGER NOT NULL DEFAULT 1,
                    bundle_sha256 TEXT NOT NULL,
                    core_files_count INTEGER NOT NULL DEFAULT 0,
                    skills_count INTEGER NOT NULL DEFAULT 0,
                    memories_count INTEGER NOT NULL DEFAULT 0,
                    todos_count INTEGER NOT NULL DEFAULT 0,
                    redacted_count INTEGER NOT NULL DEFAULT 0,
                    findings_count INTEGER NOT NULL DEFAULT 0,
                    manifest_json TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS todos (
                    id TEXT PRIMARY KEY,
                    title TEXT NOT NULL,
                    status TEXT NOT NULL DEFAULT 'in_progress',
                    priority TEXT NOT NULL DEFAULT 'medium',
                    context TEXT NOT NULL DEFAULT '',
                    progress TEXT NOT NULL DEFAULT '',
                    next_step TEXT NOT NULL DEFAULT '',
                    source_snapshot TEXT NOT NULL DEFAULT '',
                    updated_at TEXT NOT NULL
                );

                CREATE VIRTUAL TABLE IF NOT EXISTS vault_fts USING fts5(
                    snapshot_id UNINDEXED,
                    kind,
                    item_key,
                    title,
                    body
                );
                """
            )

    def _compute_checksums(self, bundle: dict[str, Any]) -> dict[str, str]:
        checksums: dict[str, str] = {}
        for cf in bundle.get("core_files", []):
            checksums[f"core_files/{cf['name']}"] = sha256_text(cf.get("content", ""))
        for sk in bundle.get("skills", []):
            slug = sk["slug"]
            if "skill_md" in sk:
                checksums[f"skills/{slug}/SKILL.md"] = sha256_text(sk.get("skill_md", ""))
            for extra in sk.get("files", []):
                checksums[f"skills/{slug}/{extra['path']}"] = sha256_text(extra.get("content", ""))
        for mem in bundle.get("memories", []):
            checksums[f"memories/{mem['path']}"] = sha256_text(mem.get("content", ""))
        for tf in bundle.get("todo_files", []):
            checksums[f"todo_files/{tf['path']}"] = sha256_text(tf.get("content", ""))
        return checksums

    def save_snapshot(
        self,
        bundle: dict[str, Any],
        source_label: str = "muse-account",
        redact_secrets: bool = False,
        sync_todos: bool = True,
    ) -> dict[str, Any]:
        cleaned, redaction_report = sanitize_bundle(bundle, redact=redact_secrets)
        created_at = utc_now()
        snapshot_id = f"snap_{datetime.now(timezone.utc).strftime('%Y%m%d_%H%M%S')}_{uuid.uuid4().hex[:6]}"

        checksums = self._compute_checksums(cleaned)
        canonical_payload = {
            "schema_version": 1,
            "snapshot_id": snapshot_id,
            "source_label": source_label or "muse-account",
            "created_at": created_at,
            "core_files": cleaned.get("core_files", []),
            "skills": cleaned.get("skills", []),
            "memories": cleaned.get("memories", []),
            "todos": cleaned.get("todos", []),
            "todo_files": cleaned.get("todo_files", []),
            "checksums": checksums,
            "redaction_report": redaction_report,
        }
        serialized = json.dumps(canonical_payload, ensure_ascii=False, indent=2)
        bundle_sha = sha256_text(serialized)
        canonical_payload["bundle_sha256"] = bundle_sha

        snap_dir = self.snapshots_dir / snapshot_id
        snap_dir.mkdir(parents=True, exist_ok=True)
        (snap_dir / "bundle.json").write_text(
            json.dumps(canonical_payload, ensure_ascii=False, indent=2), encoding="utf-8"
        )

        manifest = {
            "schema_version": 1,
            "snapshot_id": snapshot_id,
            "source_label": canonical_payload["source_label"],
            "created_at": created_at,
            "bundle_sha256": bundle_sha,
            "counts": {
                "core_files": len(canonical_payload["core_files"]),
                "skills": len(canonical_payload["skills"]),
                "memories": len(canonical_payload["memories"]),
                "todos": len(canonical_payload["todos"]),
                "todo_files": len(canonical_payload["todo_files"]),
            },
            "checksums": checksums,
            "redaction_report": redaction_report,
        }
        (snap_dir / "manifest.json").write_text(
            json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8"
        )

        with self._conn() as conn:
            conn.execute(
                """
                INSERT INTO snapshots (
                    snapshot_id, source_label, created_at, schema_version, bundle_sha256,
                    core_files_count, skills_count, memories_count, todos_count,
                    redacted_count, findings_count, manifest_json
                ) VALUES (?, ?, ?, 1, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    snapshot_id,
                    manifest["source_label"],
                    created_at,
                    bundle_sha,
                    manifest["counts"]["core_files"],
                    manifest["counts"]["skills"],
                    manifest["counts"]["memories"],
                    manifest["counts"]["todos"],
                    redaction_report["redacted_count"],
                    redaction_report["findings_count"],
                    json.dumps(manifest, ensure_ascii=False),
                ),
            )

            # Index searchable content in FTS5
            for cf in canonical_payload["core_files"]:
                conn.execute(
                    "INSERT INTO vault_fts(snapshot_id, kind, item_key, title, body) VALUES (?, ?, ?, ?, ?)",
                    (snapshot_id, "core_file", cf["name"], _cjk_tokenize(cf["name"]), _cjk_tokenize(cf.get("content", ""))),
                )
            for sk in canonical_payload["skills"]:
                body = sk.get("skill_md", "") + "\n" + "\n".join(f.get("content", "") for f in sk.get("files", []))
                conn.execute(
                    "INSERT INTO vault_fts(snapshot_id, kind, item_key, title, body) VALUES (?, ?, ?, ?, ?)",
                    (snapshot_id, "skill", sk["slug"], _cjk_tokenize(sk.get("name") or sk["slug"]), _cjk_tokenize(body)),
                )
            for mem in canonical_payload["memories"]:
                conn.execute(
                    "INSERT INTO vault_fts(snapshot_id, kind, item_key, title, body) VALUES (?, ?, ?, ?, ?)",
                    (snapshot_id, "memory", mem["path"], _cjk_tokenize(mem["path"]), _cjk_tokenize(mem.get("content", ""))),
                )
            for td in canonical_payload["todos"]:
                tid = td.get("id") or f"todo_{uuid.uuid4().hex[:8]}"
                td["id"] = tid
                combined = f"{td.get('title','')} {td.get('context','')} {td.get('progress','')} {td.get('next_step','')}"
                conn.execute(
                    "INSERT INTO vault_fts(snapshot_id, kind, item_key, title, body) VALUES (?, ?, ?, ?, ?)",
                    (snapshot_id, "todo", tid, _cjk_tokenize(td.get("title", tid)), _cjk_tokenize(combined)),
                )
                if sync_todos:
                    conn.execute(
                        """
                        INSERT INTO todos (id, title, status, priority, context, progress, next_step, source_snapshot, updated_at)
                        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                        ON CONFLICT(id) DO UPDATE SET
                            title=excluded.title,
                            status=excluded.status,
                            priority=excluded.priority,
                            context=excluded.context,
                            progress=excluded.progress,
                            next_step=excluded.next_step,
                            source_snapshot=excluded.source_snapshot,
                            updated_at=excluded.updated_at
                        """,
                        (
                            tid,
                            td.get("title", "Untitled Task"),
                            td.get("status", "in_progress"),
                            td.get("priority", "medium"),
                            td.get("context", ""),
                            td.get("progress", ""),
                            td.get("next_step", ""),
                            snapshot_id,
                            td.get("updated_at") or created_at,
                        ),
                    )

        return manifest

    def list_snapshots(self) -> list[dict[str, Any]]:
        with self._conn() as conn:
            rows = conn.execute(
                """
                SELECT snapshot_id, source_label, created_at, schema_version, bundle_sha256,
                       core_files_count, skills_count, memories_count, todos_count,
                       redacted_count, findings_count
                FROM snapshots
                ORDER BY created_at DESC
                """
            ).fetchall()
        return [dict(r) for r in rows]

    def resolve_snapshot_id(self, snapshot_id: str) -> str | None:
        if snapshot_id == "latest":
            snaps = self.list_snapshots()
            return snaps[0]["snapshot_id"] if snaps else None
        with self._conn() as conn:
            row = conn.execute("SELECT snapshot_id FROM snapshots WHERE snapshot_id = ?", (snapshot_id,)).fetchone()
            return row["snapshot_id"] if row else None

    def get_bundle(self, snapshot_id: str) -> dict[str, Any] | None:
        resolved = self.resolve_snapshot_id(snapshot_id)
        if not resolved:
            return None
        bundle_path = self.snapshots_dir / resolved / "bundle.json"
        if not bundle_path.exists():
            return None
        bundle = json.loads(bundle_path.read_text(encoding="utf-8"))
        # Always include latest live todos merged if requested snapshot is latest
        if snapshot_id == "latest":
            live_todos = self.list_todos()
            if live_todos:
                by_id = {t.get("id"): t for t in bundle.get("todos", []) if t.get("id")}
                for lt in live_todos:
                    by_id[lt["id"]] = lt
                bundle["todos"] = list(by_id.values())
        return bundle

    def build_tar_gz(self, snapshot_id: str) -> bytes | None:
        bundle = self.get_bundle(snapshot_id)
        if not bundle:
            return None
        buf = io.BytesIO()
        with tarfile.open(fileobj=buf, mode="w:gz") as tar:
            def _add_text(arcname: str, text: str) -> None:
                data = text.encode("utf-8")
                info = tarfile.TarInfo(name=arcname)
                info.size = len(data)
                tar.addfile(info, io.BytesIO(data))

            _add_text("manifest.json", json.dumps({
                "snapshot_id": bundle["snapshot_id"],
                "source_label": bundle["source_label"],
                "created_at": bundle["created_at"],
                "bundle_sha256": bundle.get("bundle_sha256", ""),
                "checksums": bundle.get("checksums", {}),
            }, ensure_ascii=False, indent=2))
            _add_text("bundle.json", json.dumps(bundle, ensure_ascii=False, indent=2))
            for cf in bundle.get("core_files", []):
                _add_text(f"core_files/{cf['name']}", cf.get("content", ""))
            for sk in bundle.get("skills", []):
                slug = sk["slug"]
                if "skill_md" in sk:
                    _add_text(f"skills/{slug}/SKILL.md", sk.get("skill_md", ""))
                for extra in sk.get("files", []):
                    _add_text(f"skills/{slug}/{extra['path']}", extra.get("content", ""))
            for mem in bundle.get("memories", []):
                _add_text(f"memories/{mem['path']}", mem.get("content", ""))
            for tf in bundle.get("todo_files", []):
                _add_text(f"todo_files/{tf['path']}", tf.get("content", ""))
            _add_text("todos/todos.json", json.dumps(bundle.get("todos", []), ensure_ascii=False, indent=2))
        return buf.getvalue()

    def diff_snapshots(self, snap_a: str, snap_b: str) -> dict[str, Any] | None:
        ba = self.get_bundle(snap_a)
        bb = self.get_bundle(snap_b)
        if not ba or not bb:
            return None
        ca = ba.get("checksums", {})
        cb = bb.get("checksums", {})
        keys = sorted(set(ca.keys()) | set(cb.keys()))
        added = [k for k in keys if k not in ca]
        removed = [k for k in keys if k not in cb]
        changed = [k for k in keys if k in ca and k in cb and ca[k] != cb[k]]
        unchanged = [k for k in keys if k in ca and k in cb and ca[k] == cb[k]]
        return {
            "from_snapshot": ba["snapshot_id"],
            "to_snapshot": bb["snapshot_id"],
            "added": added,
            "removed": removed,
            "changed": changed,
            "unchanged_count": len(unchanged),
        }

    def delete_snapshot(self, snapshot_id: str) -> bool:
        resolved = self.resolve_snapshot_id(snapshot_id)
        if not resolved:
            return False
        import shutil
        snap_dir = self.snapshots_dir / resolved
        if snap_dir.exists():
            shutil.rmtree(snap_dir, ignore_errors=True)
        with self._conn() as conn:
            conn.execute("DELETE FROM snapshots WHERE snapshot_id = ?", (resolved,))
            conn.execute("DELETE FROM vault_fts WHERE snapshot_id = ?", (resolved,))
        return True

    def list_todos(self) -> list[dict[str, Any]]:
        with self._conn() as conn:
            rows = conn.execute(
                """
                SELECT id, title, status, priority, context, progress, next_step, source_snapshot, updated_at
                FROM todos
                ORDER BY
                    CASE status WHEN 'in_progress' THEN 0 WHEN 'blocked' THEN 1 WHEN 'pending' THEN 2 ELSE 3 END,
                    updated_at DESC
                """
            ).fetchall()
        return [dict(r) for r in rows]

    def upsert_todo(self, todo: dict[str, Any]) -> dict[str, Any]:
        tid = str(todo.get("id") or f"todo_{uuid.uuid4().hex[:8]}")
        now = utc_now()
        record = {
            "id": tid,
            "title": str(todo.get("title") or "Untitled Task").strip(),
            "status": str(todo.get("status") or "in_progress").strip(),
            "priority": str(todo.get("priority") or "medium").strip(),
            "context": str(todo.get("context") or "").strip(),
            "progress": str(todo.get("progress") or "").strip(),
            "next_step": str(todo.get("next_step") or "").strip(),
            "source_snapshot": str(todo.get("source_snapshot") or "live"),
            "updated_at": now,
        }
        with self._conn() as conn:
            conn.execute(
                """
                INSERT INTO todos (id, title, status, priority, context, progress, next_step, source_snapshot, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(id) DO UPDATE SET
                    title=excluded.title,
                    status=excluded.status,
                    priority=excluded.priority,
                    context=excluded.context,
                    progress=excluded.progress,
                    next_step=excluded.next_step,
                    source_snapshot=excluded.source_snapshot,
                    updated_at=excluded.updated_at
                """,
                tuple(record.values()),
            )
            conn.execute("DELETE FROM vault_fts WHERE snapshot_id = 'live' AND kind = 'todo' AND item_key = ?", (tid,))
            combined = f"{record['title']} {record['context']} {record['progress']} {record['next_step']}"
            conn.execute(
                "INSERT INTO vault_fts(snapshot_id, kind, item_key, title, body) VALUES ('live', 'todo', ?, ?, ?)",
                (tid, _cjk_tokenize(record["title"]), _cjk_tokenize(combined)),
            )
        return record

    def search(self, query: str, limit: int = 20) -> list[dict[str, Any]]:
        q = _cjk_tokenize(query or "").strip()
        if not q:
            return []
        tokens = [re.sub(r"[^\w\u4e00-\u9fff]+", "", t) for t in q.split()]
        tokens = [t for t in tokens if t]
        if not tokens:
            return []
        fts_query = " OR ".join(f'"{t}"' for t in tokens[:10])
        with self._conn() as conn:
            rows = conn.execute(
                """
                SELECT snapshot_id, kind, item_key, title,
                       snippet(vault_fts, 4, '[', ']', '...', 18) AS snippet
                FROM vault_fts
                WHERE vault_fts MATCH ?
                ORDER BY bm25(vault_fts)
                LIMIT ?
                """,
                (fts_query, limit),
            ).fetchall()
        return [dict(r) for r in rows]

    def get_status(self) -> dict[str, Any]:
        snaps = self.list_snapshots()
        todos = self.list_todos()
        latest = snaps[0] if snaps else None
        return {
            "ok": True,
            "snapshots_count": len(snaps),
            "todos_count": len(todos),
            "active_todos_count": sum(1 for t in todos if t["status"] != "done"),
            "latest_snapshot": latest,
        }
