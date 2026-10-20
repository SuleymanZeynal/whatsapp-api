"""
yt-dlp üçün ortaq tənzimləmələr.

YouTube videolarını qorumaq üçün JavaScript "tapmacası" istifadə edir. yt-dlp bunu yalnız
JavaScript mühiti (Deno, Node.js, Bun və ya QuickJS) olanda həll edə bilir — yoxdursa bəzi
formatlar görünmür və "Requested format is not available" xətası çıxır.
yt-dlp özü yalnız Deno-nu axtarır; biz quraşdırılmış istənilən mühiti ona veririk.
"""

import shutil

# yt-dlp-dəki ad -> icra faylının adı
_RUNTIMES = (("deno", "deno"), ("node", "node"), ("bun", "bun"), ("quickjs", "qjs"))

DENO_INSTALL_HINT = "Windows: winget install DenoLand.Deno (sonra terminalı bağlayıb aç)"


def js_runtimes() -> dict:
    """Kompüterdə tapılan JavaScript mühitləri, yt-dlp-nin `js_runtimes` formatında."""
    found = {}
    for name, executable in _RUNTIMES:
        path = shutil.which(executable)
        if path:
            found[name] = {"path": path}
    return found


def apply_js_runtimes(opts: dict) -> dict:
    """yt-dlp parametrlərinə tapılan JavaScript mühitlərini əlavə edir."""
    runtimes = js_runtimes()
    if runtimes:
        opts["js_runtimes"] = runtimes
    return opts
