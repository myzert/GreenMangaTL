# ninonakano-tl (TL-NINONAKANO)

Manga Translation Workspace (`https://manga-tl.ninonakano.my.id`) & REST API (`https://api-tl-manga.ninonakano.my.id`).

## Fitur Utama
- **Monochrome Workspace UI** (`web_ui/index.html`):
  - Upload gambar, folder, arsip `.zip`, atau **Import NH** langsung via Gallery ID / URL.
  - Visual SVG Bubble Editor: drag, resize, edit koordinat `X / Y / Width / Height`, tambah/hapus area OCR, zoom & fit.
  - Status animasi real-time: Bubble Detection (Merah) → OCR (Kuning) → Translation (Biru) → Typesetting (Hijau).
  - Export chapter ke `.zip` beserta `coordinates.json`.
- **FastAPI REST Engine** (`web_api/app.py`):
  - OpenAPI 3.1 Docs di `/docs` dan `/openapi.json`.
  - Autentikasi Web UI (`POST /api/v1/auth/login`) dan proteksi `X-API-Key` untuk akses API eksternal.
  - Pemisahan penyimpanan hasil OCR, koordinat, dan terjemahan (`POST /api/v1/pages/analyze` & `POST /api/v1/pages/{page_id}/typeset`).
  - Notifikasi status ke Discord Webhook (opsional via `.env`).

---
© TL-NINONAKANO · Powered by [manga-image-translator](https://github.com/zyddnys/manga-image-translator)
