"""Помощник подбора документа: человек пишет, что случилось, нейросеть выбирает подходящие документы из каталога.

Нейросеть видит только список названий и кратких описаний каталога и текст вопросов (паспорт, СНИЛС, карты, телефоны и
почта заменяются на [скрыто]). Выбранные ею адреса проверяются по каталогу, выдуманные отбрасываются. Если нейросеть
выключена или не ответила, документы подбираются по словам. Диалоги вошедшего пользователя хранятся в базе
(helper_chats, helper_msgs) и удаляются через DOC_KEEP_DAYS дней; без входа историю хранит браузер."""
import asyncio
import json
import re
import secrets
import time

from aiohttp import web

import ai_docs
import ai_service
import db
import documents
from auth import ApiError, body, client_ip, limit, user
from config import config

routes = web.RouteTableDef()
DAY = 86400
MAX_MSG = 1500
MAX_KEEP = 10  # сообщений диалога, которые уходят нейросети как контекст
SCHEMA = """
CREATE TABLE IF NOT EXISTS helper_chats(
  id TEXT PRIMARY KEY, user_id INTEGER NOT NULL, title TEXT NOT NULL, created_at INTEGER NOT NULL, updated_at INTEGER NOT NULL);
CREATE INDEX IF NOT EXISTS helper_chats_user ON helper_chats(user_id, updated_at);
CREATE TABLE IF NOT EXISTS helper_msgs(
  id INTEGER PRIMARY KEY AUTOINCREMENT, chat_id TEXT NOT NULL, role TEXT NOT NULL, text TEXT NOT NULL,
  slugs TEXT NOT NULL DEFAULT '[]', custom INTEGER NOT NULL DEFAULT 0, created_at INTEGER NOT NULL);
CREATE INDEX IF NOT EXISTS helper_msgs_chat ON helper_msgs(chat_id, id);
"""
SYSTEM = """Ты помощник сервиса Лига-Документы. Сервис составляет юридические документы для граждан с помощью нейросети. \
Твоя задача: понять, что случилось у человека, и подсказать, какой документ ему нужен, строго из каталога ниже.

Правила:
1. Выбирай документы только из каталога и называй их по адресу (slug) из первого столбца. Не придумывай документы.
2. Предложи от одного до четырёх документов в том порядке, в каком их нужно подавать. Для каждого коротко скажи, зачем он.
3. Если ситуация непонятна, задай один короткий уточняющий вопрос и не предлагай документы.
4. Если подходящего документа нет, поставь custom=true: сайт предложит составить документ нейросетью по описанию.
5. Пиши простым русским языком, 2–5 предложений, без Markdown, списков со звёздочками и заголовков.
6. Ты не юрист и не гарантируешь результат. Если нужен суд или нотариус, скажи об этом одним предложением.
7. Не проси ФИО, адреса, телефоны и номера документов.

Ответ — только JSON одной строкой: {"reply": "текст человеку", "slugs": ["адрес1", "адрес2"], "custom": false}.

КАТАЛОГ (адрес | название | когда нужен):
"""
_cat: dict = {"at": 0.0, "docs": [], "text": ""}


async def migrate(conn):
    await conn.executescript(SCHEMA)
    await conn.commit()


async def catalog() -> tuple[list[dict], str]:
    if time.time() - _cat["at"] > 60 or not _cat["docs"]:
        docs = await documents.list_docs("client")
        _cat.update(at=time.time(), docs=docs,
                    text="\n".join(f'{d["slug"]} | {d["title"]} | {(d["summary"] or "")[:110]}' for d in docs))
    return _cat["docs"], _cat["text"]


def plain(text: str) -> str:
    """Ответ нейросети без Markdown и служебных знаков: помощник пишет обычным текстом."""
    lines = [t for t in (ai_docs.tidy_line(x) for x in str(text).split("\n")) if t is not None]
    out = re.sub(r"^#{1,6}\s*", "", "\n".join(lines), flags=re.M)
    return re.sub(r"\n{3,}", "\n\n", out).strip()[:2000]


def parse(raw: str) -> dict:
    raw = re.sub(r"<think>.*?</think>", "", raw, flags=re.S).strip()
    m = re.search(r"\{.*\}", raw, re.S)
    if m:
        try:
            data = json.loads(m.group(0))
            if isinstance(data, dict):
                return data
        except ValueError:
            pass
    return {"reply": raw}


