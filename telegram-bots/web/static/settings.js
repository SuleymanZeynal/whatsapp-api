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

async function loadSystem() {
  try {
    const d = await api("/api/system");
    paintFfmpeg(d.ffmpeg);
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

/* ---- Instagram sessiyası ---- */
function paintInstagram(d) {
  const st = $("#ig-status");
  st.className = "status " + (d.connected ? "running" : "missing");
  st.textContent = d.connected ? "Qoşulub" : "Qoşulmayıb";
  $("#ig-info").innerHTML = d.connected
    ? `${icon("check")}<span>${d.source === "env"
        ? "Sessiya <code>INSTA_SESSIONID</code> mühit dəyişənindən götürülür."
        : `Hesab: <code>@${esc(d.username)}</code> — Full HD şəkil və story aktivdir.`}</span>`
    : `${icon("alert")}<span>Qoşulmayıb — profil şəkli 320×320 olacaq, story işləməyəcək.</span>`;
  $("#ig-actions").hidden = !(d.connected && d.source === "panel");
  $("#ig-save").textContent = d.connected ? "Yenilə" : "Qoş";
}

async function loadInstagram() {
  try { paintInstagram(await api("/api/instagram")); } catch (err) { /* sakitcə ötür */ }
}

$("#ig-form").addEventListener("submit", async (e) => {
  e.preventDefault();
  const input = $("#ig-input");
  const value = input.value.trim();
  if (!value) {
    toast("sessionid boşdur", "error");
    input.focus();
    return;
  }
  const btn = $("#ig-save");
  btn.disabled = true;
  btn.textContent = "Yoxlanılır…";
  try {
    const d = await post("/api/instagram", { sessionid: value });
    input.value = "";
    input.type = "password";
    toast(`Instagram qoşuldu: @${d.username}`);
  } catch (err) {
    toast(err.message, "error");
  }
  btn.disabled = false;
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
  loadInstagram();
});

loadBots();
loadSystem();
loadInstagram();
setInterval(() => { if (!document.hidden) loadBots(); }, 5000);
