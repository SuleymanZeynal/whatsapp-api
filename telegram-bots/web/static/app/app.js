/* İstifadəçi tətbiqi: link yapışdır → serverdə yüklənir → telefona yüklə. */

const $ = sel => document.querySelector(sel);
const $$ = sel => [...document.querySelectorAll(sel)];
const esc = s => String(s ?? "").replace(/[&<>"']/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]);

const TABS = {
  video: { hint: "YouTube, TikTok (logosuz), Instagram, Facebook, X və 1000+ saytdan video linkini yapışdır.", ph: "https://youtu.be/…" },
  music: { hint: "YouTube mahnı və ya pleylist linki — MP3 kimi yüklənəcək.", ph: "https://youtube.com/watch?v=…" },
  avatar: { hint: "Instagram / TikTok profil linki və ya @istifadəçi_adı — profil şəkli HD keyfiyyətdə.", ph: "@istifadeci_adi və ya profil linki" },
};
const state = { tab: "video", platform: "instagram", polling: null };

function setTab(tab) {
  state.tab = tab;
  $$(".tabs button").forEach(b => b.classList.toggle("on", b.dataset.tab === tab));
  $("#hint").textContent = TABS[tab].hint;
  $("#input").placeholder = TABS[tab].ph;
  $("#input").inputMode = tab === "avatar" ? "text" : "url";
  $("#platforms").hidden = tab !== "avatar";
  try { localStorage.setItem("tab", tab); } catch (e) { /* gizli rejim */ }
}

function setPlatform(p) {
  state.platform = p;
  $$("#platforms button").forEach(b => b.classList.toggle("on", b.dataset.p === p));
  $(".story").hidden = p !== "instagram";
}

/* Linkə görə doğru bölməni seç (məs: Paylaş ilə gələn TikTok profili → Avatar) */
function guessTab(text) {
  const t = text.trim().toLowerCase();
  if (!t) return null;
  if (/music\.youtube\.com/.test(t)) return "music";
  if (/instagram\.com\/stories\//.test(t)) { setPlatform("instagram"); $("#story").checked = true; return "avatar"; }
  if (/tiktok\.com\/@[^/]+\/?($|\?)/.test(t)) { setPlatform("tiktok"); return "avatar"; }
  if (/instagram\.com\/(?!p\/|reel|reels\/|tv\/|stories\/)[^/?]+\/?($|\?)/.test(t)) { setPlatform("instagram"); return "avatar"; }
  if (/^@?[a-z0-9._]{2,30}$/.test(t)) return "avatar";
  if (/^https?:\/\//.test(t) && state.tab === "avatar") return "video";
  return null;
}

function showStatus(title, text, error = false) {
  const box = $("#status");
  box.hidden = false;
  box.classList.toggle("error", error);
  $("#status-title").textContent = title;
  $("#status-text").textContent = text || "";
}

function resultHtml(r) {
  let media = "";
  if (r.kind === "video") media = `<video src="${esc(r.url)}" controls playsinline preload="metadata"></video>`;
  else if (r.kind === "image") media = `<img src="${esc(r.url)}" alt="">`;
  const audio = r.kind === "audio" ? `<audio src="${esc(r.url)}" controls preload="none"></audio>` : "";
  const title = r.title ? esc(r.title) : esc(r.name);
  const meta = [r.performer ? esc(r.performer) : "", r.size_text].filter(Boolean).join(" · ");
  return `<article class="card result">${media}<div class="body">
    <div class="name">${title}</div><div class="meta">${meta}</div>${audio}
    <a class="dl" href="${esc(r.url)}?dl=1" download="${esc(r.name)}">⬇️ Telefona yüklə</a></div></article>`;
}

async function poll(jobId) {
  let d;
  try {
    const res = await fetch(`/app/api/jobs/${jobId}`, { cache: "no-store" });
    d = await res.json();
  } catch (e) {
    state.polling = setTimeout(() => poll(jobId), 2500);  // internet bir anlıq kəsildi
    return;
  }
  if (!d.ok) { finish(); showStatus("Alınmadı", d.error, true); return; }
  if (d.state === "running") {
    showStatus("Yüklənir…", d.message || "Bir az gözlə");
    state.polling = setTimeout(() => poll(jobId), 1500);
    return;
  }
  finish();
  if (d.state === "error") { showStatus("Alınmadı", d.error, true); return; }
  $("#status").hidden = true;
  $("#results").innerHTML = (d.note ? `<p class="note">${esc(d.note)}</p>` : "") + d.results.map(resultHtml).join("");
  $("#results").scrollIntoView({ behavior: "smooth", block: "start" });
}

function finish() {
  clearTimeout(state.polling);
  $("#go").disabled = false;
}

async function start() {
  const input = $("#input").value.trim();
  if (!input) { $("#input").focus(); return; }
  const guessed = guessTab(input);
  if (guessed && guessed !== state.tab) setTab(guessed);
  const kind = state.tab;
  $("#go").disabled = true;
  $("#results").innerHTML = "";
  showStatus("Başlayır…", "");
  try {
    const res = await fetch("/app/api/jobs", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ kind, input, platform: state.platform, story: kind === "avatar" && $("#story").checked }),
    });
    const d = await res.json();
    if (!d.ok) { finish(); showStatus("Alınmadı", d.error, true); return; }
    poll(d.job);
  } catch (e) {
    finish();
    showStatus("Serverə qoşulmaq olmadı", "İnternet bağlantını yoxla.", true);
  }
}

document.addEventListener("DOMContentLoaded", () => {
  let saved = null;
  try { saved = localStorage.getItem("tab"); } catch (e) { /* gizli rejim */ }
  setTab(TABS[saved] ? saved : "video");
  setPlatform("instagram");
  $$(".tabs button").forEach(b => b.addEventListener("click", () => setTab(b.dataset.tab)));
  $$("#platforms button").forEach(b => b.addEventListener("click", () => setPlatform(b.dataset.p)));
  $("#form").addEventListener("submit", e => { e.preventDefault(); start(); });
  $("#paste").addEventListener("click", async () => {
    try {
      const text = await navigator.clipboard.readText();
      if (text) { $("#input").value = text.trim(); const g = guessTab(text); if (g) setTab(g); }
    } catch (e) { $("#input").focus(); }
  });

  // Paylaş → tətbiq (və ya APK-dan gələn link): avtomatik başla
  const link = new URLSearchParams(location.search).get("link");
  if (link) {
    $("#input").value = link;
    const g = guessTab(link);
    if (g) setTab(g);
    history.replaceState(null, "", "/app/");
    start();
  }

  // Quraşdır düyməsi (Android Chrome); APK daxilində lazım deyil
  let deferred = null;
  window.addEventListener("beforeinstallprompt", e => { e.preventDefault(); deferred = e; $("#install").hidden = false; });
  $("#install").addEventListener("click", async () => {
    if (!deferred) return;
    deferred.prompt();
    await deferred.userChoice;
    deferred = null;
    $("#install").hidden = true;
  });
  if ("serviceWorker" in navigator) navigator.serviceWorker.register("/app/sw.js", { scope: "/app/" }).catch(() => {});
});
