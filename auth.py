"""Вход по почте и паролю: хеши паролей, сессии в cookie, ограничения частоты, защита от CSRF."""

import base64
import hashlib
import hmac
import json
import re
import secrets
import time
from collections import defaultdict, deque

from aiohttp import web

import db
from config import config

COOKIE = "metida_session"
SESSION_TTL = 14 * 24 * 3600
CONFIRM_TTL = 48 * 3600
RESET_TTL = 2 * 3600
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]{2,}$")

# scrypt из стандартной библиотеки: стойкий к перебору и без внешних зависимостей
_N, _R, _P = 2**14, 8, 1


def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    dk = hashlib.scrypt(password.encode(), salt=salt, n=_N, r=_R, p=_P, dklen=32)
    return f"scrypt${_N}${_R}${_P}$" + base64.b64encode(salt).decode() + "$" + base64.b64encode(dk).decode()


def check_password(password: str, stored: str) -> bool:
    try:
        _, n, r, p, salt, dk = stored.split("$")
        got = hashlib.scrypt(password.encode(), salt=base64.b64decode(salt), n=int(n), r=int(r), p=int(p), dklen=32)
        return hmac.compare_digest(got, base64.b64decode(dk))
    except (ValueError, TypeError):
        return False


def password_problem(password: str) -> str | None:
    if len(password) < 8:
        return "Пароль должен быть не короче 8 символов."
    if len(password) > 128:
        return "Слишком длинный пароль."
    if password.isdigit() or password.isalpha():
        return "Добавьте в пароль и буквы, и цифры."
    return None


def clean_email(raw: str) -> str | None:
    email = (raw or "").strip().lower()
    return email if EMAIL_RE.match(email) and len(email) <= 120 else None


def clean_phone(raw: str) -> str | None:
    digits = re.sub(r"\D", "", raw or "")
    if len(digits) < 10 or len(digits) > 15:
        return None
    if len(digits) == 11 and digits[0] == "8":
        digits = "7" + digits[1:]
    if len(digits) == 10:
        digits = "7" + digits
    return "+" + digits


# ---------- ответы ----------

def bad(message: str, status: int = 400, **extra):
    return web.json_response({"error": message, **extra}, status=status)


class ApiError(Exception):
    """Ошибка для пользователя, бросается из любой глубины и превращается в JSON в middleware."""

    def __init__(self, message: str, status: int = 400, **extra):
        super().__init__(message)
        self.message, self.status, self.extra = message, status, extra


async def body(request: web.Request) -> dict:
    maximum = 6 * 1024 * 1024 if request.path in ('/api/lawyer/photo', '/api/ai/extract') else 1024 * 1024 if request.path in ('/api/ai/run', '/api/ai/export') else 64 * 1024
    if request.content_length and request.content_length > maximum:
        raise ApiError('Слишком большой запрос.', 413)
    try:
        raw = await request.read()
        if len(raw) > maximum:
            raise ApiError('Слишком большой запрос.', 413)
        data = json.loads(raw)
    except (json.JSONDecodeError, UnicodeDecodeError):
        raise ApiError("Неверный формат запроса.")
    if not isinstance(data, dict):
        raise ApiError("Неверный формат запроса.")
    return data


# ---------- сессии ----------

async def start_session(response: web.StreamResponse, user_id: int) -> None:
    token = await db.new_token(user_id, "session", SESSION_TTL)
    response.set_cookie(COOKIE, token, max_age=SESSION_TTL, httponly=True, samesite="Lax",
                        secure=config.cookie_secure, path="/")


async def end_session(request: web.Request, response: web.StreamResponse) -> None:
    token = request.cookies.get(COOKIE)
    if token:
        await db.execute("DELETE FROM tokens WHERE token=? AND kind='session'", (token,))
    response.del_cookie(COOKIE, path="/")


async def load_user(request: web.Request):
    token = request.cookies.get(COOKIE)
    if not token:
        return None
    row = await db.use_token(token, "session", consume=False)
    if not row:
        return None
    # Для списка сеансов: когда и с какого браузера заходили. Пишем не чаще раза в 5 минут.
    now = db.now()
    if not row["last_seen"] or row["last_seen"] < now - 300:
        await db.execute("UPDATE tokens SET last_seen=?, ua=COALESCE(ua, ?) WHERE token=?",
                         (now, (request.headers.get("User-Agent") or "")[:300], token))
    user = await db.user_by_id(row["user_id"])
    if not user or user["blocked"]:
        return None
    return user


def user(request: web.Request):
    return request.get("user")


def require_login(request: web.Request, confirmed: bool = True):
    u = user(request)
    if not u:
        raise ApiError("Войдите или зарегистрируйтесь.", 401, need="login")
    if confirmed and not u["confirmed_at"]:
        raise ApiError("Подтвердите почту: мы отправили ссылку на " + u["email"] + ".", 403, need="confirm")
    return u


