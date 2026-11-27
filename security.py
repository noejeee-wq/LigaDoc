"""Сеансы входа и второй фактор (с 0.15.0).

- список своих сеансов (где и когда входили), выход с выбранного устройства или со всех других;
- второй фактор по одноразовым кодам из приложения (Яндекс Ключ, Google Authenticator и др., RFC 6238);
- в production панель администратора открывается только с включённым вторым фактором (ADMIN_2FA)."""
import base64
import hashlib
import hmac
import secrets
import struct
import time
from urllib.parse import quote

from aiohttp import web

import db
from auth import COOKIE, ApiError, body, check_password, limit, require_login
from config import config

routes = web.RouteTableDef()
STEP = 30


async def migrate(conn):
    cols = {r[1] for r in await (await conn.execute("PRAGMA table_info(users)")).fetchall()}
    for col in ("totp_secret TEXT", "totp_pending TEXT", "totp_last INTEGER"):
        if col.split()[0] not in cols:
            await conn.execute(f"ALTER TABLE users ADD COLUMN {col}")
    cols = {r[1] for r in await (await conn.execute("PRAGMA table_info(tokens)")).fetchall()}
    for col in ("created_at INTEGER", "last_seen INTEGER", "ua TEXT"):
        if col.split()[0] not in cols:
            await conn.execute(f"ALTER TABLE tokens ADD COLUMN {col}")
    await conn.commit()


# ---------------------------------------------------------------- одноразовые коды (TOTP)
def new_secret() -> str:
    return base64.b32encode(secrets.token_bytes(20)).decode().rstrip("=")


def code_at(secret: str, step: int) -> str:
    key = base64.b32decode(secret + "=" * (-len(secret) % 8))
    digest = hmac.new(key, struct.pack(">Q", step), hashlib.sha1).digest()
    offset = digest[-1] & 0x0F
    value = struct.unpack(">I", digest[offset:offset + 4])[0] & 0x7FFFFFFF
    return f"{value % 1_000_000:06d}"


def match(secret: str, code: str, last: int | None = None, now: float | None = None) -> int | None:
    """Номер шага, если код верен (допуск ±30 секунд на расхождение часов). Повтор уже принятого кода не проходит."""
    code = "".join(ch for ch in str(code or "") if ch.isdigit())
    if len(code) != 6:
        return None
    current = int((now if now is not None else time.time()) // STEP)
    for step in (current, current - 1, current + 1):
        if (last is None or step > last) and hmac.compare_digest(code_at(secret, step), code):
            return step
    return None


async def check_code(user, code) -> bool:
    step = match(user["totp_secret"], code, user["totp_last"])
    if step is None:
        return False
    await db.execute("UPDATE users SET totp_last=? WHERE id=?", (step, user["id"]))
    return True


def admin_needs_2fa(user) -> bool:
    return bool(config.admin_2fa and user and user["role"] == "admin" and not user["totp_secret"])


def otpauth(user, secret: str) -> str:
    issuer = "Лига-Документы"
    return (f"otpauth://totp/{quote(issuer)}:{quote(user['email'])}?secret={secret}"
            f"&issuer={quote(issuer)}&algorithm=SHA1&digits=6&period={STEP}")


@routes.post("/api/me/2fa/setup")
async def setup(request: web.Request):
    u = require_login(request)
    if u["totp_secret"]:
        raise ApiError("Второй фактор уже включён.", 409)
    secret = new_secret()
    await db.execute("UPDATE users SET totp_pending=? WHERE id=?", (secret, u["id"]))
    return web.json_response({"secret": secret, "uri": otpauth(u, secret)})


@routes.post("/api/me/2fa/enable")
async def enable(request: web.Request):
    u = require_login(request)
    limit(f"2fa:{u['id']}", 10, 900)
    b = await body(request)
    if not u["totp_pending"] or match(u["totp_pending"], b.get("code")) is None:
        raise ApiError("Код не подошёл. Проверьте время на телефоне и введите новый код.", 400, fields={"code": "Код не подошёл."})
    await db.execute("UPDATE users SET totp_secret=totp_pending, totp_pending=NULL, totp_last=NULL WHERE id=?", (u["id"],))
    # Другие сеансы входили без второго фактора: закрываем их
    await db.execute("DELETE FROM tokens WHERE user_id=? AND kind='session' AND token<>?", (u["id"], request.cookies.get(COOKIE, "")))
    return web.json_response({"ok": True})


@routes.post("/api/me/2fa/disable")
async def disable(request: web.Request):
    u = require_login(request)
    limit(f"2fa:{u['id']}", 10, 900)
    b = await body(request)
    if not u["totp_secret"]:
        return web.json_response({"ok": True})
    if not check_password(b.get("password") or "", u["pass_hash"]) or not await check_code(u, b.get("code")):
        raise ApiError("Неверный пароль или код.", 403)
    if admin_needs_2fa(dict(u) | {"totp_secret": None}):
        raise ApiError("Администратору второй фактор отключать нельзя.", 409)
    await db.execute("UPDATE users SET totp_secret=NULL, totp_pending=NULL, totp_last=NULL WHERE id=?", (u["id"],))
    return web.json_response({"ok": True})


# ---------------------------------------------------------------- сеансы
def session_id(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()[:16]


def device_name(ua: str | None) -> str:
    ua = ua or ""
    os_ = next((n for k, n in (("Windows", "Windows"), ("Android", "Android"), ("iPhone", "iPhone"), ("iPad", "iPad"),
                                ("Mac OS", "macOS"), ("Linux", "Linux")) if k in ua), "")
    br = next((n for k, n in (("YaBrowser", "Яндекс Браузер"), ("Edg/", "Edge"), ("OPR/", "Opera"), ("Firefox", "Firefox"),
                               ("Chrome", "Chrome"), ("Safari", "Safari")) if k in ua), "")
    return " · ".join(x for x in (br, os_) if x) or "Неизвестное устройство"


@routes.get("/api/me/sessions")
async def sessions(request: web.Request):
    u = require_login(request, confirmed=False)
    current = request.cookies.get(COOKIE, "")
    rows = await db.all_("SELECT token, created_at, last_seen, ua FROM tokens WHERE user_id=? AND kind='session' AND expires_at>? "
                         "ORDER BY COALESCE(last_seen, created_at) DESC", (u["id"], db.now()))
    return web.json_response({
        "sessions": [{"id": session_id(r["token"]), "device": device_name(r["ua"]), "created": r["created_at"],
                      "last_seen": r["last_seen"] or r["created_at"], "current": secrets.compare_digest(r["token"], current)}
                     for r in rows],
        "totp": bool(u["totp_secret"]), "admin_needs_2fa": admin_needs_2fa(u)})


@routes.post("/api/me/sessions/logout")
async def logout_sessions(request: web.Request):
    """{"id": "…"} — выйти на одном устройстве, {"others": true} — на всех, кроме этого."""
    u = require_login(request, confirmed=False)
    b = await body(request)
    current = request.cookies.get(COOKIE, "")
    rows = await db.all_("SELECT token FROM tokens WHERE user_id=? AND kind='session'", (u["id"],))
    drop = [r["token"] for r in rows if r["token"] != current and (b.get("others") is True or session_id(r["token"]) == b.get("id"))]
    for token in drop:
        await db.execute("DELETE FROM tokens WHERE token=?", (token,))
    return web.json_response({"ok": True, "closed": len(drop)})
