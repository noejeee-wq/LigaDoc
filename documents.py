"""Документы на сайте: каталог для клиентов (анкета → документ по шаблону → разовая оплата → Word)
и библиотека шаблонов для юристов (скачивание Word).

Исходные тексты лежат в content/documents (клиентские) и content/templates (шаблоны из ЛИГА Практики).
При запуске они переносятся в таблицу doc_templates; дальше документы правятся в панели администратора.
Документ, исправленный в панели, при обновлении сайта не перезаписывается (поле edited).

Ответы анкеты и текст заказа хранятся 30 дней (DOC_KEEP_DAYS), потом стираются: остаются сумма и статус для учёта.
С 0.12.2 собранный по шаблону текст дорабатывает нейросеть (ai_docs.polish_order), если она включена в панели;
при сбое остаётся текст по шаблону.
"""
import asyncio
import hashlib
import json
import re
import logging
import secrets
import uuid
from pathlib import Path

from aiohttp import web

import db
import docgen
import mailer
from auth import ApiError, body, client_ip, limit, require_login, require_role, user
from config import config

log = logging.getLogger("liga.documents")
routes = web.RouteTableDef()
HERE = Path(__file__).parent
CLIENT_DIR = HERE / "content" / "documents"
LAWYER_DIR = HERE / "content" / "templates"
DAY = 86400

# Разделы каталога для клиентов: порядок кнопок на странице /dokumenty
CATEGORIES = [
    ("pretenzii", "Претензии"), ("v-sud", "В суд"), ("zhaloby", "Жалобы"), ("zayavleniya", "Заявления"),
    ("rabota", "Работа"), ("dogovory", "Договоры"), ("raspiski", "Расписки"), ("doverennosti", "Доверенности"),
    ("soglasheniya", "Соглашения"),
    ("semya", "Семья и дети"), ("nasledstvo", "Наследство"), ("nedvizhimost", "Недвижимость"), ("avto", "Авто и ДТП"),
    ("gosorgany", "Госорганы и льготы"), ("biznes", "ИП и бизнес"),
]
CATEGORY_NAMES = dict(CATEGORIES)
TIERS = {"simple": "простой", "standard": "обычный", "complex": "сложный"}

# Разделы библиотеки шаблонов: как в «Документах» ЛИГА Практики (stage_order шаблона → раздел)
SECTIONS = [
    ("Соглашение, ордер и адвокатское производство", (0, 1)),
    ("Договор с клиентом, доверенность, документы", (20,)),
    ("Адвокатские запросы и сбор сведений", (2,)),
    ("Защита на досудебной стадии: ходатайства и заявления", (3, 4)),
    ("Жалобы на действия и решения (ст. 124, 125 УПК РФ)", (5,)),
    ("Защита в суде и обжалование приговора", (6, 7)),
    ("Гражданский иск, реабилитация, новые обстоятельства", (11,)),
    ("Гражданские и трудовые споры", (8, 9)),
    ("Досудебное урегулирование и обращения", (21,)),
    ("Исковые заявления: долги, потребители, ДТП, семья, наследство", (22,)),
    ("Ходатайства и заявления в суде", (23,)),
    ("Судебный приказ, заочное решение, обжалование", (24,)),
    ("Исполнительное производство", (25,)),
    ("Банкротство гражданина и дела по КоАП РФ", (26,)),
    ("Вознаграждение и отчёт доверителю", (10,)),
]
SECTION_NAMES = [s[0] for s in SECTIONS] + ["Другие документы"]

SCHEMA = """
CREATE TABLE IF NOT EXISTS doc_templates(
 slug TEXT PRIMARY KEY, kind TEXT NOT NULL CHECK(kind IN ('client','lawyer')), seed_id TEXT,
 title TEXT NOT NULL, category TEXT NOT NULL DEFAULT '', section TEXT NOT NULL DEFAULT '',
 summary TEXT NOT NULL DEFAULT '', when_text TEXT NOT NULL DEFAULT '', need TEXT NOT NULL DEFAULT '[]',
 faq TEXT NOT NULL DEFAULT '[]', synonyms TEXT NOT NULL DEFAULT '', fields TEXT NOT NULL DEFAULT '[]',
 body TEXT NOT NULL DEFAULT '[]', guide TEXT NOT NULL DEFAULT '{}', articles TEXT NOT NULL DEFAULT '',
 note TEXT NOT NULL DEFAULT '', spec TEXT NOT NULL DEFAULT '', audience TEXT NOT NULL DEFAULT 'both',
 tier TEXT NOT NULL DEFAULT 'standard', price INTEGER NOT NULL DEFAULT 0, pro INTEGER NOT NULL DEFAULT 0,
 popular INTEGER NOT NULL DEFAULT 0, published INTEGER NOT NULL DEFAULT 1, sort INTEGER NOT NULL DEFAULT 100,
 seed_hash TEXT, edited INTEGER NOT NULL DEFAULT 0, downloads INTEGER NOT NULL DEFAULT 0,
 created_at INTEGER NOT NULL, updated_at INTEGER NOT NULL);
CREATE INDEX IF NOT EXISTS ix_doc_kind ON doc_templates(kind, published, sort);
CREATE TABLE IF NOT EXISTS doc_orders(
 id TEXT PRIMARY KEY, token TEXT NOT NULL, slug TEXT NOT NULL, title TEXT NOT NULL, amount INTEGER NOT NULL,
 user_id INTEGER REFERENCES users(id), email TEXT NOT NULL, values_json TEXT NOT NULL DEFAULT '{}',
 text TEXT NOT NULL DEFAULT '', provider TEXT, payment_id TEXT UNIQUE, status TEXT NOT NULL DEFAULT 'new',
 created_at INTEGER NOT NULL, paid_at INTEGER, refunded_at INTEGER, expires_at INTEGER NOT NULL,
 wiped INTEGER NOT NULL DEFAULT 0);
CREATE INDEX IF NOT EXISTS ix_doc_orders_user ON doc_orders(user_id, created_at);
CREATE INDEX IF NOT EXISTS ix_doc_orders_status ON doc_orders(status, created_at);
"""

