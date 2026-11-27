"""Оплата через интернет-эквайринг Т-Банка (бывший Тинькофф), API v2.

Включается настройками:
  BILLING_PROVIDER=tbank
  TBANK_TERMINAL_KEY=…        ключ терминала из личного кабинета эквайринга (у тестового терминала в конце DEMO)
  TBANK_PASSWORD=…            пароль терминала, на сервере, никому не передаётся
  TBANK_RECEIPTS=1            передавать чек 54-ФЗ через онлайн-кассу Т-Банка (или RECEIPTS_EXTERNAL=1, если своя касса)
  TBANK_TAXATION=usn_income   система налогообложения для чека: osn, usn_income, usn_income_outcome, esn, patent
  TBANK_VAT=none              НДС в чеке: none, vat0, vat5, vat7, vat10, vat20, vat22
  TBANK_API_URL=https://securepay.tinkoff.ru/v2   адрес API (менять не нужно)

Путь платежа тот же, что у ЮKassa: Init → страница оплаты банка → уведомление на /api/v1/billing/tbank →
сайт проверяет подпись уведомления и всё равно перепроверяет платёж запросом GetState → заказ применяется.
В личном кабинете Т-Банка адрес уведомлений указывать не обязательно: сайт передаёт его в каждом платеже.
"""
from __future__ import annotations

import hashlib
import hmac
import logging
import os

import aiohttp

log = logging.getLogger("liga.tbank")

# Статусы Т-Банка → статусы, которые понимает остальная часть сайта (как у ЮKassa)
PAID = {"CONFIRMED"}
REFUNDED = {"REFUNDED", "PARTIAL_REFUNDED", "REVERSED", "PARTIAL_REVERSED"}
CANCELED = {"CANCELED", "REJECTED", "DEADLINE_EXPIRED", "AUTH_FAIL"}
TAXATIONS = {"osn", "usn_income", "usn_income_outcome", "esn", "patent"}
VATS = {"none", "vat0", "vat5", "vat7", "vat10", "vat20", "vat22"}


def setting(name: str, default: str = "") -> str:
    return os.getenv(name, default).strip()


def terminal_key() -> str:
    return setting("TBANK_TERMINAL_KEY")


def password() -> str:
    return setting("TBANK_PASSWORD")


def api_url() -> str:
    return setting("TBANK_API_URL", "https://securepay.tinkoff.ru/v2").rstrip("/")


def receipts() -> bool:
    return setting("TBANK_RECEIPTS", "0") == "1"


def problems() -> list[str]:
    """Чего не хватает для боевого запуска с Т-Банком (для preflight)."""
    out = []
    if not (terminal_key() and password()):
        out.append("Для оплаты через Т-Банк нужны TBANK_TERMINAL_KEY и TBANK_PASSWORD.")
    if terminal_key().upper().endswith("DEMO"):
        out.append("TBANK_TERMINAL_KEY — тестовый терминал (DEMO): в production нужен боевой.")
    if not (receipts() or setting("RECEIPTS_EXTERNAL", "0") == "1"):
        out.append("Для продаж нужны чеки 54-ФЗ: TBANK_RECEIPTS=1 или, если чеки выбивает своя касса, RECEIPTS_EXTERNAL=1.")
    if setting("TBANK_TAXATION", "usn_income") not in TAXATIONS:
        out.append("TBANK_TAXATION: одно из " + ", ".join(sorted(TAXATIONS)) + ".")
    if setting("TBANK_VAT", "none") not in VATS:
        out.append("TBANK_VAT: одно из " + ", ".join(sorted(VATS)) + ".")
    return out


def _value(v) -> str:
    if isinstance(v, bool):
        return "true" if v else "false"
    return str(v)


def token(params: dict, secret: str | None = None) -> str:
    """Подпись запроса и уведомления: значения полей верхнего уровня (без вложенных объектов и самого Token)
    вместе с Password, отсортированные по имени поля, склеиваются и хешируются SHA-256."""
    pairs = {k: v for k, v in params.items() if k != "Token" and not isinstance(v, (dict, list)) and v is not None}
    pairs["Password"] = password() if secret is None else secret
    return hashlib.sha256("".join(_value(pairs[k]) for k in sorted(pairs)).encode("utf-8")).hexdigest()


