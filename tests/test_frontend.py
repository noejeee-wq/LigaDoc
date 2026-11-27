"""Проверки связки React и сервера: оболочка, данные страниц в JSON, адреса приложения, 404 и старые ссылки."""
import asyncio
import json
import os
from pathlib import Path
import re
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
scratch = tempfile.TemporaryDirectory()
os.environ.update(SITE_URL='http://test.local', BILLING_PROVIDER='test', AI_SERVICE_KEY='', SMTP_HOST='',
                  AI_KEY_FILE=str(Path(scratch.name) / 'test.key'))
from aiohttp.test_utils import TestClient, TestServer
import app
import db

PAGE = {'X-Liga-Page': '1'}


def boot(html: str) -> dict:
    return json.loads(re.search(r'<script type="application/json" id="boot-data">(.*?)</script>', html, re.S).group(1))


async def run():
    await db.init(':memory:')
    client = TestClient(TestServer(app.build_app(with_background=False)))
    await client.start_server()
    try:
        home = await (await client.get('/')).text()
        assert '<div id="root">' in home and '/static/app/assets/' in home and 'id="hero-title"' in home
        data = boot(home)
        assert data['path'] == '/' and data['page'] == 'landing'
        assert data['data']['docs_count'] == 181 and data['data']['packages_count'] == 9
        assert 'sample' not in data['data']
        print('OK главная: оболочка React, разметка для поисковиков и данные')

        catalog = await (await client.get('/dokumenty?q=расписка')).text()
        assert 'dc-rows' in catalog and boot(catalog)['path'] == '/dokumenty' and '<meta name="robots" content="noindex">' in catalog
        same = await (await client.get('/dokumenty', headers=PAGE)).json()
        assert len(same['data']['documents']) == 190 and len(same['data']['packages']) == 9
        print('OK каталог: HTML для поисковиков и те же данные в JSON')

        doc = await (await client.get('/dokumenty/paket-prodazha-kvartiry', headers=PAGE)).json()
        assert doc['data']['doc']['is_package'] and doc['data']['package']['saving'] == 190 and doc['data']['doc']['fields']
        assert 'body' not in doc['data']['doc'], 'текст шаблона не должен уходить в браузер'
        anketa = await client.get('/dokumenty/paket-prodazha-kvartiry/anketa')
        assert anketa.status == 200 and 'noindex' in await anketa.text()
        print('OK страница документа и анкета; текст шаблона в браузер не уходит')

        for path in ('/login', '/register', '/forgot', '/reset', '/me', '/security', '/admin', '/admin/docs', '/admin/doc/x'):
            response = await client.get(path)
            assert response.status == 200 and 'noindex' in await response.text(), path
        print('OK адреса приложения отдают оболочку')

        missing = await client.get('/net-takoy-stranitsy')
        assert missing.status == 404 and 'Такой страницы нет' in await missing.text()
        gone = await client.get('/dokumenty/net-takogo-dokumenta', headers=PAGE)
        assert gone.status == 404 and (await gone.json())['page'] == 'notfound'
        assert (await client.get('/api/net-takogo')).status == 404
        print('OK понятная страница 404, API отвечает как раньше')

        about = await client.get('/o-servise')
        about_html = await about.text()
        assert about.status == 200 and '<h1>О сервисе</h1>' in about_html and '181\u00a0документ' in about_html and '9\u00a0пакетов' in about_html
        assert 'noindex' not in about_html and '/o-servise' in await (await client.get('/sitemap.xml')).text()
        assert (await (await client.get('/o-servise', headers=PAGE)).json())['page'] == 'legal'
        print('OK страница «О сервисе» с настоящими числами из каталога')

        legal = await (await client.get('/privacy', headers=PAGE)).json()
        assert legal['page'] == 'legal' and '<h1>' in legal['data']['html']
        offer = (await (await client.get('/dokumenty/oferta', headers=PAGE)).json())['data']['html']
        assert 'Договор-оферта' in offer and '1490 рублей' in offer and 'ст. 782 ГК РФ' in offer
        for path, phrase in (('/privacy', 'Ranvik'), ('/soglasie', 'Срок действия согласия'), ('/cookie', 'metida_session')):
            text = (await (await client.get(path, headers=PAGE)).json())['data']['html']
            assert phrase in text and '[адрес сайта]' not in text and 'МАКЕТ' not in text
        assert (await client.get('/zayavlenie-pd.docx')).status == 200
        order = await client.get('/dokumenty/zakaz/00000000-0000-0000-0000-000000000000', headers=PAGE)
        assert order.status == 404 and (await order.json())['data']['order'] is None
        draft = await client.get('/dokumenty/ii', headers=PAGE)
        assert (await draft.json())['data']['signed_in'] is False
        print('OK правовые страницы, заказ и черновик отдают данные приложению')

        moved = await client.get('/dokumenty/moi', allow_redirects=False)
        assert moved.status == 302 and moved.headers['Location'] == '/login'
        html_headers = (await client.get('/')).headers
        assert "script-src 'self'" in html_headers['Content-Security-Policy']
        inline = re.findall(r'<script(?![^>]*\bsrc=)(?![^>]*type="application/json")[^>]*>', home)
        assert not inline, 'политика безопасности запрещает встроенные скрипты'
        print('OK «Мои документы» ведут в кабинет, встроенных скриптов нет')
    finally:
        await client.close()
        await db.close()
        scratch.cleanup()


if __name__ == '__main__':
    asyncio.run(run())
