"""Liga integration API v1: device flow and local-case links, no case materials."""
import base64
import hashlib
import json
import secrets
import uuid
from datetime import datetime, timezone

from aiohttp import web

import auth
import db
from config import config

routes = web.RouteTableDef()
CLIENT_ID = 'ud-master-desktop'
OAUTH_PATHS = {'/api/v1/devices/authorize', '/api/v1/devices/token'}


class Error(Exception):
    def __init__(self, code, message, status=400, **extra):
        self.code, self.message, self.status, self.extra = code, message, status, extra


def fail(code, message, status=400, **extra):
    raise Error(code, message, status, **extra)


def digest(value):
    return hashlib.sha256(value.encode()).hexdigest()


def ident():
    return str(uuid.uuid4())


def iso(ts):
    return datetime.fromtimestamp(ts, timezone.utc).isoformat().replace('+00:00', 'Z') if ts else None


def reply(data, status=200):
    return web.json_response(data, status=status, headers={'Cache-Control': 'no-store', 'Pragma': 'no-cache'})


@web.middleware
async def middleware(request, handler):
    if not request.path.startswith('/api/v1/'):
        return await handler(request)
    try:
        return await handler(request)
    except Error as e:
        if request.path in OAUTH_PATHS:
            # OAuth error_description is ASCII; UI translates codes.
            response = reply({'error': e.code}, e.status)
        else:
            response = reply({'error': {'code': e.code, 'message': e.message, **e.extra}}, e.status)
        if e.status == 429:
            response.headers['Retry-After'] = '60'
        if e.status == 401:
            response.headers['WWW-Authenticate'] = 'Bearer'
        return response
    except auth.ApiError as e:
        return reply({'error': {'code': 'unauthorized' if e.status == 401 else 'invalid',
                                 'message': e.message}}, e.status)


def limited(key, count, window):
    if not auth.limits.allow(key, count, window):
        fail('rate_limited', 'Слишком много запросов. Повторите позже.', 429)


def bounded(value, maximum, field, required=False):
    if not isinstance(value, str) or len(value) > maximum or (required and not value.strip()):
        fail('invalid', f'Неверное поле {field}.', 422)
    return value.strip()


async def json_body(request):
    return await auth.body(request)


async def form(request):
    if request.content_type != 'application/x-www-form-urlencoded':
        fail('invalid_request', 'Use form encoding')
    data = await request.post()
    if any(len(data.getall(k)) != 1 for k in data):
        fail('invalid_request', 'Duplicate parameter')
    if data.get('client_id') != CLIENT_ID:
        fail('invalid_client', 'Unknown client')
    return data


async def lawyer_user(request):
    user = auth.require_login(request)
    lawyer = await db.lawyer_by_user(user['id'])
    if not lawyer or lawyer['moderation'] != 'approved':
        fail('not_eligible', 'Подключение доступно юристам и адвокатам с проверенной анкетой.', 403)
    return user, lawyer


async def workspace(user_id):
    row = await db.one('SELECT * FROM workspaces WHERE user_id=?', (user_id,))
    if not row:
        await db.execute('INSERT OR IGNORE INTO workspaces VALUES(?,?,?)', (ident(), user_id, db.now()))
        row = await db.one('SELECT * FROM workspaces WHERE user_id=?', (user_id,))
    return row['id']


async def audit(user_id, device_id, action):
    await db.execute('INSERT INTO integration_audit(user_id,device_id,action,created_at) VALUES(?,?,?,?)',
                     (user_id, device_id, action, db.now()))


async def tokens(device):
    access, refresh = secrets.token_urlsafe(32), secrets.token_urlsafe(48)
    for value, kind, ttl in ((access, 'access', 3600), (refresh, 'refresh', 30*86400)):
        await db.execute('INSERT INTO device_tokens(hash,device_id,kind,expires_at) VALUES(?,?,?,?)',
                         (digest(value), device['id'], kind, db.now()+ttl))
    return {'access_token': access, 'refresh_token': refresh, 'token_type': 'Bearer', 'expires_in': 3600,
            'refresh_expires_in': 30*86400, 'scope': 'requests:read requests:write cases:link',
            'device_id': device['id'], 'workspace_id': device['workspace_id']}


