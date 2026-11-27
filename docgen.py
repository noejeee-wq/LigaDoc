"""Сборка документов по шаблонам: подстановка ответов анкеты, склонение ФИО, Word без сторонних библиотек,
госпошлина, сроки и поиск по ситуации. Нейросеть здесь не используется: документ собирается строго по шаблону.

Разметка шаблонов та же, что в программе ЛИГА Практика (docs.py), поэтому шаблоны переносятся без правок:
  # Текст      — по центру, жирным (заголовок)
  ## Текст     — по центру
  > Текст      — по правому краю
  <>Слева|Справа — строка из двух частей (место и дата)
  - Текст      — абзац без красной строки
  ____ Подпись — строка подписи
  остальное   — абзац по ширине с красной строкой.
  ?поле текст  — строка выводится, только если поле заполнено; !поле — только если пустое
  {{поле}}, {{лицо.gen}}, {{поле|}} (пусто вместо линии) — подстановки.
"""
from __future__ import annotations

import html
import io
import re
import zipfile
from datetime import date, timedelta

BLANK = "____________"
MONTHS = ["января", "февраля", "марта", "апреля", "мая", "июня", "июля", "августа", "сентября", "октября", "ноября", "декабря"]

# ------------------------------------------------------------------ склонение ФИО (как в ЛИГА Практике)
_HUSH = "гкхжшщч"


def _first_name(w: str, case: str, female: bool) -> str:
    lw = w.lower()
    if lw.endswith("ия"):
        return w[:-1] + {"gen": "и", "dat": "и", "acc": "ю", "ins": "ей"}[case]
    if lw.endswith("я"):
        return w[:-1] + {"gen": "и", "dat": "е", "acc": "ю", "ins": "ей"}[case]
    if lw.endswith("а"):
        g = "и" if len(lw) > 1 and lw[-2] in _HUSH else "ы"
        return w[:-1] + {"gen": g, "dat": "е", "acc": "у", "ins": "ой"}[case]
    if female:
        if lw.endswith("ь"):
            return w[:-1] + {"gen": "и", "dat": "и", "acc": "ь", "ins": "ью"}[case]
        return w
    stem = {"лев": "Льв", "павел": "Павл", "пётр": "Петр", "петр": "Петр"}.get(lw)
    if stem:
        return stem + {"gen": "а", "dat": "у", "acc": "а", "ins": "ом"}[case]
    if lw.endswith(("й", "ь")):
        return w[:-1] + {"gen": "я", "dat": "ю", "acc": "я", "ins": "ем"}[case]
    if re.search(r"[бвгджзклмнпрстфхцчшщ]$", lw):
        return w + {"gen": "а", "dat": "у", "acc": "а", "ins": "ом"}[case]
    return w


def _patronymic(w: str, case: str, female: bool) -> str:
    lw = w.lower()
    if female and lw.endswith("на"):
        return w[:-1] + {"gen": "ы", "dat": "е", "acc": "у", "ins": "ой"}[case]
    if not female and lw.endswith(("ич", "ыч")):
        return w + {"gen": "а", "dat": "у", "acc": "а", "ins": "ем"}[case]
    return w


def _surname(w: str, case: str, female: bool) -> str:
    lw = w.lower()
    if female:
        if lw.endswith("ая"):
            return w[:-2] + {"gen": "ой", "dat": "ой", "acc": "ую", "ins": "ой"}[case]
        if lw.endswith(("ова", "ева", "ёва", "ина", "ына")):
            return w[:-1] + {"gen": "ой", "dat": "ой", "acc": "у", "ins": "ой"}[case]
        return w
    if lw.endswith(("ой", "ый", "ий")) and len(lw) > 4:
        soft = lw.endswith("ий") and lw[-3] in "жшчщ"
        ins = "им" if lw.endswith("ий") else "ым"
        return w[:-2] + {"gen": "его" if soft else "ого", "dat": "ему" if soft else "ому",
                         "acc": "его" if soft else "ого", "ins": ins}[case]
    if lw.endswith(("ов", "ев", "ёв", "ин", "ын")):
        return w + {"gen": "а", "dat": "у", "acc": "а", "ins": "ым"}[case]
    if lw.endswith(("ых", "их", "ко", "о", "е", "и", "у", "ю")):
        return w
    if re.search(r"[бвгджзклмнпрстфхцчшщ]$", lw):
        return w + {"gen": "а", "dat": "у", "acc": "а", "ins": "ом"}[case]
    return w


def is_female(fio: str) -> bool:
    p = fio.split()
    if len(p) >= 3:
        return p[2].lower().endswith(("на", "кызы"))
    return bool(p) and p[0].lower().endswith(("ова", "ева", "ина", "ая"))


def decline(fio: str, case: str) -> str:
    """ФИО в падеже: gen (кого), dat (кому), acc (кого — винительный), ins (кем). Правила типовые."""
    parts = fio.split()
    if not parts or case == "nom" or len(parts) > 4:
        return fio
    female = is_female(fio)
    out = [_surname(parts[0], case, female)]
    if len(parts) > 1:
        out.append(_first_name(parts[1], case, female))
    if len(parts) > 2:
        out.append(_patronymic(parts[2], case, female))
    return " ".join(out + parts[3:])


