/* Söhbətlər: gələn və göndərilən mesajlar, media önizləmə. */

const BOTS = {
  video_bot: { label: "Video", cls: "video", icon: "video" },
  avatar_bot: { label: "Avatar", cls: "avatar", icon: "avatar" },
  music_bot: { label: "Music", cls: "music", icon: "music" },
  safety_bot: { label: "Safety", cls: "safety", icon: "shield" },
  quiz_bot: { label: "Test", cls: "quiz", icon: "quiz" },
};
const KIND_LABEL = {
  photo: "📷 Şəkil", video: "🎬 Video", audio: "🎵 Audio", document: "📎 Fayl",
  voice: "🎤 Səs", animation: "🎞 GIF", video_note: "🎬 Video", sticker: "Stiker",
};
const TG_LIMIT = 20 * 1024 * 1024;

const state = { bot: "", q: "", open: null, deleted: false, stick: true };
let listKey = null;
let rendered = new Map(); // mesaj açarı -> imza (dəyişəndə yenilənir)

/* ---- köməkçilər ---- */
function linkify(text) {
  return esc(text).replace(/(https?:\/\/[^\s<]+)/g, '<a href="$1" target="_blank" rel="noopener noreferrer">$1</a>');
}
function sizeText(n) {
  if (!n) return "";
  const u = ["B", "KB", "MB", "GB"];
  let i = 0;
  while (n >= 1024 && i < u.length - 1) { n /= 1024; i++; }
  return `${n.toFixed(i ? 1 : 0)} ${u[i]}`;
}
function durText(s) {
  if (!s) return "";
  return `${Math.floor(s / 60)}:${String(s % 60).padStart(2, "0")}`;
}
function clock(iso) {
  const d = new Date(iso);
  return Number.isNaN(d.getTime()) ? "" : d.toLocaleTimeString("az", { hour: "2-digit", minute: "2-digit" });
}
function dayLabel(iso) {
  const d = new Date(iso);
  const today = new Date();
  const y = new Date(); y.setDate(today.getDate() - 1);
  if (d.toDateString() === today.toDateString()) return "Bu gün";
  if (d.toDateString() === y.toDateString()) return "Dünən";
  return d.toLocaleDateString("az", { day: "numeric", month: "long", year: "numeric" });
}
function displayName(u, chatId) {
  return u.first_name || (u.username ? `@${u.username}` : `ID ${chatId}`);
}
function hue(id) { return id ? (Number(id) * 47) % 360 : 230; }

/* ---- söhbət siyahısı ---- */
function previewText(c) {
  const prefix = { out: "Bot: ", admin: "Siz: " }[c.dir] || "";
  const body = c.kind && c.kind !== "text" ? (KIND_LABEL[c.kind] || c.kind) + (c.text ? ` · ${c.text}` : "") : (c.text || "");
  return prefix + body;
}

async function loadList() {
  let data;
  try {
    data = await api(`/api/chats?${new URLSearchParams({ bot: state.bot, q: state.q })}`);
  } catch (err) { return; }
  const key = JSON.stringify(data.chats.map((c) => [c.bot, c.chat_id, c.ts, c.total, c.blocked]));
  const box = $("#chat-list");
  $("#list-empty").hidden = data.chats.length > 0;
  if (key === listKey) {
    for (const t of $$("[data-ts]", box)) t.textContent = relTime(t.dataset.ts);
    return;
  }
  listKey = key;
  box.innerHTML = data.chats.map((c) => {
    const b = BOTS[c.bot] || { label: c.bot, cls: "", icon: "bot" };
    const name = displayName(c, c.chat_id);
    const active = state.open && state.open.bot === c.bot && state.open.chat === c.chat_id;
    return `<button type="button" class="chat-item${active ? " active" : ""}" data-bot="${esc(c.bot)}" data-chat="${c.chat_id}">
      <span class="uava" style="--hue:${hue(c.user_id)}">${esc(name.replace("@", "").charAt(0).toUpperCase() || "?")}</span>
      <span class="chat-item-body">
        <span class="chat-item-top">
          <b>${esc(name)}</b>${c.blocked ? '<span class="tag danger">bloklu</span>' : ""}
          <span class="time" data-ts="${esc(c.ts)}">${relTime(c.ts)}</span>
        </span>
        <span class="chat-item-preview">${esc(previewText(c))}</span>
        <span class="chat-item-meta">
          <span class="pill ${b.cls}">${icon(b.icon)}${esc(b.label)}</span>
          <span>${c.total} mesaj${c.n_media ? ` · ${c.n_media} media` : ""}</span>
        </span>
      </span>
    </button>`;
  }).join("");
}

