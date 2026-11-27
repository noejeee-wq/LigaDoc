"""Подписка «Лига Плюс»: документы и пакеты из каталога без ограничения по числу на оплаченный срок.

Как устроено:
- один тариф, сейчас только оплата за месяц; годовая включается числом в PRICE_YEAR (было 10 000), скидка считается от цен;
- подписка оплачивается один раз за период и сама не продлевается: сохранённых карт и автосписаний нет, за 3 дня до конца приходит письмо;
- документ по подписке оформляется как заказ со статусом free и provider='plus';
- платежи идут через те же кассы и уведомления, что и заказы документов (billing.py): содержимому уведомления не верим, статус спрашиваем у кассы.

Числа документов нет, но от перегрузки защищают общие ограничения сайта: заказов с одного адреса в час и черновиков нейросети в день."""
import logging
import re
import uuid
from datetime import datetime

from aiohttp import web

import billing
import db
import documents
import mailer
from auth import ApiError, body, limit, require_login, user
from config import config

log = logging.getLogger("liga.plus")
routes = web.RouteTableDef()
DAY = 86400
REMIND_BEFORE = 3 * DAY
AI_DAILY = 10
PRICE_MONTH = 1490
PRICE_YEAR: int | None = None
TIER = "unlimited"

# docs_limit и window_start остались от первой версии с лимитами: в безлимите не используются, used считает оформленные документы
SCHEMA = """
CREATE TABLE IF NOT EXISTS plus_orders(
 id TEXT PRIMARY KEY, user_id INTEGER NOT NULL REFERENCES users(id), tier TEXT NOT NULL, period TEXT NOT NULL,
 days INTEGER NOT NULL, amount INTEGER NOT NULL, provider TEXT NOT NULL, payment_id TEXT UNIQUE, status TEXT NOT NULL DEFAULT 'new',
 back TEXT NOT NULL DEFAULT '/me', created_at INTEGER NOT NULL, paid_at INTEGER, refunded_at INTEGER);
CREATE INDEX IF NOT EXISTS ix_plus_orders_user ON plus_orders(user_id, created_at);
CREATE TABLE IF NOT EXISTS plus_subscriptions(
 user_id INTEGER PRIMARY KEY REFERENCES users(id), tier TEXT NOT NULL, docs_limit INTEGER NOT NULL DEFAULT 0, until_at INTEGER NOT NULL,
 window_start INTEGER NOT NULL DEFAULT 0, used INTEGER NOT NULL DEFAULT 0, reminded_at INTEGER);
"""

MAIL_PAID = (
    "Подписка Лига Плюс оформлена",
    "Здравствуйте!\n\nОплата {amount} ₽ получена. Подписка действует до {until}: документы и пакеты из каталога без ограничения по числу.\n"
    "Подписка сама не продлевается, деньги больше не спишутся.\nДокументы по подписке оформляются на странице заказа после анкеты.",
)
MAIL_REMIND = (
    "Подписка Лига Плюс заканчивается {until}",
    "Здравствуйте!\n\nПодписка Лига Плюс действует до {until} и сама не продлевается. Продлить её можно в кабинете: {url}\n"
    "Если подписка больше не нужна, ничего делать не нужно: деньги не спишутся.",
)
MAIL_DOC = (
    "Документ готов: {title}",
    "Здравствуйте!\n\nДокумент «{title}» оформлен по подписке Лига Плюс, можно скачать его по ссылке:\n{url}\n\n"
    "Документ составлен по шаблону и не заменяет консультацию юриста.",
)


async def migrate(conn):
    await conn.executescript(SCHEMA)
    await conn.commit()


def periods() -> dict:
    return {"month": 30, "year": 365} if PRICE_YEAR else {"month": 30}


def year_discount() -> int | None:
    """Скидка за год считается от цен, округление вниз: на странице не обещаем больше настоящей."""
    return (PRICE_MONTH * 12 - PRICE_YEAR) * 100 // (PRICE_MONTH * 12) if PRICE_YEAR else None


def price(period: str) -> int:
    return PRICE_YEAR if period == "year" else PRICE_MONTH