def short(fio: str) -> str:
    p = fio.split()
    if len(p) >= 3:
        return f"{p[0]} {p[1][0]}.{p[2][0]}."
    if len(p) == 2:
        return f"{p[0]} {p[1][0]}."
    return fio


# ------------------------------------------------------------------ даты и деньги
def parse_date(v) -> date | None:
    s = str(v or "").strip()
    m = re.fullmatch(r"(\d{1,2})\.(\d{1,2})\.(\d{4})", s)  # 10.01.2025 — так даты вводят вручную
    try:
        return date(int(m[3]), int(m[2]), int(m[1])) if m else date.fromisoformat(s[:10])
    except ValueError:
        return None


def fmt_date(v: str) -> str:
    d = parse_date(v)
    return d.strftime("%d.%m.%Y") if d else str(v or "")


def long_date(v: str) -> str:
    d = parse_date(v)
    return f"«{d.day:02d}» {MONTHS[d.month - 1]} {d.year} г." if d else "«___» __________ 20__ г."


def to_number(v) -> float | None:
    s = re.sub(r"[^\d,.\-]", "", str(v or "")).replace(",", ".")
    if s.count(".") > 1:  # 1.500.000 — разделители разрядов
        s = s.replace(".", "")
    try:
        return float(s) if s else None
    except ValueError:
        return None


def money(v: float) -> str:
    """50000 → «50 000», 1234.5 → «1 234,50»."""
    whole = int(round(v * 100)) // 100
    kop = int(round(v * 100)) % 100
    s = f"{whole:,}".replace(",", "\u00a0")
    return s + (f",{kop:02d}" if kop else "")


_UNITS = ["", "один", "два", "три", "четыре", "пять", "шесть", "семь", "восемь", "девять"]
_UNITS_F = ["", "одна", "две"] + _UNITS[3:]
_TEENS = ["десять", "одиннадцать", "двенадцать", "тринадцать", "четырнадцать", "пятнадцать", "шестнадцать", "семнадцать",
          "восемнадцать", "девятнадцать"]
_TENS = ["", "", "двадцать", "тридцать", "сорок", "пятьдесят", "шестьдесят", "семьдесят", "восемьдесят", "девяносто"]
_HUNDREDS = ["", "сто", "двести", "триста", "четыреста", "пятьсот", "шестьсот", "семьсот", "восемьсот", "девятьсот"]


def plural(n: int, forms: tuple[str, str, str]) -> str:
    n = abs(n)
    if n % 10 == 1 and n % 100 != 11:
        return forms[0]
    if 2 <= n % 10 <= 4 and not 12 <= n % 100 <= 14:
        return forms[1]
    return forms[2]


