#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$ROOT_DIR"

# Auto-create .env from template on first boot (Minecraft/Pterodactyl style)
if [[ ! -f "$ROOT_DIR/web_api/.env" && -f "$ROOT_DIR/web_api/.env.example" ]]; then
  cp "$ROOT_DIR/web_api/.env.example" "$ROOT_DIR/web_api/.env"
  echo "[GreenMangaTL] Created web_api/.env from .env.example (please set GM_PASSWORD & GM_API_KEY)."
fi

# Load web_api/.env if present
if [[ -f "$ROOT_DIR/web_api/.env" ]]; then
  set -a
  # shellcheck disable=SC1091
  source "$ROOT_DIR/web_api/.env"
  set +a
fi

# Prefer local virtualenv if present
PYTHON_BIN="python3"
if [[ -x "$ROOT_DIR/.venv/bin/python" ]]; then
  PYTHON_BIN="$ROOT_DIR/.venv/bin/python"
elif [[ -x "$ROOT_DIR/venv/bin/python" ]]; then
  PYTHON_BIN="$ROOT_DIR/venv/bin/python"
fi

HOST="${GM_HOST:-0.0.0.0}"
PORT="${GM_PORT:-${SERVER_PORT:-8080}}"
export MIT_ROOT="${MIT_ROOT:-$ROOT_DIR/manga-image-translator}"

echo "[GreenMangaTL] Starting API Server on ${HOST}:${PORT} ..."
exec "$PYTHON_BIN" -m uvicorn app:app \
  --app-dir "$ROOT_DIR/web_api" \
  --host "$HOST" \
  --port "$PORT" \
  --workers 1
