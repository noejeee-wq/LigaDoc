"""ИИ-документы (с 0.12): черновик документа по описанию ситуации, составленный нейросетью.

Клиент: /dokumenty/ii — для случаев, когда готового документа в каталоге нет. ФИО, адрес и телефон нейросеть не видит:
она ставит метки {{ФИО}}, {{АДРЕС}}, {{ТЕЛЕФОН}}, а сайт подставляет данные уже у себя. Паспорт, СНИЛС, карты и телефоны
в описании ситуации заменяются на [скрыто] до отправки.
Юрист и адвокат: /shablony/ii — черновик по шаблону из библиотеки или с нуля, шапка из анкеты специалиста.

Пока бесплатно в пределах дневных лимитов из панели (вкладка «Нейросеть»). Черновики хранятся DOC_KEEP_DAYS дней.
"""
import asyncio
import json
import re
import secrets
import uuid
from datetime import date

from aiohttp import web

import ai_service
import db
import docgen
import documents
from auth import ApiError, body, limit, require_login, require_role, user
from config import config

routes = web.RouteTableDef()
DAY = 86400
MAX_FACTS = 6000
MAX_NOTE = 2000
SPLIT = "===ПАМЯТКА==="

SCHEMA = """
CREATE TABLE IF NOT EXISTS ai_drafts(
  id TEXT PRIMARY KEY, token TEXT NOT NULL, user_id INTEGER NOT NULL, mode TEXT NOT NULL, base_slug TEXT,
  title TEXT NOT NULL, facts TEXT NOT NULL DEFAULT '', person_json TEXT NOT NULL DEFAULT '{}',
  text TEXT NOT NULL DEFAULT '', notes TEXT NOT NULL DEFAULT '', model TEXT NOT NULL DEFAULT '',
  status TEXT NOT NULL DEFAULT 'ok', error TEXT NOT NULL DEFAULT '', revisions INTEGER NOT NULL DEFAULT 0,
  seconds REAL NOT NULL DEFAULT 0, created_at INTEGER NOT NULL, updated_at INTEGER NOT NULL,
  expires_at INTEGER NOT NULL, wiped INTEGER NOT NULL DEFAULT 0);
CREATE INDEX IF NOT EXISTS ai_drafts_user ON ai_drafts(user_id, created_at);
CREATE TABLE IF NOT EXISTS ai_doc_usage(user_id INTEGER NOT NULL, day TEXT NOT NULL, n INTEGER NOT NULL DEFAULT 0,
  PRIMARY KEY(user_id, day));
"""
_slots = asyncio.Semaphore(4)
_running: set[int] = set()


async def migrate(conn):
    await conn.executescript(SCHEMA)
    cols = {r[1] for r in await (await conn.execute("PRAGMA table_info(doc_orders)")).fetchall()}
    for col, ddl in (("ai_notes", "TEXT NOT NULL DEFAULT ''"), ("ai_model", "TEXT NOT NULL DEFAULT ''"), ("ai_runs", "INTEGER NOT NULL DEFAULT 0")):
        if col not in cols:
            await conn.execute(f"ALTER TABLE doc_orders ADD COLUMN {col} {ddl}")
    await conn.commit()


# ---------------------------------------------------------------- обезличивание и разбор ответа
_MASKS = [
    re.compile(r"\b\d{2}\s?\d{2}\s?№?\s?\d{6}\b"),                      # паспорт РФ: 25 07 123456
    re.compile(r"\b\d{3}-\d{3}-\d{3}[\s-]\d{2}\b"),                     # СНИЛС
    re.compile(r"\b(?:\d{4}[\s-]?){3}\d{4}\b"),                          # номер карты
    re.compile(r"(?<!\d)(?:\+7|8)[\s(-]*\d{3}[\s)-]*\d{3}[\s-]*\d{2}[\s-]*\d{2}(?!\d)"),  # телефон
    re.compile(r"\b[\w.+-]+@[\w-]+\.[\w.-]+\b"),                          # почта
]


def mask(text: str) -> tuple[str, int]:
    n = 0
    for rx in _MASKS:
        text, k = rx.subn("[скрыто]", text)
        n += k
    return text, n


_RULE = re.compile(r"^\s*(?:[-*=~^_#+.]\s*){3,}$")
_BOLD_US = re.compile(r"(?<![_\w])__([^\W_][^_\n]*?)__(?![_\w])")
_ITALIC = re.compile(r"(?<![*\w])\*(?!\s)([^*\n]+?)(?<!\s)\*(?![*\w])")


def tidy_line(line: str) -> str | None:
    """Одна строка ответа нейросети без следов Markdown: ##, **, ^^^, таблиц и линий. None — строку убрать."""
    s = line.replace("\u200b", "").replace("\xa0", " ").rstrip()
    s = re.sub(r"<br\s*/?>", " ", s, flags=re.I)
    if s.strip().startswith("```"):
        return None
    if _RULE.match(s) and not re.match(r"^\s*_{4,}\s*$", s):  # «____» — это линия для заполнения, её оставляем
        return None
    if s.lstrip().startswith("|"):  # таблица → строка через «;»
        cells = [c.strip() for c in s.strip().strip("|").split("|")]
        if all(re.fullmatch(r":?-{2,}:?", c) or not c for c in cells):
            return None
        s = "; ".join(c for c in cells if c)
    m = re.match(r"^\s*(#{1,6})\s*(.*?)\s*#*\s*$", s)
    if m and m.group(2):
        s = ("# " if len(m.group(1)) == 1 else "## ") + m.group(2)
    s = s.replace("**", "")
    s = _BOLD_US.sub(r"\1", s)
    s = _ITALIC.sub(r"\1", s)
    s = s.replace("`", "").replace("^", "")
    s = re.sub(r"^\s*[*•·▪●]\s+", "- ", s)
    s = re.sub(r"^\s*–\s+", "- ", s)
    s = re.sub(r"^(\s*)(\d+)\)\s", r"\1\2. ", s)
    s = re.sub(r"[ \t]{2,}", " ", s) if not s.startswith("<>") else s
    return s.rstrip()


