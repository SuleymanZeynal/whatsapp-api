/* Xətalar səhifəsi: siyahı, filtrlər, həll təklifləri. */

const BOTS = {
  video_bot: { label: "Video", cls: "video", icon: "video" },
  avatar_bot: { label: "Avatar", cls: "avatar", icon: "avatar" },
  music_bot: { label: "Music", cls: "music", icon: "music" },
  safety_bot: { label: "Safety", cls: "safety", icon: "shield" },
  quiz_bot: { label: "Test", cls: "quiz", icon: "quiz" },
};
const PAGE = 50;
const state = { bot: "", level: "", limit: PAGE };
let listKey = null;

/* Tanınan xətalar üçün həll təklifləri (ilk uyğun gələn göstərilir). */
const HINTS = [
  {
    re: /Həyəcan \(/i,
    html: `«Evə çatdım» botunun həyəcanı bəzi kontaktlara çatmadı — adətən kontakt botu bloklayıb və ya
      söhbəti silib. Həmin adam botu yenidən açıb <code>/start</code> basmalıdır; lazım olsa istifadəçi
      ona yeni dəvət linki göndərsin (👥 Kontaktlar → ➕).`,
  },
  {
    re: /ffmpeg|ffprobe/i,
    html: `FFmpeg quraşdırılmayıb. Windows-da terminalda <code>winget install Gyan.FFmpeg</code> yaz,
      sonra terminalı bağlayıb yenidən aç və botu yenidən başlat. Və ya
      <a href="/settings#ffmpeg">Tənzimləmələrdə</a> FFmpeg qovluğunun yolunu göstər.`,
  },
  {
    re: /too many requests|müvəqqəti məhdudlaşdırdı/i,
    html: `Instagram qısa müddətdə çox sorğu gördü (429). Bot blok uzanmasın deyə 15 dəqiqə Instagram-a
      sorğu göndərmir — sonra özü yenidən işləyir. Tez-tez təkrarlanırsa: eyni anda başqa Instagram
      alətləri işlətmə, VPN-i söndür / aç və ya Instagram hesabını qoş (qoşulmuş hesab daha az bloklanır).`,
  },
  {
    re: /login-ə yönləndirdi/i,
    html: `Instagram daxil olmuş hesabın sorğusunu da giriş səhifəsinə yönləndirdi. Bir neçə dəqiqə gözlə;
      təkrarlanırsa telefonda Instagram-ı aç (təhlükəsizlik yoxlaması ola bilər) və
      <a href="/settings#instagram">Tənzimləmələrdə</a> yenidən daxil ol.`,
  },
  {
    re: /login required|instagram sessiyası|loginrequired|checkpoint|challenge_required|302 found when accessing https:\/\/www\.instagram/i,
    html: `Instagram hesabı qoşulmayıb və ya sessiyanın vaxtı bitib.
      <a href="/settings#instagram">Tənzimləmələr → Instagram hesabı</a> bölməsində istifadəçi adı
      və şifrə ilə yenidən daxil ol.`,
  },
  {
    re: /gizli hesab/i,
    html: `Gizli hesabın story-lərinə yalnız onu izləyən hesabla baxmaq olar.`,
  },
  {
    re: /token tapılmadı/i,
    html: `<a href="/settings">Tənzimləmələrdə</a> bu bot üçün BotFather token-ini əlavə et.`,
  },
  {
    re: /invalidtoken|unauthorized|rejected by the server/i,
    html: `Token səhvdir və ya ləğv edilib. @BotFather-da <code>/mybots</code> → bot → API Token ilə
      yeni token al və <a href="/settings">Tənzimləmələrdə</a> yenilə.`,
  },
  {
    re: /conflict|terminated by other getupdates/i,
    html: `Eyni bot iki yerdə işləyir (məs: həm <code>run_all.py</code>, həm panel). Birini dayandır.`,
  },
  {
    re: /private|login required|sign in|cookies|rate.?limit|429|too many requests/i,
    html: `Platforma girişi məhdudlaşdırıb (gizli hesab və ya çox sorğu). Bir az gözlə; davam edərsə
      <code>COOKIES_FILE</code> ilə brauzer cookies faylı ver.`,
  },
  {
    re: /unavailable|not available|removed|deleted|404/i,
    html: `Video/profil silinib, gizlidir və ya sənin ölkəndə bağlıdır.`,
  },
  {
    re: /too (big|large)|file is too big|413|50 mb/i,
    html: `Fayl Telegram-ın 50 MB limitini aşır. Daha qısa video/mahnı yoxla.`,
  },
  {
    re: /network|timed? ?out|connect|getaddrinfo|ssl/i,
    html: `İnternet bağlantısı problemi. Bağlantını yoxla, adətən özü düzəlir.`,
  },
  {
    re: /vaxtında təsdiq etmədi|timed out/i,
    html: `Telegram-a fayl yükləmə uzun çəkib. Bu, adətən xəta deyil — fayl istifadəçiyə çatdırılır
      (Söhbətlərdə "təsdiqlənmədi" qeydi ilə görünür). Bot böyük fayllar üçün 5 dəqiqəyə qədər gözləyir;
      tez-tez olursa internetinin <b>yükləmə (upload)</b> sürətini yoxla.`,
  },
  {
    re: /tiktok.*unexpected response|unexpected response from webpage/i,
    html: `TikTok bot qorumasını dəyişib. Bot avtomatik başqa brauzer kimi yenidən cəhd edir; yenə alınmırsa
      terminalda <code>pip install -U "yt-dlp[default,pin-curl-cffi]"</code> yaz və video botu yenidən başlat.
      Bəzi internet bağlantılarında (VPN, server IP) TikTok daha sərtdir — başqa şəbəkədə yoxla.`,
  },
  {
    re: /requested format is not available|javascript mühiti|n challenge|js runtime/i,
    html: `YouTube-un JavaScript qorumasını açmaq üçün kompüterdə JavaScript mühiti lazımdır. PowerShell-də
      <code>winget install DenoLand.Deno</code> yaz, terminalı bağlayıb aç və botları yenidən başlat.
      Sonra <code>pip install -U -r requirements.txt</code> ilə yt-dlp-ni yenilə.
      Vəziyyəti <a href="/settings#ffmpeg">Tənzimləmələrdə</a> görə bilərsən.`,
  },
  {
    re: /unsupported url|no video formats|unable to extract/i,
    html: `Bu link dəstəklənmir və ya sayt dəyişib. <code>pip install -U yt-dlp</code> ilə yenilə.`,
  },
];

function hintFor(err) {
  // Traceback-in yalnız son sətri ("XətaTipi: mətn") — fayl yolları səhv uyğunluq verməsin
  const lastLine = (err.detail || "").trim().split("\n").pop() || "";
  const text = `${err.message || ""} ${lastLine}`;
  const hit = HINTS.find((h) => h.re.test(text));
  return hit ? hit.html : "";
}

function itemHtml(e) {
  const b = BOTS[e.bot] || { label: e.bot || "Sistem", cls: "", icon: "bot" };
  const warn = e.level === "warning";
  const hint = hintFor(e);
  return `<article class="err-item ${warn ? "warning" : "error"}">
    <span class="err-icon">${icon(warn ? "warn" : "alert")}</span>
    <div class="err-body">
      <div class="err-top">
        <span class="pill ${b.cls}">${icon(b.icon)}${esc(b.label)}</span>
        <span class="pill ${warn ? "lvl-warning" : "lvl-error"}">${warn ? "Xəbərdarlıq" : "Xəta"}</span>
        <span class="time" data-ts="${esc(e.ts)}" title="${esc(fullTime(e.ts))}">${relTime(e.ts)}</span>
      </div>
      <p class="err-msg">${esc(e.message)}</p>
      ${e.context || e.username ? `<div class="err-meta">${[
        e.username ? `@${esc(e.username)}` : "",
        e.context ? esc(e.context) : "",
      ].filter(Boolean).join(" · ")}</div>` : ""}
      ${hint ? `<div class="err-hint">${icon("bulb")}<div><b>Necə düzəltmək olar:</b> ${hint}</div></div>` : ""}
      ${e.detail ? `<details class="err-detail"><summary>Texniki detallar</summary><pre>${esc(e.detail)}</pre></details>` : ""}
    </div>
  </article>`;
}

async function load() {
  try {
    const data = await api(`/api/errors?${new URLSearchParams(state)}`);
    const list = data.errors;
    const key = JSON.stringify(list.map((e) => e.id));
    if (key !== listKey) {
      listKey = key;
      $("#err-list").innerHTML = list.map(itemHtml).join("");
    } else {
      for (const t of $$("[data-ts]")) t.textContent = relTime(t.dataset.ts);
    }
    const filtered = state.bot || state.level;
    $("#empty").hidden = list.length > 0;
    $("#empty-title").textContent = filtered ? "Bu filtrə uyğun xəta yoxdur" : "Xəta yoxdur";
    $("#err-count").textContent = data.matched ? `Xətalar · ${data.matched}` : "Xətalar";
    $("#list-foot").hidden = list.length === 0;
    $("#shown").textContent = `${list.length} / ${data.matched} göstərilir`;
    $("#more").hidden = list.length >= data.matched;
    if (!filtered) $("#clear").hidden = data.matched === 0;
    if (list.length && !filtered) markErrorsSeen(list[0].id);
  } catch (err) {
    toast(err.message, "error");
  }
}

$("#f-bot").addEventListener("click", (e) => {
  const btn = e.target.closest("button");
  if (!btn) return;
  $$("#f-bot button").forEach((b) => b.classList.toggle("on", b === btn));
  Object.assign(state, { bot: btn.dataset.v, limit: PAGE });
  load();
});
$("#f-level").addEventListener("change", (e) => {
  Object.assign(state, { level: e.target.value, limit: PAGE });
  load();
});
$("#more").addEventListener("click", () => { state.limit += PAGE; load(); });
$("#clear").addEventListener("click", async () => {
  const ok = await confirmDialog({
    title: "Bütün xətaları təmizlə?",
    text: "Xəta jurnalı tamamilə silinəcək. Bu əməliyyat geri qaytarılmır.",
    ok: "Təmizlə",
    iconName: "trash",
  });
  if (!ok) return;
  try {
    await post("/api/errors/clear", {});
    toast("Xətalar təmizləndi");
    load();
  } catch (err) { toast(err.message, "error"); }
});

load();
setInterval(() => { if (!document.hidden) load(); }, 5000);