@routes.post('/api/v1/devices/authorize')
async def authorize(request):
    limited('device-start:'+auth.client_ip(request), 15, 3600)
    b = await form(request)
    name = bounded(b.get('device_name', ''), 100, 'device_name', True)
    version = bounded(b.get('app_version', ''), 30, 'app_version', True)
    scope = b.get('scope', 'requests:read requests:write cases:link')
    if set(scope.split()) != {'requests:read', 'requests:write', 'cases:link'}:
        fail('invalid_scope', 'Invalid scope')
    code = secrets.token_urlsafe(40)
    alphabet = 'BCDFGHJKLMNPQRSTVWXYZ23456789'
    user_code = ''.join(secrets.choice(alphabet) for _ in range(8))
    async with db.transaction():
        await db.execute('DELETE FROM device_grants WHERE expires_at<?', (db.now(),))
        await db.execute('INSERT INTO device_grants(code_hash,user_code,client_id,device_name,app_version,expires_at) VALUES(?,?,?,?,?,?)',
                         (digest(code), user_code, CLIENT_ID, name, version, db.now()+600))
    return reply({'device_code': code, 'user_code': user_code[:4]+'-'+user_code[4:],
                  'verification_uri': config.site_url+'/#/devices', 'interval': 5, 'expires_in': 600})


@routes.post('/api/v1/devices/token')
async def token(request):
    b = await form(request)
    limited('device-token:'+auth.client_ip(request), 120, 60)
    result, error = None, None
    async with db.transaction():
        if b.get('grant_type') == 'refresh_token':
            row = await db.one("SELECT * FROM device_tokens WHERE hash=? AND kind='refresh'", (digest(b.get('refresh_token', '')),))
            if not row or row['expires_at'] <= db.now():
                fail('invalid_grant', 'Invalid refresh token')
            device = await db.one('SELECT * FROM devices WHERE id=?', (row['device_id'],))
            user = await db.user_by_id(device['user_id'])
            if device['revoked_at'] or not user or user['blocked']:
                fail('invalid_grant', 'Device revoked')
            if row['used_at']:
                # Consumed refresh token reuse revokes the device; commit before error.
                await db.execute('UPDATE devices SET revoked_at=? WHERE id=?', (db.now(), device['id']))
                await audit(device['user_id'], device['id'], 'refresh_reuse_revoked')
                error = 'invalid_grant'
            else:
                await db.execute('UPDATE device_tokens SET used_at=? WHERE hash=?', (db.now(), row['hash']))
                result = await tokens(device)
        elif b.get('grant_type') == 'urn:ietf:params:oauth:grant-type:device_code':
            row = await db.one('SELECT * FROM device_grants WHERE code_hash=?', (digest(b.get('device_code', '')),))
            if not row or row['expires_at'] <= db.now():
                fail('expired_token', 'Device code expired')
            if row['status'] == 'denied':
                fail('access_denied', 'User denied request')
            if row['status'] == 'consumed':
                fail('invalid_grant', 'Code already consumed')
            if row['last_poll'] and db.now()-row['last_poll'] < row['poll_interval']:
                await db.execute('UPDATE device_grants SET poll_interval=poll_interval+5,last_poll=? WHERE code_hash=?', (db.now(), row['code_hash']))
                error = 'slow_down'
            else:
                await db.execute('UPDATE device_grants SET last_poll=? WHERE code_hash=?', (db.now(), row['code_hash']))
                if row['status'] == 'pending':
                    error = 'authorization_pending'
                else:
                    user = await db.user_by_id(row['user_id'])
                    lw = await db.lawyer_by_user(row['user_id'])
                    if not user or user['blocked'] or not user['confirmed_at'] or not lw or lw['moderation'] != 'approved':
                        fail('access_denied', 'Account no longer eligible')
                    wid, did = await workspace(user['id']), ident()
                    await db.execute('INSERT INTO devices(id,user_id,workspace_id,name,app_version,created_at) VALUES(?,?,?,?,?,?)',
                                     (did,user['id'],wid,row['device_name'],row['app_version'],db.now()))
                    await db.execute("UPDATE device_grants SET status='consumed' WHERE code_hash=?", (row['code_hash'],))
                    device = await db.one('SELECT * FROM devices WHERE id=?', (did,))
                    result = await tokens(device)
                    await audit(user['id'], did, 'device_connected')
        elif b.get('grant_type') == 'password':
            # Вход программы почтой и паролем от сайта (ЛИГА Практика 1.8.1+), без кода на странице «Устройства».
            # Ограничения те же, что у входа на сайт; пароль не хранится в программе.
            email = auth.clean_email(b.get('username', '')) or ''
            limited('login-ip:'+auth.client_ip(request), 30, 900)
            limited('login:'+email, 10, 900)
            name = bounded(b.get('device_name', ''), 100, 'device_name', True)
            version = bounded(b.get('app_version', ''), 30, 'app_version', True)
            user = await db.user_by_email(email)
            if not user or not auth.check_password(b.get('password', ''), user['pass_hash']):
                fail('invalid_grant', 'Wrong email or password')
            lw = await db.lawyer_by_user(user['id'])
            if user['blocked']:
                fail('account_blocked', 'Account blocked', 403)
            if not user['confirmed_at']:
                fail('unconfirmed', 'Email not confirmed', 403)
            if not lw:
                fail('not_lawyer', 'Not a lawyer account', 403)
            if lw['moderation'] != 'approved':
                fail('not_eligible', 'Profile not approved', 403)
            if user['totp_secret']:
                # Со вторым фактором программа подключается кодом со страницы «Устройства» (вход на сайт — с кодом)
                import security
                if not b.get('totp'):
                    fail('totp_required', 'Two-factor code required: connect with a code from the Devices page', 403)
                if not await security.check_code(user, b.get('totp')):
                    fail('invalid_grant', 'Wrong two-factor code')
            wid, did = await workspace(user['id']), ident()
            await db.execute('INSERT INTO devices(id,user_id,workspace_id,name,app_version,created_at) VALUES(?,?,?,?,?,?)',
                             (did, user['id'], wid, name, version, db.now()))
            device = await db.one('SELECT * FROM devices WHERE id=?', (did,))
            result = await tokens(device)
            await audit(user['id'], did, 'device_connected_password')
        else:
            fail('unsupported_grant_type', 'Unsupported grant')
    if error:
        fail(error, error)
    return reply(result)