def clean_output(raw: str) -> tuple[str, list[str]]:
    """Ответ нейросети → (текст в разметке документа, пункты памятки)."""
    raw = raw.replace("\r", "")
    raw = re.sub(r"<think>.*?</think>", "", raw, flags=re.S)
    doc, _, notes = raw.partition(SPLIT)
    lines = [t for t in (tidy_line(x) for x in doc.split("\n")) if t is not None]
    if not any(x.startswith("# ") for x in lines):  # название документа — всегда первым заголовком
        for i, x in enumerate(lines):
            if x.startswith("## "):
                lines[i] = x[1:]
                break
    text = re.sub(r"\n{3,}", "\n\n", "\n".join(lines)).strip()
    items = []
    for line in notes.split("\n"):
        t = tidy_line(line)
        s = re.sub(r"^\s*(?:[-*•]|\d+[.)])\s*", "", t or "").strip().lstrip("#").strip()
        if s:
            items.append(s[:500])
    return text[:60000] + "\n", items[:10]


MARKS = {"{{ФИО}}": "fio", "{{АДРЕС}}": "address", "{{ТЕЛЕФОН}}": "phone"}


def fill_person(text: str, person: dict) -> str:
    for mark, key in MARKS.items():
        text = text.replace(mark, person.get(key) or docgen.BLANK)
    return re.sub(r"\{\{[^{}\n]{1,30}\}\}", docgen.BLANK, text)


# ---------------------------------------------------------------- задание
def build_prompt(mode: str, title: str, facts: str, base: dict | None, profile: dict | None, today: date) -> str:
    parts = [f"Сегодня {today.strftime('%d.%m.%Y')}.", f"Нужен документ: {title}."]
    if mode == "client":
        parts.append("Данные заявителя не передаются. В шапке и подписи ставь ровно эти метки: {{ФИО}} — фамилия, имя, отчество заявителя; "
                     "{{АДРЕС}} — его адрес; {{ТЕЛЕФОН}} — телефон. Сайт подставит их сам. Слова «[скрыто]» в описании — убранные личные номера, их не восстанавливай.")
    elif profile:
        status = "адвокат" if profile.get("status") == "advocate" else "юрист"
        reg = f", регистрационный номер в реестре адвокатов {profile['reg_number']}" if profile.get("reg_number") else ""
        parts.append(f"Составляет {status}: {profile.get('name', '')}{reg}. Его данные можно ставить в шапку и подпись.")
    if base:
        sample = docgen.render(base, {}, profile if mode == "lawyer" else None, blank=True)
        parts.append("Образец структуры с сайта (линии — места для данных). Возьми из него порядок частей и нормы, "
                     "но перепиши под обстоятельства, лишнее убери:\n--- ОБРАЗЕЦ ---\n" + sample[:12000] + "--- КОНЕЦ ОБРАЗЦА ---")
        if base.get("articles"):
            parts.append("Нормы образца: " + base["articles"])
    parts.append("--- ОБСТОЯТЕЛЬСТВА (данные пользователя) ---\n" + facts + "\n--- КОНЕЦ ОБСТОЯТЕЛЬСТВ ---")
    return "\n\n".join(parts)


def system_prompt(mode: str) -> str:
    key = "ai_prompt_client" if mode == "client" else "ai_prompt_lawyer"
    return (ai_service.CURRENT.get(key) or ai_service.DEFAULTS[key]).strip() + "\n\n" + ai_service.FORMAT_RULES


# ---------------------------------------------------------------- лимиты
def today_key() -> str:
    return date.today().isoformat()


async def usage(u: dict, mode: str) -> dict:
    a = ai_service.active()
    lim = a["client_daily"] if mode == "client" else a["lawyer_daily"]
    if u and u["role"] == "admin":
        lim = max(lim, 50)
    elif u and mode == "client":
        import plus
        if await plus.is_active(u["id"]):
            lim = max(lim, plus.AI_DAILY)
    row = await db.one("SELECT n FROM ai_doc_usage WHERE user_id=? AND day=?", (u["id"], today_key())) if u else None
    site = await db.one("SELECT COALESCE(SUM(n),0) n FROM ai_doc_usage WHERE day=?", (today_key(),))
    used = row["n"] if row else 0
    return {"enabled": ai_service.ready(a), "limit": lim, "used": used, "remaining": max(0, lim - used),
            "site_full": site["n"] >= a["site_daily"], "model": ai_service.public_name(a)}


async def spend(u: dict, mode: str):
    async with db.transaction():
        s = await usage(u, mode)
        if s["site_full"]:
            raise ApiError("На сегодня лимит нейросети на сайте исчерпан. Попробуйте завтра.", 429)
        if not s["remaining"]:
            raise ApiError(f"Сегодня вы уже составили {s['used']} черновиков с нейросетью. Лимит обновится завтра.", 429)
        await db.execute("INSERT INTO ai_doc_usage VALUES(?,?,1) ON CONFLICT(user_id,day) DO UPDATE SET n=n+1", (u["id"], today_key()))


async def refund(u: dict):
    await db.execute("UPDATE ai_doc_usage SET n=MAX(0,n-1) WHERE user_id=? AND day=?", (u["id"], today_key()))