def fallback(message: str, docs: list[dict]) -> tuple[str, list[str], bool]:
    steps, _ = documents.plan(message, docs, 3)
    if steps:
        return ("Нейросеть-помощник сейчас недоступна, поэтому подобрал документы по словам из вашего описания. "
                "Откройте подходящий и ответьте на вопросы анкеты.", [d["slug"] for d in steps], False)
    return ("По словам из описания я не нашёл готового документа. Опишите ситуацию подробнее или составьте документ с нейросетью.", [], True)


def dialogue(history: list[dict], message: str) -> str:
    parts = []
    for h in history[-MAX_KEEP:]:
        who = "Человек" if h["role"] == "user" else "Помощник"
        parts.append(f"{who}: {h['text'][:900]}")
    parts.append(f"Человек: {message}")
    return "Диалог:\n" + "\n".join(parts) + "\n\nОтветь на последнее сообщение человека в формате JSON."


async def ask_model(request, history: list[dict], message: str, docs: list[dict], cat_text: str) -> tuple[str, list[str], bool]:
    a = ai_service.active()
    if not ai_service.ready(a) or a.get("helper_off"):
        return fallback(message, docs)
    call = request.app.get("ai_docs_transport") or ai_service.call
    try:
        async with ai_docs._slots:
            res = await call(a["provider"], a["key"], a["model"], SYSTEM + cat_text, dialogue(history, message), 900, 60)
    except ApiError:
        return fallback(message, docs)
    except asyncio.TimeoutError:
        return fallback(message, docs)
    data = parse(res["text"])
    known = {d["slug"] for d in docs}
    slugs = []
    for s in data.get("slugs") or []:
        if isinstance(s, str) and s in known and s not in slugs:
            slugs.append(s)
    reply = plain(data.get("reply") or "")
    if not reply:
        return fallback(message, docs)
    return reply, slugs[:4], bool(data.get("custom")) and not slugs


def cards(slugs: list[str], docs: list[dict]) -> list[dict]:
    by = {d["slug"]: d for d in docs}
    return [documents.card(by[s]) | {"url": "/dokumenty/" + s} for s in slugs if s in by]


async def chat_owner(u: dict, chat_id: str) -> dict:
    row = await db.one("SELECT * FROM helper_chats WHERE id=? AND user_id=?", (chat_id, u["id"]))
    if not row:
        raise ApiError("Диалог не найден.", 404)
    return dict(row)


async def history_of(chat_id: str) -> list[dict]:
    rows = await db.all_("SELECT role,text FROM (SELECT id,role,text FROM helper_msgs WHERE chat_id=? ORDER BY id DESC LIMIT ?) ORDER BY id", (chat_id, MAX_KEEP))
    return [dict(r) for r in rows]


