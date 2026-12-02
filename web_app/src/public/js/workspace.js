const $ = id => document.getElementById(id);
const session = window.INITIAL_SESSION || { sessionId: "", name: "Untitled Project", workflowStage: "idle", pages: [] };
const pages = [];
let activePage = null, selectedBox = null, zoom = 1, drag = null, pan = null, viewMode = "original";
const imageExt = /\.(png|jpe?g|webp)$/i;

function setWorkflow(stage) {
  session.workflowStage = stage;
  document.querySelectorAll(".wf-step").forEach(el => {
    el.classList.toggle("active", el.dataset.wf === stage);
  });
}

async function saveSessionToServer() {
  if (!session.sessionId) return;
  const serializablePages = pages.map(p => ({
    name: p.name,
    width: p.width,
    height: p.height,
    pageId: p.pageId,
    originalUrl: p.pageId ? `/api/engine/image/${p.pageId}/original` : null,
    renderedUrl: p.pageId && p.confirmed ? `/api/engine/image/${p.pageId}/rendered` : null,
    confirmed: !!p.confirmed,
    boxes: p.boxes.map(b => ({ id: b.id, x: b.x, y: b.y, w: b.w, h: b.h, original: b.original, translation: b.translation })),
  }));
  await fetch(`/api/sessions/${session.sessionId}`, {
    method: "PUT",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      name: $("projectNameInput").value.trim() || "Untitled Project",
      workflowStage: session.workflowStage,
      pages: serializablePages,
    }),
  });
}

async function loadHealth() {
  try {
    const r = await fetch("/api/engine/health");
    const d = await r.json();
    if (Array.isArray(d.fonts) && d.fonts.length) {
      $("fontSelect").innerHTML = "";
      d.fonts.forEach(f => {
        const o = document.createElement("option");
        o.value = f; o.textContent = f;
        if (f === "anime_ace_3.ttf") o.selected = true;
        $("fontSelect").appendChild(o);
      });
    }
  } catch {}
}

function hydrateSession() {
  setWorkflow(session.workflowStage || "idle");
  if (!Array.isArray(session.pages) || !session.pages.length) return;
  session.pages.forEach(sp => {
    if (!sp.originalUrl) return;
    pages.push({
      name: sp.name,
      file: null,
      url: sp.originalUrl,
      renderedUrl: sp.renderedUrl || null,
      pageId: sp.pageId || null,
      confirmed: !!sp.confirmed,
      width: sp.width,
      height: sp.height,
      boxes: sp.boxes || [],
    });
  });
  renderPages();
  if (pages.length) selectPage(pages[0]);
}

function sortFiles(a, b) { return a.name.localeCompare(b.name, undefined, { numeric: true, sensitivity: "base" }); }

const autoQueue = [];
let autoWorkerRunning = false;

async function processAutoQueue() {
  if (autoWorkerRunning) return;
  autoWorkerRunning = true;
  try {
    while (autoQueue.length > 0) {
      const p = autoQueue.shift();
      if (!p || p.confirmed) continue;
      selectPage(p);
      await translateSinglePage(p);
    }
  } catch (err) {
    console.error(err);
  } finally {
    autoWorkerRunning = false;
  }
}

function addImageFile(file, name = file.name, autoTranslate = true) {
  if (!file.type.startsWith("image/") && !imageExt.test(name)) return;
  const url = URL.createObjectURL(file);
  const img = new Image();
  img.onload = () => {
    const pageObj = { name, file, url, renderedUrl: null, pageId: null, confirmed: false, width: img.naturalWidth, height: img.naturalHeight, boxes: [] };
    pages.push(pageObj);
    pages.sort((a, b) => a.name.localeCompare(b.name, undefined, { numeric: true }));
    renderPages();
    if (!activePage) selectPage(pages[0]);
    if (autoTranslate) {
      autoQueue.push(pageObj);
      processAutoQueue();
    }
  };
  img.onerror = () => URL.revokeObjectURL(url);
  img.src = url;
}

