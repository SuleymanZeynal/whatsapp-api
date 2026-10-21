/* Test nəticələri: bitmiş testlər, istifadəçilər üzrə, ən çətin suallar. */

const nf = new Intl.NumberFormat("az");
const st = { tab: "tests", subject: "", mode: "", q: "", user: null, items: [], total: 0, detail: null, filter: "" };
let SUBJECTS = {};

function who(it) {
  const u = it.user || {};
  return [u.first_name, u.last_name].filter(Boolean).join(" ") || (u.username ? `@${u.username}` : `ID ${it.user_id}`);
}
function ava(it) {
  const initial = (who(it).replace("@", "").trim().charAt(0) || "?").toUpperCase();
  return `<span class="uava" style="--hue:${(Number(it.user_id) * 47) % 360}">${esc(initial)}</span>`;
}
function userCell(it) {
  const u = it.user || {};
  return `<div class="user">${ava(it)}<div class="min0"><div class="name">${esc(who(it))}</div>
    <div class="meta">${u.username ? `@${esc(u.username)} · ` : ""}ID ${it.user_id}</div></div></div>`;
}
function tone(p) { return p >= 85 ? "good" : p >= 60 ? "mid" : "low"; }
function bar(p) {
  return `<div class="r-score ${tone(p)}"><div class="r-bar"><span style="width:${Math.max(2, p)}%"></span></div><b>${p}%</b></div>`;
}
function dur(sec) {
  sec = Math.max(0, Math.round(sec || 0));
  const h = Math.floor(sec / 3600), m = Math.floor(sec % 3600 / 60), s = sec % 60;
  return h ? `${h}:${String(m).padStart(2, "0")}:${String(s).padStart(2, "0")}` : `${m}:${String(s).padStart(2, "0")}`;
}
function title(it) {
  if (it.kind === "full") return "📝 Tam magistr testi";
  if (it.kind === "mistakes") return "🔁 Səhvlər üzrə təkrar";
  const s = SUBJECTS[it.subject] || { emoji: "📚", name: it.subject };
  return `${esc(s.emoji)} ${esc(s.name)}${it.topic ? ` <span class="muted">· 🗂 ${esc(it.topic)}</span>` : ""}`;
}
function iso(ts) { return new Date(ts * 1000).toISOString(); }

/* ---- testlər ---- */
function rowHtml(it) {
  const p = Math.round(100 * (it.correct || 0) / it.total);
  return `<tr data-sid="${it.id}">
    <td>${userCell(it)}</td>
    <td><div>${title(it)}</div><div class="meta">${it.mode === "exam" ? "⏱ imtahan" : "🎯 məşq"} · ${it.total} sual</div></td>
    <td>${bar(p)}</td>
    <td class="r-counts"><span class="ok-text">${it.correct || 0}</span> / <span class="warn-text">${it.wrong}</span> / <span class="muted">${it.blank}</span></td>
    <td>${dur(it.seconds)}</td>
    <td title="${esc(fullTime(iso(it.finished)))}">${relTime(iso(it.finished))}</td>
    <td class="actions"><button class="btn sm ghost" type="button" data-open="${it.id}">${icon("eye")}Bax</button></td>
  </tr>`;
}

async function loadTests(append = false) {
  const params = new URLSearchParams({ subject: st.subject, mode: st.mode, q: st.q, offset: append ? st.items.length : 0 });
  if (st.user) params.set("user", st.user.id);
  let d;
  try { d = await api(`/api/quiz/results?${params}`); } catch (err) { toast(err.message, "error"); return; }
  if (!Object.keys(SUBJECTS).length) {
    SUBJECTS = Object.fromEntries(d.subjects.map(s => [s.key, s]));
    $("#r-subject").innerHTML = `<option value="">Bütün testlər</option><option value="full">📝 Tam magistr testi</option>
      <option value="mistakes">🔁 Səhvlər üzrə təkrar</option>` +
      d.subjects.map(s => `<option value="${esc(s.key)}">${esc(s.emoji)} ${esc(s.name)}</option>`).join("");
  }
  renderSummary(d.summary);
  st.items = append ? st.items.concat(d.items) : d.items;
  st.total = d.total;
  $("#r-rows").innerHTML = st.items.map(rowHtml).join("");
  $("#r-table").hidden = !st.items.length;
  $("#r-empty").hidden = !!st.items.length;
  $("#r-foot").hidden = !st.items.length;
  $("#r-shown").textContent = `${nf.format(st.items.length)} / ${nf.format(st.total)} test`;
  $("#r-more").hidden = st.items.length >= st.total;
}

