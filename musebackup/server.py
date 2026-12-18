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


def _build_agent_bootstrap(public_url: str) -> dict[str, str]:
    base = public_url.rstrip("/")
    export_prompt = (
        f"Download and run the MuseBackup sync client to back up my current Muse account "
        f"(SOUL.md, IDENTITY.md, USER.md, MEMORY.md, AGENTS.md, TOOLS.md, skills/, memory/, dreams/, and active todos/progress):\n\n"
        f"```bash\n"
        f"curl -fsSL {base}/scripts/muse_sync.py -o /tmp/muse_sync.py\n"
        f"python3 /tmp/muse_sync.py export --server {base} --token YOUR_MUSEBACKUP_TOKEN --home ~ --label muse-primary --redact\n"
        f"```"
    )
    import_prompt = (
        f"Restore my previous Muse account snapshot (core files, skills, memories, and active todos/progress) into this new Muse account:\n\n"
        f"```bash\n"
        f"curl -fsSL {base}/scripts/muse_sync.py -o /tmp/muse_sync.py\n"
        f"python3 /tmp/muse_sync.py import --server {base} --token YOUR_MUSEBACKUP_TOKEN --home ~ --snapshot latest --mode merge\n"
        f"python3 /tmp/muse_sync.py verify --server {base} --token YOUR_MUSEBACKUP_TOKEN --home ~ --snapshot latest\n"
        f"```\n\n"
        f"After verification passes, read ~/TODOS_CONTEXT.md and summarize my active tasks so we can continue right where we left off."
    )
    return {
        "server_url": base,
        "mcp_url": f"{base}/mcp",
        "sync_script_url": f"{base}/scripts/muse_sync.py",
        "export_prompt": export_prompt,
        "import_prompt": import_prompt,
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
