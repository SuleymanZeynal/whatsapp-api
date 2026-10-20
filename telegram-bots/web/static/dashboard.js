/* İcmal səhifəsi: statistika, qrafik, canlı fəaliyyət cədvəli. */

const BOTS = {
  video_bot: { label: "Video", cls: "video", icon: "video" },
  avatar_bot: { label: "Avatar", cls: "avatar", icon: "avatar" },
  music_bot: { label: "Music", cls: "music", icon: "music" },
};
const KINDS = { command: "Komanda", link: "Link", message: "Mesaj" };
const POLL_MS = 4000;
const PAGE = 50;

const nf = new Intl.NumberFormat("az");
const state = { bot: "", kind: "", q: "", limit: PAGE };
let rowsKey = null;
let chartKey = null;

/* ---- vaxt formatları ---- */
function relTime(iso) {
  const t = new Date(iso).getTime();
  if (Number.isNaN(t)) return iso;
  const s = Math.round((Date.now() - t) / 1000);
  if (s < 45) return "indicə";
  const m = Math.round(s / 60);
  if (m < 60) return `${m} dəq əvvəl`;
  const h = Math.round(m / 60);
  if (h < 24) return `${h} saat əvvəl`;
  const d = Math.round(h / 24);
  if (d < 7) return `${d} gün əvvəl`;
  return new Date(iso).toLocaleDateString("az");
}
function fullTime(iso) {
  const d = new Date(iso);
  return Number.isNaN(d.getTime()) ? iso : d.toLocaleString("az");
}
function linkify(text) {
  return esc(text).replace(/(https?:\/\/[^\s<]+)/g, '<a href="$1" target="_blank" rel="noopener noreferrer">$1</a>');
}

/* ---- KPI ---- */
function renderKpis(s) {
  $("#k-total").textContent = nf.format(s.total);
  $("#k-today").textContent = nf.format(s.today);
  $("#k-users").textContent = nf.format(s.users);
  $("#k-blocked").textContent = nf.format(s.blocked);
}

/* ---- qrafik ---- */
function niceMax(v) {
  if (v <= 4) return 4;
  const p = Math.pow(10, Math.floor(Math.log10(v)));
  for (const m of [2, 4, 6, 8, 10]) if (m * p >= v) return m * p;
  return 10 * p;
}

function renderChart(daily) {
  const total = daily.reduce((a, d) => a + d.count, 0);
  $("#chart-total").textContent = `${nf.format(total)} mesaj`;

  const top = niceMax(Math.max(0, ...daily.map((d) => d.count)));
  const key = daily.map((d) => d.day).join();
  const chart = $("#chart");
  const fresh = key !== chartKey;

  if (fresh) {
    chartKey = key;
    const last = daily.length ? daily[daily.length - 1].day : "";
    const cols = daily.map((d) => {
      const dt = new Date(`${d.day}T00:00:00`);
      return `<div class="col${d.day === last ? " today" : ""}" data-day="${esc(d.day)}">
        <div class="bar"></div><span class="x">${dt.getDate()}</span></div>`;
    }).join("");
    chart.innerHTML = `<div class="chart-grid"></div><div class="chart-bars">${cols}</div>`;
    chart.classList.add("animate");
    setTimeout(() => chart.classList.remove("animate"), 900);
  }

  chart.querySelector(".chart-grid").innerHTML = [top, top / 2, 0]
    .map((v) => `<div><span>${nf.format(v)}</span></div>`).join("");

  daily.forEach((d, i) => {
    const col = chart.querySelectorAll(".col")[i];
    const dt = new Date(`${d.day}T00:00:00`);
    const label = dt.toLocaleDateString("az", { day: "numeric", month: "short" });
    col.style.setProperty("--r", top ? (d.count / top).toFixed(4) : 0);
    col.classList.toggle("zero", d.count === 0);
    col.dataset.tip = `${label} · ${nf.format(d.count)} mesaj`;
  });
}

/* ---- botlar üzrə ---- */
function renderBreakdown(s) {
  const box = $("#breakdown");
  if (!box.children.length) {
    box.innerHTML = Object.entries(BOTS).map(([key, b]) => `
      <div class="bd-row" data-key="${key}">
        <span class="bot-icon ${b.cls}">${icon(b.icon)}</span>
        <div><div class="bd-name">${b.label} bot</div><div class="bd-sub" data-share>0%</div></div>
        <div class="bd-count" data-count>0</div>
        <div class="bd-track"><div class="bd-fill ${b.cls}"></div></div>
      </div>`).join("");
  }
  const sum = Object.keys(BOTS).reduce((a, k) => a + (s[k] || 0), 0);
  for (const row of $$(".bd-row", box)) {
    const n = s[row.dataset.key] || 0;
    const pct = sum ? Math.round((n / sum) * 100) : 0;
    row.querySelector("[data-count]").textContent = nf.format(n);
    row.querySelector("[data-share]").textContent = `${pct}% mesaj`;
    row.querySelector(".bd-fill").style.width = `${pct}%`;
  }
}

