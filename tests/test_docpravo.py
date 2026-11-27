"""End-to-end checks for the added package templates and service helper replies."""
import asyncio
import io
import os
from pathlib import Path
import re
import sys
import tempfile
import zipfile

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
scratch = tempfile.TemporaryDirectory()
os.environ.update(SITE_URL='http://test.local', BILLING_PROVIDER='test', AI_SERVICE_KEY='', SMTP_HOST='',
                  AI_KEY_FILE=str(Path(scratch.name) / 'test.key'))
from aiohttp.test_utils import TestClient, TestServer
import app
import auth
import db
import documents


async def run():
    await db.init(':memory:')
    client = TestClient(TestServer(app.build_app(with_background=False)))
    await client.start_server()
    try:
        await db.execute("UPDATE doc_templates SET price=1390 WHERE slug='paket-prodazha-kvartiry'")
        homepage = await (await client.get('/')).text()
        assert '1\u00a0390\u00a0₽' in homepage
        await db.execute("UPDATE doc_templates SET price=1290 WHERE slug='paket-prodazha-kvartiry'")
        print('OK homepage prices follow the backend catalog')
        catalog = await (await client.get('/dokumenty?cat=packages')).text()
        assert 'Экономия 190\u00a0₽' in catalog and 'Экономия 90\u00a0₽' in catalog
        packages = {
            'paket-prodazha-kvartiry': (1290, 190, 'ДОГОВОР КУПЛИ-ПРОДАЖИ', 'АКТ ПРИЁМА-ПЕРЕДАЧИ'),
            'paket-naym-kvartiry': (690, 90, 'ДОГОВОР НАЙМА', 'АКТ ПРИЁМА-ПЕРЕДАЧИ'),
            'paket-prodazha-avto': (690, 90, 'ДОГОВОР КУПЛИ-ПРОДАЖИ ТРАНСПОРТНОГО СРЕДСТВА', 'РАСПИСКА'),
            'paket-zaem-nalichnymi': (690, 90, 'ДОГОВОР ЗАЙМА', 'РАСПИСКА'),
            'paket-vozvrat-dolga': (1090, 190, 'ПРЕТЕНЗИЯ', 'ИСКОВОЕ ЗАЯВЛЕНИЕ'),
            'paket-uvolnenie': (490, 90, 'ПРОШУ УВОЛИТЬ', 'О ВЫДАЧЕ ДОКУМЕНТОВ'),
            'paket-zakaz-uslug': (690, 90, 'ДОГОВОР ВОЗМЕЗДНОГО ОКАЗАНИЯ УСЛУГ', 'ОБ ОКАЗАННЫХ УСЛУГАХ'),
            'paket-zadatok-kvartira': (690, 90, 'СОГЛАШЕНИЕ О ЗАДАТКЕ', 'В ПОЛУЧЕНИИ ЗАДАТКА'),
            'paket-zaliv-kvartiry': (690, 90, 'О СОСТАВЛЕНИИ АКТА О ЗАЛИВЕ', 'О ВОЗМЕЩЕНИИ УЩЕРБА'),
        }
        assert catalog.count('<article class="dc-package">') == len(packages)
        for slug, (_, saving, _, _) in packages.items():
            auth.limits.hits.clear()
            assert f'/dokumenty/{slug}' in catalog
            reply = await (await client.post('/api/helper/ask',
                          json={'message': documents.package_question(slug)})).json()
            assert f'экономия — {saving} ₽' in reply['reply']
            assert reply['documents'][0]['slug'] == slug
        await db.execute("UPDATE doc_templates SET published=0 WHERE slug='akt-peredachi-kvartiry-pri-prodazhe'")
        catalog = await (await client.get('/dokumenty?cat=packages')).text()
        assert catalog.count('Экономия 190\u00a0₽') == 1 and 'Экономия 90\u00a0₽' in catalog
        await db.execute("UPDATE doc_templates SET published=1 WHERE slug='akt-peredachi-kvartiry-pri-prodazhe'")
        print('OK savings match active individual prices and helper replies')
        for slug, (amount, _, first_title, second_title) in packages.items():
            auth.limits.hits.clear()
            template = await documents.get_doc(slug, 'client')
            assert template and template['price'] == amount
            values = {}
            for field in template['fields']:
                kind = field.get('type', 'text')
                key = field['key']
                first_party = key in ('seller', 'owner') or (key == 'client' and slug != 'paket-naym-kvartiry')
                values[key] = ({'name': 'Иванов Иван Иванович' if first_party else 'Петрова Анна Сергеевна'} if kind == 'person'
                               else '5000000' if kind == 'money' else '2026-11-04' if key in ('transfer_date', 'acceptance_date', 'receipt_date', 'claim_date')
                               else '2026-11-03' if kind == 'date' else (field.get('options') or ['да'])[0] if kind == 'select'
                               else True if kind == 'check' else 'Тестовое значение')
            response = await client.post(f'/api/docs/item/{slug}/order', json={'values': values, 'email': 'package@example.test', 'agree': True})
            assert response.status == 200, await response.text()
            order = await response.json()
            oid, token = order['id'], order['token']
            assert (await client.get(f'/dokumenty/zakaz/{oid}/docx?t={token}')).status == 402
            assert (await client.get(f'/api/docs/orders/{oid}?t=wrong')).status == 404
            prepared = await (await client.get(f'/api/docs/orders/{oid}?t={token}')).json()
            assert not prepared['paid']
            assert prepared['amount'] == amount
            pay = await (await client.post(f'/api/docs/orders/{oid}/pay', json={'t': token})).json()
            payment_id = pay['url'].rsplit('/', 1)[-1]
            response = await client.post('/billing/test/' + payment_id, json={'result': 'succeeded'})
            assert response.status == 200
            paid = await (await client.get(f'/api/docs/orders/{oid}?t={token}')).json()
            assert paid['paid']
            binary = await (await client.get(f'/dokumenty/zakaz/{oid}/docx?t={token}')).read()
            with zipfile.ZipFile(io.BytesIO(binary)) as archive:
                xml = archive.read('word/document.xml').decode()
            text = re.sub('<[^>]+>', '', xml)
            assert first_title in text.upper() and second_title in text.upper(), text
            assert text.count('Иванов') >= 2
            if slug in ('paket-prodazha-kvartiry', 'paket-naym-kvartiry'):
                assert text.count('Петрова') >= 2
            assert '{{' not in text
            if slug in ('paket-prodazha-kvartiry', 'paket-naym-kvartiry'):
                assert '04.11.2026' in text or '«04» ноября 2026' in text, text
            if slug == 'paket-prodazha-kvartiry':
                assert 'наймодатель' not in text.lower() and 'наниматель' not in text.lower()
                assert 'к договору купли-продажи' in text.lower()
            print('OK package: one questionnaire, prepared-before-payment, guarded download, payment, both documents in Word:', slug)
        # Check the separate service FAQ without spending the package test's rate-limit budget.
        auth.limits.hits.clear()
        for question, expected in [('Когда нужно платить?', 'Стоимость видна'), ('Как скачать документ?', 'Мои документы'), ('Как войти в кабинет?', 'Войти')]:
            response = await client.post('/api/helper/ask', json={'message': question, 'history': []})
            assert response.status == 200, await response.text()
            reply = await response.json()
            assert expected in reply['reply']
            assert reply['documents'] == []
            print('OK service helper:', question)
    finally:
        await client.close()
        await db.close()
        scratch.cleanup()


if __name__ == '__main__':
    asyncio.run(run())
