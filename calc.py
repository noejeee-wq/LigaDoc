"""Бесплатные калькуляторы: госпошлина, неустойка, проценты по ст. 395 ГК РФ.

Считает сервер, чтобы цифры совпадали с теми, что попадают в документы (docgen.duty_property).
Ключевая ставка берётся из content/key_rate.json: после каждого заседания Банка России в файл добавляется строка с датой вступления в силу."""
from __future__ import annotations

import json
from datetime import date, timedelta
from pathlib import Path

from aiohttp import web

import docgen
from auth import ApiError, body, client_ip, limit

routes = web.RouteTableDef()
RATES_FILE = Path(__file__).parent / "content" / "key_rate.json"
MAX_RUB = 10_000_000_000
MAX_PAYMENTS = 20


def load_rates() -> tuple[list[tuple[date, float]], str]:
    raw = json.loads(RATES_FILE.read_text(encoding="utf-8"))
    return [(date.fromisoformat(d), float(r)) for d, r in raw["rates"]], raw.get("checked", "")


def rate_on(day: date, rates: list[tuple[date, float]]) -> float:
    cur = rates[0][1]
    for start, r in rates:
        if start <= day:
            cur = r
        else:
            break
    return cur


def _num(v, name: str, low: float = 0.0, high: float = MAX_RUB) -> float:
    n = docgen.to_number(v)
    if n is None or n < low or n > high:
        raise ApiError(f"Проверьте поле «{name}».", 400)
    return n


def _day(v, name: str) -> date:
    d = docgen.parse_date(v)
    if not d or d.year < 2000 or d.year > 2100:
        raise ApiError(f"Укажите дату в поле «{name}».", 400)
    return d


def _r2(x: float) -> float:
    return round(x + 1e-9, 2)


# ------------------------------------------------------------------ госпошлина
DUTY_KINDS = {
    "property": "Имущественный иск (долг, возмещение ущерба, взыскание)",
    "order": "Заявление о судебном приказе",
    "consumer": "Иск потребителя (защита прав потребителей)",
    "nonproperty": "Неимущественное требование (например, признание права)",
    "divorce": "Расторжение брака",
}


def duty(kind: str, amount: float | None) -> dict:
    """Госпошлина в суд общей юрисдикции для физического лица (глава 25.3 НК РФ в редакции с 2025 года)."""
    if kind not in DUTY_KINDS:
        raise ApiError("Выберите вид требования.", 400)
    if kind == "nonproperty":
        return {"sum": 3000, "note": "3 000 ₽ за неимущественное требование (пп. 3 п. 1 ст. 333.19 НК РФ)."}
    if kind == "divorce":
        return {"sum": 5000, "note": "5 000 ₽ за расторжение брака (пп. 5 п. 1 ст. 333.19 НК РФ)."}
    if amount is None or amount <= 0:
        raise ApiError("Укажите цену иска.", 400)
    if kind == "property":
        v = docgen.duty_property(amount)
        return {"sum": v, "note": f"Пошлина по шкале п. 1 ст. 333.19 НК РФ при цене иска {docgen.money(amount)} ₽."}
    if kind == "order":
        v = int(round(docgen.duty_property(amount) / 2))
        return {"sum": v, "note": "Половина пошлины по иску на ту же сумму (п. 3 ст. 333.19 НК РФ)."}
    if amount <= 1_000_000:
        return {"sum": 0, "note": "Потребитель освобождён от пошлины при цене иска до 1 000 000 ₽ (пп. 4 п. 2 ст. 333.36 НК РФ)."}
    v = docgen.duty_property(amount) - docgen.duty_property(1_000_000)
    return {"sum": v, "note": "При цене иска свыше 1 000 000 ₽ платится разница с пошлиной от 1 000 000 ₽ (п. 3 ст. 333.36 НК РФ)."}


# ------------------------------------------------------------------ неустойка
PENALTY_MODES = {
    "contract": "По договору: процент за каждый день",
    "consumer": "Товар или услуга: 0,5% в день (ст. 23 и 28 Закона о защите прав потребителей)",
}


