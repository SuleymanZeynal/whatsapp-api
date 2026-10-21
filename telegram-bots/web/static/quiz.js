/* Testlər: PDF test bankları, suallar, tam imtahanın quruluşu (quiz_bot). */

const L = "ABCDE";
const qs = { subject: "", topic: "", q: "", problems: false, offset: 0, items: [], total: 0 };
let SUBJ = {};
let TOPICS = [];
let topicSubject = "";
let pickedFile = null;

/* ---- ümumi məlumat ---- */
async function loadSummary() {
  let data;
  try { data = await api("/api/quiz/summary"); } catch (err) { toast(err.message, "error"); return; }
  SUBJ = Object.fromEntries(data.subjects.map(s => [s.key, s]));
  TOPICS = data.topics;
  if (!SUBJ[topicSubject]) topicSubject = data.subjects[0]?.key || "";
  const ready = data.subjects.reduce((a, s) => a + s.ready, 0);
  const problems = data.subjects.reduce((a, s) => a + s.problems, 0);
  $("#k-ready").textContent = ready;
  $("#k-problems").textContent = problems;
  $("#mark-badge").hidden = !problems;
  $("#mark-badge").textContent = problems;
  $("#k-tests").textContent = data.stats.tests;
  $("#k-avg").textContent = data.stats.tests ? `${data.stats.avg}%` : "–";

  // yükləmə formasındakı fənlər
  const sel = $("#upload-subject");
  const keep = sel.value;
  sel.innerHTML = data.subjects.map(s => `<option value="${esc(s.key)}">${esc(s.emoji)} ${esc(s.name)}</option>`).join("");
  if (keep && SUBJ[keep]) sel.value = keep;
  fillUploadTopics();
  renderTopics();
  fillTopicFilter();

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

/* ---- mövzular ---- */
function subjectTopics(subject) { return TOPICS.filter(t => t.subject === subject); }

function topicOptions(subject, selected, withMixed) {
  const sel = Number(selected) || 0;
  return (withMixed && Number(selected) === -1 ? `<option value="-1" selected disabled>Qarışıq</option>` : "") +
    `<option value="0"${sel === 0 ? " selected" : ""}>Mövzusuz</option>` +
    subjectTopics(subject).map(t => `<option value="${t.id}"${t.id === sel ? " selected" : ""}>${esc(t.name)}</option>`).join("");
}

function fillUploadTopics(selected) {
  const sel = $("#upload-topic");
  const keep = selected ?? sel.value;
  sel.innerHTML = `<option value="0">— Mövzusuz —</option>` +
    subjectTopics($("#upload-subject").value).map(t => `<option value="${t.id}">${esc(t.name)}</option>`).join("") +
    `<option value="new">➕ Yeni mövzu…</option>`;
  sel.value = $(`option[value="${keep}"]`, sel) && keep !== "new" ? keep : "0";
}

function renderTopics() {
  const seg = $("#t-subject");
  seg.innerHTML = Object.values(SUBJ).map(s =>
    `<button type="button" data-v="${esc(s.key)}" class="${s.key === topicSubject ? "on" : ""}">${esc(s.emoji)} ${esc(s.name)}</button>`).join("");
  const list = subjectTopics(topicSubject);
  $("#topic-list").innerHTML = list.length ? list.map(t => `
    <div class="topic-row" data-id="${t.id}">
      <span class="topic-ico">🗂</span>
      <input class="mini-input grow" value="${esc(t.name)}" maxlength="60" data-rename aria-label="Mövzunun adı">
      <span class="muted small topic-count">${t.ready} hazır${t.total > t.ready ? ` / ${t.total}` : ""} sual</span>
      <button class="btn ghost sm" type="button" data-show>Suallar</button>
      <button class="icon-btn sm danger" type="button" data-del-topic title="Mövzunu sil" aria-label="Mövzunu sil">${icon("trash")}</button>
    </div>`).join("")
    : `<p class="muted small">Bu fəndə hələ mövzu yoxdur. Aşağıdan əlavə et (məs: Məntiq → «Ədədi ardıcıllıqlar», «Cədvəllər»).</p>`;
}

function fillTopicFilter() {
  const sel = $("#q-topic");
  const list = qs.subject ? subjectTopics(qs.subject) : TOPICS;
  sel.innerHTML = `<option value="">Bütün mövzular</option><option value="none">Mövzusuz</option>` +
    list.map(t => `<option value="${t.id}">${qs.subject ? "" : `${esc(SUBJ[t.subject]?.emoji || "")} `}${esc(t.name)}</option>`).join("");
  sel.value = $(`option[value="${qs.topic}"]`, sel) ? qs.topic : "";
  qs.topic = sel.value;
}

async function newTopic(subject) {
  const name = (window.prompt(`Yeni mövzunun adı (${SUBJ[subject]?.name || ""}):`) || "").trim();
  if (!name) return null;
  const r = await post("/api/quiz/topics", { subject, name });
  toast("Mövzu əlavə olundu");
  return r.id;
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
        <b class="ellipsis">${esc(s.filename)}${s.pages ? ` <span class="muted">· səh. ${esc(s.pages)}</span>` : ""}</b>
        <div class="muted small">${esc(subj.emoji)} ${esc(subj.name)} · ${relTime(new Date(s.created * 1000).toISOString())}
          · ${s.remaining} sual${s.skipped ? ` · ${s.skipped} təkrar buraxılıb` : ""}${s.problems ? ` · <span class="warn-text">${s.problems} problemli</span>` : ""}</div>
      </div>
      <label class="src-topic" title="Bu PDF-in bütün suallarının mövzusu">🗂
        <select class="select sm" data-src-topic>${topicOptions(s.subject, s.topic_id, true)}</select></label>
      <button class="btn ghost sm" type="button" data-range-topic title="Sual nömrələrinə görə mövzu ver (məs: 1–25)">1–25</button>
      <button class="btn ghost danger sm" type="button" data-del-source>${icon("trash")}<span>Sil</span></button>
    </div>
    <form class="src-range" data-src-range hidden autocomplete="off">
      <span class="small">Bu PDF-də suallar</span>
      <input class="mini-input" type="number" min="1" name="from" placeholder="1" required>
      <span>—</span>
      <input class="mini-input" type="number" min="1" name="to" placeholder="25" required>
      <span class="small">→</span>
      <select class="select sm" name="topic">${topicOptions(s.subject, 0, false)}</select>
      <button class="btn secondary sm" type="submit">Təyin et</button>
    </form>`;
  }).join("");
}

/* ---- suallar ---- */
function qHtml(q) {
  const s = SUBJ[q.subject] || { name: q.subject, emoji: "📘" };
  const badges = [
    ...q.issues.map(i => `<span class="tag danger">${esc(i)}</span>`),
    q.active ? "" : `<span class="tag muted-tag">deaktiv</span>`,
    q.options.length ? "" : `<span class="tag info-tag">açıq tipli</span>`,
    q.image ? `<span class="tag muted-tag">📷 şəkil</span>` : "",
    q.topic_id ? `<span class="tag info-tag">🗂 ${esc(TOPICS.find(t => t.id === q.topic_id)?.name || "mövzu")}</span>` : "",
  ].join("");
  let opts;
  if (q.image) {
    opts = q.options.length
      ? `<div class="q-chips">${q.options.map((_, i) => `<span class="q-chip${i === q.correct ? " correct" : ""}">${L[i]}</span>`).join("")}
         ${q.correct == null ? `<span class="muted small">düzgün cavab işarələnməyib</span>` : ""}</div>`
      : `<div class="q-open">Cavab: <b>${esc(q.correct_text || "—")}</b></div>`;
  } else {
    opts = q.options.length
      ? `<ol class="q-opts">${q.options.map((o, i) => `<li class="${i === q.correct ? "correct" : ""}"><b>${L[i]})</b><span>${esc(o)}</span>${i === q.correct ? icon("check") : ""}</li>`).join("")}</ol>`
      : `<div class="q-open">Cavab: <b>${esc(q.correct_text || "—")}</b></div>`;
  }
  const passage = q.passage ? `<details class="q-passage"><summary>Oxu mətni</summary><p>${esc(q.passage)}</p></details>` : "";
  return `<article class="q-item${q.issues.length || !q.active ? " bad" : ""}" data-id="${q.id}">
    <div class="q-top">
      <span class="q-num">${q.num ? `#${q.num}` : ""}</span>
      <span class="pill quiz-pill">${esc(s.emoji)} ${esc(s.name)}</span>${badges}
      <span class="grow"></span>
      ${q.image ? `<button class="icon-btn sm" type="button" data-crop title="Şəkli düzəlt (səhv kəsilibsə)" aria-label="Şəkli düzəlt">✂️</button>` : ""}
      <button class="icon-btn sm" type="button" data-edit title="Redaktə et" aria-label="Redaktə et">${icon("edit")}</button>
      <button class="icon-btn sm danger" type="button" data-del title="Sil" aria-label="Sil">${icon("trash")}</button>
    </div>
    ${passage}
    ${q.image ? `<img class="q-img" loading="lazy" src="${qImageUrl(q)}" alt="Sual ${esc(q.num || "")}">` : `<p class="q-text">${esc(q.text)}</p>`}
    ${opts}
  </article>`;
}

function topicField(q) {
  return `<label class="field"><span>Mövzu</span><select class="select" name="topic_id">${topicOptions(q.subject, q.topic_id || 0, false)}</select></label>`;
}

function editImageHtml(q) {
  const radios = q.options.map((_, i) => `<label class="q-chip pick"><input type="radio" name="correct" value="${i}" ${q.correct === i ? "checked" : ""}>${L[i]}</label>`).join("");
  return `<form class="q-edit" autocomplete="off" data-image>
    <img class="q-img" src="${qImageUrl(q)}" alt="">
    ${q.options.length ? `<div class="field"><span>Düzgün cavab</span><div class="q-chips">${radios}</div></div>`
      : `<label class="field"><span>Açıq tipli sualın cavabı (məs: 1,3,5 və ya 1-c, 2-a)</span>
          <input class="mini-input" name="correct_text" value="${esc(q.correct_text || "")}"></label>`}
    ${topicField(q)}
    <label class="toggle"><input type="checkbox" name="active" ${q.active ? "checked" : ""}><span>Testlərdə istifadə et</span></label>
    <div class="q-edit-actions">
      <button class="btn primary sm" type="submit">${icon("check")}Saxla</button>
      <button class="btn ghost sm" type="button" data-cancel>Ləğv et</button>
      <span class="muted small">Variant sayını dəyişmək üçün: ⚡ Cavabları işarələ</span>
    </div>
  </form>`;
}

function editHtml(q) {
  if (q.image) return editImageHtml(q);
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
    ${topicField(q)}
    <label class="toggle"><input type="checkbox" name="active" ${q.active ? "checked" : ""}><span>Testlərdə istifadə et</span></label>
    <div class="q-edit-actions">
      <button class="btn primary sm" type="submit">${icon("check")}Saxla</button>
      <button class="btn ghost sm" type="button" data-cancel>Ləğv et</button>
    </div>
  </form>`;
}

async function loadQuestions(reset = true) {
  if (reset) { qs.offset = 0; qs.items = []; }
  const params = new URLSearchParams({ subject: qs.subject, topic: qs.topic, q: qs.q, problems: qs.problems ? 1 : 0, offset: qs.offset });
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
  if (form.hasAttribute("data-image")) {
    const body = { active: fd.get("active") === "on", topic_id: Number(fd.get("topic_id")) || 0 };
    if (q.options.length) body.correct = fd.get("correct") === null ? null : Number(fd.get("correct"));
    else body.correct_text = fd.get("correct_text");
    return updateQuestion(q, body);
  }
  const filled = [0, 1, 2, 3, 4].map(i => (fd.get(`opt${i}`) || "").trim());
  const picked = fd.get("correct");
  const options = filled.filter(Boolean);
  let correct = null;
  if (picked !== null && filled[Number(picked)]) correct = filled.slice(0, Number(picked)).filter(Boolean).length;
  const body = {
    text: fd.get("text"), passage: fd.get("passage"), options, correct,
    correct_text: fd.get("correct_text"), active: fd.get("active") === "on",
    topic_id: Number(fd.get("topic_id")) || 0,
  };
  return updateQuestion(q, body);
}

async function updateQuestion(q, body) {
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
    r.replaced ? `<span class="ur">🔁 köhnə versiya əvəz olundu${r.carried ? ` · <b>${r.carried}</b> cavab saxlanıldı` : ""}</span>` : "",
    r.problems ? `<span class="ur bad">${icon("warn")}<b>${r.problems}</b> düzəliş lazımdır</span>` : "",
    `<span class="ur muted">📄 ${r.page_range ? `${r.page_range[0]}–${r.page_range[1]}-ci səhifələr` : `${r.pages} səhifə`} · ${r.found} sual tapıldı${r.ocr ? " · 📷 şəkil kimi (OCR)" : ""}${r.key_found ? ` · cavab açarı: ${r.key_found}` : ""}</span></div>`,
  ];
  if (r.ocr && r.problems) {
    parts.push(`<p class="small">Skan PDF-də düzgün cavablar yoxdur — indi onları tez işarələ:</p>
      <button class="btn primary sm" type="button" data-mark-now>⚡ ${r.problems} sualın cavabını işarələ</button>`);
  } else if (r.issues.length) {
    parts.push(`<ul class="ur-issues">${r.issues.slice(0, 12).map(i =>
      `<li><b>${i.num}.</b> ${esc(i.text)} — <span class="warn-text">${esc(i.issues.join(", "))}</span></li>`).join("")}</ul>`);
    parts.push(`<button class="btn ghost sm" type="button" id="show-problems">${icon("edit")}Problemli sualları düzəlt</button>`);
  }
  parts.push(...r.warnings.map(w => `<p class="warn-text small">⚠️ ${esc(w)}</p>`));
  return parts.join("");
}

