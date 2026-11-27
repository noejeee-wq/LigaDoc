"""Лига-Документы: запуск веб-сервера.

    python app.py

Адрес, почта и ключи берутся из файла .env (пример в .env.example).
"""

import asyncio
import contextlib
import logging
from pathlib import Path

from aiohttp import web

import api
import social_auth
import auth
import billing
import calc
import db
import ai_docs
import helper
import docpages
import doc_check
import documents
import integration
import legal
import mailer
import metida_admin
import plus
import promo
import legal_docs
import privacy
import ratelimit
import security
from config import config

log = logging.getLogger("metida")
VERSION = "2.0.0"
STATIC = Path(__file__).parent / "static"

# Из кассы нужны только уведомления об оплате документов и учебная касса; подписка Pro относилась к ЛИГА Практике.
BILLING_PATHS = {"/api/v1/billing/notify", "/api/v1/billing/tbank", "/billing/test/{pid}"}


def landing_data(docs: list[dict]) -> dict:
    catalog = {d["slug"]: d for d in docs}
    single = [d for d in docs if d["slug"] not in documents.PACKAGE_CONTENTS]
    packages = [docpages.offer_data(catalog[slug], catalog) for slug in documents.PACKAGE_CONTENTS if slug in catalog]
    prices = [d["price"] for d in single if d["price"] > 0] or [0]
    return {"packages": packages[:6], "categories": [c for c in docpages.category_list(docs) if c["count"]], "docs_count": len(single),
            "packages_count": len(packages), "price_min": min(prices), "price_max": max(prices),
            "keep_days": config.doc_keep_days}


async def index(request: web.Request):
    """Главная: разметка с ценами из базы для поисковиков и данные для приложения."""
    fragment = (STATIC / "landing.html").read_text(encoding="utf-8")
    docs = await documents.list_docs("client")
    catalog = {d["slug"]: d for d in docs}
    for package_slug, seed_price in (("paket-prodazha-kvartiry", "1 290 ₽"), ("paket-naym-kvartiry", "690 ₽")):
        package = catalog.get(package_slug)
        if package:
            _, _, saving = documents.package_offer(package_slug, catalog)
            label = docpages.rub(package["price"])
            if saving:
                label += f" · экономия {docpages.rub(saving)}"
            fragment = fragment.replace(seed_price, label)
        else:
            fragment = fragment.replace("/dokumenty/" + package_slug, "/dokumenty").replace(seed_price, "Состав уточняется")
    return docpages.shell(request, "Лига-Документы — договоры, претензии и иски по анкете",
                          "Лига-Документы: расскажите о задаче, ответьте на вопросы и получите документ в Word. Претензии, заявления, жалобы, иски, договоры и расписки.",
                          "/", fragment, data=landing_data(docs), page="landing")


def static_file(name: str, content_type: str):
    async def handler(request: web.Request):
        resp = web.FileResponse(STATIC / name, headers={"Cache-Control": "no-cache"})
        resp.content_type = content_type
        return resp
    return handler


async def background(app: web.Application):
    async def loop():
        n = 0
        while True:
            await asyncio.sleep(60)
            try:
                await ratelimit.save()
                n += 1
                if n % 5 == 0:
                    await documents.reconcile()
                    await plus.reconcile()
                if n % 60 == 0:
                    await db.cleanup_tokens()
                    await documents.cleanup()
                    await plus.remind()
                    await ai_docs.cleanup()
                    await helper.cleanup()
                    await privacy.cleanup()
            except Exception:  # фоновая проверка не должна останавливаться из-за одной ошибки
                log.exception("background")

    with contextlib.suppress(Exception):
        await ratelimit.load()
    task = asyncio.create_task(loop())
    yield
    task.cancel()
    with contextlib.suppress(asyncio.CancelledError):
        await task
    with contextlib.suppress(Exception):
        await ratelimit.save()
    await mailer.drain()


