"""Проверка анкеты документа 0.17.0: правила без нейросети, замечания нейросети с текстом «Вставить»,
личные данные не уходят в нейросеть, без ключа работают только правила. Запуск: python tests/test_doc_check.py"""
import asyncio
import json
import os
from datetime import date
from pathlib import Path
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
TMP = tempfile.mkdtemp()
os.environ.update(SITE_URL='http://test.local', SMTP_HOST='', AI_SERVICE_KEY='', AI_SERVICE_PROVIDER='ranvik', AI_SERVICE_MODEL='',
                  AI_KEY_FILE=os.path.join(TMP, 'ai-service.key'))
from aiohttp.test_utils import TestClient, TestServer
import app
import auth
import db
import doc_check

checks = []
SLUG = 'raspiska-v-poluchenii-deneg-v-dolg'


def check(label, condition):
    assert condition, label
    checks.append(label)
    print('OK', label)


def unit():
    doc = json.loads((Path(__file__).resolve().parents[1] / 'content/documents/103-raspiska-zaem.json').read_text(encoding='utf-8'))
    today = date(2026, 10, 29)
    r = doc_check.rule_check(doc, {}, today)
    check('пустая анкета: обязательные поля отмечены', {'place', 'client', 'lender', 'amount', 'due_date'} <= {x['field'] for x in r if x['level'] == 'error'})
    v = {'place': 'Иркутск', 'client': {'name': 'Петров', 'passport': '12 34', 'birth_date': '2015-01-01'},
         'lender': {'name': 'Иванов Иван Иванович'}, 'amount': '0', 'due_date': '2026-01-10', 'date': '2026-10-29', 'percent': 'с процентами'}
    r = doc_check.rule_check(doc, v, today)
    got = {(x['field'], x.get('sub')) for x in r}
    check('ФИО из одного слова', ('client', 'name') in got)
    check('неверный паспорт', ('client', 'passport') in got)
    check('нет 18 лет', ('client', 'birth') in got)
    check('сумма ноль', ('amount', None) in got)
    check('срок возврата раньше даты документа', any(x['field'] == 'due_date' and 'раньше' in x['text'] for x in r))
    check('выбраны проценты, размер пуст', any(x['field'] == 'rate' for x in r))
    ok = dict(v, client={'name': 'Петров Пётр Петрович', 'passport': '2512 345678', 'birth_date': '1990-05-01'}, amount='50 000',
              due_date='2027-01-10', rate='12 % годовых')
    check('правильная анкета без замечаний', doc_check.rule_check(doc, ok, today) == [])
    form, table = doc_check.describe(doc, ok)
    check('в нейросеть не уходят ФИО и паспорт', 'Петров' not in form and '2512' not in form and 'P1' in form)
    raw = '<think>x</think>```json\n{"remarks":[{"field":"place","level":"warn","text":"Уточните город ⟦P1.им⟧","suggest":"г. Иркутск"},' \
          '{"field":"nope","level":"bad","text":"Общее","suggest":"x"},{"field":"amount","level":"tip","text":"Пропишите сумму словами","suggest":"пятьдесят"}]}\n```'
    p = doc_check.parse(raw, doc, table)
    check('ответ нейросети разобран, метки людей возвращены', p[0]['text'] == 'Уточните город Петров Пётр Петрович' and p[0]['suggest'] == 'г. Иркутск')
    check('неизвестное поле становится общим, уровень по умолчанию — совет', p[1]['field'] is None and p[1]['level'] == 'tip' and p[1]['suggest'] is None)
    check('текст «Вставить» только для текстовых полей', p[2]['suggest'] is None)
    check('мусор вместо JSON не ломает проверку', doc_check.parse('не json', doc, table) == [])


async def run():
    unit()
    await db.init(':memory:')
    calls = []

    async def fake(provider, key, model, system, prompt, max_output, timeout):
        calls.append(prompt)
        return {'text': '{"remarks":[{"field":"place","level":"tip","text":"Укажите город полностью","suggest":"г. Иркутск"}]}',
                'truncated': False, 'seconds': 1, 'usage': {}}
    application = app.build_app(with_background=False)
    application['ai_docs_transport'] = fake
    server = TestServer(application)
    clients = []
    try:
        async def client():
            c = TestClient(server)
            await c.start_server()
            clients.append(c)
            return c

        async def call(c, method, path, expected=200, **kw):
            r = await c.request(method, path, **kw)
            data = await r.json(content_type=None)
            assert r.status == expected, (path, r.status, data)
            return data
        anon = await client()
        values = {'place': 'Иркутск', 'client': {'name': 'Петров Пётр Петрович'}, 'lender': {'name': 'Иванов Иван Иванович'},
                  'amount': '50000', 'due_date': '2030-01-01'}
        r = await call(anon, 'POST', f'/api/docs/item/{SLUG}/check', json={'values': values})
        check('без ключа — только правила, нейросеть не вызывалась', not r['ai'] and r['ai_state'] == 'off' and not calls)
        uid = await db.create_user('adm@test.local', auth.hash_password('Password123'), 'Адм', None, 'admin')
        await db.confirm_user(uid)
        adm = await client()
        await call(adm, 'POST', '/api/auth/login', json={'email': 'adm@test.local', 'password': 'Password123'})
        await call(adm, 'POST', '/api/admin/ai', json={'settings': {'ai_model': 'deepseek-v4-pro'}, 'key': 'rk_live_TEST0001'})
        r = await call(anon, 'POST', f'/api/docs/item/{SLUG}/check', json={'values': values})
        check('с ключом: замечание нейросети с текстом для поля', r['ai'] and r['remarks'][0]['field'] == 'place' and r['remarks'][0]['suggest'] == 'г. Иркутск')
        check('в задании нет ФИО сторон', calls and 'Петров' not in calls[-1] and 'Иванов' not in calls[-1])
        n = len(calls)
        r = await call(anon, 'POST', f'/api/docs/item/{SLUG}/check', json={'values': {'place': 'Иркутск'}})
        check('при пустых обязательных полях нейросеть не тратится', len(calls) == n and any(x['level'] == 'error' for x in r['remarks']))
        await call(anon, 'POST', '/api/docs/item/net-takogo/check', expected=404, json={'values': {}})
        check('неизвестный документ — 404', True)
    finally:
        for c in clients:
            await c.close()
        await db.close()
    print(f'Все проверки пройдены: {len(checks)}')


if __name__ == '__main__':
    asyncio.run(run())