def fmt_date(ts: int) -> str:
    return datetime.fromtimestamp(ts).strftime("%d.%m.%Y")


def state(row, now: int | None = None) -> dict | None:
    if not row:
        return None
    return {"active": row["until_at"] > (now or db.now()), "until": row["until_at"], "used": row["used"]}


async def current(user_id: int) -> dict | None:
    return state(await db.one("SELECT * FROM plus_subscriptions WHERE user_id=?", (user_id,)))


async def is_active(user_id: int) -> bool:
    s = await current(user_id)
    return bool(s and s["active"])


async def apply(payment_id: str):
    """Сверяет платёж с кассой и применяет его. Повторный вызов ничего не меняет. None: это не платёж подписки."""
    order = await db.one("SELECT * FROM plus_orders WHERE payment_id=?", (payment_id,))
    if not order:
        return None
    p = await billing.provider().fetch(payment_id)
    if p["id"] != payment_id or p["order_id"] != order["id"]:
        log.warning("платёж %s не совпадает с заказом подписки %s", payment_id, order["id"])
        return order
    paid_until = None
    async with db.transaction():
        order = await db.one("SELECT * FROM plus_orders WHERE id=?", (order["id"],))
        now = db.now()
        if p["status"] == "succeeded" and order["status"] in ("new", "pending", "canceled") and p["amount"] == order["amount"] and not p["refunded"]:
            s = await current(order["user_id"])
            # Срок складывается: продление до конца подписки не теряет оплаченные дни
            paid_until = (s["until"] if s and s["active"] else now) + order["days"] * DAY
            await db.execute(
                "INSERT INTO plus_subscriptions(user_id,tier,docs_limit,until_at,window_start,used,reminded_at) VALUES(?,?,0,?,?,0,NULL) "
                "ON CONFLICT(user_id) DO UPDATE SET tier=excluded.tier,docs_limit=0,until_at=excluded.until_at,reminded_at=NULL",
                (order["user_id"], order["tier"], paid_until, now))
            await db.execute("UPDATE plus_orders SET status='paid',paid_at=? WHERE id=?", (now, order["id"]))
        elif order["status"] == "paid" and p["refunded"]:
            await db.execute("UPDATE plus_subscriptions SET until_at=MAX(?, until_at-?) WHERE user_id=?", (now, order["days"] * DAY, order["user_id"]))
            await db.execute("UPDATE plus_orders SET status='refunded',refunded_at=? WHERE id=?", (now, order["id"]))
        elif p["status"] == "canceled" and order["status"] in ("new", "pending"):
            await db.execute("UPDATE plus_orders SET status='canceled' WHERE id=?", (order["id"],))
        order = await db.one("SELECT * FROM plus_orders WHERE id=?", (order["id"],))
    if paid_until:
        u = await db.user_by_id(order["user_id"])
        mailer.later(u["email"], MAIL_PAID, amount=order["amount"], until=fmt_date(paid_until))
    return order


async def reconcile():
    rows = await db.all_("SELECT payment_id FROM plus_orders WHERE status='pending' AND payment_id IS NOT NULL AND created_at>?", (db.now() - 3 * DAY,))
    for r in rows:
        try:
            await apply(r["payment_id"])
        except Exception:  # noqa: BLE001 — один сбойный платёж не останавливает сверку
            log.exception("сверка подписки %s", r["payment_id"])


async def remind():
    """Письмо за 3 дня до конца: списаний нет, поэтому напоминание и есть единственный способ не потерять подписку."""
    now = db.now()
    rows = await db.all_("SELECT s.user_id, s.until_at, u.email FROM plus_subscriptions s JOIN users u ON u.id=s.user_id "
                         "WHERE s.reminded_at IS NULL AND s.until_at>? AND s.until_at<=?", (now, now + REMIND_BEFORE))
    for r in rows:
        mailer.later(r["email"], MAIL_REMIND, until=fmt_date(r["until_at"]), url=config.site_url + "/me")
        await db.execute("UPDATE plus_subscriptions SET reminded_at=? WHERE user_id=?", (now, r["user_id"]))


