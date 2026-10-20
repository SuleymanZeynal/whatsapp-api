# 🎬 Telegram Video Yükləyici Bot

YouTube, TikTok, Instagram, Twitter/X və 1000+ saytdan video yükləyən sadə Telegram botu.

- ✨ **TikTok** videoları **logosuz (watermark-siz)** yüklənir
- 📸 **Instagram** reels, post və videoları dəstəklənir

## Nə lazımdır?

- Python 3.9 və ya daha yeni
- Telegram bot token-i (BotFather-dan alınır)

## 1️⃣ Bot token-i al

1. Telegram-da [@BotFather](https://t.me/BotFather) botunu aç
2. `/newbot` yaz
3. Bota ad və istifadəçi adı (username) ver
4. BotFather sənə bir **token** verəcək (nümunə: `123456789:ABCdef...`)
5. Həmin token-i saxla

## 2️⃣ Qur və işə sal

```bash
# Kitabxanaları yüklə
pip install -r requirements.txt

# Token-i ver (Linux / Mac)
export BOT_TOKEN="buraya_tokeni_yaz"

# Windows (CMD):
#   set BOT_TOKEN=buraya_tokeni_yaz
# Windows (PowerShell):
#   $env:BOT_TOKEN="buraya_tokeni_yaz"

# Botu işə sal
python bot.py
```

İndi Telegram-da öz botuna link göndər — video geri gələcək! 🎉

## 3️⃣ 24 saat pulsuz işlətmək

Botu daim işlək saxlamaq üçün pulsuz server variantları:

- **Oracle Cloud Free Tier** (ən güclü, həmişəlik pulsuz) — serverdə `screen` və ya `systemd` ilə işlət
- **Railway / Render** — GitHub-dan birbaşa deploy
- **Fly.io** — Docker ilə

Pulsuz serverdə işə salarkən token-i serverin environment variable-ı kimi ver (kodun içinə yazma).

## 🔒 Instagram-ın şəxsi (qapalı) məzmunu

Açıq (public) Instagram reels/post-lar token olmadan işləyir. Qapalı hesablar və ya
bəzi məhdud videolar üçün brauzerdən `cookies.txt` ixrac edib bota ver:

```bash
export COOKIES_FILE="/yol/cookies.txt"
```

(Cookies-i brauzer üçün "Get cookies.txt" tipli genişləndirmə ilə ixrac edə bilərsən.)

## ⚠️ Qeydlər

- Telegram limitinə görə video **50 MB-dan kiçik** olmalıdır. Daha böyük videolar üçün keyfiyyəti azaltmaq və ya fayl paylaşma linki qaytarmaq lazımdır.
- TikTok logosuz yükləmə `yt-dlp`-nin seçdiyi watermark-siz formata əsaslanır; nadir hallarda yalnız logolu format mövcud olarsa, o yüklənə bilər.
- Yalnız icazəli / öz məzmununu yüklə — müəllif hüquqlarına hörmət et.
