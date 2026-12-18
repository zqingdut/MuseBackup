#!/usr/bin/env python3
"""
MuseBackup Industrial Self-Verification Pipeline.

Stages:
  1. Privacy & Secret Leak Audit (audit_privacy.py)
  2. Unit & Integration Tests (unittest)
  3. Live Server E2E Round-Trip Migration (Old Muse -> Server -> New Muse -> SHA-256 Verify)
  4. Headless Chromium Screenshot Capture (docs/screenshots/*.png)
  5. Final Privacy Gate Verification
"""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from musebackup.config import load_config
from musebackup.server import create_server


def _seed_demo_muse_account(home: Path) -> None:
    """Create a realistic, 100% synthetic Muse account workspace (zero personal data)."""
    (home / "SOUL.md").write_text(
        "# SOUL.md\n\n"
        "- Voice: Calm, concise, evidence-first engineering partner.\n"
        "- Principle: Never fabricate test results; verify every change before reporting.\n"
        "- Rule: Keep responses proportional—short answers for simple checks, structured plans for builds.\n",
        encoding="utf-8",
    )
    (home / "IDENTITY.md").write_text(
        "# IDENTITY.md\n\nName: Muse-Demo-01\nRole: Personal Automation & Engineering Chief of Staff\n",
        encoding="utf-8",
    )
    (home / "USER.md").write_text(
        "# USER.md\n\n"
        "- Working style: Prefers zero-dependency Python tooling and reproducible Docker deployments.\n"
        "- Communication: Lead with conclusions, list completed vs pending items cleanly.\n",
        encoding="utf-8",
    )
    (home / "MEMORY.md").write_text(
        "# MEMORY.md\n\n"
        "- Core stack: Python 3.12, SQLite FTS5, Docker Compose, OpenResty HTTPS reverse proxy.\n"
        "- Backup policy: Always redact detected API keys before storing snapshots.\n",
        encoding="utf-8",
    )
    (home / "AGENTS.md").write_text(
        "# AGENTS.md\n\n"
        "1. Before deploying any service, run unit tests and privacy audit.\n"
        "2. Before switching Muse accounts, push a verified snapshot and sync active todos.\n",
        encoding="utf-8",
    )
    (home / "TOOLS.md").write_text(
        "# TOOLS.md\n\n"
        "- Local test endpoint: http://127.0.0.1:7332\n"
        "- Synthetic key for redaction test: " + "sk-" + "DEMO_REDACTED_EXAMPLE_" + "1234567890abcdef\n",
        encoding="utf-8",
    )

    # Skills
    s1 = home / "skills" / "release-checklist"
    s1.mkdir(parents=True)
    (s1 / "SKILL.md").write_text(
        "---\nname: release-checklist\ndescription: Pre-release automated verification checklist\n---\n"
        "Run privacy audit, unit tests, and live smoke checks before tagging a release.\n",
        encoding="utf-8",
    )
    (s1 / "checks.md").write_text("- Privacy scan\n- Unit tests\n- SHA-256 verification\n", encoding="utf-8")

    s2 = home / "skills" / "bilingual-docs"
    s2.mkdir(parents=True)
    (s2 / "SKILL.md").write_text(
        "---\nname: bilingual-docs\ndescription: Write clear English and Chinese technical READMEs\n---\n"
        "Include copy-paste commands, architecture diagrams, and real screenshots.\n",
        encoding="utf-8",
    )

    # Memories
    (home / "memory").mkdir(parents=True)
    (home / "memory" / "2026-12-17.md").write_text(
        "# 2026-12-17 Daily Memory\n\n- Finalized MuseBackup schema v1 with SHA-256 per-file verification.\n",
        encoding="utf-8",
    )
    (home / "memory" / "2026-12-18.md").write_text(
        "# 2026-12-18 Daily Memory\n\n- Added server-side one-click Agent migration prompts and FTS5 CJK search.\n",
        encoding="utf-8",
    )
    (home / "dreams").mkdir(parents=True)
    (home / "dreams" / "2026-12-18-nightly.md").write_text(
        "# Nightly Reflection\n\nPrioritize non-destructive merge mode with automatic pre-restore backups.\n",
        encoding="utf-8",
    )

    # Todos with rich context & progress
    (home / "todos").mkdir(parents=True)
    todos = [
        {
            "id": "todo_01_migration",
            "title": "Migrate Muse workspace & active workflows to backup account",
            "status": "in_progress",
            "priority": "high",
            "context": "Account continuity plan: keep SOUL.md, AGENTS.md, custom skills, and daily memories portable.",
            "progress": "Snapshot schema v1, secret redactor, and SHA-256 verifier passed E2E tests.",
            "next_step": "Run muse_sync.py import on the new Muse account and review ~/TODOS_CONTEXT.md.",
        },
        {
            "id": "todo_02_cron_backup",
            "title": "Schedule nightly automated MuseBackup push",
            "status": "pending",
            "priority": "medium",
            "context": "Ensure daily memories and todo progress are synced automatically without manual intervention.",
            "progress": "One-line export command validated via scripts/muse_sync.py.",
            "next_step": "Add nightly heartbeat trigger in HEARTBEAT.md.",
        },
        {
            "id": "todo_03_privacy_gate",
            "title": "Pre-push privacy & secret redaction gate",
            "status": "done",
            "priority": "high",
            "context": "Prevent accidental API keys or personal identifiers from entering public repositories.",
            "progress": "scripts/audit_privacy.py and sanitizer.py integrated into pipeline_verify.py.",
            "next_step": "Maintain allowlist only for synthetic test fixtures.",
        },
    ]
    (home / "todos" / "todos.json").write_text(json.dumps(todos, ensure_ascii=False, indent=2), encoding="utf-8")
    (home / "TODO.md").write_text("- [ ] Complete new Muse account verification\n- [ ] Enable nightly backup\n", encoding="utf-8")