# ---------------------------------------------------------------- API
@routes.get("/api/plus")
async def info(request):
    u = user(request)
    data = {"plan": {"month": PRICE_MONTH, "year": PRICE_YEAR, "year_per_month": round(PRICE_YEAR / 12) if PRICE_YEAR else None},
            "year_discount": year_discount(), "ai_daily": AI_DAILY, "subscription": None, "last_order": None}
    if u:
        last = await db.one("SELECT * FROM plus_orders WHERE user_id=? AND status!='new' ORDER BY created_at DESC LIMIT 1", (u["id"],))
        if last and last["status"] == "pending" and last["payment_id"]:  # вернулись из кассы раньше её уведомления
            limit("plus-check:" + str(u["id"]), 30, 60)
            try:
                last = await apply(last["payment_id"]) or last
            except ApiError:
                pass
        data["subscription"] = await current(u["id"])
        data["last_order"] = {"id": last["id"], "status": last["status"]} if last else None
    return web.json_response(data)


BACK = re.compile(r"^/(me|dokumenty/zakaz/[0-9a-f-]{36})(\?[\w=&%.~-]*)?$")


@routes.post("/api/plus/checkout")
async def checkout(request):
    u = require_login(request, confirmed=False)  # чек уходит на почту из кабинета; подтверждённость на оплату не влияет
    limit("plus-checkout:" + str(u["id"]), 10, 600)
    data = await body(request)
    period = str(data.get("period"))
    if period not in periods():
        raise ApiError("Выберите срок подписки.")
    back = str(data.get("back") or "/me")
    if not BACK.match(back):  # адрес возврата из браузера: только свои страницы, иначе это открытый редирект
        raise ApiError("Неверный адрес возврата.")
    prov = billing.provider()
    oid, amount = str(uuid.uuid4()), price(period)
    await db.execute("INSERT INTO plus_orders(id,user_id,tier,period,days,amount,provider,status,back,created_at) VALUES(?,?,?,?,?,?,?,'new',?,?)",
                     (oid, u["id"], TIER, period, periods()[period], amount, prov.name, back, db.now()))
    name = f"Лига Плюс, безлимит на {'год' if period == 'year' else 'месяц'}"
    pid, url = await prov.create({"id": oid, "amount": amount, "description": name[:128], "receipt": f"Подписка {name}"[:128]},
                                 u["email"], config.site_url + back)
    await db.execute("UPDATE plus_orders SET payment_id=?,status='pending' WHERE id=?", (pid, oid))
    return web.json_response({"order": oid, "url": url})


@routes.post(r"/api/docs/orders/{id}/use-plus")
async def use_plus(request):
    """Оформить заказ по подписке: документ или пакет открывается сразу, без оплаты."""
    u = require_login(request, confirmed=False)
    limit("plus-use:" + str(u["id"]), 30, 60)
    data = await body(request)
    o = await documents.order_for(request, request.match_info["id"], data.get("t", ""))
    if o["status"] == "pending" and o["payment_id"]:  # разовая оплата могла уже пройти: второй раз за документ не берём
        o = await documents.apply_payment(o["payment_id"]) or o
    if o["status"] in ("paid", "free"):
        return web.json_response({"ok": True, "applied": False})
    if o["wiped"] or o["status"] not in ("new", "pending", "canceled"):
        raise ApiError("Этот заказ нельзя оформить. Оформите документ заново.", 409)
    now = db.now()
    async with db.transaction():
        s = await current(u["id"])
        if not s or not s["active"]:
            raise ApiError("Подписка не активна.", 402, need="plus")
        await db.execute("UPDATE plus_subscriptions SET used=used+1 WHERE user_id=?", (u["id"],))
        # Пока подписка действует, документ хранится вместе с ней, а не обычные 30 дней
        await db.execute("UPDATE doc_orders SET status='free', provider='plus', user_id=?, paid_at=?, expires_at=MAX(expires_at, ?) WHERE id=?",
                         (u["id"], now, s["until"], o["id"]))
    mailer.later(o["email"] or u["email"], MAIL_DOC, title=o["title"], url=documents.order_url(o))
    return web.json_response({"ok": True, "applied": True})
