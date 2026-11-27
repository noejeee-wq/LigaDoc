"""Проверка анкеты документа до оформления (0.17.0).

Человек заполняет анкету документа из каталога, нажимает «Проверить анкету» (или «Посмотреть документ»),
и замечания появляются прямо под полями. Проверка в два слоя:
1. правила без нейросети: обязательные поля, даты и сроки, формат паспорта, суммы, поля «только если выбрали…»;
2. нейросеть, если она включена в панели: смотрит ответы глазами юриста и предлагает дописанный текст
   для полей с описанием (кнопка «Вставить» в анкете). Личные данные людей ей не отправляются:
   ФИО, адреса и паспорта заменяются метками, телефоны и номера скрываются ai_docs.mask.
При любой ошибке нейросети остаются замечания по правилам.
"""
import json
import re
from datetime import date

from aiohttp import web

import ai_service
import db
import docgen
from auth import ApiError, body, client_ip, limit, user

routes = web.RouteTableDef()
LEVELS = ("error", "warn", "tip")
MAX_REMARKS = 12
ONLY_IF = re.compile(r"[Тт]олько если выбрали «([^»]+)»")
PASSPORT = re.compile(r"^\d{2}\s?\d{2}\s?\d{6}$")


def _date(v) -> date | None:
    try:
        return date.fromisoformat(str(v)[:10])
    except (TypeError, ValueError):
        return None


def _money(v) -> float | None:
    s = re.sub(r"[\s ₽]", "", str(v or "")).replace(",", ".")
    try:
        return float(s) if s else None
    except ValueError:
        return None


def note(field: str | None, level: str, text: str, suggest: str | None = None, sub: str | None = None) -> dict:
    return {"field": field, "sub": sub, "level": level, "text": text, "suggest": suggest, "source": "rules"}


def rule_check(doc: dict, values: dict, today: date | None = None) -> list[dict]:
    today = today or date.today()
    out: list[dict] = []
    fields = doc.get("fields", [])
    by_key = {f["key"]: f for f in fields}
    for k, msg in docgen.missing(doc, values).items():
        out.append(note(k, "error", "Обязательное поле: без него документ не собрать."))
    for f in fields:
        k, typ, v = f["key"], f.get("type", "text"), values.get(f["key"])
        if typ == "person" and isinstance(v, dict):
            name = (v.get("name") or "").strip()
            if name and len(name.split()) < 2:
                out.append(note(k, "warn", "Укажите фамилию, имя и отчество полностью, как в паспорте.", sub="name"))
            if name and re.search(r"[A-Za-z0-9]", name):
                out.append(note(k, "warn", "В ФИО попали латинские буквы или цифры. Проверьте написание.", sub="name"))
            pas = (v.get("passport") or "").strip()
            if pas and not PASSPORT.match(pas):
                out.append(note(k, "warn", "Серия и номер паспорта: 4 цифры серии и 6 цифр номера, например 2512 345678.", sub="passport"))
            b = _date(v.get("birth_date"))
            if b and b > today:
                out.append(note(k, "error", "Дата рождения в будущем.", sub="birth"))
            elif b and (today - b).days < 18 * 365:
                out.append(note(k, "warn", "По дате рождения человеку нет 18 лет. Для сделки несовершеннолетнего нужно согласие родителей.", sub="birth"))
        elif typ == "date" and v:
            d = _date(v)
            if d and (d.year < 1950 or d.year > today.year + 30):
                out.append(note(k, "warn", "Проверьте год: дата выглядит опечаткой."))
        elif typ == "money" and v:
            m = _money(v)
            if m is None:
                out.append(note(k, "error", "Сумма записана непонятно. Укажите число, например 50 000."))
            elif m <= 0:
                out.append(note(k, "error", "Сумма должна быть больше нуля."))
        elif typ == "textarea" and v and len(str(v).strip()) < 40:
            out.append(note(k, "tip", "Описание короткое. Добавьте даты, суммы и что именно произошло: так документ будет убедительнее."))
        # «Только если выбрали «X»» в подсказке: поле нужно, когда в списке выше выбран этот вариант
        m = ONLY_IF.search(f.get("hint") or "")
        if m and not v:
            for g in fields:
                if g.get("type") == "select" and values.get(g["key"]) == m.group(1):
                    out.append(note(k, "warn", f"Вы выбрали «{m.group(1)}», а это поле пустое."))
                    break
    # Срок раньше даты документа: «Вернуть до», «Срок», «Оплатить до» и т. п.
    doc_date = _date(values.get("date")) or (today if by_key.get("date", {}).get("default") == "today" else None)
    for f in fields:
        lab = (f.get("label") or "").lower()
        if f.get("type") == "date" and f["key"] != "date" and (" до" in " " + lab or lab.startswith("срок")):
            d = _date(values.get(f["key"]))
            if d and doc_date and d < doc_date:
                out.append(note(f["key"], "error", "Срок получается раньше даты документа. Проверьте даты."))
    return out


# ---------------------------------------------------------------- нейросеть
SYSTEM = ("Ты помощник юриста. Проверяешь анкету, по которой будет собран документ по шаблону. "
          "Отвечаешь только JSON без пояснений вокруг.")


