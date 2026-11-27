"""Снимки базы SQLite: согласованная копия через Backup API, проверка, шифрование и удаление старых.

    python deploy/backup.py                        # снимок в /data/backups, старше BACKUP_KEEP_DAYS удаляются
    python deploy/backup.py --gen-key /data/backup.key   # ключ шифрования (храните отдельно от снимков!)
    python deploy/backup.py --check ФАЙЛ           # пробное восстановление: расшифровать, проверить целостность

Если задан BACKUP_KEY_FILE, снимок шифруется (Fernet: AES-128-CBC + HMAC-SHA256) и сохраняется как .sqlite3.enc.
Без ключа восстановить зашифрованный снимок нельзя: ключ храните в другом месте, чем снимки."""
import argparse
from datetime import datetime, timezone
import os
from pathlib import Path
import sqlite3
import sys
import tempfile
import time

TABLES = ("users", "lawyers", "requests", "reviews")


def fernet(key_file):
    from cryptography.fernet import Fernet
    return Fernet(Path(key_file).read_bytes().strip())


def check(path, key_file=None) -> dict:
    """Пробное восстановление снимка во временный файл: целостность и число строк в основных таблицах."""
    path = Path(path)
    with tempfile.TemporaryDirectory() as tmp:
        plain = Path(tmp) / "restore.sqlite3"
        if path.suffix == ".enc":
            if not key_file:
                raise RuntimeError("Снимок зашифрован: укажите BACKUP_KEY_FILE или --key")
            plain.write_bytes(fernet(key_file).decrypt(path.read_bytes()))
        else:
            plain.write_bytes(path.read_bytes())
        db = sqlite3.connect(plain)
        try:
            if db.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
                raise RuntimeError(f"{path.name}: база повреждена")
            return {t: db.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0] for t in TABLES}
        finally:
            db.close()


def rotate(folder: Path, keep_days: int) -> int:
    edge = time.time() - keep_days * 86400
    old = [f for f in folder.glob("liga-*.sqlite3*") if f.stat().st_mtime < edge]
    for f in old:
        f.unlink()
    return len(old)


def snapshot(destination, key_file=None, keep_days=14) -> Path:
    target = Path(destination)
    target.mkdir(parents=True, exist_ok=True)
    os.chmod(target, 0o700)
    out = target / ("liga-" + datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ") + ".sqlite3")
    source, dest = sqlite3.connect(os.getenv("DB_PATH", "liga.sqlite3")), sqlite3.connect(out)
    try:
        source.backup(dest)
        # снимок — один файл, без журнала WAL рядом (иначе часть данных осталась бы незашифрованной)
        dest.execute("PRAGMA journal_mode=DELETE")
        if dest.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
            raise RuntimeError("Снимок не прошёл проверку целостности")
    finally:
        dest.close()
        source.close()
    if key_file:
        enc = out.with_name(out.name + ".enc")
        enc.write_bytes(fernet(key_file).encrypt(out.read_bytes()))
        out.unlink()
        out = enc
    os.chmod(out, 0o600)
    check(out, key_file)
    rotate(target, keep_days)
    return out


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--destination", default=os.getenv("BACKUP_DIR", "/data/backups"))
    p.add_argument("--key", default=os.getenv("BACKUP_KEY_FILE"))
    p.add_argument("--keep-days", type=int, default=int(os.getenv("BACKUP_KEEP_DAYS", "14")))
    p.add_argument("--gen-key", metavar="ФАЙЛ")
    p.add_argument("--check", metavar="ФАЙЛ")
    a = p.parse_args()
    if a.gen_key:
        from cryptography.fernet import Fernet
        key = Path(a.gen_key)
        if key.exists():
            sys.exit(f"{key} уже есть: старые снимки зашифрованы им, не перезаписываю")
        key.write_bytes(Fernet.generate_key())
        os.chmod(key, 0o600)
        print(f"Ключ записан в {key}. Сохраните копию вне сервера: без неё снимки не восстановить.")
    elif a.check:
        print(check(a.check, a.key))
    else:
        print(snapshot(a.destination, a.key, max(1, a.keep_days)))


if __name__ == "__main__":
    main()
