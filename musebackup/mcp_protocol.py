"""JSON-RPC 2.0 MCP server protocol for MuseBackup."""

from __future__ import annotations

import json
from typing import Any

from . import __version__
from .vault import MuseVault

MCP_TOOLS = [
    {
        "name": "muse_export_push",
        "description": "Push a full Muse account backup snapshot (core files SOUL/IDENTITY/USER/MEMORY/AGENTS/TOOLS, skills, memories, and todos with context/progress) to the MuseBackup server.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "source_label": {"type": "string", "description": "Label for the source Muse account (e.g. muse-primary)."},
                "redact_secrets": {"type": "boolean", "description": "If true, automatically redact detected API keys/tokens before storing."},
                "core_files": {"type": "array", "items": {"type": "object"}},
                "skills": {"type": "array", "items": {"type": "object"}},
                "memories": {"type": "array", "items": {"type": "object"}},
                "todos": {"type": "array", "items": {"type": "object"}},
                "todo_files": {"type": "array", "items": {"type": "object"}},
            },
        },
    },
    {
        "name": "muse_list_snapshots",
        "description": "List all Muse backup snapshots stored on the server with counts and SHA-256 digests.",
        "inputSchema": {"type": "object", "properties": {}},
    },
    {
        "name": "muse_get_restore_bundle",
        "description": "Fetch a complete Muse migration bundle (core files, skills, memories, todos with context & progress) to import into a new Muse account.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "snapshot_id": {"type": "string", "description": "Snapshot ID or 'latest'."},
            },
        },
    },
    {
        "name": "muse_search_vault",
        "description": "Search across backed-up Muse core files, skills, memories, and active todo context (supports Chinese and English).",
        "inputSchema": {
            "type": "object",
            "properties": {
                "query": {"type": "string"},
                "limit": {"type": "integer", "default": 10},
            },
            "required": ["query"],
        },
    },
    {
        "name": "muse_upsert_todo",
        "description": "Continuously sync an active todo item's context, progress, and next step to the MuseBackup server so work can be resumed on any new Muse account.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "id": {"type": "string"},
                "title": {"type": "string"},
                "status": {"type": "string", "enum": ["pending", "in_progress", "blocked", "done"]},
                "priority": {"type": "string", "enum": ["low", "medium", "high"]},
                "context": {"type": "string"},
                "progress": {"type": "string"},
                "next_step": {"type": "string"},
            },
            "required": ["title"],
        },
    },
]


class MCPHandler:
    def __init__(self, vault: MuseVault) -> None:
        self.vault = vault

    def handle_request(self, req: dict[str, Any]) -> dict[str, Any]:
        req_id = req.get("id")
        method = req.get("method", "")
        params = req.get("params") or {}

        if method == "initialize":
            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "result": {
                    "protocolVersion": "2024-11-05",
                    "capabilities": {"tools": {}},
                    "serverInfo": {"name": "musebackup", "version": __version__},
                },
            }

        if method == "tools/list":
            return {"jsonrpc": "2.0", "id": req_id, "result": {"tools": MCP_TOOLS}}

        if method == "tools/call":
            name = params.get("name", "")
            args = params.get("arguments") or {}
            try:
                out = self._dispatch_tool(name, args)
                return {
                    "jsonrpc": "2.0",
                    "id": req_id,
                    "result": {
                        "content": [{"type": "text", "text": json.dumps(out, ensure_ascii=False, indent=2)}],
                        "isError": False,
                    },
                }
            except Exception as exc:
                return {
                    "jsonrpc": "2.0",
                    "id": req_id,
                    "result": {
                        "content": [{"type": "text", "text": json.dumps({"ok": False, "error": str(exc)})}],
                        "isError": True,
                    },
                }

        return {
            "jsonrpc": "2.0",
            "id": req_id,
            "error": {"code": -32601, "message": f"Method not found: {method}"},
        }

    def _dispatch_tool(self, name: str, args: dict[str, Any]) -> Any:
        if name == "muse_export_push":
            return self.vault.save_snapshot(
                bundle=args,
                source_label=str(args.get("source_label") or "muse-agent"),
                redact_secrets=bool(args.get("redact_secrets", False)),
            )
        if name == "muse_list_snapshots":
            return {"ok": True, "snapshots": self.vault.list_snapshots()}
        if name == "muse_get_restore_bundle":
            snap_id = str(args.get("snapshot_id") or "latest")
            bundle = self.vault.get_bundle(snap_id)
            if not bundle:
                return {"ok": False, "error": f"Snapshot not found: {snap_id}"}
            return {"ok": True, "bundle": bundle}
        if name == "muse_search_vault":
            return {
                "ok": True,
                "results": self.vault.search(str(args.get("query", "")), limit=int(args.get("limit", 10))),
            }
        if name == "muse_upsert_todo":
            return {"ok": True, "todo": self.vault.upsert_todo(args)}
        raise ValueError(f"Unknown tool: {name}")
