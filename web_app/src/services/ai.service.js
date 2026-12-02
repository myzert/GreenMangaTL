const API_BASE = process.env.PY_API_URL || "http://127.0.0.1:8080";
const API_KEY = process.env.TL_API_KEY || "";

async function proxyJson(endpoint, method = "GET", body = null) {
  const headers = { "X-API-Key": API_KEY };
  if (body !== null) headers["Content-Type"] = "application/json";
  const res = await fetch(`${API_BASE}${endpoint}`, {
    method,
    headers,
    body: body !== null ? JSON.stringify(body) : undefined,
  });
  const text = await res.text();
  let data;
  try {
    data = JSON.parse(text);
  } catch {
    data = { detail: text };
  }
  return { status: res.status, data };
}

async function analyzeImage({ buffer, filename, mimetype, translator, targetLang, fontName, autoTypeset }) {
  const fd = new FormData();
  fd.append("file", new Blob([buffer], { type: mimetype || "image/jpeg" }), filename || "page.jpg");
  fd.append("translator", translator || "google");
  fd.append("target_lang", targetLang || "IND");
  fd.append("font_name", fontName || "anime_ace_3.ttf");
  fd.append("auto_typeset", autoTypeset ? "true" : "false");

  const res = await fetch(`${API_BASE}/api/v1/pages/analyze`, {
    method: "POST",
    headers: { "X-API-Key": API_KEY },
    body: fd,
  });
  const data = await res.json();
  return { status: res.status, data };
}

async function proxyBinary(endpoint) {
  const res = await fetch(`${API_BASE}${endpoint}`, {
    headers: { "X-API-Key": API_KEY },
  });
  const arrayBuf = await res.arrayBuffer();
  return {
    status: res.status,
    contentType: res.headers.get("content-type") || "image/png",
    buffer: Buffer.from(arrayBuf),
  };
}

module.exports = { API_BASE, proxyJson, analyzeImage, proxyBinary };
