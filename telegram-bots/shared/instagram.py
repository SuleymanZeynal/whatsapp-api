"""
Instagram sessiyası — Full HD profil şəkli və story üçün lazımdır.

Instagram HD (1080×1080) profil şəklini və story-ləri yalnız daxil olmuş hesaba göstərir.
Hesab web paneldə qoşulur (Tənzimləmələr → Instagram hesabı):
    • istifadəçi adı + şifrə ilə (lazım olsa 2 addımlı təsdiq kodu) — şifrə saxlanmır,
      yalnız giriş sessiyası (cookie-lər) bazada saxlanılır;
    • və ya brauzerdən kopyalanan `sessionid` ilə.
INSTA_SESSIONID env ilə də vermək olar.
"""

import json
import os
import secrets
import threading
import time
from urllib.parse import quote, unquote

import instaloader

from shared import browser_http
from shared.db import get_config, set_config
from shared.utils import clean_error

_lock = threading.RLock()
_cache = {"key": None, "loader": None}

# 2 addımlı təsdiq gözləyən girişlər: token -> (loader, yaradılma vaxtı)
_pending: dict = {}
_PENDING_TTL = 300


def session_id():
    """Panelə yazılmış və ya env ilə verilmiş sessionid (yoxdursa None)."""
    return (os.environ.get("INSTA_SESSIONID") or get_config("instagram_sessionid") or "").strip() or None


def saved_session():
    """Şifrə ilə girişdən sonra saxlanılmış cookie-lər (yoxdursa None)."""
    raw = get_config("instagram_session")
    try:
        data = json.loads(raw) if raw else None
    except ValueError:
        return None
    return data if isinstance(data, dict) and data.get("sessionid") else None


class _FailFastRateController(instaloader.RateController):
    """
    instaloader 429 (Too Many Requests) alanda dəqiqələrlə gözləyir (məs: 666 san.) —
    bu müddətdə bot istifadəyə cavab vermir. Biz gözləmək əvəzinə dərhal dayanırıq.
    """

    def sleep(self, secs: float):
        if secs > 3:
            raise instaloader.TooManyRequestsException(
                f"429 Too Many Requests (instaloader {round(secs)} san. gözləyəcəkdi — dayandırıldı)"
            )
        time.sleep(secs)


# Instagram sorğuları real Chrome kimi getsin (curl_cffi varsa) — 429 ehtimalı azalır
BROWSER_TLS = browser_http.install_for_instaloader()


def _new_loader() -> instaloader.Instaloader:
    return instaloader.Instaloader(
        user_agent=browser_http.USER_AGENT if BROWSER_TLS else None,
        quiet=True,
        download_pictures=False,
        download_videos=False,
        save_metadata=False,
        compress_json=False,
        rate_controller=_FailFastRateController,
        fatal_status_codes=[429],  # 429-da təkrar cəhd etmə, dərhal xəta ver
        max_connection_attempts=1,
        request_timeout=30,
    )


def _set_user_id(loader: instaloader.Instaloader, user_id) -> None:
    """
    Köhnə instaloader (<4.16) user_id-ni ayrıca saxlayır — onu təyin edirik. 4.16+ isə onu
    ds_user_id cookie-sindən özü götürür və fərqli dəyər yazmağa icazə vermir (AttributeError).
    """
    try:
        loader.context.user_id = int(user_id)
    except AttributeError:
        pass


def _login_with_sessionid(loader: instaloader.Instaloader, sessionid: str):
    """sessionid cookie-si ilə daxil olur. Uğurlu olsa Instagram istifadəçi adını qaytarır."""
    raw = unquote(sessionid.strip().strip('"'))
    user_id = raw.split(":", 1)[0]
    loader.load_session("", {
        "sessionid": quote(raw, safe=""),
        "ds_user_id": user_id if user_id.isdigit() else "",
        # CSRF token-i Instagram yalnız cookie ilə başlığın eyni olmasını yoxlayır
        "csrftoken": secrets.token_hex(16),
    })
    if user_id.isdigit():
        _set_user_id(loader, user_id)
    username = loader.test_login()
    if username:
        loader.context.username = username
    return username


def _login_with_saved(loader: instaloader.Instaloader, data: dict):
    """Saxlanılmış cookie-lərlə daxil olur. Uğurlu olsa istifadəçi adını qaytarır."""
    data = dict(data)
    data.setdefault("csrftoken", secrets.token_hex(16))
    loader.load_session(get_config("instagram_username") or "", data)
    if str(data.get("ds_user_id", "")).isdigit():
        _set_user_id(loader, data["ds_user_id"])
    username = loader.test_login()
    if username:
        loader.context.username = username
    return username


