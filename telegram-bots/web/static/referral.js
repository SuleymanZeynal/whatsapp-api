/* Referal: hər botun gündəlik limiti, dəvət bonusu; istifadəçilərə VIP / fərdi bonus. */

const BOTS = {
  video_bot: { label: "Video", cls: "video", icon: "video", unit: "video" },
  avatar_bot: { label: "Avatar", cls: "avatar", icon: "avatar", unit: "yükləmə" },
  music_bot: { label: "Music", cls: "music", icon: "music", unit: "mahnı" },
  quiz_bot: { label: "Test", cls: "quiz", icon: "quiz", unit: "test" },
};
const nf = new Intl.NumberFormat("az");
const state = { bot: "", only: "", sort: "invites", q: "", items: [], total: 0, settings: {} };
let current = null;  // dialoqda açıq olan {bot, user_id, row}

function nameOf(u) {
  return [u.first_name, u.last_name].filter(Boolean).join(" ") || (u.username ? `@${u.username}` : `ID ${u.user_id}`);
}
function ava(u) {
  const initial = (u.first_name || u.username || "?").trim().charAt(0).toUpperCase() || "?";
  return `<span class="uava" style="--hue:${(Number(u.user_id) * 47) % 360}">${esc(initial)}</span>`;
}

/* ---- botların tənzimləmələri ---- */
function example(form) {
  const f = form.elements;
  const free = Number(f.free.value) || 0, per = Number(f.per_invite.value) || 0, max = Number(f.max_bonus.value) || 0;
  const unit = BOTS[form.dataset.bot].unit;
  const invites = per ? Math.ceil(max / per) : 0;
  form.querySelector("[data-example]").textContent = f.on.checked
    ? `Gündə ${free} ${unit}; ${invites} dəvətlə ${free + max}-ə qədər artır.`
    : "Limit söndürülüb — hamı limitsiz; dəvətlər yenə sayılır.";
}

async function loadSettings() {
  let d;
  try { d = await api("/api/referral"); } catch (err) { toast(err.message, "error"); return; }
  state.settings = d.settings;
  for (const form of $$(".ref-bot")) {
    const s = d.settings[form.dataset.bot], p = d.per_bot[form.dataset.bot];
    if (!s) continue;
    form.elements.on.checked = s.on;
    form.elements.free.value = s.free;
    form.elements.per_invite.value = s.per_invite;
    form.elements.max_bonus.value = s.max_bonus;
    form.classList.toggle("is-off", !s.on);
    form.querySelector("[data-stats]").innerHTML =
      `👥 ${nf.format(p.invites)} dəvət · ${nf.format(p.inviters)} dəvət edən · ⭐ ${nf.format(p.vip)} VIP · bu gün ${nf.format(p.used_today)} istifadə`;
    example(form);
  }
}

async function saveSettings(form) {
  const f = form.elements;
  try {
    await post("/api/referral/settings", {
      bot: form.dataset.bot, on: f.on.checked ? "1" : "0",
      free: f.free.value, per_invite: f.per_invite.value, max_bonus: f.max_bonus.value,
    });
    toast(`${BOTS[form.dataset.bot].label}: yadda saxlandı`);
    loadSettings();
    load();
  } catch (err) { toast(err.message, "error"); }
}

/* ---- istifadəçilər ---- */
function bonusHtml(u) {
  const parts = [];
  if (u.earned) parts.push(`${u.earned} dəvət`);
  if (u.extra) parts.push(`${u.extra > 0 ? "+" : ""}${u.extra} əl ilə`);
  const capped = u.earned + u.extra > u.cap;
  return `<b>+${u.bonus}</b> <span class="muted small">/ ${u.cap}${u.custom_cap !== null && u.custom_cap !== undefined ? " (fərdi)" : ""}</span>` +
    (parts.length ? `<div class="meta">${parts.join(" · ")}${capped ? " · maksimumdadır" : ""}</div>` : "");
}
function limitHtml(u) {
  if (u.vip) return `<span class="tag ok-tag">⭐ VIP — limitsiz</span>`;
  if (!u.on) return `<span class="muted">${u.limit} <span class="small">(limit söndürülüb)</span></span>`;
  return `<b>${u.limit}</b> <span class="muted small">${esc(BOTS[u.bot].unit)}/gün</span>`;
}
function todayHtml(u) {
  if (u.vip || !u.on) return nf.format(u.used);
  const full = u.used >= u.limit;
  return `<span class="${full ? "danger-text" : ""}">${nf.format(u.used)} / ${u.limit}</span>`;
}

