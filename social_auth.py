"""Authorization-code login using Yandex ID and VK ID."""

import base64
import hashlib
import json
import os
import secrets
import time
from urllib.parse import urlencode

from aiohttp import ClientError, ClientSession, ClientTimeout, web

import db
from auth import ApiError, body, clean_email, client_ip, hash_password, limit, start_session
from config import config

routes = web.RouteTableDef()
VK = "https://id.vk.ru"
COOKIE = "liga_oauth"
TTL = 600


def providers():
    return {
        "yandex": bool(os.getenv("YANDEX_OAUTH_CLIENT_ID") and os.getenv("YANDEX_OAUTH_CLIENT_SECRET")),
        "vk": bool(os.getenv("VK_ID_CLIENT_ID")),
        "mail": bool(os.getenv("VK_ID_CLIENT_ID") and os.getenv("VK_ID_MAIL_ENABLED") == "1"),
    }


def client_id(provider):
    return os.getenv("YANDEX_OAUTH_CLIENT_ID" if provider == "yandex" else "VK_ID_CLIENT_ID")


def callback_url(provider):
    return f"{config.site_url}/auth/social/{provider}/callback"


@routes.post("/api/auth/social/{provider}")
async def start(request):
    provider = request.match_info["provider"]
    if not providers().get(provider):
        raise ApiError("Этот способ входа пока не подключён.", 503)
    limit("social:" + client_ip(request), 30, 900)
    data = await body(request)
    if data.get("agree") is not True:
        raise ApiError("Подтвердите согласие на обработку персональных данных.")
    mode = "register" if data.get("mode") == "register" else "login"
    state, binding, verifier = (secrets.token_urlsafe(32) for _ in range(3))
    expires = int(time.time()) + TTL
    async with db.transaction():
        await db.execute("DELETE FROM oauth_attempts WHERE expires_at <= ?", (int(time.time()),))
        await db.execute("INSERT INTO oauth_attempts VALUES (?,?,?,?,?,?)",
                         (state, binding, provider, verifier, mode, expires))
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip("=")
    params = dict(client_id=client_id(provider), response_type="code", redirect_uri=callback_url(provider),
                  state=state, code_challenge=challenge, code_challenge_method="S256")
    if provider == "yandex":
        url = "https://oauth.yandex.ru/authorize"
        params["scope"] = "login:email login:info"
    else:
        url = VK + "/authorize"
        params["scope"] = "email"
        if provider == "mail":
            params.update(provider="mail_ru", prompt="login")
    response = web.json_response({"url": url + "?" + urlencode(params)}, headers={"Cache-Control": "no-store"})
    response.set_cookie(COOKIE, binding, httponly=True, secure=config.site_url.startswith("https://"),
                        samesite="Lax", max_age=TTL, path="/auth/social/")
    return response


async def request_json(session, method, url, **kwargs):
    async with session.request(method, url, allow_redirects=False, **kwargs) as response:
        response.raise_for_status()
        result = await response.json(content_type=None)
    if not isinstance(result, dict) or result.get("error"):
        raise ValueError("Invalid OAuth response")
    return result


async def profile(provider, query, attempt):
    data = dict(grant_type="authorization_code", code=query["code"], client_id=client_id(provider),
                redirect_uri=callback_url(provider), code_verifier=attempt["verifier"])
    async with ClientSession(timeout=ClientTimeout(total=8)) as session:
        if provider == "yandex":
            data["client_secret"] = os.getenv("YANDEX_OAUTH_CLIENT_SECRET")
            token = await request_json(session, "POST", "https://oauth.yandex.ru/token", data=data)
            info = await request_json(session, "GET", "https://login.yandex.ru/info?format=json",
                                      headers={"Authorization": "OAuth " + token["access_token"]})
            if str(info.get("client_id")) != client_id(provider):
                raise ValueError("OAuth client mismatch")
            return info["id"], info.get("default_email"), info.get("real_name")
        data.update(device_id=query["device_id"], state=attempt["state"])
        token = await request_json(session, "POST", VK + "/oauth2/auth", data=data)
        if token.get("state") != attempt["state"]:
            raise ValueError("OAuth state mismatch")
        info = (await request_json(session, "POST", VK + "/oauth2/user_info",
                                   data={"client_id": client_id(provider), "access_token": token["access_token"]}))["user"]
        name = " ".join(info.get(key) or "" for key in ("first_name", "last_name")).strip()
        return info["user_id"], info.get("email"), name


async def account(provider, subject, address, name):
    from api import send_confirm

    if type(subject) not in (str, int) or not str(subject) or len(str(subject)) > 256:
        raise ValueError("Invalid OAuth subject")
    issuer = "yandex" if provider == "yandex" else "vk"
    async with db.transaction():
        link = await db.one("SELECT user_id FROM oauth_identities WHERE issuer=? AND subject=?",
                            (issuer, str(subject)))
        if link:
            user = await db.user_by_id(link["user_id"])
            if user["blocked"] or user["role"] != "client" or user["totp_secret"]:
                return None, "password"
            return user["id"], None
        email = clean_email(address) if isinstance(address, str) else None
        if not email:
            return None, "email"
        if await db.user_by_email(email):
            return None, "password"
        name = " ".join((name or "").split())[:60]
        uid = await db.create_user(email, hash_password(secrets.token_urlsafe(48)),
                                   name if len(name) >= 2 else "Пользователь", None, "client")
        await db.execute("INSERT INTO oauth_identities VALUES (?,?,?)", (issuer, str(subject), uid))
    await send_confirm(await db.user_by_id(uid))
    return uid, None


@routes.get("/auth/social/{provider}/callback")
async def callback(request):
    provider = request.match_info["provider"]
    query = request.query
    if provider in {"vk", "mail"} and "payload" in query:
        try:
            query = json.loads(query["payload"])
        except ValueError:
            query = {}
    if not isinstance(query.get("state") if hasattr(query, "get") else None, str):
        query = {}
    uid, error, mode = None, "retry", "login"
    binding = request.cookies.get(COOKIE)
    if binding and query.get("state") and providers().get(provider):
        async with db.transaction():
            attempt = await db.one(
                "SELECT * FROM oauth_attempts WHERE state=? AND binding=? AND provider=? AND expires_at>?",
                (query["state"], binding, provider, int(time.time())))
            if attempt:
                await db.execute("DELETE FROM oauth_attempts WHERE state=?", (attempt["state"],))
        if attempt:
            mode = attempt["mode"]
            if query.get("code") and not query.get("error"):
                try:
                    uid, error = await account(provider, *await profile(provider, query, attempt))
                except (ClientError, TimeoutError, ValueError, KeyError, TypeError):
                    pass
    location = "/me" if uid else f"/{mode}?social={error}"
    response = web.Response(status=303, headers={"Location": location, "Cache-Control": "no-store"})
    if uid:
        await start_session(response, uid)
    response.del_cookie(COOKIE, path="/auth/social/")
    return response