def check_session(sessionid: str):
    """sessionid-ni yoxlayır: etibarlıdırsa Instagram istifadəçi adını, deyilsə None qaytarır."""
    return check_session_detailed(sessionid)[0]


def check_session_detailed(sessionid: str):
    """
    sessionid-ni yoxlayır. -> (istifadəçi adı, None) və ya (None, panel üçün səbəb).
    instaloader test_login() şəbəkə xətalarını udur — səbəbi onun error_log-undan çıxarırıq.
    """
    raw = unquote(sessionid.strip().strip('"'))
    if ":" not in raw or not raw.split(":", 1)[0].isdigit():
        return None, ("Bu sessionid-ə oxşamır. Dəyər rəqəmlərlə başlamalıdır (məs: 1234567890%3AAbCd…) — "
                      "sətrin adını yox, Value sütununu tam kopyala.")
    loader = _new_loader()
    try:
        with _lock:
            username = _login_with_sessionid(loader, sessionid)
    except Exception as exc:  # noqa: BLE001
        return None, login_error_message(exc)
    if username:
        return username, None
    last_raw = (loader.context.error_log or [""])[-1]
    last = last_raw.lower()
    if "429" in last or "wait" in last or "too many" in last:
        return None, ("Instagram bu serverdən çox sorğu gəldiyi üçün müvəqqəti məhdudlaşdırıb. "
                      "10–30 dəqiqə gözlə, sonra yenidən cəhd et.")
    if "302" in last or "redirect" in last or "login" in last or "401" in last or "403" in last:
        return None, ("Instagram sessiyanı qəbul etmədi: ya brauzerdə çıxış (Log out) edilib, ya da Instagram "
                      "serverin IP-sindən gələn girişə güvənmir. Brauzerdə yenidən daxil ol, yeni sessionid "
                      "kopyala və çıxış etmədən yapışdır. Təkrarlansa — Instagram tətbiqində «Bu mən idim» təsdiqlə.")
    if last:
        return None, "Serverdən Instagram-a qoşulmaq alınmadı: " + last_raw[:200]
    return None, ("Sessiya etibarsızdır (vaxtı bitib və ya çıxış edilib). "
                  "Brauzerdə yenidən daxil ol və yeni sessionid kopyala.")


def get_loader() -> instaloader.Instaloader:
    """
    Daxil olmuş (mümkünsə) Instaloader qaytarır. Sessiya dəyişməyibsə əvvəlkini
    yenidən istifadə edir ki, Instagram-a hər dəfə yenidən daxil olunmasın.
    """
    env_sid = (os.environ.get("INSTA_SESSIONID") or "").strip() or None
    saved = None if env_sid else saved_session()
    sid = env_sid or (None if saved else session_id())
    env_user = os.environ.get("INSTA_USER")
    env_file = os.environ.get("INSTA_SESSIONFILE")
    if saved:
        key = "saved:" + saved["sessionid"]
    elif sid:
        key = "sid:" + sid
    else:
        key = f"file:{env_user}:{env_file}" if env_user and env_file else None

    with _lock:
        if _cache["loader"] is not None and _cache["key"] == key:
            return _cache["loader"]

        loader = _new_loader()
        if saved:
            if not _login_with_saved(loader, saved):
                raise LoginExpired()
        elif sid:
            if not _login_with_sessionid(loader, sid):
                raise LoginExpired()
        elif env_user and env_file and os.path.exists(env_file):
            loader.load_session_from_file(env_user, env_file)

        _cache.update(key=key, loader=loader)
        return loader


def forget_session() -> None:
    """Keşi sıfırlayır (məs: sessiya vaxtı bitəndə və ya dəyişəndə)."""
    with _lock:
        _cache.update(key=None, loader=None)


# ---------------------------------------------------------------------------
# Şifrə ilə giriş (web paneldən)
# ---------------------------------------------------------------------------
def _store(loader: instaloader.Instaloader) -> str:
    """Uğurlu girişdən sonra sessiyanı (şifrəni yox!) bazaya yazır."""
    set_config("instagram_session", json.dumps(loader.save_session()))
    set_config("instagram_username", loader.context.username or "")
    set_config("instagram_sessionid", "")  # köhnə üsulu əvəz edir
    forget_session()
    return loader.context.username


def _cleanup_pending() -> None:
    now = time.time()
    for token, (_loader, created) in list(_pending.items()):
        if now - created > _PENDING_TTL:
            _pending.pop(token, None)


