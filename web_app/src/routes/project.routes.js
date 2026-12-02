const crypto = require("crypto");
const fs = require("fs");
const path = require("path");
const AdmZip = require("adm-zip");
const express = require("express");
const multer = require("multer");
const projectService = require("../services/project.service");
const aiService = require("../services/ai.service");
const { COOKIE_NAME, verifySession } = require("../middleware/auth");

const upload = multer({ storage: multer.memoryStorage(), limits: { fileSize: 200 * 1024 * 1024 } });
const IMAGE_EXT = /\.(png|jpe?g|webp|bmp)$/i;
const JOBS_DIR = path.resolve(__dirname, "../../storage/jobs");
fs.mkdirSync(JOBS_DIR, { recursive: true });

const jobs = new Map();
const DL_SECRET = process.env.TL_SESSION_SECRET || "nnk_dl_secret";
const PUBLIC_WEB_URL = process.env.PUBLIC_WEB_URL || "https://manga-tl.ninonakano.my.id";

function signDownloadToken(jobId) {
  return crypto.createHmac("sha256", DL_SECRET).update(String(jobId)).digest("hex").slice(0, 24);
}

function saveJobMeta(job) {
  const dir = path.join(JOBS_DIR, job.jobId);
  fs.mkdirSync(dir, { recursive: true });
  const meta = {
    jobId: job.jobId,
    baseName: job.baseName,
    status: job.status,
    progress: job.progress,
    message: job.message,
    isImage: job.isImage,
    currentPage: job.currentPage || 0,
    totalPages: job.totalPages || 0,
    pages: job.pages || [],
    filename: job.filename || null,
    filePath: job.filePath || null,
    dlToken: job.dlToken,
    overlays: job.overlays || null,
    error: job.error || null,
    updatedAt: new Date().toISOString(),
  };
  fs.writeFileSync(path.join(dir, "job.json"), JSON.stringify(meta, null, 2));
}

function loadJobMeta(jobId) {
  if (jobs.has(jobId)) return jobs.get(jobId);
  const safe = String(jobId).replace(/[^a-zA-Z0-9_-]/g, "");
  const metaPath = path.join(JOBS_DIR, safe, "job.json");
  if (!fs.existsSync(metaPath)) return null;
  const meta = JSON.parse(fs.readFileSync(metaPath, "utf8"));
  jobs.set(safe, meta);
  return meta;
}

function naturalSort(a, b) {
  return String(a).localeCompare(String(b), undefined, { numeric: true, sensitivity: "base" });
}

function mapLang(code) {
  const c = String(code || "ID").toUpperCase();
  if (c === "ID" || c === "IND") return "IND";
  if (c === "EN" || c === "ENG") return "ENG";
  return c;
}

async function runPagesJob(jobId, items, targetLang) {
  const job = jobs.get(jobId);
  const lang = mapLang(targetLang);
  const outZip = new AdmZip();
  const overlays = [];
  const pagesDir = path.join(JOBS_DIR, jobId, "pages");
  fs.mkdirSync(pagesDir, { recursive: true });
  job.totalPages = items.length;
  job.pages = items.map((it, idx) => {
    const rawFile = `raw_${String(idx + 1).padStart(3, "0")}.bin`;
    fs.writeFileSync(path.join(pagesDir, rawFile), it.buffer);
    return {
      index: idx,
      name: it.name,
      raw_url: `/api/jobs/${jobId}/page/${idx}/raw`,
      rendered_url: null,
    };
  });
  saveJobMeta(job);

  let singlePngBuffer = null;
  let singleFilename = "translated.png";

  try {
    for (let i = 0; i < items.length; i++) {
      const item = items[i];
      job.currentPage = i + 1;
      job.progress = Math.round(((i + 0.1) / items.length) * 85) + 10;
      job.message = `${i + 1}/${items.length} Menerjemahkan ${item.name}...`;
      saveJobMeta(job);

      let res = null;
      let lastErr = null;
      for (let attempt = 1; attempt <= 3; attempt++) {
        try {
          res = await aiService.analyzeImage({
            buffer: item.buffer,
            filename: item.name,
            mimetype: item.mimetype || "image/jpeg",
            translator: "google",
            targetLang: lang,
            fontName: "anime_ace_3.ttf",
            autoTypeset: true,
          });
          if (res.status < 400) break;
          lastErr = new Error(res.data?.detail || `AI Engine error (${res.status})`);
        } catch (e) {
          lastErr = e;
        }
        if (attempt < 3) await new Promise((r) => setTimeout(r, 4000));
      }

      if (!res || res.status >= 400) {
        throw lastErr || new Error("AI Engine error");
      }

      const pageId = res.data.page_id;
      const imgRes = await aiService.proxyBinary(`/api/v1/pages/${pageId}/image/rendered`);
      if (imgRes.status >= 400) {
        throw new Error(`Gagal mengambil hasil render (${imgRes.status})`);
      }

      const outName = `page_${String(i + 1).padStart(3, "0")}_${path.parse(item.name).name}.png`;
      fs.writeFileSync(path.join(pagesDir, `ren_${String(i + 1).padStart(3, "0")}.png`), imgRes.buffer);
      job.pages[i].rendered_url = `/api/jobs/${jobId}/page/${i}/rendered`;

      if (items.length === 1) {
        singlePngBuffer = imgRes.buffer;
        singleFilename = outName;
      }
      outZip.addFile(outName, imgRes.buffer);
      overlays.push({ page: i + 1, name: item.name, bubbles: res.data.boxes || [] });
      saveJobMeta(job);
    }

    job.isImage = items.length === 1;
    job.filename = job.isImage ? singleFilename : `${job.baseName}_translated.zip`;
    const outBuffer = job.isImage ? singlePngBuffer : outZip.toBuffer();

    const dir = path.join(JOBS_DIR, jobId);
    fs.mkdirSync(dir, { recursive: true });
    const outPath = path.join(dir, job.filename);
    fs.writeFileSync(outPath, outBuffer);

    job.filePath = outPath;
    job.overlays = overlays;
    job.progress = 100;
    job.message = "Selesai!";
    job.status = "completed";
    saveJobMeta(job);

    const dlUrl = `${PUBLIC_WEB_URL}/api/jobs/${job.jobId}/download?dl=${job.dlToken}`;
    await aiService.sendDiscordStatus(
      `[TL-NINONAKANO] Selesai **${job.baseName}** (${items.length} halaman)\nDownload: ${dlUrl}`
    );
  } catch (err) {
    job.status = "failed";
    const cause = err?.cause?.code || err?.cause?.message;
    const baseErr = err?.message || String(err);
    const pageInfo = job.currentPage ? ` (hal ${job.currentPage}/${job.totalPages || "?"})` : "";
    job.error = (cause && !baseErr.includes(cause) ? `${baseErr} (${cause})` : baseErr) + pageInfo;
    saveJobMeta(job);
    await aiService.sendDiscordStatus(`[TL-NINONAKANO] Gagal **${job.baseName}**: ${job.error}`);
  }
}

