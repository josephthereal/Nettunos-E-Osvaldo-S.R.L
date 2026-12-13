"""Gestionale web N&O S.R.L.: dashboard contabile in sola lettura, collegata al database del bot."""
import csv
import datetime
import hashlib
import hmac
import io
import os
import re
import secrets
import time
from html import escape as html_escape
from pathlib import Path
from urllib.parse import urlencode

import aiohttp
import discord
from aiohttp import web

from Config import ATTIVITA, ROLE_ACCESSO_WEB, SERVER_MAIN_ID

BASE = Path(__file__).parent
COOKIE = "no_session"
OAUTH_COOKIE = "no_oauth"
RECHECK_SECONDS = 600
DISCORD_API = "https://discord.com/api/v10"
SESSION_TTL = 12 * 3600
MAX_FAILS, FAIL_WINDOW = 5, 600
DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")

SECURITY_HEADERS = {
    "Content-Security-Policy": (
        "default-src 'self'; img-src 'self' data: https://cdn.discordapp.com; style-src 'self'; script-src 'self'; "
        "frame-ancestors 'none'; base-uri 'none'; form-action 'self'"
    ),
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "no-referrer",
    "Cache-Control": "no-store",
}


class Auth:
    def __init__(self, password: str, secure_cookie: bool):
        self.password = password.encode() if password else None
        self.secure = secure_cookie
        self.sessions: dict[str, dict] = {}
        self.fails: dict[str, list[float]] = {}

    def create_session(self, **info) -> str:
        now = time.time()
        for token in [t for t, v in self.sessions.items() if v["exp"] < now]:
            del self.sessions[token]
        token = secrets.token_urlsafe(32)
        self.sessions[token] = {"exp": now + SESSION_TTL, "checked": now, **info}
        return token

    def get_session(self, token: str | None):
        session = self.sessions.get(token or "")
        if session and session["exp"] > time.time():
            return session
        self.sessions.pop(token or "", None)
        return None

    def check_password(self, attempt: str) -> bool:
        return bool(self.password) and hmac.compare_digest(
            hashlib.sha256(attempt.encode()).digest(), hashlib.sha256(self.password).digest()
        )

    def locked(self, ip: str) -> bool:
        now = time.time()
        recent = [t for t in self.fails.get(ip, []) if now - t < FAIL_WINDOW]
        self.fails[ip] = recent
        return len(recent) >= MAX_FAILS

    def register_fail(self, ip: str):
        self.fails.setdefault(ip, []).append(time.time())


async def has_access(bot, user_id: int):
    """True se l'utente è nel server principale col ruolo richiesto; False se no; None se non verificabile."""
    guild = bot.get_guild(SERVER_MAIN_ID)
    if guild is None:
        return None
    try:
        member = await guild.fetch_member(user_id)
    except discord.NotFound:
        return False
    except discord.HTTPException:
        return None
    return any(role.id == ROLE_ACCESSO_WEB for role in member.roles)


async def discord_identify(app: web.Application, code: str):
    """Scambia il codice OAuth2 con l'identità Discord dell'utente (scope: identify)."""
    cfg = app["oauth"]
    async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=15)) as http:
        async with http.post(f"{DISCORD_API}/oauth2/token", data={
            "client_id": cfg["client_id"], "client_secret": cfg["client_secret"],
            "grant_type": "authorization_code", "code": code, "redirect_uri": cfg["redirect_uri"],
        }) as res:
            if res.status != 200:
                return None
            token = (await res.json()).get("access_token")
        async with http.get(f"{DISCORD_API}/users/@me",
                            headers={"Authorization": f"Bearer {token}"}) as res:
            if res.status != 200:
                return None
            user = await res.json()
    uid = int(user["id"])
    avatar = (f"https://cdn.discordapp.com/avatars/{uid}/{user['avatar']}.png?size=128"
              if user.get("avatar") else f"https://cdn.discordapp.com/embed/avatars/{(uid >> 22) % 6}.png")
    return {"id": uid, "name": user.get("global_name") or user["username"],
            "username": user["username"], "avatar": avatar}


def page(name: str, **replace) -> web.Response:
    html = (BASE / "templates" / name).read_text(encoding="utf-8")
    for key, value in replace.items():
        html = html.replace("{{" + key + "}}", value)
    return web.Response(text=html, content_type="text/html")


