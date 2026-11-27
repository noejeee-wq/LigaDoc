"""База SQLite и вся логика данных: пользователи, юристы, заявки, отзывы, рейтинг."""

import secrets
import time
import asyncio
from contextlib import asynccontextmanager

import aiosqlite

_db: aiosqlite.Connection | None = None
_lock = None
_owner = None


@asynccontextmanager
async def transaction():
    """Serialize whole business transactions, including legacy writes."""
    global _owner
    task = asyncio.current_task()
    if _owner is task:
        yield
        return
    async with _lock:
        _owner = task
        try:
            await _db.execute("BEGIN IMMEDIATE")
            yield
            await _db.commit()
        except BaseException:
            await _db.rollback()
            raise
        finally:
            _owner = None


@asynccontextmanager
async def access():
    if _owner is asyncio.current_task():
        yield
    else:
        async with _lock:
            yield

# Рейтинг: байесовское среднее. Пока отзывов мало, оценка тянется к PRIOR,
# поэтому юрист с одной пятёркой не обгоняет юриста с двадцатью отзывами по 4,8.
PRIOR = 4.0
PRIOR_WEIGHT = 3

SCHEMA = """
PRAGMA journal_mode=WAL;
PRAGMA foreign_keys=ON;
CREATE TABLE IF NOT EXISTS users (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    email TEXT UNIQUE NOT NULL,
    pass_hash TEXT NOT NULL,
    name TEXT NOT NULL,
    phone TEXT,
    role TEXT NOT NULL DEFAULT 'client',      -- client | lawyer | admin
    confirmed_at INTEGER,
    blocked INTEGER DEFAULT 0,
    created_at INTEGER
);
CREATE TABLE IF NOT EXISTS tokens (
    token TEXT PRIMARY KEY,
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    kind TEXT NOT NULL,                        -- confirm | reset | session
    expires_at INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS oauth_attempts (
    state TEXT PRIMARY KEY,
    binding TEXT NOT NULL,
    provider TEXT NOT NULL,
    verifier TEXT NOT NULL,
    mode TEXT NOT NULL,
    expires_at INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS oauth_identities (
    issuer TEXT NOT NULL,
    subject TEXT NOT NULL,
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    PRIMARY KEY (issuer, subject)
);
CREATE TABLE IF NOT EXISTS lawyers (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER UNIQUE NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    full_name TEXT NOT NULL,
    status TEXT NOT NULL,                      -- advocate | lawyer
    reg_number TEXT,
    city TEXT NOT NULL,
    specs TEXT NOT NULL,
    about TEXT,
    moderation TEXT DEFAULT 'pending',         -- pending | approved | rejected | blocked
    reject_reason TEXT,
    on_duty INTEGER DEFAULT 0,
    plan TEXT DEFAULT 'free',                  -- тариф не влияет на место в выдаче
    created_at INTEGER
);
CREATE TABLE IF NOT EXISTS requests (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    kind TEXT NOT NULL,                        -- consult | emergency
    client_user_id INTEGER REFERENCES users(id),
    guest_token TEXT,                          -- ссылка на статус экстренной заявки без входа
    lawyer_id INTEGER REFERENCES lawyers(id),
    status TEXT DEFAULT 'new',                 -- new | accepted | arrived | done | declined | cancelled
    situation TEXT, for_whom TEXT,
    lat REAL, lon REAL, address TEXT, moved_at INTEGER,
    contact_name TEXT, phone TEXT,
    text TEXT,
    escalated INTEGER DEFAULT 0,
    ip TEXT,
    created_at INTEGER, accepted_at INTEGER, arrived_at INTEGER, done_at INTEGER
);
CREATE TABLE IF NOT EXISTS reviews (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    request_id INTEGER UNIQUE NOT NULL REFERENCES requests(id),
    lawyer_id INTEGER NOT NULL REFERENCES lawyers(id),
    client_user_id INTEGER NOT NULL REFERENCES users(id),
    stars INTEGER NOT NULL,
    text TEXT,
    status TEXT DEFAULT 'published',           -- published | pending | hidden
    lawyer_reply TEXT,
    created_at INTEGER
);
CREATE TABLE IF NOT EXISTS outbox (               -- журнал писем: что и кому отправлено
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    to_addr TEXT, subject TEXT, body TEXT, sent INTEGER, error TEXT, created_at INTEGER
);
CREATE TABLE IF NOT EXISTS push_subs (            -- подписки на push-уведомления: одна на браузер
    endpoint TEXT PRIMARY KEY,
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    p256dh TEXT NOT NULL,
    auth TEXT NOT NULL,
    device TEXT,
    created_at INTEGER,
    last_ok INTEGER
);
CREATE INDEX IF NOT EXISTS ix_push_user ON push_subs(user_id);
CREATE INDEX IF NOT EXISTS ix_req_status ON requests(kind, status);
CREATE INDEX IF NOT EXISTS ix_req_lawyer ON requests(lawyer_id);
CREATE INDEX IF NOT EXISTS ix_req_client ON requests(client_user_id);
CREATE INDEX IF NOT EXISTS ix_rev_lawyer ON reviews(lawyer_id, status);
"""


