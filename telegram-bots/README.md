# 🤖 Telegram Botlar Platforması

Bir layihədə **5 ayrı Telegram botu**:

| Bot | Qovluq | İş |
|-----|--------|-----|
| 🎬 **Video bot** | `video_bot/` | YouTube, **TikTok (logosuz)**, Instagram, Twitter/X və 1000+ saytdan video yükləyir |
| 🖼️ **Avatar bot** | `avatar_bot/` | TikTok/Instagram **profil şəkli Full HD** + Instagram **story-lərinə anonim baxış** |
| 🎵 **Music bot** | `music_bot/` | YouTube-dan **MP3** yükləyir — həm tək link, həm də **bütün pleylist** |
| 🛡 **Safety bot** (Evə çatdım) | `safety_bot/` | Yola çıxanı izləyir — vaxtında çatmasa, cavab verməsə və ya SOS bassa **yaxınlarına son lokasiyası ilə xəbər verir** |
| 🎓 **Quiz bot** (Magistr Test) | `quiz_bot/` | **PDF test banklarından** sualları çıxarıb magistratura testi verir — Məntiq, İnformatika, İngilis dili; imtahan və məşq rejimi |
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
| Quiz bot | `assets/avatars/quiz_bot.png` |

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
export QUIZ_BOT_TOKEN="quiz_botun_tokeni"

python run_all.py          # bütün botlar + panel birlikdə
```
Windows PowerShell: `$env:VIDEO_BOT_TOKEN="..."`

**Ayrıca işə salmaq:**
```bash
python -m video_bot.bot
python -m avatar_bot.bot
python -m music_bot.bot
python -m safety_bot.bot
python -m quiz_bot.bot
```

> ⚠️ Bir metodu seç: ya paneldən başlat, ya da `run_all.py` ilə — ikisini
> eyni anda işlətmə (eyni bot iki dəfə açılmasın).

---

## 📖 İstifadə

> 🌐 **Dil:** botların Telegramda göstərdiyi hər şey (mesajlar, düymələr, komanda menyusu, inline, referal,
> səhvlər PDF-i) **ingiliscədir**. Web panel Azərbaycan dilində qalır. Köhnə Azərbaycan dilli düymələr və
> komandalar da işləyir. Test botunda fənn adları ingiliscə görünür (Logic / Computer Science / English);
> sualların özü PDF-dən olduğu kimi gəlir. Bot təsvirini (Description / About) @BotFather-da özün dəyiş.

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
go - 🚶 I'm heading out
arrived - ✅ I've arrived
sos - 🆘 Emergency help
contacts - 👥 Contacts
settings - ⚙️ Settings
help - ℹ️ How it works
```
Köhnə komandalar (`/yol`, `/catdim`, `/kontaktlar`, `/ayarlar`, `/komek`) və köhnə Azərbaycan dilli düymələr də işləyir.

---

### 🎓 Quiz bot — Magistr Test
Magistraturaya hazırlıq: sən PDF test bankını yükləyirsən, bot sualları çıxarır və istifadəçiyə
hazır test verir.

**İstifadəçi üçün:**
- **📝 Tam magistr testi** — əsl imtahan kimi: Məntiq 50 + İnformatika 25 + İngilis dili 25 sual, 180 dəqiqə
  (DİM-in 2021 formatı; say və vaxt paneldə dəyişilir). Cavablar sonda, sualı keçib geri qayıtmaq,
  cavabı dəyişmək olar; vaxt bitəndə test özü bitir.
- **📚 Fənn üzrə test** — fənnin mövzuları varsa, əvvəlcə mövzu seçilir (və ya «Bütün mövzular»);
  10/20/30/50 sual; **🎯 məşq** (hər cavabdan sonra düz/səhv və düzgün cavab)
  və ya **⏱ imtahan** rejimi.
