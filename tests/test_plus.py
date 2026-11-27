"""Подписка «Лига Плюс»: цена, оплата через кассу, безлимит на документы и пакеты, срок, чужие заказы, возврат."""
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
import ai_docs
import app
import auth
import db
import documents
import plus

SLUG = 'raspiska-v-poluchenii-deneg-v-dolg'
VALUES = {'place': 'Иркутск', 'client': {'name': 'Петрова Анна Сергеевна'}, 'lender': {'name': 'Иванов Иван Иванович'},
          'amount': '150000', 'due_date': '2027-03-01', 'date': '2026-11-05'}


async def run():
    await db.init(':memory:')
    server = TestServer(app.build_app(with_background=False))
    await server.start_server()
    clients = []

    async def client():
        c = TestClient(server)
        await c.start_server()
        clients.append(c)
        return c

    async def post(c, path, expected=200, **data):
        r = await c.post(path, json=data)
        assert r.status == expected, (path, r.status, await r.text())
        return await r.json()

    async def order(c):
        auth.limits.hits.clear()
        return await post(c, f'/api/docs/item/{SLUG}/order', values=VALUES, email='guest@example.test', agree=True)

    async def package(c, slug='paket-prodazha-kvartiry'):
        auth.limits.hits.clear()
        values = {}
        for f in (await documents.get_doc(slug, 'client'))['fields']:
            kind = f.get('type', 'text')
            values[f['key']] = ({'name': 'Петрова Анна Сергеевна'} if kind == 'person' else '5000000' if kind == 'money'
                                else '2026-11-05' if kind == 'date' else (f.get('options') or ['да'])[0] if kind == 'select'
                                else True if kind == 'check' else 'Тест')
        return await post(c, f'/api/docs/item/{slug}/order', values=values, email='guest@example.test', agree=True)

    async def sub(c, period='month', result='succeeded', back='/me'):
        auth.limits.hits.clear()
        r = await post(c, '/api/plus/checkout', period=period, back=back)
        await post(c, '/billing/test/' + r['url'].rsplit('/', 1)[-1], result=result)
        return r

    try:
        guest = await client()
        info = await (await guest.get('/api/plus')).json()
        plan = info['plan']
        assert info['subscription'] is None and plan['month'] == 1490 and plan['year'] is None and info['year_discount'] is None
        await post(guest, '/api/plus/checkout', 401, period='month')
        print('OK цена 1 490 ₽ видна всем, годовой оплаты нет, оформление только после входа')

        u = await client()
        await post(u, '/api/auth/register', email='plus@example.test', password='Passw0rd-1', name='Анна', agree=True)
        await post(u, '/api/plus/checkout', 400, period='day')
        await post(u, '/api/plus/checkout', 400, period='year')
        for bad in ('https://evil.example/', '//evil.example', '/me\nx', '/dokumenty/oferta'):
            auth.limits.hits.clear()
            await post(u, '/api/plus/checkout', 400, period='month', back=bad)
        print('OK неверный срок и чужой адрес возврата отклонены')

        o = await order(guest)
        assert (await u.get(f"/dokumenty/zakaz/{o['id']}/docx?t={o['token']}")).status == 402
        await post(u, f"/api/docs/orders/{o['id']}/use-plus", 402, t=o['token'])
        print('OK без подписки документ не открывается')

        await sub(u, result='canceled')
        info = await (await u.get('/api/plus')).json()
        assert info['subscription'] is None and info['last_order']['status'] == 'canceled'
        await sub(u, back=f"/dokumenty/zakaz/{o['id']}?t={o['token']}&plus=1")
        info = await (await u.get('/api/plus')).json()
        s = info['subscription']
        assert s['active'] and info['last_order']['status'] == 'paid' and s['until'] - db.now() > 29 * plus.DAY
        print('OK отмена не включает подписку, оплата включает')

        stranger = await client()
        await post(stranger, f"/api/docs/orders/{o['id']}/use-plus", 401, t=o['token'])
        await post(u, f"/api/docs/orders/{o['id']}/use-plus", 404, t='wrong')
        assert (await post(u, f"/api/docs/orders/{o['id']}/use-plus", t=o['token']))['applied']
        assert not (await post(u, f"/api/docs/orders/{o['id']}/use-plus", t=o['token']))['applied'], 'повтор ничего не меняет'
        word = await guest.get(f"/dokumenty/zakaz/{o['id']}/docx?t={o['token']}")
        assert word.status == 200 and (await word.read())[:2] == b'PK'
        row = await db.one('SELECT status, provider FROM doc_orders WHERE id=?', (o['id'],))
        assert row['status'] == 'free' and row['provider'] == 'plus'
        assert (await db.one("SELECT COUNT(*) n FROM doc_orders WHERE status='paid'"))['n'] == 0, 'документ по подписке не считается разовой выручкой'
        print('OK документ по подписке открыт, чужой токен не проходит')

        for _ in range(35):  # больше самого большого прежнего тарифа
            n = await order(guest)
            auth.limits.hits.clear()
            assert (await post(u, f"/api/docs/orders/{n['id']}/use-plus", t=n['token']))['applied']
        for slug in documents.PACKAGE_CONTENTS:
            p = await package(guest, slug)
            auth.limits.hits.clear()
            assert (await post(u, f"/api/docs/orders/{p['id']}/use-plus", t=p['token']))['applied'], slug
            assert (await guest.get(f"/dokumenty/zakaz/{p['id']}/docx?t={p['token']}")).status == 200, slug
        s = (await (await u.get('/api/plus')).json())['subscription']
        assert s['used'] == 1 + 35 + len(documents.PACKAGE_CONTENTS)
        print('OK ограничения по числу нет: 36 документов и все пакеты открыты')

        before = s['until']
        await sub(u)
        s = (await (await u.get('/api/plus')).json())['subscription']
        assert s['until'] == before + 30 * plus.DAY
        print('OK продление складывает сроки')

        plus.PRICE_YEAR = 10000  # годовая оплата возвращается одним числом
        try:
            info = await (await guest.get('/api/plus')).json()
            assert info['plan']['year'] == 10000 and info['plan']['year_per_month'] == 833 and info['year_discount'] == 44
            before = s['until']
            await sub(u, period='year')
            s = (await (await u.get('/api/plus')).json())['subscription']
            assert s['until'] == before + 365 * plus.DAY
        finally:
            plus.PRICE_YEAR = None
        print('OK годовая оплата включается одним числом: 10 000 ₽, скидка 44%')

        usage = await ai_docs.usage(await db.user_by_email('plus@example.test'), 'client')
        assert usage['limit'] >= plus.AI_DAILY
        print('OK подписчику больше черновиков нейросети в день')

        await db.execute('UPDATE plus_subscriptions SET until_at=?, reminded_at=NULL', (db.now() + plus.DAY,))
        await plus.remind()
        assert (await db.one('SELECT reminded_at r FROM plus_subscriptions'))['r']
        await db.execute('UPDATE plus_subscriptions SET reminded_at=1')
        await plus.remind()
        assert (await db.one('SELECT reminded_at r FROM plus_subscriptions'))['r'] == 1, 'напоминание уходит один раз'
        print('OK напоминание о конце подписки уходит один раз')

        await db.execute('UPDATE plus_subscriptions SET until_at=?', (db.now() - 1,))
        ended = await order(guest)
        await post(u, f"/api/docs/orders/{ended['id']}/use-plus", 402, t=ended['token'])
        print('OK закончившаяся подписка не открывает документы')

        await db.execute('UPDATE plus_subscriptions SET until_at=?', (db.now() + 40 * plus.DAY,))
        refund = await sub(u)
        await post(u, '/billing/test/' + refund['url'].rsplit('/', 1)[-1], result='refunded')
        assert (await db.one('SELECT status FROM plus_orders WHERE id=?', (refund['order'],)))['status'] == 'refunded'
        s = (await (await u.get('/api/plus')).json())['subscription']
        assert s['until'] - db.now() <= 40 * plus.DAY + 5
        print('OK возврат убирает оплаченный срок')

        pending = await order(guest)
        await post(u, f"/api/docs/orders/{pending['id']}/pay", t=pending['token'])
        assert (await post(u, f"/api/docs/orders/{pending['id']}/use-plus", t=pending['token']))['applied']
        print('OK подписка закрывает заказ, у которого начата разовая оплата')
    finally:
        for c in clients:
            await c.close()
        await db.close()
        scratch.cleanup()


if __name__ == '__main__':
    asyncio.run(run())
