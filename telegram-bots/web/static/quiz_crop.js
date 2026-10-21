/* Səhv kəsilmiş sualın şəklini PDF səhifəsində əl ilə düzəltmək (Testlər səhifəsi). */

const crop = { q: null, info: null, page: 0, rects: [], original: [], sel: -1, drag: null, onSaved: null,
  cond: null, originalCond: null };

function qImageUrl(q) {
  return `/api/quiz/image/${q.id}?v=${encodeURIComponent(q.image || "")}`;
}

async function openCrop(q, onSaved) {
  let info;
  try { info = await api(`/api/quiz/questions/${q.id}/crop`); } catch (err) { toast(err.message, "error"); return; }
  Object.assign(crop, {
    q, info, onSaved, sel: -1,
    rects: info.rects.map(r => r.slice()),
    original: info.rects.map(r => r.slice()),
    page: info.rects.length ? info.rects[0][0] : 0,
    cond: info.condition, originalCond: info.condition,
  });
  renderCond();
  $("#crop-num").textContent = q.num ? `· sual #${q.num}` : "";
  const d = $("#crop-dialog");
  if (!d.open) d.showModal();
  showCropPage();
}

function showCropPage() {
  const img = $("#crop-img");
  img.onload = () => renderCropRects();
  img.src = `/api/quiz/sources/${crop.info.source_id}/page/${crop.page}.png`;
  $("#crop-page").textContent = `səhifə ${crop.page + 1} / ${crop.info.pages}`;
  $("#crop-prev").disabled = crop.page <= 0;
  $("#crop-next").disabled = crop.page >= crop.info.pages - 1;
  renderCropRects();
  const first = crop.rects.find(r => r[0] === crop.page);
  if (first) {  // çərçivə görünsün
    setTimeout(() => {
      const body = $("#crop-body");
      const scale = $("#crop-stage").clientWidth / crop.info.width;
      body.scrollTop = Math.max(0, first[2] * scale - 80);
    }, 60);
  }
}

function orderedRects() {
  const w = crop.info.width;
  return crop.rects
    .map((r, i) => ({ r, i }))
    .sort((a, b) => a.r[0] - b.r[0] || (a.r[1] > w / 2) - (b.r[1] > w / 2) || a.r[2] - b.r[2]);
}

function renderCropRects() {
  const stage = $("#crop-stage");
  $$(".crop-rect", stage).forEach(el => el.remove());
  const { width: W, height: H } = crop.info;
  const order = orderedRects().map(o => o.i);
  crop.rects.forEach((r, i) => {
    if (r[0] !== crop.page) return;
    const el = document.createElement("div");
    el.className = `crop-rect${i === crop.sel ? " sel" : ""}`;
    el.dataset.i = i;
    el.style.left = `${(r[1] / W) * 100}%`;
    el.style.top = `${(r[2] / H) * 100}%`;
    el.style.width = `${((r[3] - r[1]) / W) * 100}%`;
    el.style.height = `${((r[4] - r[2]) / H) * 100}%`;
    el.innerHTML = `<span class="crop-badge">${order.indexOf(i) + 1}</span>` +
      ["n", "s", "e", "w", "nw", "ne", "sw", "se"].map(h => `<i class="crop-h h-${h}" data-h="${h}"></i>`).join("");
    stage.appendChild(el);
  });
  const others = crop.rects.filter(r => r[0] !== crop.page).map(r => r[0] + 1);
  $("#crop-parts").textContent = `${crop.rects.length} hissə` +
    (others.length ? ` · digər səhifələrdə: ${[...new Set(others)].join(", ")}` : "");
  $("#crop-del").disabled = crop.sel < 0;
  $("#crop-cond-save").disabled = crop.sel < 0;
  $("#crop-save").disabled = !crop.rects.length;
}

function pagePoint(e) {
  const box = $("#crop-stage").getBoundingClientRect();
  return [
    Math.max(0, Math.min(crop.info.width, (e.clientX - box.left) / box.width * crop.info.width)),
    Math.max(0, Math.min(crop.info.height, (e.clientY - box.top) / box.height * crop.info.height)),
  ];
}