JSON_COLS = ("need", "faq", "fields", "body", "guide")


def tier_price(tier: str) -> int:
    return {"simple": config.price_doc_simple, "complex": config.price_doc_complex}.get(tier, config.price_doc_standard)


def section_of(stage_order) -> str:
    for name, stages in SECTIONS:
        if stage_order in stages:
            return name
    return "Другие документы"


def seed_records() -> list[dict]:
    """Документы из папок content/: клиентские и шаблоны для юристов, в виде строк таблицы."""
    out, slugs = [], set()

    def unique(s):
        base, n = s, 2
        while s in slugs:
            s, n = f"{base}-{n}", n + 1
        slugs.add(s)
        return s

    for i, f in enumerate(sorted(CLIENT_DIR.glob("*.json"))):
        d = json.loads(f.read_text("utf-8"))
        tier = d.get("tier", "standard")
        out.append({
            "slug": unique(d.get("slug") or docgen.slugify(d["title"])), "kind": "client", "seed_id": f.stem,
            "title": d["title"], "category": d.get("category", "zayavleniya"), "section": "",
            "summary": d.get("summary", ""), "when_text": d.get("when", ""), "need": d.get("need", []),
            "faq": d.get("faq", []), "synonyms": d.get("synonyms", ""), "fields": d.get("fields", []), "body": d.get("body", []),
            "guide": d.get("guide", {}), "articles": d.get("articles", ""), "note": d.get("note", ""), "spec": d.get("spec", ""),
            "audience": "both", "tier": tier, "price": int(d["price"]) if "price" in d else tier_price(tier), "pro": 0,
            "popular": 1 if d.get("popular") else 0, "published": 1, "sort": int(d.get("sort", 100 + i)),
        })
    for f in sorted(LAWYER_DIR.glob("*.json")):
        d = json.loads(f.read_text("utf-8"))
        out.append({
            "slug": unique(docgen.slugify(d["title"])), "kind": "lawyer", "seed_id": f.stem, "title": d["title"],
            "category": d.get("group", ""), "section": section_of(d.get("stage_order", 99)),
            "summary": d.get("summary", ""), "when_text": "", "need": [], "faq": [], "synonyms": "",
            "fields": d.get("fields", []), "body": d.get("body", []), "guide": {}, "articles": d.get("articles", ""),
            "note": d.get("note", ""), "spec": "", "audience": d.get("audience") or "advocate", "tier": "standard",
            "price": 0, "pro": 0, "popular": 0, "published": 1,
            "sort": int(d.get("stage_order", 99)) * 100 + int(d.get("order", 99)),
        })
    for r in out:
        r["seed_hash"] = hashlib.sha256(json.dumps(r, ensure_ascii=False, sort_keys=True).encode()).hexdigest()[:16]
    return out


COLS = ("slug", "kind", "seed_id", "title", "category", "section", "summary", "when_text", "need", "faq", "synonyms",
        "fields", "body", "guide", "articles", "note", "spec", "audience", "tier", "price", "pro", "popular", "published",
        "sort", "seed_hash")


def _row_values(r: dict) -> list:
    return [json.dumps(r[c], ensure_ascii=False) if c in JSON_COLS else r[c] for c in COLS]