def now() -> int:
    return int(time.time())


def normalize_city(city: str) -> str:
    return " ".join(city.strip().split()).title()


async def init(path: str) -> None:
    global _db, _lock, _owner
    _lock, _owner = asyncio.Lock(), None
    _db = await aiosqlite.connect(path)
    _db.row_factory = aiosqlite.Row
    await _db.create_function('casefold', 1, lambda value: str(value or '').casefold(), deterministic=True)
    await _db.executescript(SCHEMA)
    await _db.commit()
    import integration_schema
    await integration_schema.migrate(_db)
    import platform_schema
    await platform_schema.migrate(_db)
    import billing
    await billing.migrate(_db)
    import documents
    await documents.migrate(_db)
    import promo
    await promo.migrate(_db)
    import plus
    await plus.migrate(_db)
    import ai_service
    await ai_service.migrate(_db)
    import ai_docs
    await ai_docs.migrate(_db)
    import helper
    await helper.migrate(_db)
    import privacy
    await privacy.migrate(_db)
    import security
    await security.migrate(_db)
    import ratelimit
    await ratelimit.migrate(_db)
    await _migrate_quick_sos(_db)


async def _migrate_quick_sos(conn) -> None:
    """0.15.0: срочная заявка ищет адвоката по городу, а не выезд по координатам."""
    cols = {r[1] for r in await (await conn.execute("PRAGMA table_info(requests)")).fetchall()}
    if "city" not in cols:
        await conn.execute("ALTER TABLE requests ADD COLUMN city TEXT")
    done = await (await conn.execute("SELECT 1 FROM schema_migrations WHERE version=15")).fetchone()
    if not done:
        # Раньше заявки получали только адвокаты «на дежурстве»; теперь приём включён у всех адвокатов
        await conn.execute("UPDATE lawyers SET on_duty=1 WHERE moderation='approved' AND status='advocate'")
        await conn.execute("INSERT INTO schema_migrations(version, applied_at) VALUES(15, ?)", (now(),))
    await conn.commit()


async def close() -> None:
    global _db
    if _db:
        await _db.close()
        _db = None


async def one(sql, args=()):
    async with access():
        async with _db.execute(sql, args) as cur:
            return await cur.fetchone()


async def all_(sql, args=()):
    async with access():
        async with _db.execute(sql, args) as cur:
            return await cur.fetchall()


async def execute(sql, args=()) -> int:
    """INSERT возвращает id новой строки, UPDATE/DELETE — число изменённых строк."""
    async with access():
        cur = await _db.execute(sql, args)
        if _owner is not asyncio.current_task():
            await _db.commit()
        return cur.lastrowid if sql.lstrip().upper().startswith("INSERT") else cur.rowcount