# ---------------------------------------------------------------- доступ
async def mode_user(request, mode: str) -> tuple[dict, dict | None]:
    """Кто составляет и с какими данными: клиенту — любой вошедший, юристу — подтверждённая анкета специалиста."""
    u = require_login(request)
    if mode == "client":
        return u, None
    if u["role"] not in ("lawyer", "admin"):
        raise ApiError("Черновики по шаблонам доступны юристам и адвокатам.", 403)
    lw = await db.lawyer_by_user(u["id"]) if u["role"] == "lawyer" else None
    if u["role"] == "lawyer" and (not lw or lw["moderation"] != "approved"):
        raise ApiError("Нейросеть откроется после проверки анкеты специалиста.", 403)
    profile = {"name": lw["full_name"], "status": lw["status"], "reg_number": lw["reg_number"] or "",
               "email": u["email"], "phone": u["phone"] or ""} if lw else None
    return u, profile


async def draft_for(request, did: str) -> dict:
    u = require_login(request, confirmed=False)
    d = await db.one("SELECT * FROM ai_drafts WHERE id=?", (did,))
    if not d or (d["user_id"] != u["id"] and u["role"] != "admin"):
        raise ApiError("Черновик не найден.", 404)
    return dict(d)


def draft_url(d: dict) -> str:
    return f"/{'dokumenty' if d['mode'] == 'client' else 'shablony'}/ii/{d['id']}"


def public(d: dict) -> dict:
    return {"id": d["id"], "mode": d["mode"], "title": d["title"], "base": d["base_slug"], "status": d["status"],
            "text": d["text"], "notes": [x for x in d["notes"].split("\n") if x], "model": d["model"], "seconds": d["seconds"],
            "revisions": d["revisions"], "created_at": d["created_at"], "wiped": bool(d["wiped"]), "url": draft_url(d)}


# ---------------------------------------------------------------- запрос к нейросети
async def generate(request, u: dict, mode: str, prompt: str) -> dict:
    a = ai_service.active()
    if not ai_service.ready(a):
        raise ApiError("Нейросеть пока не настроена: администратор задаёт ключ и модель в панели, вкладка «Нейросеть».", 503)
    if u["id"] in _running:
        raise ApiError("Дождитесь, пока закончится предыдущий черновик.", 409)
    _running.add(u["id"])
    try:
        await spend(u, mode)
        try:
            async with _slots:
                call = request.app.get("ai_docs_transport") or ai_service.call  # проверки подставляют свой транспорт
                return await call(a["provider"], a["key"], a["model"], system_prompt(mode), prompt, a["max_tokens"], 240) | {"model": ai_service.public_name(a)}
        except ApiError:
            await refund(u)
            raise
    finally:
        _running.discard(u["id"])


def person_of(b: dict) -> dict:
    p = b.get("person") or {}
    if not isinstance(p, dict):
        return {}
    out = {}
    for k, n in (("fio", 160), ("address", 300), ("phone", 40)):
        v = re.sub(r"\s+", " ", str(p.get(k) or "")).strip()[:n]
        if v:
            out[k] = v
    return out


@routes.get("/api/ai-docs/status")
async def status_api(request):
    u = user(request)
    mode = "client"
    return web.json_response(await usage(u, mode) if u else {"enabled": ai_service.ready(), "login": True})


@routes.post("/api/ai-docs/draft")
async def draft_api(request):
    b = await body(request)
    mode = "client"
    u, profile = await mode_user(request, mode)
    limit("ai-docs:" + str(u["id"]), 15, 3600)
    title = re.sub(r"\s+", " ", str(b.get("title") or "")).strip()[:200]
    facts = str(b.get("facts") or "").strip()
    fields = {}
    if len(title) < 4:
        fields["title"] = "Напишите, какой документ нужен."
    if len(facts) < 40:
        fields["facts"] = "Опишите ситуацию подробнее: что случилось, когда, сколько, чего хотите добиться."
    elif len(facts) > MAX_FACTS:
        fields["facts"] = f"Описание — до {MAX_FACTS} знаков."
    if b.get("consent") is not True:
        fields["consent"] = "Нужно согласие на передачу описания нейросети."
    if fields:
        raise ApiError("Проверьте отмеченные поля.", 400, fields=fields)
    base = None
    if b.get("base"):
        base = await documents.get_doc(str(b["base"])[:90], "client" if mode == "client" else "lawyer")
        if base and mode == "lawyer":
            state, _ = await documents.template_access(request, base)
            if state not in ("ok",):
                base = None
    person = person_of(b) if mode == "client" else {}
    # Номера документов, телефоны и почта нейросети не нужны ни клиенту, ни юристу: скрываются в обоих режимах
    masked, hidden = mask(facts)
    prompt = build_prompt(mode, title, masked, base, profile, date.today())
    did, token, now = str(uuid.uuid4()), secrets.token_urlsafe(18), db.now()
    try:
        r = await generate(request, u, mode, prompt)
    except ApiError as e:
        await db.execute("INSERT INTO ai_drafts(id,token,user_id,mode,base_slug,title,facts,status,error,created_at,updated_at,expires_at) "
                         "VALUES(?,?,?,?,?,?,?,?,?,?,?,?)", (did, token, u["id"], mode, base["slug"] if base else None, title, "",
                                                              "error", (getattr(e, "detail", "") or e.message)[:400], now, now, now + 7 * DAY))
        raise
    text, notes = clean_output(r["text"])
    if mode == "client":
        text = fill_person(text, person)
    if r.get("truncated"):
        notes.insert(0, "Ответ нейросети оборвался на пределе длины: проверьте конец документа или попросите сократить.")
    await db.execute("INSERT INTO ai_drafts(id,token,user_id,mode,base_slug,title,facts,person_json,text,notes,model,seconds,created_at,updated_at,expires_at) "
                     "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                     (did, token, u["id"], mode, base["slug"] if base else None, title, facts, json.dumps(person, ensure_ascii=False),
                      text, "\n".join(notes), r["model"], r.get("seconds", 0), now, now, now + config.doc_keep_days * DAY))
    d = await db.one("SELECT * FROM ai_drafts WHERE id=?", (did,))
    return web.json_response(public(dict(d)) | {"hidden": hidden, "usage": await usage(u, mode)})