async def migrate(conn):
    await conn.executescript(SCHEMA)
    now = db.now()
    have = {}
    for row in await (await conn.execute("SELECT seed_id, kind, slug, edited, seed_hash FROM doc_templates WHERE seed_id IS NOT NULL")).fetchall():
        have[(row[1], row[0])] = (row[2], row[3], row[4])
    taken = {row[0] for row in await (await conn.execute("SELECT slug FROM doc_templates")).fetchall()}
    for r in seed_records():
        cur = have.get((r["kind"], r["seed_id"]))
        if cur is None:
            if r["slug"] in taken:
                r["slug"] = f"{r['slug']}-{r['kind']}"
            await conn.execute(f"INSERT INTO doc_templates({','.join(COLS)},created_at,updated_at) VALUES({','.join('?' * (len(COLS) + 2))})",
                               _row_values(r) + [now, now])
            taken.add(r["slug"])
        elif not cur[1] and cur[2] != r["seed_hash"]:
            # исходный текст обновился, а в панели документ не правили — берём новый текст, сохраняя адрес, цену и публикацию
            sets = [c for c in COLS if c not in ("slug", "kind", "seed_id", "price", "published", "pro", "popular")]
            vals = dict(zip(COLS, _row_values(r)))
            await conn.execute(f"UPDATE doc_templates SET {','.join(c + '=?' for c in sets)},updated_at=? WHERE slug=?",
                               [vals[c] for c in sets] + [now, cur[0]])
            if r["seed_id"] == "000-paket-naym-kvartiry":
                await conn.execute("UPDATE doc_templates SET price=? WHERE slug=? AND price=990",
                                   (r["price"], cur[0]))
    await conn.commit()


# ---------------------------------------------------------------- чтение
def doc_dict(row) -> dict:
    d = dict(row)
    for c in JSON_COLS:
        try:
            d[c] = json.loads(d[c] or ("{}" if c == "guide" else "[]"))
        except ValueError:
            d[c] = {} if c == "guide" else []
    d["category_name"] = CATEGORY_NAMES.get(d["category"], d["category"])
    return d


async def get_doc(slug: str, kind: str | None = None, published: bool = True) -> dict | None:
    sql = "SELECT * FROM doc_templates WHERE slug=?"
    args: list = [slug]
    if kind:
        sql += " AND kind=?"
        args.append(kind)
    if published:
        sql += " AND published=1"
    row = await db.one(sql, args)
    return doc_dict(row) if row else None


async def list_docs(kind: str, published: bool = True) -> list[dict]:
    rows = await db.all_("SELECT * FROM doc_templates WHERE kind=?" + (" AND published=1" if published else "") +
                         " ORDER BY sort, title", (kind,))
    return [doc_dict(r) for r in rows]


PACKAGE_CONTENTS = {
    "paket-prodazha-kvartiry": ("dogovor-kupli-prodazhi-kvartiry", "akt-peredachi-kvartiry-pri-prodazhe"),
    "paket-naym-kvartiry": ("dogovor-nayma-kvartiry", "akt-priema-peredachi-kvartiry-k-dogovoru-nayma"),
    "paket-prodazha-avto": ("dogovor-kupli-prodazhi-avtomobilya", "raspiska-o-poluchenii-deneg-za-avtomobil"),
    "paket-zaem-nalichnymi": ("dogovor-zayma-mezhdu-fizicheskimi-litsami", "raspiska-v-poluchenii-deneg-v-dolg"),
    "paket-vozvrat-dolga": ("pretenziya-o-vozvrate-dolga-po-raspiske", "iskovoe-zayavlenie-o-vzyskanii-dolga-po-raspiske"),
    "paket-uvolnenie": ("zayavlenie-ob-uvolnenii-po-sobstvennomu-zhelaniyu",
                       "zayavlenie-o-vydache-kopiy-dokumentov-svyazannykh-s-rabotoy"),
    "paket-zakaz-uslug": ("dogovor-vozmezdnogo-okazaniya-uslug-mezhdu-grazhdanami", "akt-sdachi-priemki-vypolnennykh-rabot"),
    "paket-zadatok-kvartira": ("soglashenie-o-zadatke-pri-pokupke-kvartiry", "raspiska-v-poluchenii-zadatka"),
    "paket-zaliv-kvartiry": ("zayavlenie-v-upravlyayushchuyu-kompaniyu-o-sostavlenii-akta-o-zalive",
                            "pretenziya-o-vozmeshchenii-ushcherba-ot-zaliva-kvartiry"),
}

PACKAGE_LABELS = {
    "paket-prodazha-kvartiry": ("Продать квартиру", "продажи квартиры"),
    "paket-naym-kvartiry": ("Сдать квартиру", "сдачи квартиры"),
    "paket-prodazha-avto": ("Продать автомобиль", "продажи автомобиля"),
    "paket-zaem-nalichnymi": ("Дать деньги в долг", "займа наличными"),
    "paket-vozvrat-dolga": ("Вернуть долг по займу", "возврата долга по займу"),
    "paket-uvolnenie": ("Уволиться с работы", "увольнения"),
    "paket-zakaz-uslug": ("Заказать услуги", "заказа услуг"),
    "paket-zadatok-kvartira": ("Оформить задаток за квартиру", "задатка за квартиру"),
    "paket-zaliv-kvartiry": ("Действовать после залива", "ситуации с заливом квартиры"),
}


def package_question(slug: str) -> str:
    return f"Что входит в пакет для {PACKAGE_LABELS[slug][1]}?"


