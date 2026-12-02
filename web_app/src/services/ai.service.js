const API_BASE = process.env.PY_API_URL || "http://127.0.0.1:8080";
const API_KEY = process.env.TL_API_KEY || "";
const NH_API_KEY = process.env.NH_API_KEY || "";
const DISCORD_WEBHOOK = process.env.DISCORD_STATUS_WEBHOOK || "";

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

async function fetchNhPagesParallel(pages, onProgress, concurrency = 6) {
  const results = new Array(pages.length);
  let nextIdx = 0;
  let doneCount = 0;
  const headers = { "User-Agent": "TL-NINONAKANO/2.0" };
  if (NH_API_KEY) headers["Authorization"] = `Key ${NH_API_KEY}`;

  async function fetchWithRetry(url, hdrs, retries = 3) {
    for (let attempt = 1; attempt <= retries; attempt++) {
      try {
        const r = await fetch(url, { headers: hdrs, signal: AbortSignal.timeout(25000) });
        if (r.ok) {
          const ab = await r.arrayBuffer();
          return { buffer: Buffer.from(ab), mimetype: r.headers.get("content-type") || "image/jpeg" };
        }
      } catch {}
      if (attempt < retries) await new Promise((r) => setTimeout(r, 400 * attempt));
    }
    return null;
  }

  async function worker() {
    while (true) {
      const i = nextIdx++;
      if (i >= pages.length) return;
      const gp = pages[i];
      const rawUrl = decodeURIComponent(String(gp.proxy_url || "").split("url=")[1] || "");
      const targetUrl = rawUrl || `${API_BASE}${gp.proxy_url}`;
      const fetchHeaders = rawUrl ? headers : { "X-API-Key": API_KEY };
      const fetched = await fetchWithRetry(targetUrl, fetchHeaders, 3);
      if (fetched) {
        results[i] = {
          name: gp.filename,
          buffer: fetched.buffer,
          mimetype: fetched.mimetype,
        };
      }
      doneCount++;
      if (onProgress) onProgress(doneCount, pages.length);
    }
  }

  const workers = Array.from({ length: Math.min(concurrency, pages.length) }, () => worker());
  await Promise.all(workers);
  return results.filter(Boolean);
}

async function sendDiscordStatus(message) {
  if (!DISCORD_WEBHOOK) return;
  try {
    await fetch(DISCORD_WEBHOOK, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ content: message }),
    });
  } catch {}
}

module.exports = { API_BASE, proxyJson, analyzeImage, proxyBinary, fetchNhPagesParallel, sendDiscordStatus };