/* ---- cədvəl ---- */
function rowHtml(e) {
  const b = BOTS[e.bot] || { label: e.bot, cls: "", icon: "bot" };
  const display = e.first_name || (e.username ? `@${e.username}` : "Naməlum");
  const initial = (e.first_name || e.username || "?").trim().charAt(0).toUpperCase() || "?";
  const hue = e.user_id ? (Number(e.user_id) * 47) % 360 : 230;
  const meta = [];
  if (e.username) meta.push(`@${esc(e.username)}`);
  if (e.user_id) meta.push(`ID ${e.user_id}`);

  let action = "";
  if (e.user_id) {
    action = e.blocked
      ? `<button class="btn sm ghost" data-unblock="${e.user_id}">${icon("unlock")}<span>Bloku aç</span></button>`
      : `<button class="btn sm ghost danger" data-block="${e.user_id}" data-name="${esc(e.username || e.first_name || "")}">${icon("ban")}<span>Blokla</span></button>`;
  }
  const plat = e.platform ? `<span class="plat">${esc(e.platform)}</span>` : "";
  const text = e.text ? linkify(e.text) : '<span class="muted">—</span>';

  return `<tr class="${e.blocked ? "is-blocked" : ""}">
    <td class="c-user"><div class="user">
      <span class="uava" style="--hue:${hue}">${esc(initial)}</span>
      <div class="min0"><div class="name">${esc(display)}${e.blocked ? '<span class="tag danger">bloklu</span>' : ""}</div>
      <div class="meta">${meta.join(" · ")}</div></div></div></td>
    <td class="c-bot"><span class="pill ${b.cls}">${icon(b.icon)}${esc(b.label)}</span></td>
    <td class="c-kind"><span class="pill kind-${esc(e.kind)}">${esc(KINDS[e.kind] || e.kind)}</span></td>
    <td class="c-content content">${text}${plat}</td>
    <td class="c-time time" data-ts="${esc(e.ts)}" title="${esc(fullTime(e.ts))}">${relTime(e.ts)}</td>
    <td class="c-act actions">${action}</td>
  </tr>`;
}

function renderFoot(shown, matched) {
  $("#table-foot").hidden = shown === 0;
  $("#shown").textContent = `${nf.format(shown)} / ${nf.format(matched)} göstərilir`;
  $("#more").hidden = shown >= matched;
}

function renderRows(events) {
  const key = JSON.stringify(events.map((e) => [e.id, e.blocked]));
  if (key !== rowsKey) {
    rowsKey = key;
    $("#rows").innerHTML = events.map(rowHtml).join("");
  } else {
    for (const td of $$("td[data-ts]")) td.textContent = relTime(td.dataset.ts);
  }
  const empty = events.length === 0;
  const filtered = state.bot || state.kind || state.q;
  $("#table").hidden = empty;
  $("#empty").hidden = !empty;
  $("#empty-title").textContent = filtered ? "Heç nə tapılmadı" : "Hələ mesaj yoxdur";
  $("#empty-text").textContent = filtered
    ? "Filtrləri dəyiş və ya axtarışı təmizlə."
    : "Botlara yazılan mesajlar burada canlı görünəcək.";
}

/* ---- yükləmə ---- */
let loading = false;
async function load() {
  if (loading) return;
  loading = true;
  const live = $("#live");
  try {
    const params = new URLSearchParams(state);
    const data = await api(`/api/events?${params}`);
    renderKpis(data.stats);
    renderChart(data.daily);
    renderBreakdown(data.stats);
    renderRows(data.events);
    renderFoot(data.events.length, data.matched);
    live.classList.remove("error");
    $("#updated").textContent = `Canlı · ${new Date().toLocaleTimeString("az")}`;
  } catch (err) {
    live.classList.add("error");
    $("#updated").textContent = "Bağlantı xətası";
  } finally {
    loading = false;
  }
}

/* ---- filtrlər ---- */
function applyFilter(changes) {
  Object.assign(state, changes, { limit: PAGE });
  load();
}
$("#f-bot").addEventListener("click", (e) => {
  const btn = e.target.closest("button");
  if (!btn) return;
  $$("#f-bot button").forEach((b) => b.classList.toggle("on", b === btn));
  applyFilter({ bot: btn.dataset.v });
});
$("#f-kind").addEventListener("change", (e) => applyFilter({ kind: e.target.value }));
let searchTimer;
$("#f-q").addEventListener("input", (e) => {
  clearTimeout(searchTimer);
  searchTimer = setTimeout(() => applyFilter({ q: e.target.value.trim() }), 300);
});
$("#more").addEventListener("click", () => {
  state.limit += PAGE;
  load();
});

/* ---- blokla / bloku aç ---- */
$("#rows").addEventListener("click", async (e) => {
  const blockBtn = e.target.closest("[data-block]");
  const unblockBtn = e.target.closest("[data-unblock]");
  if (blockBtn) {
    const who = blockBtn.dataset.name || "Bu istifadəçi";
    const ok = await confirmDialog({
      title: "İstifadəçini blokla?",
      text: `${who} (ID ${blockBtn.dataset.block}) bütün botlarda bloklanacaq. Mesajları qeyd olunmağa davam edəcək, amma botlar cavab verməyəcək.`,
      ok: "Blokla",
    });
    if (!ok) return;
    try {
      await post("/api/block", { user_id: blockBtn.dataset.block, username: blockBtn.dataset.name });
      toast("İstifadəçi bloklandı");
      load();
    } catch (err) { toast(err.message, "error"); }
  } else if (unblockBtn) {
    try {
      await post("/api/unblock", { user_id: unblockBtn.dataset.unblock });
      toast("Blok açıldı");
      load();
    } catch (err) { toast(err.message, "error"); }
  }
});

load();
setInterval(() => { if (!document.hidden) load(); }, POLL_MS);
document.addEventListener("visibilitychange", () => { if (!document.hidden) load(); });