def package_offer(slug: str, docs: dict) -> tuple[list[dict], int, int]:
    parts = [docs[key] for key in PACKAGE_CONTENTS.get(slug, ()) if key in docs]
    if len(parts) != 2 or slug not in docs:
        return parts, 0, 0
    separate = sum(part["price"] for part in parts)
    return parts, separate, max(0, separate - docs[slug]["price"])


def card(d: dict) -> dict:
    """Короткая карточка для списков и поиска."""
    return {"slug": d["slug"], "title": d["title"], "summary": d["summary"], "category": d["category"],
            "category_name": d["category_name"], "price": d["price"], "popular": bool(d["popular"]),
            "section": d["section"], "audience": d["audience"], "pro": bool(d["pro"]), "articles": d["articles"],
            "spec": d.get("spec") or ""}


def preview_cut(text: str) -> int:
    """Сколько строк показать до оплаты: шапка, заголовок и первый абзац."""
    lines = text.split("\n")
    for i, line in enumerate(lines):
        if line.startswith("# "):
            j, paras = i + 1, 0
            while j < len(lines) and paras < 1:
                if lines[j].strip() and not lines[j].startswith(("#", ">")):
                    paras += 1
                j += 1
            return j
    return max(3, len(lines) // 3)


# ---------------------------------------------------------------- API каталога
@routes.get("/api/docs/catalog")
async def catalog(request):
    docs = await list_docs("client")
    return web.json_response({"categories": [{"id": k, "name": v, "count": sum(1 for d in docs if d["category"] == k)} for k, v in CATEGORIES],
                              "documents": [card(d) for d in docs], "prices": sorted({d["price"] for d in docs})})


@routes.get("/api/docs/search")
async def search_api(request):
    limit("docs-search:" + client_ip(request), 120, 60)
    kind = "lawyer" if request.query.get("kind") == "lawyer" else "client"
    q = request.query.get("q", "")[:200]
    docs = await list_docs(kind)
    found = docgen.search(q, docs) if q.strip() else docs
    return web.json_response({"q": q, "documents": [card(d) for d in found]})


# ---------------------------------------------------------------- план для главной (0.18.0)
# «Что случилось?» на главной: документы-шаги по ситуации в порядке подачи и тема для подбора юриста.
# Шаги — только документы спора; расписки, договоры, доверенности и ходатайства в план не входят.
PLAN_SKIP = ("Расписка", "Договор", "Доверенность", "Соглашение", "Акт", "Ходатайство", "Заявление об отпуске", "Заявление об увольнении")
PLAN_RELATED = {"housing": {"utilities"}, "utilities": {"housing"}, "debt": {"contracts"}}


def plan_step(title: str) -> int:
    if title.startswith("Заявление в управляющую") or "составлении акта" in title:
        return 0
    if title.startswith(("Претензия", "Требование", "Уведомление")):
        return 1
    if "судебного приказа" in title:
        return 3
    if title.startswith("Исковое"):
        return 4
    return 2


def plan(q: str, docs: list[dict], limit_: int = 3) -> tuple[list[dict], str]:
    scored = sorted(((docgen.score(q, d), i, d) for i, d in enumerate(docs)), key=lambda x: (-x[0], x[1]))
    scored = [x for x in scored if x[0] > 0]
    if not scored:
        return [], ""
    top, spec = scored[0][0], scored[0][2].get("spec") or ""
    ok = {spec} | PLAN_RELATED.get(spec, set())
    steps = [(s, i, d) for s, i, d in scored[:12] if s >= top * 0.35 and (d.get("spec") or "") in ok and not d["title"].startswith(PLAN_SKIP)]
    if re.search(r"брак|сломал|некачеств|неисправ", q, re.I):  # товар с недостатком — не «надлежащего качества»
        steps = [x for x in steps if "надлежащего качества" not in x[2]["title"]]
    steps = sorted(steps[:limit_], key=lambda x: (plan_step(x[2]["title"]), -x[0]))[:limit_]
    return [d for _, _, d in steps], spec


@routes.get("/api/docs/plan")
async def plan_api(request):
    limit("docs-search:" + client_ip(request), 120, 60)
    q = request.query.get("q", "")[:200]
    steps, spec = plan(q, await list_docs("client")) if q.strip() else ([], "")
    return web.json_response({"q": q, "documents": [card(d) for d in steps], "spec": spec})


@routes.post("/api/docs/item/{slug}/analysis")
async def analysis_api(request):
    limit("docs-analysis:" + client_ip(request), 120, 60)
    d = await get_doc(request.match_info["slug"], "client")
    if not d:
        raise ApiError("Документ не найден.", 404)
    data = await body(request)
    return web.json_response(docgen.analysis(d, docgen.clean_values(d, data.get("values") or {})))


# ---------------------------------------------------------------- заказы
def order_public(o, with_text: bool = False) -> dict:
    paid = o["status"] in ("paid", "free")
    out = {"id": o["id"], "slug": o["slug"], "title": o["title"], "amount": o["amount"], "status": o["status"],
           "paid": paid, "created_at": o["created_at"], "paid_at": o["paid_at"], "expires_at": o["expires_at"],
           "wiped": bool(o["wiped"]), "test": o["provider"] == "test", "discount": o["discount"], "promo": o["promo_code"]}
    if with_text and not o["wiped"]:
        text = o["text"]
        cut = None if paid else preview_cut(text)
        out["preview"], out["hidden"] = docgen.to_html(text, cut)
    return out


async def order_for(request, oid: str, token: str | None = None):
    o = await db.one("SELECT * FROM doc_orders WHERE id=?", (oid,))
    u = user(request)
    token = token if token is not None else request.query.get("t", "")
    if not o or not ((token and secrets.compare_digest(token, o["token"])) or (u and o["user_id"] == u["id"])):
        raise ApiError("Заказ не найден. Откройте ссылку из письма целиком.", 404)
    return o


def order_url(o) -> str:
    return f"{config.site_url}/dokumenty/zakaz/{o['id']}?t={o['token']}"


@routes.post("/api/docs/item/{slug}/order")
async def create_order(request):
    limit("docs-order:" + client_ip(request), 20, 3600)
    d = await get_doc(request.match_info["slug"], "client")
    if not d:
        raise ApiError("Документ не найден.", 404)
    data = await body(request)
    values = docgen.clean_values(d, data.get("values") or {})
    u = user(request)
    from auth import clean_email
    email = clean_email(str(data.get("email") or (u["email"] if u else "")))
    fields = docgen.missing(d, values)
    if not email:
        fields["email"] = "Укажите почту: на неё придут ссылка на документ и чек."
    if not data.get("agree"):
        fields["agree"] = "Нужно принять договор-оферту и дать согласие на обработку персональных данных."
    if fields:
        raise ApiError("Проверьте отмеченные поля.", 400, fields=fields)
    import promo
    price, discount, code = int(d["price"]), 0, None
    if str(data.get("promo") or "").strip():
        found = await promo.find(data.get("promo"), price, email, u["id"] if u else None)
        price, discount, code = found["amount"], found["discount"], found["code"]
    import ai_docs
    text, notes, model = await ai_docs.polish_order(request.app, d, values, docgen.render(d, values), u["id"] if u else None, client_ip(request))
    if code and not await promo.reserve(code):
        raise ApiError(promo.BAD, 400)
    oid, token, now = str(uuid.uuid4()), secrets.token_urlsafe(24), db.now()
    status = "free" if price <= 0 else "new"
    await db.execute("INSERT INTO doc_orders(id,token,slug,title,amount,user_id,email,values_json,text,status,created_at,paid_at,expires_at,ai_notes,ai_model,ai_runs,promo_code,discount) "
                     "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                     (oid, token, d["slug"], d["title"], price, u["id"] if u else None, email,
                      json.dumps(values, ensure_ascii=False), text, status, now, now if status == "free" else None,
                      now + config.doc_keep_days * DAY, "\n".join(notes), model, 1 if model else 0, code, discount))
    return web.json_response({"id": oid, "token": token, "url": f"/dokumenty/zakaz/{oid}?t={token}"})


