const crypto = require("crypto");
const path = require("path");
const AdmZip = require("adm-zip");
const express = require("express");
const multer = require("multer");
const projectService = require("../services/project.service");
const aiService = require("../services/ai.service");

const upload = multer({ storage: multer.memoryStorage(), limits: { fileSize: 200 * 1024 * 1024 } });
const IMAGE_EXT = /\.(png|jpe?g|webp|bmp)$/i;
const jobs = new Map();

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
  let singlePngBuffer = null;
  let singleFilename = "translated.png";

  try {
    for (let i = 0; i < items.length; i++) {
      const item = items[i];
      job.progress = Math.round(((i + 0.2) / items.length) * 90) + 5;
      job.message = `Menerjemahkan halaman ${i + 1}/${items.length} (${item.name})...`;

      const res = await aiService.analyzeImage({
        buffer: item.buffer,
        filename: item.name,
        mimetype: item.mimetype || "image/jpeg",
        translator: "google",
        targetLang: lang,
        fontName: "anime_ace_3.ttf",
        autoTypeset: true,
      });

      if (res.status >= 400) {
        throw new Error(res.data?.detail || `AI Engine error (${res.status})`);
      }

      const pageId = res.data.page_id;
      const imgRes = await aiService.proxyBinary(`/api/v1/pages/${pageId}/image/rendered`);
      if (imgRes.status >= 400) {
        throw new Error(`Gagal mengambil hasil render (${imgRes.status})`);
      }

      const outName = `page_${String(i + 1).padStart(3, "0")}_${path.parse(item.name).name}.png`;
      if (items.length === 1) {
        singlePngBuffer = imgRes.buffer;
        singleFilename = outName;
      }
      outZip.addFile(outName, imgRes.buffer);
      overlays.push({ page: i + 1, name: item.name, bubbles: res.data.boxes || [] });
    }

    job.isImage = items.length === 1;
    job.filename = job.isImage ? singleFilename : `${job.baseName}_translated.zip`;
    job.buffer = job.isImage ? singlePngBuffer : outZip.toBuffer();
    job.overlays = overlays;
    job.progress = 100;
    job.message = "Selesai!";
    job.status = "completed";
  } catch (err) {
    job.status = "failed";
    job.error = err.message || String(err);
  }
}

function createProjectRouter() {
  const router = express.Router();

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
      jobs.set(jobId, {
        jobId,
        baseName: path.parse(files[0].originalname).name || "manga",
        status: "processing",
        progress: 5,
        message: `Menyiapkan ${items.length} halaman...`,
        isImage: items.length === 1,
        buffer: null,
        overlays: null,
        error: null,
      });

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
    jobs.set(jobId, {
      jobId,
      baseName: `nh_${galleryId}`,
      status: "processing",
      progress: 5,
      message: `Mengambil daftar halaman nHentai #${galleryId}...`,
      isImage: false,
      buffer: null,
      overlays: null,
      error: null,
    });

    (async () => {
      const job = jobs.get(jobId);
      try {
        const galRes = await aiService.proxyJson("/api/v1/nh/gallery", "POST", { gallery: galleryId });
        if (galRes.status >= 400) throw new Error(galRes.data?.detail || "Gagal mengambil galeri nHentai");
        const galPages = galRes.data.pages || [];
        if (!galPages.length) throw new Error("Galeri kosong");

        const items = [];
        for (let i = 0; i < galPages.length; i++) {
          const gp = galPages[i];
          job.progress = Math.round(((i + 1) / galPages.length) * 20);
          job.message = `Mengunduh halaman ${i + 1}/${galPages.length} dari nHentai #${galleryId}...`;
          const imgRes = await aiService.proxyBinary(gp.proxy_url);
          if (imgRes.status < 400) {
            items.push({ name: gp.filename, buffer: imgRes.buffer, mimetype: imgRes.contentType });
          }
        }
        await runPagesJob(jobId, items, req.body?.target_lang || "ID");
      } catch (err) {
        job.status = "failed";
        job.error = err.message || String(err);
      }
    })();

    return res.json({ job_id: jobId });
  });

  router.get("/api/status/:jobId", (req, res) => {
    const job = jobs.get(req.params.jobId);
    if (!job) return res.status(404).json({ detail: "Job tidak ditemukan" });
    return res.json({
      status: job.status,
      progress: job.progress,
      message: job.message,
      is_image: job.isImage,
      download_url: job.status === "completed" ? `/api/jobs/${job.jobId}/download` : null,
      overlays: job.status === "completed" ? job.overlays : null,
      error: job.error,
    });
  });

  router.get("/api/jobs/:jobId/download", (req, res) => {
    const job = jobs.get(req.params.jobId);
    if (!job || !job.buffer) return res.status(404).json({ detail: "File hasil belum tersedia" });
    res.setHeader("Content-Disposition", `attachment; filename="${job.filename}"`);
    res.type(job.isImage ? "image/png" : "application/zip");
    return res.send(job.buffer);
  });

  // Existing session & engine endpoints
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