def describe(doc: dict, values: dict) -> tuple[str, dict]:
    """Анкета для нейросети без личных данных: люди — метками P1, P2; свободный текст — после маскировки."""
    import ai_docs
    table, _ = ai_docs.person_tokens(doc, values)
    lines, n = [], 0
    for f in doc.get("fields", []):
        k, typ, v = f["key"], f.get("type", "text"), values.get(f["key"])
        label = f.get("label", k)
        if typ == "person":
            n += 1
            have = [s for s in ("name", "reg_address", "birth_date", "passport", "passport_issued", "phone") if isinstance(v, dict) and v.get(s)]
            lines.append(f"- {k} | человек | {label}: P{n}, заполнено: {', '.join(have) or 'ничего'}")
            continue
        if typ == "check":
            shown = "да" if v else "нет"
        elif v in (None, ""):
            shown = "(пусто)"
        else:
            shown = ai_docs.mask(ai_docs.hide_people(str(v), table))[0][:1500]
        lines.append(f"- {k} | {typ} | {label}{' (обязательное)' if f.get('required') else ''}: {shown}")
    return "\n".join(lines), table


def build_prompt(doc: dict, form: str, today: date) -> str:
    return (f"Сегодня {today.strftime('%d.%m.%Y')}. Документ: «{doc['title']}». {doc.get('summary', '')}"
            + (f" Нормы: {doc['articles']}." if doc.get("articles") else "")
            + "\n\nАнкета (ключ | тип | вопрос: ответ):\n" + form
            + """

Проверь ответы как юрист перед составлением документа:
— противоречия между ответами, нереальные даты и сроки, суммы, не подходящие к ситуации;
— чего не хватает, чтобы документ сработал (дата события, сумма, требование, срок ответа, приложения);
— поля с описанием (тип textarea или text) перепиши ясным деловым языком, если они размыты, разговорные или неполные.
Правила:
— не выдумывай факты, даты, суммы, имена и номера; чего нет в ответах, оставь линией ____________;
— метки ⟦P1.им⟧ и [скрыто] — это скрытые личные данные, не раскрывай и не придумывай их;
— поле, к которому нет замечаний, не упоминай; если всё хорошо, верни пустой список;
— не больше 8 замечаний, каждое — одно-два коротких предложения, обращайся на «вы».
Формат ответа, строго JSON:
{"remarks":[{"field":"ключ поля или null","level":"error|warn|tip","text":"замечание","suggest":"готовый текст для поля или null"}]}
suggest давай только для полей типа textarea или text — это полный новый текст поля, а не добавка.""")


def parse(raw: str, doc: dict, table: dict) -> list[dict]:
    import ai_docs
    raw = re.sub(r"<think>.*?</think>", "", raw or "", flags=re.S)
    m = re.search(r"\{.*\}", raw, re.S)
    if not m:
        return []
    try:
        data = json.loads(m.group(0))
    except ValueError:
        return []
    types = {f["key"]: f.get("type", "text") for f in doc.get("fields", [])}
    out = []
    for r in (data.get("remarks") or [])[:MAX_REMARKS]:
        if not isinstance(r, dict) or not str(r.get("text") or "").strip():
            continue
        field = r.get("field") if r.get("field") in types else None
        level = r.get("level") if r.get("level") in LEVELS else "tip"
        suggest = r.get("suggest")
        if not (isinstance(suggest, str) and suggest.strip() and field and types[field] in ("text", "textarea")):
            suggest = None
        else:
            suggest = ai_docs.show_people(suggest.strip(), table)[:4000 if types[field] == "textarea" else 400]
        out.append({"field": field, "sub": None, "level": level, "text": ai_docs.show_people(str(r["text"]).strip(), table)[:500],
                    "suggest": suggest, "source": "ai"})
    return out


async def ai_check(app, doc: dict, values: dict, ip: str, user_id: int | None) -> tuple[list[dict], str, str]:
    """Замечания нейросети. Возвращает (замечания, модель, причина, если нейросеть не спрашивали)."""
    import ai_docs
    a = ai_service.active()
    if not ai_service.ready(a):
        return [], "", "off"
    site = await db.one("SELECT COALESCE(SUM(n),0) n FROM ai_doc_usage WHERE day=?", (ai_docs.today_key(),))
    if site["n"] >= a["site_daily"]:
        return [], "", "limit"
    try:
        limit("docs-check:" + ip, 30, 3600)
    except ApiError:
        return [], "", "limit"
    form, table = describe(doc, values)
    await db.execute("INSERT INTO ai_doc_usage VALUES(?,?,1) ON CONFLICT(user_id,day) DO UPDATE SET n=n+1", (user_id or 0, ai_docs.today_key()))
    try:
        async with ai_docs._slots:
            call = app.get("ai_docs_transport") or ai_service.call
            r = await call(a["provider"], a["key"], a["model"], SYSTEM, build_prompt(doc, form, date.today()), 2500, 90)
    except ApiError:
        return [], "", "error"
    return parse(r["text"], doc, table), ai_service.public_name(a), ""


@routes.post("/api/docs/item/{slug}/check")
async def check_api(request):
    import documents
    limit("docs-check-rules:" + client_ip(request), 60, 600)
    d = await documents.get_doc(request.match_info["slug"], "client")
    if not d:
        raise ApiError("Документ не найден.", 404)
    data = await body(request)
    values = docgen.clean_values(d, data.get("values") or {})
    remarks = rule_check(d, values)
    model, why = "", "skip"
    if not any(r["level"] == "error" for r in remarks) or data.get("ai_anyway"):
        u = user(request)
        extra, model, why = await ai_check(request.app, d, values, client_ip(request), u["id"] if u else None)
        seen = {(r["field"], r["text"]) for r in remarks}
        remarks += [r for r in extra if (r["field"], r["text"]) not in seen]
    order = {"error": 0, "warn": 1, "tip": 2}
    keys = [f["key"] for f in d.get("fields", [])]
    remarks.sort(key=lambda r: (order[r["level"]], keys.index(r["field"]) if r["field"] in keys else len(keys)))
    return web.json_response({"remarks": remarks[:MAX_REMARKS + 6], "ai": bool(model), "model": model, "ai_state": why or "ok"})
