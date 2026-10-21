/* Toplu mesaj: botların istifadəçilərinə mesaj, fayl, link düyməsi. */

const BOT_LABEL = {};
const STATUS = {
  running: ["Göndərilir", "info"], done: ["Bitdi", "ok"], cancelled: ["Dayandırıldı", "muted"],
  error: ["Xəta", "bad"], interrupted: ["Yarımçıq qaldı", "bad"],
};
let picked = null;
let previewUrl = null;
let historyTimer = null;

function fileSize(n) {
  return n >= 1024 * 1024 ? `${(n / 1024 / 1024).toFixed(1)} MB` : `${Math.max(1, Math.round(n / 1024))} KB`;
}

function selectedBots() { return $$("#bc-bots input:checked").map(i => i.value); }

/* ---- alıcılar ---- */
async function loadAudience() {
  const params = new URLSearchParams({ bots: selectedBots().join(","), days: $("#bc-days").value,
    dedupe: $("#bc-dedupe").checked ? 1 : 0 });
  let d;
  try { d = await api(`/api/broadcast/audience?${params}`); } catch (err) { toast(err.message, "error"); return; }
  let changed = false;
  $$("#bc-bots .bc-bot").forEach(el => {
    const key = el.dataset.bot;
    const n = d.bots_all[key] || 0;
    const input = el.querySelector("input");
    el.querySelector("[data-count]").textContent = d.tokens[key] ? `${n} istifadəçi` : "token yoxdur";
    el.classList.toggle("disabled", !d.tokens[key]);
    input.disabled = !d.tokens[key];
    if (!d.tokens[key] && input.checked) { input.checked = false; changed = true; }  // tokensiz bot göndərə bilməz
  });
  if (changed) return loadAudience();
  $("#bc-total").textContent = d.total ? `${d.total} nəfərə gedəcək` : "Göndəriləcək istifadəçi yoxdur";
  const ex = d.excluded;
  const notes = [
    ex.duplicates ? `${ex.duplicates} təkrar (bir neçə botdan istifadə edən)` : "",
    ex.unreachable ? `${ex.unreachable} botu bloklayıb` : "",
    ex.blocked ? `${ex.blocked} paneldə bloklanıb` : "",
  ].filter(Boolean);
  $("#bc-excluded").textContent = notes.length ? `Çıxarıldı: ${notes.join(" · ")}` : "";
  $("#bc-send").disabled = !d.total;
}

/* ---- önizləmə ---- */
function renderText(raw, html) {
  const text = raw.replaceAll("{ad}", "Elvin");
  if (!html) return esc(text).replace(/\n/g, "<br>");
  // Telegram-ın icazə verdiyi sadə teqlər; qalanı mətn kimi göstərilir
  const safe = esc(text)
    .replace(/&lt;(\/?)(b|strong|i|em|u|s|code|pre)&gt;/g, "<$1$2>")
    .replace(/&lt;a href=&quot;(https?:\/\/[^&]+)&quot;&gt;(.*?)&lt;\/a&gt;/g, '<a href="$1" target="_blank" rel="noopener">$2</a>');
  return safe.replace(/\n/g, "<br>");
}

function updatePreview() {
  const raw = $("#bc-text").value;
  const limit = picked ? 1024 : 4096;
  $("#bc-chars").textContent = `${raw.length} / ${limit}`;
  $("#bc-chars").classList.toggle("warn-text", raw.length > limit);
  $("#bc-text").maxLength = 4096;
  $("#bc-preview-text").innerHTML = raw.trim() ? renderText(raw, $("#bc-html").checked) : (picked ? "" : '<span class="muted">Mətn yaz…</span>');
  const media = $("#bc-preview-media");
  media.hidden = !picked;
  if (picked) {
    if (picked.type.startsWith("image/")) media.innerHTML = `<img src="${previewUrl}" alt="">`;
    else if (picked.type.startsWith("video/")) media.innerHTML = `<video src="${previewUrl}" muted></video>`;
    else media.innerHTML = `<div class="bc-doc">${icon("file")}<span><b>${esc(picked.name)}</b><small>${fileSize(picked.size)}</small></span></div>`;
  }
  const bt = $("#bc-btn-text").value.trim();
  $("#bc-preview-btn").hidden = !bt;
  $("#bc-preview-btn").innerHTML = `${esc(bt)} ${icon("link")}`;
}

function setFile(file) {
  if (previewUrl) URL.revokeObjectURL(previewUrl);
  picked = file || null;
  previewUrl = picked ? URL.createObjectURL(picked) : null;
  if (picked && picked.size > 50 * 1024 * 1024) {
    toast("Fayl çox böyükdür — Telegram botu 50 MB-a qədər göndərə bilir.", "error");
    picked = null;
  }
  $("#bc-chip").hidden = !picked;
  $("#bc-file-name").textContent = picked ? `${picked.name} · ${fileSize(picked.size)}` : "";
  if (!picked) $("#bc-file").value = "";
  updatePreview();
}