async function waitJob(id) {
  const bar = $("#upload-progress");
  bar.hidden = false;
  $("#up-fill").style.width = "3%";
  try {
    for (;;) {
      await new Promise(r => setTimeout(r, 1200));
      const j = await api(`/api/quiz/jobs/${id}`);
      if (j.pages) {
        $("#up-fill").style.width = `${Math.max(3, Math.round(100 * j.page / j.pages))}%`;
        $("#up-text").textContent = j.page < j.pages
          ? `Səhifə ${j.page}/${j.pages} oxunur… (skan PDF-də hər səhifə ~3 san.)`
          : "Suallar kəsilir və bazaya yazılır…";
      } else {
        $("#up-text").textContent = "PDF oxunur…";
      }
      if (j.state === "done") return j.result;
      if (j.state === "error") throw new Error(j.error);
    }
  } finally {
    bar.hidden = true;
  }
}

/* ---- OCR vəziyyəti ---- */
async function loadOcr(form) {
  let d;
  try {
    d = form ? await api("/api/quiz/ocr", { method: "POST", body: new FormData(form) }) : await api("/api/quiz/ocr");
  } catch (err) { toast(err.message, "error"); return; }
  $("#ocr-dot").className = `ocr-dot ${d.ready ? "on" : "off"}`;
  $("#ocr-text").innerHTML = d.ready
    ? `Skan PDF-lər üçün OCR hazırdır · Tesseract ${esc(d.version || "")} · dillər: ${esc(d.languages.filter(l => l !== "osd").join(", "))}`
      + (d.languages.includes("aze") ? "" : ` <span class="warn-text">(aze yoxdur — sual şəkilləri yenə də düzgün kəsilir)</span>`)
    : `Skan PDF-lər üçün OCR quraşdırılmayıb <span class="muted">(${esc(d.error || "")})</span>`;
  if (!d.ready) $("#ocr-help").hidden = false;
  if (document.activeElement !== $("#ocr-path")) $("#ocr-path").value = d.configured || "";
  if (form) toast(d.ready ? "OCR hazırdır" : "Tesseract hələ də tapılmır", d.ready ? "success" : "error");
}

