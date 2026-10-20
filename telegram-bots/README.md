# 🤖 Telegram Botlar Platforması

Bir layihədə **3 ayrı Telegram botu**:

| Bot | Qovluq | İş |
|-----|--------|-----|
| 🎬 **Video bot** | `video_bot/` | YouTube, **TikTok (logosuz)**, Instagram, Twitter/X və 1000+ saytdan video yükləyir |
| 🖼️ **Avatar bot** | `avatar_bot/` | TikTok və Instagram **profil şəkillərini HD** formatda yükləyir |
| 🎵 **Music bot** | `music_bot/` | YouTube-dan **MP3** yükləyir — həm tək link, həm də **bütün pleylist** |
| 📊 **Web panel** | `web/` | Botlara yazılan **bütün mesaj, komanda və linkləri** canlı izləyir |

Ortaq kod `shared/` qovluğundadır. Bütün mesajlar `bots.db` (SQLite) bazasında saxlanılır.

---

## 1️⃣ Tələblər

- **Python 3.9+**
- **FFmpeg** (yalnız music_bot üçün — mp3-ə çevirmək lazımdır)
  - Ubuntu/Debian: `sudo apt install ffmpeg`
  - Mac: `brew install ffmpeg`
  - Windows: [ffmpeg.org](https://ffmpeg.org/download.html)-dan yüklə

## 2️⃣ Qurulum

```bash
cd telegram-bots
pip install -r requirements.txt
```

## 3️⃣ 3 bot token-i al

[@BotFather](https://t.me/BotFather)-da `/newbot` ilə **3 ayrı bot** yarat
(hər biri üçün ayrı token alacaqsan).

## 4️⃣ İşə sal

### 🅰️ Ən asan yol — hər şey paneldən (export lazım DEYİL, Windows üçün ideal)

```bash
python -m web.app
```
1. Brauzerdə aç: **http://localhost:8080** (şifrə ilə gir)
2. Yuxarıdan **⚙️ Tənzimləmələr**-ə keç
3. 3 token-i yaz → **💾 Saxla**
4. Aşağıdan hər botu **▶ Başlat** düyməsi ilə işə sal

> Token-lər `bots.db` bazasında saxlanılır, bir dəfə yazmaq kifayətdir.
> Paneldən botları başlat / dayandır / yenidən başlat edə bilərsən.

### 🅱️ Alternativ — terminaldan (env dəyişənləri ilə)

```bash
export VIDEO_BOT_TOKEN="video_botun_tokeni"
export AVATAR_BOT_TOKEN="avatar_botun_tokeni"
export MUSIC_BOT_TOKEN="music_botun_tokeni"
export PANEL_PASSWORD="öz_şifrən"

python run_all.py          # 3 bot + panel birlikdə
```
Windows PowerShell: `$env:VIDEO_BOT_TOKEN="..."`

**Ayrıca işə salmaq:**
```bash
python -m video_bot.bot
python -m avatar_bot.bot
python -m music_bot.bot
```

> ⚠️ Bir metodu seç: ya paneldən başlat, ya da `run_all.py` ilə — ikisini
> eyni anda işlətmə (eyni bot iki dəfə açılmasın).

---

## 📖 İstifadə

### 🎬 Video bot
Video linkini göndər → video gəlir. TikTok logosuz, Instagram dəstəklənir.

### 🖼️ Avatar bot
- Profil linkini göndər (TikTok və ya Instagram), **və ya**
- `/tiktok istifadeci_adi`
- `/insta istifadeci_adi`

Şəkil **document** kimi göndərilir ki, Telegram keyfiyyəti aşağı salmasın (HD qalır).

### 🎵 Music bot
- **Tək mahnı:** YouTube video linkini göndər → mp3 gəlir
- **Pleylist:** pleylist linkini göndər → mahnılar **bir-bir** yüklənib göndərilir
  (standart limit: 30 mahnı, `MAX_PLAYLIST_ITEMS` ilə dəyişilir)

---

## 📊 Web Panel (izləmə)

Botlara gələn hər mesaj, komanda və link avtomatik `bots.db`-yə yazılır.
Paneldən hamısını canlı görə bilərsən.

```bash
export PANEL_PASSWORD="öz_şifrən"      # giriş şifrəsi (mütləq dəyiş!)
python -m web.app                      # və ya run_all.py avtomatik işə salır
```

Brauzerdə aç: **http://localhost:8080** (serverdə: `http://SERVER_IP:8080`)

Panel nə göstərir:
- 📈 Statistika: ümumi mesaj, bu gün, istifadəçi sayı, bot üzrə bölgü
- 📊 **Qrafik**: son 14 günün gündəlik mesaj sayı diaqramı
- 🕒 Canlı cədvəl (hər 4 saniyədə yenilənir): vaxt, bot, istifadəçi, növ, məzmun
- 🔎 Filtr: bota görə, növə görə (komanda/link/mesaj), mətn/istifadəçi axtarışı
- 🔗 Linklər klikləncəkdir
- 🚫 **Bloklama**: hər sətirdəki düymə ilə istifadəçini blokla/aç.
  Bloklanan şəxsin mesajları yenə qeyd olunur, amma **bot ona cavab vermir**
  (spam edəni dayandırmaq üçün). Blok bütün 3 bota təsir edir.

| Dəyişən | Nə üçün |
|---------|---------|
| `PANEL_PASSWORD` | Panelə giriş şifrəsi (standart `admin123` — mütləq dəyiş) |
| `PANEL_PORT` | Panel portu (standart 8080) |
| `RUN_PANEL=0` | `run_all.py`-da paneli işə salma |

## 🔒 Əlavə tənzimləmələr (istəyə bağlı)

| Dəyişən | Nə üçün |
|---------|---------|
| `COOKIES_FILE` | Instagram/qapalı videolar üçün brauzer cookies.txt yolu (video_bot) |
| `INSTA_USER` + `INSTA_SESSIONFILE` | Instagram-a login (şəxsi profillərin avatarı üçün) |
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
