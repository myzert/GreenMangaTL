# GreenMangaTL

[![License: GPL v3](https://img.shields.io/badge/License-GPLv3-green.svg)](./LICENSE)
[![FastAPI](https://img.shields.io/badge/FastAPI-OpenAPI%203.1-009688.svg)](/docs)
[![Python](https://img.shields.io/badge/Python-3.10%2B-blue.svg)](#)

**GreenMangaTL** adalah **Standalone Manga/Manhwa/Manhua Computer Vision & Translation REST API** berlisensi **GNU GPL-v3** yang dirancang agar ringan, cepat, aman (dilindungi Password & API Key), dan **bisa di-deploy di mana saja**: VPS Ubuntu/Debian (`systemd`), **Pterodactyl Panel** (`egg-greenmangatl.json`), **Docker**, maupun **Local**.

---

## Fitur Utama

- **API-Only & OpenAPI 3.1**: Swagger UI (`/docs`), ReDoc (`/redoc`), dan skema `/openapi.json` siap pakai.
- **Pipeline Computer Vision Modular**:
  - **Bubble, Text & Coordinate Detector (`/api/v1/detect`)**: Mendukung **RT-DETR-v2** (`ogkalu/comic-text-and-bubble-detector`), **CTD** (Comic Text Detector), **DBNet** (`default`), `dbconvnext`, `craft`, dan `paddle`, lengkap dengan `x, y, w, h`, `confidence`, `polygon`, dan `reading_order` (`manga` / `webtoon`).
  - **OCR Only (`/api/v1/ocr`)**: Ekstraksi teks Jepang, Korea, China, dan Inggris (`48px`, `48px_ctc`, `mocr`, `32px`) beserta koordinat bounding box.
  - **Full Translation & Typesetting (`/api/v1/pages/analyze` & `/api/v1/pages/translate`)**: Deteksi + OCR + Translasi + Inpainting (`lama_large` / `lama_mpe`) + Auto-Typesetting.
  - **Re-Typeset Cepat (`/api/v1/pages/{page_id}/typeset`)**: Render ulang koordinat/teks tanpa mengulang OCR.
  - **Batch Text Translation (`/api/v1/translate/text`)**: Terjemahkan list teks langsung via Google Translate atau LLM.
- **Google Translate Default + LLM Translator Fixed**:
  - Default menggunakan **Google Translate** (`google`) tanpa perlu API key tambahan.
  - Mendukung LLM (`gemini`, `chatgpt`, `chatgpt_2stage`, `deepseek`, `groq`, `custom_openai`, `api_route`, `atlascloud`) dengan runtime override (`api_key`, `llm_model`, `api_base`) yang sudah diperbaiki agar langsung aktif per-request maupun via `.env`.
- **Keamanan Penuh (Password + API Key)**:
  - Login password (`POST /api/v1/auth/login`) menghasilkan Bearer token (7 hari).
  - Dukungan header `X-API-Key` untuk integrasi bot/backend eksternal.

---

## Cara Setup & Deploy

### 1. Auto-Setup di VPS (Ubuntu / Debian)
```bash
git clone https://github.com/myzert/GreenMangaTL.git
cd GreenMangaTL
bash setup.sh --service
```
Opsi tambahan `setup.sh`:
- `--non-interactive --password <PASSWORD_ANDA> --port 8080` : Setup otomatis tanpa prompt interaktif.
- `--gpu` : Install PyTorch CUDA dan aktifkan `MIT_USE_GPU=1`.
- `--no-rtdetr` : Lewati pre-download model RT-DETR-v2 (tetap bisa memakai CTD/DBNet).
- `--service` : Membuat dan menjalankan `systemd` service `greenmangatl.service`.

Cek status service:
```bash
systemctl status greenmangatl
journalctl -u greenmangatl -f
```

### 2. Deploy di Pterodactyl Panel
1. Buka **Admin Panel → Nests → Import Egg**.
2. Upload file [`egg-greenmangatl.json`](./egg-greenmangatl.json).
3. Buat server baru menggunakan egg **GreenMangaTL API**.
4. Atur variabel panel sesuai kebutuhan:
   - `GM_USERNAME` & `GM_PASSWORD` (login password)
   - `GM_API_KEY` (header `X-API-Key`)
   - `GM_DEFAULT_TRANSLATOR` (`google` secara default)
   - `TORCH_THREADS` & `MIT_USE_GPU`
5. Start server — Pterodactyl akan menjalankan `bash start.sh` dan menampilkan banner OpenAPI seperti server Minecraft.

### 3. Deploy Local (Linux / macOS / WSL)
```bash
git clone https://github.com/myzert/GreenMangaTL.git
cd GreenMangaTL
bash setup.sh
bash start.sh
```
Buka browser ke:
- Swagger UI: `http://localhost:8080/docs`
- ReDoc: `http://localhost:8080/redoc`
- OpenAPI JSON: `http://localhost:8080/openapi.json`

### 4. Deploy via Docker
```bash
cp web_api/.env.example web_api/.env
# Edit GM_PASSWORD dan GM_API_KEY di web_api/.env
docker compose up -d --build
```

---

## Autentikasi & Contoh Penggunaan API

### Login dengan Username & Password
```bash
curl -X POST http://localhost:8080/api/v1/auth/login \
  -H "Content-Type: application/json" \
  -d '{"username":"admin","password":"greenmangatl"}'
```
Atau gunakan header `X-API-Key: <GM_API_KEY>` langsung pada setiap request.

### Deteksi Bubble & Koordinat (RT-DETR-v2)
```bash
curl -X POST http://localhost:8080/api/v1/detect \
  -H "X-API-Key: gmtl_live_change_me" \
  -F "file=@page.jpg" \
  -F "detector=rtdetr_v2" \
  -F "reading_order=manga"
```

### OCR Only (Ekstrak Teks + Koordinat)
```bash
curl -X POST http://localhost:8080/api/v1/ocr \
  -H "X-API-Key: gmtl_live_change_me" \
  -F "file=@page.jpg" \
  -F "detector=default" \
  -F "ocr=48px"
```

### Full Translate Manga (Google Translate Default -> Langsung Jadi PNG)
```bash
curl -X POST http://localhost:8080/api/v1/pages/translate \
  -H "X-API-Key: gmtl_live_change_me" \
  -F "file=@page.jpg" \
  -F "translator=google" \
  -F "target_lang=IND" \
  --output translated.png
```

### Full Translate dengan LLM (Gemini / OpenAI / DeepSeek / Groq)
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

## Lisensi
Proyek ini dirilis di bawah lisensi **GNU General Public License v3.0 (GPL-v3)**. Lihat file [`LICENSE`](./LICENSE).
