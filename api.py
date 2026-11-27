"""Публичная часть API Лига-Документы: вход, регистрация, профиль. Каталог юристов, SOS и проверка компаний в этот сайт не входят."""


from aiohttp import web

import db
import mailer
import social_auth
import texts as t
from auth import (ApiError, body, check_password, clean_email, clean_phone, client_ip, hash_password, limit,
                  password_problem, require_login, start_session, end_session, user, CONFIRM_TTL, RESET_TTL)
from config import config

routes = web.RouteTableDef()


def link(path: str) -> str:
    return config.site_url + path


def ok(**data):
    return web.json_response({"ok": True, **data})


async def me_public(u) -> dict | None:
    if not u:
        return None
    return {
        "id": u["id"], "name": u["name"], "email": u["email"], "phone": u["phone"], "role": u["role"],
        "confirmed": bool(u["confirmed_at"]),
        "totp": bool(u["totp_secret"]),
    }


@routes.get("/api/meta")
async def meta(request: web.Request):
    return web.json_response({"me": await me_public(user(request)), "privacy_url": config.privacy_link, "search_url": config.search_url,
                              "harness_url": config.harness_url,
                              "demo_mode": config.demo_mode, "social_login": social_auth.providers()})


# ---------- регистрация и вход ----------

async def send_confirm(u) -> None:
    await db.drop_tokens(u["id"], "confirm")
    token = await db.new_token(u["id"], "confirm", CONFIRM_TTL)
    mailer.later(u["email"], t.MAIL_CONFIRM, name=u["name"], link=link(f"/confirm?t={token}"))


@routes.post("/api/auth/register")
async def register(request: web.Request):
    limit("reg:" + client_ip(request), 10, 3600)
    b = await body(request)
    errors = {}
    email = clean_email(b.get("email"))
    if not email:
        errors["email"] = "Проверьте адрес почты."
    password = b.get("password") or ""
    problem = password_problem(password)
    if problem:
        errors["password"] = problem
    name = " ".join((b.get("name") or "").split())
    if not 2 <= len(name) <= 60:
        errors["name"] = "Как к вам обращаться?"
    phone = None
    if b.get("phone"):
        phone = clean_phone(b["phone"])
        if not phone:
            errors["phone"] = "Укажите номер полностью, например +7 900 123-45-67."
    if not b.get("agree"):
        errors["agree"] = "Нужно согласие на обработку персональных данных."
    if errors:
        raise ApiError("Проверьте поля формы.", fields=errors)
    if await db.user_by_email(email):
        raise ApiError("Этот адрес уже зарегистрирован. Войдите или восстановите пароль.", 409,
                       fields={"email": "Адрес уже зарегистрирован."})
    uid = await db.create_user(email, hash_password(password), name, phone, "client")
    u = await db.user_by_id(uid)
    await send_confirm(u)
    resp = ok(email=email)
    await start_session(resp, uid)
    return resp


@routes.get("/confirm")
async def confirm(request: web.Request):
    token = request.query.get("t", "")
    async with db.transaction():
        row = await db.use_token(token, "confirm", consume=False)
        if not row:
            return web.Response(status=302, headers={"Location": "/login?confirm=bad"})
        u = await db.user_by_id(row["user_id"])
        social = await db.one("SELECT 1 FROM oauth_identities WHERE user_id=?", (u["id"],))
        if social and (not user(request) or user(request)["id"] != u["id"]):
            return web.Response(status=302, headers={"Location": "/login?social=browser"})
        await db.use_token(token, "confirm")
        await db.confirm_user(u["id"])
    resp = web.Response(status=302, headers={"Location": "/me?confirmed=1"})
    await start_session(resp, u["id"])
    return resp


@routes.post("/api/auth/resend")
async def resend(request: web.Request):
    u = require_login(request, confirmed=False)
    if u["confirmed_at"]:
        return ok(already=True)
    limit(f"resend:{u['id']}", 3, 3600, "Письмо уже отправлено несколько раз. Проверьте папку «Спам» или повторите через час.")
    await send_confirm(u)
    return ok()