/* ---- media ---- */
function mediaHtml(m, bot) {
  if (!m.file_id) {
    if (!m.pending) return "";
    return `<div class="m-pending">${icon("alert")}<span><b>${esc(KIND_LABEL[m.kind] || "Fayl")} göndərildi</b>
      Telegram vaxtında təsdiq etmədi (Timed out), ona görə önizləmə yoxdur. Fayl adətən yenə də çatdırılır.</span></div>`;
  }
  const src = `/media/${bot}/${encodeURIComponent(m.file_id)}`;
  const poster = m.thumb_file_id ? `/media/${bot}/${encodeURIComponent(m.thumb_file_id)}` : "";
  const tooBig = m.file_size && m.file_size > TG_LIMIT;
  const isImage = m.kind === "photo" || m.kind === "sticker" || (m.kind === "document" && (m.mime || "").startsWith("image/"));
  const facts = [
    m.width && m.height ? `${m.width}×${m.height}` : "",
    durText(m.duration),
    sizeText(m.file_size),
  ].filter(Boolean).join(" · ");
  const ratio = m.width && m.height ? ` style="aspect-ratio:${m.width}/${m.height}"` : "";
  const dl = tooBig ? "" : `<a class="m-dl" href="${src}?dl=1" title="Yüklə">${icon("download")}</a>`;
  const foot = `<div class="m-foot"><span>${esc(m.title || m.file_name || KIND_LABEL[m.kind] || "")}${facts ? ` · ${facts}` : ""}</span>${dl}</div>`;

  if (tooBig) {
    return `<div class="m-big">
      ${poster ? `<img class="m-img" loading="lazy" src="${poster}" alt="">` : ""}
      <div class="m-note">${icon("alert")}<span>Telegram 20 MB-dan böyük faylları panelə vermir — yalnız örtük göstərilir.</span></div>
      ${foot}</div>`;
  }
  if (isImage) {
    return `<a href="${src}" target="_blank" rel="noopener" class="m-link"><img class="m-img${m.kind === "sticker" ? " m-sticker" : ""}"${ratio} src="${src}" alt=""></a>${foot}`;
  }
  if (m.kind === "video" || m.kind === "video_note") {
    return `<video class="m-video"${ratio} controls preload="none" ${poster ? `poster="${poster}"` : ""} src="${src}"></video>${foot}`;
  }
  if (m.kind === "animation") {
    return `<video class="m-video"${ratio} autoplay muted loop playsinline src="${src}"></video>${foot}`;
  }
  if (m.kind === "audio" || m.kind === "voice") {
    return `<div class="m-audio">
      <span class="m-audio-icon">${icon("music")}</span>
      <div class="grow min0"><div class="m-audio-title">${esc(m.title || m.file_name || "Audio")}</div>
      <audio controls preload="none" src="${src}"></audio></div></div>${foot}`;
  }
  return `<a class="m-file" href="${src}?dl=1">${icon("file")}<span><b>${esc(m.file_name || "Fayl")}</b><small>${esc(sizeText(m.file_size))}</small></span></a>`;
}

function messageKey(m) { return `${m.dir}-${m.id}`; }
function messageSig(m) { return `${m.text || ""}|${m.edited_ts || ""}|${m.deleted || 0}|${m.file_id || ""}|${m.pending || 0}|${m.by_admin || 0}`; }

function messageHtml(m, bot) {
  const out = m.dir === "out";
  const meta = [clock(m.ts), m.edited_ts ? "redaktə edilib" : "", m.deleted ? "bot sildi" : ""].filter(Boolean).join(" · ");
  const text = m.text ? `<div class="msg-text">${linkify(m.text)}</div>` : "";
  const media = out ? mediaHtml(m, bot) : "";
  const admin = m.by_admin ? '<span class="admin-tag">Admin</span>' : "";
  return `<div class="msg ${out ? "out" : "in"}${m.by_admin ? " admin" : ""}${m.deleted ? " deleted" : ""}${media ? " has-media" : ""}" data-key="${messageKey(m)}" data-day="${esc(dayLabel(m.ts))}">
    <div class="bubble">${media}${text}<div class="msg-meta">${admin}${esc(meta)}</div></div>
  </div>`;
}

