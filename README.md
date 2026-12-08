# GreenMangaTL

[![License: GPL v3](https://img.shields.io/badge/License-GPLv3-green.svg)](./LICENSE)
[![FastAPI](https://img.shields.io/badge/FastAPI-OpenAPI%203.1-009688.svg)](/docs)
[![Python](https://img.shields.io/badge/Python-3.10%2B-blue.svg)](#)
[![Discord](https://img.shields.io/badge/Discord-Join%20Community-5865F2?logo=discord&logoColor=white)](https://discord.gg/2Kt2FFbpMg)

**GreenMangaTL** is a standalone REST API for computer vision, OCR, and translation of manga, manhwa, and manhua. It provides a modular image-processing pipeline, authenticated API access, and deployment options for a VPS, Pterodactyl, or Docker.

> Join our [Discord community](https://discord.gg/2Kt2FFbpMg) for support, updates, and discussions.

---

## Architecture at a glance

The diagram below gives an overview of GreenMangaTL's components and how a page moves through the system.

![GreenMangaTL architecture diagram](https://raw.githubusercontent.com/myzert/GreenMangaTL/refs/heads/main/.github/diagram/diagram.png)

### How the pipeline works

1. **Client and authentication** — A client (such as the web UI, a script, or another application) sends an image and processing options to the FastAPI REST API. Protected endpoints require a Bearer token or an `X-API-Key`.
2. **Image analysis** — The API validates the request and passes the page to the manga-image-translator processing engine. Computer-vision detectors locate text and speech bubbles; OCR extracts text and its regions. Reading order and coordinates are retained for downstream steps.
3. **Translation** — Extracted text is translated using the selected provider. Google Translate is the default; supported alternatives include Gemini, OpenAI/ChatGPT, DeepSeek, Groq, and compatible custom OpenAI or Ollama endpoints.
4. **Clean image generation** — The inpainter removes the original text from the page, producing a clean background image.
5. **Typesetting and results** — When enabled, translated text is rendered onto the clean image. The API can return the translated page, the clean inpainted page, and structured region/translation data as JSON. Individual pipeline endpoints can also be used when only detection, OCR, cleaning, or typesetting is needed.

The exact models and steps depend on the endpoint and options supplied. For example, `/api/v1/pages/clean` skips translation and returns a clean page, while `/api/v1/pages/analyze` runs the full translation workflow.

---

## Key features

- **REST API with OpenAPI 3.1** — Interactive Swagger UI at `/docs`, ReDoc at `/redoc`, and the OpenAPI schema at `/openapi.json`.
- **Headless backend** — Use the API with the included UI or connect your own client.
- **Full-page translation** — `POST /api/v1/pages/analyze` can return the translated image, clean inpainted image, and structured text boxes.
- **Modular computer-vision pipeline** — Bubble and text detection, multilingual OCR, and coordinates are available through dedicated endpoints. Detector options include RT-DETR-v2, CTD, and DBNet; OCR options include `48px`, `48px_ctc`, `mocr`, and `32px`.
- **Cleaning and re-typesetting** — Remove text without translating, or re-render edited translations and coordinates without running OCR again.
- **Multiple translation providers** — Google Translate is enabled by default. Gemini, ChatGPT/OpenAI, DeepSeek, Groq, and custom OpenAI-compatible/Ollama endpoints are also supported.
- **Authentication and status** — Username/password login, static API-key authentication, and authenticated status and server telemetry endpoints.
- **Batch processing** — Process multiple chapter pages through the batch OCR endpoints.

---

## Quick setup and deployment

### 1. VPS auto-setup (Ubuntu / Debian)

```bash
git clone https://github.com/myzert/GreenMangaTL.git
cd GreenMangaTL
bash setup.sh --service
```

Useful `setup.sh` options:

- `--non-interactive --password <YOUR_PASSWORD> --port 8081` — unattended setup.
- `--gpu` — install CUDA-enabled PyTorch and enable `MIT_USE_GPU=1`.
- `--no-rtdetr` — skip pre-downloading the RT-DETR-v2 model; CTD/DBNet remain available.
- `--service` — create and start the `greenmangatl.service` systemd unit.

Manage the service:

```bash
systemctl status greenmangatl
journalctl -u greenmangatl -f
```

### 2. Pterodactyl Panel

1. Go to **Admin Panel → Nests → Import Egg**.
2. Upload [`egg-greenmangatl.json`](./egg-greenmangatl.json).
3. Create a server using the **GreenMangaTL API** egg.
4. Configure the panel variables, such as `GM_USERNAME`, `GM_PASSWORD`, `GM_API_KEY`, `GM_DEFAULT_TRANSLATOR`, `TORCH_THREADS`, and `MIT_USE_GPU`.
5. Start the server. Pterodactyl runs `bash start.sh` and prints the API and Playground URLs.

### 3. Local setup (Linux / macOS / WSL)

```bash
git clone https://github.com/myzert/GreenMangaTL.git
cd GreenMangaTL
bash setup.sh
bash start.sh
```

Then open:

- **Swagger UI:** <http://localhost:8080/docs>
- **ReDoc:** <http://localhost:8080/redoc>
- **OpenAPI JSON:** <http://localhost:8080/openapi.json>

### 4. Docker Compose

```bash
cp web_api/.env.example web_api/.env
# Set GM_PASSWORD and GM_API_KEY in web_api/.env
docker compose up -d --build
```

---

## API usage examples

Examples below assume the API is running at `http://localhost:8080`. Replace the sample API key and credentials with your configured values. Protected endpoints require authentication.

### Authenticate with username and password

```bash
curl -X POST http://localhost:8080/api/v1/auth/login \
  -H "Content-Type: application/json" \
  -d '{"username":"admin","password":"<YOUR_PASSWORD>"}'
```

The login endpoint returns a 7-day Bearer token. Alternatively, pass `-H "X-API-Key: <GM_API_KEY>"` to protected endpoints. Keep real credentials and API keys private.

### Structured CV and OCR extraction (without translation)

```bash
curl -X POST http://localhost:8080/api/v1/cv/extract \
  -H "X-API-Key: <GM_API_KEY>" \
  -F "file=@page.jpg" \
  -F "bubble_detector=rtdetr_v2" \
  -F "ocr=48px" \
  -F "reading_order=manga"
```

### Full pipeline: translated page, clean page, and JSON

```bash
curl -X POST http://localhost:8080/api/v1/pages/analyze \
  -H "X-API-Key: <GM_API_KEY>" \
  -F "file=@page.jpg" \
  -F "translator=google" \
  -F "target_lang=IND" \
  -F "include_base64=true"
```

The response includes:

- `rendered_url` / `rendered_base64` — the page with translated text typeset onto it.
- `inpainted_url` / `inpainted_base64` — the clean page with the original text removed.
- `boxes` — text-region coordinates, original text, and translated text.

### Clean an image without translating

```bash
curl -X POST http://localhost:8080/api/v1/pages/clean \
  -H "X-API-Key: <GM_API_KEY>" \
  -F "file=@page.jpg" \
  --output clean_no_text.png
```

### Detect bubbles and coordinates only (RT-DETR-v2)

```bash
curl -X POST http://localhost:8080/api/v1/detect \
  -H "X-API-Key: <GM_API_KEY>" \
  -F "file=@page.jpg" \
  -F "detector=rtdetr_v2" \
  -F "reading_order=manga"
```

### Translate with an LLM provider

```bash
curl -X POST http://localhost:8080/api/v1/pages/analyze \
  -H "X-API-Key: <GM_API_KEY>" \
  -F "file=@page.jpg" \
  -F "translator=gemini" \
  -F "llm_model=gemini-2.0-flash" \
  -F "api_key=<YOUR_GEMINI_API_KEY>" \
  -F "target_lang=IND"
```

---

## Community and license

- **Discord:** <https://discord.gg/2Kt2FFbpMg>
- **License:** [GNU General Public License v3.0](./LICENSE)