def _triad(n: int, female: bool) -> list[str]:
    out = [_HUNDREDS[n // 100]]
    t = n % 100
    if 10 <= t < 20:
        out.append(_TEENS[t - 10])
    else:
        out += [_TENS[t // 10], (_UNITS_F if female else _UNITS)[t % 10]]
    return [w for w in out if w]


def words(n: int) -> str:
    """Сумма прописью (целые рубли): 125000 → «сто двадцать пять тысяч»."""
    if n == 0:
        return "ноль"
    parts = []
    for i, forms, female in ((3, ("миллиард", "миллиарда", "миллиардов"), False), (2, ("миллион", "миллиона", "миллионов"), False),
                             (1, ("тысяча", "тысячи", "тысяч"), True), (0, None, False)):
        k = (n // 1000 ** i) % 1000
        if k:
            parts += _triad(k, female)
            if forms:
                parts.append(plural(k, forms))
    return " ".join(parts)


def rub_text(v) -> str:
    """«50 000 (пятьдесят тысяч) руб.»"""
    x = to_number(v)
    if x is None:
        return str(v or "")
    kop = int(round(x * 100)) % 100
    return f"{money(x)} ({words(int(x))}) руб." + (f" {kop:02d} коп." if kop else "")


# ------------------------------------------------------------------ госпошлина (ст. 333.19 НК РФ, ред. с 08.09.2024)
DUTY_NOTE = "Размеры по ст. 333.19 и 333.36 НК РФ в редакции, действующей с 8 сентября 2024 года. Перед подачей сверьте с действующей редакцией."
_BANDS = [(100_000, 4_000, 0.0, 0), (300_000, 4_000, 0.03, 100_000), (500_000, 10_000, 0.025, 300_000),
          (1_000_000, 15_000, 0.02, 500_000), (3_000_000, 25_000, 0.01, 1_000_000), (8_000_000, 45_000, 0.007, 3_000_000),
          (24_000_000, 80_000, 0.0035, 8_000_000), (50_000_000, 136_000, 0.003, 24_000_000),
          (100_000_000, 214_000, 0.002, 50_000_000), (float("inf"), 314_000, 0.0015, 100_000_000)]


def duty_property(amount: float) -> int:
    """Госпошлина по имущественному иску в суд общей юрисдикции (физическое лицо)."""
    for top, base, rate, over in _BANDS:
        if amount <= top:
            return int(round(min(base + rate * (amount - over), 900_000)))
    return 900_000


def duty(spec: dict | None, values: dict) -> dict | None:
    """Госпошлина по правилу из шаблона: {"kind": property|order|consumer|fixed|none, "amount": поле, "value": сумма}."""
    if not spec or not spec.get("kind"):
        return None
    kind = spec["kind"]
    amount = to_number(values.get(spec.get("amount", ""))) if spec.get("amount") else None
    note = spec.get("note", "")
    if kind == "none":
        return {"sum": 0, "text": note or "Госпошлина не уплачивается."}
    if kind == "fixed":
        v = int(spec.get("value") or 0)
        return {"sum": v, "text": f"{money(v)} ₽" + (f". {note}" if note else "")}
    if amount is None:
        return {"sum": None, "text": "Рассчитаем, когда укажете сумму требований." + (f" {note}" if note else "")}
    if kind == "property":
        v = duty_property(amount)
        return {"sum": v, "text": f"{money(v)} ₽ при цене иска {money(amount)} ₽" + (f". {note}" if note else "")}
    if kind == "order":
        v = int(round(duty_property(amount) / 2))
        return {"sum": v, "text": f"{money(v)} ₽ (половина пошлины по иску на {money(amount)} ₽)" + (f". {note}" if note else "")}
    if kind == "consumer":
        if amount <= 1_000_000:
            return {"sum": 0, "text": "Не платится: потребитель освобождён при цене иска до 1 000 000 ₽ (пп. 4 п. 2 и п. 3 ст. 333.36 НК РФ)."}
        v = duty_property(amount) - duty_property(1_000_000)
        return {"sum": v, "text": f"{money(v)} ₽: при цене иска свыше 1 000 000 ₽ платится разница с пошлиной от 1 000 000 ₽ (п. 3 ст. 333.36 НК РФ)."}
    return None


# ------------------------------------------------------------------ сроки
def _add(d: date, n: int, unit: str) -> date:
    if unit == "workdays":  # без учёта праздников: только выходные
        step = 1 if n >= 0 else -1
        left = abs(n)
        while left:
            d += timedelta(days=step)
            if d.weekday() < 5:
                left -= 1
        return d
    if unit in ("months", "years"):
        months = n * (12 if unit == "years" else 1)
        y, m = divmod(d.month - 1 + months, 12)
        y += d.year
        day = d.day
        while True:
            try:
                return date(y, m + 1, day)
            except ValueError:
                day -= 1
    return d + timedelta(days=n)


UNIT_WORDS = {"days": ("день", "дня", "дней"), "workdays": ("рабочий день", "рабочих дня", "рабочих дней"),
              "months": ("месяц", "месяца", "месяцев"), "years": ("год", "года", "лет")}


def deadlines(rules: list[dict] | None, values: dict, today: date | None = None) -> list[dict]:
    """Сроки из шаблона: {"label", "days"|"n", "unit", "from": поле с датой, "note"} → с датой, если поле заполнено."""
    out = []
    today = today or date.today()
    for r in rules or []:
        n = int(r.get("n", r.get("days", 0)) or 0)
        if r.get("n_field"):  # срок из ответа анкеты: «10 календарных дней» → 10
            m = re.match(r"\s*(\d+)", str(values.get(r["n_field"]) or ""))
            n = int(m.group(1)) if m else n
        unit = r.get("unit", "days")
        span = f"{abs(n)} {plural(abs(n), UNIT_WORDS.get(unit, UNIT_WORDS['days']))}" if n else ""
        if n < 0:  # срок «не позднее чем за N дней до» даты из анкеты
            span = "за " + span + " до"
        item = {"label": r.get("label", ""), "span": span, "note": r.get("note", ""), "date": None, "left": None}
        start = parse_date(values.get(r["from"])) if r.get("from") else None
        if start and n:
            end = _add(start, n, unit)
            item["date"] = end.strftime("%d.%m.%Y")
            item["left"] = (end - today).days
        out.append(item)
    return out


def court_hint(rule: dict | None, values: dict) -> str:
    """Подсудность по цене иска: {"amount": поле, "place": "..."} — мировой судья до 100 000 ₽ (ст. 23 ГПК РФ)."""
    if not rule:
        return ""
    place = rule.get("place", "")
    if rule.get("text"):
        return rule["text"]
    amount = to_number(values.get(rule.get("amount", ""))) if rule.get("amount") else None
    if amount is None:
        level = "до 100 000 ₽ — мировой судья, больше — районный (городской) суд"
    elif amount <= 100_000:
        level = f"мировой судья (цена иска {money(amount)} ₽, не больше 100 000 ₽)"
    else:
        level = f"районный (городской) суд (цена иска {money(amount)} ₽, больше 100 000 ₽)"
    return level[0].upper() + level[1:] + (f"; {place}" if place else "") + "."


def analysis(doc: dict, values: dict | None = None, today: date | None = None) -> dict:
    """Краткая аналитика по делу: шаги, документы, сроки с датами, куда подавать, госпошлина."""
    g = doc.get("guide") or {}
    values = values or {}
    return {"steps": g.get("steps", []), "collect": g.get("collect", []), "where": g.get("where", ""),
            "court": court_hint(g.get("court"), values), "duty": duty(g.get("duty"), values),
            "deadlines": deadlines(g.get("deadlines"), values, today), "tips": g.get("tips", [])}


# ------------------------------------------------------------------ подстановка
def person_ctx(p: dict | str | None) -> dict:
    if isinstance(p, str):
        p = {"name": p}
    p = p or {}
    fio = " ".join(str(p.get("name") or "").split())
    female = is_female(fio)
    reg = str(p.get("reg_address") or "").strip()
    ctx = {"fio": fio, "short": short(fio), "gen": decline(fio, "gen"), "dat": decline(fio, "dat"),
           "acc": decline(fio, "acc"), "ins": decline(fio, "ins"), "birth": fmt_date(p.get("birth_date", "")),
           "passport": str(p.get("passport") or "").strip(), "passport_issued": str(p.get("passport_issued") or "").strip(),
           "reg": reg, "live": reg, "phone": str(p.get("phone") or "").strip(), "email": str(p.get("email") or "").strip(),
           "a": "а" if female else "", "ii": "ая" if female else "ый", "on": "она" if female else "он",
           "ym": "ой" if female else "ым", "en": "на" if female else "ен", "yon": "ена" if female else "ён", "im": "ей" if female else "им", "ogo": "ой" if female else "ого",
           "omu": "ой" if female else "ому", "emu": "ей" if female else "ему", "iy": "ая" if female else "ий",
           "sya": "ась" if female else "ся", "ego": "ей" if female else "его", "role_gen": "", "role_ins": ""}
    for c in ("gen", "dat", "acc", "ins"):
        parts = fio.split()
        ctx["s" + c] = (decline(fio, c).split()[0] + " " + short(fio).split(" ", 1)[1]) if len(parts) >= 2 else ctx[c]
    ctx["contacts"] = ", ".join(x for x in [f"тел. {ctx['phone']}" if ctx["phone"] else "", ctx["email"]] if x)
    ctx["data"] = ", ".join(x for x in [fio, f"{ctx['birth']} г.р." if ctx["birth"] else "",
                                         f"зарегистрированн{'ая' if female else 'ый'} по адресу: {reg}" if reg else ""] if x)
    doc = ", ".join(x for x in [f"паспорт {ctx['passport']}" if ctx["passport"] else "", ctx["passport_issued"]] if x)
    ctx["doc"] = doc
    return ctx


def adv_ctx(profile: dict | None) -> dict:
    """{{adv.*}} шаблонов ЛИГА Практики: представитель. Для юриста с сайта — из его анкеты, иначе пусто."""
    profile = profile or {}
    name = str(profile.get("name") or "")
    pc = person_ctx(name) if name else {}
    lawyer = profile.get("status") != "advocate"
    reg = str(profile.get("reg_number") or "")
    adv = {"name": name, "short": short(name), "gen": pc.get("gen", ""), "dat": pc.get("dat", ""), "ins": pc.get("ins", ""),
           "sgen": pc.get("sgen", ""), "sdat": pc.get("sdat", ""), "reg_no": reg, "bar": str(profile.get("bar") or ""),
           "phone": str(profile.get("phone") or ""), "email": str(profile.get("email") or ""),
           "contacts": ", ".join(x for x in [f"тел. {profile['phone']}" if profile.get("phone") else "", profile.get("email", "")] if x)}
    if lawyer:
        adv.update(role="", role_gen="", role_dat="", sign_role="", title="представитель", auth="",
                   who=name)
    else:
        adv.update(role="адвокат ", role_gen="адвоката ", role_dat="адвокату ", sign_role="— адвокат ", title="адвокат", auth="",
                   who=", ".join(x for x in [f"адвокат {name}" if name else "адвокат",
                                             f"регистрационный № {reg}" if reg else ""] if x))
    return adv


def build_ctx(tpl: dict, values: dict, profile: dict | None = None, blank: bool = False) -> dict:
    ctx: dict = {"adv": adv_ctx(profile), "dov": {"": ""}, "dov?": False, "case": {"": ""}, "inv": {"": ""},
                 "today": long_date(date.today().isoformat())}
    for f in tpl.get("fields", []):
        k, typ = f["key"], f.get("type", "text")
        v = values.get(k)
        if v is None or v == "":
            v = f.get("default", "")
        if isinstance(v, str) and v.startswith("="):
            v = ""  # подстановки из карточки дела программы: на сайте карточки нет
        if v == "today":
            v = "" if blank else date.today().isoformat()
        if typ == "person":
            p = v if isinstance(v, dict) else ({"name": v} if v else {})
            ctx[k] = person_ctx(p) if p.get("name") else {"": ""}
            ctx[k + "?"] = bool(p.get("name"))
        elif typ == "date":
            ctx[k] = fmt_date(v) if v else ""
            ctx[k + ".long"] = long_date(v) if v else long_date("")
        elif typ == "money":
            x = to_number(v)
            ctx[k] = money(x) if x is not None else ""
            ctx[k + ".text"] = rub_text(v) if x is not None else ""
        elif typ == "check":
            ctx[k] = "да" if v in (True, "1", 1, "да", "on") else ""
        elif typ == "textarea":
            ctx[k] = "\n".join(x.strip() for x in str(v or "").split("\n") if x.strip())
        elif typ in ("fee", "persons", "questions", "expertise", "evidence_pick"):
            ctx[k] = str(v) if isinstance(v, str) else ""
        else:
            ctx[k] = " ".join(str(v or "").split())
    cl = ctx.get("client")
    ctx["client_part"] = f" в интересах {cl.get('sgen', '')}" if isinstance(cl, dict) and ctx.get("client?") else ""
    return ctx


_GRAMMAR = {"ego", "sya", "a", "ii", "iy", "on", "ym", "im", "ogo", "omu", "emu", "en", "yon"}
_PH = re.compile(r"\{\{\s*([\w.?]+)(\|?)\s*\}\}")


def _get(ctx: dict, key: str):
    if key in ctx and not isinstance(ctx[key], dict):
        return ctx[key]
    if "." in key:
        a, b = key.split(".", 1)
        if isinstance(ctx.get(a), dict):
            return ctx[a].get(b, "")
    v = ctx.get(key, "")
    return v.get("fio", "") if isinstance(v, dict) else v


def _filled(ctx: dict, key: str) -> bool:
    if key + "?" in ctx:
        return bool(ctx[key + "?"])
    v = _get(ctx, key)
    return bool(v) and v != BLANK


def render(tpl: dict, values: dict | None = None, profile: dict | None = None, blank: bool = False) -> str:
    """Текст документа в разметке шаблона. Незаполненные места — линии ____________.
    blank — бланк для скачивания: дата не подставляется."""
    ctx = build_ctx(tpl, values or {}, profile, blank)
    out: list[str] = []
    for line in tpl.get("body", []):
        m = re.match(r"^([?!])([\w.]+) (.*)$", line)
        if m:
            if (m.group(1) == "?") != _filled(ctx, m.group(2)):
                continue
            line = m.group(3)
        only = _PH.fullmatch(line.strip())
        if only and "\n" in str(_get(ctx, only.group(1)) or ""):
            out.extend(str(_get(ctx, only.group(1))).split("\n"))
            continue
        lead = re.match(r"^(- |> |# |## )", line)
        if lead and _PH.fullmatch(line[len(lead.group(1)):].strip()):  # «- {{attach}}» — каждая строка отдельным абзацем
            v = str(_get(ctx, _PH.fullmatch(line[len(lead.group(1)):].strip()).group(1)) or "")
            if "\n" in v:
                out.extend(lead.group(1) + x for x in v.split("\n"))
                continue

        def sub(mm):
            if mm.group(1).rsplit(".", 1)[-1] in _GRAMMAR:
                return str(_get(ctx, mm.group(1)) or "")
            v = _get(ctx, mm.group(1))
            v = "" if v is None else str(v)
            return v.replace("\n", "; ") if v else ("" if mm.group(2) else BLANK)
        if line.startswith("+ ") and out:  # «+ …» — продолжение предыдущего абзаца (необязательная часть фразы)
            out[-1] = out[-1].rstrip() + " " + _PH.sub(sub, line[2:])
            continue
        out.append(_PH.sub(sub, line))
    text = re.sub(r"[ \t]+([,.;:])", r"\1", "\n".join(out))
    text = re.sub(r"(?<=\S) {2,}(?=\S)", " ", text)
    text = re.sub(r"(?<!\.)\.\.(?!\.)", ".", text)
    return re.sub(r"\n{3,}", "\n\n", text).strip() + "\n"


def missing(tpl: dict, values: dict) -> dict:
    """Обязательные поля анкеты без ответа: {ключ: текст ошибки}."""
    out = {}
    for f in tpl.get("fields", []):
        if not f.get("required"):
            continue
        v = values.get(f["key"])
        if f.get("type") == "person":
            ok = isinstance(v, dict) and str(v.get("name") or "").strip()
        else:
            ok = str(v or "").strip()
        if not ok:
            out[f["key"]] = "Заполните это поле."
    return out


def clean_values(tpl: dict, raw: dict) -> dict:
    """Оставляет только поля шаблона и ограничивает длину: в базу не попадает лишнее."""
    out = {}
    raw = raw if isinstance(raw, dict) else {}
    for f in tpl.get("fields", []):
        k, typ = f["key"], f.get("type", "text")
        v = raw.get(k)
        if v is None:
            continue
        if typ == "person":
            if isinstance(v, dict):
                out[k] = {s: str(v.get(s) or "")[:300].strip() for s in
                          ("name", "reg_address", "phone", "email", "passport", "passport_issued", "birth_date") if v.get(s)}
            elif isinstance(v, str):
                out[k] = {"name": v[:200].strip()}
        elif typ == "check":
            out[k] = bool(v) and v not in ("0", "false")
        elif typ == "select":
            opts = f.get("options") or []
            if str(v) in opts:
                out[k] = str(v)
        else:
            out[k] = str(v)[:4000 if typ == "textarea" else 400]
    return out


# ------------------------------------------------------------------ вывод: раскладка абзацев
_ASK = re.compile(r"^(прошу|просим|требую|требуем|предлагаю|предлагаем)( суд| вас)?\s*:?$", re.I)


def layout(lines: list[str]) -> list[tuple[str, str, bool]]:
    """Абзацы документа: (вид, текст, отступ сверху). Пустые строки не становятся пустыми абзацами:
    между блоками (шапка, заголовок, текст, подпись) — интервал сверху, между абзацами текста — ничего,
    их разделяет красная строка. Отдельная строка «прошу:» присоединяется к предыдущему абзацу."""
    out: list[list] = []
    gap = False
    for raw in lines:
        line = raw.rstrip()
        if not line.strip():
            gap = bool(out)
            continue
        if line.startswith("# "):
            kind, line = "title", line[2:].strip()
        elif line.startswith("## "):
            kind, line = "sub", line[3:].strip()
        elif line.startswith("> "):
            kind, line = "right", line[2:].strip()
        elif line.startswith("<>"):
            kind, line = "lr", line[2:]
        elif line.startswith("- "):
            kind, line = "item", line[2:]
        elif line.startswith("____"):
            kind = "line"
        else:
            kind = "body"
        prev = out[-1] if out else None
        if kind == "body" and _ASK.match(line.strip()) and prev and prev[0] == "body" and not re.search(r"[.!?;:]$", prev[1]):
            prev[1] = prev[1] + " " + line.strip()
            gap = False
            continue
        text_flow = kind in ("body", "item") and prev and prev[0] in ("body", "item")
        out.append([kind, line, gap and not text_flow])
        gap = False
    return [tuple(x) for x in out]


# ------------------------------------------------------------------ вывод: HTML для предпросмотра
def to_html(text: str, cut: int | None = None) -> tuple[str, int]:
    """Текст документа в HTML для предпросмотра. cut — сколько абзацев показать (остальное скрыто до оплаты).
    Возвращает (html, сколько абзацев скрыто)."""
    lines = text.replace("\r", "").split("\n")
    shown = lines if cut is None else lines[:cut]
    cls = {"title": "d-c", "sub": "d-c", "right": "d-r", "item": "d-j", "line": "d-n", "body": "d-j"}
    out = []
    e = html.escape
    for kind, line, gap in layout(shown):
        g = " d-gap" if gap else ""
        if kind == "lr":
            left, _, right = line.partition("|")
            out.append(f'<p class="d-lr{g}"><span>{e(left.strip())}</span><span>{e(right.strip())}</span></p>')
        elif kind == "title":
            out.append(f'<p class="d-c{g}"><b>{e(line)}</b></p>')
        else:
            out.append(f'<p class="{cls[kind]}{g}">{e(line)}</p>')
    hidden = len([x for x in lines[len(shown):] if x.strip()])
    return "".join(out), hidden


# ------------------------------------------------------------------ вывод: Word (.docx) без python-docx
def _esc(s: str) -> str:
    return html.escape(s, quote=False)


def _run(text: str, bold: bool = False) -> str:
    parts = text.split("\t")
    inner = "<w:tab/>".join(f'<w:t xml:space="preserve">{_esc(p)}</w:t>' for p in parts)
    return f'<w:r>{"<w:rPr><w:b/></w:rPr>" if bold else ""}{inner}</w:r>'


def _para(text: str, jc: str = "", indent: bool = False, bold: bool = False, tab: bool = False, gap: bool = False) -> str:
    ppr = '<w:spacing w:before="240"/>' if gap else ""
    if tab:
        ppr += '<w:tabs><w:tab w:val="right" w:pos="9355"/></w:tabs>'
    if indent:
        ppr += '<w:ind w:firstLine="709"/>'
    if jc:
        ppr += f'<w:jc w:val="{jc}"/>'
    return f'<w:p>{"<w:pPr>" + ppr + "</w:pPr>" if ppr else ""}{_run(text, bold) if text else ""}</w:p>'


_CT = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
       '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
       '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
       '<Default Extension="xml" ContentType="application/xml"/>'
       '<Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>'
       '<Override PartName="/word/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.styles+xml"/>'
       '<Override PartName="/docProps/core.xml" ContentType="application/vnd.openxmlformats-package.core-properties+xml"/>'
       '</Types>')
_RELS = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
         '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
         '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/>'
         '<Relationship Id="rId2" Type="http://schemas.openxmlformats.org/package/2006/relationships/metadata/core-properties" Target="docProps/core.xml"/>'
         '</Relationships>')
_DOC_RELS = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
             '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
             '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles" Target="styles.xml"/>'
             '</Relationships>')
_STYLES = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
           '<w:styles xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
           '<w:docDefaults><w:rPrDefault><w:rPr><w:rFonts w:ascii="Times New Roman" w:hAnsi="Times New Roman" w:cs="Times New Roman" w:eastAsia="Times New Roman"/>'
           '<w:sz w:val="28"/><w:szCs w:val="28"/><w:lang w:val="ru-RU"/></w:rPr></w:rPrDefault>'
           '<w:pPrDefault><w:pPr><w:spacing w:after="0" w:line="240" w:lineRule="auto"/></w:pPr></w:pPrDefault></w:docDefaults>'
           '<w:style w:type="paragraph" w:default="1" w:styleId="Normal"><w:name w:val="Normal"/></w:style>'
           '</w:styles>')


def build_docx(text: str, title: str = "Документ") -> bytes:
    """Word-файл: A4, поля 3/1,5/2/2 см, Times New Roman 14, одинарный интервал — как в программе."""
    body = []
    for kind, line, gap in layout(text.replace("\r", "").split("\n")):
        if kind == "title":
            body.append(_para(line, "center", bold=True, gap=gap))
        elif kind == "sub":
            body.append(_para(line, "center", gap=gap))
        elif kind == "right":
            body.append(_para(line, "right", gap=gap))
        elif kind == "lr":
            left, _, right = line.partition("|")
            body.append(_para(left.strip() + "\t" + right.strip(), tab=True, gap=gap))
        elif kind == "item":
            body.append(_para(line, "both", indent=True, gap=gap))
        elif kind == "line":
            body.append(_para(line, gap=gap))
        else:
            body.append(_para(line, "both", indent=True, gap=gap))
    doc = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
           '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main" '
           'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"><w:body>'
           + "".join(body) +
           '<w:sectPr><w:pgSz w:w="11906" w:h="16838"/>'
           '<w:pgMar w:top="1134" w:right="851" w:bottom="1134" w:left="1701" w:header="709" w:footer="709" w:gutter="0"/>'
           '</w:sectPr></w:body></w:document>')
    core = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<cp:coreProperties xmlns:cp="http://schemas.openxmlformats.org/package/2006/metadata/core-properties" '
            'xmlns:dc="http://purl.org/dc/elements/1.1/" xmlns:dcterms="http://purl.org/dc/terms/" '
            'xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance">'
            f'<dc:title>{_esc(title)}</dc:title><dc:creator>Лига-Документы</dc:creator></cp:coreProperties>')
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml", _CT)
        z.writestr("_rels/.rels", _RELS)
        z.writestr("word/_rels/document.xml.rels", _DOC_RELS)
        z.writestr("word/document.xml", doc)
        z.writestr("word/styles.xml", _STYLES)
        z.writestr("docProps/core.xml", core)
    return buf.getvalue()



