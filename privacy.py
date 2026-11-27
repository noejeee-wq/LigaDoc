"""Права пользователя на свои данные и сроки хранения (с 0.15.0).

- /api/me/export — выгрузка всех сведений о себе одним JSON-файлом;
- /api/me/delete — удаление учётной записи: личные данные стираются сразу, обезличенные записи об обращениях
  и отзывы остаются, чтобы не ломать рейтинг и журнал программы ЛИГА Практика;
- cleanup() — раз в час стирает личные данные по истечении сроков из config (SOS_KEEP_DAYS и др.).

Сроки и состав данных описаны в политике (legal.py): меняя одно, проверяйте другое."""
import json
import logging

from aiohttp import web

import db
import mailer
from auth import ApiError, body, check_password, end_session, limit, require_login
from config import config

log = logging.getLogger("liga.privacy")
routes = web.RouteTableDef()
DAY = 86400
DELETED_NAME = "Удалённый пользователь"
# Поля заявки с личными данными: их стирают удаление учётной записи и сроки хранения
REQUEST_PERSONAL = ("phone", "contact_name", "address", "lat", "lon", "text", "ip", "guest_token")
SNAPSHOT_PERSONAL = ("$.phone", "$.contact_name", "$.address", "$.lat", "$.lon", "$.text", "$.email")

MAIL_DELETED = (
    "Учётная запись удалена",
    "Здравствуйте!\n\nПо вашей просьбе учётная запись на сайте удалена, личные данные стёрты. "
    "Отзывы и записи об обращениях остались без имени и контактов.\n\n"
    "Если вы этого не делали, ответьте на это письмо.",
)


async def migrate(conn):
    cols = {r[1] for r in await (await conn.execute("PRAGMA table_info(users)")).fetchall()}
    if "deleted_at" not in cols:
        await conn.execute("ALTER TABLE users ADD COLUMN deleted_at INTEGER")
    await conn.commit()


def _rows(rows, drop=()) -> list[dict]:
    return [{k: v for k, v in dict(r).items() if k not in drop} for r in rows]


async def collect(user_id: int) -> dict:
    """Всё, что сайт хранит о пользователе, в читаемом виде."""
    u = await db.user_by_id(user_id)
    out = {"account": {k: u[k] for k in u.keys() if k not in ("pass_hash", "totp_secret")}}
    lw = await db.lawyer_by_user(user_id)
    if lw:
        d = {k: lw[k] for k in lw.keys() if k != "profile_json"}
        d["profile"] = json.loads(lw["profile_json"] or "{}")
        out["specialist"] = d
        # Обращения к специалисту — без контактов клиентов: это чужие данные
        out["requests_received"] = _rows(await db.all_(
            "SELECT id, kind, status, situation, created_at, accepted_at, done_at FROM requests WHERE lawyer_id=? ORDER BY id",
            (lw["id"],)))
        out["reviews_received"] = _rows(await db.all_(
            "SELECT id, request_id, stars, text, lawyer_reply, status, created_at FROM reviews WHERE lawyer_id=? ORDER BY id",
            (lw["id"],)))
    out["requests_sent"] = _rows(await db.all_(
        "SELECT id, kind, status, lawyer_id, situation, for_whom, city, address, lat, lon, contact_name, phone, text, "
        "created_at, accepted_at, arrived_at, done_at FROM requests WHERE client_user_id=? ORDER BY id", (user_id,)))
    out["reviews_written"] = _rows(await db.all_(
        "SELECT id, request_id, lawyer_id, stars, text, status, created_at FROM reviews WHERE client_user_id=? ORDER BY id",
        (user_id,)))
    out["posts"] = _rows(await db.all_(
        "SELECT id, kind, title, body, category, city, status, created_at FROM community_posts WHERE author_id=? ORDER BY id",
        (user_id,)))
    if lw:
        out["answers"] = _rows(await db.all_(
            "SELECT id, post_id, body, status, created_at FROM community_answers WHERE lawyer_id=? ORDER BY id", (lw["id"],)))
    out["documents"] = _rows(await db.all_(
        "SELECT id, slug, title, amount, email, values_json, status, created_at, paid_at, expires_at, wiped FROM doc_orders "
        "WHERE user_id=? ORDER BY created_at", (user_id,)))
    out["helper_chats"] = _rows(await db.all_(
        "SELECT c.title, m.role, m.text, m.created_at FROM helper_msgs m JOIN helper_chats c ON c.id=m.chat_id WHERE c.user_id=? ORDER BY m.id", (user_id,)))
    out["ai_drafts"] = _rows(await db.all_(
        "SELECT id, mode, title, facts, text, notes, model, created_at, expires_at, wiped FROM ai_drafts WHERE user_id=? ORDER BY created_at",
        (user_id,)))
    out["subscription"] = _rows(await db.all_("SELECT plan, until_at FROM subscriptions WHERE user_id=?", (user_id,)))
    out["payments"] = _rows(await db.all_(
        "SELECT id, plan, days, amount, provider, status, created_at, paid_at, refunded_at FROM billing_orders WHERE user_id=? ORDER BY created_at",
        (user_id,)))
    out["plus_subscription"] = _rows(await db.all_("SELECT tier, docs_limit, until_at, used FROM plus_subscriptions WHERE user_id=?", (user_id,)))
    out["plus_payments"] = _rows(await db.all_(
        "SELECT id, tier, period, amount, provider, status, created_at, paid_at, refunded_at FROM plus_orders WHERE user_id=? ORDER BY created_at",
        (user_id,)))
    out["devices"] = _rows(await db.all_(
        "SELECT id, name, app_version, created_at, last_seen, revoked_at FROM devices WHERE user_id=? ORDER BY created_at", (user_id,)))
    out["push_devices"] = _rows(await db.all_("SELECT device, created_at, last_ok FROM push_subs WHERE user_id=?", (user_id,)))
    out["sessions"] = _rows(await db.all_(
        "SELECT created_at, last_seen, ua, expires_at FROM tokens WHERE user_id=? AND kind='session'", (user_id,)))
    return out


