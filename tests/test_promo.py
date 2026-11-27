"""Промокоды (скидка процентом и суммой, только на первый документ, подарочный код на одно использование) и PDF.
Запуск: python tests/test_promo.py"""
import asyncio
import os
from pathlib import Path
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
scratch = tempfile.TemporaryDirectory()
os.environ.update(SITE_URL='http://test.local', BILLING_PROVIDER='test', AI_SERVICE_KEY='', SMTP_HOST='',
                  AI_KEY_FILE=str(Path(scratch.name) / 'test.key'))
from aiohttp.test_utils import TestClient, TestServer
import app
import auth
import db
import documents

SLUG = 'paket-uvolnenie'
n = 0


def check(label, cond):
    global n
    assert cond, label
    n += 1
    print('OK', label)


def values_for(template):
    out = {}
    for field in template['fields']:
        kind, key = field.get('type', 'text'), field['key']
        out[key] = ({'name': 'Иванов Иван Иванович'} if kind == 'person' else '5000' if kind == 'money'
                    else '2026-11-03' if kind == 'date' else (field.get('options') or ['да'])[0] if kind == 'select'
                    else True if kind == 'check' else 'Тестовое значение')
    return out


async def run():
    await db.init(':memory:')
    client = TestClient(TestServer(app.build_app(with_background=False)))
    await client.start_server()
    try:
        tpl = await documents.get_doc(SLUG, 'client')
        price = tpl['price']
        vals = values_for(tpl)

        async def mk(email, promo=None):
            auth.limits.hits.clear()
            r = await client.post(f'/api/docs/item/{SLUG}/order', json={'values': vals, 'email': email, 'agree': True, 'promo': promo})
            return r.status, await r.json()

        now = db.now()
        for code, kind, value, first, mx in [('SALE30', 'percent', 30, 1, 0), ('GIFT200', 'amount', 200, 0, 1), ('BIG', 'amount', 99999, 0, 0), ('OLD', 'percent', 10, 0, 0)]:
            await db.execute("INSERT INTO promo_codes(code,kind,value,first_only,max_uses,used,expires_at,active,note,created_at) VALUES(?,?,?,?,?,0,?,1,'',?)",
                             (code, kind, value, first, mx, 5 if code == 'OLD' else 0, now))

        auth.limits.hits.clear()
        r = await client.post('/api/docs/promo', json={'code': 'sale30', 'slug': SLUG, 'email': 'a@x.test'})
        j = await r.json()
        check('−30% считается и код приводится к верхнему регистру', r.status == 200 and j['discount'] == round(price * 0.3) and j['amount'] == price - round(price * 0.3))
        auth.limits.hits.clear()
        r = await client.post('/api/docs/promo', json={'code': 'NOPE', 'slug': SLUG, 'email': 'a@x.test'})
        check('неизвестный код отклоняется', r.status == 400)
        auth.limits.hits.clear()
        r = await client.post('/api/docs/promo', json={'code': 'OLD', 'slug': SLUG, 'email': 'a@x.test'})
        check('просроченный код отклоняется', r.status == 400)

        st, order = await mk('a@x.test', 'SALE30')
        o = await db.one('SELECT amount,discount,promo_code,status FROM doc_orders WHERE id=?', (order['id'],))
        check('заказ записан со сниженной суммой', st == 200 and o['amount'] == price - round(price * 0.3) and o['discount'] == round(price * 0.3) and o['promo_code'] == 'SALE30' and o['status'] == 'new')
        used = (await db.one("SELECT used FROM promo_codes WHERE code='SALE30'"))['used']
        check('использование занято при оформлении', used == 1)

        st, order = await mk('b@x.test', 'GIFT200')
        o = await db.one('SELECT amount FROM doc_orders WHERE id=?', (order['id'],))
        check('подарочный код вычитает сумму', st == 200 and o['amount'] == price - 200)
        st, _ = await mk('c@x.test', 'GIFT200')
        check('подарочный код работает один раз', st == 400)

        st, order = await mk('d@x.test', 'BIG')
        o = await db.one('SELECT amount,status FROM doc_orders WHERE id=?', (order['id'],))
        check('скидка больше цены даёт бесплатный документ', st == 200 and o['amount'] == 0 and o['status'] == 'free')

        # «только на первый»: после оплаты код для этой почты не действует
        await db.execute("UPDATE doc_orders SET status='paid' WHERE email='a@x.test'")
        auth.limits.hits.clear()
        r = await client.post('/api/docs/promo', json={'code': 'SALE30', 'slug': SLUG, 'email': 'A@x.test'})
        check('код на первый документ не действует после покупки', r.status == 400)

        # освобождение кода у брошенного заказа
        await db.execute("UPDATE promo_codes SET used=0, max_uses=1 WHERE code='SALE30'")
        st, order = await mk('e@x.test', 'SALE30')
        await db.execute("UPDATE doc_orders SET created_at=? WHERE id=?", (now - 3 * 86400, order['id']))
        await documents.cleanup()
        check('брошенный заказ освобождает код', (await db.one("SELECT used FROM promo_codes WHERE code='SALE30'"))['used'] == 0)

        # PDF: после оплаты открывается, до оплаты нет
        st, order = await mk('pdf@x.test')
        r = await client.get(f"/dokumenty/zakaz/{order['id']}/pdf?t={order['token']}")
        check('PDF до оплаты закрыт', r.status == 402)
        await db.execute("UPDATE doc_orders SET status='paid' WHERE id=?", (order['id'],))
        r = await client.get(f"/dokumenty/zakaz/{order['id']}/pdf?t={order['token']}")
        data = await r.read()
        check('PDF после оплаты отдаётся', r.status == 200 and data[:5] == b'%PDF-' and r.headers['Content-Type'] == 'application/pdf' and len(data) > 3000)
        r = await client.get(f"/dokumenty/zakaz/{order['id']}/pdf?t=bad")
        check('PDF с чужим токеном не открывается', r.status == 404)
    finally:
        await client.close()
        await db.close()


asyncio.run(run())
print(n, 'проверок')