# ---------- пользователи и токены ----------

async def create_user(email, pass_hash, name, phone, role) -> int:
    return await execute(
        "INSERT INTO users (email, pass_hash, name, phone, role, created_at) VALUES (?,?,?,?,?,?)",
        (email, pass_hash, name, phone, role, now()),
    )


async def user_by_email(email: str):
    return await one("SELECT * FROM users WHERE email=?", (email,))


async def user_by_id(user_id: int):
    return await one("SELECT * FROM users WHERE id=?", (user_id,))


async def confirm_user(user_id: int) -> None:
    await execute("UPDATE users SET confirmed_at=COALESCE(confirmed_at, ?) WHERE id=?", (now(), user_id))


async def set_password(user_id: int, pass_hash: str) -> None:
    await execute("UPDATE users SET pass_hash=? WHERE id=?", (pass_hash, user_id))


async def set_user_phone(user_id: int, phone: str) -> None:
    await execute("UPDATE users SET phone=? WHERE id=?", (phone, user_id))


async def new_token(user_id: int, kind: str, ttl: int) -> str:
    token = secrets.token_urlsafe(32)
    await execute("INSERT INTO tokens (token, user_id, kind, expires_at, created_at) VALUES (?,?,?,?,?)",
                  (token, user_id, kind, now() + ttl, now()))
    return token


async def use_token(token: str, kind: str, consume: bool = True):
    row = await one("SELECT * FROM tokens WHERE token=? AND kind=? AND expires_at>?", (token, kind, now()))
    if row and consume:
        await execute("DELETE FROM tokens WHERE token=?", (token,))
    return row


async def drop_tokens(user_id: int, kind: str) -> None:
    await execute("DELETE FROM tokens WHERE user_id=? AND kind=?", (user_id, kind))


async def cleanup_tokens() -> None:
    await execute("DELETE FROM tokens WHERE expires_at<=?", (now(),))


# ---------- юристы ----------

async def create_lawyer(user_id, full_name, status, reg_number, city, specs, about) -> int:
    return await execute(
        "INSERT INTO lawyers (user_id, full_name, status, reg_number, city, specs, about, created_at) "
        "VALUES (?,?,?,?,?,?,?,?)",
        (user_id, full_name, status, reg_number, normalize_city(city), ",".join(specs), about, now()),
    )


async def lawyer_by_user(user_id: int):
    return await one("SELECT * FROM lawyers WHERE user_id=?", (user_id,))


async def lawyer(lawyer_id: int):
    return await one("SELECT l.*, u.email, u.phone, u.confirmed_at FROM lawyers l JOIN users u ON u.id=l.user_id WHERE l.id=?", (lawyer_id,))


async def set_moderation(lawyer_id: int, value: str, reason: str | None = None) -> None:
    # После одобрения адвокат сразу получает срочные заявки своего города (выключить можно в кабинете)
    await execute("UPDATE lawyers SET moderation=?, reject_reason=?, "
                  "on_duty=CASE WHEN ?='approved' THEN (CASE WHEN status='advocate' AND moderation<>'approved' THEN 1 ELSE on_duty END) ELSE 0 END WHERE id=?",
                  (value, reason, value, lawyer_id))


async def set_duty(lawyer_id: int, on: bool) -> None:
    await execute("UPDATE lawyers SET on_duty=? WHERE id=?", (1 if on else 0, lawyer_id))


async def cities() -> list[str]:
    rows = await all_(
        "SELECT l.city, COUNT(*) c FROM lawyers l JOIN users u ON u.id=l.user_id "
        "WHERE l.moderation='approved' AND u.confirmed_at IS NOT NULL AND u.blocked=0 GROUP BY l.city ORDER BY c DESC, l.city"
    )
    return [r["city"] for r in rows]


