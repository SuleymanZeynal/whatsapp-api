/* Testlər: PDF test bankları, suallar, tam imtahanın quruluşu (quiz_bot). */

const L = "ABCDE";
const qs = { subject: "", q: "", problems: false, offset: 0, items: [], total: 0 };
let SUBJ = {};
let pickedFile = null;

/* ---- ümumi məlumat ---- */
async function loadSummary() {
  let data;
  try { data = await api("/api/quiz/summary"); } catch (err) { toast(err.message, "error"); return; }
  SUBJ = Object.fromEntries(data.subjects.map(s => [s.key, s]));
  const ready = data.subjects.reduce((a, s) => a + s.ready, 0);
  const problems = data.subjects.reduce((a, s) => a + s.problems, 0);
  $("#k-ready").textContent = ready;
  $("#k-problems").textContent = problems;
  $("#k-tests").textContent = data.stats.tests;
  $("#k-avg").textContent = data.stats.tests ? `${data.stats.avg}%` : "–";

  // yükləmə formasındakı fənlər
  const sel = $("#upload-subject");
  const keep = sel.value;
  sel.innerHTML = data.subjects.map(s => `<option value="${esc(s.key)}">${esc(s.emoji)} ${esc(s.name)}</option>`).join("");
  if (keep && SUBJ[keep]) sel.value = keep;

  // tam testin quruluşu
  $("#subj-list").innerHTML = data.subjects.map(s => `
    <div class="subj-row">
      <span class="subj-emoji">${esc(s.emoji)}</span>
      <div class="grow min0">
        <b>${esc(s.name)}</b>
        <div class="muted small">${s.ready} hazır sual${s.problems ? ` · <span class="warn-text">${s.problems} düzəliş lazımdır</span>` : ""}</div>
      </div>
      <label class="count-input" title="Tam testdə bu fəndən sual sayı">
        <input type="number" min="0" max="500" name="count_${esc(s.key)}" value="${s.exam_count}">
        <span>sual</span>
      </label>
    </div>`).join("");
  $("#minutes").value = data.minutes;
  if (document.activeElement !== $("#admins")) $("#admins").value = data.admins.join(", ");
  updateTotal();

  // fənn filtri
  const seg = $("#q-subject");
  seg.innerHTML = `<button type="button" data-v="">Hamısı</button>` +
    data.subjects.map(s => `<button type="button" data-v="${esc(s.key)}">${esc(s.emoji)} ${esc(s.name)}</button>`).join("");
  $$("button", seg).forEach(b => b.classList.toggle("on", b.dataset.v === qs.subject));

  renderSources(data.sources);
}

function updateTotal() {
  const counts = $$("#subj-list input").map(i => Math.min(Number(i.value) || 0, SUBJ[i.name.slice(6)]?.ready ?? 0));
  const wanted = $$("#subj-list input").reduce((a, i) => a + (Number(i.value) || 0), 0);
  const real = counts.reduce((a, b) => a + b, 0);
  $("#subj-total").innerHTML = `Tam test: <b>${wanted} sual</b>` +
    (real < wanted ? ` · bazada hələ yalnız <b>${real}</b> uyğun sual var` : "");
}

function renderSources(list) {
  $("#sources-count").textContent = list.length ? `${list.length} fayl` : "";
  if (!list.length) {
    $("#sources").innerHTML = `<p class="muted small">Hələ PDF yüklənməyib.</p>`;
    return;
  }
  $("#sources").innerHTML = list.map(s => {
    const subj = SUBJ[s.subject] || { name: s.subject, emoji: "📘" };
    return `<div class="source-row" data-id="${s.id}">
      <span class="source-icon">${icon("file")}</span>
      <div class="grow min0">
        <b class="ellipsis">${esc(s.filename)}</b>
        <div class="muted small">${esc(subj.emoji)} ${esc(subj.name)} · ${relTime(new Date(s.created * 1000).toISOString())}
          · ${s.remaining} sual${s.skipped ? ` · ${s.skipped} təkrar buraxılıb` : ""}${s.problems ? ` · <span class="warn-text">${s.problems} problemli</span>` : ""}</div>
      </div>
      <button class="btn ghost danger sm" type="button" data-del-source>${icon("trash")}<span>Sil</span></button>
    </div>`;
  }).join("");
}