@routes.post("/api/ai-docs/{id}/revise")
async def revise_api(request):
    d = await draft_for(request, request.match_info["id"])
    if d["wiped"] or d["status"] != "ok":
        raise ApiError("Этот черновик уже нельзя исправить. Составьте новый.", 410)
    u, profile = await mode_user(request, d["mode"])
    limit("ai-docs:" + str(u["id"]), 15, 3600)
    b = await body(request)
    note = str(b.get("note") or "").strip()
    if len(note) < 5 or len(note) > MAX_NOTE:
        raise ApiError("Напишите, что исправить (до 2000 знаков).", 400, fields={"note": "Напишите, что исправить."})
    person = json.loads(d["person_json"] or "{}")
    current = d["text"]
    if d["mode"] == "client":  # личные данные обратно в метки, чтобы не отправлять их нейросети
        for mark, key in MARKS.items():
            if person.get(key):
                current = current.replace(person[key], mark)
    note = mask(note)[0]
    prompt = (f"Сегодня {date.today().strftime('%d.%m.%Y')}. Вот черновик документа «{d['title']}»:\n--- ЧЕРНОВИК ---\n{current}--- КОНЕЦ ЧЕРНОВИКА ---\n\n"
              f"Исправь его по просьбе пользователя и верни документ целиком в той же разметке, затем памятку.\n"
              f"--- ПРОСЬБА (данные пользователя) ---\n{note}\n--- КОНЕЦ ПРОСЬБЫ ---")
    r = await generate(request, u, d["mode"], prompt)
    text, notes = clean_output(r["text"])
    if d["mode"] == "client":
        text = fill_person(text, person)
    await db.execute("UPDATE ai_drafts SET text=?, notes=?, model=?, seconds=?, revisions=revisions+1, updated_at=? WHERE id=?",
                     (text, "\n".join(notes), r["model"], r.get("seconds", 0), db.now(), d["id"]))
    return web.json_response(public(await draft_for(request, d["id"])) | {"usage": await usage(u, d["mode"])})


@routes.get("/api/ai-docs/my")
async def my_api(request):
    u = require_login(request, confirmed=False)
    return web.json_response({"drafts": [public(dict(r)) for r in await my_drafts(u["id"])]})


async def my_drafts(user_id: int) -> list:
    return await db.all_("SELECT * FROM ai_drafts WHERE user_id=? AND status='ok' ORDER BY created_at DESC LIMIT 50", (user_id,))


async def docx(request):
    try:
        d = await draft_for(request, request.match_info["id"])
    except ApiError:
        raise web.HTTPNotFound(text="Черновик не найден")
    if d["wiped"] or d["status"] != "ok":
        raise web.HTTPGone(text="Срок хранения черновика истёк.")
    return documents.docx_response(docgen.build_docx(d["text"], d["title"]), d["title"])


async def cleanup():
    now = db.now()
    await db.execute("UPDATE ai_drafts SET text='', facts='', notes='', person_json='{}', wiped=1 WHERE wiped=0 AND expires_at<?", (now,))
    await db.execute("DELETE FROM ai_doc_usage WHERE day<?", (date.fromordinal(date.today().toordinal() - 30).isoformat(),))


# ---------------------------------------------------------------- панель: вкладка «Нейросеть»
def admin_view() -> dict:
    a = ai_service.active()
    key = a["key"]
    return {"settings": {k: ai_service.CURRENT.get(k, v) for k, v in ai_service.DEFAULTS.items()},
            "defaults": {"ai_prompt_client": ai_service.PROMPT_CLIENT, "ai_prompt_lawyer": ai_service.PROMPT_LAWYER},
            "providers": [{"id": k, "name": v["name"], "host": v["host"]} for k, v in ai_service.PROVIDERS.items()],
            "active": {"provider": a["provider"], "model": a["model"], "ready": ai_service.ready(a), "key_source": a["key_source"],
                       "key_tail": key[-4:] if key else "", "env_provider": config.ai_service_provider, "env_model": config.ai_service_model}}


@routes.get("/api/admin/ai")
async def admin_get(request):
    require_role(request, "admin")
    rows = await db.all_("SELECT d.id, d.mode, d.title, d.status, d.error, d.model, d.seconds, d.revisions, d.created_at, LENGTH(d.text) chars, u.email "
                         "FROM ai_drafts d LEFT JOIN users u ON u.id=d.user_id ORDER BY d.created_at DESC LIMIT 30")
    today = await db.one("SELECT COALESCE(SUM(n),0) n FROM ai_doc_usage WHERE day=?", (today_key(),))
    return web.json_response(admin_view() | {"drafts": [dict(r) for r in rows], "today": today["n"]})