function renderPages() {
  $("pageCount").textContent = pages.length;
  $("pageList").innerHTML = "";
  if (!pages.length) {
    $("pageList").innerHTML = '<div class="empty"><strong>No pages</strong>Import images, ZIP, atau NH.</div>';
    return;
  }
  pages.forEach(p => {
    const b = document.createElement("button");
    b.className = "pageitem" + (p === activePage ? " active" : "");
    const im = document.createElement("img");
    im.src = (p.confirmed && p.renderedUrl) ? p.renderedUrl : p.url;
    im.className = "thumb";
    const meta = document.createElement("div");
    meta.className = "pmeta";
    const n = document.createElement("div");
    n.className = "pname"; n.textContent = p.name;
    const s = document.createElement("div");
    s.className = "psub";
    s.innerHTML = `<span>${p.width}×${p.height}</span><span>${p.confirmed ? "✓ " : ""}${p.boxes.length}</span>`;
    meta.append(n, s); b.append(im, meta); b.onclick = () => selectPage(p);
    $("pageList").append(b);
  });
  $("exportBtn").disabled = !pages.length;
  $("translateAllBtn").disabled = !pages.length;
}

function selectPage(p) {
  activePage = p; selectedBox = null; zoom = 1;
  viewMode = (p.confirmed && p.renderedUrl) ? "typeset" : "original";
  $("viewModeBtn").textContent = viewMode === "typeset" ? "View: Typeset" : "View: Original";
  $("viewModeBtn").disabled = !p.renderedUrl;
  $("detectBtn").disabled = false;
  $("translateAllBtn").disabled = !pages.length;
  $("addBoxBtn").disabled = false;
  $("activePageName").textContent = p.name;
  renderPages(); renderStage(); fillInspector();
}

function applyStageScale() {
  const stage = $("stage"), wrap = $("stageWrap");
  if (!stage || !activePage) return;
  const maxFitW = Math.max(240, wrap.clientWidth - 36);
  const maxFitH = Math.max(240, wrap.clientHeight - 36);
  const fitScale = Math.min(maxFitW / activePage.width, maxFitH / activePage.height, 1);
  stage.style.width = Math.round(activePage.width * fitScale * zoom) + "px";
}

function bindCenterUpload() {
  const pf = $("pickFilesBtn"), cn = $("centerNhBtn"), dz = $("dropZone");
  if (pf) pf.onclick = e => { e.stopPropagation(); $("fileInput").click(); };
  if (cn) cn.onclick = e => { e.stopPropagation(); $("importNhBtn").click(); };
  if (dz) dz.onclick = e => { if (e.target.tagName !== "BUTTON") $("fileInput").click(); };
}

function renderStage() {
  const wrap = $("stageWrap"); wrap.innerHTML = "";
  if (!activePage) {
    wrap.innerHTML = `<div class="empty center-upload" id="dropZone" style="cursor:pointer">
      <div style="font-size:24px;margin-bottom:6px">✦</div>
      <strong>TL-NINONAKANO</strong>
      <p style="margin:4px 0 14px;color:#666">Drag &amp; drop foto manga atau file <b>.ZIP / .CBZ</b> ke sini</p>
      <div style="display:flex;gap:8px;justify-content:center;flex-wrap:wrap">
        <button type="button" class="btn dark" id="pickFilesBtn">Pilih File (Foto / ZIP)</button>
        <button type="button" class="btn" id="centerNhBtn">Import NH</button>
      </div>
    </div>`;
    bindCenterUpload();
    return;
  }
  const stage = document.createElement("div"); stage.className = "stage"; stage.id = "stage";
  const img = document.createElement("img");
  img.src = (viewMode === "typeset" && activePage.renderedUrl) ? activePage.renderedUrl : activePage.url;
  img.id = "mangaImage";
  img.onload = () => { applyStageScale(); drawBoxes(); };
  const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
  svg.id = "overlay";
  svg.setAttribute("viewBox", `0 0 ${activePage.width} ${activePage.height}`);
  svg.setAttribute("preserveAspectRatio", "none");
  stage.append(img, svg); wrap.append(stage);
  applyStageScale(); drawBoxes();
}

window.addEventListener("resize", applyStageScale);