@routes.get("/api/me/export")
async def export(request: web.Request):
    u = require_login(request, confirmed=False)
    limit(f"export:{u['id']}", 10, 3600, "Выгрузка уже запрошена несколько раз. Повторите через час.")
    data = {"site": config.site_url, "operator": config.operator_name, "exported_at": db.now(), **await collect(u["id"])}
    text = json.dumps(data, ensure_ascii=False, indent=2, default=str)
    return web.Response(text=text, content_type="application/json", headers={
        "Content-Disposition": 'attachment; filename="liga-my-data.json"', "Cache-Control": "no-store"})


async def wipe_requests(where: str, args: tuple) -> int:
    """Стереть личные данные заявок и их снимки в журнале (журнал читает программа ЛИГА Практика)."""
    rows = await db.all_(f"SELECT id FROM requests WHERE ({where}) AND (phone IS NOT NULL OR contact_name IS NOT NULL "
                         "OR address IS NOT NULL OR lat IS NOT NULL OR text IS NOT NULL OR ip IS NOT NULL)", args)
    ids = [r["id"] for r in rows]
    for i in range(0, len(ids), 200):
        part = ids[i:i + 200]
        marks = ",".join("?" * len(part))
        await db.execute(f"UPDATE requests SET {', '.join(c + '=NULL' for c in REQUEST_PERSONAL)} WHERE id IN ({marks})", part)
        await db.execute(f"UPDATE request_events SET snapshot=json_remove(snapshot, {', '.join('?' * len(SNAPSHOT_PERSONAL))}) "
                         f"WHERE request_id IN ({marks})", (*SNAPSHOT_PERSONAL, *part))
    return len(ids)


async def delete_account(user_id: int) -> None:
    """Удалить учётную запись: стереть личные данные, оставить обезличенные записи для рейтинга и журнала."""
    now = db.now()
    lw = await db.lawyer_by_user(user_id)
    async with db.transaction():
        # Открытые обращения клиента отменяются, чтобы юрист не ждал ответа от удалённой учётной записи
        await db.execute("UPDATE requests SET status='cancelled' WHERE client_user_id=? AND status='new'", (user_id,))
        await wipe_requests("client_user_id=?", (user_id,))
        await db.execute("UPDATE community_posts SET status='hidden' WHERE author_id=?", (user_id,))
        await db.execute("DELETE FROM push_subs WHERE user_id=?", (user_id,))
        await db.execute("DELETE FROM tokens WHERE user_id=?", (user_id,))
        await db.execute("UPDATE devices SET revoked_at=COALESCE(revoked_at, ?) WHERE user_id=?", (now, user_id))
        await db.execute("DELETE FROM device_tokens WHERE device_id IN (SELECT id FROM devices WHERE user_id=?)", (user_id,))
        await db.execute("DELETE FROM ai_drafts WHERE user_id=?", (user_id,))
        await db.execute("DELETE FROM helper_msgs WHERE chat_id IN (SELECT id FROM helper_chats WHERE user_id=?)", (user_id,))
        await db.execute("DELETE FROM helper_chats WHERE user_id=?", (user_id,))
        await db.execute("UPDATE doc_orders SET email='', values_json='{}', text='', ai_notes='', wiped=1 WHERE user_id=?", (user_id,))
        await db.execute("DELETE FROM subscriptions WHERE user_id=?", (user_id,))
        await db.execute("DELETE FROM plus_subscriptions WHERE user_id=?", (user_id,))
        await db.execute("DELETE FROM oauth_identities WHERE user_id=?", (user_id,))
        if lw:
            await db.execute("UPDATE community_answers SET status='hidden' WHERE lawyer_id=?", (lw["id"],))
            await db.execute("DELETE FROM lawyer_photos WHERE lawyer_id=?", (lw["id"],))
            await db.execute("UPDATE lawyers SET full_name=?, reg_number=NULL, about='', profile_json='{}', moderation='blocked', "
                             "on_duty=0, reject_reason='Учётная запись удалена' WHERE id=?", ("Удалённый специалист", lw["id"]))
        await db.execute("UPDATE users SET email=?, name=?, phone=NULL, pass_hash='!', blocked=1, deleted_at=? WHERE id=?",
                         (f"deleted-{user_id}@deleted.invalid", DELETED_NAME, now, user_id))


