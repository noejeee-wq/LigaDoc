"""Лига-Документы: регистрация, документ по анкете с оплатой, черновик нейросети, панель администратора. Запуск: python tests/test_metida.py"""
import asyncio
import io
import os
import re
import sys
import tempfile
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
TMP = tempfile.mkdtemp()
os.environ.update(SITE_URL='http://test.local', SMTP_HOST='', AI_SERVICE_KEY='k', AI_SERVICE_PROVIDER='ranvik', AI_SERVICE_MODEL='m',
                  AI_KEY_FILE=os.path.join(TMP, 'ai-service.key'), BILLING_PROVIDER='test')
from aiohttp.test_utils import TestClient, TestServer
import app
import auth
import db

n = 0


def check(label, cond):
    global n
    assert cond, label
    n += 1
    print('OK', label)


def docx_text(data):
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        return re.sub(r'<[^>]+>', '', z.read('word/document.xml').decode().replace('</w:p>', '\n'))


async def run():
    await db.init(':memory:')
    try:
        await body()
    finally:
        await db.close()


async def body():

    async def fake(provider, key, model, system, prompt, max_output, timeout):
        if prompt.startswith('Диалог:'):
            slug = 'zayavlenie-o-strakhovoy-vyplate-po-osago' if 'ДТП' in prompt else 'zayavlenie-v-politsiyu-o-krazhe-ili-utere-imushchestva'
            return {'text': '{"reply": "**Вам нужно** заявление в страховую.\\n## Подайте его в 5 дней", "slugs": ["' + slug + '", "net-takogo"], "custom": false}',
                    'truncated': False, 'seconds': 1, 'usage': {}}
        if '--- ПРОЕКТ' in prompt:
            draft = prompt.split('--- ПРОЕКТ (данные пользователя) ---\n')[1].split('--- КОНЕЦ ПРОЕКТА')[0]
            return {'text': draft + '\nИЗЛОЖЕНО ЮРИДИЧЕСКИ.\n===ПАМЯТКА===\n- Приложите расписку.\n', 'truncated': False, 'seconds': 1, 'usage': {}}
        return {'text': '# ПРЕТЕНЗИЯ\n\nПрошу вернуть 42 000 руб.\n===ПАМЯТКА===\n- Приложите чек.\n', 'truncated': False, 'seconds': 1, 'usage': {}}
    application = app.build_app(with_background=False)
    application['ai_docs_transport'] = fake
    server = TestServer(application)
    clients = []

    async def client():
        c = TestClient(server)
        await c.start_server()
        clients.append(c)
        return c

    async def call(c, method, path, expected=200, **kw):
        r = await c.request(method, path, **kw)
        data = await r.json(content_type=None) if 'json' in r.content_type else await r.read()
        assert r.status == expected, (path, r.status, data)
        return data

    anon = await client()
    page = await (await anon.get('/')).text()
    check('главная: вступление и рабочая область', 'id="hero-title"' in page and 'id="catalog"' in page and 'id="how"' in page and 'Лига-Документы' in page)
    cat = await (await anon.get('/dokumenty')).text()
    check('каталог в оболочке Лига-Документы', 'dc-rows' in cat and 'Лига-Документы' in cat and 'ЛИГА' not in cat and 'ЛИГА-поиск' not in cat)
    check('шаблонов юристов и поиска юристов нет', (await anon.get('/shablony')).status == 404 and (await anon.get('/api/lawyers')).status == 404
          and (await anon.get('/api/sos/cities')).status == 404)

    # регистрация: только клиент, даже если просят юриста
    c = await client()
    r = await call(c, 'POST', '/api/auth/register', json={'email': 'a@b.ru', 'password': 'Passw0rd-1', 'name': 'Анна', 'agree': True, 'role': 'lawyer'})
    me = (await call(c, 'GET', '/api/meta'))['me']
    check('регистрация создаёт клиента', me['role'] == 'client' and me['name'] == 'Анна')

    # документ по анкете: заказ, оплата, Word
    slug = re.search(r'/dokumenty/([a-z0-9-]+)"', cat.split('dc-rows', 1)[1]).group(1)
    doc = await call(c, 'GET', '/api/docs/search?q=расписка&kind=client')
    check('поиск находит документы', len(doc['documents']) > 0)
    import documents
    values = {}
    for f in (await documents.get_doc(slug, 'client'))['fields']:
        t = f.get('type', 'text')
        values[f['key']] = ({'name': 'Иванов Иван Иванович'} if t == 'person' else '1000' if t == 'money' else '2026-01-10' if t == 'date'
                            else (f.get('options') or ['да'])[0] if t == 'select' else True if t == 'check' else 'Тест')
    o = await call(c, 'POST', f'/api/docs/item/{slug}/order', json={'values': values, 'email': 'a@b.ru', 'agree': True})
    check('заказ создан', 'url' in o)
    oid = re.search(r'zakaz/([0-9a-f-]{36})', o['url']).group(1)
    tok = re.search(r't=([^&]+)', o['url']).group(1)
    pay = await call(c, 'POST', f'/api/docs/orders/{oid}/pay', json={'t': tok})
    pid = pay['url'].rsplit('/', 1)[1]
    check('учебная касса открывается', (await c.get('/billing/test/' + pid)).status == 200)
    await call(c, 'POST', '/billing/test/' + pid, json={'result': 'succeeded'})
    d = await call(c, 'GET', f'/api/docs/orders/{oid}?t={tok}')
    check('после оплаты документ открыт', d['paid'] is True)
    w = await call(c, 'GET', f'/dokumenty/zakaz/{oid}/docx?t={tok}')
    check('Word скачивается', w[:2] == b'PK' and len(docx_text(w)) > 50)
    mine = await call(c, 'GET', '/api/docs/my')
    check('документ в кабинете', len(mine['orders']) == 1)

    # нейросеть: без подтверждённой почты нельзя
    await call(c, 'POST', '/api/ai-docs/draft', expected=403, json={'title': 'Претензия о возврате денег', 'facts': 'x' * 60, 'consent': True})
    await db.confirm_user(me['id'])
    dr = await call(c, 'POST', '/api/ai-docs/draft', json={'title': 'Претензия о возврате денег', 'facts': 'Заказал диван за 42 000 рублей, срок вышел, мебель не привезли, хочу вернуть деньги.', 'consent': True, 'mode': 'lawyer'})
    check('черновик нейросети (всегда режим клиента)', dr['mode'] == 'client' and 'Прошу вернуть' in dr['text'])
    rv = await call(c, 'POST', f'/api/ai-docs/{dr["id"]}/revise', json={'note': 'Добавь требование о неустойке.'})
    check('исправление черновика', rv['revisions'] == 1)
    dx = await call(c, 'GET', dr['url'] + '/docx')
    check('Word черновика', dx[:2] == b'PK')
    check('страница результата', 'Предпросмотр' in await (await c.get(dr['url'])).text())

    # панель
    r = await call(c, 'POST', '/api/helper/ask', json={'message': 'Попал в ДТП, виноват другой водитель'})
    check('помощник: документ из каталога, выдуманный отброшен, разметка убрана',
          [d['slug'] for d in r['documents']] == ['zayavlenie-o-strakhovoy-vyplate-po-osago'] and '**' not in r['reply'] and '#' not in r['reply'] and r['saved'])
    r2 = await call(c, 'POST', '/api/helper/ask', json={'message': 'А куда подавать?', 'chat_id': r['chat_id']})
    chats = await call(c, 'GET', '/api/helper/chats')
    one = await call(c, 'GET', '/api/helper/chats/' + r['chat_id'])
    check('помощник: диалог сохранён и открывается', len(chats['chats']) == 1 and len(one['messages']) == 4 and r2['chat_id'] == r['chat_id'])
    g = await client()
    rg = await call(g, 'POST', '/api/helper/ask', json={'message': 'У меня украли телефон на улице'})
    check('помощник: гость без сохранения', rg['saved'] is False and rg['chat_id'] is None and rg['documents'])
    await call(g, 'GET', '/api/helper/chats/' + r['chat_id'], expected=401)
    await call(c, 'POST', '/api/helper/chats/' + r['chat_id'] + '/delete', json={})
    check('помощник: диалог удаляется', not (await call(c, 'GET', '/api/helper/chats'))['chats'])
    application['ai_docs_transport'] = None
    rf = await call(g, 'POST', '/api/helper/ask', json={'message': 'Соседи залили квартиру, нужна претензия'})
    check('помощник: без нейросети подбирает по словам', rf['documents'] or rf['custom'])
    application['ai_docs_transport'] = fake
    await call(anon, 'GET', '/api/admin/overview', expected=401)
    await call(c, 'GET', '/api/admin/overview', expected=403)
    adm = await client()
    uid = await db.create_user('adm@b.ru', auth.hash_password('Passw0rd-1'), 'Админ', None, 'admin')
    await db.confirm_user(uid)
    await call(adm, 'POST', '/api/auth/login', json={'email': 'adm@b.ru', 'password': 'Passw0rd-1'})
    ov = await call(adm, 'GET', '/api/admin/overview')
    check('сводка: клиент, оплаченный документ', ov['users'] == 1 and ov['paid']['count'] == 1 and ov['docs'] > 50)
    us = await call(adm, 'GET', '/api/admin/users?q=a@b')
    check('поиск пользователей', len(us['users']) == 1 and us['users'][0]['paid'] == 1)
    cid = us['users'][0]['id']
    await call(adm, 'POST', f'/api/admin/users/{cid}', json={'blocked': True})
    await call(c, 'GET', '/api/docs/my', expected=401)
    await call(adm, 'POST', f'/api/admin/users/{uid}', json={'blocked': True}, expected=409)
    check('блокировка сбрасывает сессию, себя блокировать нельзя', True)
    await call(adm, 'GET', '/api/admin/ai')
    ds = await call(adm, 'GET', '/api/admin/docs')
    check('каталог в панели', len(ds['documents']) > 50)
    orders = await call(adm, 'GET', '/api/admin/doc-orders')
    check('заказы в панели', len(orders['orders']) == 1)
    for cl in clients:
        await cl.close()
    print(f'Все проверки пройдены: {n}')

asyncio.run(run())