def require_role(request: web.Request, role: str):
    u = require_login(request)
    if u["role"] != role and u["role"] != "admin":
        raise ApiError("Недостаточно прав.", 403)
    if role == "admin" and config.admin_2fa and not u["totp_secret"]:
        raise ApiError("Включите второй фактор входа: без него панель администратора закрыта.", 403, need="2fa")
    return u


def client_ip(request: web.Request) -> str:
    # За nginx настоящий адрес приходит в X-Real-IP; верим ему только от локального прокси
    if request.remote in config.trusted_proxies.split(','):
        candidate = request.headers.get("X-Real-IP") or request.remote
        import ipaddress
        try:
            return str(ipaddress.ip_address(candidate))
        except ValueError:
            return request.remote
    return request.remote or "-"


# ---------- ограничение частоты ----------

class RateLimit:
    def __init__(self):
        self.hits: dict[str, deque] = defaultdict(deque)

    def allow(self, key: str, limit: int, window: int) -> bool:
        now = time.time()
        q = self.hits[key]
        while q and now - q[0] > window:
            q.popleft()
        if len(q) >= limit:
            return False
        q.append(now)
        return True

    def reset(self):
        self.hits.clear()


limits = RateLimit()


def limit(key: str, n: int, window: int, message: str = "Слишком много попыток. Повторите позже."):
    if not limits.allow(key, n, window):
        raise ApiError(message, 429)


# ---------- middleware ----------

@web.middleware
async def middleware(request: web.Request, handler):
    def rejected(message, status):
        if request.path in ("/api/v1/devices/authorize", "/api/v1/devices/token"):
            payload = {"error": "invalid_request"}
        elif request.path.startswith("/api/v1/"):
            payload = {"error": {"code": "invalid", "message": message}}
        else:
            payload = {"error": message}
        return web.json_response(payload, status=status, headers={
            "Cache-Control": "no-store", "X-Content-Type-Options": "nosniff",
            "Referrer-Policy": "same-origin", "X-Frame-Options": "DENY",
            "Permissions-Policy": "camera=(), microphone=(), geolocation=(self)",
            "Content-Security-Policy": "default-src 'self'; script-src 'self'; "
            "style-src 'self' 'unsafe-inline'; img-src 'self' data: blob: https:; "
            "font-src 'self' data:; connect-src 'self' https:; worker-src 'self' blob:; "
            "manifest-src 'self'; base-uri 'self'; form-action 'self'; "
            "frame-ancestors 'none'; object-src 'none'"})

    if request.method == "POST" and request.path.startswith("/api/"):
        # Защита от CSRF: браузер не отправит JSON на чужой сайт без предварительного
        # согласования (CORS), а Origin, если есть, должен совпадать с нашим адресом.
        oauth = request.path in ("/api/v1/devices/authorize", "/api/v1/devices/token")
        # пакет обновления программы загружается как есть (application/octet-stream), см. releases.py
        upload = request.path == "/api/admin/releases/upload" and request.content_type == "application/octet-stream"
        if request.content_type != "application/json" and not oauth and not upload:
            return rejected("Неверный формат запроса.", 415)
        origin = request.headers.get("Origin")
        if origin and origin.rstrip("/") not in _allowed_origins(request):
            return rejected("Запрос с чужого сайта отклонён.", 403)
    request["user"] = await load_user(request)
    try:
        resp = await handler(request)
    except ApiError as e:
        resp = bad(e.message, e.status, **e.extra)
    if request.path.startswith("/api/"):
        resp.headers["Cache-Control"] = "no-store"
    resp.headers.setdefault("X-Content-Type-Options", "nosniff")
    resp.headers.setdefault("Referrer-Policy", "same-origin")
    resp.headers.setdefault("X-Frame-Options", "DENY")
    resp.headers.setdefault("Permissions-Policy", "camera=(), microphone=(), geolocation=(self)")
    # Test checkout renders a self-contained demo page with inline CSS/JS. It is disabled in
    # production; keep the stricter policy on the actual site and all production responses.
    if not request.path.startswith("/billing/test/"):
        resp.headers.setdefault(
            "Content-Security-Policy",
            "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
            "img-src 'self' data: blob: https:; font-src 'self' data:; "
            "connect-src 'self' https:; worker-src 'self' blob:; manifest-src 'self'; "
            "base-uri 'self'; form-action 'self'; frame-ancestors 'none'; object-src 'none'",
        )
    return resp


def _allowed_origins(request: web.Request) -> set[str]:
    return {config.site_url, f"{request.scheme}://{request.host}"}