/* ---- ⚡ cavabların işarələnməsi ---- */
const mark = { subject: "", queue: [], i: 0, done: 0 };

async function openMark(subject) {
  mark.subject = subject ?? (qs.subject || "");
  const seg = $("#mark-subject");
  seg.innerHTML = `<button type="button" data-v="">Hamısı</button>` + Object.values(SUBJ)
    .map(s => `<button type="button" data-v="${esc(s.key)}">${esc(s.emoji)} ${esc(s.name)}${s.problems ? ` (${s.problems})` : ""}</button>`).join("");
  $$("button", seg).forEach(b => b.classList.toggle("on", b.dataset.v === mark.subject));
  const d = $("#mark-dialog");
  if (!d.open) d.showModal();
  await loadMarkQueue();
}

async function loadMarkQueue() {
  const params = new URLSearchParams({ subject: mark.subject, problems: 1, order: "asc", limit: 200 });
  const data = await api(`/api/quiz/questions?${params}`);
  mark.queue = data.items;
  mark.total = data.total;
  mark.i = 0;
  renderMark();
}

function renderMark() {
  const q = mark.queue[mark.i];
  const left = mark.queue.filter(x => x.issues.length).length + Math.max(0, mark.total - mark.queue.length);
  $("#mark-progress").textContent = q ? `${mark.i + 1} / ${mark.queue.length} · qalıb: ${left}` : "";
  $("#mark-foot").hidden = !q;
  if (!q) {
    $("#mark-body").innerHTML = `<div class="empty">${icon("check")}<b>Hamısı hazırdır 🎉</b>
      <span>Bu fəndə cavabı işarələnməmiş sual qalmadı.</span></div>`;
    return;
  }
  const s = SUBJ[q.subject] || { emoji: "📘", name: q.subject };
  const issues = q.issues.length ? `<span class="tag danger">${esc(q.issues.join(", "))}</span>` : `<span class="tag ok-tag">✓ işarələnib</span>`;
  $("#mark-body").innerHTML = `
    <div class="mark-meta"><span class="pill quiz-pill">${esc(s.emoji)} ${esc(s.name)}</span>
      <span class="q-num">${q.num ? `#${q.num}` : ""}</span>${issues}</div>
    ${q.instruction && !q.image ? `<p class="muted small mark-instr">${esc(q.instruction)}</p>` : ""}
    ${q.image ? `<img class="mark-img" src="${qImageUrl(q)}" alt="">`
      : `<p class="q-text">${esc(q.text)}</p>${q.options.length ? `<ol class="q-opts">${q.options.map((o, i) => `<li><b>${L[i]})</b><span>${esc(o)}</span></li>`).join("")}</ol>` : ""}`}`;
  const n = q.options.length;
  $$("#mark-count button").forEach(b => b.classList.toggle("on", Number(b.dataset.v) === n));
  $("#mark-count").closest(".mark-count").hidden = !q.image;
  $("#mark-letters").innerHTML = q.options.map((_, i) =>
    `<button type="button" class="mark-letter${i === q.correct ? " on" : ""}" data-i="${i}">${L[i]}</button>`).join("");
  $("#mark-letters").hidden = !n;
  $("#mark-open-form").hidden = !!n;
  $("#mark-open-input").value = q.correct_text || "";
  $("#mark-prev").disabled = mark.i === 0;
  $("#mark-crop").hidden = !q.image;
  if (!n) setTimeout(() => $("#mark-open-input").focus(), 50);
}

async function markSet(body) {
  const q = mark.queue[mark.i];
  try {
    await updateQuestion(q, { ...body, active: true });
  } catch (err) { toast(err.message, "error"); return; }
  if (!q.issues.length) markNext(); else renderMark();
}

function markNext() {
  if (mark.i < mark.queue.length - 1) { mark.i += 1; renderMark(); return; }
  loadMarkQueue();  // növbə bitdi — qalanları yenidən gətir
}

/* ---- hadisələr ---- */
document.addEventListener("DOMContentLoaded", () => {
  loadSummary().then(() => loadQuestions());
  loadOcr();
  $("#ocr-toggle").addEventListener("click", () => { $("#ocr-help").hidden = !$("#ocr-help").hidden; });
  $("#ocr-form").addEventListener("submit", e => { e.preventDefault(); loadOcr(e.target); });

  $("#mark-open").addEventListener("click", () => openMark());
  $("#mark-close").addEventListener("click", () => $("#mark-dialog").close());
  $("#mark-dialog").addEventListener("close", () => { loadSummary(); loadQuestions(); });
  $("#mark-subject").addEventListener("click", e => {
    const b = e.target.closest("button");
    if (!b) return;
    mark.subject = b.dataset.v;
    $$("#mark-subject button").forEach(x => x.classList.toggle("on", x === b));
    loadMarkQueue();
  });
  $("#mark-letters").addEventListener("click", e => {
    const b = e.target.closest("[data-i]");
    if (b) markSet({ correct: Number(b.dataset.i) });
  });
  $("#mark-count").addEventListener("click", async e => {
    const b = e.target.closest("button");
    if (!b) return;
    const q = mark.queue[mark.i];
    try { await updateQuestion(q, { option_count: Number(b.dataset.v) }); } catch (err) { toast(err.message, "error"); }
    renderMark();
  });
  $("#mark-open-form").addEventListener("submit", e => {
    e.preventDefault();
    const v = $("#mark-open-input").value.trim();
    if (v) markSet({ correct_text: v });
  });
  $("#mark-prev").addEventListener("click", () => { if (mark.i > 0) { mark.i -= 1; renderMark(); } });
  $("#mark-skip").addEventListener("click", markNext);
  $("#mark-crop").addEventListener("click", () => {
    const q = mark.queue[mark.i];
    if (q) openCrop(q, () => renderMark());
  });
  $("#mark-del").addEventListener("click", async () => {
    const q = mark.queue[mark.i];
    if (!q || !(await confirmDialog({ title: "Bu sualı silmək?", text: "Səhv kəsilmiş və ya sual olmayan hissədirsə sil.", ok: "Sil", iconName: "trash" }))) return;
    try { await api(`/api/quiz/questions/${q.id}/delete`, { method: "POST" }); } catch (err) { toast(err.message, "error"); return; }
    mark.queue.splice(mark.i, 1);
    if (mark.i >= mark.queue.length) mark.i = Math.max(0, mark.queue.length - 1);
    renderMark();
  });
  document.addEventListener("keydown", e => {
    if (!$("#mark-dialog").open || $("#crop-dialog").open || e.target.matches("input, textarea")) return;
    const q = mark.queue[mark.i];
    if (!q) return;
    const k = e.key.toUpperCase();
    let idx = "ABCDE".indexOf(k);
    if (idx < 0 && /^[1-5]$/.test(e.key)) idx = Number(e.key) - 1;
    if (idx >= 0 && idx < q.options.length) { e.preventDefault(); markSet({ correct: idx }); }
    else if (e.key === "ArrowRight") markNext();
    else if (e.key === "ArrowLeft" && mark.i > 0) { mark.i -= 1; renderMark(); }
    else if (e.key === "Delete") $("#mark-del").click();
  });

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
    fd.append("images", $("#upload-images").checked ? "1" : "0");
    fd.append("topic", Number($("#upload-topic").value) || "");
    fd.append("page_start", $("#page-start").value.trim());
    fd.append("page_end", $("#page-end").value.trim());
    const box = $("#upload-result");
    box.hidden = true;
    try {
      const { job } = await api("/api/quiz/upload", { method: "POST", body: fd });
      const r = await waitJob(job);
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
    if (e.target.closest("[data-mark-now]")) { openMark($("#upload-subject").value); return; }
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
    const rng = e.target.closest("[data-range-topic]");
    if (rng) { const f = rng.closest(".source-row").nextElementSibling; f.hidden = !f.hidden; return; }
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
    fillTopicFilter();
    loadQuestions();
  });
  $("#q-topic").addEventListener("change", e => { qs.topic = e.target.value; loadQuestions(); });

  /* mövzular */
  $("#upload-subject").addEventListener("change", () => fillUploadTopics("0"));
  $("#upload-topic").addEventListener("change", async e => {
    if (e.target.value !== "new") return;
    try {
      const id = await newTopic($("#upload-subject").value);
      if (id) { await loadSummary(); fillUploadTopics(String(id)); } else fillUploadTopics("0");
    } catch (err) { toast(err.message, "error"); fillUploadTopics("0"); }
  });
  $("#t-subject").addEventListener("click", e => {
    const b = e.target.closest("button");
    if (!b) return;
    topicSubject = b.dataset.v;
    renderTopics();
  });
  $("#topic-form").addEventListener("submit", async e => {
    e.preventDefault();
    try {
      await post("/api/quiz/topics", { subject: topicSubject, name: e.target.name.value.trim() });
      e.target.reset();
      toast("Mövzu əlavə olundu");
      loadSummary();
    } catch (err) { toast(err.message, "error"); }
  });
  $("#topic-list").addEventListener("change", async e => {
    if (!e.target.matches("[data-rename]")) return;
    const id = e.target.closest(".topic-row").dataset.id;
    try { await post(`/api/quiz/topics/${id}`, { name: e.target.value.trim() }); toast("Adı dəyişdi"); loadSummary(); }
    catch (err) { toast(err.message, "error"); }
  });
  $("#topic-list").addEventListener("click", async e => {
    const row = e.target.closest(".topic-row");
    if (!row) return;
    if (e.target.closest("[data-show]")) {
      qs.subject = topicSubject; qs.topic = row.dataset.id; qs.problems = false; $("#q-problems").checked = false;
      $$("#q-subject button").forEach(x => x.classList.toggle("on", x.dataset.v === qs.subject));
      fillTopicFilter();
      $("#q-topic").value = qs.topic;
      loadQuestions();
      $("#questions-card").scrollIntoView({ behavior: "smooth" });
    } else if (e.target.closest("[data-del-topic]")) {
      const ok = await confirmDialog({ title: "Mövzunu silmək?", text: "Suallar silinmir — sadəcə mövzusuz qalır.", ok: "Sil", iconName: "trash" });
      if (!ok) return;
      try { await api(`/api/quiz/topics/${row.dataset.id}/delete`, { method: "POST" }); toast("Mövzu silindi"); loadSummary(); loadQuestions(); }
      catch (err) { toast(err.message, "error"); }
    }
  });
  const assign = body => api("/api/quiz/assign-topic", {
    method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body),
  });
  $("#sources").addEventListener("change", async e => {
    if (!e.target.matches("[data-src-topic]")) return;
    const id = Number(e.target.closest(".source-row").dataset.id);
    try { const r = await assign({ source_id: id, topic_id: Number(e.target.value) }); toast(`${r.updated} suala mövzu verildi`); loadSummary(); loadQuestions(); }
    catch (err) { toast(err.message, "error"); }
  });
  $("#sources").addEventListener("submit", async e => {
    if (!e.target.matches("[data-src-range]")) return;
    e.preventDefault();
    const id = Number(e.target.previousElementSibling.dataset.id);
    const f = e.target;
    try {
      const r = await assign({ source_id: id, topic_id: Number(f.topic.value), num_from: f.from.value, num_to: f.to.value });
      toast(`${r.updated} sual (${f.from.value}–${f.to.value}) mövzuya verildi`);
      loadSummary(); loadQuestions();
    } catch (err) { toast(err.message, "error"); }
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
    if (e.target.closest("[data-crop]")) {
      openCrop(q, updated => { item.outerHTML = qHtml(Object.assign(q, updated)); });
    } else if (e.target.closest("[data-edit]")) {
      item.classList.add("editing");
      item.innerHTML = editHtml(q);
      item.querySelector("textarea")?.focus();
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