@routes.get('/api/v1/browser/devices')
async def browser_devices(request):
    user = auth.require_login(request)
    rows = await db.all_('SELECT id,name,app_version,created_at,last_seen,revoked_at FROM devices WHERE user_id=? ORDER BY created_at DESC', (user['id'],))
    return reply({'items': [dict(r) for r in rows]})


@routes.post('/api/v1/browser/devices/inspect')
async def inspect_grant(request):
    user, _ = await lawyer_user(request)
    limited('code-inspect:'+str(user['id']), 10, 600)
    b = await json_body(request)
    code = bounded(b.get('user_code', ''), 20, 'user_code').replace('-', '').replace(' ', '').upper()
    row = await db.one("SELECT * FROM device_grants WHERE user_code=? AND status='pending' AND expires_at>?", (code, db.now()))
    if not row:
        fail('not_found', 'Код не найден или истёк.', 404)
    return reply({'user_code': code, 'device_name': row['device_name'], 'app_version': row['app_version'], 'expires_at': iso(row['expires_at'])})


@routes.post('/api/v1/browser/devices/confirm')
async def confirm_grant(request):
    user, _ = await lawyer_user(request)
    limited('code-confirm:'+str(user['id']), 10, 600)
    b = await json_body(request)
    code = bounded(b.get('user_code', ''), 20, 'user_code').replace('-', '').replace(' ', '').upper()
    if b.get('decision') not in ('approve', 'deny'):
        fail('invalid', 'Выберите подтверждение или отказ.', 422)
    async with db.transaction():
        changed = await db.execute("UPDATE device_grants SET status=?,user_id=? WHERE user_code=? AND status='pending' AND expires_at>?",
                                  ('approved' if b['decision']=='approve' else 'denied', user['id'], code, db.now()))
        if not changed:
            fail('not_found', 'Код не найден или уже использован.', 404)
        await audit(user['id'], None, 'device_grant_'+b['decision'])
    return reply({'ok': True})


