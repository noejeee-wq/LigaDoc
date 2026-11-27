"""Оплата через Т-Банк (подменный сервер с его API): документ и «Лига Плюс», уведомление с подписью, подделки,
возврат. Запуск: python tests/test_tbank.py"""
import asyncio
import os
from pathlib import Path
import re
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
scratch = tempfile.TemporaryDirectory()
os.environ.update(SITE_URL='http://docs.example', BILLING_PROVIDER='tbank', AI_SERVICE_KEY='', SMTP_HOST='',
                  AI_KEY_FILE=str(Path(scratch.name) / 'test.key'))
from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer
import app
import auth
import db
import tbank

SLUG = 'raspiska-v-poluchenii-deneg-v-dolg'
VALUES = {'place': 'Иркутск', 'client': {'name': 'Петрова Анна Сергеевна'}, 'lender': {'name': 'Иванов Иван Иванович'},
          'amount': '150000', 'due_date': '2027-03-01', 'date': '2026-11-05'}
checks = []


def check(label, condition, info=''):
    assert condition, f'{label}: {info}'
    checks.append(label)
    print('OK', label)


TERMINAL, PASSWORD = '1700000000000DEMO', 'test-terminal-password'


def fake_tbank():
    """API интернет-эквайринга Т-Банка в объёме, который нужен сайту: Init и GetState с проверкой подписи."""
    store, last = {}, []
    srv = web.Application()

    def refuse(code, message):
        return web.json_response({'Success': False, 'ErrorCode': code, 'Message': message})

    async def init(request):
        data = await request.json()
        if data.get('TerminalKey') != TERMINAL or data.get('Token') != tbank.token(data, PASSWORD):
            return refuse('204', 'Неверный токен')
        pid = str(4000000000 + len(store) + 1)
        store[pid] = {'PaymentId': pid, 'OrderId': data['OrderId'], 'Amount': data['Amount'], 'Status': 'NEW'}
        last.append(data)
        return web.json_response({'Success': True, 'ErrorCode': '0', 'TerminalKey': TERMINAL, 'Status': 'NEW', 'PaymentId': pid,
                                  'OrderId': data['OrderId'], 'Amount': data['Amount'], 'PaymentURL': 'https://securepay.tinkoff.ru/new/' + pid})

    async def state(request):
        data = await request.json()
        if data.get('TerminalKey') != TERMINAL or data.get('Token') != tbank.token(data, PASSWORD):
            return refuse('204', 'Неверный токен')
        p = store.get(str(data.get('PaymentId')))
        if not p:
            return refuse('7', 'Платёж не найден')
        return web.json_response({'Success': True, 'ErrorCode': '0', 'TerminalKey': TERMINAL, **p})

    srv.router.add_post('/Init', init)
    srv.router.add_post('/GetState', state)
    srv['store'], srv['last'] = store, last
    return srv


def notification(pid, status, amount, order_id, password=PASSWORD):
    """Уведомление, как его присылает банк: плоский JSON с подписью Token."""
    n = {'TerminalKey': TERMINAL, 'OrderId': order_id, 'Success': True, 'Status': status, 'PaymentId': int(pid),
         'ErrorCode': '0', 'Amount': amount, 'CardId': 123456, 'Pan': '430000******0777', 'ExpDate': '1230'}
    n['Token'] = tbank.token(n, password)
    return n


async def run():
    fake = fake_tbank()
    bank = TestServer(fake)
    await bank.start_server()
    os.environ.update(TBANK_TERMINAL_KEY=TERMINAL, TBANK_PASSWORD=PASSWORD, TBANK_API_URL=str(bank.make_url('')).rstrip('/'),
                      TBANK_RECEIPTS='1')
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
        return await r.json(content_type=None)

    async def notify(c, n, expected=200):
        r = await c.post('/api/v1/billing/tbank', json=n)
        assert r.status == expected, ('notify', r.status, await r.text())
        return await r.text()

    try:
        guest = await client()
        auth.limits.hits.clear()
        o = await post(guest, f'/api/docs/item/{SLUG}/order', values=VALUES, email='guest@example.test', agree=True)
        oid = re.search(r'zakaz/([0-9a-f-]{36})', o['url']).group(1)
        tok = re.search(r't=([^&]+)', o['url']).group(1)
        pay = await post(guest, f'/api/docs/orders/{oid}/pay', t=tok)
        sent, pid = fake['last'][-1], list(fake['store'])[-1]
        d = await (await guest.get(f'/api/docs/orders/{oid}?t={tok}')).json()
        check('документ: Init с суммой в копейках, чеком и возвратом на страницу заказа',
              pay['url'].endswith(pid) and sent['OrderId'] == oid and sent['Amount'] == d['amount'] * 100
              and sent['SuccessURL'].startswith(f'http://docs.example/dokumenty/zakaz/{oid}')
              and sent['NotificationURL'] == 'http://docs.example/api/v1/billing/tbank'
              and sent['Receipt']['Email'] == 'guest@example.test' and 'документа' in sent['Receipt']['Items'][0]['Name'], sent)

        await notify(guest, notification(pid, 'CONFIRMED', sent['Amount'], oid, password='чужой'), 403)
        check('документ: поддельное уведомление отклоняется', not (await (await guest.get(f'/api/docs/orders/{oid}?t={tok}')).json())['paid'])
        fake['store'][pid]['Status'] = 'CONFIRMED'
        text = await notify(guest, notification(pid, 'CONFIRMED', sent['Amount'], oid))
        d = await (await guest.get(f'/api/docs/orders/{oid}?t={tok}')).json()
        check('документ: после оплаты в банке открыт, банку ответ OK', text == 'OK' and d['paid'] is True)
        w = await guest.get(f'/dokumenty/zakaz/{oid}/docx?t={tok}')
        check('документ: Word скачивается', w.status == 200 and (await w.read())[:2] == b'PK')

        # «Лига Плюс»
        u = await client()
        await post(u, '/api/auth/register', email='plus@example.test', password='Passw0rd-1', name='Анна', agree=True)
        auth.limits.hits.clear()
        r = await post(u, '/api/plus/checkout', period='month', back='/me')
        sent, pid2 = fake['last'][-1], list(fake['store'])[-1]
        check('Плюс: Init на 1 490 ₽', sent['Amount'] == 149000 and sent['SuccessURL'] == 'http://docs.example/me')
        fake['store'][pid2]['Status'] = 'CONFIRMED'
        await notify(u, notification(pid2, 'CONFIRMED', 149000, r['order']))
        s = (await (await u.get('/api/plus')).json())['subscription']
        check('Плюс: подписка включилась', s and s['active'])
        fake['store'][pid2]['Status'] = 'REFUNDED'
        await notify(u, notification(pid2, 'REFUNDED', 149000, r['order']))
        s = (await (await u.get('/api/plus')).json())['subscription']
        check('Плюс: возврат снимает подписку', not (s and s['active']), s)

        import app as site
        os.environ.update(TBANK_TERMINAL_KEY='1700000000000')
        site.config.environment = 'production'
        probs = site.preflight()
        check('preflight знает Т-Банк и не требует ключей ЮKassa', not any('YOOKASSA' in p for p in probs) and not any('TBANK' in p for p in probs), probs)
    finally:
        for c in clients:
            await c.close()
        await server.close()
        await bank.close()
        await db.close()
    print(f'\n{len(checks)} проверок пройдено')


if __name__ == '__main__':
    asyncio.run(run())