def login_with_password(username: str, password: str):
    """
    İstifadəçi adı və şifrə ilə daxil olur.
    -> ("ok", instagram_adı)  və ya  ("2fa", token) — təsdiq kodu lazımdır.
    """
    loader = _new_loader()
    try:
        loader.login(username.strip().lstrip("@"), password)
    except instaloader.TwoFactorAuthRequiredException:
        with _lock:
            _cleanup_pending()
            token = secrets.token_urlsafe(16)
            _pending[token] = (loader, time.time())
        return "2fa", token
    return "ok", _store(loader)


def finish_two_factor(token: str, code: str) -> str:
    """2 addımlı təsdiqi kodla tamamlayır. -> instagram_adı"""
    with _lock:
        _cleanup_pending()
        item = _pending.pop(token, None)
    if not item:
        raise ValueError("Təsdiq vaxtı bitib — yenidən daxil ol.")
    loader = item[0]
    try:
        loader.two_factor_login(code.strip().replace(" ", ""))
    except instaloader.BadCredentialsException:
        with _lock:
            _pending[token] = item  # kodu yenidən yazmağa imkan ver
        raise
    return _store(loader)


def login_error_message(exc: Exception) -> str:
    """Instagram giriş xətalarını başa düşülən mətnə çevirir."""
    text = clean_error(exc)
    low = text.lower()
    if "checkpoint" in low or "challenge" in low:
        return ("Instagram təhlükəsizlik yoxlaması istədi. Telefonda Instagram tətbiqini aç, "
                "\"Bu mən idim\" təsdiqlə, sonra yenidən cəhd et.")
    if "2fa" in low:
        return "Təsdiq kodu yanlışdır və ya vaxtı keçib."
    if "does not exist" in low:
        return "Bu Instagram istifadəçi adı tapılmadı."
    if isinstance(exc, instaloader.BadCredentialsException) or "password" in low:
        return "İstifadəçi adı və ya şifrə yanlışdır."
    if "wait" in low or "too many" in low or "429" in low:
        return "Instagram çox cəhd olduğu üçün müvəqqəti blokladı. Bir neçə dəqiqə gözlə."
    if isinstance(exc, (instaloader.ConnectionException, OSError)):
        return "Instagram-a qoşulmaq alınmadı. İnternet bağlantısını yoxla."
    return text


class LoginRequired(Exception):
    """Bu əməliyyat üçün Instagram sessiyası lazımdır."""

    def __str__(self):
        return (
            "Instagram login required: web paneldə Tənzimləmələr → Instagram hesabı "
            "bölməsində hesabı qoş."
        )


class LoginExpired(LoginRequired):
    """Sessiya etibarsızdır və ya vaxtı bitib."""

    def __str__(self):
        return (
            "Instagram sessiyası etibarsızdır və ya vaxtı bitib (login required). "
            "Tənzimləmələr → Instagram hesabı bölməsində yenidən daxil ol."
        )


class InstagramBlocked(Exception):
    """Instagram sorğunu login-ə yönləndirdi (302) və ya çox sorğuya görə məhdudlaşdırdı (429)."""

    def __init__(self, logged_in: bool, kind: str = "redirect", minutes: int = 0):
        super().__init__()
        self.logged_in = logged_in
        self.kind = kind
        self.minutes = minutes

    def __str__(self):
        if self.kind == "limit":
            return (f"Instagram çox sorğu səbəbindən müvəqqəti məhdudlaşdırdı (429 Too Many Requests). "
                    f"Blok uzanmasın deyə bot {self.minutes} dəqiqə Instagram-a sorğu göndərməyəcək.")
        if self.logged_in:
            return ("Instagram sorğunu login-ə yönləndirdi (302). Bir neçə dəqiqə gözlə; təkrarlanırsa "
                    "Tənzimləmələr → Instagram hesabı bölməsində yenidən daxil ol.")
        return ("Instagram anonim sorğunu giriş səhifəsinə yönləndirdi (302 / login required). "
                "Tənzimləmələr → Instagram hesabı bölməsində hesabı qoş.")


def _is_rate_limited(exc: Exception) -> bool:
    text = str(exc).lower()
    # "429"-un özünə baxmırıq: istifadəçi adında / ID-də ola bilər (məs: user429)
    return (isinstance(exc, instaloader.TooManyRequestsException)
            or "too many requests" in text or 'responded with "429' in text)


def _is_redirect_or_limit(exc: Exception) -> bool:
    text = str(exc).lower()
    return _is_rate_limited(exc) or any(w in text for w in ("302", "redirect", "login", "401", "please wait"))


# 429-dan sonra bir müddət Instagram-a ümumiyyətlə sorğu göndərmirik — təkrar cəhdlər bloku uzadır
COOLDOWN_MINUTES = 15
_cooldown = {"until": 0.0}


