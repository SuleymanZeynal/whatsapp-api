/* Bütün səhifələrdə ortaq köməkçilər: API, toast, təsdiq pəncərəsi, tema. */

const $ = (sel, root = document) => root.querySelector(sel);
const $$ = (sel, root = document) => [...root.querySelectorAll(sel)];

function esc(s) {
  return String(s ?? "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&#39;");
}

function icon(name) {
  return `<svg class="i"><use href="#i-${name}"/></svg>`;
}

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

async function api(url, opts = {}) {
  const res = await fetch(url, { credentials: "same-origin", ...opts });
  if (res.status === 401) {
    location.href = "/login";
    throw new Error("Sessiya bitib");
  }
  let data = {};
  try { data = await res.json(); } catch (e) { /* JSON olmayan cavab */ }
  if (!res.ok || data.ok === false) throw new Error(data.error || "Xəta baş verdi");
  return data;
}

function post(url, fields) {
  const fd = new FormData();
  for (const [k, v] of Object.entries(fields)) fd.append(k, v ?? "");
  return api(url, { method: "POST", body: fd });
}

function toast(message, type = "success") {
  const box = $("#toasts");
  if (!box) return;
  const el = document.createElement("div");
  el.className = `toast ${type}`;
  el.innerHTML = `${icon(type === "error" ? "alert" : "check")}<span>${esc(message)}</span>`;
  box.appendChild(el);
  setTimeout(() => {
    el.classList.add("out");
    el.addEventListener("animationend", () => el.remove(), { once: true });
    setTimeout(() => el.remove(), 400);
  }, 3500);
}

function confirmDialog({ title, text = "", ok = "Təsdiqlə", iconName = "ban" }) {
  const d = $("#confirm");
  if (!d || typeof d.showModal !== "function") return Promise.resolve(window.confirm(title));
  d.querySelector("[data-title]").textContent = title;
  d.querySelector("[data-text]").textContent = text;
  d.querySelector("[data-ok]").textContent = ok;
  d.querySelector("[data-icon]").setAttribute("href", `#i-${iconName}`);
  d.returnValue = "";
  d.showModal();
  return new Promise((resolve) => {
    d.addEventListener("close", () => resolve(d.returnValue === "ok"), { once: true });
  });
}

/* ---- tema (açıq / qaranlıq) ---- */
(function themeToggle() {
  const btn = $("#theme-toggle");
  if (!btn) return;
  const current = () =>
    document.documentElement.getAttribute("data-theme") ||
    (matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light");
  const paint = () => btn.querySelector("use").setAttribute("href", current() === "dark" ? "#i-sun" : "#i-moon");
  btn.addEventListener("click", () => {
    const next = current() === "dark" ? "light" : "dark";
    document.documentElement.setAttribute("data-theme", next);
    try { localStorage.setItem("theme", next); } catch (e) { /* yaddaş bağlıdır */ }
    paint();
  });
  paint();
})();

/* ---- şifrə / token göstər-gizlət ---- */
document.addEventListener("click", (e) => {
  const btn = e.target.closest("[data-reveal]");
  if (!btn) return;
  const input = btn.parentElement.querySelector("input");
  const show = input.type === "password";
  input.type = show ? "text" : "password";
  btn.querySelector("use").setAttribute("href", show ? "#i-eye-off" : "#i-eye");
});

/* ---- şifrə gücü göstəricisi (ilk quraşdırma səhifəsi) ---- */
(function strengthMeter() {
  const input = $("#pw");
  const meter = $("#strength");
  const label = $("#strength-label");
  if (!input || !meter) return;
  const words = ["", "Zəif", "Orta", "Yaxşı", "Güclü"];
  const initial = label ? label.textContent : "";
  input.addEventListener("input", () => {
    const v = input.value;
    let s = 0;
    if (v.length >= 6) s++;
    if (v.length >= 10) s++;
    if (/[a-z]/.test(v) && /[A-Z]/.test(v)) s++;
    if (/\d/.test(v) && /[^A-Za-z0-9]/.test(v)) s++;
    if (v && s === 0) s = 1;
    meter.dataset.s = String(s);
    if (label) label.textContent = v ? words[s] : initial;
  });
})();

/* ---- menyuda yeni xəta nişanı ---- */
const ERR_SEEN_KEY = "errSeen";
function errSeen() {
  try { return Number(localStorage.getItem(ERR_SEEN_KEY)) || 0; } catch (e) { return 0; }
}
function markErrorsSeen(id) {
  try { localStorage.setItem(ERR_SEEN_KEY, String(id)); } catch (e) { /* yaddaş bağlıdır */ }
  const badge = $("#err-badge");
  if (badge) badge.hidden = true;
}
async function refreshErrorBadge() {
  const badge = $("#err-badge");
  if (!badge || document.body.dataset.page === "errors") return;
  try {
    const d = await api(`/api/errors/summary?since=${errSeen()}`);
    badge.textContent = d.new > 99 ? "99+" : String(d.new);
    badge.hidden = d.new === 0;
  } catch (e) { /* sakitcə ötür */ }
}
if ($("#err-badge")) {
  refreshErrorBadge();
  setInterval(() => { if (!document.hidden) refreshErrorBadge(); }, 15000);
}