/* ---- suallar ---- */
function qHtml(q) {
  const s = SUBJ[q.subject] || { name: q.subject, emoji: "📘" };
  const badges = [
    ...q.issues.map(i => `<span class="tag danger">${esc(i)}</span>`),
    q.active ? "" : `<span class="tag muted-tag">deaktiv</span>`,
    q.options.length ? "" : `<span class="tag info-tag">açıq tipli</span>`,
  ].join("");
  const opts = q.options.length
    ? `<ol class="q-opts">${q.options.map((o, i) => `<li class="${i === q.correct ? "correct" : ""}"><b>${L[i]})</b><span>${esc(o)}</span>${i === q.correct ? icon("check") : ""}</li>`).join("")}</ol>`
    : `<div class="q-open">Cavab: <b>${esc(q.correct_text || "—")}</b></div>`;
  const passage = q.passage ? `<details class="q-passage"><summary>Oxu mətni</summary><p>${esc(q.passage)}</p></details>` : "";
  return `<article class="q-item${q.issues.length || !q.active ? " bad" : ""}" data-id="${q.id}">
    <div class="q-top">
      <span class="q-num">${q.num ? `#${q.num}` : ""}</span>
      <span class="pill quiz-pill">${esc(s.emoji)} ${esc(s.name)}</span>${badges}
      <span class="grow"></span>
      <button class="icon-btn sm" type="button" data-edit title="Redaktə et" aria-label="Redaktə et">${icon("edit")}</button>
      <button class="icon-btn sm danger" type="button" data-del title="Sil" aria-label="Sil">${icon("trash")}</button>
    </div>
    ${passage}
    <p class="q-text">${esc(q.text)}</p>
    ${opts}
  </article>`;
}

function editHtml(q) {
  const rows = [0, 1, 2, 3, 4].map(i => `
    <label class="opt-row">
      <input type="radio" name="correct" value="${i}" ${q.correct === i ? "checked" : ""} aria-label="${L[i]} düzgündür">
      <b>${L[i]})</b>
      <input class="mini-input grow" name="opt${i}" value="${esc(q.options[i] || "")}" placeholder="${i < 2 ? "Variant" : "boş — variant yoxdur"}">
    </label>`).join("");
  return `<form class="q-edit" autocomplete="off">
    <label class="field"><span>Sual</span><textarea name="text" rows="3" required>${esc(q.text)}</textarea></label>
    <details ${q.passage ? "open" : ""}><summary>Oxu mətni (istəyə bağlı)</summary>
      <textarea name="passage" rows="4">${esc(q.passage || "")}</textarea></details>
    <div class="field"><span>Variantlar — düzgün olanı işarələ</span>${rows}</div>
    <label class="field"><span>Açıq tipli sualın cavabı (variantlar boşdursa)</span>
      <input class="mini-input" name="correct_text" value="${esc(q.correct_text || "")}"></label>
    <label class="toggle"><input type="checkbox" name="active" ${q.active ? "checked" : ""}><span>Testlərdə istifadə et</span></label>
    <div class="q-edit-actions">
      <button class="btn primary sm" type="submit">${icon("check")}Saxla</button>
      <button class="btn ghost sm" type="button" data-cancel>Ləğv et</button>
    </div>
  </form>`;
}

async function loadQuestions(reset = true) {
  if (reset) { qs.offset = 0; qs.items = []; }
  const params = new URLSearchParams({ subject: qs.subject, q: qs.q, problems: qs.problems ? 1 : 0, offset: qs.offset });
  let data;
  try { data = await api(`/api/quiz/questions?${params}`); } catch (err) { toast(err.message, "error"); return; }
  qs.items = reset ? data.items : qs.items.concat(data.items);
  qs.total = data.total;
  const list = $("#q-list");
  const html = data.items.map(qHtml).join("");
  if (reset) list.innerHTML = html; else list.insertAdjacentHTML("beforeend", html);
  $("#q-empty").hidden = qs.items.length > 0;
  $("#q-foot").hidden = qs.items.length === 0;
  $("#q-more").hidden = qs.items.length >= qs.total;
  $("#q-count").textContent = `${qs.items.length} / ${qs.total} sual`;
}

function findItem(id) { return qs.items.find(q => q.id === Number(id)); }

async function saveQuestion(form, q) {
  const fd = new FormData(form);
  const filled = [0, 1, 2, 3, 4].map(i => (fd.get(`opt${i}`) || "").trim());
  const picked = fd.get("correct");
  const options = filled.filter(Boolean);
  let correct = null;
  if (picked !== null && filled[Number(picked)]) correct = filled.slice(0, Number(picked)).filter(Boolean).length;
  const body = {
    text: fd.get("text"), passage: fd.get("passage"), options, correct,
    correct_text: fd.get("correct_text"), active: fd.get("active") === "on",
  };
  const data = await api(`/api/quiz/questions/${q.id}`, {
    method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body),
  });
  Object.assign(q, data.item);
  return data.item;
}

/* ---- PDF yükləmə ---- */
function pickFile(file) {
  if (!file) return;
  if (!/\.pdf$/i.test(file.name) && file.type !== "application/pdf") { toast("Yalnız PDF faylı seç.", "error"); return; }
  pickedFile = file;
  $("#drop-title").textContent = file.name;
  $("#drop-sub").textContent = `${(file.size / 1024 / 1024).toFixed(2)} MB · yükləməyə hazırdır`;
  $("#dropzone").classList.add("picked");
  $("#upload-btn").disabled = false;
}

function uploadResultHtml(r) {
  const parts = [
    `<div class="ur-stats"><span class="ur ok">${icon("check")}<b>${r.added}</b> sual əlavə olundu</span>`,
    r.skipped ? `<span class="ur">♻️ <b>${r.skipped}</b> təkrar buraxıldı</span>` : "",
    r.problems ? `<span class="ur bad">${icon("warn")}<b>${r.problems}</b> düzəliş lazımdır</span>` : "",
    `<span class="ur muted">📄 ${r.pages} səhifə · ${r.found} sual tapıldı${r.key_found ? ` · cavab açarı: ${r.key_found}` : ""}</span></div>`,
  ];
  if (r.issues.length) {
    parts.push(`<ul class="ur-issues">${r.issues.slice(0, 12).map(i =>
      `<li><b>${i.num}.</b> ${esc(i.text)} — <span class="warn-text">${esc(i.issues.join(", "))}</span></li>`).join("")}</ul>`);
    parts.push(`<button class="btn ghost sm" type="button" id="show-problems">${icon("edit")}Problemli sualları düzəlt</button>`);
  }
  parts.push(...r.warnings.map(w => `<p class="warn-text small">⚠️ ${esc(w)}</p>`));
  return parts.join("");
}

/* ---- hadisələr ---- */
document.addEventListener("DOMContentLoaded", () => {
  loadSummary().then(() => loadQuestions());

  const dz = $("#dropzone");
  $("#pdf-input").addEventListener("change", e => pickFile(e.target.files[0]));
  ["dragenter", "dragover"].forEach(ev => dz.addEventListener(ev, e => { e.preventDefault(); dz.classList.add("over"); }));
  ["dragleave", "drop"].forEach(ev => dz.addEventListener(ev, e => { e.preventDefault(); dz.classList.remove("over"); }));
  dz.addEventListener("drop", e => pickFile(e.dataTransfer.files[0]));

  $("#upload-mode").addEventListener("click", e => {
    const b = e.target.closest("button");
    if (!b) return;
    $$("#upload-mode button").forEach(x => x.classList.toggle("on", x === b));
  });

  $("#upload-form").addEventListener("submit", async e => {
    e.preventDefault();
    if (!pickedFile) return;
    const btn = $("#upload-btn");
    btn.disabled = true;
    btn.innerHTML = `${icon("refresh")}PDF oxunur…`;
    const fd = new FormData();
    fd.append("file", pickedFile);
    fd.append("subject", $("#upload-subject").value);
    fd.append("mode", $("#upload-mode .on").dataset.v);
    const box = $("#upload-result");
    try {
      const r = await api("/api/quiz/upload", { method: "POST", body: fd });
      box.className = "upload-result ok";
      box.innerHTML = uploadResultHtml(r);
      toast(`${r.added} sual əlavə olundu`);
      await loadSummary();
      await loadQuestions();
    } catch (err) {
      box.className = "upload-result error";
      box.innerHTML = `${icon("alert")}<span>${esc(err.message)}</span>`;
    }
    box.hidden = false;
    btn.innerHTML = `${icon("upload")}Yüklə və sualları çıxar`;
    btn.disabled = false;
  });

  $("#upload-result").addEventListener("click", e => {
    if (!e.target.closest("#show-problems")) return;
    qs.problems = true;
    $("#q-problems").checked = true;
    qs.subject = $("#upload-subject").value;
    $$("#q-subject button").forEach(b => b.classList.toggle("on", b.dataset.v === qs.subject));
    loadQuestions();
    $("#questions-card").scrollIntoView({ behavior: "smooth" });
  });

  $("#subj-list").addEventListener("input", updateTotal);
  $("#settings-form").addEventListener("submit", async e => {
    e.preventDefault();
    try {
      await api("/api/quiz/settings", { method: "POST", body: new FormData(e.target) });
      toast("Saxlandı");
      loadSummary();
    } catch (err) { toast(err.message, "error"); }
  });

  $("#subject-form").addEventListener("submit", async e => {
    e.preventDefault();
    try {
      await api("/api/quiz/subjects", { method: "POST", body: new FormData(e.target) });
      e.target.reset();
      toast("Fənn əlavə olundu");
      loadSummary();
    } catch (err) { toast(err.message, "error"); }
  });

  $("#sources").addEventListener("click", async e => {
    const btn = e.target.closest("[data-del-source]");
    if (!btn) return;
    const row = btn.closest(".source-row");
    const ok = await confirmDialog({
      title: "PDF-i və onun suallarını silmək?",
      text: `«${row.querySelector("b").textContent}» faylından gələn bütün suallar bazadan silinəcək.`,
      ok: "Sil", iconName: "trash",
    });
    if (!ok) return;
    try {
      const r = await api(`/api/quiz/sources/${row.dataset.id}/delete`, { method: "POST" });
      toast(`${r.deleted} sual silindi`);
      loadSummary(); loadQuestions();
    } catch (err) { toast(err.message, "error"); }
  });

  $("#q-subject").addEventListener("click", e => {
    const b = e.target.closest("button");
    if (!b) return;
    qs.subject = b.dataset.v;
    $$("#q-subject button").forEach(x => x.classList.toggle("on", x === b));
    loadQuestions();
  });
  $("#q-problems").addEventListener("change", e => { qs.problems = e.target.checked; loadQuestions(); });
  let timer;
  $("#q-search").addEventListener("input", e => {
    clearTimeout(timer);
    timer = setTimeout(() => { qs.q = e.target.value.trim(); loadQuestions(); }, 300);
  });
  $("#q-more").addEventListener("click", () => { qs.offset = qs.items.length; loadQuestions(false); });

  const list = $("#q-list");
  list.addEventListener("click", async e => {
    const item = e.target.closest(".q-item");
    if (!item) return;
    const q = findItem(item.dataset.id);
    if (e.target.closest("[data-edit]")) {
      item.classList.add("editing");
      item.innerHTML = editHtml(q);
      item.querySelector("textarea").focus();
    } else if (e.target.closest("[data-cancel]")) {
      item.outerHTML = qHtml(q);
    } else if (e.target.closest("[data-del]")) {
      const ok = await confirmDialog({ title: "Sualı silmək?", text: q.text.slice(0, 140), ok: "Sil", iconName: "trash" });
      if (!ok) return;
      try {
        await api(`/api/quiz/questions/${q.id}/delete`, { method: "POST" });
        item.remove();
        qs.items = qs.items.filter(x => x !== q);
        qs.total -= 1;
        $("#q-count").textContent = `${qs.items.length} / ${qs.total} sual`;
        loadSummary();
      } catch (err) { toast(err.message, "error"); }
    }
  });
  list.addEventListener("submit", async e => {
    e.preventDefault();
    const item = e.target.closest(".q-item");
    const q = findItem(item.dataset.id);
    try {
      const updated = await saveQuestion(e.target, q);
      item.outerHTML = qHtml(updated);
      toast(updated.issues.length ? `Saxlandı, amma: ${updated.issues.join(", ")}` : "Sual hazırdır ✓",
            updated.issues.length ? "error" : "success");
      loadSummary();
    } catch (err) { toast(err.message, "error"); }
  });
});
