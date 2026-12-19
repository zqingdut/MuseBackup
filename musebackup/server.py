"""Zero-dependency HTTP server for MuseBackup (REST API + MCP + Web Console + Agent Bootstrap)."""

from __future__ import annotations

import hmac
import json
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

from . import __version__
from .config import Config
from .mcp_protocol import MCPHandler
from .vault import MuseVault


def _build_agent_bootstrap(public_url: str) -> dict[str, Any]:
    base = public_url.rstrip("/")
    tok = "YOUR_MUSEBACKUP_TOKEN"

    export_en = (
        "Back up my entire current Muse account for safe migration:\n\n"
        "1. First, summarize all active/in-progress tasks (title, context, current progress, next step) and merge them into ~/todos/todos.json so nothing in conversation memory is lost.\n"
        "2. Run this single command to export core files (SOUL/IDENTITY/USER/MEMORY/AGENTS/TOOLS/HEARTBEAT), custom skills, memories, and todos with automatic secret redaction:\n\n"
        f"curl -fsSL {base}/scripts/muse_sync.py -o /tmp/muse_sync.py && python3 /tmp/muse_sync.py export --server {base} --token {tok} --home ~ --label muse-primary --redact\n\n"
        "3. Reply with a short backup receipt: snapshot_id, file counts per category, and how many secrets were redacted."
    )
    import_en = (
        "Restore my backed-up Muse account into this new Muse account:\n\n"
        "1. Run this single command to pull the latest snapshot, safely back up any pre-existing files, and verify SHA-256 checksums:\n\n"
        f"curl -fsSL {base}/scripts/muse_sync.py -o /tmp/muse_sync.py && python3 /tmp/muse_sync.py import --server {base} --token {tok} --home ~ --snapshot latest --mode merge && python3 /tmp/muse_sync.py verify --server {base} --token {tok} --home ~ --snapshot latest\n\n"
        "2. Once verification passes, immediately read ~/SOUL.md, ~/USER.md, ~/MEMORY.md, ~/AGENTS.md, and ~/TODOS_CONTEXT.md.\n"
        "3. Greet me in your restored persona and summarize my active tasks and next steps so we can pick up right where we left off."
    )
    heartbeat_en = (
        "Add a daily anti-ban backup routine to ~/HEARTBEAT.md so my Muse workspace is backed up every day automatically:\n"
        f"Run: curl -fsSL {base}/scripts/muse_sync.py -o /tmp/muse_sync.py && python3 /tmp/muse_sync.py export --server {base} --token {tok} --home ~ --label muse-daily --redact"
    )

    export_zh = (
        "请帮我把当前 Muse 账号做一次完整迁移备份：\n\n"
        "1. 先把我们最近进行中的待办事项（包含任务标题、背景上下文、当前进展、下一步动作）整理并合并写入 ~/todos/todos.json（不要丢失旧记录）。\n"
        "2. 执行下面这条命令，自动打包核心文件（SOUL/IDENTITY/USER/MEMORY/AGENTS/TOOLS/HEARTBEAT）、自定义 skills、历史记忆和待办进展，并在上传前自动脱敏密钥：\n\n"
        f"curl -fsSL {base}/scripts/muse_sync.py -o /tmp/muse_sync.py && python3 /tmp/muse_sync.py export --server {base} --token {tok} --home ~ --label muse-primary --redact\n\n"
        "3. 完成后只给我看一张简短回执：快照 ID、各类文件备份数量、以及脱敏了多少处敏感信息。"
    )
    import_zh = (
        "请把我之前备份的 Muse 账号完整恢复到这个新号：\n\n"
        "1. 执行下面这条命令，拉取最新快照并做逐文件 SHA-256 校验（覆盖前会自动备份当前原有文件）：\n\n"
        f"curl -fsSL {base}/scripts/muse_sync.py -o /tmp/muse_sync.py && python3 /tmp/muse_sync.py import --server {base} --token {tok} --home ~ --snapshot latest --mode merge && python3 /tmp/muse_sync.py verify --server {base} --token {tok} --home ~ --snapshot latest\n\n"
        "2. 确认校验全部通过后，立刻读取 ~/SOUL.md、~/USER.md、~/MEMORY.md、~/AGENTS.md 和 ~/TODOS_CONTEXT.md。\n"
        "3. 按照你恢复后的角色风格跟我打个招呼，并列出当前未完成的待办和下一步动作，我们直接接着干活。"
    )
    heartbeat_zh = (
        "请在 ~/HEARTBEAT.md 里新增一条每日自动备份任务，防止账号突发异常丢失记忆和待办：\n"
        f"每天执行：curl -fsSL {base}/scripts/muse_sync.py -o /tmp/muse_sync.py && python3 /tmp/muse_sync.py export --server {base} --token {tok} --home ~ --label muse-daily --redact"
    )

    return {
        "server_url": base,
        "mcp_url": f"{base}/mcp",
        "sync_script_url": f"{base}/scripts/muse_sync.py",
        "export_prompt": export_en,
        "import_prompt": import_en,
        "heartbeat_prompt": heartbeat_en,
        "prompts": {
            "zh": {"export": export_zh, "import": import_zh, "heartbeat": heartbeat_zh},
            "en": {"export": export_en, "import": import_en, "heartbeat": heartbeat_en},
        },
    }