# ------------------------------------------------------------------ вывод: PDF
_FONT_DIR = __import__("pathlib").Path(__file__).parent / "content" / "fonts"
_pdf_ready = False


def _pdf_fonts():
    """Шрифт с кириллицей (PT Astra Serif, лицензия в content/fonts) регистрируется один раз."""
    global _pdf_ready
    if _pdf_ready:
        return
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.ttfonts import TTFont
    pdfmetrics.registerFont(TTFont("Doc", str(_FONT_DIR / "PTAstraSerif-Regular.ttf")))
    pdfmetrics.registerFont(TTFont("Doc-Bold", str(_FONT_DIR / "PTAstraSerif-Bold.ttf")))
    pdfmetrics.registerFontFamily("Doc", normal="Doc", bold="Doc-Bold", italic="Doc", boldItalic="Doc-Bold")
    _pdf_ready = True


def build_pdf(text: str, title: str = "Документ") -> bytes:
    """PDF с тем же текстом и полями, что у Word: A4, поля 3/1,5/2/2 см, шрифт 14 пт. Нужен reportlab."""
    from reportlab.lib.enums import TA_CENTER, TA_JUSTIFY, TA_LEFT, TA_RIGHT
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.lib.units import cm
    from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle
    _pdf_fonts()

    def style(name, align, first=0.0, bold=False):
        return ParagraphStyle(name, fontName="Doc-Bold" if bold else "Doc", fontSize=14, leading=17, alignment=align, firstLineIndent=first, splitLongWords=True)
    st = {"title": style("t", TA_CENTER, bold=True), "sub": style("s", TA_CENTER), "right": style("r", TA_RIGHT), "line": style("l", TA_LEFT),
          "body": style("b", TA_JUSTIFY, 1.25 * cm), "lr": style("lr", TA_LEFT), "lr2": style("lr2", TA_RIGHT)}
    esc = lambda v: html.escape(v, quote=False)  # noqa: E731
    flow = []
    width = A4[0] - 4.5 * cm
    for kind, line, gap in layout(text.replace("\r", "").split("\n")):
        if gap:
            flow.append(Spacer(1, 12))
        if kind == "lr":
            left, _, right = line.partition("|")
            t = Table([[Paragraph(esc(left.strip()), st["lr"]), Paragraph(esc(right.strip()), st["lr2"])]], colWidths=[width * 0.6, width * 0.4])
            t.setStyle(TableStyle([("LEFTPADDING", (0, 0), (-1, -1), 0), ("RIGHTPADDING", (0, 0), (-1, -1), 0), ("TOPPADDING", (0, 0), (-1, -1), 0), ("BOTTOMPADDING", (0, 0), (-1, -1), 0)]))
            flow.append(t)
        else:
            key = "body" if kind == "item" else kind
            flow.append(Paragraph(esc(line), st[key]))
    buf = io.BytesIO()
    SimpleDocTemplate(buf, pagesize=A4, leftMargin=3 * cm, rightMargin=1.5 * cm, topMargin=2 * cm, bottomMargin=2 * cm,
                      title=title, author="Лига-Документы").build(flow or [Paragraph(" ", st["body"])])
    return buf.getvalue()