@web.middleware
async def security(request: web.Request, handler):
    app = request.app
    auth: Auth = app["auth"]
    public = request.path == "/health" or request.path.startswith(("/login", "/auth/", "/static/"))
    session = auth.get_session(request.cookies.get(COOKIE))
    if session and session.get("uid") and time.time() - session["checked"] > RECHECK_SECONDS:
        allowed = await has_access(app["bot"], session["uid"])
        if allowed is False:
            auth.sessions.pop(request.cookies.get(COOKIE), None)
            session = None
        elif allowed:
            session["checked"] = time.time()
    request["session"] = session
    if not public and not session:
        if request.path.startswith("/api/"):
            return web.json_response({"error": "non autorizzato"}, status=401)
        raise web.HTTPSeeOther("/login")
    try:
        response = await handler(request)
    except web.HTTPException as exc:
        response = exc
    if request.path.startswith("/static/img/"):
        response.headers.setdefault("Cache-Control", "public, max-age=86400")
    for key, value in SECURITY_HEADERS.items():
        response.headers.setdefault(key, value)
    if isinstance(response, web.HTTPException):
        raise response
    return response


def login_view(request: web.Request, error: str = ""):
    app = request.app
    blocks = ""
    if app["oauth"]:
        blocks += '<a class="btn btn-discord btn-block" href="/auth/discord">Accedi con Discord</a>'
        blocks += '<p class="muted login-hint">Serve il ruolo autorizzato nel server N&amp;O.</p>'
    if app["auth"].password:
        blocks += (
            '<form method="post" action="/login" autocomplete="off">'
            '<label for="password">Password</label>'
            '<input id="password" name="password" type="password" required>'
            '<button class="btn btn-block" type="submit">Accedi con password</button></form>'
        )
    return page("login.html", ERROR=html_escape(error), BLOCKS=blocks)


async def login_page(request: web.Request):
    return login_view(request)


async def login_submit(request: web.Request):
    auth: Auth = request.app["auth"]
    ip = request.remote or "?"
    if not auth.password:
        raise web.HTTPSeeOther("/login")
    if auth.locked(ip):
        return login_view(request, "Troppi tentativi. Riprova tra qualche minuto.")
    data = await request.post()
    if not auth.check_password(str(data.get("password", ""))):
        auth.register_fail(ip)
        return login_view(request, "Password non corretta.")
    start_session(auth, "Accesso con password", None, username="password")


def start_session(auth: Auth, name: str, uid, **extra):
    response = web.HTTPSeeOther("/")
    token = auth.create_session(name=name, uid=uid, **extra)
    response.set_cookie(COOKIE, token, max_age=SESSION_TTL, httponly=True,
                        samesite="Lax", secure=auth.secure, path="/")
    response.del_cookie(OAUTH_COOKIE, path="/")
    raise response


async def oauth_start(request: web.Request):
    cfg = request.app["oauth"]
    if not cfg:
        raise web.HTTPSeeOther("/login")
    state = secrets.token_urlsafe(24)
    query = urlencode({"client_id": cfg["client_id"], "redirect_uri": cfg["redirect_uri"],
                       "response_type": "code", "scope": "identify", "state": state,
                       "prompt": "none"})
    response = web.HTTPFound(f"https://discord.com/oauth2/authorize?{query}")
    response.set_cookie(OAUTH_COOKIE, state, max_age=600, httponly=True, samesite="Lax",
                        secure=request.app["auth"].secure, path="/")
    raise response


async def oauth_callback(request: web.Request):
    app = request.app
    if not app["oauth"]:
        raise web.HTTPSeeOther("/login")
    state, expected = request.query.get("state", ""), request.cookies.get(OAUTH_COOKIE, "")
    code = request.query.get("code", "")
    if not code or not expected or not hmac.compare_digest(state, expected):
        return login_view(request, "Accesso non riuscito o scaduto. Riprova.")
    try:
        user = await discord_identify(app, code)
    except aiohttp.ClientError:
        user = None
    if not user:
        return login_view(request, "Discord non ha confermato l'accesso. Riprova.")
    allowed = await has_access(app["bot"], user["id"])
    if allowed is None:
        return login_view(request, "Impossibile verificare il ruolo in questo momento. Riprova tra poco.")
    if not allowed:
        print(f"Gestionale web: accesso negato a {user['name']} ({user['id']})")
        return login_view(request, "Accesso negato: devi essere nel server N&O e avere il ruolo autorizzato.")
    start_session(app["auth"], user["name"], user["id"],
                  username=user["username"], avatar=user["avatar"])


async def logout(request: web.Request):
    request.app["auth"].sessions.pop(request.cookies.get(COOKIE, ""), None)
    response = web.HTTPSeeOther("/login")
    response.del_cookie(COOKIE, path="/")
    raise response


