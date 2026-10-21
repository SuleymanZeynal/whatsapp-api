/* İstifadəçilər: hər botun istifadəçi siyahısı, statusu (bloklayıb / aktiv), tarixçəsi. */

const BOTS = {
  video_bot: { label: "Video", cls: "video", icon: "video" },
  avatar_bot: { label: "Avatar", cls: "avatar", icon: "avatar" },
  music_bot: { label: "Music", cls: "music", icon: "music" },
  safety_bot: { label: "Safety", cls: "safety", icon: "shield" },
  quiz_bot: { label: "Test", cls: "quiz", icon: "quiz" },
};
const EVENTS = {
  first_start: ["🚀", "İlk dəfə başladıb"], start: ["🔄", "Yenidən başladıb (/start)"],
  block: ["⛔", "Botu bloklayıb"], unblock: ["✅", "Bloku açıb — geri qayıdıb"], deleted: ["🗑", "Hesabı silinib"],
};
const nf = new Intl.NumberFormat("az");
const state = { bot: "", status: "", sort: "last", q: "", items: [], total: 0 };

function shortDate(iso) {
  if (!iso) return "—";
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return "—";
  return `${String(d.getDate()).padStart(2, "0")}.${String(d.getMonth() + 1).padStart(2, "0")}.${d.getFullYear()}`;
}
function nameOf(u) {
  return [u.first_name, u.last_name].filter(Boolean).join(" ") || (u.username ? `@${u.username}` : `ID ${u.user_id}`);
}
function ava(u) {
  const initial = (u.first_name || u.username || "?").trim().charAt(0).toUpperCase() || "?";
  return `<span class="uava" style="--hue:${(Number(u.user_id) * 47) % 360}">${esc(initial)}</span>`;
}
function statusHtml(u) {
  const when = u.status_ts ? ` title="${esc(fullTime(u.status_ts))}"` : "";
  let html;
  if (u.status === "blocked") html = `<span class="tag danger"${when}>⛔ Botu bloklayıb</span><div class="meta">${shortDate(u.status_ts)}</div>`;
  else if (u.status === "deleted") html = `<span class="tag muted-tag"${when}>🗑 Hesab silinib</span>`;
  else if (Date.now() - new Date(u.last_seen).getTime() > 30 * 864e5) html = `<span class="tag muted-tag">💤 Passiv</span>`;
  else html = `<span class="tag ok-tag">● Aktiv</span>`;
  if (u.blocks && u.status === "active") html += `<div class="meta">${u.blocks} dəfə bloklayıb, qayıdıb</div>`;
  if (u.panel_blocked) html += ` <span class="tag danger">paneldə bloklu</span>`;
  return html;
}

function rowHtml(u) {
  const b = BOTS[u.bot] || { label: u.bot, cls: "", icon: "bot" };
  const meta = [u.username ? `@${esc(u.username)}` : "", `ID ${u.user_id}`, u.is_premium ? "⭐ Premium" : ""].filter(Boolean);
  const restarts = Math.max(0, (u.starts || 0) - 1);
  return `<tr class="${u.status !== "active" ? "is-blocked" : ""}" data-user="${u.user_id}">
    <td class="c-user"><div class="user">${ava(u)}
      <div class="min0"><div class="name"><a class="name-link" href="#" data-open="${u.user_id}">${esc(nameOf(u))}</a>
        ${u.bots_count > 1 ? `<span class="tag info-tag" title="Bir neçə botdan istifadə edir">${u.bots_count} bot</span>` : ""}</div>
      <div class="meta">${meta.join(" · ")}</div></div></div></td>
    <td><span class="pill ${b.cls}">${icon(b.icon)}${esc(b.label)}</span></td>
    <td class="u-status">${statusHtml(u)}</td>
    <td title="${esc(fullTime(u.first_seen))}">${shortDate(u.first_seen)}</td>
    <td class="time" title="${esc(fullTime(u.last_seen))}">${u.last_seen ? relTime(u.last_seen) : "—"}</td>
    <td data-label="/start" title="İlk başlama + ${restarts} dəfə yenidən">${u.starts || 0}${restarts ? ` <span class="muted small">(+${restarts})</span>` : ""}</td>
    <td data-label="Mesaj" title="${u.messages} mesaj, ${u.actions} düymə">${nf.format(u.messages || 0)}${u.actions ? ` <span class="muted small">· ${nf.format(u.actions)} 🔘</span>` : ""}</td>
    <td data-label="Dil">${esc(u.language || "—")}</td>
    <td class="actions"><a class="btn sm ghost" href="/chats?bot=${esc(u.bot)}&chat=${u.user_id}" title="Söhbəti aç">${icon("chats")}</a></td>
  </tr>`;
}