def _capture_screenshots(base_url: str, token: str, out_dir: Path) -> list[str]:
    import urllib.request

    out_dir.mkdir(parents=True, exist_ok=True)
    captured: list[str] = []

    def _get(path: str):
        req = urllib.request.Request(f"{base_url}{path}", headers={"Authorization": f"Bearer {token}"})
        with urllib.request.urlopen(req, timeout=10) as r:
            return json.loads(r.read().decode("utf-8"))

    status = _get("/api/status")
    snaps = _get("/api/snapshots")
    todos = _get("/api/todos")
    boot = _get("/api/agent-bootstrap")
    preload = {
        "/api/status": status,
        "/api/snapshots": snaps,
        "/api/todos": todos,
        "/api/agent-bootstrap": boot,
    }
    if snaps.get("snapshots"):
        sid = snaps["snapshots"][0]["snapshot_id"]
        preload[f"/api/snapshots/{sid}/bundle"] = _get(f"/api/snapshots/{sid}/bundle")

    html_src = (ROOT / "web" / "index.html").read_text(encoding="utf-8")
    inject = f"<script>window.__MUSEBACKUP_PRELOAD__ = {json.dumps(preload, ensure_ascii=False)};</script>\n</head>"
    hydrated_html = html_src.replace("</head>", inject, 1)

    try:
        from selenium import webdriver
        from selenium.webdriver.chrome.options import Options
        from selenium.webdriver.chrome.service import Service

        with tempfile.TemporaryDirectory() as tmpdir:
            html_file = Path(tmpdir) / "console.html"
            html_file.write_text(hydrated_html, encoding="utf-8")
            file_url = f"file://{html_file}"

            opts = Options()
            opts.add_argument("--headless=new")
            opts.add_argument("--no-sandbox")
            opts.add_argument("--disable-gpu")
            opts.add_argument("--disable-dev-shm-usage")
            opts.add_argument("--hide-scrollbars")
            opts.add_argument("--window-size=1360,860")
            chrome_bin = shutil.which("chromium") or shutil.which("google-chrome")
            if chrome_bin:
                opts.binary_location = chrome_bin
            driver_bin = shutil.which("chromedriver") or "/usr/lib/chromium/chromedriver"
            service = Service(executable_path=driver_bin) if Path(driver_bin).exists() else Service()
            driver = webdriver.Chrome(service=service, options=opts)
            try:
                driver.set_window_size(1360, 860)
                driver.get(file_url)
                time.sleep(0.8)
                actions = [
                    ("01_dashboard_overview.png", None),
                    ("02_core_files_inspector.png", "switchTab('core')"),
                    ("03_todos_progress_board.png", "switchTab('todos')"),
                    ("04_agent_migration_modal.png", "switchTab('snapshots'); openMigrateModal()"),
                ]
                for fname, js in actions:
                    if js:
                        driver.execute_script(js)
                        time.sleep(0.4)
                    dest = out_dir / fname
                    driver.save_screenshot(str(dest))
                    if dest.exists() and dest.stat().st_size > 15000:
                        captured.append(fname)
            finally:
                driver.quit()
        return captured
    except Exception as exc:
        print(f"[warn] selenium screenshot failed: {exc}", file=sys.stderr)
        return captured


