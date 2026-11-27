"""Промокоды на документы и пакеты: процент или сумма скидки, «только на первый документ», подарочные коды на одно использование.

Скидка считается при оформлении заказа и записывается в заказ (doc_orders.promo_code, doc_orders.discount), дальше касса получает
уже сниженную сумму. Использование резервируется сразу при оформлении; заказ, который так и не оплатили, освобождает код,
когда сервис удаляет его черновик (documents.cleanup). На подписку и нейросетевые черновики промокоды не действуют."""
import re
import secrets

from aiohttp import web

import db
from auth import ApiError, body, client_ip, limit, require_role

routes = web.RouteTableDef()
KINDS = {"percent": "Процент", "amount": "Сумма"}
SCHEMA = """
CREATE TABLE IF NOT EXISTS promo_codes(
 code TEXT PRIMARY KEY, kind TEXT NOT NULL, value INTEGER NOT NULL, first_only INTEGER NOT NULL DEFAULT 0,
 max_uses INTEGER NOT NULL DEFAULT 0, used INTEGER NOT NULL DEFAULT 0, expires_at INTEGER NOT NULL DEFAULT 0,
 active INTEGER NOT NULL DEFAULT 1, note TEXT NOT NULL DEFAULT '', created_at INTEGER NOT NULL);
"""
ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
BAD = "Такого промокода нет или он уже не действует."


async def migrate(conn):
    await conn.executescript(SCHEMA)
    cols = {row[1] for row in await (await conn.execute("PRAGMA table_info(doc_orders)")).fetchall()}
    if "promo_code" not in cols:
        await conn.execute("ALTER TABLE doc_orders ADD COLUMN promo_code TEXT")
    if "discount" not in cols:
        await conn.execute("ALTER TABLE doc_orders ADD COLUMN discount INTEGER NOT NULL DEFAULT 0")
    await conn.commit()


def norm(code) -> str:
    return re.sub(r"[^A-Z0-9А-ЯЁ-]", "", str(code or "").upper().replace(" ", ""))[:32]


def discount_for(promo: dict, price: int) -> int:
    off = round(price * promo["value"] / 100) if promo["kind"] == "percent" else promo["value"]
    return max(0, min(price, int(off)))


async def _first_purchase(email: str, user_id: int | None) -> bool:
    row = await db.one("SELECT COUNT(*) n FROM doc_orders WHERE status='paid' AND (lower(email)=lower(?) OR user_id=?)",
                       (email, user_id if user_id is not None else -1))
    return not row["n"]


async def find(code: str, price: int, email: str, user_id: int | None) -> dict:
    """Проверяет код для заказа на сумму price. Бросает ApiError с понятным текстом."""
    code = norm(code)
    if not code:
        raise ApiError(BAD, 400)
    p = await db.one("SELECT * FROM promo_codes WHERE code=?", (code,))
    if not p or not p["active"] or (p["expires_at"] and p["expires_at"] < db.now()) or (p["max_uses"] and p["used"] >= p["max_uses"]):
        raise ApiError(BAD, 400)
    if price <= 0:
        raise ApiError("Этот документ бесплатный: промокод не нужен.", 400)
    if p["first_only"]:
        if not email:
            raise ApiError("Укажите почту: код действует на первый документ, это проверяется по ней.", 400)
        if not await _first_purchase(email, user_id):
            raise ApiError("Этот код действует только на первый документ, а у вас уже есть оплаченные.", 400)
    off = discount_for(p, price)
    if off <= 0:
        raise ApiError(BAD, 400)
    return {"code": code, "discount": off, "amount": price - off, "kind": p["kind"], "value": p["value"], "first_only": bool(p["first_only"])}


async def reserve(code: str) -> bool:
    """Занимает одно использование. False, если код успели израсходовать."""
    return bool(await db.execute("UPDATE promo_codes SET used=used+1 WHERE code=? AND active=1 AND (max_uses=0 OR used<max_uses)", (code,)))


