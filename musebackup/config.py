"""Configuration and secure state/token management for MuseBackup."""

from __future__ import annotations

import json
import os
import secrets
from dataclasses import dataclass
from pathlib import Path

DEFAULT_PORT = 7332
CORE_FILE_NAMES = [
    "SOUL.md",
    "IDENTITY.md",
    "USER.md",
    "MEMORY.md",
    "AGENTS.md",
    "TOOLS.md",
    "HEARTBEAT.md",
]


@dataclass
class Config:
    host: str
    port: int
    vault_dir: Path
    public_url: str
    token: str
    base_dir: Path

    @property
    def db_path(self) -> Path:
        return self.vault_dir / ".musebackup.db"

    @property
    def snapshots_dir(self) -> Path:
        return self.vault_dir / "snapshots"

    @property
    def state_path(self) -> Path:
        return self.vault_dir / ".musebackup_state.json"


def _load_or_create_token(vault_dir: Path, explicit_token: str | None = None) -> str:
    if explicit_token:
        return explicit_token.strip()
    env_token = os.environ.get("MUSEBACKUP_TOKEN", "").strip()
    if env_token:
        return env_token

    vault_dir.mkdir(parents=True, exist_ok=True)
    state_path = vault_dir / ".musebackup_state.json"
    if state_path.exists():
        try:
            data = json.loads(state_path.read_text(encoding="utf-8"))
            if isinstance(data, dict) and data.get("token"):
                return str(data["token"])
        except Exception:
            pass

    token = "mb_" + secrets.token_hex(24)
    state_path.write_text(json.dumps({"token": token}, indent=2) + "\n", encoding="utf-8")
    try:
        os.chmod(state_path, 0o600)
    except OSError:
        pass
    return token


def load_config(
    host: str | None = None,
    port: int | None = None,
    vault: str | Path | None = None,
    public_url: str | None = None,
    token: str | None = None,
) -> Config:
    base_dir = Path(__file__).resolve().parent.parent
    resolved_host = host or os.environ.get("MUSEBACKUP_HOST", "0.0.0.0")
    resolved_port = int(port if port is not None else os.environ.get("MUSEBACKUP_PORT", DEFAULT_PORT))
    resolved_vault = Path(vault or os.environ.get("MUSEBACKUP_VAULT", str(base_dir / "vault"))).resolve()
    resolved_vault.mkdir(parents=True, exist_ok=True)
    (resolved_vault / "snapshots").mkdir(parents=True, exist_ok=True)

    resolved_public_url = (
        public_url
        or os.environ.get("MUSEBACKUP_PUBLIC_URL")
        or f"http://127.0.0.1:{resolved_port}"
    ).rstrip("/")
    resolved_token = _load_or_create_token(resolved_vault, explicit_token=token)

    return Config(
        host=resolved_host,
        port=resolved_port,
        vault_dir=resolved_vault,
        public_url=resolved_public_url,
        token=resolved_token,
        base_dir=base_dir,
    )
