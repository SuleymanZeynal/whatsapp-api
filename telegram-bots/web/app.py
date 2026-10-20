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
import subprocess
import sys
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

from shared.db import (
    DB_PATH,
    block_user,
    blocked_ids,
    get_config,
    init_db,
    set_config,
    unblock_user,
)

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

# Bot adı -> işə salınacaq modul
BOT_MODULES = {
    "video_bot": "video_bot.bot",
    "avatar_bot": "avatar_bot.bot",
    "music_bot": "music_bot.bot",
}
# Bot adı -> token-in bazada saxlanan açarı
TOKEN_KEYS = {
    "video_bot": "video_bot_token",
    "avatar_bot": "avatar_bot_token",
    "music_bot": "music_bot_token",
}

_PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# Paneldən başladılan bot proseslərini saxlayır
_PROCS: dict = {}


def start_bot(name: str) -> bool:
    """Botu ayrıca proses kimi işə salır. Uğurlu olduqda True."""
    if name not in BOT_MODULES:
        return False
    if bot_running(name):
        return True  # artıq işləyir
    _PROCS[name] = subprocess.Popen(
        [sys.executable, "-m", BOT_MODULES[name]], cwd=_PROJECT_ROOT
    )
    return True


def stop_bot(name: str) -> None:
    """Botu dayandırır."""
    proc = _PROCS.get(name)
    if proc and proc.poll() is None:
        proc.terminate()


def bot_running(name: str) -> bool:
    """Bot işləyir mi? (bu panelin başlatdığı proses)"""
    proc = _PROCS.get(name)
    return bool(proc and proc.poll() is None)