function renderSummary(s) {
  $("#r-tests").textContent = nf.format(s.tests);
  $("#r-week").textContent = `İşlənmiş test · bu həftə ${nf.format(s.week)}`;
  $("#r-users").textContent = nf.format(s.users);
  $("#r-avg").textContent = s.tests ? `${s.avg}%` : "–";
  $("#r-full").textContent = s.full_tests ? `${s.full_avg}%` : "–";
  $("#r-full-label").textContent = `Tam test — orta (${nf.format(s.full_tests)} test)`;
  $("#r-subjects").innerHTML = s.per_subject.length ? s.per_subject.map(x => {
    const subj = SUBJECTS[x.subject] || { emoji: "📚", name: x.subject };
    const p = Math.round(100 * (x.correct || 0) / x.answered);
    return `<div class="r-subj"><span>${esc(subj.emoji)} ${esc(subj.name)}</span>${bar(p)}
      <span class="muted small">${nf.format(x.answered)} cavab</span></div>`;
  }).join("") : `<p class="muted small">Hələ cavab yoxdur.</p>`;
}

/* ---- testin detalları ---- */
const STATUS = { correct: ["✅", "Düz"], wrong: ["❌", "Səhv"], blank: ["⏭", "Boş"] };

function questionHtml(q) {
  if (q.deleted) return `<article class="rd-q" data-status="deleted"><b>${q.num}.</b> <span class="muted">Sual bazadan silinib</span></article>`;
  const [emo, label] = STATUS[q.status];
  const opts = q.options && q.options.length ? `<ol class="q-opts">${q.options.map(o =>
    `<li class="${o.right ? "correct" : o.mine ? "mine" : ""}"><b>${esc(o.letter)})</b><span>${esc(o.text)}</span>${o.right ? icon("check") : o.mine ? icon("x") : ""}</li>`).join("")}</ol>` : "";
  return `<article class="rd-q ${q.status}" data-status="${q.status}" id="rq-${q.num}">
    <div class="q-top"><span class="q-num">${q.num}.</span><span class="tag ${q.status === "correct" ? "ok-tag" : q.status === "wrong" ? "danger" : "muted-tag"}">${emo} ${label}</span>
      <span class="muted small">${esc(q.subject)}${q.pdf_num ? ` · PDF-də #${q.pdf_num}` : ""}</span></div>
    ${q.image ? `<img class="q-img" loading="lazy" src="/api/quiz/image/${q.id}?v=${encodeURIComponent(q.image_name || "")}" alt="">` : `<p class="q-text">${esc(q.text)}</p>`}
    ${opts}
    <div class="rd-ans">${q.status !== "correct" ? `<span class="tag ${q.mine ? "danger" : "muted-tag"}">Cavabı: ${esc(q.mine || "verilməyib")}</span>` : `<span class="tag ok-tag">Cavabı: ${esc(q.mine)}</span>`}
      <span class="tag ok-tag">Düzgün: ${esc(q.right)}</span></div>
  </article>`;
}

function renderDetail() {
  const d = st.detail;
  const qs = d.questions.filter(q => !st.filter || q.status === st.filter);
  $("#rd-body").innerHTML = qs.length ? qs.map(questionHtml).join("") : `<p class="muted small">Belə sual yoxdur.</p>`;
}

async function openDetail(sid) {
  let d;
  try { d = await api(`/api/quiz/results/${sid}`); } catch (err) { toast(err.message, "error"); return; }
  st.detail = d;
  st.filter = "";
  const s = d.session;
  const p = Math.round(100 * (s.correct || 0) / s.total);
  $("#rd-title").textContent = `${who(s)} — ${s.title}`;
  $("#rd-meta").textContent = `${s.mode === "exam" ? "⏱ imtahan" : "🎯 məşq"} · nəticə ${s.correct || 0}/${s.total} (${p}%) · ${fullTime(iso(s.finished))} · ${dur(s.finished - s.started)}`;
  const mistakes = d.questions.filter(q => q.status && q.status !== "correct").length;
  $("#rd-pdf").hidden = !mistakes;
  $("#rd-pdf").href = `/api/quiz/results/${sid}/review.pdf`;
  $("#rd-map").innerHTML = d.questions.map(q =>
    `<a href="#rq-${q.num}" class="rd-dot ${q.status || "deleted"}" title="${q.num}">${q.num}</a>`).join("");
  $$("#rd-filter button").forEach(b => b.classList.toggle("on", b.dataset.v === ""));
  renderDetail();
  $("#r-dialog").showModal();
  $("#rd-body").scrollTop = 0;
}

/* ---- istifadəçilər ---- */
async function loadUsers() {
  let d;
  try { d = await api("/api/quiz/leaderboard"); } catch (err) { toast(err.message, "error"); return; }
  $("#u-rows").innerHTML = d.items.length ? d.items.map(u => {
    const acc = u.answered ? Math.round(100 * (u.right_answers || 0) / u.answered) : 0;
    return `<tr>
      <td>${userCell(u)}</td>
      <td>${nf.format(u.tests)}</td>
      <td>${bar(Math.round(u.avg))}</td>
      <td><b>${u.best}%</b></td>
      <td>${u.full_best == null ? '<span class="muted">—</span>' : `<b>${u.full_best}%</b> <span class="muted small">(${u.full_tests} test)</span>`}</td>
      <td>${acc}% <span class="muted small">· ${nf.format(u.answered)} cavab</span></td>
      <td title="${esc(fullTime(iso(u.last)))}">${relTime(iso(u.last))}</td>
      <td class="actions"><button class="btn sm ghost" type="button" data-user="${u.user_id}" data-name="${esc(who(u))}">Testləri</button></td>
    </tr>`;
  }).join("") : `<tr><td colspan="8" class="muted">Hələ test işləyən yoxdur.</td></tr>`;
}

/* ---- çətin suallar ---- */
async function loadHard() {
  let d;
  try { d = await api(`/api/quiz/hardest?${new URLSearchParams({ subject: ["full", "mistakes"].includes(st.subject) ? "" : st.subject })}`); }
  catch (err) { toast(err.message, "error"); return; }
  const L = "ABCDE";
  $("#h-list").innerHTML = d.items.length ? d.items.map(q => {
    const subj = SUBJECTS[q.subject] || { emoji: "📚", name: q.subject };
    const right = q.options.length ? (q.correct != null ? L[q.correct] : "—") : (q.correct_text || "—");
    return `<article class="rd-q">
      <div class="q-top">${bar(q.rate)}<span class="muted small">${q.right_answers || 0}/${q.answered} düz · ${esc(subj.emoji)} ${esc(subj.name)}${q.num ? ` · PDF-də #${q.num}` : ""}</span>
        <span class="grow"></span><span class="tag ok-tag">Düzgün: ${esc(right)}</span></div>
      ${q.image ? `<img class="q-img" loading="lazy" src="/api/quiz/image/${q.id}?v=${encodeURIComponent(q.image || "")}" alt="">` : `<p class="q-text">${esc(q.text)}</p>`}
      ${!q.image && q.options.length ? `<ol class="q-opts">${q.options.map((o, i) => `<li class="${i === q.correct ? "correct" : ""}"><b>${L[i]})</b><span>${esc(o)}</span></li>`).join("")}</ol>` : ""}
    </article>`;
  }).join("") : `<p class="muted small">Hələ kifayət qədər cavab yoxdur (hər sual üçün ən az 3).</p>`;
}

function load() {
  if (st.tab === "tests") loadTests();
  else if (st.tab === "users") loadUsers();
  else loadHard();
}

function setUser(user) {
  st.user = user;
  $("#r-user-chip").hidden = !user;
  $("#r-user-chip").innerHTML = user ? `👤 ${esc(user.name)} ${icon("x")}` : "";
  $("#r-q").parentElement.hidden = !!user;
}

/* ---- hadisələr ---- */
document.addEventListener("DOMContentLoaded", () => {
  const params = new URLSearchParams(location.search);
  if (params.get("user")) setUser({ id: params.get("user"), name: `ID ${params.get("user")}` });
  loadTests();
  $("#r-tab").addEventListener("click", e => {
    const b = e.target.closest("button");
    if (!b) return;
    st.tab = b.dataset.v;
    $$("#r-tab button").forEach(x => x.classList.toggle("on", x === b));
    for (const t of ["tests", "users", "hard"]) $(`#pane-${t}`).hidden = t !== st.tab;
    $("#r-mode").hidden = $("#r-q").parentElement.hidden = st.tab !== "tests" || !!st.user;
    $("#r-subject").hidden = st.tab === "users";
    $("#r-user-chip").hidden = st.tab !== "tests" || !st.user;
    load();
  });
  $("#r-subject").addEventListener("change", e => { st.subject = e.target.value; load(); });
  $("#r-mode").addEventListener("change", e => { st.mode = e.target.value; loadTests(); });
  let t;
  $("#r-q").addEventListener("input", e => { clearTimeout(t); t = setTimeout(() => { st.q = e.target.value.trim(); loadTests(); }, 250); });
  $("#r-user-chip").addEventListener("click", () => { setUser(null); loadTests(); });
  $("#r-more").addEventListener("click", () => loadTests(true));
  $("#r-rows").addEventListener("click", e => {
    const b = e.target.closest("[data-open]") || e.target.closest("tr[data-sid]");
    if (b) openDetail(b.dataset.open || b.dataset.sid);
  });
  $("#u-rows").addEventListener("click", e => {
    const b = e.target.closest("[data-user]");
    if (!b) return;
    setUser({ id: b.dataset.user, name: b.dataset.name });
    $('#r-tab button[data-v="tests"]').click();
  });
  $("#rd-close").addEventListener("click", () => $("#r-dialog").close());
  $("#r-dialog").addEventListener("click", e => { if (e.target === $("#r-dialog")) $("#r-dialog").close(); });
  $("#rd-filter").addEventListener("click", e => {
    const b = e.target.closest("button");
    if (!b) return;
    st.filter = b.dataset.v;
    $$("#rd-filter button").forEach(x => x.classList.toggle("on", x === b));
    renderDetail();
  });
  $("#rd-map").addEventListener("click", e => {
    const a = e.target.closest("a");
    if (!a) return;
    e.preventDefault();
    if (st.filter) { st.filter = ""; $$("#rd-filter button").forEach(x => x.classList.toggle("on", x.dataset.v === "")); renderDetail(); }
    $(a.getAttribute("href"))?.scrollIntoView({ behavior: "smooth", block: "start" });
  });
});