def make_handler(config: Config, vault: MuseVault, mcp: MCPHandler):
    web_index = config.base_dir / "web" / "index.html"
    sync_script = config.base_dir / "scripts" / "muse_sync.py"

    class MuseBackupHandler(BaseHTTPRequestHandler):
        server_version = f"MuseBackup/{__version__}"

        def log_message(self, fmt: str, *args: Any) -> None:
            return  # Keep server output clean

        def _send_json(self, status: int, payload: Any) -> None:
            body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Access-Control-Allow-Origin", "*")
            self.send_header("Access-Control-Allow-Headers", "Authorization, Content-Type, Accept")
            self.send_header("Access-Control-Allow-Methods", "GET, POST, PATCH, DELETE, OPTIONS")
            self.end_headers()
            self.wfile.write(body)

        def _send_bytes(self, status: int, data: bytes, content_type: str, extra_headers: dict[str, str] | None = None) -> None:
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Access-Control-Allow-Origin", "*")
            if extra_headers:
                for k, v in extra_headers.items():
                    self.send_header(k, v)
            self.end_headers()
            self.wfile.write(data)

        def _read_json(self) -> dict[str, Any]:
            length = int(self.headers.get("Content-Length", "0") or "0")
            raw = self.rfile.read(length) if length > 0 else b"{}"
            return json.loads(raw.decode("utf-8"))

        def _check_auth(self) -> bool:
            auth = self.headers.get("Authorization", "")
            if auth.startswith("Bearer "):
                candidate = auth[7:].strip()
                if hmac.compare_digest(candidate, config.token):
                    return True
            self._send_json(401, {"ok": False, "error": "Unauthorized. Provide Bearer token."})
            return False

        def do_OPTIONS(self) -> None:
            self.send_response(204)
            self.send_header("Access-Control-Allow-Origin", "*")
            self.send_header("Access-Control-Allow-Headers", "Authorization, Content-Type, Accept")
            self.send_header("Access-Control-Allow-Methods", "GET, POST, PATCH, DELETE, OPTIONS")
            self.end_headers()

        def do_GET(self) -> None:
            parsed = urllib.parse.urlparse(self.path)
            path = parsed.path.rstrip("/") or "/"
            qs = urllib.parse.parse_qs(parsed.query)

            if path == "/health":
                self._send_json(200, {"ok": True, "service": "musebackup", "version": __version__})
                return

            if path == "/" or path == "/index.html":
                if web_index.exists():
                    self._send_bytes(200, web_index.read_bytes(), "text/html; charset=utf-8")
                else:
                    self._send_json(404, {"ok": False, "error": "Web console not found"})
                return

            if path == "/scripts/muse_sync.py":
                if sync_script.exists():
                    self._send_bytes(200, sync_script.read_bytes(), "text/x-python; charset=utf-8")
                else:
                    self._send_json(404, {"ok": False, "error": "Sync script not found"})
                return

            if not self._check_auth():
                return

            if path == "/api/status":
                status = vault.get_status()
                status["version"] = __version__
                status["public_url"] = config.public_url
                self._send_json(200, status)
                return

            if path == "/api/agent-bootstrap":
                self._send_json(200, {"ok": True, **_build_agent_bootstrap(config.public_url)})
                return

            if path == "/api/snapshots":
                self._send_json(200, {"ok": True, "snapshots": vault.list_snapshots()})
                return

            if path.startswith("/api/snapshots/"):
                rest = path[len("/api/snapshots/"):]
                if rest.endswith("/bundle"):
                    snap_id = rest[:-len("/bundle")].strip("/")
                    bundle = vault.get_bundle(snap_id)
                    if not bundle:
                        self._send_json(404, {"ok": False, "error": "Snapshot not found"})
                        return
                    self._send_json(200, {"ok": True, "bundle": bundle})
                    return
                if rest.endswith("/download.tar.gz"):
                    snap_id = rest[:-len("/download.tar.gz")].strip("/")
                    tar_bytes = vault.build_tar_gz(snap_id)
                    if not tar_bytes:
                        self._send_json(404, {"ok": False, "error": "Snapshot not found"})
                        return
                    self._send_bytes(
                        200,
                        tar_bytes,
                        "application/gzip",
                        {"Content-Disposition": f'attachment; filename="{snap_id}.tar.gz"'},
                    )
                    return
                snap_id = rest.strip("/")
                bundle = vault.get_bundle(snap_id)
                if not bundle:
                    self._send_json(404, {"ok": False, "error": "Snapshot not found"})
                    return
                self._send_json(200, {"ok": True, "bundle": bundle})
                return

            if path == "/api/todos":
                self._send_json(200, {"ok": True, "todos": vault.list_todos()})
                return

            if path == "/api/search":
                q = (qs.get("q") or [""])[0]
                limit = int((qs.get("limit") or ["20"])[0])
                self._send_json(200, {"ok": True, "query": q, "results": vault.search(q, limit=limit)})
                return

            self._send_json(404, {"ok": False, "error": f"Not found: {path}"})

        def do_POST(self) -> None:
            parsed = urllib.parse.urlparse(self.path)
            path = parsed.path.rstrip("/") or "/"

            if not self._check_auth():
                return

            try:
                body = self._read_json()
            except Exception as exc:
                self._send_json(400, {"ok": False, "error": f"Invalid JSON: {exc}"})
                return

            if path == "/mcp":
                resp = mcp.handle_request(body)
                self._send_json(200, resp)
                return

            if path == "/api/snapshots/upload":
                manifest = vault.save_snapshot(
                    bundle=body,
                    source_label=str(body.get("source_label") or "muse-account"),
                    redact_secrets=bool(body.get("redact_secrets", False)),
                    sync_todos=bool(body.get("sync_todos", True)),
                )
                self._send_json(201, {"ok": True, "manifest": manifest})
                return

            if path == "/api/todos":
                todo = vault.upsert_todo(body)
                self._send_json(201, {"ok": True, "todo": todo})
                return

            if path.startswith("/api/snapshots/") and "/diff/" in path:
                parts = path[len("/api/snapshots/"):].split("/diff/")
                if len(parts) == 2:
                    diff = vault.diff_snapshots(parts[0], parts[1])
                    if diff is None:
                        self._send_json(404, {"ok": False, "error": "One or both snapshots not found"})
                        return
                    self._send_json(200, {"ok": True, "diff": diff})
                    return

            self._send_json(404, {"ok": False, "error": f"Not found: {path}"})

        def do_DELETE(self) -> None:
            parsed = urllib.parse.urlparse(self.path)
            path = parsed.path.rstrip("/") or "/"
            if not self._check_auth():
                return
            if path.startswith("/api/snapshots/"):
                snap_id = path[len("/api/snapshots/"):].strip("/")
                ok = vault.delete_snapshot(snap_id)
                self._send_json(200 if ok else 404, {"ok": ok, "snapshot_id": snap_id})
                return
            self._send_json(404, {"ok": False, "error": f"Not found: {path}"})

    return MuseBackupHandler


def create_server(config: Config) -> ThreadingHTTPServer:
    vault = MuseVault(config)
    mcp = MCPHandler(vault)
    handler = make_handler(config, vault, mcp)
    return ThreadingHTTPServer((config.host, config.port), handler)


def run_server(config: Config) -> None:
    httpd = create_server(config)
    print(f"[MuseBackup v{__version__}] Listening on http://{config.host}:{config.port}", flush=True)
    print(f"[MuseBackup] Vault: {config.vault_dir}", flush=True)
    print(f"[MuseBackup] State/Token file: {config.state_path}", flush=True)
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        httpd.server_close()