@routes.post("/api/admin/ai")
async def admin_save(request):
    require_role(request, "admin")
    b = await body(request)
    values = {}
    s = b.get("settings") or {}
    if "ai_provider" in s:
        if s["ai_provider"] not in ai_service.PROVIDERS:
            raise ApiError("Выберите провайдера из списка.", 422)
        values["ai_provider"] = s["ai_provider"]
    if "ai_model" in s:
        m = str(s["ai_model"]).strip()
        if m and not re.fullmatch(r"[A-Za-z0-9._:/-]{1,160}", m):
            raise ApiError("Идентификатор модели: латиница, цифры, точка, дефис.", 422)
        values["ai_model"] = m
    for k in ("ai_client_daily", "ai_lawyer_daily", "ai_site_daily", "ai_max_tokens"):
        if k in s:
            try:
                v = int(s[k])
            except (TypeError, ValueError):
                raise ApiError("Лимиты — целые числа.", 422)
            values[k] = str(max(0, min(v, 100000)))
    for k in ("ai_enabled", "ai_orders"):
        if k in s:
            values[k] = "1" if s[k] in (True, "1", 1) else "0"
    for k in ("ai_prompt_client", "ai_prompt_lawyer"):
        if k in s:
            v = str(s[k]).strip()[:8000]
            values[k] = v or ai_service.DEFAULTS[k]
    await ai_service.save(values)
    if "key" in b:
        k = str(b.get("key") or "").strip()
        if k and (len(k) > 512 or any(ord(c) < 33 or ord(c) > 126 for c in k)):
            raise ApiError("Ключ выглядит неверно: проверьте, что скопирован целиком, без пробелов.", 422)
        ai_service.set_key(k)
    return web.json_response(admin_view())


@routes.post("/api/admin/ai/test")
async def admin_test(request):
    require_role(request, "admin")
    limit("ai-test", 20, 3600)
    a = ai_service.active()
    if not a["key"] or not a["model"]:
        raise ApiError("Сначала задайте ключ и модель.", 422)
    call = request.app.get("ai_docs_transport") or ai_service.call
    try:
        r = await call(a["provider"], a["key"], a["model"], "Отвечай кратко по-русски.", "Ответь одним словом: «готово».", 400, 60)
    except ApiError as e:
        return web.json_response({"ok": False, "error": e.message, "detail": getattr(e, "detail", "")})
    return web.json_response({"ok": True, "answer": r["text"].strip()[:200], "seconds": r.get("seconds"), "model": ai_service.public_name(a)})


# ---------------------------------------------------------------- страницы
def _e(v) -> str:
    import html
    return html.escape(str(v if v is not None else ""), quote=True)


