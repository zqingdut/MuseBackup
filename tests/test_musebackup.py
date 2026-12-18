"""Unit and end-to-end integration tests for MuseBackup."""

from __future__ import annotations

import json
import tempfile
import threading
import unittest
import urllib.request
from pathlib import Path

from musebackup.config import load_config
from musebackup.server import create_server
from musebackup.snapshot_engine import restore_bundle_to_home, scan_muse_home, verify_home_against_bundle
from musebackup.vault import MuseVault


def _seed_fake_muse_account(home: Path) -> None:
    (home / "SOUL.md").write_text("# SOUL\nCalm, concise, engineering-first personal assistant.\n", encoding="utf-8")
    (home / "IDENTITY.md").write_text("# IDENTITY\nName: Muse-Alpha\nRole: Personal Chief of Staff\n", encoding="utf-8")
    (home / "USER.md").write_text("# USER\nTimezone: UTC+8\nPrefers concise bullet summaries.\n", encoding="utf-8")
    (home / "MEMORY.md").write_text("# MEMORY\n- Active focus: Indie web tools and game prototypes.\n", encoding="utf-8")
    (home / "AGENTS.md").write_text("# AGENTS\nAlways run unit tests before deploying.\n", encoding="utf-8")
    (home / "TOOLS.md").write_text("# TOOLS\nDummy test key: sk-FAKE_TEST_KEY_1234567890abcdefghij\n", encoding="utf-8")

    (home / "skills" / "code-reviewer").mkdir(parents=True)
    (home / "skills" / "code-reviewer" / "SKILL.md").write_text(
        "---\nname: code-reviewer\ndescription: Concise diff review\n---\nCheck edge cases first.\n",
        encoding="utf-8",
    )
    (home / "skills" / "code-reviewer" / "checklist.md").write_text("- Check auth\n- Check error handling\n", encoding="utf-8")

    (home / "memory").mkdir(parents=True)
    (home / "memory" / "2026-12-17.md").write_text("完成了架构评审，决定采用零依赖 Python 方案。\n", encoding="utf-8")
    (home / "dreams").mkdir(parents=True)
    (home / "dreams" / "2026-12-17-reflection.md").write_text("User values reproducible verification pipelines.\n", encoding="utf-8")

    (home / "todos").mkdir(parents=True)
    todos = [
        {
            "id": "todo_migration_01",
            "title": "迁移 Muse 账号全部工作流到新号",
            "status": "in_progress",
            "priority": "high",
            "context": "老号存在风控风险，需要保留全部技能、长期记忆与进行中的项目进度。",
            "progress": "已完成目录扫描和 SHA-256 校验逻辑，正在做新号一键导入压测。",
            "next_step": "在新号执行 muse_sync.py import 并核对 TODOS_CONTEXT.md。",
        }
    ]
    (home / "todos" / "todos.json").write_text(json.dumps(todos, ensure_ascii=False, indent=2), encoding="utf-8")
    (home / "TODO.md").write_text("- [ ] Verify new Muse account migration\n", encoding="utf-8")


