/* Tənzimləmələr: token-lər, botların idarəsi, şifrə dəyişmə. */

const TOKEN_RE = /^\d+:[A-Za-z0-9_-]{20,}$/;
let botState = {};

async function loadBots() {
  try {
    botState = await api("/api/bots");
  } catch (err) {
    return;
  }
  for (const card of $$("[data-bot]")) {
    const info = botState[card.dataset.bot];
    if (!info) continue;

    const status = card.querySelector("[data-status]");
    status.className = "status " + (!info.token_set ? "missing" : info.running ? "running" : "stopped");
    status.textContent = !info.token_set ? "Token yoxdur" : info.running ? "İşləyir" : "Dayanıb";

    const hint = card.querySelector("[data-hint]");
    if (info.token_set) {
      hint.className = "hint ok";
      const src = info.source === "env" ? "Mühit dəyişənindən götürülür" : "Token saxlanılıb";
      hint.innerHTML = `${icon("check")}<span>${src}</span>${info.token_hint ? `<code>${esc(info.token_hint)}</code>` : ""}`;
    } else {
      hint.className = "hint";
      hint.textContent = "BotFather-dan aldığın token-i yapışdır.";
    }

    card.querySelector('[data-act="start"]').disabled = !info.token_set || info.running;
    card.querySelector('[data-act="restart"]').disabled = !info.token_set;
    card.querySelector('[data-act="stop"]').disabled = !info.running;
  }
}

/* ---- token saxla ---- */
for (const form of $$("[data-token-form]")) {
  form.addEventListener("submit", async (e) => {
    e.preventDefault();
    const input = form.querySelector("input");
    const value = input.value.trim();
    if (!value) {
      toast("Token boşdur", "error");
      input.focus();
      return;
    }
    if (!TOKEN_RE.test(value)) {
      toast("Token formatı səhvdir (nümunə: 123456789:AAH…)", "error");
      input.focus();
      return;
    }
    try {
      await post("/api/settings", { [input.name]: value });
      input.value = "";
      input.type = "password";
      const running = botState[input.name]?.running;
      toast(running ? "Token saxlanıldı — tətbiq üçün botu yenidən başlat" : "Token saxlanıldı");
      loadBots();
    } catch (err) {
      toast(err.message, "error");
    }
  });
}

/* ---- başlat / dayandır / yenidən başlat ---- */
const ACT_DONE = { start: "Bot başladıldı", stop: "Bot dayandırıldı", restart: "Bot yenidən başladıldı" };

document.addEventListener("click", async (e) => {
  const btn = e.target.closest("[data-act]");
  if (!btn) return;
  const card = btn.closest("[data-bot]");
  const act = btn.dataset.act;
  if (act === "stop") {
    const ok = await confirmDialog({
      title: "Botu dayandır?",
      text: "Bot yenidən başladılana qədər istifadəçilərə cavab verməyəcək.",
      ok: "Dayandır",
      iconName: "stop",
    });
    if (!ok) return;
  }
  btn.disabled = true;
  try {
    await post(`/api/bot/${act}`, { name: card.dataset.bot });
    toast(ACT_DONE[act]);
  } catch (err) {
    toast(err.message, "error");
  }
  setTimeout(loadBots, 700);
});

/* ---- şifrə dəyiş ---- */
const pwForm = $("#pw-form");
if (pwForm) {
  pwForm.addEventListener("submit", async (e) => {
    e.preventDefault();
    const fd = new FormData(pwForm);
    if (fd.get("new") !== fd.get("confirm")) {
      toast("Yeni şifrələr uyğun gəlmir", "error");
      return;
    }
    try {
      await api("/api/password", { method: "POST", body: fd });
      pwForm.reset();
      toast("Şifrə dəyişdirildi");
    } catch (err) {
      toast(err.message, "error");
    }
  });
}

/* ---- FFmpeg ---- */
function paintFfmpeg(path) {
  const st = $("#ff-status");
  st.className = "status " + (path ? "running" : "missing");
  st.textContent = path ? "Tapıldı" : "Tapılmadı";
  $("#ff-path").innerHTML = path
    ? `${icon("check")}<span>İstifadə olunan yol:</span><code>${esc(path)}</code>`
    : `${icon("alert")}<span>FFmpeg tapılmadı — aşağıdakı addımlarla quraşdır.</span>`;
}

function paintJs(runtimes) {
  const names = { deno: "Deno", node: "Node.js", bun: "Bun", quickjs: "QuickJS" };
  const found = Object.entries(runtimes);
  const st = $("#js-status");
  st.className = "status " + (found.length ? "running" : "missing");
  st.textContent = found.length ? "Tapıldı" : "Tapılmadı";
  $("#js-path").innerHTML = found.length
    ? `${icon("check")}<span>İstifadə olunur:</span>${found.map(([k, p]) => `<code title="${esc(p)}">${esc(names[k] || k)}</code>`).join(" ")}`
    : `${icon("alert")}<span>Heç bir JavaScript mühiti tapılmadı — aşağıdakı addımlarla Deno quraşdır.</span>`;
}