@routes.post('/api/v1/browser/devices/{id}/revoke')
async def revoke(request):
    user = auth.require_login(request)
    async with db.transaction():
        row = await db.one('SELECT * FROM devices WHERE id=? AND user_id=?', (request.match_info['id'],user['id']))
        if not row:
            fail('not_found','Устройство не найдено.',404)
        await db.execute('UPDATE devices SET revoked_at=COALESCE(revoked_at,?) WHERE id=?', (db.now(),row['id']))
        await audit(user['id'],row['id'],'device_revoked')
    return reply({'ok': True})


async def principal(request):
    header = request.headers.get('Authorization', '')
    if not header.startswith('Bearer ') or len(header) > 1024:
        fail('unauthorized', 'Нужен токен устройства.', 401)
    row = await db.one("SELECT * FROM device_tokens WHERE hash=? AND kind='access'", (digest(header[7:]),))
    if not row:
        fail('unauthorized', 'Неверный токен.', 401)
    device = await db.one('SELECT * FROM devices WHERE id=?', (row['device_id'],))
    if device['revoked_at']:
        fail('device_revoked', 'Устройство отключено.', 401)
    if row['expires_at'] <= db.now():
        fail('token_expired', 'Обновите токен.', 401)
    user = await db.user_by_id(device['user_id'])
    lawyer = await db.lawyer_by_user(device['user_id'])
    if not user or user['blocked'] or not user['confirmed_at']:
        fail('device_revoked', 'Доступ аккаунта закрыт.', 401)
    if not lawyer or lawyer['moderation'] != 'approved':
        fail('not_eligible', 'Анкета не одобрена.', 403)
    limited('device-api:'+device['id'], 180, 60)
    if not device['last_seen'] or device['last_seen'] < db.now()-60:
        await db.execute('UPDATE devices SET last_seen=? WHERE id=?', (db.now(),device['id']))
    return device, lawyer


@routes.get('/api/v1/me')
async def me(request):
    device, lw = await principal(request)
    sub = await db.one('SELECT * FROM subscriptions WHERE user_id=?', (device['user_id'],))
    active = bool(sub and sub['plan']=='pro' and sub['until_at'] and sub['until_at'] > db.now())
    data = {'lawyer': {'id': str(lw['id']), 'name': lw['full_name']}, 'workspace_id': device['workspace_id'],
            'device_id': device['id'], 'subscription': {'plan': 'pro' if active else 'free',
            'until': iso(sub['until_at']) if sub else None}, 'api_version': '0.2.0',
            'capabilities': ['requests:read','requests:write','cases:link'], 'case_materials_sync': False}
    import entitlements
    data['offline_entitlement'] = entitlements.issue(device, sub) if active else None
    return reply(data)


def payload(s):
    accepted = s['status'] in ('accepted','arrived','done') and s.get('accepted_at') is not None
    return {'id': s['public_id'], 'revision': s['revision'], 'kind': s['kind'], 'status': s['status'],
            'lawyer_id': str(s['lawyer_id']) if s['lawyer_id'] else None,
            'created_at': iso(s['created_at']), 'accepted_at': iso(s['accepted_at']),
            'arrived_at': iso(s['arrived_at']), 'done_at': iso(s['done_at']),
            'summary': s['text'] or '', 'situation': s['situation'], 'for_whom': s['for_whom'],
            'applicant': {'account_id': str(s['client_user_id']) if s['client_user_id'] else None,
                          'name': s['contact_name'] if accepted else None,
                          'phone': s['phone'] if accepted else None, 'email': s.get('email') if accepted else None},
            'location': {'lat': s['lat'], 'lon': s['lon'], 'address': s['address'], 'updated_at': iso(s['moved_at'])},
            'case_id': s.get('case_id'), 'escalated': bool(s['escalated'])}