- **🔁 Səhvlərim** — səhv cavab verdiyin suallar yenidən; düz cavab verəndə siyahıdan çıxır.
- **📊 Nəticələrim** — test sayı, orta və ən yaxşı nəticə, fənlər üzrə faiz.
- Nəticədə fənlər üzrə bal, **🔍 Səhvlərə bax** — **PDF** gəlir: hər səhv/boş sual kitabdakı kimi
  (şəkil və ya mətn + variantlar), **qırmızı** — sənin cavabın, **yaşıl** — düzgün cavab. PDF-in altındakı
  **👁 Telegram-da bir-bir bax** düyməsi səhvləri eyni mesajda ◀️ ▶️ ilə tək-tək göstərir.
- Variantların yeri hər dəfə qarışdırılır («A və B», «hamısı» kimi variantlar varsa — qarışdırılmır).
- Bot istifadəçiyə əvvəlcə görmədiyi sualları verir.

**Sual bankı (admin):**
1. Panel → **Testlər** → PDF-i seç, fənni (istəsən mövzunu) seç → **Yüklə və sualları çıxar**.
   - **Səhifələr**: kitabda testlər yalnız bir hissədədirsə (məs: 200 səhifədən 120–150), aralığı yaz —
     qalan səhifələr (izahlar və s.) oxunmur. Bota göndərəndə PDF-in altına `120-150` yaz.
   - Eyni PDF (eyni səhifə aralığı) yenidən yüklənsə, köhnəsi əvəz olunur — **işarələdiyin cavablar və
     mövzular saxlanılır** (sual nömrəsinə görə köçürülür).
   Və ya: paneldə **Adminlər** sahəsinə öz Telegram ID-ni yaz (bota `/id` yazanda görünür) və PDF-i
   birbaşa bota göndər.
2. Düzgün cavab PDF-də necə yazılıb (skan PDF-lərdə cavab yoxdur — 3-cü addıma bax):
   - **🔎 Avtomatik tap** — PDF-in sonunda «Cavablar» açarı (`1-A 2-C…` və ya cədvəl), sualın altında
     `Cavab: C` / `Düzgün cavab: C`, variantın yanında `*`, `+`, `✓`
   - **🅰️ Həmişə A** — test bankında düzgün cavab həmişə birinci variantdırsa (DİM banklarında çox olur)
3. Cavabı tapılmayan suallar **testə düşmür** — **⚡ Cavabları işarələ** düyməsi ilə hamısını ardıcıl
   işarələ (və ya «Yalnız problemlilər» filtri ilə tapıb redaktə et).

Tanınan format: suallar `12.` / `12)` ilə, variantlar `A)` / `A.` / `a)` ilə başlayır (ayrı sətirlərdə və ya
bir sətirdə). Variantsız, amma `Cavab: 42` olan sual — açıq tipli sual (istifadəçi cavabı yazır).
İngilis dilində «Read the text and answer questions 5-8» mətni həmin suallara əlavə olunur.
Eyni sual başqa PDF-də ikinci dəfə gəlsə təkrar sayılıb buraxılır.

**🗂 Mövzular (kateqoriyalar):** Panel → Testlər → **Mövzular** — hər fənnə mövzu əlavə et
(məs: Məntiq → «Ədədi ardıcıllıqlar», «Cədvəllər»). Suallara mövzu vermək:
- PDF yükləyəndə mövzunu seç (səhifə aralığı ilə birlikdə rahatdır: 120–135 → bir mövzu, 136–150 → digəri);
- «Yüklənmiş PDF-lər»də bütöv PDF-ə və ya sual nömrələrinə görə (məs: 1–25 → «Cədvəllər»);
- sualı redaktə edəndə tək-tək.
İstifadəçi botda fənni seçəndə mövzunu da seçə bilir.

