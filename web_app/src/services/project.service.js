const crypto = require("crypto");
const fs = require("fs");
const path = require("path");

const STORAGE_DIR = path.resolve(__dirname, "../../storage/projects");
fs.mkdirSync(STORAGE_DIR, { recursive: true });

function _projectFile(sessionId) {
  const safe = String(sessionId).replace(/[^a-zA-Z0-9_-]/g, "");
  return path.join(STORAGE_DIR, `${safe}.json`);
}

function createSession({ name = "Untitled Project", owner = "yuri", pages = [] } = {}) {
  const sessionId = crypto.randomBytes(6).toString("hex");
  const now = new Date().toISOString();
  const data = {
    sessionId,
    name,
    owner,
    workflowStage: "idle", // idle | detected | review | confirmed | exported
    createdAt: now,
    updatedAt: now,
    pages,
  };
  fs.writeFileSync(_projectFile(sessionId), JSON.stringify(data, null, 2));
  return data;
}

function getSession(sessionId) {
  const f = _projectFile(sessionId);
  if (!fs.existsSync(f)) return null;
  return JSON.parse(fs.readFileSync(f, "utf8"));
}

function saveSession(sessionId, patch) {
  const existing = getSession(sessionId) || createSession({ name: patch.name || "Shared Project" });
  const updated = {
    ...existing,
    ...patch,
    sessionId: existing.sessionId,
    updatedAt: new Date().toISOString(),
  };
  fs.writeFileSync(_projectFile(existing.sessionId), JSON.stringify(updated, null, 2));
  return updated;
}

function listSessions() {
  const files = fs.readdirSync(STORAGE_DIR).filter((f) => f.endsWith(".json"));
  return files
    .map((f) => {
      try {
        const d = JSON.parse(fs.readFileSync(path.join(STORAGE_DIR, f), "utf8"));
        return {
          sessionId: d.sessionId,
          name: d.name,
          workflowStage: d.workflowStage,
          pageCount: (d.pages || []).length,
          updatedAt: d.updatedAt,
        };
      } catch {
        return null;
      }
    })
    .filter(Boolean)
    .sort((a, b) => String(b.updatedAt).localeCompare(String(a.updatedAt)));
}

module.exports = { createSession, getSession, saveSession, listSessions };