function cropPointerDown(e) {
  if (e.button > 0) return;
  const [x, y] = pagePoint(e);
  const rectEl = e.target.closest(".crop-rect");
  if (rectEl) {
    const i = Number(rectEl.dataset.i);
    crop.sel = i;
    crop.drag = { mode: e.target.dataset.h || "move", i, x, y, start: crop.rects[i].slice() };
  } else {
    crop.rects.push([crop.page, x, y, x, y]);
    crop.sel = crop.rects.length - 1;
    crop.drag = { mode: "se", i: crop.sel, x, y, start: crop.rects[crop.sel].slice(), fresh: true };
  }
  e.preventDefault();
  $("#crop-stage").setPointerCapture(e.pointerId);
  renderCropRects();
}

function cropPointerMove(e) {
  const g = crop.drag;
  if (!g) return;
  const [x, y] = pagePoint(e);
  const dx = x - g.x, dy = y - g.y;
  const [p, x0, y0, x1, y1] = g.start;
  const r = crop.rects[g.i];
  const W = crop.info.width, H = crop.info.height;
  if (g.mode === "move") {
    const mx = Math.max(-x0, Math.min(W - x1, dx)), my = Math.max(-y0, Math.min(H - y1, dy));
    crop.rects[g.i] = [p, x0 + mx, y0 + my, x1 + mx, y1 + my];
  } else {
    if (g.mode.includes("n")) r[2] = y0 + dy;
    if (g.mode.includes("s")) r[4] = y1 + dy;
    if (g.mode.includes("w")) r[1] = x0 + dx;
    if (g.mode.includes("e")) r[3] = x1 + dx;
  }
  renderCropRects();
}

function cropPointerUp() {
  const g = crop.drag;
  if (!g) return;
  crop.drag = null;
  const r = crop.rects[g.i];
  const [p, a, b, c, d] = r;
  crop.rects[g.i] = [p, Math.round(Math.min(a, c)), Math.round(Math.min(b, d)), Math.round(Math.max(a, c)), Math.round(Math.max(b, d))];
  const n = crop.rects[g.i];
  if (g.fresh && (n[3] - n[1] < 30 || n[4] - n[2] < 30)) {  // sadəcə klik idi — seçimi götür
    crop.rects.splice(g.i, 1);
    crop.sel = -1;
  }
  renderCropRects();
}

async function saveCrop() {
  const rects = orderedRects().map(o => o.r.map(Math.round));
  const btn = $("#crop-save");
  btn.disabled = true;
  try {
    const r = await api(`/api/quiz/questions/${crop.q.id}/crop`, {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ rects, cond_id: crop.cond ? crop.cond.id : null }),
    });
    Object.assign(crop.q, r.item);
    toast("Şəkil yeniləndi ✓");
    $("#crop-dialog").close();
    if (crop.onSaved) crop.onSaved(r.item);
  } catch (err) { toast(err.message, "error"); }
  btn.disabled = false;
}

/* ---- şərt ---- */
function renderCond() {
  const c = crop.cond;
  $("#crop-cond-img").hidden = !c;
  if (c) $("#crop-cond-img").src = c.image_url;
  $("#crop-cond-none").hidden = !!c;
  $("#crop-cond-x").hidden = !c;
  $("#crop-cond-pick").textContent = c ? "🔁 Şərti dəyiş" : "➕ Şərt əlavə et";
}

async function openCondPicker() {
  let d;
  try { d = await api(`/api/quiz/conditions?subject=${encodeURIComponent(crop.info.subject)}`); }
  catch (err) { toast(err.message, "error"); return; }
  const s = (typeof SUBJ !== "undefined" && SUBJ[crop.info.subject]) || { name: crop.info.subject, emoji: "" };
  $("#cond-subject").textContent = `${s.emoji} ${s.name} · ${d.items.length} şərt`;
  $("#cond-list").innerHTML = d.items.length ? d.items.map(c => `
    <div class="cond-card${crop.cond && crop.cond.id === c.id ? " on" : ""}" data-id="${c.id}">
      <img src="${esc(c.image_url)}" alt="" loading="lazy">
      <div class="cond-meta"><span class="muted small">${c.used} sualda</span><span class="grow"></span>
        <button class="btn primary sm" type="button" data-pick>Seç</button>
        <button class="icon-btn sm danger" type="button" data-del-cond title="Siyahıdan sil" aria-label="Siyahıdan sil">${icon("trash")}</button></div>
    </div>`).join("")
    : `<div class="empty">${icon("file")}<b>Hələ şərt yoxdur</b>
        <span>Səhifədə şərtin üstünə çərçivə çək, seç və «📌 Seçilmiş hissə — şərt» bas.
        PDF yükləyəndə tapılan ortaq şərtlər də bura avtomatik düşür.</span></div>`;
  crop.condItems = d.items;
  const dlg = $("#cond-dialog");
  if (!dlg.open) dlg.showModal();
}

