# GreenMangaTL

[![License: GPL v3](https://img.shields.io/badge/License-GPLv3-green.svg)](./LICENSE)
[![FastAPI](https://img.shields.io/badge/FastAPI-OpenAPI%203.1-009688.svg)](/docs)
[![Python](https://img.shields.io/badge/Python-3.10%2B-blue.svg)](#)
[![Discord](https://img.shields.io/badge/Discord-Join%20Community-5865F2?logo=discord&logoColor=white)](https://discord.gg/2Kt2FFbpMg)

**GreenMangaTL** is a **Standalone Manga, Manhwa, and Manhua Computer Vision & Translation REST API** licensed under **GNU GPL-v3**. Designed to be fast, lightweight, password-protected, and deployable anywhere: **Ubuntu/Debian VPS** (`systemd`), **Pterodactyl Panel** (`egg-greenmangatl.json`), **Docker**, or **Local**.

> Join our Discord community for support, updates, and discussions: **https://discord.gg/2Kt2FFbpMg**

---

## Key Features

- **API-First + Built-in Test Playground UI (`/ui`)**:
  - Interactive Swagger UI (`/docs`), ReDoc (`/redoc`), and OpenAPI schema (`/openapi.json`).
  - Built-in Test UI/UX Playground at `/ui` to test authentication, CV detection, OCR, clean text-free output, full translation, and JSON responses right in your browser.
- **Dual Image Output + JSON (`rendered` + `clean/inpainted` + `boxes`)**:
  - `POST /api/v1/pages/analyze` returns **both** the **translated rendered image** (`rendered_url` / `rendered_base64`) and the **clean no-text inpainted image** (`inpainted_url` / `inpainted_base64`) alongside structured JSON bounding boxes, original text, and translated text.
  - `POST /api/v1/pages/clean` removes all text/bubbles and returns the clean no-text image directly (or JSON + boxes).
- **Modular Computer Vision Pipeline**:
  - **Bubble, Text & Coordinate Detector (`POST /api/v1/detect`)**: Supports **RT-DETR-v2** (`ogkalu/comic-text-and-bubble-detector`), **CTD** (Comic Text Detector), **DBNet** (`default`), `dbconvnext`, `craft`, and `paddle`, outputting `x, y, w, h`, `confidence`, `polygon`, and `reading_order` (`manga` / `webtoon`).
  - **OCR Only (`POST /api/v1/ocr`)**: Multilingual text extraction (`48px`, `48px_ctc`, `mocr`, `32px`) with bounding boxes.
  - **Fast Re-Typesetting (`POST /api/v1/pages/{page_id}/typeset`)**: Re-render edited coordinates, fonts, or translations onto the clean image without re-running OCR.
  - **Batch Text Translation (`POST /api/v1/translate/text`)**: Standalone batch text translation endpoint.
- **Google Translate Default + Fixed LLM Translators**:
  - **Google Translate (`google`)** is enabled by default with zero API key setup.
  - Supports **Gemini**, **ChatGPT/OpenAI**, **DeepSeek**, **Groq**, and **Custom OpenAI / Ollama** with per-request `api_key`, `llm_model`, and `api_base` runtime overrides.
- **Full Password & API Key Security**:
  - `POST /api/v1/auth/login` exchanges username & password for a 7-day Bearer token.
  - Static `X-API-Key` header support for bots, scrapers, and external backends.

---

## Quick Setup & Deployment

### 1. VPS Auto-Setup (Ubuntu / Debian)
```bash
git clone https://github.com/myzert/GreenMangaTL.git
cd GreenMangaTL
bash setup.sh --service
```
Useful `setup.sh` flags:
- `--non-interactive --password <YOUR_PASSWORD> --port 8081` — Unattended setup.
- `--gpu` — Install CUDA PyTorch and enable `MIT_USE_GPU=1`.
- `--no-rtdetr` — Skip pre-downloading the RT-DETR-v2 model (CTD/DBNet remain available).
- `--service` — Create and start the `greenmangatl.service` systemd unit.

Manage the service:
```bash
systemctl status greenmangatl
journalctl -u greenmangatl -f
```

### 2. Pterodactyl Panel
1. Go to **Admin Panel → Nests → Import Egg**.
2. Upload [`egg-greenmangatl.json`](./egg-greenmangatl.json).
3. Create a new server using the **GreenMangaTL API** egg.
4. Configure panel variables (`GM_USERNAME`, `GM_PASSWORD`, `GM_API_KEY`, `GM_DEFAULT_TRANSLATOR`, `TORCH_THREADS`, `MIT_USE_GPU`).
5. Start the server — Pterodactyl runs `bash start.sh` and prints the Minecraft-style startup banner with OpenAPI & Playground URLs.

### 3. Local Setup (Linux / macOS / WSL)
```bash
git clone https://github.com/myzert/GreenMangaTL.git
cd GreenMangaTL
bash setup.sh
bash start.sh
```
Then open:
- **Test UI Playground**: `http://localhost:8080/ui`
- **Live Server Status**: `http://localhost:8080/status` (real-time SSE telemetry, CPU/RAM/Disk, batch queue & activity logs)
- **Swagger OpenAPI Docs**: `http://localhost:8080/docs`
- **ReDoc**: `http://localhost:8080/redoc`

### 4. Docker Compose
```bash
cp web_api/.env.example web_api/.env
# Edit GM_PASSWORD and GM_API_KEY in web_api/.env
docker compose up -d --build
```

---

## API Usage Examples

### Authenticate (Password Login)
```bash
curl -X POST http://localhost:8080/api/v1/auth/login \
  -H "Content-Type: application/json" \
  -d '{"username":"admin","password":"admin"}'
```
Or pass `-H "X-API-Key: <GM_API_KEY>"` on any protected endpoint.

### Structured CV + OCR Extraction (No Translation, Polygons + Normalized Coords)
```bash
curl -X POST http://localhost:8080/api/v1/cv/extract \
  -H "X-API-Key: gmtl_live_change_me" \
  -F "file=@page.jpg" \
  -F "bubble_detector=rtdetr_v2" \
  -F "ocr=48px" \
  -F "reading_order=manga"
```

### Full Pipeline: 2 Output Images (Translated + Clean No-Text) + JSON
```bash
curl -X POST http://localhost:8080/api/v1/pages/analyze \
  -H "X-API-Key: gmtl_live_change_me" \
  -F "file=@page.jpg" \
  -F "translator=google" \
  -F "target_lang=IND" \
  -F "include_base64=true"
```
Response includes:
- `rendered_url` & `rendered_base64` — Translated manga page
- `inpainted_url` & `inpainted_base64` — Clean manga page (no text)
- `boxes` — Coordinates, original text, and translated text

### Clean Image Only (Remove Text)
```bash
curl -X POST http://localhost:8080/api/v1/pages/clean \
  -H "X-API-Key: gmtl_live_change_me" \
  -F "file=@page.jpg" \
  --output clean_no_text.png
```

### CV Bubble & Coordinate Detection Only (RT-DETR-v2)
```bash
curl -X POST http://localhost:8080/api/v1/detect \
  -H "X-API-Key: gmtl_live_change_me" \
  -F "file=@page.jpg" \
  -F "detector=rtdetr_v2" \
  -F "reading_order=manga"
```

### LLM Translation (Gemini / OpenAI / DeepSeek / Groq)
```bash
curl -X POST http://localhost:8080/api/v1/pages/analyze \
  -H "X-API-Key: gmtl_live_change_me" \
  -F "file=@page.jpg" \
  -F "translator=gemini" \
  -F "llm_model=gemini-2.0-flash" \
  -F "api_key=YOUR_GEMINI_API_KEY" \
  -F "target_lang=IND"
```

---

## Community & License
- **Discord**: https://discord.gg/2Kt2FFbpMg
- **License**: **GNU General Public License v3.0 (GPL-v3)** — see [`LICENSE`](./LICENSE).