def token_set(name: str) -> bool:
    """Həmin bot üçün token var mı (env və ya bazada)?"""
    env_names = {
        "video_bot": ("VIDEO_BOT_TOKEN", "BOT_TOKEN"),
        "avatar_bot": ("AVATAR_BOT_TOKEN",),
        "music_bot": ("MUSIC_BOT_TOKEN",),
    }
    for env in env_names.get(name, ()):
        if os.environ.get(env):
            return True
    return bool(get_config(TOKEN_KEYS[name]))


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
  /* qrafik */
  .chart{background:var(--card);border-radius:12px;padding:16px 18px;margin-bottom:18px;}
  .chart h3{margin:0 0 14px;font-size:13px;color:var(--muted);text-transform:uppercase;letter-spacing:.03em;}
  .bars{display:flex;align-items:flex-end;gap:6px;height:130px;}
  .bar{flex:1;display:flex;flex-direction:column;align-items:center;justify-content:flex-end;height:100%;}
  .bar .fill{width:100%;background:linear-gradient(180deg,#3b82f6,#1d4ed8);border-radius:5px 5px 0 0;
       min-height:3px;transition:height .4s;position:relative;}
  .bar .fill:hover{background:linear-gradient(180deg,#60a5fa,#2563eb);}
  .bar .val{font-size:11px;color:var(--text);margin-bottom:3px;}
  .bar .day{font-size:10px;color:var(--muted);margin-top:5px;white-space:nowrap;}
  /* bloklama düymələri */
  .btn{border:0;border-radius:7px;padding:5px 11px;font-size:12.5px;font-weight:600;cursor:pointer;white-space:nowrap;}
  .btn-block{background:#ef444422;color:#fca5a5;} .btn-block:hover{background:#ef444440;}
  .btn-unblock{background:#22c55e22;color:#86efac;} .btn-unblock:hover{background:#22c55e40;}
  tr.blocked{opacity:.55;}
  .tag-blocked{display:inline-block;background:#ef444433;color:#fca5a5;font-size:11px;
       padding:1px 7px;border-radius:999px;margin-left:6px;}
  .dot{display:inline-block;width:8px;height:8px;border-radius:50%;background:#22c55e;margin-right:6px;
       animation:pulse 1.5s infinite;}
  @keyframes pulse{0%,100%{opacity:1}50%{opacity:.3}}
</style></head><body>
  <header>
    <h1>🤖 Bot İzləmə Paneli</h1>
    <div><span class="dot"></span><span style="color:var(--muted);font-size:13px">canlı</span>
      &nbsp;·&nbsp; <a href="/settings">⚙️ Tənzimləmələr</a>
      &nbsp;·&nbsp; <a href="/logout">Çıxış</a></div>
  </header>
  <div class="wrap">
    <div class="stats" id="stats"></div>
    <div class="chart">
      <h3>📈 Son 14 günün mesaj sayı</h3>
      <div class="bars" id="chart"></div>
    </div>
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
      <thead><tr><th>Vaxt</th><th>Bot</th><th>İstifadəçi</th><th>Növ</th><th>Məzmun</th><th>Əməliyyat</th></tr></thead>
      <tbody id="rows"><tr><td colspan="6" class="empty">Yüklənir...</td></tr></tbody>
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

  // qrafik (CSS bar chart)
  const ch=document.getElementById('chart');
  const max=Math.max(1, ...data.daily.map(d=>d.count));
  ch.innerHTML = data.daily.map(d=>{
    const h=Math.round(d.count/max*100);
    const dd=(d.day||'').slice(5); // AA-GG
    return `<div class="bar" title="${esc(d.day)}: ${d.count}">
      <div class="val">${d.count}</div>
      <div class="fill" style="height:${h}%"></div>
      <div class="day">${esc(dd)}</div></div>`;
  }).join('') || '<div class="empty" style="padding:10px">məlumat yoxdur</div>';

  // rows
  const tb=document.getElementById('rows');
  if(!data.events.length){ tb.innerHTML='<tr><td colspan="6" class="empty">Hələ heç nə yoxdur</td></tr>'; return; }
  tb.innerHTML = data.events.map(e=>{
    const user = e.username ? ('@'+esc(e.username)) : (esc(e.first_name)||'—');
    const plat = e.platform ? `<div class="plat">${esc(e.platform)}</div>` : '';
    const uid = e.user_id;
    const tag = e.blocked ? '<span class="tag-blocked">bloklu</span>' : '';
    let btn = '—';
    if(uid){
      btn = e.blocked
        ? `<button class="btn btn-unblock" onclick="unblockUser(${uid})">Bloku aç</button>`
        : `<button class="btn btn-block" onclick="blockUser(${uid},'${esc(e.username||'')}')">🚫 Blokla</button>`;
    }
    return `<tr class="${e.blocked?'blocked':''}">
      <td class="time">${fmtTime(e.ts)}</td>
      <td>${BOT_LABELS[e.bot]||esc(e.bot)}</td>
      <td class="user"><b>${user}</b>${tag}<br><span>ID: ${uid||'—'}</span></td>
      <td><span class="badge b-${esc(e.kind)}">${esc(e.kind)}</span></td>
      <td class="txt">${linkify(e.text)}${plat}</td>
      <td>${btn}</td>
    </tr>`;
  }).join('');
}
async function blockUser(uid, username){
  if(!confirm('Bu istifadəçini bloklamaq istəyirsən? ID: '+uid)) return;
  const fd=new FormData(); fd.append('user_id',uid); fd.append('username',username||'');
  await fetch('/api/block',{method:'POST',body:fd});
  load();
}
async function unblockUser(uid){
  const fd=new FormData(); fd.append('user_id',uid);
  await fetch('/api/unblock',{method:'POST',body:fd});
  load();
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


SETTINGS_HTML = """
<!doctype html><html lang="az"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Tənzimləmələr — Bot Panel</title>
<style>
  :root{--bg:#0f1420;--card:#1a2234;--accent:#3b82f6;--text:#e5e9f0;--muted:#8b95a7;--line:#2a3450;}
  *{box-sizing:border-box;}
  body{margin:0;font-family:system-ui,Segoe UI,Roboto,sans-serif;background:var(--bg);color:var(--text);}
  header{display:flex;align-items:center;justify-content:space-between;padding:16px 20px;
         border-bottom:1px solid var(--line);}
  header h1{font-size:18px;margin:0;} header a{color:var(--muted);text-decoration:none;font-size:14px;}
  .wrap{padding:18px 20px;max-width:720px;margin:0 auto;}
  .card{background:var(--card);border-radius:14px;padding:20px;margin-bottom:18px;}
  .card h2{margin:0 0 4px;font-size:16px;}
  .card p{color:var(--muted);font-size:13px;margin:0 0 16px;}
  label{display:block;font-size:13px;color:var(--muted);margin:14px 0 6px;}
  input[type=text]{width:100%;padding:11px 12px;border-radius:9px;border:1px solid var(--line);
       background:#0f1420;color:var(--text);font-size:14px;font-family:monospace;}
  .hint{font-size:12px;color:var(--muted);margin-top:4px;}
  button{border:0;border-radius:9px;padding:10px 16px;font-size:14px;font-weight:600;cursor:pointer;}
  .save{background:var(--accent);color:#fff;margin-top:18px;} .save:hover{background:#2f6fe0;}
  .botrow{display:flex;align-items:center;justify-content:space-between;padding:12px 0;
       border-bottom:1px solid var(--line);gap:10px;flex-wrap:wrap;}
  .botrow:last-child{border-bottom:0;}
  .st{font-size:12px;padding:3px 10px;border-radius:999px;font-weight:600;}
  .on{background:#22c55e22;color:#86efac;} .off{background:#4b556333;color:#cbd5e1;}
  .notok{background:#ef444422;color:#fca5a5;}
  .acts button{margin-left:6px;font-size:13px;padding:7px 12px;}
  .b-start{background:#22c55e22;color:#86efac;} .b-stop{background:#ef444422;color:#fca5a5;}
  .b-restart{background:#3b82f622;color:#93c5fd;}
  .msg{color:#86efac;font-size:14px;margin-top:10px;min-height:18px;}
</style></head><body>
  <header>
    <h1>⚙️ Tənzimləmələr</h1>
    <div><a href="/">← Panelə qayıt</a> &nbsp;·&nbsp; <a href="/logout">Çıxış</a></div>
  </header>
  <div class="wrap">
    <div class="card">
      <h2>🔑 Bot Token-ləri</h2>
      <p>BotFather-dan aldığın token-ləri bura yaz. Boş qoyulanlar dəyişmir.
         Saxladıqdan sonra aşağıdan botu başlat.</p>
      <form id="tokform">
        <label>🎬 Video bot token</label>
        <input type="text" name="video_bot" id="t-video" placeholder="123456:ABC...">
        <div class="hint" id="h-video"></div>
        <label>🖼️ Avatar bot token</label>
        <input type="text" name="avatar_bot" id="t-avatar" placeholder="123456:ABC...">
        <div class="hint" id="h-avatar"></div>
        <label>🎵 Music bot token</label>
        <input type="text" name="music_bot" id="t-music" placeholder="123456:ABC...">
        <div class="hint" id="h-music"></div>
        <button type="submit" class="save">💾 Saxla</button>
        <div class="msg" id="savemsg"></div>
      </form>
    </div>
    <div class="card">
      <h2>🤖 Botların idarəsi</h2>
      <p>Botları buradan başlat / dayandır / yenidən başlat.</p>
      <div id="bots"></div>
    </div>
  </div>
<script>
const LABELS={video_bot:"🎬 Video",avatar_bot:"🖼️ Avatar",music_bot:"🎵 Music"};
async function loadBots(){
  const d=await (await fetch('/api/bots')).json();
  // hintlər
  for(const n of ['video','avatar','music']){
    const info=d[n+'_bot'];
    document.getElementById('h-'+n).textContent =
      info.token_set ? ('✓ token qeydə alınıb '+(info.token_hint||'')) : '— token yoxdur';
  }
  // bot sətirləri
  const box=document.getElementById('bots');
  box.innerHTML=Object.keys(LABELS).map(n=>{
    const info=d[n];
    let st = !info.token_set ? '<span class="st notok">token yoxdur</span>'
           : info.running ? '<span class="st on">● işləyir</span>'
           : '<span class="st off">○ dayanıb</span>';
    return `<div class="botrow">
      <div><b>${LABELS[n]}</b> ${st}</div>
      <div class="acts">
        <button class="b-start" onclick="botAct('start','${n}')">▶ Başlat</button>
        <button class="b-stop" onclick="botAct('stop','${n}')">■ Dayandır</button>
        <button class="b-restart" onclick="botAct('restart','${n}')">↻ Yenidən</button>
      </div></div>`;
  }).join('');
}
async function botAct(action,name){
  const fd=new FormData(); fd.append('name',name);
  const r=await (await fetch('/api/bot/'+action,{method:'POST',body:fd})).json();
  if(!r.ok) alert(r.error||'xəta');
  setTimeout(loadBots,500);
}
document.getElementById('tokform').onsubmit=async(e)=>{
  e.preventDefault();
  const fd=new FormData(e.target);
  const r=await (await fetch('/api/settings',{method:'POST',body:fd})).json();
  const m=document.getElementById('savemsg');
  m.textContent = r.ok ? ('✅ Saxlanıldı. İndi botu başlat.') : '❌ Xəta';
  e.target.reset();
  loadBots();
  setTimeout(()=>m.textContent='',4000);
};
loadBots();
setInterval(loadBots,5000);
</script>
</body></html>
"""


@app.route("/settings")
@login_required
def settings():
    return render_template_string(SETTINGS_HTML)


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

        # son 14 günün gündəlik mesaj sayı (qrafik üçün)
        daily_rows = conn.execute(
            "SELECT substr(ts,1,10) AS day, COUNT(*) AS c FROM events "
            "GROUP BY day ORDER BY day DESC LIMIT 14"
        ).fetchall()
        daily = [{"day": r["day"], "count": r["c"]} for r in reversed(daily_rows)]

    # hər mesajı blok statusu ilə işarələ
    blocked = blocked_ids()
    for e in events:
        e["blocked"] = e.get("user_id") in blocked

    return jsonify({"events": events, "stats": stats, "daily": daily})


@app.route("/api/block", methods=["POST"])
@login_required
def api_block():
    uid = request.form.get("user_id", type=int)
    username = request.form.get("username") or None
    if uid is None:
        return jsonify({"ok": False, "error": "user_id yoxdur"}), 400
    block_user(uid, username)
    return jsonify({"ok": True})


@app.route("/api/unblock", methods=["POST"])
@login_required
def api_unblock():
    uid = request.form.get("user_id", type=int)
    if uid is None:
        return jsonify({"ok": False, "error": "user_id yoxdur"}), 400
    unblock_user(uid)
    return jsonify({"ok": True})


# ---------------------------------------------------------------------------
# Tənzimləmələr: token saxlama + botları idarə etmə
# ---------------------------------------------------------------------------
@app.route("/api/settings", methods=["POST"])
@login_required
def api_settings():
    """Panelə daxil edilən token-ləri bazaya saxlayır."""
    saved = []
    for name, key in TOKEN_KEYS.items():
        value = (request.form.get(name) or "").strip()
        if value:  # boş qoyulanlar dəyişmir
            set_config(key, value)
            saved.append(name)
    return jsonify({"ok": True, "saved": saved})


@app.route("/api/bot/<action>", methods=["POST"])
@login_required
def api_bot(action):
    """Botu başlat / dayandır / yenidən başlat."""
    name = request.form.get("name")
    if name not in BOT_MODULES:
        return jsonify({"ok": False, "error": "naməlum bot"}), 400
    if action == "start":
        if not token_set(name):
            return jsonify({"ok": False, "error": "əvvəlcə token əlavə et"}), 400
        start_bot(name)
    elif action == "stop":
        stop_bot(name)
    elif action == "restart":
        stop_bot(name)
        if token_set(name):
            start_bot(name)
    else:
        return jsonify({"ok": False, "error": "naməlum əməliyyat"}), 400
    return jsonify({"ok": True, "running": bot_running(name)})


@app.route("/api/bots")
@login_required
def api_bots():
    """Hər botun vəziyyəti: token var mı, işləyir mi, token-in son 4 simvolu."""
    result = {}
    for name, key in TOKEN_KEYS.items():
        tok = get_config(key) or ""
        result[name] = {
            "running": bot_running(name),
            "token_set": token_set(name),
            "token_hint": ("…" + tok[-4:]) if tok else "",
        }
    return jsonify(result)


def main() -> None:
    init_db()
    if PANEL_PASSWORD == "admin123":
        print("⚠️  DİQQƏT: standart şifrə işlədilir! export PANEL_PASSWORD=\"...\" ilə dəyiş.")
    print(f"📊 Web panel: http://0.0.0.0:{PORT}  (şifrə ilə giriş)")
    app.run(host="0.0.0.0", port=PORT)


if __name__ == "__main__":
    main()
