"""
📊 Web Panel — botlara gələn bütün mesajları izləmək üçün.

Xüsusiyyətlər:
    • Şifrə ilə qorunur (PANEL_PASSWORD)
    • Statistika (ümumi, bu gün, bot üzrə)
    • Canlı yenilənən cədvəl (mesaj, komanda, link, kim, nə vaxt)
    • Bota görə, növə görə filtr + axtarış

İşə salmaq:
    export PANEL_PASSWORD="öz_şifrən"
    python -m web.app
    # Brauzerdə aç: http://localhost:8080
"""

import os
import secrets
import sqlite3
from functools import wraps

from flask import (
    Flask,
    jsonify,
    redirect,
    render_template_string,
    request,
    session,
    url_for,
)

from shared.db import DB_PATH, init_db

app = Flask(__name__)
app.secret_key = os.environ.get("PANEL_SECRET") or secrets.token_hex(16)

# Panelə giriş şifrəsi
PANEL_PASSWORD = os.environ.get("PANEL_PASSWORD", "admin123")
PORT = int(os.environ.get("PANEL_PORT", "8080"))

BOT_LABELS = {
    "video_bot": "🎬 Video",
    "avatar_bot": "🖼️ Avatar",
    "music_bot": "🎵 Music",
}


def _db():
    conn = sqlite3.connect(DB_PATH, timeout=10)
    conn.row_factory = sqlite3.Row
    return conn


def login_required(fn):
    @wraps(fn)
    def wrapper(*args, **kwargs):
        if not session.get("logged_in"):
            return redirect(url_for("login"))
        return fn(*args, **kwargs)

    return wrapper


# ---------------------------------------------------------------------------
# Giriş / çıxış
# ---------------------------------------------------------------------------
LOGIN_HTML = """
<!doctype html><html lang="az"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Giriş — Bot Panel</title>
<style>
  :root{--bg:#0f1420;--card:#1a2234;--accent:#3b82f6;--text:#e5e9f0;--muted:#8b95a7;}
  *{box-sizing:border-box;}
  body{margin:0;font-family:system-ui,Segoe UI,Roboto,sans-serif;background:var(--bg);
       color:var(--text);display:flex;min-height:100vh;align-items:center;justify-content:center;}
  .box{background:var(--card);padding:32px;border-radius:16px;width:90%;max-width:360px;
       box-shadow:0 10px 40px rgba(0,0,0,.4);}
  h1{margin:0 0 4px;font-size:22px;}
  p{color:var(--muted);margin:0 0 20px;font-size:14px;}
  input{width:100%;padding:12px;border-radius:10px;border:1px solid #2a3450;background:#0f1420;
        color:var(--text);font-size:15px;margin-bottom:12px;}
  button{width:100%;padding:12px;border:0;border-radius:10px;background:var(--accent);color:#fff;
         font-size:15px;font-weight:600;cursor:pointer;}
  button:hover{background:#2f6fe0;}
  .err{color:#f87171;font-size:14px;margin-bottom:12px;}
</style></head><body>
  <form class="box" method="post">
    <h1>🤖 Bot Panel</h1>
    <p>İzləmə panelinə giriş</p>
    {% if error %}<div class="err">❌ {{ error }}</div>{% endif %}
    <input type="password" name="password" placeholder="Şifrə" autofocus>
    <button type="submit">Daxil ol</button>
  </form>
</body></html>
"""


@app.route("/login", methods=["GET", "POST"])
def login():
    error = None
    if request.method == "POST":
        if request.form.get("password") == PANEL_PASSWORD:
            session["logged_in"] = True
            return redirect(url_for("dashboard"))
        error = "Şifrə yanlışdır."
    return render_template_string(LOGIN_HTML, error=error)


@app.route("/logout")
def logout():
    session.clear()
    return redirect(url_for("login"))