async def current(row):
    event = await db.one('SELECT snapshot FROM request_events WHERE request_id=? ORDER BY seq DESC LIMIT 1', (row['id'],))
    return payload(json.loads(event['snapshot']))


def encode_cursor(seq):
    return base64.urlsafe_b64encode(f'liga1:{seq}'.encode()).decode().rstrip('=')


def decode_cursor(value):
    if not value:
        return 0
    try:
        if len(value)>100:
            raise ValueError()
        prefix, n = base64.urlsafe_b64decode(value+'='*(-len(value)%4)).decode().split(':')
        if prefix != 'liga1' or int(n)<0:
            raise ValueError()
        return int(n)
    except (ValueError, UnicodeError):
        fail('invalid', 'Некорректный курсор.', 422)


@routes.get('/api/v1/requests')
async def requests_list(request):
    _, lw = await principal(request)
    seq = decode_cursor(request.query.get('cursor',''))
    try:
        size = max(1,min(100,int(request.query.get('limit','50'))))
    except ValueError:
        fail('invalid', 'Неверный limit.',422)
    # Full ordered journal (not only active requests). Current ownership is rechecked.
    rows = await db.all_('SELECT e.* FROM request_events e JOIN requests q ON q.id=e.request_id WHERE e.lawyer_id=? AND q.lawyer_id=? AND e.seq>? ORDER BY e.seq LIMIT ?',
                         (lw['id'],lw['id'],seq,size+1))
    page = rows[:size]
    return reply({'items': [payload(json.loads(r['snapshot'])) for r in page],
                  'next_cursor': encode_cursor(page[-1]['seq'] if page else seq), 'has_more': len(rows)>size})


@routes.get('/api/v1/offers')
async def offers(request):
    _, lw = await principal(request)
    if lw['status'] != 'advocate' or not lw['on_duty']:  # SOS (задержание, обыск) — только адвокатам: защитник по УПК
        return reply({'items': [], 'on_duty': False})
    rows = await db.open_emergencies()
    return reply({'items': [await current(r) for r in rows], 'on_duty': True,
                  'notice': 'Очередь предложений, не журнал синхронизации. До 50 последних заявок.'})


async def owned(public_id, lw):
    row = await db.one('SELECT * FROM requests WHERE public_id=? AND lawyer_id=?', (public_id,lw['id']))
    if not row:
        fail('not_found', 'Заявка не найдена.',404)
    return row


@routes.get('/api/v1/requests/{id}')
async def get_request(request):
    _, lw = await principal(request)
    return reply(await current(await owned(request.match_info['id'],lw)))


@routes.get('/api/v1/requests/{id}/events')
async def history(request):
    _, lw = await principal(request)
    row = await owned(request.match_info['id'],lw)
    seq = decode_cursor(request.query.get('cursor',''))
    rows = await db.all_('SELECT seq,revision,status,server_time,client_time FROM request_events WHERE request_id=? AND seq>? ORDER BY seq LIMIT 101', (row['id'],seq))
    page = rows[:100]
    return reply({'items': [dict(r) for r in page], 'next_cursor': encode_cursor(page[-1]['seq'] if page else seq), 'has_more': len(rows)>100})


def valid_uuid(value, field):
    try:
        return str(uuid.UUID(value))
    except (ValueError, TypeError, AttributeError):
        fail('invalid', f'{field} должен быть UUID.',422)