function createProjectRouter() {
  const router = express.Router();

  // Public signed download endpoint (so Discord ZIP URL works directly!)
  router.get("/api/jobs/:jobId/download", (req, res) => {
    const job = loadJobMeta(req.params.jobId);
    if (!job || !job.filePath || !fs.existsSync(job.filePath)) {
      return res.status(404).json({ detail: "File hasil belum tersedia" });
    }
    const token = req.cookies?.[COOKIE_NAME];
    const user = verifySession(token, DL_SECRET);
    const validDl = req.query.dl && req.query.dl === signDownloadToken(job.jobId);
    if (!user && !validDl) {
      return res.status(401).json({ detail: "Unauthorized" });
    }
    res.setHeader("Content-Disposition", `attachment; filename="${job.filename}"`);
    res.type(job.isImage ? "image/png" : "application/zip");
    return res.sendFile(job.filePath);
  });

  router.get("/", (req, res) => {
    const session = projectService.createSession({ owner: req.user, name: "Chapter 01" });
    res.render("workspace", {
      user: req.user,
      session,
      recentSessions: projectService.listSessions().slice(0, 12),
      apiDocsUrl: "https://api-tl-manga.ninonakano.my.id/docs",
    });
  });

  router.get(["/proyek", "/projects"], (req, res) => {
    const sessions = projectService.listSessions();
    res.render("projects", {
      user: req.user,
      sessions,
      apiDocsUrl: "https://api-tl-manga.ninonakano.my.id/docs",
    });
  });

  router.post("/proyek/new", (req, res) => {
    const session = projectService.createSession({
      owner: req.user,
      name: (req.body?.name || "").trim() || "Chapter Baru",
    });
    return res.redirect(`/edit/${session.sessionId}`);
  });

  router.get(["/edit/:sessionId", "/project/:sessionId"], (req, res) => {
    let session = projectService.getSession(req.params.sessionId);
    if (!session) {
      session = projectService.createSession({ owner: req.user, name: "Shared Project" });
    }
    res.render("workspace", {
      user: req.user,
      session,
      recentSessions: projectService.listSessions().slice(0, 12),
      apiDocsUrl: "https://api-tl-manga.ninonakano.my.id/docs",
    });
  });

  // YuriDev Auto-Translator Endpoints
  router.post("/api/translate", upload.array("files"), async (req, res) => {
    try {
      const files = req.files || [];
      if (!files.length) return res.status(400).json({ detail: "Tidak ada file diunggah" });

      const items = [];
      for (const f of files.sort((a, b) => naturalSort(a.originalname, b.originalname))) {
        const low = f.originalname.toLowerCase();
        if (low.endsWith(".zip") || low.endsWith(".cbz")) {
          const zip = new AdmZip(f.buffer);
          const entries = zip
            .getEntries()
            .filter((e) => !e.isDirectory && !e.entryName.includes("__MACOSX") && IMAGE_EXT.test(e.entryName))
            .sort((a, b) => naturalSort(a.entryName, b.entryName));
          for (const e of entries) {
            items.push({ name: path.basename(e.entryName), buffer: e.getData(), mimetype: "image/jpeg" });
          }
        } else if (IMAGE_EXT.test(low) || (f.mimetype && f.mimetype.startsWith("image/"))) {
          items.push({ name: f.originalname, buffer: f.buffer, mimetype: f.mimetype });
        }
      }

      if (!items.length) return res.status(400).json({ detail: "Tidak ada gambar valid ditemukan" });

      const jobId = crypto.randomBytes(6).toString("hex");
      const job = {
        jobId,
        baseName: path.parse(files[0].originalname).name || "manga",
        status: "processing",
        progress: 5,
        message: `Menyiapkan ${items.length} halaman...`,
        isImage: items.length === 1,
        filename: null,
        filePath: null,
        dlToken: signDownloadToken(jobId),
        overlays: null,
        error: null,
      };
      jobs.set(jobId, job);
      saveJobMeta(job);

      runPagesJob(jobId, items, req.body?.target_lang || "ID");
      return res.json({ job_id: jobId });
    } catch (err) {
      return res.status(500).json({ detail: err.message });
    }
  });

  router.post("/api/import-nhentai", async (req, res) => {
    const galleryId = String(req.body?.gallery_id || "").trim();
    if (!/^\d{1,7}$/.test(galleryId)) {
      return res.status(400).json({ detail: "Gallery ID tidak valid" });
    }

    const jobId = crypto.randomBytes(6).toString("hex");
    const job = {
      jobId,
      baseName: `nh_${galleryId}`,
      status: "processing",
      progress: 5,
      message: `Mengambil info galeri nHentai #${galleryId}...`,
      isImage: false,
      filename: null,
      filePath: null,
      dlToken: signDownloadToken(jobId),
      overlays: null,
      error: null,
    };
    jobs.set(jobId, job);
    saveJobMeta(job);

    (async () => {
      try {
        const galRes = await aiService.proxyJson("/api/v1/nh/gallery", "POST", { gallery: galleryId });
        if (galRes.status >= 400) throw new Error(galRes.data?.detail || "Gagal mengambil galeri nHentai");
        const galPages = galRes.data.pages || [];
        if (!galPages.length) throw new Error("Galeri kosong");

        job.message = `Mengunduh paralel ${galPages.length} halaman dari nHentai #${galleryId}...`;
        saveJobMeta(job);

        const items = await aiService.fetchNhPagesParallel(galPages, (done, total) => {
          job.progress = 5 + Math.round((done / total) * 15);
          job.message = `Mengunduh ${done}/${total} halaman dari nHentai #${galleryId}...`;
        }, 6);

        if (!items.length) throw new Error("Semua unduhan halaman nHentai gagal");

        await runPagesJob(jobId, items, req.body?.target_lang || "ID");
      } catch (err) {
        job.status = "failed";
        job.error = err.message || String(err);
        saveJobMeta(job);
      }
    })();

    return res.json({ job_id: jobId });
  });

  router.get("/api/jobs/:jobId/page/:idx/:kind", (req, res) => {
    const safe = String(req.params.jobId).replace(/[^a-zA-Z0-9_-]/g, "");
    const idx = Number(req.params.idx);
    const kind = req.params.kind;
    if (!Number.isInteger(idx) || idx < 0 || !["raw", "rendered"].includes(kind)) {
      return res.status(400).json({ detail: "Invalid parameters" });
    }
    const pagesDir = path.join(JOBS_DIR, safe, "pages");
    const fname = kind === "raw"
      ? `raw_${String(idx + 1).padStart(3, "0")}.bin`
      : `ren_${String(idx + 1).padStart(3, "0")}.png`;
    const fpath = path.join(pagesDir, fname);
    if (!fs.existsSync(fpath)) return res.status(404).json({ detail: "Page not ready" });
    return res.sendFile(fpath);
  });

  router.get("/api/status/:jobId", (req, res) => {
    const job = loadJobMeta(req.params.jobId);
    if (!job) return res.status(404).json({ detail: "Job tidak ditemukan" });
    return res.json({
      job_id: job.jobId,
      base_name: job.baseName,
      status: job.status,
      progress: job.progress,
      message: job.message,
      current_page: job.currentPage || 0,
      total_pages: job.totalPages || 0,
      pages: job.pages || [],
      is_image: job.isImage,
      download_url: job.status === "completed" ? `/api/jobs/${job.jobId}/download` : null,
      overlays: job.status === "completed" ? job.overlays : null,
      error: job.error,
    });
  });

  router.get("/api/sessions", (req, res) => {
    res.json({ sessions: projectService.listSessions() });
  });

  router.post("/api/sessions", (req, res) => {
    const session = projectService.createSession({
      owner: req.user,
      name: req.body?.name || "Untitled Project",
    });
    res.json(session);
  });

  router.put("/api/sessions/:sessionId", (req, res) => {
    const updated = projectService.saveSession(req.params.sessionId, req.body || {});
    res.json(updated);
  });

  router.get("/api/engine/health", async (req, res) => {
    const r = await aiService.proxyJson("/api/v1/health");
    res.status(r.status).json(r.data);
  });

  return router;
}

module.exports = { createProjectRouter };