async def release_stale(before: int):
    """Освобождает коды у неоплаченных заказов, которые сервис сейчас удалит."""
    await db.execute("UPDATE promo_codes SET used=MAX(0,used-1) WHERE code IN ("
                     "SELECT promo_code FROM doc_orders WHERE status IN ('new','canceled') AND payment_id IS NULL AND created_at<? AND promo_code IS NOT NULL)", (before,))


@routes.post("/api/docs/promo")
async def check_api(request):
    limit("promo:" + client_ip(request), 30, 600, "Слишком много попыток ввода кода. Повторите позже.")
    import documents
    data = await body(request)
    d = await documents.get_doc(str(data.get("slug") or ""), "client")
    if not d:
        raise ApiError("Документ не найден.", 404)
    from auth import clean_email, user
    u = user(request)
    email = clean_email(str(data.get("email") or (u["email"] if u else ""))) or ""
    return web.json_response(await find(data.get("code"), int(d["price"]), email, u["id"] if u else None))


# ------------------------------------------------------------------ панель
def gen_code() -> str:
    return "LIGA-" + "".join(secrets.choice(ALPHABET) for _ in range(4)) + "-" + "".join(secrets.choice(ALPHABET) for _ in range(4))


@routes.get("/api/admin/promo")
async def admin_list(request):
    require_role(request, "admin")
    rows = await db.all_("SELECT * FROM promo_codes ORDER BY created_at DESC LIMIT 300")
    return web.json_response({"codes": [dict(r) for r in rows]})


@routes.post("/api/admin/promo")
async def admin_create(request):
    require_role(request, "admin")
    data = await body(request)
    kind = data.get("kind")
    if kind not in KINDS:
        raise ApiError("Выберите вид скидки.", 400)
    try:
        value = int(data.get("value"))
    except (TypeError, ValueError):
        raise ApiError("Укажите размер скидки числом.", 400)
    if kind == "percent" and not 1 <= value <= 100:
        raise ApiError("Процент от 1 до 100.", 400)
    if kind == "amount" and not 1 <= value <= 100000:
        raise ApiError("Сумма скидки от 1 до 100 000 ₽.", 400)
    first_only = 1 if data.get("first_only") else 0
    try:
        max_uses = max(0, min(int(data.get("max_uses") or 0), 1_000_000))
        days = max(0, min(int(data.get("days") or 0), 3650))
        count = max(1, min(int(data.get("count") or 1), 100))
    except (TypeError, ValueError):
        raise ApiError("Проверьте числа в полях.", 400)
    custom = norm(data.get("code"))
    if custom and count > 1:
        raise ApiError("Свой код можно выпустить только один.", 400)
    note = str(data.get("note") or "")[:200]
    now = db.now()
    made = []
    for _ in range(count):
        code = custom or gen_code()
        if await db.one("SELECT 1 x FROM promo_codes WHERE code=?", (code,)):
            if custom:
                raise ApiError("Такой код уже есть.", 409)
            code = gen_code()
        await db.execute("INSERT INTO promo_codes(code,kind,value,first_only,max_uses,used,expires_at,active,note,created_at) VALUES(?,?,?,?,?,0,?,1,?,?)",
                         (code, kind, value, first_only, max_uses, now + days * 86400 if days else 0, note, now))
        made.append(code)
    return web.json_response({"codes": made})


@routes.post("/api/admin/promo/{code}/toggle")
async def admin_toggle(request):
    require_role(request, "admin")
    code = norm(request.match_info["code"])
    p = await db.one("SELECT active FROM promo_codes WHERE code=?", (code,))
    if not p:
        raise ApiError("Код не найден.", 404)
    await db.execute("UPDATE promo_codes SET active=? WHERE code=?", (0 if p["active"] else 1, code))
    return web.json_response({"active": not p["active"]})
