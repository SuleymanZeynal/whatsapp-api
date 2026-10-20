# 🤖 Telegram Botlar Platforması

Bir layihədə **3 ayrı Telegram botu**:

| Bot | Qovluq | İş |
|-----|--------|-----|
| 🎬 **Video bot** | `video_bot/` | YouTube, **TikTok (logosuz)**, Instagram, Twitter/X və 1000+ saytdan video yükləyir |
| 🖼️ **Avatar bot** | `avatar_bot/` | TikTok və Instagram **profil şəkillərini HD** formatda yükləyir |
| 🎵 **Music bot** | `music_bot/` | YouTube-dan **MP3** yükləyir — həm tək link, həm də **bütün pleylist** |

Ortaq kod `shared/` qovluğundadır.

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
(hər biri üçün ayrı token alacaqsan) və token-ləri ver:

```bash
export VIDEO_BOT_TOKEN="video_botun_tokeni"
export AVATAR_BOT_TOKEN="avatar_botun_tokeni"
export MUSIC_BOT_TOKEN="music_botun_tokeni"
```

> Windows (PowerShell): `$env:VIDEO_BOT_TOKEN="..."`

## 4️⃣ İşə sal

**Hamısını birlikdə:**
```bash
python run_all.py
```

**Və ya ayrıca (hər biri öz terminalında):**
```bash
python -m video_bot.bot
python -m avatar_bot.bot
python -m music_bot.bot
```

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