@routes.get("/api/docs/orders/{id}")
async def order_status(request):
    o = await order_for(request, request.match_info["id"])
    if o["status"] == "pending" and request.query.get("check"):
        limit("docs-check:" + o["id"], 30, 60)
        o = await apply_payment(o["payment_id"]) or o
    out = order_public(o, with_text=True)
    if not o["wiped"]:
        out["values"] = json.loads(o["values_json"] or "{}")
    return web.json_response(out)


@routes.post("/api/docs/orders/{id}/values")
async def order_values(request):
    """Исправить ответы анкеты: до оплаты и в течение срока хранения после неё (опечатки, новые сведения)."""
    o = await order_for(request, request.match_info["id"], (await body(request)).get("t", ""))
    if o["wiped"] or o["status"] in ("refunded", "canceled"):
        raise ApiError("Этот заказ больше нельзя изменить.", 409)
    d = await get_doc(o["slug"], "client", published=False)
    if not d:
        raise ApiError("Документ снят с публикации.", 410)
    data = await body(request)
    values = docgen.clean_values(d, data.get("values") or {})
    fields = docgen.missing(d, values)
    if fields:
        raise ApiError("Проверьте отмеченные поля.", 400, fields=fields)
    text, notes, model = docgen.render(d, values), [], ""
    if o["ai_runs"] < 5:  # исправленные ответы снова дорабатывает нейросеть, но не бесконечно
        import ai_docs
        u = user(request)
        text, notes, model = await ai_docs.polish_order(request.app, d, values, text, u["id"] if u else o["user_id"], client_ip(request))
    await db.execute("UPDATE doc_orders SET values_json=?, text=?, ai_notes=?, ai_model=?, ai_runs=ai_runs+? WHERE id=?",
                     (json.dumps(values, ensure_ascii=False), text, "\n".join(notes), model, 1 if model else 0, o["id"]))
    return web.json_response({"ok": True})