#### 📷 Skan edilmiş (şəkil) PDF-lər — məs: kitabdan çıxarılmış səhifələr
Belə PDF-lərdə mətn yoxdur, məntiq suallarında isə simvollar, kəsrlər, cədvəllər var. Bot onları
**OCR (Tesseract)** ilə oxuyur və hər sualı səhifədən **şəkil kimi kəsir** — istifadəçi sualı
kitabdakı kimi görür, A–E düyməsi ilə cavab verir. İki sütunlu səhifələr, sütundan-sütuna
(səhifədən-səhifəyə) keçən suallar, cədvəl/diaqramlı suallar düzgün kəsilir; başlıq və altbilgi
(loqo, telefon, səhifə nömrəsi) şəklə düşmür. 20 səhifəlik PDF ~1–2 dəqiqəyə oxunur.

Belə kitablarda düzgün cavab olmur — **⚡ Cavabları işarələ** pəncərəsində tez işarələ:
sual şəkli böyük görünür, **A–E** (və ya klaviaturada A–E / 1–5) bas → avtomatik növbəti sual.
Variantsız suallar (məs: «düzgün nömrələri seçin», «Match the words») açıq tiplidir — cavabı
`1,3,5` və ya `1-c, 2-a, 3-b` kimi yaz; istifadəçi `135` və ya `1c 2a 3b` yazsa da düz sayılır
(sıra və ayırıcılar fərq etmir). Sual yox, səhv kəsilmiş hissədirsə — «Sual deyil — sil».