# ------------------------------------------------------------------ поиск по ситуации
_STOP = set("и в во на не с со к ко по за из от до для без при про над под что как или а но у о об это мне меня мой моя мои "
            "мне нам нас я он она они его ее её их же ли бы то так уже ещё еще был была было были есть нет да ну "
            "хочу нужно надо можно как-то какой какая какие который которая".split())
_ENDINGS = sorted("иями ями ами иях ях ах ией ией ием ием ыми ими его ого ему ому ее ие ые ое ая яя ую юю ий ый ой ей ем ом "
                  "ов ев ам ям ия ья ье ью ой ть ти ет ит ут ют ат ят ешь ишь ем им ла ло ли л ы и а я о е у ю ь".split(),
                  key=len, reverse=True)


def stem(w: str) -> str:
    w = w.lower().replace("ё", "е")
    for e in _ENDINGS:
        if w.endswith(e) and len(w) - len(e) >= 3:
            return w[: -len(e)]
    return w


def tokens(text: str) -> list[str]:
    ws = re.findall(r"[a-zа-яё0-9]+", str(text or "").lower().replace("ё", "е"))
    return [stem(w) for w in ws if w not in _STOP and (len(w) > 2 or w.isdigit())]


# Разговорные слова → слова из названий документов. Расширяется в админке синонимами документа.
SYNONYMS = [
    ("долг занял одолжил должен заем займ займа взаймы расписк вернуть деньги не отдает не отдают", "долг займ расписка"),
    ("муж жена развод развестись расторгнуть брак супруг", "расторжение брака"),
    ("алимент содержание ребенка отец не платит", "алименты"),
    ("магазин товар брак сломался вернуть деньги покупка", "потребитель товар претензия продавцу"),
    ("зарплата не платят задержка зарплаты работодатель уволили", "работодатель заработная плата"),
    ("пристав фссп арест счета списали", "судебный пристав исполнительное производство"),
    ("штраф гибдд гаи камера постановление", "постановление административное правонарушение"),
    ("дтп авария страховая осаго каско", "ОСАГО ДТП ущерб"),
    ("залили затопили протечка залив", "залив ущерб"),
    ("управляющая компания ук жкх коммуналка квартплата", "управляющая компания"),
    ("коллектор звонят угрожают мфо микрозайм", "коллектор взаимодействие"),
    ("мошенник обманули украли кража", "заявление о преступлении мошенничество"),
    ("застройщик дольщик новостройка ддy ддy долевое", "застройщик"),
    ("квартира аренда снимал съемщик хозяин депозит залог", "наём квартиры залог"),
    ("машина автомобиль авто продать купить", "автомобиль"),
    ("суд решение обжаловать апелляция не согласен", "апелляционная жалоба"),
    ("судебный приказ отменить приказ пришел приказ", "возражения судебный приказ"),
    ("доверить представлять интересы доверенность", "доверенность"),
    ("прокурор прокуратура нарушают права бездействие", "прокуратура жалоба"),
    ("авиакомпания рейс задержали багаж самолет", "авиаперевозчик"),
    ("тур путевка турфирма туроператор отпуск", "туроператор"),
    ("страховка навязали кредит банк отказаться", "отказ от страховки"),
    ("врач больница поликлиника лечение", "медицинская организация"),
    ("уволиться увольнение уйти с работы", "увольнение"),
]
_SYN = [(set(tokens(a)), tokens(b)) for a, b in SYNONYMS]