@routes.post("/api/docs/orders/{id}/pay")
async def order_pay(request):
    data = await body(request)
    o = await order_for(request, request.match_info["id"], data.get("t", ""))
    if o["status"] in ("paid", "free"):
        return web.json_response({"paid": True})
    if o["status"] not in ("new", "pending", "canceled") or o["wiped"]:
        raise ApiError("Этот заказ нельзя оплатить. Оформите документ заново.", 409)
    limit("docs-pay:" + o["id"], 10, 600)
    import billing
    prov = billing.provider()
    pay = {"id": o["id"], "amount": o["amount"], "description": f"Лига-Документы: документ «{o['title']}»"[:128],
           "receipt": f"Подготовка проекта документа «{o['title']}»"[:128]}
    pid, url = await prov.create(pay, o["email"], order_url(o))
    await db.execute("UPDATE doc_orders SET payment_id=?, provider=?, status='pending' WHERE id=?", (pid, prov.name, o["id"]))
    return web.json_response({"url": url})


MAIL_PAID = (
    "Документ готов: {title}",
    "Здравствуйте!\n\nОплата {amount} ₽ получена. Документ «{title}» можно скачать по ссылке:\n{url}\n\n"
    "Ссылка действует {days} дней. Там же можно исправить ответы и заново скачать документ.\n"
    "Документ составлен по шаблону и не заменяет консультацию юриста. Проверить его можно у специалиста на Лига-Документы.",
)


async def apply_payment(payment_id: str):
    """Сверяет платёж с кассой и отмечает заказ документа. Повторный вызов ничего не меняет."""
    o = await db.one("SELECT * FROM doc_orders WHERE payment_id=?", (payment_id,))
    if not o:
        return None
    import billing
    p = await billing.provider().fetch(payment_id)
    if p["id"] != payment_id or p["order_id"] != o["id"]:
        log.warning("платёж %s не совпадает с заказом документа %s", payment_id, o["id"])
        return o
    now, mail = db.now(), False
    async with db.transaction():
        o = await db.one("SELECT * FROM doc_orders WHERE id=?", (o["id"],))
        if p["status"] == "succeeded" and o["status"] in ("new", "pending", "canceled") and p["amount"] == o["amount"] and not p["refunded"]:
            await db.execute("UPDATE doc_orders SET status='paid', paid_at=?, expires_at=MAX(expires_at, ?) WHERE id=?",
                             (now, now + config.doc_keep_days * DAY, o["id"]))
            mail = True
        elif o["status"] == "paid" and p["refunded"]:
            await db.execute("UPDATE doc_orders SET status='refunded', refunded_at=? WHERE id=?", (now, o["id"]))
        elif p["status"] == "canceled" and o["status"] in ("new", "pending"):
            await db.execute("UPDATE doc_orders SET status='canceled' WHERE id=?", (o["id"],))
        o = await db.one("SELECT * FROM doc_orders WHERE id=?", (o["id"],))
    if mail:
        mailer.later(o["email"], MAIL_PAID, title=o["title"], amount=o["amount"], url=order_url(o), days=config.doc_keep_days)
    return o


async def reconcile():
    rows = await db.all_("SELECT payment_id FROM doc_orders WHERE status='pending' AND payment_id IS NOT NULL AND created_at>?",
                         (db.now() - 3 * DAY,))
    for r in rows:
        try:
            await apply_payment(r["payment_id"])
        except Exception:  # noqa: BLE001 — один сбойный платёж не останавливает сверку
            log.exception("сверка документа %s", r["payment_id"])


async def cleanup():
    """Стирает ответы анкеты и тексты по истечении срока хранения; неоплаченные черновики старше 2 дней удаляет."""
    now = db.now()
    import promo
    await promo.release_stale(now - 2 * DAY)
    await db.execute("UPDATE doc_orders SET values_json='{}', text='', ai_notes='', wiped=1 WHERE wiped=0 AND expires_at<?", (now,))
    await db.execute("DELETE FROM doc_orders WHERE status IN ('new','canceled') AND payment_id IS NULL AND created_at<?", (now - 2 * DAY,))


@routes.get("/api/docs/my")
async def my_orders(request):
    u = require_login(request, confirmed=False)
    rows = await db.all_("SELECT * FROM doc_orders WHERE (user_id=? OR email=?) AND status IN ('paid','free','pending','refunded') "
                         "ORDER BY created_at DESC LIMIT 50", (u["id"], u["email"]))
    return web.json_response({"orders": [dict(order_public(o), url=f"/dokumenty/zakaz/{o['id']}?t={o['token']}") for o in rows]})


async def order_docx(request):
    o = await order_for(request, request.match_info["id"])
    if o["status"] not in ("paid", "free"):
        raise web.HTTPPaymentRequired(text="Документ откроется после оплаты.")
    if o["wiped"]:
        raise web.HTTPGone(text="Срок хранения документа истёк.")
    return docx_response(docgen.build_docx(o["text"], o["title"]), o["title"])