async def api_me(request: web.Request):
    session = request["session"]
    guild = request.app["bot"].get_guild(SERVER_MAIN_ID)
    role = guild.get_role(ROLE_ACCESSO_WEB) if guild else None
    return web.json_response({
        "name": session["name"], "username": session.get("username", ""),
        "avatar": session.get("avatar"), "discord": bool(session.get("uid")),
        "role": role.name if role and session.get("uid") else None,
        "expires": int(session["exp"]),
    })


async def index(request: web.Request):
    return page("index.html")


async def health(request: web.Request):
    """Controllo di salute per UptimeRobot: risponde sempre "ok", senza toccare il database."""
    return web.Response(text="ok", content_type="text/plain")


def activity_name(guild_id: int, fallback: str) -> str:
    return ATTIVITA.get(guild_id, fallback)


async def api_summary(request: web.Request):
    db = request.app["bot"].db
    rows = {r["guild_id"]: r for r in await db.fetch("""SELECT guild_id, COUNT(*) AS reports,
        SUM(revenue_cents)::BIGINT AS revenue,
        SUM(CASE WHEN tax_paid=1 THEN tax_cents ELSE 0 END)::BIGINT AS paid,
        SUM(CASE WHEN tax_paid=0 THEN tax_cents ELSE 0 END)::BIGINT AS due,
        to_char(MAX(created_at), 'YYYY-MM-DD HH24:MI:SS') AS last
        FROM reports GROUP BY guild_id""")}
    activities = []
    for guild_id, name in ATTIVITA.items():
        r = rows.get(guild_id)
        activities.append({
            "id": str(guild_id), "name": name,
            "reports": r["reports"] if r else 0, "revenue": (r["revenue"] or 0) if r else 0,
            "paid": (r["paid"] or 0) if r else 0, "due": (r["due"] or 0) if r else 0,
            "last": r["last"] if r else None,
        })
    monthly = [{"month": r["month"], "id": str(r["guild_id"]), "revenue": r["revenue"]}
               for r in await db.fetch("""SELECT to_char(created_at, 'YYYY-MM') AS month, guild_id,
        SUM(revenue_cents)::BIGINT AS revenue FROM reports GROUP BY month, guild_id ORDER BY month""")]
    daily = [{"day": r["day"], "revenue": r["revenue"], "tax": r["tax"]}
             for r in await db.fetch("""SELECT to_char(created_at, 'YYYY-MM-DD') AS day,
        SUM(revenue_cents)::BIGINT AS revenue, SUM(tax_cents)::BIGINT AS tax FROM reports
        WHERE created_at >= (now() AT TIME ZONE 'utc') - interval '30 days'
        GROUP BY day ORDER BY day""")]
    return web.json_response({"activities": activities, "monthly": monthly, "daily": daily})


def build_filters(query) -> tuple[str, list]:
    where, args = [], []
    activity = query.get("activity", "")
    if activity.isdigit() and int(activity) in ATTIVITA:
        args.append(int(activity))
        where.append(f"guild_id=${len(args)}")
    status = query.get("status", "")
    if status in ("paid", "due"):
        args.append(1 if status == "paid" else 0)
        where.append(f"tax_paid=${len(args)}")
    for key, op in (("from", ">="), ("to", "<=")):
        value = query.get(key, "")
        if DATE_RE.match(value):
            try:
                day = datetime.date.fromisoformat(value)
            except ValueError:
                continue
            args.append(day)
            where.append(f"created_at::date{op}${len(args)}")
    return (" WHERE " + " AND ".join(where)) if where else "", args


def user_label(bot, user_id: int) -> str:
    guild = bot.get_guild(SERVER_MAIN_ID)
    member = guild.get_member(user_id) if guild else None
    if member:
        return member.display_name
    user = bot.get_user(user_id)
    return user.display_name if user else str(user_id)


async def fetch_reports(request: web.Request, limit: int | None, offset: int = 0):
    bot = request.app["bot"]
    where, args = build_filters(request.query)
    sql = (f"SELECT id, guild_id, activity, revenue_cents, tax_cents, tax_paid, user_id, "
           f"to_char(created_at, 'YYYY-MM-DD HH24:MI:SS') AS created_at "
           f"FROM reports{where} ORDER BY id DESC")
    params = list(args)
    if limit is not None:
        sql += f" LIMIT ${len(params) + 1} OFFSET ${len(params) + 2}"
        params += [limit, offset]
    fetched = await bot.db.fetch(sql, *params)
    return [{
        "id": r["id"], "activity": activity_name(r["guild_id"], r["activity"]),
        "revenue": r["revenue_cents"], "tax": r["tax_cents"], "paid": bool(r["tax_paid"]),
        "user": user_label(bot, r["user_id"]), "created_at": r["created_at"],
    } for r in fetched], where, args