def penalty(mode: str, amount: float, start: date, end: date, rate: float | None, cap_percent: float | None) -> dict:
    if mode not in PENALTY_MODES:
        raise ApiError("Выберите основание неустойки.", 400)
    if end < start:
        raise ApiError("Дата окончания раньше даты начала.", 400)
    days = (end - start).days + 1
    if mode == "consumer":
        rate, cap = 0.5, 100.0
    else:
        if rate is None or not 0 < rate <= 100:
            raise ApiError("Укажите процент в день от 0 до 100.", 400)
        cap = cap_percent if cap_percent and cap_percent > 0 else None
    raw = _r2(amount * rate / 100 * days)
    limit_sum = _r2(amount * cap / 100) if cap else None
    total = min(raw, limit_sum) if limit_sum is not None else raw
    notes = []
    if mode == "consumer":
        notes.append("По закону неустойка за нарушение срока не может превышать цену товара или услуги.")
    if limit_sum is not None and raw > limit_sum:
        notes.append("Расчёт упёрся в предел, поэтому взята предельная сумма.")
    notes.append("Суд вправе уменьшить явно несоразмерную неустойку (ст. 333 ГК РФ), если должник об этом заявит.")
    return {"days": days, "rate": rate, "raw": raw, "limit": limit_sum, "sum": total, "notes": notes}


# ------------------------------------------------------------------ проценты по ст. 395 ГК РФ
def interest(amount: float, start: date, end: date, payments: list[tuple[date, float]]) -> dict:
    """Проценты за пользование чужими деньгами по ключевой ставке на каждый день. Оба конца периода входят в расчёт.
    Частичные оплаты уменьшают долг со дня после оплаты. Период делится на участки: меняется ставка, долг или год (365/366 дней)."""
    if end < start:
        raise ApiError("Дата окончания раньше даты начала.", 400)
    if (end - start).days > 366 * 15:
        raise ApiError("Период длиннее 15 лет: разделите расчёт.", 400)
    rates, checked = load_rates()
    cut = {s for s, _ in rates if start < s <= end}
    paid = sorted(p for p in payments if start <= p[0] <= end)
    cut |= {d + timedelta(days=1) for d, _ in paid if d + timedelta(days=1) <= end}
    cut |= {date(y, 1, 1) for y in range(start.year + 1, end.year + 1)}
    edges = [start] + sorted(c for c in cut if start < c <= end)
    rows, total, debt, k = [], 0.0, amount, 0
    for i, a in enumerate(edges):
        b = (edges[i + 1] - timedelta(days=1)) if i + 1 < len(edges) else end
        while k < len(paid) and paid[k][0] < a:
            debt -= paid[k][1]
            k += 1
        if debt <= 0:
            break
        days = (b - a).days + 1
        year_days = 366 if (a.year % 4 == 0 and (a.year % 100 != 0 or a.year % 400 == 0)) else 365
        r = rate_on(a, rates)
        part = debt * r / 100 / year_days * days
        total += part
        rows.append({"from": a.isoformat(), "to": b.isoformat(), "debt": _r2(debt), "rate": r, "days": days, "year_days": year_days, "sum": _r2(part)})
    last = rates[-1][0]
    notes = [f"Ставки взяты из таблицы ключевой ставки Банка России, проверена {checked[8:10]}.{checked[5:7]}.{checked[:4]}." if checked else ""]
    if end > date.today() and end > last:
        notes.append(f"На даты после {last.strftime('%d.%m.%Y')} применяется последняя известная ставка.")
    notes.append("С 1 апреля по 1 октября 2022 года действовал мораторий для отдельных должников (постановление № 497): если он касается вашего случая, этот период не считается.")
    return {"sum": _r2(total), "days": (end - start).days + 1, "rows": rows, "notes": [n for n in notes if n]}


# ------------------------------------------------------------------ API
@routes.post("/api/calc/{kind}")
async def calc_api(request):
    limit("calc:" + client_ip(request), 120, 600)
    kind = request.match_info["kind"]
    data = await body(request)
    if kind == "duty":
        k = str(data.get("kind") or "")
        amount = _num(data.get("amount"), "Цена иска", 0.01) if k in ("property", "order", "consumer") else None
        return web.json_response(duty(k, amount))
    if kind == "penalty":
        amount = _num(data.get("amount"), "Сумма", 0.01)
        rate = docgen.to_number(data.get("rate"))
        cap = docgen.to_number(data.get("cap"))
        return web.json_response(penalty(str(data.get("mode") or ""), amount, _day(data.get("from"), "Начало просрочки"),
                                         _day(data.get("to"), "Окончание просрочки"), rate, cap))
    if kind == "interest":
        amount = _num(data.get("amount"), "Сумма долга", 0.01)
        pays = []
        for p in (data.get("payments") or [])[:MAX_PAYMENTS]:
            if not isinstance(p, dict) or not (p.get("date") or p.get("sum")):
                continue
            pays.append((_day(p.get("date"), "Дата оплаты"), _num(p.get("sum"), "Сумма оплаты", 0.01)))
        return web.json_response(interest(amount, _day(data.get("from"), "Начало просрочки"), _day(data.get("to"), "Окончание просрочки"), pays))
    raise ApiError("Такого калькулятора нет.", 404)