@routes.post("/api/me/delete")
async def delete(request: web.Request):
    u = require_login(request, confirmed=False)
    limit(f"delete:{u['id']}", 5, 3600)
    b = await body(request)
    if not check_password(b.get("password") or "", u["pass_hash"]):
        raise ApiError("Неверный пароль.", 403, fields={"password": "Неверный пароль."})
    if u["role"] == "admin":
        raise ApiError("Учётную запись администратора удаляет другой администратор.", 409)
    lw = await db.lawyer_by_user(u["id"])
    if lw and await db.one("SELECT 1 FROM requests WHERE lawyer_id=? AND status IN ('accepted','arrived') LIMIT 1", (lw["id"],)):
        raise ApiError("Сначала завершите принятые обращения: клиенты ждут вашего ответа.", 409)
    email = u["email"]
    await delete_account(u["id"])
    mailer.later(email, MAIL_DELETED)
    log.info("учётная запись %s удалена по просьбе пользователя", u["id"])
    resp = web.json_response({"ok": True})
    await end_session(request, resp)
    return resp


async def cleanup() -> dict:
    """Сроки хранения. Вызывается из фоновой задачи app.py раз в час."""
    now = db.now()
    done = {
        "sos": await wipe_requests("kind='emergency' AND created_at<?", (now - config.sos_keep_days * DAY,)),
        "requests": await wipe_requests("kind<>'emergency' AND created_at<?", (now - config.request_keep_days * DAY,)),
    }
    # IP нужен только против повторных заявок в течение часа: через 30 дней он больше не нужен
    await db.execute("UPDATE requests SET ip=NULL WHERE ip IS NOT NULL AND created_at<?", (now - 30 * DAY,))
    done["mail"] = await db.execute("DELETE FROM outbox WHERE created_at<?", (now - config.outbox_keep_days * DAY,))
    # Неподтверждённые учётные записи, за которыми ничего нет
    stale = await db.all_(
        "SELECT u.id FROM users u WHERE u.confirmed_at IS NULL AND u.role<>'admin' AND u.created_at<? "
        "AND NOT EXISTS(SELECT 1 FROM lawyers WHERE user_id=u.id) AND NOT EXISTS(SELECT 1 FROM requests WHERE client_user_id=u.id) "
        "AND NOT EXISTS(SELECT 1 FROM reviews WHERE client_user_id=u.id) AND NOT EXISTS(SELECT 1 FROM community_posts WHERE author_id=u.id) "
        "AND NOT EXISTS(SELECT 1 FROM billing_orders WHERE user_id=u.id) AND NOT EXISTS(SELECT 1 FROM doc_orders WHERE user_id=u.id) "
        "AND NOT EXISTS(SELECT 1 FROM devices WHERE user_id=u.id) AND NOT EXISTS(SELECT 1 FROM device_grants WHERE user_id=u.id) "
        "AND NOT EXISTS(SELECT 1 FROM workspaces WHERE user_id=u.id) AND NOT EXISTS(SELECT 1 FROM subscriptions WHERE user_id=u.id)",
        (now - config.unconfirmed_keep_days * DAY,))
    for r in stale:
        await db.execute("DELETE FROM ai_daily_usage WHERE user_id=?", (r["id"],))
        await db.execute("DELETE FROM users WHERE id=?", (r["id"],))
    done["unconfirmed"] = len(stale)
    if any(done.values()):
        log.info("сроки хранения: %s", done)
    return done