function drawBoxes() {
  const svg = $("overlay"); if (!svg || !activePage) return;
  svg.innerHTML = "";
  if (viewMode === "typeset") return;
  activePage.boxes.forEach((box, i) => {
    const g = document.createElementNS("http://www.w3.org/2000/svg", "g");
    const r = document.createElementNS("http://www.w3.org/2000/svg", "rect");
    r.setAttribute("x", box.x); r.setAttribute("y", box.y); r.setAttribute("width", box.w); r.setAttribute("height", box.h);
    r.setAttribute("rx", Math.max(2, activePage.width * .002));
    r.setAttribute("class", "bbox" + (box === selectedBox ? " selected" : "") + (box.detecting ? " detecting" : ""));
    r.addEventListener("pointerdown", e => startMove(e, box));
    const label = document.createElementNS("http://www.w3.org/2000/svg", "text");
    label.setAttribute("x", box.x + 5); label.setAttribute("y", Math.max(22, box.y - 7));
    label.setAttribute("class", "boxlabel"); label.textContent = box.id || `B${i + 1}`;
    g.append(r, label);
    if (box === selectedBox) {
      const h = document.createElementNS("http://www.w3.org/2000/svg", "rect");
      h.setAttribute("x", box.x + box.w - 16); h.setAttribute("y", box.y + box.h - 16);
      h.setAttribute("width", 32); h.setAttribute("height", 32); h.setAttribute("class", "resize");
      h.addEventListener("pointerdown", e => startResize(e, box)); g.append(h);
    }
    svg.append(g);
  });
}

function svgPoint(e) {
  const svg = $("overlay"), pt = svg.createSVGPoint(); pt.x = e.clientX; pt.y = e.clientY;
  return pt.matrixTransform(svg.getScreenCTM().inverse());
}
function startMove(e, box) {
  e.preventDefault(); e.stopPropagation(); selectedBox = box; fillInspector(); drawBoxes();
  const p = svgPoint(e); drag = { type: "move", box, start: p, x: box.x, y: box.y };
  window.addEventListener("pointermove", onDrag); window.addEventListener("pointerup", endDrag, { once: true });
}
function startResize(e, box) {
  e.preventDefault(); e.stopPropagation(); const p = svgPoint(e);
  drag = { type: "resize", box, start: p, w: box.w, h: box.h };
  window.addEventListener("pointermove", onDrag); window.addEventListener("pointerup", endDrag, { once: true });
}
function onDrag(e) {
  if (!drag) return;
  const p = svgPoint(e), dx = p.x - drag.start.x, dy = p.y - drag.start.y, b = drag.box;
  if (drag.type === "move") {
    b.x = Math.round(Math.max(0, Math.min(activePage.width - b.w, drag.x + dx)));
    b.y = Math.round(Math.max(0, Math.min(activePage.height - b.h, drag.y + dy)));
  } else {
    b.w = Math.round(Math.max(20, Math.min(activePage.width - b.x, drag.w + dx)));
    b.h = Math.round(Math.max(20, Math.min(activePage.height - b.y, drag.h + dy)));
  }
  fillInspector(false); drawBoxes();
}
function endDrag() { drag = null; window.removeEventListener("pointermove", onDrag); fillInspector(); saveSessionToServer(); }

const wrap = $("stageWrap");
wrap.addEventListener("pointerdown", e => {
  if (!activePage) return;
  if (e.target !== wrap && e.target.id !== "mangaImage" && e.target.id !== "overlay") return;
  pan = { x: e.clientX, y: e.clientY, sl: wrap.scrollLeft, st: wrap.scrollTop };
  wrap.classList.add("panning");
  const onPan = ev => { if (!pan) return; wrap.scrollLeft = pan.sl - (ev.clientX - pan.x); wrap.scrollTop = pan.st - (ev.clientY - pan.y); };
  const endPan = () => { pan = null; wrap.classList.remove("panning"); window.removeEventListener("pointermove", onPan); };
  window.addEventListener("pointermove", onPan); window.addEventListener("pointerup", endPan, { once: true });
});

function fillInspector(updateFields = true) {
  const b = selectedBox;
  $("bubbleId").textContent = b ? (b.id || `B${activePage.boxes.indexOf(b) + 1}`) : "—";
  ["coordX", "coordY", "coordW", "coordH", "originalText", "translatedText", "saveBox", "deleteBox"].forEach(id => $(id).disabled = !b);
  if (!b) { $("liveText").textContent = "Klik bubble di gambar untuk edit posisi & teks."; return; }
  if (updateFields) {
    $("coordX").value = b.x; $("coordY").value = b.y; $("coordW").value = b.w; $("coordH").value = b.h;
    $("originalText").value = b.original || ""; $("translatedText").value = b.translation || "";
  }
  $("liveText").textContent = b.translation || "Translation preview will appear here.";
}