def build_app(with_background: bool = True) -> web.Application:
    app = web.Application(middlewares=[auth.middleware, integration.middleware, docpages.not_found_page], client_max_size=6 * 1024 * 1024)
    app.router.add_get("/", index)
    app.router.add_get("/favicon.ico", static_file("assets/docpravo-symbol.png", "image/png"))
    app.router.add_routes(api.routes)
    app.router.add_routes(social_auth.routes)
    app.router.add_routes(metida_admin.routes)
    app.router.add_routes([r for r in billing.routes if getattr(r, "path", "") in BILLING_PATHS])
    app.router.add_routes(documents.routes)
    app.router.add_routes(calc.routes)
    app.router.add_routes(promo.routes)
    app.router.add_routes(plus.routes)
    app.router.add_routes(doc_check.routes)
    app.router.add_routes(privacy.routes)
    app.router.add_routes(security.routes)
    helper.setup(app)
    ai_docs.setup(app)  # раньше docpages: /dokumenty/ii иначе примется за адрес документа
    docpages.setup(app)
    legal.setup(app)
    app.router.add_get("/health/live", health_live)
    app.router.add_get("/health/ready", health_ready)
    app.router.add_static("/static/", STATIC, show_index=False)
    if with_background:
        app.cleanup_ctx.append(background)
    return app


async def health_live(request):
    return web.json_response({"status": "ok", "version": VERSION})


async def health_ready(request):
    await db.one("SELECT 1")
    return web.json_response({"status": "ready"})


def preflight(c=config) -> list[str]:
    """Что мешает запуску в production. Пустой список — можно запускать."""
    problems = []
    if c.demo_mode or not c.site_url.startswith("https://"):
        problems.append("Нужен адрес сайта с https:// (SITE_URL) и DEMO_MODE=0.")
    if not all((c.smtp_host, c.smtp_user, c.smtp_password, c.mail_from, c.admin_email)):
        problems.append("Нужна почта: SMTP_HOST, SMTP_USER, SMTP_PASSWORD, MAIL_FROM и ADMIN_EMAIL.")
    if not c.privacy_url and not (c.operator_name and c.operator_inn):
        problems.append("Для политики персональных данных нужны OPERATOR_NAME и OPERATOR_INN (или PRIVACY_URL).")
    if not c.privacy_contact:
        problems.append("Нужна почта для обращений по персональным данным: PRIVACY_EMAIL или ADMIN_EMAIL.")
    left = legal_docs.unfilled()
    if left:
        problems.append("В договоре-оферте и документах о персональных данных не заполнено: " + ", ".join(left) + " (папка legal-documents, настройки OPERATOR_ADDRESS и PRIVACY_EMAIL).")
    if c.billing_provider and c.billing_provider not in ("yookassa", "tbank"):
        problems.append("Оплата в production — только BILLING_PROVIDER=yookassa, tbank или пусто.")
    if c.billing_provider == "tbank":
        import tbank
        problems.extend(tbank.problems())
        if not c.seller:
            problems.append("Для продаж нужны реквизиты продавца: DOC_SELLER или OPERATOR_NAME и OPERATOR_INN.")
    if c.billing_provider == "yookassa":
        if not (c.yookassa_shop_id and c.yookassa_secret):
            problems.append("Для оплаты нужны YOOKASSA_SHOP_ID и YOOKASSA_SECRET_KEY.")
        if not c.seller:
            problems.append("Для продаж нужны реквизиты продавца: DOC_SELLER или OPERATOR_NAME и OPERATOR_INN.")
        if not (c.yookassa_receipts or c.receipts_external):
            problems.append("Для продаж нужны чеки 54-ФЗ: YOOKASSA_RECEIPTS=1 или RECEIPTS_EXTERNAL=1.")
    return problems


async def main():
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    if config.environment == "production":
        problems = preflight()
        if problems:
            raise RuntimeError("Production не запущен:\n- " + "\n- ".join(problems))
    await db.init(config.db_path)
    if config.environment == "production" and await db.one("SELECT id FROM users WHERE email LIKE '%@metida.local' LIMIT 1"):
        await db.close()
        raise RuntimeError("Production database contains demo accounts")
    if not config.smtp_host:
        log.warning("SMTP не настроен: письма не отправляются, а пишутся в журнал сервиса и таблицу outbox.")
    app = build_app()
    runner = web.AppRunner(app, access_log=None)
    await runner.setup()
    await web.TCPSite(runner, config.host, config.port).start()
    log.info("Сайт запущен: %s (слушает %s:%s)", config.site_url, config.host, config.port)
    try:
        await asyncio.Event().wait()
    finally:
        await runner.cleanup()
        await db.close()


if __name__ == "__main__":
    with contextlib.suppress(KeyboardInterrupt):
        asyncio.run(main())