/* ---- tarixçə ---- */
function jobHtml(j) {
  const [label, cls] = STATUS[j.status] || [j.status, "muted"];
  const done = j.sent + j.blocked + j.failed;
  const pct = j.total ? Math.round(100 * done / j.total) : 0;
  const bots = j.bots.map(b => BOT_LABEL[b] || b).join(", ");
  const preview = j.text ? esc(j.text.slice(0, 140)) + (j.text.length > 140 ? "…" : "") : `<span class="muted">${esc(j.file_name || "")}</span>`;
  return `<article class="bc-job" data-id="${j.id}">
    <div class="bc-job-top">
      <span class="bc-status ${cls}">${label}</span>
      <span class="muted small">${relTime(j.created)} · ${esc(bots)}${j.file_name ? ` · 📎 ${esc(j.file_name)}` : ""}</span>
      <span class="grow"></span>
      ${j.status === "running" ? `<button class="btn ghost danger sm" type="button" data-cancel>${icon("stop")}Dayandır</button>` : ""}
    </div>
    <p class="bc-job-text">${preview}</p>
    <div class="up-bar"><span style="width:${pct}%"></span></div>
    <div class="bc-job-stats small">
      <span>📬 ${done} / ${j.total}</span>
      <span class="ok-text">✅ ${j.sent} çatdı</span>
      ${j.blocked ? `<span class="muted">🚫 ${j.blocked} botu bloklayıb</span>` : ""}
      ${j.failed ? `<span class="warn-text">❌ ${j.failed} alınmadı</span>` : ""}
    </div>
    ${j.error ? `<p class="warn-text small">${esc(j.error)}</p>` : ""}
  </article>`;
}

async function loadHistory() {
  let d;
  try { d = await api("/api/broadcasts"); } catch (err) { return; }
  $("#bc-history").innerHTML = d.items.length ? d.items.map(jobHtml).join("")
    : `<p class="muted small">Hələ toplu mesaj göndərilməyib.</p>`;
  const running = d.items.some(j => j.status === "running");
  clearTimeout(historyTimer);
  if (running) historyTimer = setTimeout(loadHistory, 1500);
  $("#bc-send").dataset.busy = running ? "1" : "";
}

/* ---- hadisələr ---- */
document.addEventListener("DOMContentLoaded", () => {
  $$("#bc-bots .bc-bot").forEach(el => { BOT_LABEL[el.dataset.bot] = el.querySelector("b").textContent; });
  loadAudience();
  loadHistory();
  updatePreview();

  $("#bc-bots").addEventListener("change", loadAudience);
  $("#bc-days").addEventListener("change", loadAudience);
  $("#bc-dedupe").addEventListener("change", loadAudience);
  ["#bc-text", "#bc-btn-text", "#bc-btn-url"].forEach(sel => $(sel).addEventListener("input", updatePreview));
  $("#bc-html").addEventListener("change", updatePreview);
  $("#bc-file").addEventListener("change", e => setFile(e.target.files[0]));
  $("#bc-file-x").addEventListener("click", () => setFile(null));

  $("#bc-history").addEventListener("click", async e => {
    const btn = e.target.closest("[data-cancel]");
    if (!btn) return;
    await api(`/api/broadcasts/${btn.closest(".bc-job").dataset.id}/cancel`, { method: "POST" }).catch(err => toast(err.message, "error"));
    toast("Dayandırılır…");
    loadHistory();
  });

  $("#bc-form").addEventListener("submit", async e => {
    e.preventDefault();
    if ($("#bc-send").dataset.busy) { toast("Əvvəlki göndəriş hələ davam edir.", "error"); return; }
    const total = $("#bc-total").textContent;
    const ok = await confirmDialog({
      title: "Toplu mesajı göndərmək?",
      text: `${total}. Göndərilən mesajı geri qaytarmaq olmur.`,
      ok: "Göndər", iconName: "send",
    });
    if (!ok) return;
    const fd = new FormData();
    fd.append("bots", selectedBots().join(","));
    fd.append("days", $("#bc-days").value);
    fd.append("dedupe", $("#bc-dedupe").checked ? "1" : "0");
    fd.append("text", $("#bc-text").value);
    fd.append("html", $("#bc-html").checked ? "1" : "0");
    fd.append("button_text", $("#bc-btn-text").value);
    fd.append("button_url", $("#bc-btn-url").value);
    if (picked) fd.append("file", picked);
    const btn = $("#bc-send");
    btn.disabled = true;
    try {
      const r = await api("/api/broadcast", { method: "POST", body: fd });
      toast(`Göndəriş başladı: ${r.total} nəfər`);
      $("#bc-text").value = "";
      setFile(null);
      loadHistory();
    } catch (err) {
      toast(err.message, "error");
    }
    btn.disabled = false;
  });
});
