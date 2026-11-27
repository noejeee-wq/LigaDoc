"""Versioned additive migration; request journal also covers legacy browser writes."""
import uuid

SCHEMA = """
CREATE TABLE IF NOT EXISTS schema_migrations(version INTEGER PRIMARY KEY, applied_at INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS workspaces(
 id TEXT PRIMARY KEY, user_id INTEGER UNIQUE NOT NULL REFERENCES users(id), created_at INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS device_grants(
 code_hash TEXT PRIMARY KEY, user_code TEXT UNIQUE NOT NULL, client_id TEXT NOT NULL,
 device_name TEXT NOT NULL, app_version TEXT NOT NULL, expires_at INTEGER NOT NULL,
 poll_interval INTEGER NOT NULL DEFAULT 5, last_poll INTEGER NOT NULL DEFAULT 0,
 status TEXT NOT NULL DEFAULT 'pending', user_id INTEGER REFERENCES users(id));
CREATE TABLE IF NOT EXISTS devices(
 id TEXT PRIMARY KEY, user_id INTEGER NOT NULL REFERENCES users(id), workspace_id TEXT NOT NULL REFERENCES workspaces(id),
 name TEXT NOT NULL, app_version TEXT NOT NULL, created_at INTEGER NOT NULL, last_seen INTEGER,
 revoked_at INTEGER);
CREATE TABLE IF NOT EXISTS device_tokens(
 hash TEXT PRIMARY KEY, device_id TEXT NOT NULL REFERENCES devices(id), kind TEXT NOT NULL,
 expires_at INTEGER NOT NULL, used_at INTEGER);
CREATE INDEX IF NOT EXISTS ix_device_tokens_device ON device_tokens(device_id);
CREATE TABLE IF NOT EXISTS subscriptions(
 user_id INTEGER PRIMARY KEY REFERENCES users(id), plan TEXT NOT NULL DEFAULT 'free', until_at INTEGER);
CREATE TABLE IF NOT EXISTS request_events(
 seq INTEGER PRIMARY KEY AUTOINCREMENT, request_id INTEGER NOT NULL REFERENCES requests(id),
 revision INTEGER NOT NULL, lawyer_id INTEGER, status TEXT NOT NULL, server_time INTEGER NOT NULL,
 snapshot TEXT NOT NULL, operation_id TEXT, actor_device_id TEXT, client_time TEXT,
 UNIQUE(request_id, revision));
CREATE INDEX IF NOT EXISTS ix_events_owner ON request_events(lawyer_id, seq);
CREATE TABLE IF NOT EXISTS case_links(
 request_id INTEGER PRIMARY KEY REFERENCES requests(id), workspace_id TEXT NOT NULL REFERENCES workspaces(id),
 case_id TEXT NOT NULL, created_at INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS integration_operations(
 workspace_id TEXT NOT NULL REFERENCES workspaces(id), operation_id TEXT NOT NULL,
 fingerprint TEXT NOT NULL, response TEXT NOT NULL, http_status INTEGER NOT NULL, created_at INTEGER NOT NULL,
 PRIMARY KEY(workspace_id, operation_id));
CREATE TABLE IF NOT EXISTS integration_audit(
 id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER, device_id TEXT, action TEXT NOT NULL,
 created_at INTEGER NOT NULL);
"""


def snapshot():
    # Stored snapshot makes cursor pagination stable even during concurrent edits.
    fields = ['id', 'public_id', 'revision', 'kind', 'status', 'lawyer_id', 'client_user_id',
              'situation', 'for_whom', 'lat', 'lon', 'address', 'moved_at', 'contact_name',
              'phone', 'text', 'escalated', 'created_at', 'accepted_at', 'arrived_at', 'done_at']
    pairs = ','.join(f"'{f}',q.{f}" for f in fields)
    return f"""SELECT q.id,q.revision,q.lawyer_id,q.status,CAST(strftime('%s','now') AS INTEGER),
        json_object({pairs},'case_id',(SELECT case_id FROM case_links WHERE request_id=q.id),
        'email',(SELECT email FROM users WHERE id=q.client_user_id)) FROM requests q WHERE q.id=NEW.id"""


async def migrate(conn):
    await conn.executescript(SCHEMA)
    cols = [r['name'] for r in await (await conn.execute('PRAGMA table_info(requests)')).fetchall()]
    if 'public_id' not in cols:
        await conn.execute('ALTER TABLE requests ADD COLUMN public_id TEXT')
    if 'revision' not in cols:
        await conn.execute('ALTER TABLE requests ADD COLUMN revision INTEGER NOT NULL DEFAULT 0')
    rows = await (await conn.execute('SELECT id FROM requests WHERE public_id IS NULL')).fetchall()
    for row in rows:
        await conn.execute('UPDATE requests SET public_id=?,revision=1 WHERE id=?', (str(uuid.uuid4()), row['id']))
    await conn.execute('CREATE UNIQUE INDEX IF NOT EXISTS ix_request_public ON requests(public_id)')
    # Existing records are included in the initial journal once.
    sql = snapshot().replace('q.id=NEW.id', 'q.id=?')
    for row in await (await conn.execute('SELECT id FROM requests q WHERE NOT EXISTS(SELECT 1 FROM request_events e WHERE e.request_id=q.id)')).fetchall():
        await conn.execute('INSERT INTO request_events(request_id,revision,lawyer_id,status,server_time,snapshot) '+sql, (row['id'],))
    await conn.commit()
    guid = "lower(hex(randomblob(4))||'-'||hex(randomblob(2))||'-4'||substr(hex(randomblob(2)),2)||'-a'||substr(hex(randomblob(2)),2)||'-'||hex(randomblob(6)))"
    journal = 'INSERT INTO request_events(request_id,revision,lawyer_id,status,server_time,snapshot) '+snapshot()+';'
    await conn.executescript(f"""
    CREATE TRIGGER IF NOT EXISTS request_insert_journal AFTER INSERT ON requests BEGIN
      UPDATE requests SET public_id=COALESCE(NEW.public_id,{guid}), revision=1 WHERE id=NEW.id;
      {journal}
    END;
    CREATE TRIGGER IF NOT EXISTS request_update_journal
    AFTER UPDATE OF status,lawyer_id,lat,lon,address,moved_at,escalated,phone,contact_name,text,created_at,accepted_at,arrived_at,done_at ON requests BEGIN
      UPDATE requests SET revision=OLD.revision+1 WHERE id=NEW.id;
      {journal}
    END;
    CREATE TRIGGER IF NOT EXISTS case_link_journal AFTER INSERT ON case_links BEGIN
      UPDATE requests SET moved_at=moved_at WHERE id=NEW.request_id;
    END;
    INSERT OR IGNORE INTO schema_migrations VALUES(1,CAST(strftime('%s','now') AS INTEGER));
    """)
    await conn.commit()