_STATS = """
SELECT l.*,
  (SELECT COUNT(*) FROM reviews r WHERE r.lawyer_id=l.id AND r.status='published') AS n_rev,
  (SELECT COALESCE(SUM(stars),0) FROM reviews r WHERE r.lawyer_id=l.id AND r.status='published') AS sum_rev,
  (SELECT COUNT(*) FROM requests q WHERE q.lawyer_id=l.id AND q.status='done') AS n_done,
  (SELECT AVG(accepted_at - created_at) FROM requests q WHERE q.lawyer_id=l.id AND q.accepted_at IS NOT NULL) AS avg_resp,
  -- подписка Pro: только отметка в карточке, в сортировке не участвует
  EXISTS(SELECT 1 FROM subscriptions s WHERE s.user_id=l.user_id AND s.plan='pro'
         AND s.until_at > CAST(strftime('%s','now') AS INTEGER)) AS pro_active
FROM lawyers l JOIN users u ON u.id=l.user_id
"""


def with_rating(row) -> dict:
    d = dict(row)
    n, s = d["n_rev"], d["sum_rev"]
    d["avg"] = s / n if n else None
    d["score"] = (PRIOR * PRIOR_WEIGHT + s) / (PRIOR_WEIGHT + n)
    d["resp_min"] = max(1, round(d["avg_resp"] / 60)) if d["avg_resp"] is not None else None
    return d


async def search_lawyers(city: str, spec: str) -> list[dict]:
    where = ["l.moderation='approved'", "u.confirmed_at IS NOT NULL", 'u.blocked=0']
    params = []
    if city:
        where.append('l.city=?'); params.append(city)
    if spec:
        where.append("(',' || l.specs || ',') LIKE ?"); params.append(f'%,{spec},%')
    rows = await all_(_STATS + ' WHERE ' + ' AND '.join(where), params)
    items = [with_rating(r) for r in rows]
    # Сортировка только по качеству: рейтинг, затем скорость ответа. Тариф не участвует.
    items.sort(key=lambda d: (-d["score"], d["resp_min"] if d["resp_min"] is not None else 10**6))
    return items


_VISIBLE = "l.moderation='approved' AND u.confirmed_at IS NOT NULL AND u.blocked=0"


async def public_stats() -> dict:
    """Цифры для главной: только опубликованные анкеты и опубликованные отзывы."""
    row = await one(
        "SELECT COUNT(*) n, COUNT(DISTINCT l.city) cities, SUM(l.status='advocate') advocates "
        "FROM lawyers l JOIN users u ON u.id=l.user_id WHERE " + _VISIBLE)
    rev = await one(
        "SELECT COUNT(*) n, AVG(r.stars) avg FROM reviews r JOIN lawyers l ON l.id=r.lawyer_id JOIN users u ON u.id=l.user_id "
        "WHERE r.status='published' AND " + _VISIBLE)
    done = await one(
        "SELECT COUNT(*) n FROM requests q JOIN lawyers l ON l.id=q.lawyer_id JOIN users u ON u.id=l.user_id "
        "WHERE q.status='done' AND " + _VISIBLE)
    return {"lawyers": row["n"] or 0, "advocates": row["advocates"] or 0, "cities": row["cities"] or 0,
            "reviews": rev["n"] or 0, "rating": round(rev["avg"], 1) if rev["avg"] is not None else None,
            "done": done["n"] or 0}


async def latest_reviews(limit: int = 6) -> list:
    """Последние опубликованные отзывы с текстом — все оценки, без отбора по звёздам."""
    return await all_(
        "SELECT r.id, r.stars, r.text, r.created_at, q.kind, l.id lawyer_id, l.full_name, l.status, l.city "
        "FROM reviews r JOIN requests q ON q.id=r.request_id JOIN lawyers l ON l.id=r.lawyer_id JOIN users u ON u.id=l.user_id "
        "WHERE r.status='published' AND r.text IS NOT NULL AND TRIM(r.text)<>'' AND " + _VISIBLE +
        " ORDER BY r.created_at DESC, r.id DESC LIMIT ?", (limit,))