function clamp(n, min, max) { return Number.isFinite(n) ? Math.max(min, Math.min(max, n)) : min; }
function applyBoxCoordsOnly() {
  if (!selectedBox || !activePage) return;
  const b = selectedBox;
  b.x = clamp(+$("coordX").value, 0, activePage.width - 1);
  b.y = clamp(+$("coordY").value, 0, activePage.height - 1);
  b.w = clamp(+$("coordW").value, 1, activePage.width - b.x);
  b.h = clamp(+$("coordH").value, 1, activePage.height - b.y);
  b.original = $("originalText").value; b.translation = $("translatedText").value;
  fillInspector(); drawBoxes(); saveSessionToServer();
}

async function applyAndRerender() {
  applyBoxCoordsOnly();
  if (!activePage || !activePage.pageId) return;
  $("typesetStatus").innerHTML = '<i class="dot blue"></i>Typesetting: Rendering...';
  setStatus("Re-rendering", 85);
  try {
    const r = await fetch(`/api/engine/typeset/${activePage.pageId}`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ boxes: activePage.boxes, font_name: $("fontSelect").value, font_size_offset: 0 }),
    });
    const d = await r.json();
    if (!r.ok) throw new Error(d.detail || "Typeset failed");
    activePage.renderedUrl = `/api/engine/image/${activePage.pageId}/rendered?v=${Date.now()}`;
    activePage.confirmed = true;
    viewMode = "typeset";
    $("viewModeBtn").textContent = "View: Typeset";
    $("viewModeBtn").disabled = false;
    setWorkflow("confirmed");
    $("typesetStatus").innerHTML = '<i class="dot green"></i>Typesetting: Done';
    setStatus("Updated", 100);
    renderPages(); renderStage();
    await saveSessionToServer();
  } catch (err) {
    alert(err.message);
  }
}

["coordX", "coordY", "coordW", "coordH"].forEach(id => $(id).addEventListener("change", applyBoxCoordsOnly));
$("originalText").addEventListener("input", () => { if (selectedBox) selectedBox.original = $("originalText").value; });
$("translatedText").addEventListener("input", () => { if (selectedBox) { selectedBox.translation = $("translatedText").value; fillInspector(false); } });
$("saveBox").onclick = applyAndRerender;
$("deleteBox").onclick = () => {
  if (!selectedBox) return;
  activePage.boxes = activePage.boxes.filter(b => b !== selectedBox);
  selectedBox = null; fillInspector(); drawBoxes(); renderPages(); saveSessionToServer();
};
$("addBoxBtn").onclick = () => {
  if (!activePage) return;
  const b = { id: `B${activePage.boxes.length + 1}`, x: Math.round(activePage.width * .25), y: Math.round(activePage.height * .25), w: Math.round(activePage.width * .25), h: Math.round(activePage.height * .12), original: "", translation: "" };
  activePage.boxes.push(b); selectedBox = b; viewMode = "original";
  $("viewModeBtn").textContent = "View: Original";
  fillInspector(); renderStage(); renderPages(); saveSessionToServer();
};

$("viewModeBtn").onclick = () => {
  if (!activePage || !activePage.renderedUrl) return;
  viewMode = viewMode === "original" ? "typeset" : "original";
  $("viewModeBtn").textContent = viewMode === "typeset" ? "View: Typeset" : "View: Original";
  renderStage();
};
$("fitBtn").onclick = () => { zoom = 1; applyStageScale(); };
$("zoomIn").onclick = () => { zoom = Math.min(3, zoom + .2); applyStageScale(); };
$("zoomOut").onclick = () => { zoom = Math.max(.4, zoom - .2); applyStageScale(); };

function setStatus(label, pct) {
  $("processLabel").textContent = label; $("processPct").textContent = pct + "%"; $("processBar").style.width = pct + "%";
}

