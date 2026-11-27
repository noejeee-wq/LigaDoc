"""Оплата подписки Pro для ЛИГА Практики.

Путь платежа: кабинет → заказ → страница оплаты (ЮKassa или учебная касса) → уведомление на
/api/v1/billing/notify → сайт сам перепроверяет платёж у кассы → подписка продлевается →
программа получает подписанное подтверждение Pro через /api/v1/me и снимает ограничения.

Содержимому уведомления не верим: из него берётся только номер платежа, всё остальное
(статус, сумма, номер заказа) спрашивается у кассы. Один платёж продлевает подписку один раз.

BILLING_PROVIDER: test — учебная касса на этом же сайте, деньги не списываются;
yookassa — настоящая ЮKassa (YOOKASSA_SHOP_ID, YOOKASSA_SECRET_KEY; тестовый магазин ЮKassa тоже подходит);
tbank — интернет-эквайринг Т-Банка (TBANK_TERMINAL_KEY, TBANK_PASSWORD; см. tbank.py), уведомления на /api/v1/billing/tbank.
"""
import json
import logging
import uuid

import aiohttp
from aiohttp import web

import db
import mailer
from auth import ApiError, body, limit, require_login
from config import config

log = logging.getLogger("liga.billing")
routes = web.RouteTableDef()
DAY = 86400

SCHEMA = """
CREATE TABLE IF NOT EXISTS billing_orders(
 id TEXT PRIMARY KEY, user_id INTEGER NOT NULL REFERENCES users(id), plan TEXT NOT NULL,
 days INTEGER NOT NULL, amount INTEGER NOT NULL, provider TEXT NOT NULL, payment_id TEXT UNIQUE,
 status TEXT NOT NULL DEFAULT 'new', created_at INTEGER NOT NULL, paid_at INTEGER, refunded_at INTEGER,
 until_before INTEGER, until_after INTEGER);
CREATE INDEX IF NOT EXISTS ix_billing_user ON billing_orders(user_id, created_at);
CREATE TABLE IF NOT EXISTS billing_test_payments(
 id TEXT PRIMARY KEY, order_id TEXT NOT NULL, amount INTEGER NOT NULL, status TEXT NOT NULL,
 created_at INTEGER NOT NULL);
"""


MAIL_PAID = (
    "Оплата получена: ЛИГА Практика Pro",
    "Здравствуйте!\n\nОплата {amount} ₽ получена. Подписка Pro действует до {until}.\n"
    "Программа ЛИГА Практика, подключённая к сайту, включит полную версию сама в течение минуты.",
)


def plans() -> dict:
    return {
        "month": {"id": "month", "name": "Pro на месяц", "days": 30, "amount": config.price_month},
        "year": {"id": "year", "name": "Pro на год", "days": 365, "amount": config.price_year},
    }


async def migrate(conn):
    await conn.executescript(SCHEMA)
    await conn.commit()


def rub(amount: int) -> str:
    return f"{amount}.00"


# ---------------- кассы

class Provider:
    name = ""

    async def create(self, order: dict, email: str, return_url: str) -> tuple[str, str]:
        """Создаёт платёж и возвращает (номер платежа, адрес страницы оплаты)."""
        raise NotImplementedError

    async def fetch(self, payment_id: str) -> dict:
        """Платёж по данным кассы: {id, status, amount (рубли), order_id, refunded (рубли)}."""
        raise NotImplementedError


class TestProvider(Provider):
    """Учебная касса: платёж хранится в базе сайта, «оплачивает» его кнопка на /billing/test/<номер>."""
    name = "test"

    async def create(self, order, email, return_url):
        pid = "test-" + uuid.uuid4().hex
        await db.execute("INSERT INTO billing_test_payments VALUES(?,?,?,?,?)",
                         (pid, order["id"], order["amount"], "pending", db.now()))
        return pid, f"{config.site_url}/billing/test/{pid}"

    async def fetch(self, payment_id):
        p = await db.one("SELECT * FROM billing_test_payments WHERE id=?", (payment_id,))
        if not p:
            raise ApiError("Платёж не найден.", 404)
        return {"id": p["id"], "status": p["status"], "amount": p["amount"], "order_id": p["order_id"],
                "refunded": p["amount"] if p["status"] == "refunded" else 0}