async def lawyer_card(lawyer_id: int) -> dict | None:
    row = await one(_STATS + " WHERE l.id=?", (lawyer_id,))
    return with_rating(row) if row else None


# Срочные заявки (с 0.15.0 — быстрый поиск адвоката по городу): получают все одобренные адвокаты города,
# у которых в кабинете включён приём срочных заявок (on_duty, по умолчанию включён).
_DUTY = "l.moderation='approved' AND l.status='advocate' AND l.on_duty=1 AND u.blocked=0"


async def duty_lawyer_emails(city: str | None = None) -> list[str]:
    rows = await all_("SELECT u.email FROM lawyers l JOIN users u ON u.id=l.user_id WHERE " + _DUTY
                      + (" AND l.city=?" if city else ""), (city,) if city else ())
    return [r["email"] for r in rows]


async def lawyers_by_moderation(value: str) -> list:
    return await all_(
        "SELECT l.*, u.email, u.phone, u.confirmed_at FROM lawyers l JOIN users u ON u.id=l.user_id "
        "WHERE l.moderation=? ORDER BY l.id DESC LIMIT 200", (value,))


# ---------- заявки ----------

async def create_request(kind: str, **fields) -> int:
    fields.update(kind=kind, created_at=now())
    cols = ", ".join(fields)
    marks = ", ".join("?" for _ in fields)
    return await execute(f"INSERT INTO requests ({cols}) VALUES ({marks})", tuple(fields.values()))


async def request(request_id: int):
    return await one("SELECT * FROM requests WHERE id=?", (request_id,))


async def accept_request(request_id: int, lawyer_id: int) -> bool:
    """Атомарно закрепляет заявку. Из нескольких адвокатов выигрывает первый нажавший."""
    return await execute(
        "UPDATE requests SET status='accepted', lawyer_id=?, accepted_at=? "
        "WHERE id=? AND status='new' AND (lawyer_id IS NULL OR lawyer_id=?)",
        (lawyer_id, now(), request_id, lawyer_id),
    ) > 0


async def set_status(request_id: int, status: str, allowed_from: tuple[str, ...]) -> bool:
    ts = {"arrived": "arrived_at", "done": "done_at"}.get(status)
    extra = f", {ts}={now()}" if ts else ""
    marks = ",".join("?" for _ in allowed_from)
    return await execute(
        f"UPDATE requests SET status=?{extra} WHERE id=? AND status IN ({marks})",
        (status, request_id, *allowed_from),
    ) > 0


async def client_requests(user_id: int) -> list:
    return await all_(
        "SELECT q.*, l.full_name AS lawyer_name, l.reg_number AS lawyer_reg, l.status AS lawyer_status, "
        "u.phone AS lawyer_phone, u.email AS lawyer_email, r.id AS review_id, r.stars AS review_stars "
        "FROM requests q LEFT JOIN lawyers l ON l.id=q.lawyer_id LEFT JOIN users u ON u.id=l.user_id "
        "LEFT JOIN reviews r ON r.request_id=q.id WHERE q.client_user_id=? ORDER BY q.id DESC LIMIT 50",
        (user_id,),
    )


async def lawyer_requests(lawyer_id: int) -> list:
    return await all_(
        "SELECT q.*, u.name AS client_name, u.email AS client_email, u.phone AS client_phone "
        "FROM requests q LEFT JOIN users u ON u.id=q.client_user_id "
        "WHERE q.lawyer_id=? AND q.status IN ('new','accepted','arrived') ORDER BY q.id DESC LIMIT 50",
        (lawyer_id,),
    )