# ---------------------------------------------------------------------------
# Dashboard
# ---------------------------------------------------------------------------
DASHBOARD_HTML = """
<!doctype html><html lang="az"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Bot Panel</title>
<style>
  :root{--bg:#0f1420;--card:#1a2234;--accent:#3b82f6;--text:#e5e9f0;--muted:#8b95a7;--line:#2a3450;}
  *{box-sizing:border-box;}
  body{margin:0;font-family:system-ui,Segoe UI,Roboto,sans-serif;background:var(--bg);color:var(--text);}
  header{display:flex;align-items:center;justify-content:space-between;padding:16px 20px;
         border-bottom:1px solid var(--line);flex-wrap:wrap;gap:10px;}
  header h1{font-size:18px;margin:0;}
  header a{color:var(--muted);text-decoration:none;font-size:14px;}
  .wrap{padding:16px 20px;max-width:1100px;margin:0 auto;}
  .stats{display:grid;grid-template-columns:repeat(auto-fit,minmax(130px,1fr));gap:12px;margin-bottom:18px;}
  .stat{background:var(--card);border-radius:12px;padding:14px 16px;}
  .stat .n{font-size:26px;font-weight:700;}
  .stat .l{color:var(--muted);font-size:13px;margin-top:2px;}
  .controls{display:flex;gap:10px;flex-wrap:wrap;margin-bottom:14px;}
  select,input[type=text]{padding:9px 12px;border-radius:9px;border:1px solid var(--line);
        background:var(--card);color:var(--text);font-size:14px;}
  input[type=text]{flex:1;min-width:160px;}
  table{width:100%;border-collapse:collapse;background:var(--card);border-radius:12px;overflow:hidden;}
  th,td{padding:10px 12px;text-align:left;font-size:13.5px;border-bottom:1px solid var(--line);
        vertical-align:top;}
  th{color:var(--muted);font-weight:600;font-size:12px;text-transform:uppercase;letter-spacing:.03em;}
  tr:last-child td{border-bottom:0;}
  .badge{display:inline-block;padding:2px 9px;border-radius:999px;font-size:12px;font-weight:600;}
  .b-command{background:#7c3aed33;color:#c4b5fd;}
  .b-link{background:#2563eb33;color:#93c5fd;}
  .b-message{background:#4b556333;color:#cbd5e1;}
  .plat{color:var(--muted);font-size:12px;}
  .txt{max-width:420px;word-break:break-word;}
  .txt a{color:#7dd3fc;}
  .user b{color:var(--text);} .user span{color:var(--muted);font-size:12px;}
  .time{color:var(--muted);white-space:nowrap;font-size:12.5px;}
  .empty{text-align:center;color:var(--muted);padding:40px;}
  .dot{display:inline-block;width:8px;height:8px;border-radius:50%;background:#22c55e;margin-right:6px;
       animation:pulse 1.5s infinite;}
  @keyframes pulse{0%,100%{opacity:1}50%{opacity:.3}}
</style></head><body>
  <header>
    <h1>🤖 Bot İzləmə Paneli</h1>
    <div><span class="dot"></span><span style="color:var(--muted);font-size:13px">canlı</span>
      &nbsp;·&nbsp; <a href="/logout">Çıxış</a></div>
  </header>
  <div class="wrap">
    <div class="stats" id="stats"></div>
    <div class="controls">
      <select id="f-bot">
        <option value="">Bütün botlar</option>
        <option value="video_bot">🎬 Video</option>
        <option value="avatar_bot">🖼️ Avatar</option>
        <option value="music_bot">🎵 Music</option>
      </select>
      <select id="f-kind">
        <option value="">Bütün növlər</option>
        <option value="command">Komanda</option>
        <option value="link">Link</option>
        <option value="message">Mesaj</option>
      </select>
      <input type="text" id="f-q" placeholder="Axtar (mətn, istifadəçi)...">
    </div>
    <table>
      <thead><tr><th>Vaxt</th><th>Bot</th><th>İstifadəçi</th><th>Növ</th><th>Məzmun</th></tr></thead>
      <tbody id="rows"><tr><td colspan="5" class="empty">Yüklənir...</td></tr></tbody>
    </table>
  </div>
<script>
const BOT_LABELS = {video_bot:"🎬 Video", avatar_bot:"🖼️ Avatar", music_bot:"🎵 Music"};
function esc(s){return (s||"").replace(/&/g,"&amp;").replace(/</g,"&lt;").replace(/>/g,"&gt;");}
function linkify(s){
  s = esc(s);
  return s.replace(/(https?:\\/\\/[^\\s]+)/g, '<a href="$1" target="_blank" rel="noopener">$1</a>');
}
function fmtTime(iso){
  try{ const d=new Date(iso); return d.toLocaleString('az',{dateStyle:'short',timeStyle:'medium'});}
  catch(e){return iso;}
}
async function load(){
  const bot=document.getElementById('f-bot').value;
  const kind=document.getElementById('f-kind').value;
  const q=document.getElementById('f-q').value;
  const res=await fetch(`/api/events?bot=${bot}&kind=${kind}&q=${encodeURIComponent(q)}`);
  const data=await res.json();

  // stats
  const s=data.stats;
  const st=document.getElementById('stats');
  st.innerHTML = `
    <div class="stat"><div class="n">${s.total}</div><div class="l">Ümumi mesaj</div></div>
    <div class="stat"><div class="n">${s.today}</div><div class="l">Bu gün</div></div>
    <div class="stat"><div class="n">${s.users}</div><div class="l">İstifadəçi</div></div>
    <div class="stat"><div class="n">${s.video_bot||0}</div><div class="l">🎬 Video</div></div>
    <div class="stat"><div class="n">${s.avatar_bot||0}</div><div class="l">🖼️ Avatar</div></div>
    <div class="stat"><div class="n">${s.music_bot||0}</div><div class="l">🎵 Music</div></div>`;

  // rows
  const tb=document.getElementById('rows');
  if(!data.events.length){ tb.innerHTML='<tr><td colspan="5" class="empty">Hələ heç nə yoxdur</td></tr>'; return; }
  tb.innerHTML = data.events.map(e=>{
    const user = e.username ? ('@'+esc(e.username)) : (esc(e.first_name)||'—');
    const plat = e.platform ? `<div class="plat">${esc(e.platform)}</div>` : '';
    return `<tr>
      <td class="time">${fmtTime(e.ts)}</td>
      <td>${BOT_LABELS[e.bot]||esc(e.bot)}</td>
      <td class="user"><b>${user}</b><br><span>ID: ${e.user_id||'—'}</span></td>
      <td><span class="badge b-${esc(e.kind)}">${esc(e.kind)}</span></td>
      <td class="txt">${linkify(e.text)}${plat}</td>
    </tr>`;
  }).join('');
}
document.getElementById('f-bot').onchange=load;
document.getElementById('f-kind').onchange=load;
document.getElementById('f-q').oninput=()=>{clearTimeout(window._t);window._t=setTimeout(load,300);};
load();
setInterval(load, 4000);   // hər 4 saniyədə canlı yenilə
</script>
</body></html>
"""