async function loadSystem() {
  try {
    const d = await api("/api/system");
    paintFfmpeg(d.ffmpeg);
    paintJs(d.js_runtimes || {});
    const input = $("#ff-input");
    if (document.activeElement !== input) input.value = d.ffmpeg_custom;
  } catch (err) { /* sakitcə ötür */ }
}

$("#ff-form").addEventListener("submit", async (e) => {
  e.preventDefault();
  try {
    const d = await post("/api/ffmpeg", { location: $("#ff-input").value.trim() });
    paintFfmpeg(d.ffmpeg);
    toast(d.ffmpeg ? "FFmpeg yolu saxlanıldı" : "Saxlanıldı — FFmpeg hələ tapılmır", d.ffmpeg ? "success" : "error");
  } catch (err) {
    toast(err.message, "error");
  }
});

/* ---- Instagram hesabı ---- */
let igToken = null;
let igSwitching = false;

function paintInstagram(d) {
  const st = $("#ig-status");
  st.className = "status " + (d.connected ? "running" : "missing");
  st.textContent = d.connected ? "Qoşulub" : "Qoşulmayıb";

  const showConnected = d.connected && !igSwitching;
  $("#ig-connected").hidden = !showConnected;
  $("#ig-connect").hidden = showConnected;
  if (d.connected) {
    const name = d.username || "Instagram hesabı";
    $("#ig-name").textContent = d.username ? `@${d.username}` : name;
    $("#ig-avatar").textContent = name.charAt(0).toUpperCase();
    $("#ig-method").textContent = {
      password: "Şifrə ilə daxil olunub · Full HD şəkil və story aktivdir",
      sessionid: "sessionid ilə qoşulub · Full HD şəkil və story aktivdir",
      env: "INSTA_SESSIONID mühit dəyişənindən götürülür",
    }[d.method] || "";
    if (d.browser_tls) $("#ig-method").textContent += " · 🛡 Chrome kimi bağlanır";
    $("#ig-disconnect").hidden = d.source !== "panel";
    $("#ig-switch").hidden = d.source !== "panel";
  }
}

async function loadInstagram() {
  try { paintInstagram(await api("/api/instagram")); } catch (err) { /* sakitcə ötür */ }
}

function igConnected(username) {
  igSwitching = false;
  igToken = null;
  $("#ig-login").reset();
  $("#ig-2fa").reset();
  $("#ig-login").hidden = false;
  $("#ig-2fa").hidden = true;
  toast(`Instagram qoşuldu: @${username}`);
  loadInstagram();
}

async function withBusy(btn, label, fn) {
  const old = btn.innerHTML;
  btn.disabled = true;
  btn.textContent = label;
  try { await fn(); } finally { btn.disabled = false; btn.innerHTML = old; }
}

$("#ig-login").addEventListener("submit", (e) => {
  e.preventDefault();
  const f = new FormData(e.target);
  withBusy($("#ig-login-btn"), "Daxil olunur…", async () => {
    try {
      const d = await post("/api/instagram/login", { username: f.get("username"), password: f.get("password") });
      if (d.need_2fa) {
        igToken = d.token;
        $("#ig-login").hidden = true;
        $("#ig-2fa").hidden = false;
        $('#ig-2fa input[name="code"]').focus();
        return;
      }
      igConnected(d.username);
    } catch (err) {
      toast(err.message, "error");
    }
  });
});

$("#ig-2fa").addEventListener("submit", (e) => {
  e.preventDefault();
  const code = new FormData(e.target).get("code");
  withBusy($("#ig-2fa-btn"), "Yoxlanılır…", async () => {
    try {
      const d = await post("/api/instagram/2fa", { token: igToken, code });
      igConnected(d.username);
    } catch (err) {
      toast(err.message, "error");
      if (/vaxtı bitib/.test(err.message)) $("#ig-2fa-cancel").click();
    }
  });
});

$("#ig-2fa-cancel").addEventListener("click", () => {
  igToken = null;
  $("#ig-2fa").reset();
  $("#ig-2fa").hidden = true;
  $("#ig-login").hidden = false;
});

$("#ig-form").addEventListener("submit", (e) => {
  e.preventDefault();
  const input = $("#ig-input");
  const value = input.value.trim();
  if (!value) {
    toast("sessionid boşdur", "error");
    input.focus();
    return;
  }
  withBusy($("#ig-save"), "Yoxlanılır…", async () => {
    try {
      const d = await post("/api/instagram", { sessionid: value });
      input.value = "";
      input.type = "password";
      igConnected(d.username);
    } catch (err) {
      toast(err.message, "error");
    }
  });
});

$("#ig-switch").addEventListener("click", () => {
  igSwitching = true;
  loadInstagram();
});

$("#ig-disconnect").addEventListener("click", async () => {
  const ok = await confirmDialog({
    title: "Instagram hesabını ayır?",
    text: "Profil şəkilləri adi keyfiyyətdə göndəriləcək, story funksiyası dayanacaq.",
    ok: "Ayır",
    iconName: "logout",
  });
  if (!ok) return;
  try {
    await post("/api/instagram/disconnect", {});
    toast("Instagram hesabı ayrıldı");
  } catch (err) { toast(err.message, "error"); }
  igSwitching = false;
  loadInstagram();
});