def expand(query_tokens: list[str]) -> list[str]:
    out = list(query_tokens)
    qs = set(query_tokens)
    for trig, add in _SYN:
        if any(any(q.startswith(t) or t.startswith(q) for t in trig) for q in qs if len(q) >= 3):
            out += [a for a in add if a not in out]
    return out


def _match(q: str, words_: set[str]) -> bool:
    if q in words_:
        return True
    if len(q) < 4:
        return False
    return any(w.startswith(q) or (len(w) >= 4 and q.startswith(w)) for w in words_)


def score(query: str, doc: dict) -> float:
    """Насколько документ подходит к описанию ситуации: совпадения в названии весят больше, чем в описании."""
    q = tokens(query)
    if not q:
        return 0.0
    own = set(q)
    qx = expand(q)
    title = set(tokens(doc.get("title", "")))
    syn = set(tokens(doc.get("synonyms", "")))
    body = set(tokens(" ".join([doc.get("summary", ""), doc.get("category", ""), doc.get("when_text", "")])))
    s = 0.0
    for t in qx:
        w = 1.0 if t in own else 0.6
        if _match(t, title):
            s += 3 * w
        elif _match(t, syn):
            s += 2 * w
        elif _match(t, body):
            s += 1 * w
    return s


def search(query: str, docs: list[dict], limit: int = 30) -> list[dict]:
    ranked = [(score(query, d), i, d) for i, d in enumerate(docs)]
    ranked = [x for x in ranked if x[0] >= 2]
    ranked.sort(key=lambda x: (-x[0], x[1]))
    return [d for _, _, d in ranked[:limit]]


# ------------------------------------------------------------------ адреса страниц
_TR = dict(zip("абвгдеёжзийклмнопрстуфхцчшщъыьэюя",
               ["a", "b", "v", "g", "d", "e", "e", "zh", "z", "i", "y", "k", "l", "m", "n", "o", "p", "r", "s", "t", "u", "f",
                "kh", "ts", "ch", "sh", "shch", "", "y", "", "e", "yu", "ya"]))


def slugify(title: str, limit: int = 70) -> str:
    s = "".join(_TR.get(c, c) for c in title.lower())
    s = re.sub(r"[^a-z0-9]+", "-", s).strip("-")
    if len(s) > limit:
        s = s[:limit].rsplit("-", 1)[0]
        while "-" in s and s.rsplit("-", 1)[1] in _SLUG_TAIL:  # «…-alimentov-na» → «…-alimentov»
            s = s.rsplit("-", 1)[0]
    return s or "dokument"


_SLUG_TAIL = {"o", "ob", "na", "za", "po", "v", "vo", "s", "so", "k", "i", "ili", "ot", "do", "dlya", "pri", "iz", "u"}