@app.route("/")
@login_required
def dashboard():
    return render_template_string(DASHBOARD_HTML)


@app.route("/api/events")
@login_required
def api_events():
    bot = request.args.get("bot", "")
    kind = request.args.get("kind", "")
    q = request.args.get("q", "").strip()

    where = []
    params = []
    if bot:
        where.append("bot = ?")
        params.append(bot)
    if kind:
        where.append("kind = ?")
        params.append(kind)
    if q:
        where.append("(text LIKE ? OR username LIKE ? OR first_name LIKE ?)")
        like = f"%{q}%"
        params += [like, like, like]
    where_sql = ("WHERE " + " AND ".join(where)) if where else ""

    with _db() as conn:
        rows = conn.execute(
            f"SELECT * FROM events {where_sql} ORDER BY id DESC LIMIT 200", params
        ).fetchall()
        events = [dict(r) for r in rows]

        # statistika
        stats = {}
        stats["total"] = conn.execute("SELECT COUNT(*) FROM events").fetchone()[0]
        stats["today"] = conn.execute(
            "SELECT COUNT(*) FROM events WHERE substr(ts,1,10) = date('now')"
        ).fetchone()[0]
        stats["users"] = conn.execute(
            "SELECT COUNT(DISTINCT user_id) FROM events"
        ).fetchone()[0]
        for b in ("video_bot", "avatar_bot", "music_bot"):
            stats[b] = conn.execute(
                "SELECT COUNT(*) FROM events WHERE bot = ?", (b,)
            ).fetchone()[0]

    return jsonify({"events": events, "stats": stats})


def main() -> None:
    init_db()
    if PANEL_PASSWORD == "admin123":
        print("⚠️  DİQQƏT: standart şifrə işlədilir! export PANEL_PASSWORD=\"...\" ilə dəyiş.")
    print(f"📊 Web panel: http://0.0.0.0:{PORT}  (şifrə ilə giriş)")
    app.run(host="0.0.0.0", port=PORT)


if __name__ == "__main__":
    main()