async def api_reports(request: web.Request):
    def num(key, default, low, high):
        try:
            return max(low, min(high, int(request.query.get(key, default))))
        except ValueError:
            return default
    limit, offset = num("limit", 25, 1, 100), num("offset", 0, 0, 10**9)
    rows, where, args = await fetch_reports(request, limit, offset)
    t = await request.app["bot"].db.fetchrow(
        f"""SELECT COUNT(*) AS n, SUM(revenue_cents)::BIGINT AS revenue,
        SUM(CASE WHEN tax_paid=1 THEN tax_cents ELSE 0 END)::BIGINT AS paid,
        SUM(CASE WHEN tax_paid=0 THEN tax_cents ELSE 0 END)::BIGINT AS due FROM reports{where}""", *args)
    return web.json_response({
        "rows": rows, "total": t["n"],
        "sums": {"revenue": t["revenue"] or 0, "paid": t["paid"] or 0, "due": t["due"] or 0},
    })


def safe_cell(value):
    text = str(value)
    return "'" + text if text[:1] in ("=", "+", "-", "@", "\t", "\r") else text


async def api_export(request: web.Request):
    rows, _, _ = await fetch_reports(request, None)
    buffer = io.StringIO()
    writer = csv.writer(buffer, delimiter=";")
    writer.writerow(["ID", "Data (UTC)", "Attivita", "Fatturato EUR", "Tassa 5% EUR", "Stato tassa", "Inserito da"])
    for r in rows:
        writer.writerow([r["id"], r["created_at"], safe_cell(r["activity"]),
                         f"{r['revenue'] / 100:.2f}".replace(".", ","),
                         f"{r['tax'] / 100:.2f}".replace(".", ","),
                         "Pagata" if r["paid"] else "Da pagare", safe_cell(r["user"])])
    return web.Response(
        body=("﻿" + buffer.getvalue()).encode("utf-8"), content_type="text/csv",
        headers={"Content-Disposition": 'attachment; filename="contabilita-no.csv"'})


async def start_web(bot):
    """Avvia il sito se è configurato un accesso (Discord OAuth2 e/o password)."""
    password = os.getenv("WEB_PASSWORD", "")
    client_id = os.getenv("DISCORD_CLIENT_ID") or str(getattr(bot, "application_id", "") or "")
    client_secret = os.getenv("DISCORD_CLIENT_SECRET", "")
    # Su Render la porta arriva da sola nella variabile PORT; in locale si usa 8080.
    host = "0.0.0.0"
    port = int(os.getenv("PORT", "8080"))
    base_url = (os.getenv("WEB_BASE_URL") or os.getenv("RENDER_EXTERNAL_URL")
                or f"http://localhost:{port}").rstrip("/")
    secure = base_url.startswith("https://") or os.getenv("WEB_HTTPS", "0") == "1"
    oauth = None
    if client_id and client_secret:
        oauth = {"client_id": client_id, "client_secret": client_secret,
                 "redirect_uri": f"{base_url}/auth/callback"}
    if password and len(password) < 8:
        print("Password web ignorata: servono almeno 8 caratteri.")
        password = ""
    if not oauth and not password:
        print("Gestionale web disattivato: imposta DISCORD_CLIENT_SECRET (accesso Discord) nel file .env.")
        return None
    app = web.Application(middlewares=[security])
    app["bot"], app["auth"], app["oauth"] = bot, Auth(password, secure), oauth
    app.add_routes([
        web.get("/", index), web.get("/health", health), web.get("/login", login_page), web.post("/login", login_submit),
        web.get("/auth/discord", oauth_start), web.get("/auth/callback", oauth_callback),
        web.post("/logout", logout), web.get("/api/me", api_me), web.get("/api/summary", api_summary),
        web.get("/api/reports", api_reports), web.get("/api/export.csv", api_export),
        web.static("/static", BASE / "static"),
    ])
    runner = web.AppRunner(app)
    await runner.setup()
    try:
        await web.TCPSite(runner, host, port).start()
    except OSError as error:
        print(f"Gestionale web non avviato su {host}:{port}: {error}")
        await runner.cleanup()
        return None
    print(f"Gestionale web attivo su {base_url}")
    if oauth:
        print(f"Discord OAuth2: aggiungi questo Redirect nel Developer Portal -> {oauth['redirect_uri']}")
    return runner