class MuseBackupTests(unittest.TestCase):
    def test_scan_redact_restore_and_verify_roundtrip(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            old_muse = root / "muse_old"
            new_muse = root / "muse_new"
            vault_dir = root / "vault"
            old_muse.mkdir()
            new_muse.mkdir()
            _seed_fake_muse_account(old_muse)

            # Pre-existing file on new Muse account to test safety backup
            (new_muse / "SOUL.md").write_text("Default factory soul.\n", encoding="utf-8")

            cfg = load_config(vault=vault_dir, token="mb_test_unit_token")
            vault = MuseVault(cfg)

            raw_bundle = scan_muse_home(old_muse)
            manifest = vault.save_snapshot(raw_bundle, source_label="muse-old-account", redact_secrets=True)
            self.assertEqual(manifest["counts"]["core_files"], 6)
            self.assertEqual(manifest["counts"]["skills"], 1)
            self.assertEqual(manifest["counts"]["memories"], 2)
            self.assertEqual(manifest["counts"]["todos"], 1)
            self.assertEqual(manifest["redaction_report"]["redacted_count"], 1)

            stored = vault.get_bundle("latest")
            self.assertIsNotNone(stored)
            tools_md = [c["content"] for c in stored["core_files"] if c["name"] == "TOOLS.md"][0]
            self.assertIn("[REDACTED_OPENAI_OR_SK_KEY]", tools_md)
            self.assertNotIn("sk-FAKE_TEST_KEY", tools_md)

            # Restore to brand-new Muse account
            restore_report = restore_bundle_to_home(stored, new_muse, mode="merge")
            self.assertTrue(restore_report["ok"])
            self.assertEqual(restore_report["backed_up_count"], 1)
            self.assertTrue((new_muse / "TODOS_CONTEXT.md").exists())
            self.assertIn("迁移 Muse 账号全部工作流到新号", (new_muse / "TODOS_CONTEXT.md").read_text(encoding="utf-8"))

            # Byte-for-byte SHA-256 verification
            verify_report = verify_home_against_bundle(stored, new_muse)
            self.assertTrue(verify_report["ok"])
            self.assertEqual(verify_report["passed"], verify_report["total"])

            # CJK + EN FTS5 search
            cjk_hits = vault.search("零依赖")
            self.assertTrue(len(cjk_hits) >= 1)
            en_hits = vault.search("Chief of Staff")
            self.assertTrue(len(en_hits) >= 1)

    def test_http_rest_and_mcp_e2e(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            old_muse = root / "muse_old"
            old_muse.mkdir()
            _seed_fake_muse_account(old_muse)

            cfg = load_config(host="127.0.0.1", port=0, vault=root / "vault", token="mb_e2e_token")
            httpd = create_server(cfg)
            port = httpd.server_address[1]
            t = threading.Thread(target=httpd.serve_forever, daemon=True)
            t.start()
            try:
                base = f"http://127.0.0.1:{port}"
                # Health check (public)
                with urllib.request.urlopen(f"{base}/health", timeout=5) as r:
                    self.assertEqual(json.loads(r.read().decode())["ok"], True)

                # Upload via REST
                bundle = scan_muse_home(old_muse)
                bundle["source_label"] = "muse-e2e"
                bundle["redact_secrets"] = True
                req = urllib.request.Request(
                    f"{base}/api/snapshots/upload",
                    data=json.dumps(bundle).encode("utf-8"),
                    headers={"Authorization": "Bearer mb_e2e_token", "Content-Type": "application/json"},
                    method="POST",
                )
                with urllib.request.urlopen(req, timeout=5) as r:
                    up = json.loads(r.read().decode())
                    self.assertTrue(up["ok"])
                    snap_id = up["manifest"]["snapshot_id"]

                # Download tar.gz archive
                req_tar = urllib.request.Request(
                    f"{base}/api/snapshots/{snap_id}/download.tar.gz",
                    headers={"Authorization": "Bearer mb_e2e_token"},
                )
                with urllib.request.urlopen(req_tar, timeout=5) as r:
                    self.assertTrue(len(r.read()) > 200)

                # MCP tools/call: muse_list_snapshots
                mcp_req = urllib.request.Request(
                    f"{base}/mcp",
                    data=json.dumps({"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": "muse_list_snapshots", "arguments": {}}}).encode("utf-8"),
                    headers={"Authorization": "Bearer mb_e2e_token", "Content-Type": "application/json"},
                    method="POST",
                )
                with urllib.request.urlopen(mcp_req, timeout=5) as r:
                    mcp_res = json.loads(r.read().decode())
                    inner = json.loads(mcp_res["result"]["content"][0]["text"])
                    self.assertEqual(len(inner["snapshots"]), 1)
            finally:
                httpd.shutdown()
                httpd.server_close()


if __name__ == "__main__":
    unittest.main()