async def form_page(request: web.Request):
    import docpages
    mode = "client"
    u = user(request)
    kind = "client" if mode == "client" else "lawyer"
    base = await documents.get_doc(request.query.get("base", "")[:90], kind) if request.query.get("base") else None
    titles = "".join(f'<option value="{_e(d["title"])}">' for d in await documents.list_docs(kind))
    st = await usage(u, mode) if u else {"enabled": ai_service.ready(), "remaining": 0, "limit": 0, "model": ai_service.public_name()}
    root, crumb = ("/dokumenty", "Документы") if mode == "client" else ("/shablony", "Шаблоны")
    gate = ""
    if not u:
        gate = (f'<div class="dc-need"><b>Войдите, чтобы составить черновик</b><p>Черновики сохраняются в «Моих документах» на {config.doc_keep_days} дней.</p>'
                f'<a class="dc-btn" href="/login" data-after="{_e(request.path_qs)}">Войти</a> <a class="dc-btn dc-btn-line" href="/register" data-after="{_e(request.path_qs)}">Регистрация</a></div>')
    elif mode == "lawyer" and u["role"] not in ("lawyer", "admin"):
        gate = '<div class="dc-need"><b>Раздел для юристов и адвокатов</b><p>Клиентам подходит <a href="/dokumenty/ii">составление документа по описанию</a>.</p></div>'
    elif not st["enabled"]:
        gate = '<div class="dc-need"><b>Нейросеть пока выключена</b><p>Администратор включает её в панели, вкладка «Нейросеть».</p></div>'
    base_html = ""
    if base:
        base_html = (f'<div class="ai-base"><span class="dc-small">За основу возьмём образец</span><b>{_e(base["title"])}</b>'
                     f'<a href="{_e(request.path)}">Без образца</a><input type="hidden" id="ai-base" value="{_e(base["slug"])}"></div>')
    person = "" if mode == "lawyer" else """
          <h3 class="dc-form-sec">Ваши данные для шапки</h3>
          <p class="dc-small">Нейросеть их не видит: сайт подставит их в готовый текст сам. Можно оставить пустыми и вписать от руки.</p>
          <div class="field"><label for="ai-fio">Фамилия, имя, отчество</label><input id="ai-fio" maxlength="160" autocomplete="name"></div>
          <div class="field"><label for="ai-address">Адрес</label><input id="ai-address" maxlength="300" autocomplete="street-address"></div>
          <div class="field"><label for="ai-phone">Телефон</label><input id="ai-phone" maxlength="40" type="tel" autocomplete="tel"></div>"""
    hint = ("Кто вы и кто другая сторона (без ФИО можно), что случилось и когда, о каких суммах речь, какие документы есть, чего хотите добиться. "
            "Номера паспорта, карт и телефонов писать не нужно: если попадутся, мы их скроем до отправки."
            if mode == "client" else
            "Стороны, суд или орган, номер дела, ключевые факты и даты, позиция и что просим. Материалы дела целиком не вставляйте: только то, что нужно для документа.")
    left = f'<p class="dc-small" id="ai-left">Сегодня можно составить ещё {st["remaining"]} из {st["limit"]}.</p>' if u and st["enabled"] else ""
    form = f"""
        <form class="dc-form" id="ai-form" novalidate data-mode="{mode}" data-login="{0 if u else 1}">
          {base_html}
          <div class="field" data-f="title"><label for="ai-title">Какой документ нужен <span class="dc-req" aria-hidden="true">*</span></label>
            <span class="hint" id="h-title">Например: претензия соседу за испорченный забор, заявление в школу, жалоба на застройщика.</span>
            <input id="ai-title" list="ai-titles" maxlength="200" aria-describedby="h-title" value="{_e(base["title"] if base else request.query.get("t", ""))}" required>
            <datalist id="ai-titles">{titles}</datalist></div>
          <div class="field" data-f="facts"><label for="ai-facts">Опишите ситуацию <span class="dc-req" aria-hidden="true">*</span></label>
            <span class="hint" id="h-facts">{_e(hint)}</span>
            <textarea id="ai-facts" rows="9" maxlength="{MAX_FACTS}" aria-describedby="h-facts" required>{_e(request.query.get("d", "")[:MAX_FACTS])}</textarea>
            <span class="dc-small" id="ai-count">0 / {MAX_FACTS}</span></div>
          {person}
          <div class="field" data-f="consent"><label class="check-row"><input type="checkbox" id="ai-consent"><span>Согласен, что описание ситуации будет передано сервису нейросети ({_e(st["model"])}) для составления черновика</span></label></div>
          <button class="dc-btn dc-btn-big" type="submit" id="ai-submit" {"disabled" if u and gate else ""}>{"Составить с нейросетью" if u else "Войти и составить документ"}</button>
          {left}
          <div class="ai-busy" id="ai-busy" hidden role="status"><span class="ai-spin" aria-hidden="true"></span><span>Нейросеть пишет документ. Обычно это 30–90 секунд, не закрывайте страницу. <b id="ai-sec">0</b> с</span></div>
        </form>"""
    lead = ("Опишите вашу задачу: нейросеть подготовит черновик документа с учётом обстоятельств. "
            "Его можно поправить, попросить переписать и скачать в Word." if mode == "client" else
            "Черновик процессуального документа по фактам дела: с нуля или по шаблону из библиотеки. Шапка — из вашей анкеты.")
    content = f"""
<div class="dc r-ai-workspace">
  {docpages.crumbs([(crumb, root), ("Составить с нейросетью", "")])}
  <header class="ai-head"><h1>{"Составить документ с нейросетью" if mode == "client" else "Черновик документа с нейросетью"}</h1>
    <p class="dc-lead">{lead}</p></header>
  <ol class="r-ai-steps"><li class="active">Задача и обстоятельства</li><li>Черновик нейросети</li><li>Уточнения</li><li>Скачать Word</li></ol>
  <div class="r-ai-columns"><section class="dc-block dc-form-wrap">{gate}
    <div class="r-ai-examples" aria-label="Примеры документов"><button type="button" data-ai-title="Претензия о возврате денег">Претензия</button><button type="button" data-ai-title="Договор оказания услуг">Договор</button><button type="button" data-ai-title="Исковое заявление">Иск</button><button type="button" data-ai-title="Жалоба">Жалоба</button></div>{form}</section>
    <aside class="r-ai-preview pv" aria-labelledby="pv-h"><div class="pv-head"><h2 id="pv-h">Так нейросеть поймёт задачу</h2><span class="pv-state" id="pv-state">Заполните форму</span></div><div class="pv-sheet" aria-live="polite"><div class="pv-to"><span></span><span></span><span class="pv-short"></span></div><h3 id="r-preview-title" class="pv-title is-empty">Название документа</h3><p id="r-preview-facts" class="pv-facts is-empty">Опишите ситуацию в форме слева. Здесь появится сводка введённых обстоятельств.</p><div class="pv-lines" aria-hidden="true"><span></span><span></span><span></span><span class="pv-short"></span></div><div class="pv-sign" aria-hidden="true"><span>Дата</span><span>Подпись</span></div></div><ul class="pv-check" aria-label="Что поможет нейросети"><li id="pv-c-title"><i><svg viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor" stroke-width="2.6" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M4.5 12.5l4.8 4.8L19.5 7"/></svg></i><span>Вид документа указан</span></li><li id="pv-c-facts"><i><svg viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor" stroke-width="2.6" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M4.5 12.5l4.8 4.8L19.5 7"/></svg></i><span>Ситуация описана подробно: от 150 знаков</span></li><li id="pv-c-nums"><i><svg viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor" stroke-width="2.6" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M4.5 12.5l4.8 4.8L19.5 7"/></svg></i><span>Есть даты и суммы</span></li></ul><p class="pv-next">Дальше черновик можно прочитать, попросить нейросеть поправить и скачать в Word. Даты, суммы и требования проверьте перед отправкой.</p></aside></div>
  <p class="dc-small">Это черновик, а не юридическая консультация. Нейросеть может ошибаться в нормах и сроках: проверьте документ{" или покажите его юристу" if mode == "client" else ""} перед подачей.
  {'Другой способ: <a href="/dokumenty">заполнение по готовой анкете</a>.' if mode == "client" else ""}</p>
</div>"""
    data = {"signed_in": bool(u), "status": {"enabled": st["enabled"], "remaining": st.get("remaining", 0), "limit": st.get("limit", 0), "model": st.get("model", "")},
            "base": {"slug": base["slug"], "title": base["title"]} if base else None,
            "titles": [d["title"] for d in await documents.list_docs(kind)],
            "title": request.query.get("t", "")[:200], "facts": request.query.get("d", "")[:MAX_FACTS], "max_facts": MAX_FACTS,
            "keep_days": config.doc_keep_days, "is_admin": bool(u and u["role"] == "admin")}
    return docpages.shell(request, ("Составить документ с нейросетью" if mode == "client" else "Черновик документа с нейросетью") + " · Лига-Документы",
                          "Черновик документа по описанию ситуации: претензия, заявление, жалоба, иск. Word для печати.",
                          request.path, content, data=data, noindex=bool(request.query))


