#!/usr/bin/env bash
set -euo pipefail

# MuseBackup — Server-Side One-Click Installer (Docker or Python 3.10+)
# Zero external Python dependencies. Server-side only.

REPO_URL="${MUSEBACKUP_REPO_URL:-https://github.com/zqingdut/musebackup.git}"
INSTALL_DIR="${MUSEBACKUP_DIR:-$HOME/musebackup}"
PORT="${MUSEBACKUP_PORT:-7332}"
PUBLIC_URL="${MUSEBACKUP_PUBLIC_URL:-http://127.0.0.1:${PORT}}"

echo "[MuseBackup] Installing into: ${INSTALL_DIR} (port ${PORT})"

if [ -d "${INSTALL_DIR}/.git" ]; then
  echo "[MuseBackup] Updating existing checkout..."
  git -C "${INSTALL_DIR}" pull --ff-only
elif [ -f "./musebackup.py" ]; then
  INSTALL_DIR="$(pwd)"
  echo "[MuseBackup] Using current directory: ${INSTALL_DIR}"
else
  git clone --depth 1 "${REPO_URL}" "${INSTALL_DIR}"
fi

cd "${INSTALL_DIR}"
mkdir -p vault

if command -v docker >/dev/null 2>&1 && docker compose version >/dev/null 2>&1; then
  echo "[MuseBackup] Starting via Docker Compose..."
  MUSEBACKUP_PORT="${PORT}" MUSEBACKUP_PUBLIC_URL="${PUBLIC_URL}" docker compose up -d --build
  sleep 2
  curl -fsS "http://127.0.0.1:${PORT}/health" && echo ""
  echo "[MuseBackup] Running in Docker! Token stored in: ${INSTALL_DIR}/vault/.musebackup_state.json"
else
  echo "[MuseBackup] Docker Compose not found; starting with Python 3..."
  python3 --version
  nohup python3 musebackup.py serve --host 0.0.0.0 --port "${PORT}" --vault "${INSTALL_DIR}/vault" > "${INSTALL_DIR}/vault/server.log" 2>&1 &
  sleep 2
  curl -fsS "http://127.0.0.1:${PORT}/health" && echo ""
  echo "[MuseBackup] Running with Python! Token stored in: ${INSTALL_DIR}/vault/.musebackup_state.json"
fi

echo "[MuseBackup] Console: ${PUBLIC_URL}/"
echo "[MuseBackup] MCP URL: ${PUBLIC_URL}/mcp"