def main() -> int:
    report = {"stages": {}}

    # Stage 1: Privacy Audit
    s1 = subprocess.run([sys.executable, str(ROOT / "scripts" / "audit_privacy.py")], capture_output=True, text=True)
    report["stages"]["1_privacy_audit"] = {"ok": s1.returncode == 0, "output": json.loads(s1.stdout)}
    if s1.returncode != 0:
        print(json.dumps(report, ensure_ascii=False, indent=2))
        return 1

    # Stage 2: Unit & Integration Tests
    s2 = subprocess.run(
        [sys.executable, "-m", "unittest", "discover", "-s", str(ROOT / "tests"), "-v"],
        cwd=str(ROOT),
        capture_output=True,
        text=True,
    )
    report["stages"]["2_unit_tests"] = {"ok": s2.returncode == 0, "stderr_tail": s2.stderr.strip().splitlines()[-4:]}
    if s2.returncode != 0:
        print(s2.stderr)
        return 1

    # Stage 3 & 4: Live Server E2E Migration + Chromium Screenshots
    with tempfile.TemporaryDirectory() as tmp:
        troot = Path(tmp)
        old_home = troot / "old_muse_home"
        new_home = troot / "new_muse_home"
        vault_dir = troot / "vault"
        old_home.mkdir()
        new_home.mkdir()
        _seed_demo_muse_account(old_home)

        demo_token = "mb_pipeline_demo_token_001"
        cfg = load_config(host="127.0.0.1", port=0, vault=vault_dir, public_url="https://your-server.example.com/musebackup", token=demo_token)
        httpd = create_server(cfg)
        port = httpd.server_address[1]
        base = f"http://127.0.0.1:{port}"
        t = threading.Thread(target=httpd.serve_forever, daemon=True)
        t.start()
        time.sleep(0.3)
        try:
            sync = str(ROOT / "scripts" / "muse_sync.py")
            exp = subprocess.run(
                [sys.executable, sync, "export", "--server", base, "--token", demo_token, "--home", str(old_home), "--label", "muse-account-a", "--redact"],
                capture_output=True,
                text=True,
                check=True,
            )
            imp = subprocess.run(
                [sys.executable, sync, "import", "--server", base, "--token", demo_token, "--home", str(new_home), "--snapshot", "latest", "--mode", "merge"],
                capture_output=True,
                text=True,
                check=True,
            )
            ver = subprocess.run(
                [sys.executable, sync, "verify", "--server", base, "--token", demo_token, "--home", str(new_home), "--snapshot", "latest"],
                capture_output=True,
                text=True,
                check=True,
            )
            exp_j = json.loads(exp.stdout)
            imp_j = json.loads(imp.stdout)
            ver_j = json.loads(ver.stdout)
            report["stages"]["3_e2e_migration"] = {
                "ok": bool(exp_j.get("ok") and imp_j.get("ok") and ver_j.get("ok")),
                "snapshot_id": exp_j["manifest"]["snapshot_id"],
                "counts": exp_j["manifest"]["counts"],
                "redacted_count": exp_j["manifest"]["redaction_report"]["redacted_count"],
                "restored_files": imp_j["written_count"],
                "sha256_verified": f"{ver_j['passed']}/{ver_j['total']}",
                "todos_context_created": (new_home / "TODOS_CONTEXT.md").exists(),
            }

            shots = _capture_screenshots(base, demo_token, ROOT / "docs" / "screenshots")
            report["stages"]["4_screenshots"] = {"ok": len(shots) == 4, "captured": shots}
        finally:
            httpd.shutdown()
            httpd.server_close()

    # Stage 5: Final Privacy Gate
    s5 = subprocess.run([sys.executable, str(ROOT / "scripts" / "audit_privacy.py")], capture_output=True, text=True)
    report["stages"]["5_final_privacy_gate"] = {"ok": s5.returncode == 0, "output": json.loads(s5.stdout)}

    all_ok = all(st["ok"] for st in report["stages"].values())
    report["ok"] = all_ok
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if all_ok else 1


if __name__ == "__main__":
    sys.exit(main())