loadBots();
loadSystem();
loadInstagram();
setInterval(() => { if (!document.hidden) loadBots(); }, 5000);

/* ---- İstifadəçi tətbiqi (Android) ---- */
async function loadUserApp(enabled) {
  let d;
  try {
    d = enabled === undefined ? await api("/api/userapp") : await post("/api/userapp", { enabled: enabled ? "1" : "0" });
  } catch (err) { toast(err.message, "error"); return; }
  $("#ua-enabled").checked = d.enabled;
  // localhost telefonda işləmir — yalnız şəbəkə ünvanları
  const urls = [...new Set([...d.lan_urls, d.this_url])].filter(u => !/\/\/(localhost|127\.)/.test(u));
  $("#ua-apk").innerHTML = d.apk
    ? urls.map(u => `<li><a class="name-link mono" href="${esc(u)}/app/apk">${esc(u)}/app/apk</a></li>`).join("")
    : `<li class="muted">APK hələ yoxdur — README → «Android tətbiqi» bölməsinə bax.</li>`;
  $("#ua-urls").innerHTML = urls.map(u => `<code>${esc(u)}/app</code>`).join(" · ") || "—";
}

$("#ua-enabled").addEventListener("change", e => {
  loadUserApp(e.target.checked);
  toast(e.target.checked ? "Brauzer versiyası açıldı" : "Brauzer versiyası bağlandı (APK-ya təsir etmir)");
});
loadUserApp();

/* ---- YouTube cookies ---- */
function renderYtCookies(d) {
  const el = $("#yt-status");
  if (!d.present) {
    el.className = "status missing";
    el.textContent = "Yüklənməyib";
  } else {
    const exp = d.expires ? new Date(d.expires * 1000) : null;
    const expired = exp && exp < new Date();
    el.className = `status ${expired ? "missing" : "running"}`;
    el.textContent = expired ? "Vaxtı bitib — yenisini yüklə"
      : `${d.youtube} cookie${exp ? ` · ${exp.toLocaleDateString("az")} qədər` : ""}`;
  }
  $("#yt-delete").hidden = !d.present;
  $("#yt-refresh").hidden = !d.present;
  const info = $("#yt-refresh-info"), r = d.refresh || {};
  info.hidden = !d.present;
  if (d.present) {
    const when = r.t ? new Date(r.t * 1000).toLocaleString("az") : null;
    let state = "hələ yoxlanmayıb";
    if (r.t && !r.ok) state = `⚠️ YouTube-a qoşulmaq alınmadı: ${r.error || ""}`;
    else if (r.logged_in === true) state = "✅ hesab daxil olub, cookies təzələndi";
    else if (r.logged_in === false) state = "❌ sessiya bağlanıb — yeni cookies yüklə";
    info.textContent = `Avtomatik təzələnmə: hər ${d.refresh_hours} saatdan bir. Son yoxlama: `
      + (when ? `${when} — ${state}` : state);
    if (r.logged_in === false) { el.className = "status missing"; el.textContent = "Sessiya bağlanıb — yenisini yüklə"; }
  }
}

async function loadYtCookies() {
  try { renderYtCookies(await api("/api/youtube-cookies")); } catch (err) { /* panel giriş */ }
}

$("#yt-form").addEventListener("submit", async e => {
  e.preventDefault();
  if (!$("#yt-file").files.length) { toast("cookies.txt faylını seç", "error"); return; }
  try {
    const d = await api("/api/youtube-cookies", { method: "POST", body: new FormData(e.target) });
    renderYtCookies(d);
    e.target.reset();
    const r = d.refresh || {};
    if (r.logged_in === false) toast("Cookies saxlandı, amma YouTube hesabı daxil olmuş görünmür — yenidən ixrac et", "error");
    else toast("YouTube cookies saxlandı — botlar növbəti yükləmədən istifadə edəcək");
  } catch (err) { toast(err.message, "error"); }
});

$("#yt-refresh").addEventListener("click", async () => {
  const btn = $("#yt-refresh");
  btn.disabled = true;
  try {
    const d = await post("/api/youtube-cookies/refresh", {});
    renderYtCookies(d);
    const r = d.refresh || {};
    toast(r.logged_in ? "Cookies işləyir və təzələndi" : (r.error || "Sessiya bağlanıb — yeni cookies yüklə"),
          r.logged_in ? "success" : "error");
  } catch (err) { toast(err.message, "error"); }
  finally { btn.disabled = false; }
});

$("#yt-delete").addEventListener("click", async () => {
  if (!(await confirmDialog({ title: "YouTube cookies silinsin?", ok: "Sil", iconName: "trash" }))) return;
  try { renderYtCookies(await post("/api/youtube-cookies/delete", {})); toast("Silindi"); }
  catch (err) { toast(err.message, "error"); }
});
loadYtCookies();