class YooKassa(Provider):
    name = "yookassa"

    def _auth(self):
        if not (config.yookassa_shop_id and config.yookassa_secret):
            raise ApiError("Оплата не настроена: нет YOOKASSA_SHOP_ID и YOOKASSA_SECRET_KEY.", 503)
        return aiohttp.BasicAuth(config.yookassa_shop_id, config.yookassa_secret)

    async def _call(self, method, path, payload=None, idem=None):
        headers = {"Idempotence-Key": idem} if idem else {}
        async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=20)) as s:
            async with s.request(method, config.yookassa_api + path, json=payload, auth=self._auth(), headers=headers) as r:
                data = await r.json(content_type=None)
                if r.status >= 400:
                    log.warning("ЮKassa %s %s: %s %s", method, path, r.status, data)
                    raise ApiError("Касса не приняла запрос. Попробуйте ещё раз через минуту.", 502)
                return data

    async def create(self, order, email, return_url):
        payload = {
            "amount": {"value": rub(order["amount"]), "currency": "RUB"},
            "capture": True,
            "confirmation": {"type": "redirect", "return_url": return_url},
            "description": order.get("description") or f"ЛИГА Практика: {plans()[order['plan']]['name']}, заказ {order['id'][:8]}",
            "metadata": {"order_id": order["id"]},
        }
        if config.yookassa_receipts:
            payload["receipt"] = {"customer": {"email": email}, "items": [{
                "description": (order.get("receipt") or f"Неисключительная лицензия ЛИГА Практика, {plans()[order['plan']]['name']}")[:128],
                "quantity": "1.00", "amount": {"value": rub(order["amount"]), "currency": "RUB"},
                "vat_code": config.yookassa_vat_code, "payment_mode": "full_payment", "payment_subject": "service"}]}
        data = await self._call("POST", "/payments", payload, idem=order["id"])
        return data["id"], data["confirmation"]["confirmation_url"]

    async def fetch(self, payment_id):
        p = await self._call("GET", "/payments/" + payment_id)
        amount = float(p["amount"]["value"]) if p["amount"]["currency"] == "RUB" else -1
        refunded = float((p.get("refunded_amount") or {}).get("value") or 0)
        return {"id": p["id"], "status": p["status"], "amount": amount,
                "order_id": (p.get("metadata") or {}).get("order_id", ""), "refunded": refunded}


def provider() -> Provider:
    if config.billing_provider == "yookassa":
        return YooKassa()
    if config.billing_provider == "tbank":
        import tbank
        return tbank.TBank(config.site_url, ApiError)
    if config.billing_provider == "test" and config.environment != "production":
        return TestProvider()
    raise ApiError("Оплата на сайте пока не включена.", 503)


# ---------------- подписка

async def apply(payment_id: str) -> dict | None:
    """Сверяет платёж с кассой и применяет его к заказу. Повторный вызов ничего не меняет."""
    order = await db.one("SELECT * FROM billing_orders WHERE payment_id=?", (payment_id,))
    if not order:
        return None
    p = await provider().fetch(payment_id)
    if p["id"] != payment_id or p["order_id"] != order["id"]:
        log.warning("платёж %s не совпадает с заказом %s", payment_id, order["id"])
        return order
    mail = None
    async with db.transaction():
        order = await db.one("SELECT * FROM billing_orders WHERE id=?", (order["id"],))
        now = db.now()
        if p["status"] == "succeeded" and order["status"] in ("new", "pending", "canceled") and p["amount"] == order["amount"] and not p["refunded"]:
            sub = await db.one("SELECT * FROM subscriptions WHERE user_id=?", (order["user_id"],))
            before = sub["until_at"] if sub and sub["plan"] == "pro" and sub["until_at"] else 0
            after = max(before, now) + order["days"] * DAY
            await db.execute("INSERT INTO subscriptions VALUES(?,'pro',?) ON CONFLICT(user_id) DO UPDATE SET plan='pro',until_at=excluded.until_at",
                             (order["user_id"], after))
            await db.execute("UPDATE lawyers SET plan='pro' WHERE user_id=?", (order["user_id"],))
            await db.execute("UPDATE billing_orders SET status='paid',paid_at=?,until_before=?,until_after=? WHERE id=?",
                             (now, before, after, order["id"]))
            await db.execute("INSERT INTO integration_audit(user_id,action,created_at) VALUES(?,'billing_paid',?)", (order["user_id"], now))
            mail = ("paid", after)
        elif order["status"] == "paid" and p["refunded"]:
            sub = await db.one("SELECT * FROM subscriptions WHERE user_id=?", (order["user_id"],))
            until = max(now, (sub["until_at"] or now) - order["days"] * DAY) if sub else now
            await db.execute("UPDATE subscriptions SET until_at=? WHERE user_id=?", (until, order["user_id"]))
            await db.execute("UPDATE billing_orders SET status='refunded',refunded_at=? WHERE id=?", (now, order["id"]))
            await db.execute("INSERT INTO integration_audit(user_id,action,created_at) VALUES(?,'billing_refund',?)", (order["user_id"], now))
        elif p["status"] == "canceled" and order["status"] in ("new", "pending"):
            await db.execute("UPDATE billing_orders SET status='canceled' WHERE id=?", (order["id"],))
        order = await db.one("SELECT * FROM billing_orders WHERE id=?", (order["id"],))
    if mail:
        u = await db.user_by_id(order["user_id"])
        from datetime import datetime
        mailer.later(u["email"], MAIL_PAID, amount=order["amount"], until=datetime.fromtimestamp(mail[1]).strftime("%d.%m.%Y"))
    return order