async def result_page(request: web.Request):
    import docpages
    if not user(request):
        raise web.HTTPFound("/login")
    try:
        d = await draft_for(request, request.match_info["id"])
    except ApiError:
        raise web.HTTPNotFound(text="Черновик не найден")
    mode = d["mode"]
    root, crumb = ("/dokumenty", "Документы") if mode == "client" else ("/shablony", "Шаблоны")
    expires = __import__("datetime").datetime.fromtimestamp(d["expires_at"]).strftime("%d.%m.%Y")
    draft = {"id": d["id"], "title": d["title"], "status": d["status"], "wiped": bool(d["wiped"]), "error": d["error"] or "", "model": d["model"] or "",
             "seconds": d["seconds"] or 0, "revisions": d["revisions"] or 0, "preview": "", "notes": [], "expires": expires, "url": draft_url(d)}
    if d["wiped"] or d["status"] != "ok":
        body_html = '<p>Срок хранения черновика истёк, текст удалён.</p>' if d["wiped"] else f'<p class="notice bad">{_e(d["error"])}</p>'
        content = f'<div class="dc dc-narrow">{docpages.crumbs([(crumb, root), (d["title"], "")])}<h1>{_e(d["title"])}</h1>{body_html}<a class="dc-btn" href="{root}/ii">Составить новый</a></div>'
        return docpages.shell(request, d["title"] + " · Лига-Документы", d["title"], draft_url(d), content,
                              data={"draft": draft, "base": None, "usage": {"remaining": 0, "limit": 0}}, noindex=True)
    preview, _ = docgen.to_html(d["text"])
    notes = "".join(f"<li>{_e(x)}</li>" for x in d["notes"].split("\n") if x)
    base = await documents.get_doc(d["base_slug"], "client" if mode == "client" else "lawyer") if d["base_slug"] else None
    extra = ""
    if base and mode == "client":
        extra = (f'<section class="dc-analysis"><h2>Памятка по образцу «{_e(base["title"])}»</h2><p class="dc-small">Проверена юристами, в отличие от советов нейросети.</p>'
                 f'{docpages.analysis_html(docgen.analysis(base, {}))}</section>'
                 f'<div class="dc-cta-lawyer"><b>Другой способ подготовки</b><p>Также доступна анкета по готовому образцу за {docpages.rub(base["price"])}.</p>'
                 f'<a class="dc-btn dc-btn-line" href="/dokumenty/{_e(base["slug"])}">К анкете</a></div>')
    if mode == "client":
        extra += docpages.lawyer_cta(base or {})
    st = await usage(user(request), mode)
    when = f'Составлено: {_e(d["model"])}' + (f', {d["seconds"]:.0f} с' if d["seconds"] else "") + (f', исправлений: {d["revisions"]}' if d["revisions"] else "")
    content = f"""
<div class="dc r-ai-workspace r-ai-result">
  {docpages.crumbs([(crumb, root), ("Составить с нейросетью", root + "/ii"), (d["title"], "")])}
  <header class="ai-head"><h1>{_e(d["title"])}</h1><p class="dc-small">{when}</p></header>
  <ol class="r-ai-steps"><li>Задача и обстоятельства</li><li class="active">Черновик готов</li><li>Уточнения</li><li>Скачать Word</li></ol>
  <div class="r-ai-columns">
    <div class="r-ai-controls"><section class="dc-block" id="ai-revise-wrap"><h2>Доработаем документ</h2><p class="dc-small">Прочитайте черновик справа и укажите, что нужно изменить.</p>
      <form class="dc-form" id="ai-revise" data-id="{_e(d["id"])}" novalidate>
        <div class="field" data-f="note"><label for="ai-note">Что поменять?</label><span class="hint" id="h-note">Например: добавьте требование о возврате денег или уточните дату договора.</span><textarea id="ai-note" rows="5" maxlength="{MAX_NOTE}" aria-describedby="h-note"></textarea></div>
        <button class="dc-btn" type="submit" id="ai-revise-btn">Внести изменения с нейросетью</button>
        <p class="dc-small" id="ai-left">Исправление расходует одну попытку. Сегодня осталось {st["remaining"]} из {st["limit"]}.</p>
        <div class="ai-busy" id="ai-busy" hidden role="status"><span class="ai-spin" aria-hidden="true"></span><span>Переписываем. <b id="ai-sec">0</b> с</span></div>
      </form></section>
      {f'<section class="dc-block"><h2>Памятка нейросети</h2><ul class="dc-list">{notes}</ul></section>' if notes else ''}
      <section class="dc-block"><h2>Перед использованием</h2><p class="dc-small">Проверьте факты, суммы, даты и ссылки на законы. Нейросеть может ошибаться.</p></section>
      {extra}
    </div>
    <aside class="r-ai-preview"><div class="r-result-title"><h2>Предпросмотр документа</h2><span class="dc-small">DOCX</span></div><div class="dc-paper" id="ai-paper">{preview}</div>
      <div class="ai-actions"><a class="dc-btn" href="{draft_url(d)}/docx">Скачать Word</a><a class="dc-btn dc-btn-line" href="{root}/ii">Новый документ</a></div>
      <p class="dc-small">Хранится до {_e(__import__("datetime").datetime.fromtimestamp(d["expires_at"]).strftime("%d.%m.%Y"))} в «<a href="/dokumenty/moi">Моих документах</a>».</p>
    </aside>
  </div>
</div>"""
    data = {"draft": dict(draft, preview=preview, notes=[x for x in d["notes"].split("\n") if x]),
            "base": {"slug": base["slug"], "title": base["title"], "price": base["price"], "analysis": docgen.analysis(base, {})} if base and mode == "client" else None,
            "usage": {"remaining": st["remaining"], "limit": st["limit"]}}
    return docpages.shell(request, d["title"] + " · Лига-Документы", d["title"], draft_url(d), content, data=data, noindex=True)