/* ---- açıq söhbət ---- */
async function loadChat(scrollToEnd = false) {
  const open = state.open;
  if (!open) return;
  let data;
  try {
    data = await api(`/api/chats/${open.bot}/${open.chat}?deleted=${state.deleted ? 1 : 0}`);
  } catch (err) { toast(err.message, "error"); return; }
  if (!state.open || state.open.chat !== open.chat || state.open.bot !== open.bot) return;

  const u = data.user;
  const b = BOTS[data.bot] || { label: data.bot, cls: "", icon: "bot" };
  const name = displayName(u, data.chat_id);
  $("#c-ava").textContent = name.replace("@", "").charAt(0).toUpperCase() || "?";
  $("#c-ava").style.setProperty("--hue", hue(u.user_id));
  $("#c-name").innerHTML = `${esc(name)}${u.blocked ? ' <span class="tag danger">bloklu</span>' : ""}`;
  $("#c-meta").innerHTML = `<span class="pill ${b.cls}">${icon(b.icon)}${esc(b.label)} bot</span>
    ${u.username ? `<span>@${esc(u.username)}</span>` : ""}<span>ID ${u.user_id || data.chat_id}</span>`;
  $("#hidden-count").textContent = data.hidden_deleted ? `(${data.hidden_deleted})` : "";
  $("#deleted-toggle").hidden = !data.hidden_deleted;

  const body = $("#chat-body");

  if (!data.messages.length) {
    body.innerHTML = '<div class="empty small-empty"><b>Mesaj yoxdur</b></div>';
    rendered = new Map();
    return;
  }
  if (body.querySelector(".empty")) body.innerHTML = "";

  // Yalnız yeni / dəyişən mesajları əlavə et — oynayan video dayanmasın
  let lastDay = body.lastElementChild ? body.lastElementChild.dataset.day : null;
  for (const m of data.messages) {
    const key = messageKey(m);
    const sig = messageSig(m);
    if (rendered.get(key) === sig) continue;
    const html = messageHtml(m, data.bot);
    const existing = body.querySelector(`[data-key="${key}"]`);
    if (existing) {
      existing.outerHTML = html;
    } else {
      const day = dayLabel(m.ts);
      if (day !== lastDay) {
        body.insertAdjacentHTML("beforeend", `<div class="day-sep" data-day="${esc(day)}"><span>${esc(day)}</span></div>`);
        lastDay = day;
      }
      body.insertAdjacentHTML("beforeend", html);
    }
    rendered.set(key, sig);
  }
  if (scrollToEnd) state.stick = true;
  if (state.stick) body.scrollTop = body.scrollHeight;
}

function openChat(bot, chat, push = true) {
  state.open = { bot, chat: Number(chat) };
  rendered = new Map();
  $("#chat-body").innerHTML = "";
  $("#placeholder").hidden = true;
  $("#view").hidden = false;
  $("#shell").classList.add("open");
  for (const el of $$(".chat-item")) {
    el.classList.toggle("active", el.dataset.bot === bot && Number(el.dataset.chat) === Number(chat));
  }
  if (push) history.replaceState(null, "", `/chats?bot=${bot}&chat=${chat}`);
  resetComposer();
  const b = BOTS[bot];
  $("#composer-hint").textContent = `Mesaj ${b ? b.label + " bot" : "bot"} vasitəsilə istifadəçiyə göndəriləcək`;
  loadChat(true);
}

/* ---- paneldən mesaj göndərmə ---- */
const MAX_UPLOAD = 50 * 1024 * 1024;
let attached = null;

function resetComposer() {
  $("#msg-input").value = "";
  autosize();
  setAttachment(null);
}
function autosize() {
  const t = $("#msg-input");
  t.style.height = "auto";
  t.style.height = `${Math.min(t.scrollHeight, 160)}px`;
}
function setAttachment(file) {
  attached = file;
  $("#file-input").value = "";
  $("#attach-chip").hidden = !file;
  if (file) $("#attach-name").textContent = `${file.name} · ${sizeText(file.size)}`;
  $("#msg-input").placeholder = file ? "Faylın altına yazı (istəyə bağlı)…" : "Mesaj yaz… (Enter — göndər, Shift+Enter — yeni sətir)";
  $("#msg-input").maxLength = file ? 1024 : 4096;
}

