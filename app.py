import asyncio
import os
import secrets
import sqlite3
import string
import random
from contextlib import asynccontextmanager
from datetime import datetime
from functools import wraps

from aiogram import Bot, Dispatcher
from aiogram.filters import Command, CommandStart
from aiogram.types import Message
from fastapi import FastAPI, Form, Request
from fastapi.responses import HTMLResponse, RedirectResponse, JSONResponse
from starlette.middleware.sessions import SessionMiddleware
import uvicorn

DB_FILE = os.getenv("DB_FILE", "bot.db")
BOT_TOKEN = os.getenv("BOT_TOKEN", "").strip()
ADMIN_PASSWORD = os.getenv("WEB_ADMIN_PASSWORD", "").strip()
WEB_SECRET_KEY = os.getenv("WEB_SECRET_KEY", secrets.token_hex(32))
PORT = int(os.getenv("PORT", "8000"))

SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    user_id INTEGER PRIMARY KEY,
    username TEXT,
    first_name TEXT,
    points INTEGER DEFAULT 2,
    is_banned INTEGER DEFAULT 0,
    total_processes INTEGER DEFAULT 0,
    last_bonus_date DATE DEFAULT NULL,
    joined_at DATETIME DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS processes (
    process_id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER,
    status TEXT DEFAULT 'PENDING',
    logs TEXT,
    created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
    updated_at DATETIME DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS channels (
    channel_id INTEGER PRIMARY KEY,
    title TEXT,
    invite_link TEXT,
    added_at DATETIME DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS giftcards (
    code TEXT PRIMARY KEY,
    points INTEGER NOT NULL,
    max_uses INTEGER DEFAULT 1,
    current_uses INTEGER DEFAULT 0,
    created_by INTEGER,
    created_at DATETIME DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS redemptions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    code TEXT,
    user_id INTEGER,
    redeemed_at DATETIME DEFAULT CURRENT_TIMESTAMP,
    UNIQUE(code, user_id)
);
CREATE TABLE IF NOT EXISTS bot_settings (
    key TEXT PRIMARY KEY,
    value TEXT,
    updated_at DATETIME DEFAULT CURRENT_TIMESTAMP
);
INSERT OR IGNORE INTO bot_settings(key, value) VALUES ('maintenance', 'false');
"""

def db():
    connection = sqlite3.connect(DB_FILE, timeout=30)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA journal_mode=WAL")
    return connection

def init_db():
    with db() as conn:
        conn.executescript(SCHEMA)
        conn.commit()

def html_page(title, body, logged_in=False):
    nav = """
    <nav>
      <a href="/">Home</a><a href="/users">Users</a><a href="/giftcards">Gift cards</a>
      <a href="/channels">Channels</a><a href="/settings">Settings</a><a href="/logout">Logout</a>
    </nav>
    """ if logged_in else ""
    return f"""<!doctype html>
<html><head>
<meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>{title}</title>
<style>
:root{{--bg:#080d19;--card:#121a2b;--line:#25304a;--text:#f4f7ff;--muted:#9ca8c2;--blue:#7da2ff;--red:#ff6f7d;--green:#62d49b}}
*{{box-sizing:border-box}} body{{margin:0;background:var(--bg);color:var(--text);font-family:system-ui,-apple-system,sans-serif}}
header{{background:#0e1525;padding:15px 18px;position:sticky;top:0;z-index:2}}
header strong{{font-size:18px}} nav{{display:flex;gap:12px;overflow:auto;margin-top:12px;padding-bottom:3px}}
a{{color:var(--blue);text-decoration:none;white-space:nowrap}} main{{max-width:980px;margin:auto;padding:18px}}
.grid{{display:grid;grid-template-columns:repeat(2,1fr);gap:12px}} .card{{background:var(--card);padding:16px;border-radius:15px;border:1px solid var(--line)}}
.big{{font-size:29px;font-weight:800;margin-top:8px}} .muted{{color:var(--muted)}} .scroll{{overflow:auto;border-radius:14px}}
table{{width:100%;border-collapse:collapse;background:var(--card)}} th,td{{padding:11px;border-bottom:1px solid var(--line);text-align:left;font-size:13px;white-space:nowrap}}
input,select,button{{width:100%;padding:13px;margin-top:9px;border-radius:10px;border:1px solid var(--line);background:#0d1424;color:var(--text)}}
button{{background:var(--blue);color:#07101f;border:0;font-weight:800}} .danger{{background:var(--red)}} .ok{{background:var(--green)}}
.row{{display:grid;grid-template-columns:1fr 1fr;gap:10px}} .msg{{background:#3b2730;padding:12px;border-radius:10px;margin-bottom:12px}}
@media(min-width:700px){{.grid{{grid-template-columns:repeat(4,1fr)}}}}
</style></head>
<body><header><strong>Mobile Bot Panel</strong>{nav}</header><main>{body}</main></body></html>"""

def require_login(request: Request):
    return bool(request.session.get("logged_in"))

bot_task = None
bot = None
dp = None

async def start_bot():
    global bot, dp
    if not BOT_TOKEN:
        return
    bot = Bot(BOT_TOKEN)
    dp = Dispatcher()

    @dp.message(CommandStart())
    async def start(message: Message):
        with db() as conn:
            conn.execute(
                "INSERT OR IGNORE INTO users(user_id,username,first_name) VALUES(?,?,?)",
                (message.from_user.id, message.from_user.username, message.from_user.first_name),
            )
            user = conn.execute("SELECT is_banned FROM users WHERE user_id=?", (message.from_user.id,)).fetchone()
            conn.commit()
        if user and user["is_banned"]:
            await message.answer("You are blocked from using this bot.")
            return
        await message.answer(
            "✅ Bot is online.\n\nCommands:\n/stats – your points\n/bonus – daily bonus\n/redeem CODE – redeem a gift card"
        )

    @dp.message(Command("stats"))
    async def stats(message: Message):
        with db() as conn:
            user = conn.execute("SELECT points,total_processes FROM users WHERE user_id=?", (message.from_user.id,)).fetchone()
        if not user:
            await message.answer("Send /start first.")
            return
        await message.answer(f"Points: {user['points']}\nRuns: {user['total_processes']}")

    @dp.message(Command("bonus"))
    async def bonus(message: Message):
        today = datetime.now().strftime("%Y-%m-%d")
        with db() as conn:
            user = conn.execute("SELECT last_bonus_date FROM users WHERE user_id=?", (message.from_user.id,)).fetchone()
            if not user:
                conn.execute("INSERT OR IGNORE INTO users(user_id,username,first_name) VALUES(?,?,?)",
                             (message.from_user.id, message.from_user.username, message.from_user.first_name))
                user = conn.execute("SELECT last_bonus_date FROM users WHERE user_id=?", (message.from_user.id,)).fetchone()
            if user["last_bonus_date"] == today:
                await message.answer("Daily bonus already claimed.")
                return
            conn.execute("UPDATE users SET points=points+2,last_bonus_date=? WHERE user_id=?", (today, message.from_user.id))
            conn.commit()
        await message.answer("🎁 You received 2 points.")

    @dp.message(Command("redeem"))
    async def redeem(message: Message):
        parts = (message.text or "").split(maxsplit=1)
        if len(parts) != 2:
            await message.answer("Usage: /redeem CODE")
            return
        code = parts[1].strip().upper()
        with db() as conn:
            conn.execute("INSERT OR IGNORE INTO users(user_id,username,first_name) VALUES(?,?,?)",
                         (message.from_user.id, message.from_user.username, message.from_user.first_name))
            card = conn.execute("SELECT * FROM giftcards WHERE code=?", (code,)).fetchone()
            already = conn.execute("SELECT 1 FROM redemptions WHERE code=? AND user_id=?",
                                   (code, message.from_user.id)).fetchone()
            if not card:
                await message.answer("Invalid gift card.")
                return
            if already:
                await message.answer("You already used this card.")
                return
            if card["current_uses"] >= card["max_uses"]:
                await message.answer("This card has reached its usage limit.")
                return
            conn.execute("INSERT INTO redemptions(code,user_id) VALUES(?,?)", (code, message.from_user.id))
            conn.execute("UPDATE giftcards SET current_uses=current_uses+1 WHERE code=?", (code,))
            conn.execute("UPDATE users SET points=points+? WHERE user_id=?", (card["points"], message.from_user.id))
            conn.commit()
        await message.answer(f"✅ Added {card['points']} points.")

    await dp.start_polling(bot)

@asynccontextmanager
async def lifespan(app: FastAPI):
    global bot_task
    init_db()
    if BOT_TOKEN:
        bot_task = asyncio.create_task(start_bot())
    yield
    if bot_task:
        bot_task.cancel()
    if bot:
        await bot.session.close()

app = FastAPI(lifespan=lifespan)
app.add_middleware(SessionMiddleware, secret_key=WEB_SECRET_KEY, https_only=False)

@app.get("/health")
async def health():
    return {"status": "ok", "bot_configured": bool(BOT_TOKEN)}

@app.get("/login", response_class=HTMLResponse)
async def login_page(request: Request):
    body = """
    <div class="card" style="max-width:420px;margin:45px auto">
      <h1>Admin login</h1><p class="muted">Enter your website password.</p>
      <form method="post"><input type="password" name="password" required>
      <button>Open dashboard</button></form>
    </div>"""
    return html_page("Login", body)

@app.post("/login")
async def login(request: Request, password: str = Form(...)):
    if not ADMIN_PASSWORD:
        return HTMLResponse(html_page("Error", "<div class='msg'>WEB_ADMIN_PASSWORD is missing.</div>"), 500)
    if secrets.compare_digest(password, ADMIN_PASSWORD):
        request.session["logged_in"] = True
        return RedirectResponse("/", status_code=303)
    return HTMLResponse(html_page("Login", "<div class='msg'>Wrong password.</div><a href='/login'>Try again</a>"), 401)

@app.get("/logout")
async def logout(request: Request):
    request.session.clear()
    return RedirectResponse("/login", status_code=303)

@app.get("/", response_class=HTMLResponse)
async def dashboard(request: Request):
    if not require_login(request): return RedirectResponse("/login")
    with db() as conn:
        values = {
            "Users": conn.execute("SELECT COUNT(*) FROM users").fetchone()[0],
            "Gift cards": conn.execute("SELECT COUNT(*) FROM giftcards").fetchone()[0],
            "Channels": conn.execute("SELECT COUNT(*) FROM channels").fetchone()[0],
            "Banned": conn.execute("SELECT COUNT(*) FROM users WHERE is_banned=1").fetchone()[0],
        }
        recent = conn.execute("SELECT user_id,first_name,username,points,joined_at FROM users ORDER BY joined_at DESC LIMIT 10").fetchall()
    cards = "".join(f"<div class='card'><div class='muted'>{k}</div><div class='big'>{v}</div></div>" for k,v in values.items())
    rows = "".join(f"<tr><td>{r['user_id']}</td><td>{r['first_name'] or ''}</td><td>{r['username'] or ''}</td><td>{r['points']}</td></tr>" for r in recent)
    body = f"<h1>Dashboard</h1><div class='grid'>{cards}</div><h2>Recent users</h2><div class='scroll'><table><tr><th>ID</th><th>Name</th><th>Username</th><th>Points</th></tr>{rows}</table></div>"
    return html_page("Dashboard", body, True)

@app.get("/users", response_class=HTMLResponse)
async def users(request: Request):
    if not require_login(request): return RedirectResponse("/login")
    with db() as conn:
        records = conn.execute("SELECT * FROM users ORDER BY joined_at DESC LIMIT 300").fetchall()
    rows = "".join(
        f"<tr><td>{r['user_id']}</td><td>{r['first_name'] or ''}</td><td>{r['points']}</td>"
        f"<td>{'Yes' if r['is_banned'] else 'No'}</td><td>"
        f"<form method='post' action='/users/{r['user_id']}/points'><input name='amount' type='number' placeholder='+/- points'><button>Update</button></form>"
        f"<form method='post' action='/users/{r['user_id']}/ban'><button class='danger'>{'Unban' if r['is_banned'] else 'Ban'}</button></form>"
        f"</td></tr>" for r in records
    )
    return html_page("Users", f"<h1>Users</h1><div class='scroll'><table><tr><th>ID</th><th>Name</th><th>Points</th><th>Banned</th><th>Actions</th></tr>{rows}</table></div>", True)

@app.post("/users/{user_id}/points")
async def update_points(request: Request, user_id: int, amount: int = Form(...)):
    if not require_login(request): return RedirectResponse("/login")
    with db() as conn:
        conn.execute("UPDATE users SET points=points+? WHERE user_id=?", (amount, user_id)); conn.commit()
    return RedirectResponse("/users", status_code=303)

@app.post("/users/{user_id}/ban")
async def toggle_ban(request: Request, user_id: int):
    if not require_login(request): return RedirectResponse("/login")
    with db() as conn:
        conn.execute("UPDATE users SET is_banned=CASE WHEN is_banned=1 THEN 0 ELSE 1 END WHERE user_id=?", (user_id,)); conn.commit()
    return RedirectResponse("/users", status_code=303)

@app.get("/giftcards", response_class=HTMLResponse)
async def giftcards(request: Request):
    if not require_login(request): return RedirectResponse("/login")
    with db() as conn:
        cards = conn.execute("SELECT * FROM giftcards ORDER BY created_at DESC").fetchall()
    rows = "".join(f"<tr><td>{r['code']}</td><td>{r['points']}</td><td>{r['current_uses']}/{r['max_uses']}</td><td>{r['created_at']}</td></tr>" for r in cards)
    body = f"""<h1>Gift cards</h1><div class='card'><form method='post'>
    <div class='row'><input name='points' type='number' min='1' placeholder='Points' required>
    <input name='max_uses' type='number' min='1' placeholder='Maximum uses' required></div>
    <button>Create gift card</button></form></div><h2>Existing cards</h2>
    <div class='scroll'><table><tr><th>Code</th><th>Points</th><th>Uses</th><th>Created</th></tr>{rows}</table></div>"""
    return html_page("Gift cards", body, True)

@app.post("/giftcards")
async def create_card(request: Request, points: int = Form(...), max_uses: int = Form(...)):
    if not require_login(request): return RedirectResponse("/login")
    code = "".join(random.choices(string.ascii_uppercase + string.digits, k=12))
    with db() as conn:
        conn.execute("INSERT INTO giftcards(code,points,max_uses,created_by) VALUES(?,?,?,0)", (code, points, max_uses)); conn.commit()
    return RedirectResponse("/giftcards", status_code=303)

@app.get("/channels", response_class=HTMLResponse)
async def channels(request: Request):
    if not require_login(request): return RedirectResponse("/login")
    with db() as conn:
        items = conn.execute("SELECT * FROM channels ORDER BY added_at DESC").fetchall()
    rows = "".join(f"<tr><td>{r['channel_id']}</td><td>{r['title']}</td><td>{r['invite_link']}</td></tr>" for r in items)
    body = f"""<h1>Channels</h1><div class='card'><form method='post'>
    <input name='channel_id' type='number' placeholder='Telegram channel ID' required>
    <input name='title' placeholder='Channel title' required><input name='invite_link' placeholder='https://t.me/...' required>
    <button>Save channel</button></form></div><h2>Saved channels</h2>
    <div class='scroll'><table><tr><th>ID</th><th>Title</th><th>Link</th></tr>{rows}</table></div>"""
    return html_page("Channels", body, True)

@app.post("/channels")
async def save_channel(request: Request, channel_id: int = Form(...), title: str = Form(...), invite_link: str = Form(...)):
    if not require_login(request): return RedirectResponse("/login")
    with db() as conn:
        conn.execute("""INSERT INTO channels(channel_id,title,invite_link) VALUES(?,?,?)
        ON CONFLICT(channel_id) DO UPDATE SET title=excluded.title,invite_link=excluded.invite_link""",
        (channel_id, title, invite_link)); conn.commit()
    return RedirectResponse("/channels", status_code=303)

@app.get("/settings", response_class=HTMLResponse)
async def settings(request: Request):
    if not require_login(request): return RedirectResponse("/login")
    with db() as conn:
        row = conn.execute("SELECT value FROM bot_settings WHERE key='maintenance'").fetchone()
    enabled = row and row["value"] == "true"
    body = f"""<h1>Settings</h1><div class='card'><h2>Bot status</h2>
    <p>Maintenance mode: <strong>{'ON' if enabled else 'OFF'}</strong></p>
    <form method='post'><button class='{'ok' if enabled else 'danger'}'>{'Turn maintenance OFF' if enabled else 'Turn maintenance ON'}</button></form>
    <p class='muted'>Bot token configured: {'Yes' if BOT_TOKEN else 'No'}</p></div>"""
    return html_page("Settings", body, True)

@app.post("/settings")
async def toggle_maintenance(request: Request):
    if not require_login(request): return RedirectResponse("/login")
    with db() as conn:
        row = conn.execute("SELECT value FROM bot_settings WHERE key='maintenance'").fetchone()
        new = "false" if row and row["value"] == "true" else "true"
        conn.execute("INSERT INTO bot_settings(key,value) VALUES('maintenance',?) ON CONFLICT(key) DO UPDATE SET value=excluded.value", (new,))
        conn.commit()
    return RedirectResponse("/settings", status_code=303)

if __name__ == "__main__":
    uvicorn.run("app:app", host="0.0.0.0", port=PORT)