def _start_cooldown() -> None:
    _cooldown["until"] = time.time() + COOLDOWN_MINUTES * 60


def _check_cooldown(logged_in: bool) -> None:
    left = _cooldown["until"] - time.time()
    if left > 0:
        raise InstagramBlocked(logged_in, "limit", max(1, round(left / 60)))


# Eyni hesabı təkrar-təkrar soruşmayaq: profil 15 dəq., profil şəkli 30 dəq. yadda qalır
_PROFILE_TTL = 15 * 60
_PICTURE_TTL = 30 * 60
_profile_cache: dict = {}  # username -> (node, vaxt)
_picture_cache: dict = {}  # (username, hd mümkündür) -> (nəticə, vaxt)


def _cached(cache: dict, key, ttl: int):
    item = cache.get(key)
    if item and time.time() - item[1] < ttl:
        return item[0]
    return None


def _profile_from_api(loader, username: str) -> instaloader.Profile:
    """
    Profili Instagram-ın JSON API-si ilə tapır (web_profile_info).
    Hesab qoşulubsa həmin sessiya ilə gedir — instaloader-in from_username-i isə profil
    səhifəsini həmişə anonim açır və Instagram onu tez-tez login-ə yönləndirir (302).
    """
    try:
        data = loader.context.get_json("api/v1/users/web_profile_info/", params={"username": username})
    except instaloader.QueryReturnedNotFoundException as exc:
        raise ValueError(f"Instagram account @{username} was not found.") from exc
    user = (data.get("data") or {}).get("user")
    if not user:
        raise ValueError(f"Instagram account @{username} was not found.")
    return instaloader.Profile(loader.context, user)


def _profile_from_mobile_api(loader, username: str) -> instaloader.Profile:
    """Daxil olmuş hesab üçün: i.instagram.com mobil API-si (www-dən ayrı limitləri var)."""
    data = loader.context.get_iphone_json("api/v1/users/web_profile_info/", {"username": username})
    user = (data.get("data") or {}).get("user")
    if not user:
        raise ValueError(f"Instagram account @{username} was not found.")
    return instaloader.Profile(loader.context, user)


def _profile(loader, username: str) -> instaloader.Profile:
    username = username.strip().lstrip("@").lower()
    logged_in = loader.context.is_logged_in

    node = _cached(_profile_cache, username, _PROFILE_TTL)
    if node:
        return instaloader.Profile(loader.context, dict(node))
    _check_cooldown(logged_in)

    lookups = [("veb API", _profile_from_api),
               ("anonim profil səhifəsi", lambda ld, u: instaloader.Profile.from_username(ld.context, u))]
    if logged_in and loader.context.iphone_support:
        lookups.insert(0, ("mobil API", _profile_from_mobile_api))

    errors, not_found, tried = [], [], []
    for name, lookup in lookups:
        try:
            profile = lookup(loader, username)
        except (ValueError, instaloader.ProfileNotExistsException) as exc:
            # 404 həmişə "hesab yoxdur" demək deyil: Instagram serverdən (xüsusən anonim) gələn sorğuya
            # mövcud hesab üçün də 404 qaytara bilir. Növbəti üsulu da yoxla, nəticəni sonda ver.
            not_found.append(name)
            tried.append(f"{name}: tapılmadı ({clean_error(exc.__cause__ or exc)[:120]})")
            continue
        except instaloader.LoginRequiredException as exc:
            forget_session()
            raise LoginExpired() from exc
        except Exception as exc:  # noqa: BLE001 — növbəti üsulu yoxla
            errors.append(exc)
            tried.append(f"{name}: {clean_error(exc)[:160]}")
            continue
        node = getattr(profile, "_node", None)
        if node:
            _profile_cache[username] = (dict(node), time.time())
        return profile

    # Panel (Xətalar) üçün: hansı üsul nə cavab verdi və hesab qoşulu idimi
    summary = RuntimeError(
        f"Instagram profil axtarışı @{username} — hesab {'QOŞULUDUR' if logged_in else 'QOŞULU DEYİL (anonim)'}. "
        + " · ".join(tried))
    # Qəti "tapılmadı": bütün üsullar belə dedi, və ya giriş edilmiş sessiya ilə mobil API dedi
    # (anonim səhifənin login-ə yönləndirilməsi serverdə adi haldır, nəticəyə təsir etməməlidir).
    if not_found and (not errors or "mobil API" in not_found):
        raise ValueError(f"Instagram account @{username} was not found. Check the username — the account may "
                         "have been renamed, deleted or deactivated.") from summary
    if not_found:  # biri "tapılmadı" dedi, digərləri bloklandı — dəqiq bilmirik
        raise ValueError(f"Instagram account @{username} was not found. Check the username — if the account "
                         "exists, Instagram is limiting requests right now, try again later.") from summary
    if any(_is_rate_limited(e) for e in errors):
        _start_cooldown()
        raise InstagramBlocked(logged_in, "limit", COOLDOWN_MINUTES) from errors[-1]
    if any(_is_redirect_or_limit(e) for e in errors):
        raise InstagramBlocked(logged_in) from errors[-1]
    raise errors[-1]


