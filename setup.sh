#!/usr/bin/env bash
set -euo pipefail

# ============================================================
# GreenMangaTL (GPL-v3) Auto-Setup Script (VPS & Local)
# ============================================================

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$ROOT_DIR"

NON_INTERACTIVE=0
INSTALL_SERVICE=0
DOWNLOAD_RTDETR=1
GM_PORT="${GM_PORT:-8080}"
GM_USERNAME="${GM_USERNAME:-admin}"
GM_PASSWORD="${GM_PASSWORD:-}"
TORCH_THREADS="${TORCH_THREADS:-$(nproc 2>/dev/null || echo 4)}"
MIT_USE_GPU="${MIT_USE_GPU:-0}"

while [[ $# -gt 0 ]]; do
  case "$1" in
    --non-interactive|-y) NON_INTERACTIVE=1; shift ;;
    --service) INSTALL_SERVICE=1; shift ;;
    --no-rtdetr) DOWNLOAD_RTDETR=0; shift ;;
    --port) GM_PORT="$2"; shift 2 ;;
    --username) GM_USERNAME="$2"; shift 2 ;;
    --password) GM_PASSWORD="$2"; shift 2 ;;
    --gpu) MIT_USE_GPU=1; shift ;;
    *) echo "Unknown option: $1"; exit 1 ;;
  esac
done

echo "============================================================"
echo "  GreenMangaTL Auto-Setup (GPL-v3)"
echo "  Directory : $ROOT_DIR"
echo "  CPU Cores : $TORCH_THREADS"
echo "============================================================"

# 1. Install OS dependencies on Debian/Ubuntu if root
if command -v apt-get >/dev/null 2>&1 && [[ "$(id -u)" -eq 0 ]]; then
  echo "[1/5] Installing system dependencies..."
  export DEBIAN_FRONTEND=noninteractive
  apt-get update -qq
  apt-get install -y -qq python3 python3-venv python3-pip git curl libgl1 libglib2.0-0 libsm6 libxext6 libxrender1 ffmpeg
else
  echo "[1/5] Skipping apt-get (not root or non-Debian OS)."
fi

# 2. Ensure manga-image-translator engine is present
if [[ ! -d "$ROOT_DIR/manga-image-translator/manga_translator" ]]; then
  echo "[2/5] Cloning manga-image-translator core engine..."
  git clone --depth 1 https://github.com/zyddnys/manga-image-translator.git "$ROOT_DIR/manga-image-translator"
fi

# 3. Create Python virtualenv
echo "[3/5] Setting up Python virtual environment (.venv)..."
if [[ ! -d "$ROOT_DIR/.venv" ]]; then
  python3 -m venv "$ROOT_DIR/.venv"
fi
PIP="$ROOT_DIR/.venv/bin/pip"
PY="$ROOT_DIR/.venv/bin/python"
"$PIP" install --upgrade pip wheel setuptools -q

# 3. Install PyTorch + dependencies
echo "[3/5] Installing PyTorch & API dependencies..."
if [[ "$MIT_USE_GPU" == "1" ]]; then
  "$PIP" install torch torchvision --index-url https://download.pytorch.org/whl/cu121 -q || "$PIP" install torch torchvision -q
else
  "$PIP" install torch torchvision --index-url https://download.pytorch.org/whl/cpu -q || "$PIP" install torch torchvision -q
fi

if [[ -f "$ROOT_DIR/manga-image-translator/requirements.txt" ]]; then
  "$PIP" install -r "$ROOT_DIR/manga-image-translator/requirements.txt" -q || true
fi
"$PIP" install -r "$ROOT_DIR/web_api/requirements.txt" -q

# 4. Generate .env
echo "[4/5] Configuring web_api/.env..."
if [[ "$NON_INTERACTIVE" -eq 0 && -z "$GM_PASSWORD" ]]; then
  read -r -p "Enter API Admin Password [default: greenmangatl]: " INPUT_PW || true
  GM_PASSWORD="${INPUT_PW:-greenmangatl}"
elif [[ -z "$GM_PASSWORD" ]]; then
  GM_PASSWORD="greenmangatl"
fi

API_KEY_GEN="gmtl_$(openssl rand -hex 16 2>/dev/null || "$PY" -c 'import secrets; print(secrets.token_hex(16))')"
SESSION_GEN="$(openssl rand -hex 32 2>/dev/null || "$PY" -c 'import secrets; print(secrets.token_hex(32))')"

cat > "$ROOT_DIR/web_api/.env" <<EOF
GM_HOST=0.0.0.0
GM_PORT=${GM_PORT}
GM_CORS_ORIGINS=*
GM_AUTH_ENABLED=true
GM_USERNAME=${GM_USERNAME}
GM_PASSWORD=${GM_PASSWORD}
GM_API_KEY=${API_KEY_GEN}
GM_SESSION_SECRET=${SESSION_GEN}
TORCH_THREADS=${TORCH_THREADS}
MIT_USE_GPU=${MIT_USE_GPU}
MIT_ROOT=${ROOT_DIR}/manga-image-translator
GM_DEFAULT_DETECTOR=default
GM_DEFAULT_OCR=48px
GM_DEFAULT_INPAINTER=lama_large
GM_DEFAULT_TRANSLATOR=google
GM_RTDETR_MODEL=ogkalu/comic-text-and-bubble-detector
OPENAI_MODEL=gpt-4o-mini
GEMINI_MODEL=gemini-2.0-flash
EOF

# 5. Optional RT-DETR-v2 pre-download
if [[ "$DOWNLOAD_RTDETR" -eq 1 ]]; then
  echo "[5/5] Pre-downloading RT-DETR-v2 (ogkalu/comic-text-and-bubble-detector)..."
  "$PY" -c "
from transformers import AutoImageProcessor, AutoModelForObjectDetection
AutoImageProcessor.from_pretrained('ogkalu/comic-text-and-bubble-detector')
AutoModelForObjectDetection.from_pretrained('ogkalu/comic-text-and-bubble-detector')
print('RT-DETR-v2 cached successfully!')
" || echo "[WARN] RT-DETR-v2 download skipped/failed; CTD/DBNet remains available."
else
  echo "[5/5] Skipping RT-DETR-v2 pre-download (--no-rtdetr)."
fi

chmod +x "$ROOT_DIR/start.sh" "$ROOT_DIR/setup.sh"

# Optional systemd service
if [[ "$INSTALL_SERVICE" -eq 1 && "$(id -u)" -eq 0 && -d /etc/systemd/system ]]; then
  cat > /etc/systemd/system/greenmangatl.service <<EOF
[Unit]
Description=GreenMangaTL REST API (GPL-v3)
After=network.target

[Service]
Type=simple
WorkingDirectory=${ROOT_DIR}
ExecStart=/bin/bash ${ROOT_DIR}/start.sh
Restart=always
RestartSec=5
Environment=PYTHONUNBUFFERED=1

[Install]
WantedBy=multi-user.target
EOF
  systemctl daemon-reload
  systemctl enable greenmangatl.service
  systemctl restart greenmangatl.service
  echo "[systemd] greenmangatl.service enabled and started!"
fi

echo ""
echo "============================================================"
echo "  GreenMangaTL Setup Complete!"
echo "  Username : ${GM_USERNAME}"
echo "  Password : ${GM_PASSWORD}"
echo "  API Key  : ${API_KEY_GEN}"
echo "  Start    : bash ${ROOT_DIR}/start.sh"
echo "  OpenAPI  : http://localhost:${GM_PORT}/docs"
echo "============================================================"
