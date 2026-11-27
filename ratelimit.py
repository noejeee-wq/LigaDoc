"""Счётчики ограничений частоты переживают перезапуск сайта (с 0.15.0).

Сами ограничения по-прежнему считает auth.RateLimit в памяти: это быстро и не требует ожидания базы
в каждом запросе. Раз в минуту и при остановке счётчики сохраняются в SQLite, при запуске — загружаются.
Сайт работает одним процессом (см. deploy/DEPLOY.md), поэтому общей памяти между копиями не нужно."""
import json
import time

import auth
import db

KEEP = 24 * 3600  # самое длинное окно ограничений — сутки


async def migrate(conn):
    await conn.execute("CREATE TABLE IF NOT EXISTS rate_limits(key TEXT PRIMARY KEY, hits TEXT NOT NULL, updated_at INTEGER NOT NULL)")
    await conn.commit()


async def save() -> int:
    now = time.time()
    rows = []
    for key, q in list(auth.limits.hits.items()):
        hits = [round(t, 3) for t in q if now - t < KEEP]
        if hits:
            rows.append((key, json.dumps(hits), int(now)))
        else:
            auth.limits.hits.pop(key, None)
    async with db.transaction():
        await db.execute("DELETE FROM rate_limits")
        for row in rows:
            await db.execute("INSERT INTO rate_limits(key, hits, updated_at) VALUES(?,?,?)", row)
    return len(rows)


async def load() -> int:
    now = time.time()
    n = 0
    for r in await db.all_("SELECT key, hits FROM rate_limits"):
        try:
            hits = [t for t in json.loads(r["hits"]) if now - t < KEEP]
        except (ValueError, TypeError):
            continue
        # Счётчик, который уже есть в памяти, свежее сохранённого. Одинаковые отметки — это разные
        # попытки в одну долю секунды, поэтому их не схлопываем
        q = auth.limits.hits[r["key"]]
        if not q:
            q.extend(sorted(hits))
            n += 1
    return n
