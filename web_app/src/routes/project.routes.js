const express = require("express");
const multer = require("multer");
const projectService = require("../services/project.service");
const aiService = require("../services/ai.service");

const upload = multer({ storage: multer.memoryStorage(), limits: { fileSize: 50 * 1024 * 1024 } });

function createProjectRouter() {
  const router = express.Router();

  router.get("/", (req, res) => {
    const session = projectService.createSession({ owner: req.user, name: "Chapter 01" });
    return res.redirect(`/edit/${session.sessionId}`);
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
    const recentSessions = projectService.listSessions().slice(0, 12);
    res.render("workspace", {
      user: req.user,
      session,
      recentSessions,
      apiDocsUrl: "https://api-tl-manga.ninonakano.my.id/docs",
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

  router.post("/api/engine/detect", upload.single("file"), async (req, res) => {
    if (!req.file) return res.status(400).json({ detail: "Missing file" });
    const r = await aiService.analyzeImage({
      buffer: req.file.buffer,
      filename: req.file.originalname,
      mimetype: req.file.mimetype,
      translator: req.body.translator || "google",
      targetLang: req.body.target_lang || "IND",
      fontName: req.body.font_name || "anime_ace_3.ttf",
      autoTypeset: req.body.auto_typeset !== "false",
    });
    res.status(r.status).json(r.data);
  });

  router.post("/api/engine/typeset/:pageId", async (req, res) => {
    const r = await aiService.proxyJson(`/api/v1/pages/${req.params.pageId}/typeset`, "POST", req.body);
    res.status(r.status).json(r.data);
  });

  router.get("/api/engine/image/:pageId/:kind", async (req, res) => {
    const r = await aiService.proxyBinary(`/api/v1/pages/${req.params.pageId}/image/${req.params.kind}`);
    res.status(r.status).type(r.contentType).send(r.buffer);
  });

  router.post("/api/engine/nh/gallery", async (req, res) => {
    const r = await aiService.proxyJson("/api/v1/nh/gallery", "POST", req.body);
    res.status(r.status).json(r.data);
  });

  router.get("/api/engine/nh/image", async (req, res) => {
    const encoded = encodeURIComponent(String(req.query.url || ""));
    const r = await aiService.proxyBinary(`/api/v1/nh/image?url=${encoded}`);
    res.status(r.status).type(r.contentType).send(r.buffer);
  });

  return router;
}

module.exports = { createProjectRouter };