function rowHtml(u, i) {
  const b = BOTS[u.bot];
  const meta = [u.username ? `@${esc(u.username)}` : "", `ID ${u.user_id}`].filter(Boolean);
  if (u.invited_by) meta.push(`dəvətlə gəlib (${u.invited_by})`);
  return `<tr data-i="${i}">
    <td class="c-user"><div class="user">${ava(u)}
      <div class="min0"><div class="name"><a class="name-link" href="#" data-open="${i}">${esc(nameOf(u))}</a>
        ${u.note ? `<span class="tag info-tag" title="${esc(u.note)}">📝</span>` : ""}</div>
      <div class="meta">${meta.join(" · ")}</div></div></div></td>
    <td><span class="pill ${b.cls}">${icon(b.icon)}${esc(b.label)}</span></td>
    <td data-label="Dəvət"><b>${nf.format(u.invites)}</b></td>
    <td data-label="Bonus">${bonusHtml(u)}</td>
    <td data-label="Limit">${limitHtml(u)}</td>
    <td data-label="Bu gün">${todayHtml(u)}</td>
    <td class="actions"><button class="btn sm ghost" type="button" data-open="${i}">${icon("edit")}Bonus</button></td>
  </tr>`;
}

function params(extra = {}) {
  return new URLSearchParams({ bot: state.bot, only: state.only, sort: state.sort, q: state.q, ...extra });
}

async function load(append = false) {
  let d;
  try { d = await api(`/api/referral/users?${params({ offset: append ? state.items.length : 0 })}`); }
  catch (err) { toast(err.message, "error"); return; }
  state.items = append ? state.items.concat(d.items) : d.items;
  state.total = d.total;
  $("#r-rows").innerHTML = state.items.map(rowHtml).join("");
  const empty = !state.items.length;
  $("#r-empty").hidden = !empty;
  $("#r-foot").hidden = empty;
  $("#r-shown").textContent = `${nf.format(state.items.length)} / ${nf.format(state.total)} göstərilir`;
  $("#r-more").hidden = state.items.length >= state.total;
}

/* ---- istifadəçi dialoqu ---- */
async function openUser(row) {
  let d;
  try { d = await api(`/api/referral/user/${row.bot}/${row.user_id}`); } catch (err) { toast(err.message, "error"); return; }
  current = row;
  const s = d.status, b = BOTS[row.bot];
  $("#rd-ava").outerHTML = ava(row).replace('class="uava"', 'class="uava" id="rd-ava"');
  $("#rd-name").textContent = nameOf(row);
  $("#rd-meta").innerHTML = `<span class="pill ${b.cls}">${icon(b.icon)}${esc(b.label)}</span> ID ${row.user_id}` +
    (row.username ? ` · @${esc(row.username)}` : "");
  const lim = s.vip ? "⭐ VIP — limitsiz" : `${(state.settings[row.bot] || {}).free + s.bonus} ${b.unit}/gün` +
    (s.on ? "" : " (limit hazırda söndürülüb)");
  $("#rd-now").innerHTML = `<dl class="ud-facts">
      <div><dt>Dəvət etdiyi</dt><dd><b>${s.invites}</b> nəfər → +${s.earned}</dd></div>
      <div><dt>Bonus</dt><dd><b>+${s.bonus}</b> / maks. ${s.cap}</dd></div>
      <div><dt>Gündəlik limit</dt><dd>${lim}</dd></div>
      <div><dt>Bu gün istifadə</dt><dd>${s.used}</dd></div>
    </dl>`;
  const f = $("#rd-form").elements;
  f.vip.checked = s.vip;
  f.bonus_cap.value = s.custom_cap ?? "";
  f.bonus_cap.placeholder = `ümumi: ${(state.settings[row.bot] || {}).max_bonus ?? ""}`;
  f.bonus_extra.value = s.extra || "";
  f.bonus_extra.placeholder = "0";
  f.note.value = s.note || "";
  f.all_bots.checked = false;
  $("#rd-invited").innerHTML = d.invited.length
    ? `<ul class="ud-log">${d.invited.map(u => `<li><span>👤</span><span class="grow">${esc(nameOf(u))}
        <span class="muted">${u.username ? `· @${esc(u.username)}` : ""} · ID ${u.user_id}${u.status === "blocked" ? " · ⛔ botu bloklayıb" : ""}</span></span>
        <span class="muted small">${fullTime(u.ts)}</span></li>`).join("")}</ul>`
    : `<p class="muted small">Hələ heç kimi dəvət etməyib.</p>`;
  if (!$("#r-dialog").open) $("#r-dialog").showModal();
}