async def reconcile():
    """Фоновая сверка: заказы, о которых касса не прислала уведомление (сбой связи, сайт был выключен).
    Заказы документов сверяются в documents.reconcile."""
    rows = await db.all_("SELECT payment_id FROM billing_orders WHERE status='pending' AND payment_id IS NOT NULL AND created_at>?",
                         (db.now() - 3 * DAY,))
    for r in rows:
        try:
            await apply(r["payment_id"])
        except Exception:  # noqa: BLE001 — один сбойный платёж не останавливает сверку остальных
            log.exception("сверка %s", r["payment_id"])


def order_public(o) -> dict:
    return {"id": o["id"], "plan": o["plan"], "name": plans()[o["plan"]]["name"], "amount": o["amount"],
            "status": o["status"], "created_at": o["created_at"], "paid_at": o["paid_at"], "until": o["until_after"],
            "test": o["provider"] == "test"}


async def lawyer_of(request):
    u = require_login(request)
    lw = await db.lawyer_by_user(u["id"]) if u["role"] == "lawyer" else None
    if not lw:
        raise ApiError("Подписку оформляет юрист или адвокат из своего кабинета.", 403)
    return u, lw


# ---------------- API кабинета

@routes.get("/api/billing")
async def overview(request):
    u, lw = await lawyer_of(request)
    sub = await db.one("SELECT * FROM subscriptions WHERE user_id=?", (u["id"],))
    active = bool(sub and sub["plan"] == "pro" and (sub["until_at"] or 0) > db.now())
    orders = await db.all_("SELECT * FROM billing_orders WHERE user_id=? AND status!='new' ORDER BY created_at DESC LIMIT 20", (u["id"],))
    devices = await db.one("SELECT COUNT(*) AS n FROM devices WHERE user_id=? AND revoked_at IS NULL", (u["id"],))
    try:
        mode = provider().name
    except ApiError:
        mode = ""
    return web.json_response({"plans": list(plans().values()), "provider": mode,
                              "subscription": {"active": active, "until": sub["until_at"] if sub else None},
                              "devices": devices["n"], "advocate": lw["status"] == "advocate",
                              "orders": [order_public(o) for o in orders]})


@routes.post("/api/billing/checkout")
async def checkout(request):
    u, lw = await lawyer_of(request)
    limit("billing:" + str(u["id"]), 10, 600)
    data = await body(request)
    plan = plans().get(str(data.get("plan", "")))
    if not plan:
        raise ApiError("Выберите тариф.")
    prov = provider()
    order = {"id": str(uuid.uuid4()), "plan": plan["id"], "amount": plan["amount"], "days": plan["days"]}
    await db.execute("INSERT INTO billing_orders(id,user_id,plan,days,amount,provider,status,created_at) VALUES(?,?,?,?,?,?,'new',?)",
                     (order["id"], u["id"], plan["id"], plan["days"], plan["amount"], prov.name, db.now()))
    pid, url = await prov.create(order, u["email"], f"{config.site_url}/#/billing?order={order['id']}")
    await db.execute("UPDATE billing_orders SET payment_id=?,status='pending' WHERE id=?", (pid, order["id"]))
    return web.json_response({"order": order["id"], "url": url})


