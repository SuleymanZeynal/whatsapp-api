# 🤖 Telegram Botlar Platforması

Bir layihədə **4 ayrı Telegram botu**:

| Bot | Qovluq | İş |
|-----|--------|-----|
| 🎬 **Video bot** | `video_bot/` | YouTube, **TikTok (logosuz)**, Instagram, Twitter/X və 1000+ saytdan video yükləyir |
| 🖼️ **Avatar bot** | `avatar_bot/` | TikTok/Instagram **profil şəkli Full HD** + Instagram **story-lərinə anonim baxış** |
| 🎵 **Music bot** | `music_bot/` | YouTube-dan **MP3** yükləyir — həm tək link, həm də **bütün pleylist** |
| 🛡 **Safety bot** (Evə çatdım) | `safety_bot/` | Yola çıxanı izləyir — vaxtında çatmasa, cavab verməsə və ya SOS bassa **yaxınlarına son lokasiyası ilə xəbər verir** |
| 📊 **Web panel** | `web/` | Botlara yazılan **bütün mesaj, komanda və linkləri** canlı izləyir |

Ortaq kod `shared/` qovluğundadır. Bütün mesajlar `bots.db` (SQLite) bazasında saxlanılır.

---

## 1️⃣ Tələblər

- **Python 3.9+**
- **FFmpeg** (music_bot mp3-ə çevirmək üçün; yoxdursa mahnılar m4a kimi göndərilir)
  - Windows: `winget install Gyan.FFmpeg`, sonra terminalı **bağlayıb yenidən aç**
    və `ffmpeg -version` ilə yoxla. winget yoxdursa
    [gyan.dev](https://www.gyan.dev/ffmpeg/builds/)-dən "release essentials" zip-i yüklə,
    `C:\ffmpeg`-ə çıxar və paneldə **Tənzimləmələr → FFmpeg** bölməsinə `C:\ffmpeg\bin` yaz
  - Ubuntu/Debian: `sudo apt install ffmpeg`
  - Mac: `brew install ffmpeg`

## 2️⃣ Qurulum

```bash
cd telegram-bots
pip install -r requirements.txt
```

## 3️⃣ Bot token-lərini al

[@BotFather](https://t.me/BotFather)-da `/newbot` ilə **hər bot üçün ayrı bot** yarat
(hər biri üçün ayrı token alacaqsan).

**Profil şəkilləri** hazırdır — `assets/avatars/` qovluğunda (1024×1024 PNG, redaktə üçün SVG):
@BotFather → `/setuserpic` → botu seç → uyğun şəkli **foto kimi** göndər.

| Bot | Şəkil |
|-----|-------|
| Video bot | `assets/avatars/video_bot.png` |
| Avatar bot | `assets/avatars/avatar_bot.png` |
| Music bot | `assets/avatars/music_bot.png` |
| Safety bot | `assets/avatars/safety_bot.png` |

## 4️⃣ İşə sal

### 🅰️ Ən asan yol — hər şey paneldən (export lazım DEYİL, Windows üçün ideal)

```bash
python -m web.app
```
1. Brauzerdə aç: **http://localhost:8080**
2. **İlk açılışda** panel giriş şifrəsini təyin etməyini istəyəcək (bir dəfəlik)
3. Avtomatik **Tənzimləmələr** səhifəsinə keçirsən → hər bot üçün token-i yaz → **Saxla**
4. Hər botu **Başlat** düyməsi ilə işə sal

> Token-lər `bots.db` bazasında saxlanılır, bir dəfə yazmaq kifayətdir.
> Paneldən botları başlat / dayandır / yenidən başlat edə bilərsən.

### 🅱️ Alternativ — terminaldan (env dəyişənləri ilə)

```bash
export VIDEO_BOT_TOKEN="video_botun_tokeni"
export AVATAR_BOT_TOKEN="avatar_botun_tokeni"
export MUSIC_BOT_TOKEN="music_botun_tokeni"
export SAFETY_BOT_TOKEN="safety_botun_tokeni"

python run_all.py          # bütün botlar + panel birlikdə
```
Windows PowerShell: `$env:VIDEO_BOT_TOKEN="..."`

**Ayrıca işə salmaq:**
```bash
python -m video_bot.bot
python -m avatar_bot.bot
python -m music_bot.bot
python -m safety_bot.bot
```

> ⚠️ Bir metodu seç: ya paneldən başlat, ya da `run_all.py` ilə — ikisini
> eyni anda işlətmə (eyni bot iki dəfə açılmasın).

---

## 📖 İstifadə

### 🎬 Video bot
Video linkini göndər → video gəlir. TikTok logosuz, Instagram dəstəklənir.

### 🖼️ Avatar bot
**Profil şəkli:**
- Profil linkini göndər (TikTok və ya Instagram), **və ya**
- `/tiktok istifadeci_adi`
- `/insta istifadeci_adi`

Şəkil **document** kimi göndərilir ki, Telegram keyfiyyəti aşağı salmasın.

**Instagram story-ləri (anonim):**
- `/story istifadeci_adi` və ya story linkini göndər (`instagram.com/stories/...`)
- Son 24 saatın bütün story-ləri albom şəklində gəlir (foto + video)
- Story-lər "baxıldı" kimi işarələnmir — hesab sahibi baxdığını görmür
- Gizli hesabların story-lərinə baxmaq olmur

#### 🔑 Instagram hesabı (Full HD və story üçün vacibdir)
Instagram **Full HD (1080×1080)** profil şəklini və **story-ləri** yalnız daxil olmuş
hesaba göstərir (anonim story saytları da arxada öz hesablarını istifadə edir).
Hesab qoşulmasa profil şəkli 320×320 olur, story isə işləmir.

Paneldə **Tənzimləmələr → Instagram hesabı** bölməsində:
1. **Ayrıca (ikinci) hesabın** istifadəçi adını və şifrəsini yaz → **Daxil ol**
2. Hesabda 2 addımlı təsdiq varsa, SMS / autentifikator kodunu yaz → **Təsdiqlə**

- 🔒 Şifrə saxlanmır — yalnız giriş sessiyası (cookie-lər) `bots.db`-də qalır
- 🛡 Bot Instagram-a **real Chrome brauzeri kimi** qoşulur (TLS barmaq izi daxil, `curl_cffi`) —
  Instagram-ın botu tanıyıb 429 / 302 ilə bloklaması azalır. Söndürmək üçün: `INSTAGRAM_IMPERSONATE=0`
- ⏳ Instagram 429 versə bot gözləyib donmur: 15 dəqiqə Instagram-a sorğu göndərmir, sonra özü davam edir
- 🕶 Story-lərə baxanda bu hesabın adı "baxanlar" siyahısına düşmür
  (story-lər "baxıldı" kimi işarələnmir)
- Instagram "təhlükəsizlik yoxlaması" istəsə: telefonda Instagram-ı aç, "Bu mən idim"
  təsdiqlə və yenidən cəhd et. Alınmasa, **Alternativ: sessionid ilə qoş** bölməsindən
  brauzerdəki `sessionid` cookie-sini yapışdır
- Sessiyanın vaxtı bitəndə **Xətalar** səhifəsində xəbərdarlıq çıxır — yenidən daxil ol

BotFather-da avatar botun komandalarına bunu da əlavə et (`/setcommands`):
```
start - Botu başlat
tiktok - TikTok profil şəkli: /tiktok ad
insta - Instagram profil şəkli (Full HD): /insta ad
story - Instagram story-ləri (anonim): /story ad
```

### 🎵 Music bot
- **Tək mahnı:** YouTube video linkini göndər → mp3 gəlir
- **Pleylist:** pleylist linkini göndər → mahnılar **bir-bir** yüklənib göndərilir
  (standart limit: 30 mahnı, `MAX_PLAYLIST_ITEMS` ilə dəyişilir)

### 🛡 Safety bot — «Evə çatdım»
Gecə evə qayıdanda, taksiyə minəndə, tək yola çıxanda yaxınların rahat olsun deyə.

1. **👥 Kontaktlar → ➕ Kontakt əlavə et** — bot dəvət linki verir, onu anana / dostuna göndər.
   O, linki açıb **«Qəbul edirəm»** basır (Telegram botu yalnız onu başlatmış adama yaza bilir,
   ona görə kontaktlar linklə qoşulur). Ən çox 5 kontakt.
2. **🚶 Yola çıxıram** — nə qədər vaxta çatacağını seç (10 dəq … 2 saat, və ya yaz: `25`, `1.5 saat`)
   və **canlı lokasiyanı paylaş** (📎 → Lokasiya → Canlı lokasiya).
3. Çatanda **✅ Çatdım** bas.

Nə vaxt həyəcan verilir:
- ⏰ **Vaxt bitdi** → bot əvvəl səndən soruşur («Çatdım / +10 dəq / Kömək»). Seçdiyin gözləmə
  müddətində (standart 5 dəq) cavab verməsən, kontaktlarına **son lokasiyanla** birlikdə yazır.
- 🧍 **15 dəqiqə tərpənmirsən** (və ya canlı lokasiya dayanıb) → yenə əvvəl səndən soruşur.
- 🆘 **SOS** → dərhal.
- 🤫 **Gizli SOS sözü** (⚙️ Tənzimləmələr) — məs: «çörək aldım». Bu sözü bota yazsan, bot adi
  cavab verir («✅ Yaxşı, qeyd etdim»), amma kontaktlarına **gizlicə** həyəcan göndərir.
  Yanındakı adam heç nə başa düşmür. Söz yazılanda bot mesajı dərhal silir.

Həyəcan zamanı kontaktlar:
- 🗺 **keçdiyi yolun xəritəsini** alır — 🟢 başlanğıc, mavi xətt (yol), 🔴 son yer, məsafə (km) və vaxt;
  həyəcan davam etdikcə xəritə **10 dəqiqədən bir** yenilənib səssiz göndərilir;
- 📍 2 dəqiqədən bir yeni lokasiyanı alır (Telegram-da toxunub naviqasiya ilə gedə bilərlər);
- **🗺 Yol və son lokasiya** düyməsi ilə istədikləri vaxt baxa bilir, **✅ Əlaqə saxladım** ilə həyəcanı dayandırır. Sən «✅ Mən yaxşıyam»
basanda hamıya «təhlükəsizdir» yazılır.

Əlavə: **🏠 Ev** təyin etsən, evə çatanda səfər özü bitir; **🔔 Bildiriş** açsan, yola çıxanda
və çatanda kontaktlara səssiz xəbər gedir.

Məxfilik: kontaktlar səni **yalnız həyəcan zamanı** görür. Koordinatlar və keçilən yol yalnız səfər
davam edərkən saxlanılır, səfər bitən kimi silinir; web panelə koordinat və xəritə yazılmır
(sadəcə «📍 Lokasiya» və «🗺 Marşrut xəritəsi (məxfi)»).

Xəritə [OpenStreetMap](https://www.openstreetmap.org/copyright) plitələrindən çəkilir (Pillow lazımdır —
`requirements.txt`-dədir). Plitələr yalnız həyəcan zamanı yüklənir. Xəritə serveri cavab verməsə,
kontaktlara yenə də lokasiya gedir, panelin Xətalar səhifəsində xəbərdarlıq görünür.

| Dəyişən | Nə üçün |
|---------|---------|
| `SAFETY_ROUTE_MAP=0` | Marşrut xəritəsini söndür (yalnız lokasiya göndərilsin) |
| `SAFETY_TILE_URL` | Başqa xəritə provayderi, məs: `https://api.maptiler.com/maps/streets/256/{z}/{x}/{y}.png?key=...` |
| `SAFETY_TILE_UA` | Xəritə sorğularının User-Agent-i |

> ⚠️ Bot təcili yardım xidməti deyil və telefonda internet olmasa işləmir. Real təhlükədə **112**-yə zəng et.
> Bot vaxtı Azərbaycan saatı ilə göstərir (`SAFETY_TZ_OFFSET=4`).

BotFather üçün komandalar (`/setcommands`) — bot onları özü də qurur:
```
yol - 🚶 Yola çıxıram
catdim - ✅ Çatdım
sos - 🆘 Təcili kömək
kontaktlar - 👥 Kontaktlar
ayarlar - ⚙️ Tənzimləmələr
komek - ℹ️ Necə işləyir
```

---

## 📊 Web Panel (izləmə)

Botlara gələn hər mesaj, komanda və link avtomatik `bots.db`-yə yazılır.
Paneldən hamısını canlı görə bilərsən.

```bash
python -m web.app                      # və ya run_all.py avtomatik işə salır
```

Brauzerdə aç: **http://localhost:8080** (serverdə: `http://SERVER_IP:8080`)

### 🔐 Şifrə
- **İlk açılışda** panel şifrəni təyin etməyini istəyir. Şifrə bazada açıq mətn kimi
  yox, **hash** şəklində saxlanılır.
- Sonra **Tənzimləmələr → Panel şifrəsi** bölməsindən dəyişə bilərsən.
- **Şifrəni unutmusan?**
  ```bash
  python -m web.app --reset-password
  ```
  Panel növbəti dəfə açılanda yeni şifrə təyin etməyini istəyəcək.

> ⚠️ Paneli serverə qoyanda **dərhal aç və şifrəni təyin et** — şifrə təyin
> olunana qədər ilk açan şəxs onu təyin edə bilər.

### Panel nə göstərir
- 📈 Statistika: ümumi mesaj, bu gün, istifadəçi sayı, bloklananlar, bot üzrə bölgü
- 📊 **Qrafik**: son 14 günün gündəlik mesaj sayı (üzərinə gələndə dəqiq rəqəm)
- 🕒 Canlı cədvəl (hər 4 saniyədə yenilənir), ilk 50 sətir + "Daha çox göstər"
- 🔎 Filtr: bota görə, növə görə (komanda/link/mesaj), mətn/istifadəçi axtarışı
- 🚫 **Bloklama**: istifadəçini blokla/aç. Bloklanan şəxsin mesajları yenə qeyd
  olunur, amma **bot ona cavab vermir**. Blok bütün botlara təsir edir.
- 💬 **Söhbətlər** səhifəsi: hər istifadəçi ilə botun yazışması — istifadəçinin yazdıqları
  və botun ona göndərdiyi **mesajlar, video, mp3, HD şəkil və story-lər** (paneldə izlə/dinlə/yüklə).
  İcmal cədvəlində istifadəçinin adına klikləyəndə onun söhbəti açılır.
  - Fayllar diskdə saxlanmır: panel lazım olanda onları Telegram-dan gətirir (bot token-i brauzerə getmir)
  - Telegram bot API 20 MB-dan böyük faylları vermir — belə videolarda yalnız örtük şəkli görünür
  - Bot sonradan sildiyi status mesajları ("⏳ Yüklənir...") gizlidir, "Silinənlər" ilə göstərmək olar
  - Bu yenilikdən əvvəl göndərilmiş mesajlar qeyd olunmayıb — yalnız bundan sonrakılar görünür
  - ✉️ **Paneldən cavab yaz**: söhbətin altındakı sahədən istifadəçiyə həmin bot adından
    mesaj göndər. `Enter` — göndər, `Shift+Enter` — yeni sətir. 📎 ilə şəkil, video, mp3 və
    ya istənilən fayl (50 MB-a qədər) əlavə etmək olar, yazdığın mətn onun altyazısı olur.
    Sənin göndərdiklərin **ADMİN** nişanı ilə görünür, siyahıda "Siz:" yazılır.
    Söhbət hər 3 saniyədə özü yenilənir — istifadəçinin cavabı dərhal görünür.
  - İstifadəçi botu bloklayıbsa və ya botu heç başlatmayıbsa, panel bunu aydın yazır
- ⚠️ **Xətalar** səhifəsi: botlarda baş verən hər xəta (kim, hansı mesajda, texniki
  detal) və **necə düzəltmək olar** təklifi. Yeni xəta olanda menyuda qırmızı nişan çıxır.
  Bot çökəndə (məs: səhv token) səbəbi də burada görünür.
- 🌗 Açıq / qaranlıq tema, telefonda da rahat işləyir

| Dəyişən | Nə üçün |
|---------|---------|
| `PANEL_PORT` | Panel portu (standart 8080) |
| `PANEL_PASSWORD` | İstəyə bağlı: şifrəni env ilə vermək (onda ilk açılış səhifəsi çıxmır) |
| `RUN_PANEL=0` | `run_all.py`-da paneli işə salma |

## 🔒 Əlavə tənzimləmələr (istəyə bağlı)

| Dəyişən | Nə üçün |
|---------|---------|
| `COOKIES_FILE` | Instagram/qapalı videolar üçün brauzer cookies.txt yolu (video_bot) |
| `INSTA_SESSIONID` | Instagram sessionid (paneldəki sahənin əvəzinə env ilə vermək üçün) |
| `INSTA_USER` + `INSTA_SESSIONFILE` | Alternativ: instaloader sessiya faylı ilə login |
| `MAX_PLAYLIST_ITEMS` | Pleylistdən maksimum mahnı sayı (music_bot) |

---

## ☁️ 24 saat pulsuz işlətmək

- **Oracle Cloud Free Tier** — həmişəlik pulsuz VPS. `run_all.py`-ı `systemd` və ya `screen` ilə işlət.
- **Railway / Render** — GitHub-dan deploy. Token-ləri environment variable kimi ver.
- FFmpeg serverdə də quraşdırılmalıdır (music_bot üçün).

## ⚠️ Qeydlər

- Telegram limiti: fayllar **50 MB-dan kiçik** olmalıdır.
- TikTok/Instagram səhifə strukturunu dəyişdirə bilər; o halda `yt-dlp` və `instaloader`-i yenilə: `pip install -U yt-dlp instaloader`.
- Yalnız icazəli / açıq məzmunu yüklə — müəllif hüquqlarına hörmət et.