async function saveUser(action) {
  if (!current) return;
  const f = $("#rd-form").elements;
  const fields = { action, all_bots: f.all_bots.checked ? "1" : "0" };
  if (action === "save") {
    Object.assign(fields, {
      vip: f.vip.checked ? "1" : "0", bonus_cap: f.bonus_cap.value.trim(),
      bonus_extra: f.bonus_extra.value.trim() || "0", note: f.note.value,
    });
  }
  if (action === "clear" && !(await confirmDialog({
    title: "Xüsusi ayarlar silinsin?", text: "VIP, fərdi maksimum, əl ilə bonus və qeyd silinəcək — ümumi qaydalar tətbiq olunacaq.",
    ok: "Sil", iconName: "trash",
  }))) return;
  try {
    await post(`/api/referral/user/${current.bot}/${current.user_id}`, fields);
    toast({ save: "Yadda saxlandı", max: "Maksimum bonus verildi 🏆", reset_today: "Bugünkü istifadə sıfırlandı",
      clear: "Ümumi qaydalara qaytarıldı" }[action]);
    openUser(current);
    load();
    loadSettings();
  } catch (err) { toast(err.message, "error"); }
}

/* ---- hadisələr ---- */
document.addEventListener("DOMContentLoaded", () => {
  loadSettings();
  load();
  for (const form of $$(".ref-bot")) {
    form.addEventListener("submit", e => { e.preventDefault(); saveSettings(form); });
    form.addEventListener("input", () => example(form));
    form.elements.on.addEventListener("change", () => saveSettings(form));
  }
  $("#r-bot").addEventListener("click", e => {
    const b = e.target.closest("button");
    if (!b) return;
    $$("#r-bot button").forEach(x => x.classList.toggle("on", x === b));
    state.bot = b.dataset.v;
    load();
  });
  $("#r-only").addEventListener("change", e => { state.only = e.target.value; load(); });
  $("#r-sort").addEventListener("change", e => { state.sort = e.target.value; load(); });
  let t;
  $("#r-q").addEventListener("input", e => { clearTimeout(t); t = setTimeout(() => { state.q = e.target.value.trim(); load(); }, 250); });
  $("#r-more").addEventListener("click", () => load(true));
  $("#r-rows").addEventListener("click", e => {
    const a = e.target.closest("[data-open]");
    if (!a) return;
    e.preventDefault();
    openUser(state.items[Number(a.dataset.open)]);
  });
  $("#rd-close").addEventListener("click", () => $("#r-dialog").close());
  $("#r-dialog").addEventListener("click", e => { if (e.target === $("#r-dialog")) $("#r-dialog").close(); });
  $("#rd-form").addEventListener("submit", e => { e.preventDefault(); saveUser("save"); });
  $("#rd-form").addEventListener("click", e => {
    const b = e.target.closest("[data-act]");
    if (b) saveUser(b.dataset.act);
  });
});