function params(extra = {}) {
  return new URLSearchParams({ bot: state.bot, status: state.status, sort: state.sort, q: state.q, ...extra });
}

async function load(append = false) {
  let d;
  try { d = await api(`/api/users?${params({ offset: append ? state.items.length : 0 })}`); }
  catch (err) { toast(err.message, "error"); return; }
  state.items = append ? state.items.concat(d.items) : d.items;
  state.total = d.total;
  const s = d.summary;
  $("#k-people").textContent = nf.format(state.bot ? s.total : s.people);
  $("#k-people-label").textContent = state.bot ? "İstifadəçi" : `Nəfər (${nf.format(s.total)} bot qeydiyyatı)`;
  $("#k-week").textContent = nf.format(s.active_week);
  $("#k-new").textContent = nf.format(s.new_week);
  $("#k-blocked").textContent = nf.format(s.blocked);
  for (const [key, v] of Object.entries(s.per_bot)) {
    const el = $(`[data-n="${key}"]`);
    if (el) el.textContent = nf.format(v.total);
  }
  $("#u-rows").innerHTML = state.items.map(rowHtml).join("");
  const empty = !state.items.length;
  $("#u-table").hidden = empty;
  $("#u-empty").hidden = !empty;
  const filtered = state.status || state.q;
  $("#u-empty-title").textContent = filtered ? "Heç kim tapılmadı" : "Hələ istifadəçi yoxdur";
  $("#u-empty-text").textContent = filtered ? "Filtri dəyiş və ya axtarışı təmizlə." : "Botlara yazan kimi burada görünəcək.";
  $("#u-foot").hidden = empty;
  $("#u-shown").textContent = `${nf.format(state.items.length)} / ${nf.format(state.total)} göstərilir`;
  $("#u-more").hidden = state.items.length >= state.total;
  $("#u-csv").href = `/api/users.csv?${params()}`;
}