async function saveSelectionAsCond() {
  if (crop.sel < 0) return;
  const r = crop.rects[crop.sel].map(Math.round);
  try {
    const d = await api("/api/quiz/conditions", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ question_id: crop.q.id, rect: r }),
    });
    crop.cond = d.item;
    crop.rects.splice(crop.sel, 1);  // şərt artıq ayrıca — sualın hissəsi deyil
    crop.sel = -1;
    renderCond();
    renderCropRects();
    toast("Şərt saxlandı və bu suala əlavə olundu — «Yadda saxla» bas");
  } catch (err) { toast(err.message, "error"); }
}

document.addEventListener("DOMContentLoaded", () => {
  const stage = $("#crop-stage");
  if (!stage) return;
  stage.addEventListener("pointerdown", cropPointerDown);
  stage.addEventListener("pointermove", cropPointerMove);
  stage.addEventListener("pointerup", cropPointerUp);
  stage.addEventListener("pointercancel", cropPointerUp);
  $("#crop-prev").addEventListener("click", () => { if (crop.page > 0) { crop.page -= 1; crop.sel = -1; showCropPage(); } });
  $("#crop-next").addEventListener("click", () => { if (crop.page < crop.info.pages - 1) { crop.page += 1; crop.sel = -1; showCropPage(); } });
  $("#crop-close").addEventListener("click", () => $("#crop-dialog").close());
  $("#crop-del").addEventListener("click", () => {
    if (crop.sel < 0) return;
    crop.rects.splice(crop.sel, 1);
    crop.sel = -1;
    renderCropRects();
  });
  $("#crop-cond-pick").addEventListener("click", openCondPicker);
  $("#crop-cond-x").addEventListener("click", () => { crop.cond = null; renderCond(); });
  $("#crop-cond-save").addEventListener("click", saveSelectionAsCond);
  $("#cond-close").addEventListener("click", () => $("#cond-dialog").close());
  $("#cond-list").addEventListener("click", async e => {
    const card = e.target.closest(".cond-card");
    if (!card) return;
    const item = crop.condItems.find(c => c.id === Number(card.dataset.id));
    if (e.target.closest("[data-del-cond]")) {
      const ok = await confirmDialog({ title: "Şərti siyahıdan silmək?",
        text: "Artıq əlavə olunduğu sualların şəkilləri dəyişmir.", ok: "Sil", iconName: "trash" });
      if (!ok) return;
      try { await api(`/api/quiz/conditions/${item.id}/delete`, { method: "POST" }); } catch (err) { toast(err.message, "error"); return; }
      if (crop.cond && crop.cond.id === item.id) { crop.cond = null; renderCond(); }
      openCondPicker();
      return;
    }
    crop.cond = item;  // kartın istənilən yerinə klik — seç
    renderCond();
    $("#cond-dialog").close();
    toast("Şərt əlavə olundu — «Yadda saxla» bas");
  });
  $("#crop-reset").addEventListener("click", () => {
    crop.cond = crop.originalCond;
    renderCond();
    crop.rects = crop.original.map(r => r.slice());
    crop.sel = -1;
    crop.page = crop.rects.length ? crop.rects[0][0] : crop.page;
    showCropPage();
  });
  $("#crop-save").addEventListener("click", saveCrop);
  document.addEventListener("keydown", e => {
    if (!$("#crop-dialog").open || $("#cond-dialog").open) return;
    if ((e.key === "Delete" || e.key === "Backspace") && crop.sel >= 0 && !e.target.matches("input, textarea")) {
      e.preventDefault();
      e.stopPropagation();
      $("#crop-del").click();
    }
  }, true);
});