**OCR quraşdırması (bir dəfə):**
- Windows: `winget install UB-Mannheim.TesseractOCR` (və ya [UB Mannheim quraşdırıcısı](https://github.com/UB-Mannheim/tesseract/wiki))
- Azərbaycan dili (istəyə bağlı, paneldə mətn axtarışı üçün): [aze.traineddata](https://github.com/tesseract-ocr/tessdata_fast/raw/main/aze.traineddata)
  faylını `C:\Program Files\Tesseract-OCR\tessdata` qovluğuna at
- Ubuntu: `sudo apt install tesseract-ocr tesseract-ocr-aze`
- Panel → **Testlər** → OCR sətri yaşıldırsa, hazırdır. Tesseract tapılmırsa, yolunu orada yaz.

Sual şəkilləri `quiz_images/` qovluğunda saxlanılır (bir sual ~20 KB). Telegram-a hər şəkil bir dəfə
yüklənir, sonra təkrar göndərilmir.

**Ortaq şərt:** kitabda bir şərt bir neçə suala aiddirsə (məs: çərçivədə «Fərqli olan sözü tapın.» və
altında 15 sual), şərt kitabdakı kimi kəsilib həmin sualların **hər birinin şəklinin üstünə** qoyulur.
Şərt növbəti şərtə qədər, öz şərti olan sual gələnə qədər və ya «94 – 96-cı suallar» kimi aralıq yazılıbsa,
yalnız o suallara aid edilir (məs: ortaq cədvəl/məlumat).

**✂️ Səhv kəsilmiş sual — əl ilə düzəlt:** sual şəkli yarımçıqdırsa (məs: variantlar düşməyib) və ya
iki sual birləşibsə, sualın yanındakı ✂️ düyməsini (və ya «⚡ Cavabları işarələ»də **✂️ Şəkli düzəlt**) bas.
PDF-in səhifəsi açılır, sualın çərçivəsi görünür:
- çərçivəni sürüşdür, künc/kənarlarından dartıb böyüt-kiçilt;
- boş yerdə çəkərək **yeni hissə** əlavə et — variantlar növbəti sütunda və ya səhifədədirsə (◀ ▶ ilə səhifəni dəyiş);
- **Şərt:** aşağıdakı **➕ Şərt əlavə et** — əvvəlcədən saxlanmış şərtlərdən birini seç, sualın şəklinin
  ən üstünə qoyulur (dəyişmək / götürmək də olur). Yeni şərt: səhifədə şərtin üstünə çərçivə çək, seç və
  **📌 Seçilmiş hissə — şərt** bas — şərtlər siyahısına düşür. PDF yükləyəndə tapılan ortaq şərtlər bu
  siyahıya avtomatik düşür;
- **Yadda saxla** — şəkil yenilənir, bot da yeni şəkli göstərir. Əl ilə düzəldilmiş şəkillər (və şərtləri)
  PDF yenidən yüklənəndə də saxlanılır.
Bunun üçün PDF-in surəti saxlanılır (`quiz_images/pdf/`). Bu yenilikdən əvvəl yüklənmiş PDF-lər üçün
PDF-i yenidən yüklə (işarələdiyin cavablar saxlanılır).

BotFather üçün komandalar (bot onları özü də qurur):
```
test - 📝 Full master's exam
subject - 📚 Test by subject
mistakes - 🔁 My mistakes
results - 📊 My results
stop - ⏹ Finish the active test
referral - 🎁 Invite friends, raise your limit
help - ℹ️ Help
```
Köhnə komandalar (`/fenn`, `/sehvler`, `/netice`, `/komek`) də işləyir.

### 💬 Inline rejim (Video, Music, Avatar)

İstənilən söhbətdə (dostla, qrupda) botun adını yazıb linki ver — fayl birbaşa həmin söhbətə gedir:

```
@video_botun_adi https://www.tiktok.com/@user/video/123
@music_botun_adi https://youtu.be/...        (pleylistdən yalnız ilk mahnı)
@avatar_botun_adi ig istifadeci_adi          (və ya: tt ad, profil linki)
```

Nəticəni seçəndə mesaj «⏳ Yüklənir...» kimi göndərilir, bot faylı hazırlayıb onu videoya / mp3-ə / şəklə çevirir.
Bir dəfə yüklənən link yadda qalır (Telegram file_id) — ikinci dəfə həm inline, həm adi söhbətdə **dərhal** gəlir.

Yandırmaq üçün **@BotFather**-da hər 3 bot üçün:
1. `/setinline` → botu seç → yer tutucu mətn yaz (məs: `link yapışdır...`)
2. `/setinlinefeedback` → botu seç → **Enabled** (bu olmasa bot fayl hazırlaya bilmir)

İstifadəçi botu bir dəfə başlatmalıdır (/start) — Telegram fayl yükləmək üçün botun şəxsi söhbətindən istifadə edir.

### 🎁 Referal və gündəlik limitlər (Video, Music, Avatar, Test)

Panel → **Referal** səhifəsi:
- Hər bot üçün: **Limit aktiv**, gündəlik pulsuz say (məs: 10 video / 3 test), hər dəvətə bonus (+5), maksimum bonus (+50).
- Botda `/referral` (və ya `/referal`) — istifadəçinin dəvət linki (`t.me/bot?start=ref_<id>`), dəvət sayı, limiti, bu gün qalan.
- Linklə gələn hər **yeni** istifadəçi dəvət edənin limitini artırır (əvvəl botu işlətmiş adam, özünü dəvət və s. sayılmır); dəvət edənə xəbər gedir.
- Limit bitəndə bot dəvət linki ilə mesaj göndərir. Gün Bakı vaxtı ilə 00:00-da yenilənir. Alınmayan yükləmə limitdən çıxılmır.
- İstənilən istifadəçiyə: **⭐ VIP** (limitsiz), **fərdi maksimum bonus**, **əl ilə bonus**, **«Maksimum bonus ver»** düyməsi,
  bugünkü istifadəni sıfırlama, qeyd. «Bütün botlarda eyni tətbiq et» ilə bir kliklə hər 4 botda.
- Test botunun adminləri limitsizdir. Limit söndürüləndə hamı limitsizdir, amma dəvətlər yenə sayılır.

Standart olaraq limitlər **söndürülüb** — paneldən yandır.

## 📱 Android tətbiqi «Yüklə» — botsuz və serversiz

Video, Musiqi və Avatar botlarının işini görən **Android tətbiqi**. Hər şey telefonun özündə işləyir —
kompüter, server, panel lazım deyil (tətbiqin içində yt-dlp, Python və ffmpeg var).
- 🎬 **Video**: YouTube, TikTok (logosuz), Instagram, Facebook, X və 1000+ sayt, 1080p-yə qədər
- 🎵 **Musiqi**: YouTube → MP3, pleylist (30 mahnıya qədər)
- 🖼️ **Avatar**: TikTok / Instagram profil şəkli; menyudan (⋮) **Instagram ilə daxil ol** — Full HD (1080×1080)
  və **story-lər** (anonim baxış). Hesab yalnız həmin telefonda saxlanılır.
- YouTube / TikTok / Instagram tətbiqində **Paylaş → Yüklə** — link özü gəlir və yükləmə başlayır
- Fayllar qalereyaya düşür: video → `Movies/Yüklə`, şəkil → `Pictures/Yüklə`, mahnı → `Music/Yüklə`
- Yükləmə fonda da davam edir (bildirişdə irəliləyiş); yükləyici (yt-dlp) 2 gündən bir özü yenilənir,
  menyudan əl ilə də yeniləmək olar

**Quraşdırma:** `apk/Yukle.apk` faylını telefona ötür (məs: özünə Telegram-da göndər və ya panel →
Tənzimləmələr → «Android tətbiqi»ndəki ünvanı telefonda aç) → aç → «naməlum mənbələrdən quraşdırma»ya icazə ver.
Tələb: Android 7.0+, 64-bit (arm64) telefon (2017-dən sonrakı demək olar ki, bütün telefonlar). APK ~56 MB.

Brauzer versiyası da var (yükləmə paneli işlədən kompüterdə gedir): `http://<kompüterin-ip>:8080/app` —
panel → Tənzimləmələrdən açıb-bağlamaq olur. Limitlər: `APP_JOBS_PER_HOUR` (40), `APP_MAX_PARALLEL` (3),
`APP_MAX_FILE_MB` (500); fayllar 30 dəqiqə saxlanılır.

**APK-nı yenidən yığmaq** (`android/` qovluğu): Android Studio ilə aç və ya `./gradlew assembleRelease`
→ `app/build/outputs/apk/release/app-release.apk`. İmza açarı `android/signing/yukle.keystore` — yeni versiya
köhnəsinin üstünə quraşdırılır (açarı itirmə; repozitoriya açıqdırsa, öz açarını yarat).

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
- 👥 **İstifadəçilər** səhifəsi: hər botun istifadəçi siyahısı
  - ilk dəfə nə vaxt başladıb, neçə dəfə yenidən `/start` yazıb, son nə vaxt istifadə edib, neçə mesaj
    yazıb / düymə basıb, dili, Telegram Premium
  - **botu bloklayanlar** (Telegram bunu bota özü xəbər verir) və nə vaxt bloklayıb; bloku açıb qayıdanlar;
    hesabı silinənlər; 30+ gündür yazmayanlar
  - axtarış, botlar və status üzrə filtr, sıralama, **Excel (CSV)** yükləmə
  - istifadəçiyə klik → bütün botlardakı qeydləri və tarixçəsi (başlatdı → blokladı → qayıtdı ...)
  - köhnə istifadəçilər mesaj tarixçəsindən avtomatik doldurulur; bloklama tarixçəsi bu yenilikdən sonra yazılır
- 🏆 **Test nəticələri** səhifəsi (quiz bot):
  - bütün bitmiş testlər: kim, hansı test (fənn / mövzu / tam test), imtahan və ya məşq, nəticə %, düz/səhv/boş, vaxt
  - **Bax** — testin hər sualı: istifadəçinin cavabı (qırmızı) və düzgün cavab (yaşıl); **Səhvlər PDF** yükləmə
  - **İstifadəçilər** — test sayı, orta və ən yaxşı nəticə, tam testdə ən yaxşı nəticə, cavab dəqiqliyi
  - **Çətin suallar** — ən az düz cavab verilən suallar (faiz çox aşağıdırsa, bəlkə cavab səhv işarələnib)
  - fənlər üzrə düzgün cavab faizi
- 📣 **Toplu mesaj** səhifəsi: seçdiyin botların bütün istifadəçilərinə mesaj göndər
  - botları seç (hər birinin istifadəçi sayı görünür), «son 7/30/90 gündə aktiv olanlar» filtri
  - eyni adam bir neçə botdan istifadə edirsə, mesajı **hər botdan** alır (5 botun hamısındadırsa — 5 mesaj).
    **Hər adama yalnız bir dəfə** yandırılsa — yalnız ən son yazdığı botdan bir dəfə alır
  - mətn (`{ad}` — istifadəçinin adı ilə əvəz olunur), şəkil / video / fayl (50 MB-a qədər), link düyməsi,
    istəyə görə HTML formatlama (`<b>`, `<i>`, `<a href>`); sağda Telegram-dakı kimi önizləmə
  - göndəriş fonda gedir (Telegram limitinə uyğun ~25 mesaj/san), irəliləyiş, **Dayandır** düyməsi
  - nəticə: neçəsinə çatdı, neçəsi botu bloklayıb, neçəsi alınmadı. Botu bloklayanlara növbəti dəfə yazılmır
    (yenidən bota yazana qədər); paneldə bloklananlar həmişə çıxılır
  - göndərilən mesajlar Söhbətlərdə «Admin» nişanı ilə görünür
- 🎓 **Testlər** səhifəsi: PDF test banklarını yüklə, fənlər üzrə sual sayı, problemli sualları düzəlt,
  tam testin quruluşu (hər fəndən neçə sual, vaxt), quiz botun adminləri, işlənmiş test statistikası.
- ⚠️ **Xətalar** səhifəsi: botlarda baş verən hər xəta (kim, hansı mesajda, texniki
  detal) və **necə düzəltmək olar** təklifi. Yeni xəta olanda menyuda qırmızı nişan çıxır.
  Bot çökəndə (məs: səhv token) səbəbi də burada görünür.
- 🌗 Açıq / qaranlıq tema, telefonda da rahat işləyir

| Dəyişən | Nə üçün |
|---------|---------|
| `PANEL_PORT` | Panel portu (standart 8080) |
| `PANEL_PASSWORD` | İstəyə bağlı: şifrəni env ilə vermək (onda ilk açılış səhifəsi çıxmır) |
| `PANEL_MAX_UPLOAD_MB` | Paneldə yüklənən faylın maksimum ölçüsü (standart 1024 MB — böyük PDF test bankları üçün). İstifadəçiyə Söhbətlərdən göndərilən fayl üçün isə Telegram-ın 50 MB limiti qalır |
| `RUN_PANEL=0` | `run_all.py`-da paneli işə salma |

## 🔒 Əlavə tənzimləmələr (istəyə bağlı)

| Dəyişən | Nə üçün |
|---------|---------|
| `COOKIES_FILE` | Instagram/qapalı videolar üçün brauzer cookies.txt yolu (video_bot) |
| `INSTA_SESSIONID` | Instagram sessionid (paneldəki sahənin əvəzinə env ilə vermək üçün) |
| `INSTA_USER` + `INSTA_SESSIONFILE` | Alternativ: instaloader sessiya faylı ilə login |
| `MAX_PLAYLIST_ITEMS` | Pleylistdən maksimum mahnı sayı (music_bot) |

---

## 🐧 Ubuntu serverdə quraşdırma (24 saat, web panel ilə)

```bash
sudo apt install -y git
git clone -b claude/gallant-hawking-5ffcez https://github.com/SuleymanZeynal/whatsapp-api.git
cd whatsapp-api/telegram-bots
bash deploy/install-ubuntu.sh
```
Skript hər şeyi qurur: Python mühiti (venv) və kitabxanalar, FFmpeg, Tesseract OCR (aze + eng), Deno
(YouTube üçün) və `telegram-bots` **systemd xidməti** — panel 24 saat işləyir, server yenidən başlayanda
özü açılır. Sonra brauzerdə `http://SERVER_IP:8080` → şifrə təyin et → **Tənzimləmələr** → token-lər →
botları **Başlat**. Paneldən başladılan botları panel yadda saxlayır və server yenidən başlayanda özü açır.

- Loglar: `journalctl -u telegram-bots -f`
- Yenidən başlat: `sudo systemctl restart telegram-bots` · dayandır: `sudo systemctl stop telegram-bots`
- Yeniləmə: `cd whatsapp-api && git pull && sudo systemctl restart telegram-bots`
  (yeni kitabxana əlavə olunubsa: `telegram-bots/venv/bin/pip install -r telegram-bots/requirements.txt`)
- **HTTP Basic** (panelə girəndə əvvəlcə brauzerin ad/şifrə pəncərəsi, sonra panelin öz şifrəsi):
  quraşdırma skripti soruşur; `/etc/telegram-bots.env` faylında saxlanılır (yalnız root oxuyur).
  Dəyişmək: `sudo nano /etc/telegram-bots.env && sudo systemctl restart telegram-bots`.
  Bir IP-dən 10 səhv cəhd → 10 dəqiqə blok. İstifadəçi tətbiqinin brauzer versiyası (`/app`) açıq qalır.
- **«Sign in to confirm you’re not a bot»** (YouTube bulud serverlərini tez-tez belə yoxlayır):
  panel → **Tənzimləmələr → YouTube cookies** — oradakı 3 addımla YouTube hesabının `cookies.txt` faylını yüklə
  (gizli pəncərədə **ikinci** Google hesabı ilə daxil ol, «Get cookies.txt LOCALLY» ilə ixrac et, pəncərəni bağla).
  Video, Music bot və `/app` onu avtomatik istifadə edir; fayl `secrets/` qovluğunda (git-ə düşmür, icazə 600).
  Xəta yenə çıxsa — cookies-in vaxtı bitib, yenisini yüklə.
  Panel cookies-i **hər 6 saatdan bir avtomatik təzələyir** (bot boş qalanda da): YouTube-u cookies ilə açır,
  YouTube-un göndərdiyi yeni cookie-lər fayla yazılır. Sessiya bağlansa, Panel → Xətalar-da xəbərdarlıq çıxır;
  **İndi yoxla** düyməsi ilə dərhal yoxlamaq olar. Müddəti dəyişmək: `YOUTUBE_COOKIES_REFRESH_HOURS=4`.
- Port: `PANEL_PORT=9000 bash deploy/install-ubuntu.sh`
- Bulud serverində (Oracle, Contabo...) provayderin panelində də 8080 portunu açmaq lazım ola bilər
- ⚠️ Panel adi `http://` ilə işləyir — şifrə şəbəkədə açıq gedir. İnternetə açıq serverdə güclü şifrə
  qoy; daha təhlükəsizi domen + HTTPS (məs: nginx + Let's Encrypt) və ya SSH tuneli:
  `ssh -L 8080:localhost:8080 user@SERVER_IP` → kompüterdə `http://localhost:8080`

## ☁️ 24 saat pulsuz işlətmək

- **Oracle Cloud Free Tier** — həmişəlik pulsuz VPS. `run_all.py`-ı `systemd` və ya `screen` ilə işlət.
- **Railway / Render** — GitHub-dan deploy. Token-ləri environment variable kimi ver.
- FFmpeg serverdə də quraşdırılmalıdır (music_bot üçün).

## ⚠️ Qeydlər

- Telegram limiti: fayllar **50 MB-dan kiçik** olmalıdır.
- TikTok/Instagram səhifə strukturunu dəyişdirə bilər; o halda `yt-dlp` və `instaloader`-i yenilə: `pip install -U yt-dlp instaloader`.
- Yalnız icazəli / açıq məzmunu yüklə — müəllif hüquqlarına hörmət et.