@routes.get("/api/billing/orders/{id}")
async def order_status(request):
    u, _ = await lawyer_of(request)
    o = await db.one("SELECT * FROM billing_orders WHERE id=? AND user_id=?", (request.match_info["id"], u["id"]))
    if not o:
        raise ApiError("Заказ не найден.", 404)
    if o["status"] == "pending" and request.query.get("check"):
        limit("billing-check:" + str(u["id"]), 30, 60)
        o = await apply(o["payment_id"]) or o
    return web.json_response(order_public(o))


# ---------------- уведомления кассы

async def dispatch(pid: str):
    """Применяет платёж к своему заказу: подписка Pro, документ или Лига Плюс."""
    if await apply(pid) is None:  # не подписка Pro — значит, заказ документа или Лига Плюс
        import documents
        import plus
        if await documents.apply_payment(pid) is None:
            await plus.apply(pid)


@routes.post("/api/v1/billing/notify")
async def notify(request):
    """Уведомление ЮKassa (payment.succeeded, payment.canceled, refund.succeeded) или учебной кассы.
    Ответ 200 — касса больше не повторяет; при ошибке отвечаем 500, и касса пришлёт ещё раз."""
    limit("billing-notify:" + request.remote, 120, 60)
    try:
        data = json.loads(await request.text())
        obj = data.get("object") or {}
        pid = obj.get("payment_id") if str(data.get("event", "")).startswith("refund.") else obj.get("id")
    except (ValueError, AttributeError):
        return web.json_response({"ok": False}, status=400)
    if not isinstance(pid, str) or not pid or len(pid) > 80:
        return web.json_response({"ok": False}, status=400)
    try:
        await dispatch(pid)
    except ApiError as e:
        log.warning("уведомление %s: %s", pid, e.message)
        return web.json_response({"ok": False}, status=500)
    return web.json_response({"ok": True})


@routes.post("/api/v1/billing/tbank")
async def notify_tbank(request):
    """Уведомление Т-Банка. Проверяем подпись, затем всё равно спрашиваем статус у банка (GetState).
    Банк ждёт в ответ ровно «OK», иначе повторяет уведомление."""
    import tbank
    limit("billing-notify:" + request.remote, 120, 60)
    try:
        data = json.loads(await request.text())
    except ValueError:
        return web.Response(text="bad request", status=400)
    if not isinstance(data, dict) or not tbank.verify(data):
        log.warning("уведомление Т-Банка с неверной подписью от %s", request.remote)
        return web.Response(text="bad token", status=403)
    pid = str(data.get("PaymentId", ""))
    if not pid or len(pid) > 80:
        return web.Response(text="bad request", status=400)
    try:
        await dispatch(pid)
    except ApiError as e:
        log.warning("уведомление Т-Банка %s: %s", pid, e.message)
        return web.Response(text="retry", status=500)
    return web.Response(text="OK")


# ---------------- учебная касса

TEST_PAGE = """<!doctype html><html lang="ru"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Учебная оплата</title><style>
body{{margin:0;font:16px/1.5 Manrope,system-ui,sans-serif;background:#f8faff;color:#17171a}}
main{{max-width:420px;margin:48px auto;padding:28px;background:#fff;border:1px solid #e1e7f1;border-radius:14px}}
.tag{{display:inline-block;padding:2px 10px;border-radius:99px;background:#fff3cd;color:#7a5600;font-size:13px}}
h1{{font-size:22px;margin:14px 0 4px}} .sum{{font-size:32px;font-weight:700;margin:12px 0}}
button{{width:100%;padding:14px;margin-top:10px;border:0;border-radius:10px;font:inherit;font-weight:600;cursor:pointer}}
.pay{{background:#0053fd;color:#fff}} .no{{background:#eef3ff;color:#1540b1}} p.m{{color:#586174;font-size:14px}}
</style></head><body><main>
<span class="tag">Учебная оплата: деньги не списываются</span>
<h1>{name}</h1><div class="sum">{amount} ₽</div>
<p class="m">Так выглядит шаг оплаты. На настоящем сайте здесь будет страница ЮKassa с картой и СБП.</p>
<div id="act">{buttons}</div><p class="m" id="msg" role="status"></p>
</main><script>
async function go(result){{
  document.querySelectorAll('button').forEach(b=>b.disabled=true);
  document.getElementById('msg').textContent='Отправляем уведомление сайту…';
  await fetch('/billing/test/{pid}',{{method:'POST',headers:{{'Content-Type':'application/json'}},body:JSON.stringify({{result}})}});
  location.href={back};
}}
</script></body></html>"""