def verify(notification: dict) -> bool:
    """Уведомление от Т-Банка подлинное: наш терминал и верная подпись."""
    got = notification.get("Token")
    if not isinstance(got, str) or not password():
        return False
    if str(notification.get("TerminalKey", "")) != terminal_key():
        return False
    return hmac.compare_digest(got.lower(), token(notification))


def kopecks(rub: int | float) -> int:
    return int(round(float(rub) * 100))


class TBank:
    """Касса для billing.provider(): тот же интерфейс, что у YooKassa и учебной кассы."""
    name = "tbank"

    def __init__(self, site_url: str, error_cls):
        self.site_url = site_url.rstrip("/")
        self.Error = error_cls

    async def _call(self, method: str, payload: dict) -> dict:
        if not (terminal_key() and password()):
            raise self.Error("Оплата не настроена: нет TBANK_TERMINAL_KEY и TBANK_PASSWORD.", 503)
        payload = {"TerminalKey": terminal_key(), **payload}
        payload["Token"] = token(payload)
        try:
            async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=20)) as s:
                async with s.post(f"{api_url()}/{method}", json=payload) as r:
                    data = await r.json(content_type=None)
        except (aiohttp.ClientError, TimeoutError, ValueError) as e:
            log.warning("Т-Банк %s: нет ответа (%s)", method, e)
            raise self.Error("Банк не ответил. Попробуйте ещё раз через минуту.", 502) from e
        if not isinstance(data, dict) or not data.get("Success") or str(data.get("ErrorCode", "0")) != "0":
            log.warning("Т-Банк %s: %s", method, {k: data.get(k) for k in ("ErrorCode", "Message", "Details")} if isinstance(data, dict) else data)
            raise self.Error("Банк не принял запрос. Попробуйте ещё раз через минуту.", 502)
        return data

    async def create(self, order: dict, email: str, return_url: str) -> tuple[str, str]:
        if len(order["id"]) > 36:
            raise self.Error("Номер заказа длиннее 36 знаков: Т-Банк такой не примет.", 500)
        amount = kopecks(order["amount"])
        payload = {
            "Amount": amount,
            "OrderId": order["id"],
            "Description": (order.get("description") or f"Заказ {order['id'][:8]}")[:140],
            "SuccessURL": return_url,
            "FailURL": return_url,
            "NotificationURL": f"{self.site_url}/api/v1/billing/tbank",
            "DATA": {"Email": email},
        }
        if receipts():
            payload["Receipt"] = {
                "Email": email,
                "Taxation": setting("TBANK_TAXATION", "usn_income"),
                "Items": [{
                    "Name": (order.get("receipt") or order.get("description") or "Услуга")[:128],
                    "Price": amount, "Quantity": 1, "Amount": amount,
                    "Tax": setting("TBANK_VAT", "none"),
                    "PaymentMethod": "full_payment", "PaymentObject": "service",
                }],
            }
        data = await self._call("Init", payload)
        return str(data["PaymentId"]), data["PaymentURL"]

    async def fetch(self, payment_id: str) -> dict:
        p = await self._call("GetState", {"PaymentId": payment_id})
        status = str(p.get("Status", ""))
        amount = int(p.get("Amount") or 0) / 100
        if status in PAID:
            ours, refunded = "succeeded", 0
        elif status in REFUNDED:
            # GetState не сообщает сумму возврата: любой возврат, даже частичный, снимает оплату целиком
            ours, refunded = "succeeded", amount or 1
        elif status in CANCELED:
            ours, refunded = "canceled", 0
        else:
            ours, refunded = "pending", 0
        if ours == "succeeded" and amount == int(amount):
            amount = int(amount)
        return {"id": str(p.get("PaymentId", "")), "status": ours, "amount": amount,
                "order_id": str(p.get("OrderId", "")), "refunded": refunded, "bank_status": status}