async def order_pdf(request):
    o = await order_for(request, request.match_info["id"])
    if o["status"] not in ("paid", "free"):
        raise web.HTTPPaymentRequired(text="Документ откроется после оплаты.")
    if o["wiped"]:
        raise web.HTTPGone(text="Срок хранения документа истёк.")
    from urllib.parse import quote
    data = await asyncio.get_running_loop().run_in_executor(None, docgen.build_pdf, o["text"], o["title"])
    return web.Response(body=data, headers={
        "Content-Type": "application/pdf", "Content-Disposition": f"attachment; filename*=UTF-8''{quote(o['title'][:80] + '.pdf')}",
        "Cache-Control": "no-store", "X-Content-Type-Options": "nosniff"})


def docx_response(data: bytes, title: str) -> web.Response:
    from urllib.parse import quote
    name = (title[:80] + ".docx")
    return web.Response(body=data, headers={
        "Content-Type": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        "Content-Disposition": f"attachment; filename*=UTF-8''{quote(name)}",
        "Cache-Control": "no-store", "X-Content-Type-Options": "nosniff"})


# ---------------------------------------------------------------- шаблоны для юристов
async def has_pro(user_id: int) -> bool:
    sub = await db.one("SELECT * FROM subscriptions WHERE user_id=?", (user_id,))
    return bool(sub and sub["plan"] == "pro" and (sub["until_at"] or 0) > db.now())


async def template_access(request, d: dict) -> tuple[str, dict | None]:
    """Можно ли скачать шаблон: ('ok', анкета) | ('login'|'lawyer'|'confirm'|'pro', None)."""
    u = user(request)
    if not u:
        return "login", None
    if u["role"] == "admin":
        return "ok", None
    if u["role"] != "lawyer":
        return "lawyer", None
    if not u["confirmed_at"]:
        return "confirm", None
    lw = await db.lawyer_by_user(u["id"])
    if d["audience"] == "advocate" and lw and lw["status"] != "advocate":
        return "advocate", None
    if d["pro"] and not await has_pro(u["id"]):
        return "pro", None
    profile = {"name": lw["full_name"], "status": lw["status"], "reg_number": lw["reg_number"] or "",
               "email": u["email"], "phone": u["phone"] or ""} if lw else None
    return "ok", profile


async def template_docx(request):
    d = await get_doc(request.match_info["slug"], "lawyer")
    if not d:
        raise web.HTTPNotFound()
    state, profile = await template_access(request, d)
    if state != "ok":
        raise web.HTTPFound(f"/shablony/{d['slug']}?need={state}")
    await db.execute("UPDATE doc_templates SET downloads=downloads+1 WHERE slug=?", (d["slug"],))
    return docx_response(docgen.build_docx(docgen.render(d, {}, profile, blank=True), d["title"]), d["title"])


# ---------------------------------------------------------------- панель администратора
EDITABLE = ("title", "category", "section", "summary", "when_text", "need", "faq", "synonyms", "fields", "body", "guide",
            "articles", "note", "spec", "audience", "tier", "price", "pro", "popular", "published", "sort")


def admin_card(d: dict) -> dict:
    return dict(card(d), kind=d["kind"], published=bool(d["published"]), edited=bool(d["edited"]), tier=d["tier"],
                downloads=d["downloads"], sort=d["sort"])


def validate(data: dict, kind: str) -> dict:
    out, errors = {}, {}
    for k in EDITABLE:
        if k not in data:
            continue
        v = data[k]
        if k in JSON_COLS:
            if isinstance(v, str):
                try:
                    v = json.loads(v) if v.strip() else ({} if k == "guide" else [])
                except ValueError as e:
                    errors[k] = f"Ошибка в записи: {e}"
                    continue
            if (k == "guide") != isinstance(v, dict) or not isinstance(v, (list, dict)):
                errors[k] = "Неверный формат."
                continue
            if k == "fields" and not all(isinstance(f, dict) and f.get("key") and f.get("label") for f in v):
                errors[k] = "У каждого поля должны быть key и label."
                continue
            if k == "body" and not all(isinstance(x, str) for x in v):
                errors[k] = "Текст документа — список строк."
                continue
        elif k in ("price", "sort"):
            try:
                v = max(0, int(v))
            except (TypeError, ValueError):
                errors[k] = "Нужно целое число."
                continue
        elif k in ("pro", "popular", "published"):
            v = 1 if v in (True, 1, "1", "on", "true") else 0
        else:
            v = str(v or "").strip()
        out[k] = v
    if "title" in out and not out["title"]:
        errors["title"] = "Название обязательно."
    if "tier" in out and out["tier"] not in TIERS:
        errors["tier"] = "Сложность: simple, standard или complex."
    if kind == "client" and "category" in out and out["category"] not in CATEGORY_NAMES:
        errors["category"] = "Выберите раздел каталога."
    if errors:
        raise ApiError("Проверьте отмеченные поля.", 400, fields=errors)
    return out