async function translateSinglePage(p) {
  $("detectStatus").innerHTML = '<i class="dot red"></i>Bubble: Detecting';
  $("ocrStatus").innerHTML = '<i class="dot yellow"></i>OCR: Scanning';
  $("translationStatus").innerHTML = '<i class="dot blue"></i>Translation: Running';
  $("typesetStatus").innerHTML = '<i class="dot blue"></i>Typesetting: Rendering';
  setStatus(`Translating ${p.name}`, 30);

  let fileToUpload = p.file;
  if (!fileToUpload) {
    const resp = await fetch(p.url);
    const blob = await resp.blob();
    fileToUpload = new File([blob], p.name, { type: blob.type || "image/jpeg" });
  }
  const fd = new FormData();
  fd.append("file", fileToUpload, p.name);
  fd.append("translator", $("translatorSelect").value);
  fd.append("target_lang", "IND");
  fd.append("font_name", $("fontSelect").value);
  fd.append("auto_typeset", "true");

  const res = await fetch("/api/engine/detect", { method: "POST", body: fd });
  const data = await res.json();
  if (!res.ok) throw new Error(data.detail || "Translation failed");

  p.pageId = data.page_id;
  p.renderedUrl = `/api/engine/image/${data.page_id}/rendered?v=${Date.now()}`;
  p.confirmed = true;
  p.boxes = (data.boxes || []).map(b => ({ ...b, detecting: true }));

  if (p === activePage) {
    viewMode = "original";
    renderStage();
    setStatus(`Detected ${p.boxes.length} bubbles...`, 80);
    await new Promise(r => setTimeout(r, 850));
  }
  p.boxes.forEach(b => b.detecting = false);

  setWorkflow("confirmed");
  $("detectStatus").innerHTML = `<i class="dot green"></i>Bubble: ${p.boxes.length} found`;
  $("ocrStatus").innerHTML = '<i class="dot green"></i>OCR: Ready';
  $("translationStatus").innerHTML = '<i class="dot green"></i>Translation: Ready';
  $("typesetStatus").innerHTML = '<i class="dot green"></i>Typesetting: Done';
  setStatus("Done", 100);

  if (p === activePage) {
    selectedBox = p.boxes[0] || null;
    viewMode = "typeset";
    $("viewModeBtn").textContent = "View: Typeset";
    $("viewModeBtn").disabled = false;
    renderStage(); fillInspector();
  }
  renderPages();
  await saveSessionToServer();
}

$("detectBtn").onclick = async () => {
  if (!activePage) return;
  $("detectBtn").disabled = true;
  try { await translateSinglePage(activePage); }
  catch (err) { alert(err.message); setStatus("Error", 0); }
  finally { $("detectBtn").disabled = false; }
};

$("translateAllBtn").onclick = async () => {
  if (!pages.length) return;
  $("translateAllBtn").disabled = true;
  try {
    for (let i = 0; i < pages.length; i++) {
      selectPage(pages[i]);
      setStatus(`Translating ${i + 1}/${pages.length}`, Math.round(((i + 0.5) / pages.length) * 100));
      await translateSinglePage(pages[i]);
    }
    setStatus(`All ${pages.length} pages done`, 100);
  } catch (err) {
    alert(err.message);
  } finally {
    $("translateAllBtn").disabled = false;
  }
};

// Import Images / Folder / ZIP / Full NH Gallery
async function importZip(file) {
  try {
    setStatus("Extracting ZIP", 5);
    const zip = await JSZip.loadAsync(file);
    const entries = Object.values(zip.files).filter(f => !f.dir && imageExt.test(f.name)).sort((a, b) => a.name.localeCompare(b.name, undefined, { numeric: true }));
    for (let i = 0; i < entries.length; i++) {
      const blob = await entries[i].async("blob");
      const ext = entries[i].name.split(".").pop().toLowerCase();
      const type = ext === "png" ? "image/png" : ext === "webp" ? "image/webp" : "image/jpeg";
      addImageFile(new File([blob], entries[i].name.split("/").pop(), { type }), entries[i].name);
      setStatus("Extracting ZIP", Math.round((i + 1) / Math.max(entries.length, 1) * 100));
    }
    $("projectNameInput").value = file.name.replace(/\.zip$/i, "");
    setStatus("ZIP imported", 100);
  } catch { alert("Could not read this ZIP archive."); setStatus("Import failed", 0); }
}

async function handlePickedFiles(fileList) {
  const arr = [...fileList].sort(sortFiles);
  for (const f of arr) {
    const low = f.name.toLowerCase();
    if (low.endsWith(".zip") || low.endsWith(".cbz")) {
      await importZip(f);
    } else {
      addImageFile(f, f.webkitRelativePath || f.name, true);
    }
  }
}

bindCenterUpload();
$("addFilesBtn").onclick = () => $("fileInput").click();
$("addFolderBtn").onclick = () => $("folderInput").click();
$("fileInput").onchange = e => { handlePickedFiles(e.target.files); e.target.value = ""; };
$("folderInput").onchange = e => { handlePickedFiles(e.target.files); e.target.value = ""; };