@routes.post('/api/v1/requests/{id}/{action:accept|case|events}')
async def mutate(request):
    b = await json_body(request)
    operation_id = valid_uuid(b.get('operation_id'), 'operation_id')
    action = request.match_info['action']
    permitted = {'accept': {'operation_id','expected_revision'}, 'case': {'operation_id','case_id'},
                 'events': {'operation_id','status','client_time','expected_revision'}}[action]
    if set(b)-permitted:
        fail('invalid', 'Запрос содержит неподдерживаемые поля.',422)
    fingerprint = digest(request.path+'\n'+json.dumps(b,sort_keys=True,separators=(',',':'),ensure_ascii=False))
    async with db.transaction():
        device, lw = await principal(request)
        row = await db.one('SELECT * FROM requests WHERE public_id=?', (request.match_info['id'],))
        # An unassigned new SOS is visible only while on duty. Other requests remain private.
        offered = row and row['kind']=='emergency' and row['status']=='new' and row['lawyer_id'] is None and lw['on_duty'] and lw['status'] == 'advocate'
        if not row or (row['lawyer_id'] != lw['id'] and not (action=='accept' and offered)):
            fail('not_found', 'Заявка не найдена.',404)
        previous = await db.one('SELECT * FROM integration_operations WHERE workspace_id=? AND operation_id=?', (device['workspace_id'],operation_id))
        if previous:
            if previous['fingerprint'] != fingerprint:
                fail('operation_mismatch', 'С этим operation_id уже отправлено другое действие.',409)
            return reply(json.loads(previous['response']),previous['http_status'])
        if action in ('accept','events'):
            if type(b.get('expected_revision')) is not int:
                fail('invalid', 'Нужна expected_revision.',422)
            if b['expected_revision'] != row['revision']:
                fail('conflict','Заявка изменилась. Получите текущую версию.',409,current_revision=row['revision'])
        if action == 'accept':
            if not await db.accept_request(row['id'],lw['id']):
                fail('already_taken','Заявка уже принята или закрыта.',409)
        elif action == 'case':
            case_id = valid_uuid(b.get('case_id'),'case_id')
            if row['status'] not in ('accepted','arrived','done') or not row['accepted_at']:
                fail('bad_transition','Сначала примите заявку.',422)
            link = await db.one('SELECT * FROM case_links WHERE request_id=?', (row['id'],))
            if link and (link['case_id'] != case_id or link['workspace_id'] != device['workspace_id']):
                fail('already_linked','Заявка уже связана с другим делом.',409)
            if not link:
                await db.execute('INSERT INTO case_links VALUES(?,?,?,?)', (row['id'],device['workspace_id'],case_id,db.now()))
        else:
            status = b.get('status')
            allowed = {'arrived': ('accepted',), 'done': ('accepted','arrived')}
            if status not in allowed or (status=='arrived' and row['kind']!='emergency'):
                fail('bad_transition','Для программы доступны arrived (SOS) и done.',422)
            client_time = b.get('client_time')
            if client_time is not None:
                try:
                    dt = datetime.fromisoformat(client_time.replace('Z','+00:00'))
                    if not dt.tzinfo:
                        raise ValueError()
                except (ValueError,TypeError,AttributeError):
                    fail('invalid','client_time должен содержать дату и часовой пояс.',422)
            if not await db.set_status(row['id'],status,allowed[status]):
                fail('bad_transition','Недопустимый переход.',422)
        latest = await db.request(row['id'])
        # For a no-op repeat link, don't overwrite the provenance of an earlier event.
        if latest['revision'] != row['revision']:
            await db.execute('UPDATE request_events SET operation_id=?,actor_device_id=?,client_time=? WHERE request_id=? AND revision=?',
                             (operation_id,device['id'],b.get('client_time'),row['id'],latest['revision']))
        result = {'request': await current(latest)}
        await db.execute('INSERT INTO integration_operations VALUES(?,?,?,?,?,?)',
                         (device['workspace_id'],operation_id,fingerprint,json.dumps(result,ensure_ascii=False),200,db.now()))
        await audit(device['user_id'],device['id'],'request_'+action)
    # Notifications are best effort; the durable request journal is the delivery mechanism.
    if action=='accept' or (action=='events' and b.get('status')=='done'):
        import push
        if latest['client_user_id']:
            push.later([latest['client_user_id']], 'Статус обращения обновлён',
                       'Откройте «Мои обращения», чтобы посмотреть изменения.',url='/#/me',tag=f"my-{latest['id']}")
    return reply(result)
