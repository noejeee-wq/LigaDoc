"""Additive website migration: public profiles, photos and moderated community."""


async def migrate(conn):
    columns = {r[1] for r in await (await conn.execute('PRAGMA table_info(lawyers)')).fetchall()}
    if 'profile_json' not in columns:
        await conn.execute("ALTER TABLE lawyers ADD COLUMN profile_json TEXT NOT NULL DEFAULT '{}'")
    if 'photo_revision' not in columns:
        await conn.execute('ALTER TABLE lawyers ADD COLUMN photo_revision INTEGER NOT NULL DEFAULT 0')
    await conn.executescript('''
    CREATE TABLE IF NOT EXISTS lawyer_photos (
        lawyer_id INTEGER PRIMARY KEY REFERENCES lawyers(id) ON DELETE CASCADE,
        content BLOB NOT NULL, updated_at INTEGER NOT NULL
    );
    CREATE TABLE IF NOT EXISTS community_posts (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        author_id INTEGER NOT NULL REFERENCES users(id),
        kind TEXT NOT NULL CHECK(kind IN ('question','article')),
        title TEXT NOT NULL, body TEXT NOT NULL, category TEXT NOT NULL,
        city TEXT NOT NULL DEFAULT '',
        status TEXT NOT NULL DEFAULT 'pending' CHECK(status IN ('pending','published','hidden')),
        created_at INTEGER NOT NULL
    );
    CREATE TABLE IF NOT EXISTS community_answers (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        post_id INTEGER NOT NULL REFERENCES community_posts(id),
        lawyer_id INTEGER NOT NULL REFERENCES lawyers(id),
        body TEXT NOT NULL,
        status TEXT NOT NULL DEFAULT 'pending' CHECK(status IN ('pending','published','hidden')),
        created_at INTEGER NOT NULL
    );
    CREATE INDEX IF NOT EXISTS ix_community_list ON community_posts(kind,status,id);
    CREATE INDEX IF NOT EXISTS ix_community_answers ON community_answers(post_id,status,id);
    CREATE TABLE IF NOT EXISTS ai_daily_usage (
        user_id INTEGER NOT NULL REFERENCES users(id), day TEXT NOT NULL,
        attempts INTEGER NOT NULL DEFAULT 0,
        PRIMARY KEY(user_id,day)
    );
    ''')
    await conn.execute("INSERT OR IGNORE INTO schema_migrations(version,applied_at) VALUES(2,strftime('%s','now'))")
    await conn.commit()