$("#file-input").addEventListener("change", (e) => {
  const file = e.target.files[0];
  if (!file) return;
  if (file.size > MAX_UPLOAD) {
    toast("Fayl çox böyükdür — Telegram botu 50 MB-a qədər göndərə bilir.", "error");
    e.target.value = "";
    return;
  }
  setAttachment(file);
  $("#msg-input").focus();
});
$("#attach-remove").addEventListener("click", () => setAttachment(null));
$("#msg-input").addEventListener("input", autosize);
$("#msg-input").addEventListener("keydown", (e) => {
  if (e.key === "Enter" && !e.shiftKey && !e.isComposing) {
    e.preventDefault();
    $("#composer").requestSubmit();
  }
});

let sending = false;
$("#composer").addEventListener("submit", async (e) => {
  e.preventDefault();
  if (sending || !state.open) return;
  const text = $("#msg-input").value.trim();
  if (!text && !attached) return;

  const { bot, chat } = state.open;
  const fd = new FormData();
  fd.append("text", text);
  if (attached) fd.append("file", attached);

  sending = true;
  const btn = $("#send-btn");
  btn.disabled = true;
  btn.classList.add("busy");
  try {
    await api(`/api/chats/${bot}/${chat}/send`, { method: "POST", body: fd });
    if (state.open && state.open.bot === bot && state.open.chat === chat) resetComposer();
    await loadChat(true);
    listKey = null;
    loadList();
  } catch (err) {
    toast(err.message, "error");
  } finally {
    sending = false;
    btn.disabled = false;
    btn.classList.remove("busy");
    $("#msg-input").focus();
  }
});

/* ---- hadisələr ---- */
$("#chat-list").addEventListener("click", (e) => {
  const item = e.target.closest(".chat-item");
  if (item) openChat(item.dataset.bot, item.dataset.chat);
});
$("#back").addEventListener("click", () => {
  $("#shell").classList.remove("open");
  state.open = null;
  $("#view").hidden = true;
  $("#placeholder").hidden = false;
  history.replaceState(null, "", "/chats");
  for (const el of $$(".chat-item")) el.classList.remove("active");
});
$("#f-bot").addEventListener("click", (e) => {
  const btn = e.target.closest("button");
  if (!btn) return;
  $$("#f-bot button").forEach((b) => b.classList.toggle("on", b === btn));
  state.bot = btn.dataset.v;
  listKey = null;
  loadList();
});
let qTimer;
$("#f-q").addEventListener("input", (e) => {
  clearTimeout(qTimer);
  qTimer = setTimeout(() => { state.q = e.target.value.trim(); listKey = null; loadList(); }, 300);
});
$("#show-deleted").addEventListener("change", (e) => {
  state.deleted = e.target.checked;
  rendered = new Map();
  $("#chat-body").innerHTML = "";
  loadChat(true);
});
// Söhbətin sonundasansa, şəkillər yüklənəndə də sonda qal; yuxarı oxuyursansa yerindən oynatma
$("#chat-body").addEventListener("scroll", (e) => {
  const b = e.target;
  state.stick = b.scrollHeight - b.scrollTop - b.clientHeight < 80;
});
for (const type of ["load", "loadedmetadata"]) {
  $("#chat-body").addEventListener(type, () => {
    if (state.stick) $("#chat-body").scrollTop = $("#chat-body").scrollHeight;
  }, true);
}
// Media yüklənməsə (məs: fayl Telegram-da yoxdur) — səliqəli yer tutucu göstər
$("#chat-body").addEventListener("error", (e) => {
  const el = e.target;
  if (!(el instanceof HTMLImageElement || el instanceof HTMLVideoElement || el instanceof HTMLAudioElement)) return;
  if (el.dataset.failed) return;
  el.dataset.failed = "1";
  const ph = document.createElement("div");
  ph.className = "m-missing";
  ph.innerHTML = `${icon("alert")}<span>Media yüklənmədi</span>`;
  (el.closest(".m-link") || el).replaceWith(ph);
}, true);

/* ---- başlanğıc ---- */
const params = new URLSearchParams(location.search);
loadList().then(() => {
  if (params.get("bot") && params.get("chat")) openChat(params.get("bot"), params.get("chat"), false);
});
// Açıq söhbət hər 3 san., siyahı hər 6 san. yenilənir (istifadəçinin cavabı tez görünsün)
setInterval(() => { if (!document.hidden) loadChat(); }, 3000);
setInterval(() => { if (!document.hidden) loadList(); }, 6000);