@routes.get("/api/admin/docs")
async def admin_list(request):
    require_role(request, "admin")
    kind = "lawyer" if request.query.get("kind") == "lawyer" else "client"
    docs = await list_docs(kind, published=False)
    orders = await db.one("SELECT COUNT(*) n, COALESCE(SUM(amount),0) s FROM doc_orders WHERE status='paid'")
    return web.json_response({"documents": [admin_card(d) for d in docs], "categories": [{"id": k, "name": v} for k, v in CATEGORIES],
                              "sections": SECTION_NAMES, "tiers": TIERS,
                              "prices": {"simple": config.price_doc_simple, "standard": config.price_doc_standard, "complex": config.price_doc_complex},
                              "paid": {"count": orders["n"], "sum": orders["s"]}})


@routes.get("/api/admin/docs/{slug}")
async def admin_get(request):
    require_role(request, "admin")
    d = await get_doc(request.match_info["slug"], published=False)
    if not d:
        raise ApiError("Документ не найден.", 404)
    return web.json_response(d)


@routes.post("/api/admin/docs/{slug}")
async def admin_save(request):
    require_role(request, "admin")
    slug = request.match_info["slug"]
    d = await get_doc(slug, published=False)
    if not d:
        raise ApiError("Документ не найден.", 404)
    out = validate(await body(request), d["kind"])
    if not out:
        return web.json_response(d)
    vals = [json.dumps(out[k], ensure_ascii=False) if k in JSON_COLS else out[k] for k in out]
    await db.execute(f"UPDATE doc_templates SET {','.join(k + '=?' for k in out)}, edited=1, updated_at=? WHERE slug=?",
                     vals + [db.now(), slug])
    return web.json_response(await get_doc(slug, published=False))


@routes.post("/api/admin/docs-new")
async def admin_new(request):
    require_role(request, "admin")
    data = await body(request)
    kind = "lawyer" if data.get("kind") == "lawyer" else "client"
    title = str(data.get("title") or "").strip()
    if not title:
        raise ApiError("Укажите название.", 400, fields={"title": "Укажите название."})
    slug, n = docgen.slugify(title), 2
    base = slug
    while await db.one("SELECT 1 FROM doc_templates WHERE slug=?", (slug,)):
        slug, n = f"{base}-{n}", n + 1
    now = db.now()
    await db.execute("INSERT INTO doc_templates(slug,kind,title,category,section,tier,price,published,edited,body,fields,created_at,updated_at) "
                     "VALUES(?,?,?,?,?,?,?,0,1,?,?,?,?)",
                     (slug, kind, title, "zayavleniya" if kind == "client" else "", "Другие документы" if kind == "lawyer" else "",
                      "standard", tier_price("standard") if kind == "client" else 0,
                      json.dumps(["# " + title.upper(), "", "{{text}}"], ensure_ascii=False),
                      json.dumps([{"key": "text", "label": "Текст", "type": "textarea"}], ensure_ascii=False), now, now))
    return web.json_response(await get_doc(slug, published=False))


@routes.post("/api/admin/docs/{slug}/reset")
async def admin_reset(request):
    """Вернуть исходный текст из content/ (правки панели теряются, адрес и цена остаются)."""
    require_role(request, "admin")
    d = await get_doc(request.match_info["slug"], published=False)
    if not d or not d["seed_id"]:
        raise ApiError("У этого документа нет исходного текста: его создали в панели.", 409)
    seed = next((r for r in seed_records() if r["kind"] == d["kind"] and r["seed_id"] == d["seed_id"]), None)
    if not seed:
        raise ApiError("Исходный файл не найден.", 404)
    sets = [c for c in COLS if c not in ("slug", "kind", "seed_id", "price", "published")]
    vals = dict(zip(COLS, _row_values(seed)))
    await db.execute(f"UPDATE doc_templates SET {','.join(c + '=?' for c in sets)}, edited=0, updated_at=? WHERE slug=?",
                     [vals[c] for c in sets] + [db.now(), d["slug"]])
    return web.json_response(await get_doc(d["slug"], published=False))


@routes.post("/api/admin/docs/{slug}/preview")
async def admin_preview(request):
    require_role(request, "admin")
    d = await get_doc(request.match_info["slug"], published=False)
    if not d:
        raise ApiError("Документ не найден.", 404)
    data = await body(request)
    if data.get("doc"):
        d.update(validate(data["doc"], d["kind"]))
    try:
        text = docgen.render(d, data.get("values") or {})
    except Exception as e:  # noqa: BLE001 — ошибка в шаблоне показывается администратору, а не ломает сервер
        raise ApiError(f"Шаблон не собирается: {e}", 400)
    preview, _ = docgen.to_html(text)
    return web.json_response({"text": text, "preview": preview, "analysis": docgen.analysis(d, data.get("values") or {})})


@routes.get("/api/admin/doc-orders")
async def admin_orders(request):
    require_role(request, "admin")
    rows = await db.all_("SELECT id,slug,title,amount,email,status,provider,created_at,paid_at,wiped FROM doc_orders "
                         "WHERE status!='new' ORDER BY created_at DESC LIMIT 100")
    return web.json_response({"orders": [dict(r) for r in rows]})