/* ---- istifadəçi kartı ---- */
async function openUser(id) {
  let d;
  try { d = await api(`/api/users/${id}`); } catch (err) { toast(err.message, "error"); return; }
  const u = d.bots[0] || { user_id: id };
  const latest = d.bots.reduce((a, b) => (a && a.last_seen > b.last_seen ? a : b), null) || u;
  $("#ud-ava").outerHTML = ava(latest).replace('class="uava"', 'class="uava" id="ud-ava"');
  $("#ud-name").textContent = nameOf(latest);
  $("#ud-meta").textContent = [latest.username ? `@${latest.username}` : "", `ID ${id}`, latest.language ? `dil: ${latest.language}` : "",
    latest.is_premium ? "⭐ Premium" : ""].filter(Boolean).join(" · ");
  const bots = d.bots.map(r => {
    const b = BOTS[r.bot] || { label: r.bot, cls: "", icon: "bot" };
    return `<div class="ud-bot">
      <span class="pill ${b.cls}">${icon(b.icon)}${esc(b.label)}</span>
      <div class="ud-status">${statusHtml(r)}</div>
      <dl class="ud-facts">
        <div><dt>İlk başlama</dt><dd>${fullTime(r.first_seen)}</dd></div>
        <div><dt>Son istifadə</dt><dd>${r.last_seen ? `${relTime(r.last_seen)} · ${fullTime(r.last_seen)}` : "—"}</dd></div>
        <div><dt>/start</dt><dd>${r.starts || 0} dəfə${r.starts > 1 ? ` (${r.starts - 1} dəfə yenidən)` : ""}</dd></div>
        <div><dt>Mesaj / düymə</dt><dd>${nf.format(r.messages || 0)} / ${nf.format(r.actions || 0)}</dd></div>
        <div><dt>Bloklayıb</dt><dd>${r.blocks ? `${r.blocks} dəfə` : "heç vaxt"}</dd></div>
      </dl>
      <a class="btn sm ghost" href="/chats?bot=${esc(r.bot)}&chat=${id}">${icon("chats")}Söhbət</a>
    </div>`;
  }).join("");
  const quiz = d.quiz && d.quiz.tests ? `<h4>🎓 Testlər</h4>
    <p class="small">${d.quiz.tests} test · orta nəticə <b>${d.quiz.avg}%</b> · ən yaxşı ${d.quiz.best}% ·
      <a class="name-link" href="/quiz/results?user=${id}">nəticələrə bax</a></p>` : "";
  const log = d.log.length ? `<ul class="ud-log">${d.log.map(e => {
    const [emo, label] = EVENTS[e.event] || ["•", e.event];
    const b = BOTS[e.bot] || { label: e.bot };
    return `<li><span>${emo}</span><span class="grow">${label} <span class="muted">· ${esc(b.label)}</span></span>
      <span class="muted small" title="${esc(fullTime(e.ts))}">${fullTime(e.ts)}</span></li>`;
  }).join("")}</ul>` : `<p class="muted small">Tarixçə yoxdur — başlatma və bloklama qeydləri bu yenilikdən sonra yazılır.</p>`;
  const panel = d.panel_blocked
    ? `<button class="btn sm ghost" type="button" data-unblock="${id}">${icon("unlock")}Paneldə bloku aç</button>`
    : `<button class="btn sm ghost danger" type="button" data-block="${id}">${icon("ban")}Paneldə blokla</button>`;
  $("#ud-body").innerHTML = `<div class="ud-bots">${bots}</div>${quiz}<h4>Tarixçə</h4>${log}<div class="ud-actions">${panel}</div>`;
  $("#u-dialog").showModal();
}

/* ---- hadisələr ---- */
document.addEventListener("DOMContentLoaded", () => {
  load();
  $("#u-bot").addEventListener("click", e => {
    const b = e.target.closest("button");
    if (!b) return;
    $$("#u-bot button").forEach(x => x.classList.toggle("on", x === b));
    state.bot = b.dataset.v;
    load();
  });
  $("#u-status").addEventListener("change", e => { state.status = e.target.value; load(); });
  $("#u-sort").addEventListener("change", e => { state.sort = e.target.value; load(); });
  let t;
  $("#u-q").addEventListener("input", e => { clearTimeout(t); t = setTimeout(() => { state.q = e.target.value.trim(); load(); }, 250); });
  $("#u-more").addEventListener("click", () => load(true));
  $("#u-rows").addEventListener("click", e => {
    const a = e.target.closest("[data-open]");
    if (!a) return;
    e.preventDefault();
    openUser(a.dataset.open);
  });
  $("#ud-close").addEventListener("click", () => $("#u-dialog").close());
  $("#u-dialog").addEventListener("click", async e => {
    if (e.target === $("#u-dialog")) { $("#u-dialog").close(); return; }
    const bl = e.target.closest("[data-block]"), un = e.target.closest("[data-unblock]");
    if (!bl && !un) return;
    const id = (bl || un).dataset.block || (bl || un).dataset.unblock;
    try {
      await post(bl ? "/api/block" : "/api/unblock", { user_id: id });
      toast(bl ? "Bloklandı — bütün botlar ona cavab verməyəcək" : "Blok açıldı");
      openUser(id);
      load();
    } catch (err) { toast(err.message, "error"); }
  });
  setInterval(() => { if (!document.hidden && !$("#u-dialog").open && state.items.length <= 100) load(); }, 20000);
});
