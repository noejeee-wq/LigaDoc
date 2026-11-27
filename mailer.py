"""Отправка писем. Без настроек SMTP письма не теряются: они пишутся в журнал (таблица
outbox и лог сервиса), так сайт можно запустить и проверить ещё до настройки почты."""

import asyncio
import logging
import smtplib
import ssl
from email.message import EmailMessage
from email.utils import formataddr, make_msgid

import db
from config import config

log = logging.getLogger(__name__)

# Тесты подменяют на список, чтобы читать ссылки из писем
captured: list[dict] | None = None


def _send_sync(to: str, subject: str, body: str) -> None:
    msg = EmailMessage()
    sender = config.mail_from or config.smtp_user
    msg["From"] = formataddr(("Лига-Документы", sender))
    msg["To"] = to
    msg["Subject"] = subject
    msg["Message-ID"] = make_msgid(domain=sender.split("@")[-1] if "@" in sender else None)
    msg.set_content(body)
    ctx = ssl.create_default_context()
    if config.smtp_port == 465:
        with smtplib.SMTP_SSL(config.smtp_host, config.smtp_port, context=ctx, timeout=20) as s:
            s.login(config.smtp_user, config.smtp_password)
            s.send_message(msg)
    else:
        with smtplib.SMTP(config.smtp_host, config.smtp_port, timeout=20) as s:
            s.starttls(context=ctx)
            s.login(config.smtp_user, config.smtp_password)
            s.send_message(msg)


async def send(to: str, template: tuple[str, str], **fields) -> bool:
    if not to:
        return False
    fields.setdefault("site", config.site_url)
    subject = template[0].format(**fields)
    body = template[1].format(**fields) + "\n\n—\n«Лига-Документы», " + config.site_url
    if captured is not None:
        captured.append({"to": to, "subject": subject, "body": body})
    if not config.smtp_host:
        log.info("SMTP не настроен, письмо в журнал: %s | %s\n%s", to, subject, body)
        await db.log_mail(to, subject, body, False, "smtp not configured")
        return False
    try:
        await asyncio.to_thread(_send_sync, to, subject, body)
    except Exception as e:  # почта не должна ронять запрос пользователя
        log.warning("mail to %s failed: %s", to, e)
        await db.log_mail(to, subject, body, False, str(e)[:300])
        return False
    await db.log_mail(to, subject, body, True)
    return True


def later(to: str, template: tuple[str, str], **fields) -> None:
    """Отправить в фоне, не задерживая ответ сайта (SMTP бывает медленным)."""
    task = asyncio.create_task(send(to, template, **fields))
    _pending.add(task)
    task.add_done_callback(_pending.discard)


_pending: set[asyncio.Task] = set()


async def drain() -> None:
    """Дождаться фоновых писем (при остановке сервиса и в тестах)."""
    while _pending:
        await asyncio.wait(list(_pending))
        for t in [t for t in _pending if t.done()]:
            _pending.discard(t)
