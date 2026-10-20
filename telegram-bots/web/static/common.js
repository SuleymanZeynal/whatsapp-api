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