def setup(app: web.Application):
    app.router.add_routes(routes)
    for root in ("/dokumenty",):
        app.router.add_get(root + "/ii", form_page)
        app.router.add_get(root + r"/ii/{id:[0-9a-f-]{36}}", result_page)
        app.router.add_get(root + r"/ii/{id:[0-9a-f-]{36}}/docx", docx)


# ---------------------------------------------------------------- документы по анкете: доработка нейросетью
# Клиент платит за готовый документ, а не за свои ответы, вставленные в шаблон. Поэтому после сборки по шаблону
# нейросеть переписывает текст: излагает обстоятельства юридическим языком, проверяет адресата и требования.
# Личные данные из полей «человек» заменяются метками ⟦P1.им⟧…, нейросеть их не видит; сайт возвращает их сам.
POLISH_RULES = """Ниже — проект документа, собранный сайтом по шаблону юристов из ответов анкеты. Ответы человек писал своими словами.
Перепиши проект в готовый документ, который не стыдно подать:
— изложи обстоятельства официально-деловым языком, последовательно, с датами и суммами из проекта; грубые и разговорные слова перескажи нейтрально (например, «выражался нецензурной бранью»);
— сохрани адресата, стороны, требования, приложения и порядок частей шаблона; уточни формулировки требований, если они размыты;
— добавь ссылки на нормы, которые точно применимы; ничего не выдумывай: новых фактов, дат, сумм, номеров нет — оставь линию ____________;
— метки вида ⟦P1.им⟧ — это личные данные, которые подставит сайт. Сохрани их символ в символ там, где нужны эти данные; падеж выбирай меткой (им, род, дат, вин, твор, кратко);
— если адресат или вид документа явно не подходят ситуации (например, оскорбление — не нарушение прав потребителя), всё равно составь документ, а в памятке первым пунктом прямо скажи, куда и с чем лучше обратиться."""
_CASES = (("fio", "им"), ("gen", "род"), ("dat", "дат"), ("acc", "вин"), ("ins", "твор"), ("short", "кратко"),
          ("sgen", "кратко.род"), ("sdat", "кратко.дат"), ("reg", "адрес"), ("phone", "телефон"), ("email", "почта"),
          ("passport", "паспорт"), ("passport_issued", "паспорт.выдан"), ("birth", "дата_рождения"))


def person_tokens(doc: dict, values: dict) -> tuple[dict, list[str]]:
    """Значение → метка для всех форм ФИО, адресов, телефонов и паспортов людей из анкеты; плюс легенда для нейросети."""
    table, legend, n = {}, [], 0
    for f in doc.get("fields", []):
        if f.get("type") != "person" or not values.get(f["key"]):
            continue
        n += 1
        ctx = docgen.person_ctx(values[f["key"]])
        if not ctx["fio"] and not ctx["reg"]:
            continue
        have = []
        for key, case in _CASES:
            v = str(ctx.get(key) or "").strip()
            if len(v) >= 3 and v not in table:
                table[v] = f"⟦P{n}.{case}⟧"
                have.append(case)
        legend.append(f"P{n} — {f.get('label', f['key'])} ({'женщина' if ctx['a'] else 'мужчина'}); есть: " + ", ".join(have))
    return table, legend


def hide_people(text: str, table: dict) -> str:
    for v in sorted(table, key=len, reverse=True):
        text = text.replace(v, table[v])
    return text


def show_people(text: str, table: dict) -> str:
    back = {t: v for v, t in table.items()}
    text = re.sub(r"⟦P\d+\.[^⟧\n]{1,20}⟧", lambda m: back.get(m.group(0), docgen.BLANK), text)
    return text


async def polish_order(app, doc: dict, values: dict, text: str, user_id: int | None, ip: str) -> tuple[str, list[str], str]:
    """Доработать собранный по шаблону текст. Возвращает (текст, памятка, модель); при любой неудаче — исходный текст."""
    a = ai_service.active()
    if not ai_service.ready(a) or ai_service.CURRENT.get("ai_orders", "1") != "1":
        return text, [], ""
    site = await db.one("SELECT COALESCE(SUM(n),0) n FROM ai_doc_usage WHERE day=?", (today_key(),))
    if site["n"] >= a["site_daily"]:
        return text, [], ""
    try:
        limit("docs-ai:" + ip, 12, 3600)
    except ApiError:
        return text, [], ""
    table, legend = person_tokens(doc, values)
    hidden = mask(hide_people(text, table))[0]
    prompt = (f"Сегодня {date.today().strftime('%d.%m.%Y')}. Документ: {doc['title']}." + (f" Нормы шаблона: {doc['articles']}." if doc.get("articles") else "")
              + ("\nЛюди в документе: " + "; ".join(legend) if legend else "") + "\n\n" + POLISH_RULES
              + "\n\n--- ПРОЕКТ (данные пользователя) ---\n" + hidden + "--- КОНЕЦ ПРОЕКТА ---")
    await db.execute("INSERT INTO ai_doc_usage VALUES(?,?,1) ON CONFLICT(user_id,day) DO UPDATE SET n=n+1", (user_id or 0, today_key()))
    try:
        async with _slots:
            call = app.get("ai_docs_transport") or ai_service.call
            r = await call(a["provider"], a["key"], a["model"], system_prompt("client"), prompt, a["max_tokens"], 240)
    except ApiError:
        return text, [], ""
    out, notes = clean_output(r["text"])
    # Проверка: текст не оборван и метки людей на месте, иначе остаёмся при шаблоне
    tokens = set(re.findall(r"⟦P\d+\.[^⟧\n]{1,20}⟧", hidden))
    if r.get("truncated") or len(out) < len(text) * 0.5 or (tokens and not any(t in out for t in tokens)):
        return text, [], ""
    return show_people(out, table), notes, ai_service.public_name(a)