@routes.get("/billing/test/{pid}")
async def test_page(request):
    p = await db.one("SELECT * FROM billing_test_payments WHERE id=?", (request.match_info["pid"],))
    if not p or config.billing_provider != "test":
        raise web.HTTPNotFound()
    o = await db.one("SELECT * FROM billing_orders WHERE id=?", (p["order_id"],))
    if o:
        name, back = plans()[o["plan"]]["name"], f"/#/billing?order={o['id']}"
    else:  # заказ документа
        o = await db.one("SELECT * FROM doc_orders WHERE id=?", (p["order_id"],))
        if o:
            name, back = f"Документ «{o['title']}»", f"/dokumenty/zakaz/{o['id']}?t={o['token']}"
        else:  # подписка Лига Плюс
            o = await db.one("SELECT * FROM plus_orders WHERE id=?", (p["order_id"],))
            if not o:
                raise web.HTTPNotFound()
            name, back = f"Подписка Лига Плюс на {'год' if o['period'] == 'year' else 'месяц'}", o["back"]
    buttons = ('<button class="pay" onclick="go(\'succeeded\')">Оплатить (учебно)</button>'
               '<button class="no" onclick="go(\'canceled\')">Отказаться от оплаты</button>') if p["status"] == "pending" else \
        f'<p>Платёж уже обработан: {"оплачен" if p["status"] == "succeeded" else p["status"]}.</p>'
    html = TEST_PAGE.format(name=name, amount=p["amount"], pid=p["id"], buttons=buttons, back=json.dumps(back))
    return web.Response(text=html, content_type="text/html", headers={"Cache-Control": "no-store"})


@routes.post("/billing/test/{pid}")
async def test_pay(request):
    """Кнопка учебной кассы: меняет статус платежа и, как настоящая касса, присылает уведомление на /api/v1/billing/notify."""
    if config.billing_provider != "test" or config.environment == "production":
        raise web.HTTPNotFound()
    pid = request.match_info["pid"]
    result = (await body(request)).get("result")
    if result not in ("succeeded", "canceled", "refunded"):
        raise ApiError("Неизвестный результат.")
    p = await db.one("SELECT * FROM billing_test_payments WHERE id=?", (pid,))
    if not p or (p["status"] != "pending" and result != "refunded") or (result == "refunded" and p["status"] != "succeeded"):
        raise ApiError("Платёж уже обработан.", 409)
    await db.execute("UPDATE billing_test_payments SET status=? WHERE id=?", (result, pid))
    event = {"succeeded": "payment.succeeded", "canceled": "payment.canceled", "refunded": "refund.succeeded"}[result]
    obj = {"payment_id": pid} if result == "refunded" else {"id": pid}
    payload = {"type": "notification", "event": event, "object": obj}
    host = config.host if config.host not in ("0.0.0.0", "::") else "127.0.0.1"
    try:  # настоящий HTTP-запрос, как от кассы, чтобы проверялся весь путь уведомления
        async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=10)) as s:
            async with s.post(f"http://{host}:{config.port}/api/v1/billing/notify", json=payload) as r:
                ok = r.status == 200
    except aiohttp.ClientError:
        ok = False
    if not ok:  # сервер слушает другой адрес (тесты): применяем напрямую
        if await apply(pid) is None:
            import documents
            import plus
            if await documents.apply_payment(pid) is None:
                await plus.apply(pid)
    return web.json_response({"ok": True})


@routes.get("/api/v1/entitlement-key")
async def entitlement_key(request):
    """Открытый ключ офлайн-подтверждений — только для учебного стенда. В рабочей программе ключ вшит,
    иначе подставной сервер мог бы выдать свой ключ и свои подтверждения Pro."""
    import os
    path = os.getenv("ENTITLEMENT_KEY_FILE", "")
    if config.environment == "production" or not path:
        raise web.HTTPNotFound()
    from pathlib import Path
    from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat, load_pem_private_key
    raw = load_pem_private_key(Path(path).read_bytes(), password=None).public_key().public_bytes(Encoding.Raw, PublicFormat.Raw)
    import base64
    return web.json_response({"key": base64.urlsafe_b64encode(raw).decode().rstrip("="), "demo": True})
