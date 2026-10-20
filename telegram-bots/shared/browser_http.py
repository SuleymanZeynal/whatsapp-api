"""
Instagram sorğularını real Chrome brauzeri kimi göndərmək (TLS "barmaq izi" daxil).

instaloader `requests` kitabxanasını istifadə edir. Python-un TLS bağlantısı brauzerinkindən
fərqlənir və Instagram belə sorğuları daha tez məhdudlaşdırır (429 / login-ə yönləndirmə).
Burada yalnız instaloader-in HTTPS sorğularının nəqliyyat qatını curl_cffi ilə əvəz edirik:
instaloader-in qalan kodu (cookie-lər, başlıqlar, giriş) olduğu kimi işləyir.

Söndürmək üçün: INSTAGRAM_IMPERSONATE=0 mühit dəyişəni.
"""

import http.client
import io
import os
import threading
from http import HTTPStatus

import requests
from requests.adapters import BaseAdapter
from requests.cookies import extract_cookies_to_jar
from requests.structures import CaseInsensitiveDict
from requests.utils import get_encoding_from_headers

try:
    from curl_cffi import requests as curl_requests
except ImportError:  # curl_cffi yoxdursa adi requests ilə işləyirik
    curl_requests = None

# Təqlid olunan brauzer və ona uyğun User-Agent (barmaq izi ilə başlıqlar uyğun gəlməlidir)
IMPERSONATE = "chrome142"
USER_AGENT = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/142.0.0.0 Safari/537.36"
)

# curl_cffi cavabı artıq açır (gzip/br) — bu başlıqlar requests-i çaşdırmasın
_DROP_HEADERS = {"content-encoding", "content-length", "transfer-encoding"}


def enabled() -> bool:
    return curl_requests is not None and os.environ.get("INSTAGRAM_IMPERSONATE", "1") != "0"


class _Raw(io.BytesIO):
    """requests-in cookie və axın API-ləri üçün minimal "raw" cavab."""

    def __init__(self, content: bytes, headers: http.client.HTTPMessage):
        super().__init__(content)
        self._original_response = type("_Original", (), {"msg": headers})()
        self.decode_content = True

    def stream(self, amt=64 * 1024, decode_content=None):
        while chunk := self.read(amt):
            yield chunk

    def release_conn(self):
        pass


class CurlCffiAdapter(BaseAdapter):
    """requests üçün nəqliyyat adapteri: sorğunu curl_cffi ilə brauzer kimi göndərir."""

    def __init__(self, impersonate: str = IMPERSONATE):
        super().__init__()
        self.impersonate = impersonate
        self._local = threading.local()
        self._lock = threading.Lock()
        self._sessions = []  # bu adapterin açdığı bütün curl sessiyaları (bağlamaq üçün)

    def _session(self):
        session = getattr(self._local, "session", None)
        if session is None:
            session = curl_requests.Session(impersonate=self.impersonate)
            self._local.session = session
            with self._lock:
                self._sessions.append(session)
        return session

    def send(self, request, stream=False, timeout=None, verify=True, cert=None, proxies=None):
        proxy = None
        if proxies:
            scheme = "https" if request.url.startswith("https") else "http"
            proxy = proxies.get(scheme) or proxies.get("all")
        try:
            r = self._session().request(
                request.method,
                request.url,
                headers=dict(request.headers),
                data=request.body,
                timeout=timeout,
                allow_redirects=False,  # yönləndirmələri requests özü idarə edir
                verify=verify,
                proxy=proxy,
                discard_cookies=True,  # cookie-ləri yalnız requests saxlasın
            )
        except curl_requests.RequestsError as exc:
            raise requests.exceptions.ConnectionError(exc, request=request) from exc
        return self._build_response(request, r)

    @staticmethod
    def _build_response(request, r) -> requests.Response:
        raw_headers = http.client.HTTPMessage()
        headers = CaseInsensitiveDict()
        for name, value in r.headers.multi_items():
            raw_headers[name] = value  # təkrar başlıqlar (Set-Cookie) ayrıca qalır
            if name.lower() in _DROP_HEADERS:
                continue
            headers[name] = f"{headers[name]}, {value}" if name in headers else value

        resp = requests.Response()
        resp.status_code = r.status_code
        try:
            resp.reason = r.reason or HTTPStatus(r.status_code).phrase
        except ValueError:
            resp.reason = ""
        resp.url = r.url or request.url
        resp.request = request
        resp.headers = headers
        resp.encoding = get_encoding_from_headers(headers)
        resp._content = r.content  # noqa: SLF001
        resp._content_consumed = True  # noqa: SLF001
        resp.raw = _Raw(r.content, raw_headers)
        extract_cookies_to_jar(resp.cookies, request, resp.raw)
        return resp

    def close(self):
        # Yalnız bu adapterin öz sessiyaları bağlanır; sonra yenidən istifadə olunsa
        # (instaloader bunu edə bilir) yeni sessiya açılacaq
        with self._lock:
            sessions, self._sessions = self._sessions, []
        self._local = threading.local()
        for session in sessions:
            try:
                session.close()
            except Exception:  # noqa: BLE001
                pass


class _RequestsWithBrowserTLS:
    """`requests` modulunun yerinə: yeni Session-lar HTTPS-i brauzer kimi göndərir."""

    def __getattr__(self, name):
        return getattr(requests, name)

    def Session(self):  # noqa: N802 — requests.Session ilə eyni ad
        session = requests.Session()
        # Hər sessiyaya ayrıca adapter: instaloader müvəqqəti (anonim) sessiyanı bağlayanda
        # digər sessiyaların bağlantısı bağlanmasın ("Session is closed" xətası)
        session.mount("https://", CurlCffiAdapter())
        return session


_installed = {"done": False}


def install_for_instaloader() -> bool:
    """instaloader-in bütün Instagram sorğularını brauzer kimi göndərməsini təmin edir."""
    if _installed["done"]:
        return True
    if not enabled():
        return False
    import instaloader.instaloadercontext as ic

    ic.requests = _RequestsWithBrowserTLS()
    _installed["done"] = True
    return True