@routes.post("/api/helper/ask")
async def ask_api(request):
    u = user(request)
    who = f"u{u['id']}" if u else client_ip(request)
    limit("helper-min:" + who, 8, 60, "Слишком быстро. Подождите минуту.")
    limit("helper-day:" + who, 60 if u else 25, DAY, "На сегодня лимит вопросов помощнику исчерпан. Попробуйте завтра.")
    data = await body(request)
    message, _ = ai_docs.mask(re.sub(r"\s+", " ", str(data.get("message") or "")).strip()[:MAX_MSG])
    if len(message) < 3:
        raise ApiError("Напишите, что случилось, хотя бы в паре слов.", 400)
    docs, cat_text = await catalog()
    chat_id = str(data.get("chat_id") or "")
    if u and chat_id:
        await chat_owner(u, chat_id)
        history = await history_of(chat_id)
    else:
        raw = data.get("history") if isinstance(data.get("history"), list) else []
        history = [{"role": "user" if h.get("role") == "user" else "assistant", "text": ai_docs.mask(str(h.get("text") or "")[:900])[0]}
                   for h in raw[-MAX_KEEP:] if isinstance(h, dict) and h.get("text")]
    service_reply = None
    if not re.search(r"квартир|найм|аренд|за[её]м|продав|покуп|автомоб|кредит|ипотек|налог|алимент", message, re.I) and re.search(r"(?:как|когда|где|способ|не (?:проходит|работает)).*(?:оплат|платить)|(?:оплат|платить).*(?:как|когда|после|до)", message, re.I):
        service_reply = "Стоимость видна до заполнения. После анкеты сервис предложит оплату, начало текста можно посмотреть до неё. После подтверждения оплаты откроется скачивание Word."
    elif re.search(r"(?:как|где|не (?:могу|получается)).*(?:скач|word|ворд)|(?:скач|word|ворд).*(?:как|где)", message, re.I):
        service_reply = "Откройте заказ по ссылке из письма или в кабинете, в разделе «Мои документы». После подтверждённой оплаты там появится кнопка «Скачать Word». Если оплата ещё проверяется, обновите статус заказа."
    elif re.search(r"(?:как|где).*(?:кабинет|войти|вход|регистрац)", message, re.I):
        service_reply = "Нажмите «Войти» в верхней части сайта. Если аккаунта ещё нет, выберите регистрацию. Начать подготовку документов можно и без регистрации: ссылка на заказ придёт на указанную почту."
    package_slug = next((slug for slug in documents.PACKAGE_CONTENTS
                         if message.casefold().rstrip("?") == documents.package_question(slug).casefold().rstrip("?")), None)
    if package_slug:
        current = {d["slug"]: d for d in await documents.list_docs("client")}
        package = current.get(package_slug)
        if package:
            _, separate, saving = documents.package_offer(package_slug, current)
            reply = (f"{package['summary'].split('. ', 1)[0].rstrip('.')}. Заполните одну анкету и получите оба документа в одном файле Word. "
                     f"Пакет стоит {package['price']} ₽.")
            if saving:
                reply += f" По отдельности документы стоят {separate} ₽, экономия — {saving} ₽."
            docs, slugs, custom = list(current.values()), [package_slug], False
        else:
            reply, slugs, custom = "Этот пакет сейчас недоступен. Другие документы можно найти в каталоге.", [], False
    elif service_reply:
        reply, slugs, custom = service_reply, [], False
    else:
        reply, slugs, custom = await ask_model(request, history, message, docs, cat_text)
    now = int(time.time())
    if u:
        if not chat_id:
            chat_id = secrets.token_hex(8)
            await db.execute("INSERT INTO helper_chats VALUES(?,?,?,?,?)", (chat_id, u["id"], message[:70], now, now))
        await db.execute("INSERT INTO helper_msgs(chat_id,role,text,created_at) VALUES(?,?,?,?)", (chat_id, "user", message, now))
        await db.execute("INSERT INTO helper_msgs(chat_id,role,text,slugs,custom,created_at) VALUES(?,?,?,?,?,?)",
                         (chat_id, "assistant", reply, json.dumps(slugs), int(custom), now))
        await db.execute("UPDATE helper_chats SET updated_at=? WHERE id=?", (now, chat_id))
    return web.json_response({"chat_id": chat_id or None, "reply": reply, "documents": cards(slugs, docs), "custom": custom,
                              "ai": ai_service.ready(), "saved": bool(u)})


@routes.get("/api/helper/chats")
async def chats_api(request):
    u = user(request)
    if not u:
        return web.json_response({"chats": []})
    rows = await db.all_("SELECT id,title,updated_at FROM helper_chats WHERE user_id=? ORDER BY updated_at DESC LIMIT 50", (u["id"],))
    return web.json_response({"chats": [dict(r) for r in rows]})


@routes.get(r"/api/helper/chats/{id:[0-9a-f]{16}}")
async def chat_api(request):
    u = user(request)
    if not u:
        raise ApiError("Войдите, чтобы открыть сохранённые диалоги.", 401, need="login")
    chat = await chat_owner(u, request.match_info["id"])
    docs, _ = await catalog()
    rows = await db.all_("SELECT role,text,slugs,custom FROM helper_msgs WHERE chat_id=? ORDER BY id", (chat["id"],))
    msgs = [{"role": r["role"], "text": r["text"], "documents": cards(json.loads(r["slugs"] or "[]"), docs), "custom": bool(r["custom"])} for r in rows]
    return web.json_response({"id": chat["id"], "title": chat["title"], "messages": msgs})


@routes.post(r"/api/helper/chats/{id:[0-9a-f]{16}}/delete")
async def chat_delete(request):
    u = user(request)
    if not u:
        raise ApiError("Войдите.", 401, need="login")
    chat = await chat_owner(u, request.match_info["id"])
    await db.execute("DELETE FROM helper_msgs WHERE chat_id=?", (chat["id"],))
    await db.execute("DELETE FROM helper_chats WHERE id=?", (chat["id"],))
    return web.json_response({"ok": True})


async def cleanup():
    cut = int(time.time()) - config.doc_keep_days * DAY
    await db.execute("DELETE FROM helper_msgs WHERE chat_id IN (SELECT id FROM helper_chats WHERE updated_at<?)", (cut,))
    await db.execute("DELETE FROM helper_chats WHERE updated_at<?", (cut,))


def setup(app: web.Application):
    app.router.add_routes(routes)