$("importNhBtn").onclick = () => { $("nhErr").classList.add("hidden"); $("nhModal").classList.remove("hidden"); };
$("nhCloseBtn").onclick = () => $("nhModal").classList.add("hidden");
$("nhForm").onsubmit = async e => {
  e.preventDefault();
  $("nhErr").classList.add("hidden");
  $("nhSubmitBtn").disabled = true; $("nhSubmitBtn").textContent = "Mengambil semua halaman...";
  try {
    const res = await fetch("/api/engine/nh/gallery", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ gallery: $("nhGalleryInput").value.trim() }),
    });
    const data = await res.json();
    if (!res.ok) throw new Error(data.detail || "Gagal mengambil galeri NH");
    $("projectNameInput").value = data.title;
    $("nhModal").classList.add("hidden");
    const total = data.pages.length;
    for (let i = 0; i < total; i++) {
      const p = data.pages[i];
      const imgResp = await fetch(`/api/engine/nh/image?url=${encodeURIComponent(p.proxy_url.split("url=")[1] ? decodeURIComponent(p.proxy_url.split("url=")[1]) : "")}`);
      const blob = await imgResp.blob();
      addImageFile(new File([blob], p.filename, { type: blob.type || "image/jpeg" }), p.filename);
      setStatus(`Loading NH ${i + 1}/${total}`, Math.round(((i + 1) / total) * 100));
    }
    setStatus(`NH loaded (${total} pages)`, 100);
  } catch (err) {
    $("nhErr").textContent = err.message;
    $("nhErr").classList.remove("hidden");
  } finally {
    $("nhSubmitBtn").disabled = false; $("nhSubmitBtn").textContent = "Import Semua Halaman";
  }
};

wrap.addEventListener("dragover", e => {
  e.preventDefault();
  const dz = $("dropZone");
  if (dz) dz.classList.add("dragover");
  else wrap.style.outline = "2px dashed #111";
});
wrap.addEventListener("dragleave", () => {
  const dz = $("dropZone");
  if (dz) dz.classList.remove("dragover");
  wrap.style.outline = "";
});
wrap.addEventListener("drop", e => {
  e.preventDefault();
  const dz = $("dropZone");
  if (dz) dz.classList.remove("dragover");
  wrap.style.outline = "";
  handlePickedFiles(e.dataTransfer.files);
});

$("shareSessionBtn").onclick = async () => {
  await saveSessionToServer();
  const url = `${location.origin}/edit/${session.sessionId}`;
  try { await navigator.clipboard.writeText(url); alert(`Link proyek disalin:\n${url}`); }
  catch { prompt("Salin link proyek ini untuk dibagikan:", url); }
};

$("newSessionBtn").onclick = () => { location.href = "/"; };
$("projectNameInput").addEventListener("change", saveSessionToServer);

$("exportBtn").onclick = async () => {
  if (!pages.length) return;
  const zip = new JSZip(), folder = zip.folder("TL-NINONAKANO-export");
  for (let i = 0; i < pages.length; i++) {
    const p = pages[i];
    if (p.renderedUrl) {
      const resp = await fetch(p.renderedUrl);
      folder.file(`page-${String(i + 1).padStart(3, "0")}.png`, await resp.blob());
    } else {
      const resp = await fetch(p.url);
      folder.file(`page-${String(i + 1).padStart(3, "0")}.png`, await resp.blob());
    }
    setStatus("Exporting ZIP", Math.round((i + 1) / pages.length * 100));
  }
  const meta = pages.map((p, i) => ({
    page: i + 1, name: p.name, width: p.width, height: p.height, confirmed: !!p.confirmed,
    bubbles: p.boxes.map(b => ({ id: b.id, x: b.x, y: b.y, width: b.w, height: b.h, original: b.original, translation: b.translation })),
  }));
  folder.file("coordinates.json", JSON.stringify(meta, null, 2));
  const blob = await zip.generateAsync({ type: "blob" });
  const a = document.createElement("a"); a.href = URL.createObjectURL(blob); a.download = "TL-NINONAKANO-export.zip"; a.click(); URL.revokeObjectURL(a.href);
  setStatus("Export complete", 100);
};

loadHealth();
hydrateSession();