@routes.post("/api/auth/login")
async def login(request: web.Request):
    b = await body(request)
    email = clean_email(b.get("email")) or ""
    limit("login-ip:" + client_ip(request), 30, 900)
    limit("login:" + email, 10, 900, "Слишком много попыток входа. Подождите 15 минут или восстановите пароль.")
    u = await db.user_by_email(email)
    if not u or not check_password(b.get("password") or "", u["pass_hash"]):
        raise ApiError("Неверная почта или пароль.", 401)
    if u["blocked"]:
        raise ApiError("Учётная запись заблокирована. Напишите администратору.", 403)
    if u["totp_secret"]:
        import security
        if not b.get("code"):
            raise ApiError("Введите код из приложения-аутентификатора.", 401, need="totp")
        limit("totp:" + email, 10, 900, "Слишком много неверных кодов. Подождите 15 минут.")
        if not await security.check_code(u, b.get("code")):
            raise ApiError("Код не подошёл. Введите новый код из приложения.", 401, need="totp", fields={"code": "Код не подошёл."})
    resp = web.json_response({"ok": True, "me": await me_public(u)})
    await start_session(resp, u["id"])
    return resp


@routes.post("/api/auth/logout")
async def logout(request: web.Request):
    resp = ok()
    await end_session(request, resp)
    return resp


@routes.post("/api/auth/forgot")
async def forgot(request: web.Request):
    b = await body(request)
    email = clean_email(b.get("email"))
    if not email:
        raise ApiError("Проверьте адрес почты.", fields={"email": "Проверьте адрес почты."})
    limit("forgot-ip:" + client_ip(request), 10, 3600)
    limit("forgot:" + email, 3, 3600, "Письмо уже отправлено. Проверьте папку «Спам» или повторите через час.")
    u = await db.user_by_email(email)
    if u and not u["blocked"]:
        await db.drop_tokens(u["id"], "reset")
        token = await db.new_token(u["id"], "reset", RESET_TTL)
        mailer.later(email, t.MAIL_RESET, link=link(f"/reset?t={token}"))
    # Одинаковый ответ, чтобы по форме нельзя было узнать, кто зарегистрирован
    return ok()


@routes.post("/api/auth/reset")
async def reset(request: web.Request):
    b = await body(request)
    problem = password_problem(b.get("password") or "")
    if problem:
        raise ApiError(problem, fields={"password": problem})
    row = await db.use_token(b.get("token") or "", "reset")
    if not row:
        raise ApiError("Ссылка устарела или уже использована. Запросите новую.", 410)
    async with db.transaction():
        owner = await db.user_by_id(row["user_id"])
        if not owner["confirmed_at"]:
            await db.execute("DELETE FROM oauth_identities WHERE user_id=?", (owner["id"],))
        await db.set_password(row["user_id"], hash_password(b["password"]))
        await db.drop_tokens(row["user_id"], "session")
        await db.confirm_user(row["user_id"])
    u = await db.user_by_id(row["user_id"])
    if u["totp_secret"]:  # письмо не заменяет второй фактор: дальше обычный вход с кодом
        return ok(login=True)
    resp = ok()
    await start_session(resp, row["user_id"])
    return resp



@routes.post("/api/me/profile")
async def profile(request: web.Request):
    u = require_login(request, confirmed=False)
    b = await body(request)
    errors = {}
    name = " ".join((b.get("name") or u["name"]).split())
    if not 2 <= len(name) <= 60:
        errors["name"] = "Как к вам обращаться?"
    phone = u["phone"]
    if "phone" in b:
        phone = clean_phone(b["phone"]) if b["phone"] else None
        if b["phone"] and not phone:
            errors["phone"] = "Укажите номер полностью, например +7 900 123-45-67."
    if errors:
        raise ApiError("Проверьте поля.", fields=errors)
    await db.execute("UPDATE users SET name=? WHERE id=?", (name, u["id"]))
    await db.set_user_phone(u["id"], phone)
    return web.json_response({"ok": True, "me": await me_public(await db.user_by_id(u["id"]))})