async def open_emergencies(city: str | None = None) -> list:
    """Непринятые срочные заявки. Адвокат видит заявки своего города; старые заявки без города — все."""
    if city:
        return await all_("SELECT * FROM requests WHERE kind='emergency' AND status='new' AND (city=? OR city IS NULL) "
                          "ORDER BY id DESC LIMIT 50", (city,))
    return await all_("SELECT * FROM requests WHERE kind='emergency' AND status='new' ORDER BY id DESC LIMIT 50")


async def active_emergencies() -> list:
    return await all_(
        "SELECT q.*, l.full_name AS lawyer_name FROM requests q LEFT JOIN lawyers l ON l.id=q.lawyer_id "
        "WHERE q.kind='emergency' AND q.status IN ('new','accepted','arrived') ORDER BY q.id DESC LIMIT 100")


async def recent_emergencies(field: str, value: str, seconds: int = 3600) -> int:
    """Сколько экстренных заявок за последний час с этого телефона или IP-адреса."""
    assert field in ("ip", "phone")
    row = await one(f"SELECT COUNT(*) c FROM requests WHERE kind='emergency' AND created_at>=? AND {field}=?",
                    (now() - seconds, value))
    return row["c"]


async def stale_emergencies(minutes: int) -> list:
    return await all_(
        "SELECT * FROM requests WHERE kind='emergency' AND status='new' AND escalated=0 AND created_at<=?",
        (now() - minutes * 60,),
    )


async def mark_escalated(request_id: int) -> None:
    await execute("UPDATE requests SET escalated=1 WHERE id=?", (request_id,))


async def update_location(request_id: int, lat: float, lon: float) -> None:
    await execute("UPDATE requests SET lat=?, lon=?, moved_at=? WHERE id=?", (lat, lon, now(), request_id))


# ---------- отзывы ----------

async def add_review(request_id, lawyer_id, client_user_id, stars, text) -> tuple[int, str]:
    # Оценки 1–2 публикуются после проверки модератором: так отсекаются ошибки и сведение счётов
    status = "pending" if stars <= 2 else "published"
    rid = await execute(
        "INSERT INTO reviews (request_id, lawyer_id, client_user_id, stars, text, status, created_at) "
        "VALUES (?,?,?,?,?,?,?)",
        (request_id, lawyer_id, client_user_id, stars, text, status, now()),
    )
    return rid, status


async def review(review_id: int):
    return await one("SELECT * FROM reviews WHERE id=?", (review_id,))


async def review_for_request(request_id: int):
    return await one("SELECT * FROM reviews WHERE request_id=?", (request_id,))


async def set_review_status(review_id: int, status: str) -> None:
    await execute("UPDATE reviews SET status=? WHERE id=?", (status, review_id))


async def reply_review(review_id: int, text: str) -> None:
    await execute("UPDATE reviews SET lawyer_reply=? WHERE id=?", (text, review_id))


async def lawyer_reviews(lawyer_id: int, limit: int = 5) -> list:
    return await all_(
        "SELECT r.*, q.kind FROM reviews r JOIN requests q ON q.id=r.request_id "
        "WHERE r.lawyer_id=? AND r.status='published' ORDER BY r.created_at DESC, r.id DESC LIMIT ?",
        (lawyer_id, limit),
    )


async def reviews_without_reply(lawyer_id: int) -> list:
    return await all_(
        "SELECT * FROM reviews WHERE lawyer_id=? AND status='published' AND lawyer_reply IS NULL "
        "ORDER BY id DESC LIMIT 20", (lawyer_id,))


async def pending_reviews() -> list:
    return await all_(
        "SELECT r.*, l.full_name AS lawyer_name FROM reviews r JOIN lawyers l ON l.id=r.lawyer_id "
        "WHERE r.status='pending' ORDER BY r.id DESC LIMIT 100")