def profile_picture(username: str) -> dict:
    """
    Profil şəklinin ən yüksək keyfiyyətli versiyası.
    -> {"url", "width", "height", "hd": True/False, "expired": True/False}
    Sessiya varsa 1080×1080 (Full HD), yoxdursa Instagram yalnız 320×320 verir.
    Sessiyanın vaxtı bitibsə, şəkil yenə də adi keyfiyyətdə qaytarılır ("expired": True).
    """
    with _lock:
        expired = False
        try:
            loader = get_loader()
        except LoginExpired:
            loader, expired = _new_loader(), True
        key = (username.strip().lstrip("@").lower(), loader.context.is_logged_in)
        cached = _cached(_picture_cache, key, _PICTURE_TTL)
        if cached:
            return dict(cached, expired=expired)

        profile = _profile(loader, username)
        if loader.context.is_logged_in:
            # Instagram 2026-cı ilin mayında HD sahəsinin yerini dəyişdi: əvvəlcə GraphQL
            # profil cavabına, sonra köhnə i.instagram.com API-yə baxırıq
            # (instaloader issue #2697, PR #2776).
            for source in (
                lambda: profile._metadata("hd_profile_pic_url_info"),  # noqa: SLF001
                lambda: profile._iphone_struct["hd_profile_pic_url_info"],  # noqa: SLF001
            ):
                try:
                    info = source()
                except Exception as exc:  # noqa: BLE001 — növbəti mənbəni yoxla
                    if _is_rate_limited(exc):
                        _start_cooldown()  # HD alınmadı, amma adi şəkil artıq əlimizdədir
                        break
                    continue
                if info and info.get("url"):
                    result = {"url": info["url"], "width": info.get("width"),
                              "height": info.get("height"), "hd": True, "expired": False}
                    _picture_cache[key] = (result, time.time())
                    return result
        # Adi versiya: JSON cavabında artıq var, əlavə sorğu lazım deyil
        node = getattr(profile, "_node", None) or {}
        url = node.get("profile_pic_url_hd") or profile.profile_pic_url
        return {"url": url, "width": None, "height": None, "hd": False, "expired": expired}


def stories(username: str):
    """
    Hesabın hazırkı (24 saatlıq) story-ləri, köhnədən yeniyə.
    -> (profile, [{"url", "is_video", "date"}])
    Story-lər "baxıldı" kimi işarələnmir — hesab sahibi baxanı görmür.
    """
    with _lock:
        loader = get_loader()
        if not loader.context.is_logged_in:
            raise LoginRequired()
        profile = _profile(loader, username)
        if profile.is_private and not profile.followed_by_viewer:
            raise ValueError(f"@{profile.username} is a private account — its stories can't be viewed.")
        _check_cooldown(True)
        items = []
        try:
            for story in loader.get_stories(userids=[profile.userid]):
                for item in story.get_items():
                    items.append({"url": _story_url(item), "is_video": item.is_video, "date": item.date_utc})
        except instaloader.LoginRequiredException as exc:
            forget_session()
            raise LoginExpired() from exc
        except Exception as exc:  # noqa: BLE001
            if _is_rate_limited(exc):
                _start_cooldown()
                raise InstagramBlocked(True, "limit", COOLDOWN_MINUTES) from exc
            raise
        items.sort(key=lambda i: i["date"])
        return profile, items


def _story_url(item) -> str:
    """
    Story faylının ən yaxşı linki — birbaşa ilk cavabdan.
    instaloader-in item.url / item.video_url xassələri daxil olmuş hesabda hər story üçün
    əlavə sorğu göndərir; 10+ story-də bu, Instagram-ın 429 blokuna səbəb olur.
    """
    node = getattr(item, "_node", None) or {}
    key = "video_resources" if item.is_video else "display_resources"
    resources = node.get(key) or []
    if resources and resources[-1].get("src"):
        return resources[-1]["src"]
    if not item.is_video and node.get("display_url"):
        return node["display_url"]
    return item.video_url if item.is_video else item.url