async def review_distribution(lawyer_id: int) -> dict[int, int]:
    rows = await all_(
        "SELECT stars, COUNT(*) c FROM reviews WHERE lawyer_id=? AND status='published' GROUP BY stars", (lawyer_id,))
    dist = {i: 0 for i in range(1, 6)}
    for r in rows:
        dist[r["stars"]] = r["c"]
    return dist


# ---------- push-подписки ----------

async def save_push(user_id, endpoint, p256dh, auth, device) -> None:
    await execute(
        "INSERT INTO push_subs (endpoint, user_id, p256dh, auth, device, created_at) VALUES (?,?,?,?,?,?) "
        "ON CONFLICT(endpoint) DO UPDATE SET user_id=excluded.user_id, p256dh=excluded.p256dh, "
        "auth=excluded.auth, device=excluded.device",
        (endpoint, user_id, p256dh, auth, device, now()),
    )


async def drop_push(endpoint: str, user_id: int | None = None) -> None:
    if user_id is None:
        await execute("DELETE FROM push_subs WHERE endpoint=?", (endpoint,))
    else:
        await execute("DELETE FROM push_subs WHERE endpoint=? AND user_id=?", (endpoint, user_id))


async def push_subs_for(user_ids: list[int]) -> list:
    if not user_ids:
        return []
    marks = ",".join("?" for _ in user_ids)
    return await all_(f"SELECT * FROM push_subs WHERE user_id IN ({marks})", tuple(user_ids))


async def push_count(user_id: int) -> int:
    return (await one("SELECT COUNT(*) c FROM push_subs WHERE user_id=?", (user_id,)))["c"]


async def push_ok(endpoint: str) -> None:
    await execute("UPDATE push_subs SET last_ok=? WHERE endpoint=?", (now(), endpoint))


async def duty_lawyer_user_ids(city: str | None = None) -> list[int]:
    rows = await all_("SELECT l.user_id FROM lawyers l JOIN users u ON u.id=l.user_id WHERE " + _DUTY
                      + (" AND l.city=?" if city else ""), (city,) if city else ())
    return [r["user_id"] for r in rows]


async def advocate_cities() -> list[dict]:
    """Города, где есть адвокаты, принимающие срочные заявки, и сколько их: подсказка в форме."""
    rows = await all_("SELECT l.city, COUNT(*) c FROM lawyers l JOIN users u ON u.id=l.user_id WHERE " + _DUTY
                      + " AND u.confirmed_at IS NOT NULL GROUP BY l.city ORDER BY c DESC, l.city")
    return [{"city": r["city"], "count": r["c"]} for r in rows]


async def admin_user_ids() -> list[int]:
    return [r["id"] for r in await all_("SELECT id FROM users WHERE role='admin' AND blocked=0")]


# ---------- почта и статистика ----------

async def log_mail(to_addr, subject, body, sent, error=None) -> None:
    await execute("INSERT INTO outbox (to_addr, subject, body, sent, error, created_at) VALUES (?,?,?,?,?,?)",
                  (to_addr, subject, body, 1 if sent else 0, error, now()))


async def stats() -> dict:
    async def c(sql):
        return (await one(sql))["c"]
    return {
        "users": await c("SELECT COUNT(*) c FROM users WHERE role='client'"),
        "lawyers": await c("SELECT COUNT(*) c FROM lawyers WHERE moderation='approved'"),
        "pending": await c("SELECT COUNT(*) c FROM lawyers l JOIN users u ON u.id=l.user_id WHERE l.moderation='pending' AND u.confirmed_at IS NOT NULL"),
        "on_duty": await c("SELECT COUNT(*) c FROM lawyers WHERE on_duty=1 AND moderation='approved' AND status='advocate'"),
        "emergency": await c("SELECT COUNT(*) c FROM requests WHERE kind='emergency'"),
        "consult": await c("SELECT COUNT(*) c FROM requests WHERE kind='consult'"),
        "reviews": await c("SELECT COUNT(*) c FROM reviews WHERE status='published'"),
    }
