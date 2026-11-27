"""Служебные команды.

    python manage.py create-admin почта@пример.рф        # создать администратора (пароль спросит)
    python manage.py set-password почта@пример.рф        # сменить пароль любому пользователю
    python manage.py seed-demo                           # тестовые входы: admin@metida.local, klient@metida.local
    python manage.py stats                               # сводка по базе
    python manage.py test-mail почта@пример.рф           # проверить, что письма уходят
"""

import argparse
import asyncio
import getpass
import sys

import auth
import db
from config import config


async def ask_password() -> str:
    while True:
        p1 = getpass.getpass("Пароль (от 8 символов, буквы и цифры): ")
        problem = auth.password_problem(p1)
        if problem:
            print(problem)
            continue
        if getpass.getpass("Ещё раз: ") != p1:
            print("Пароли не совпали.")
            continue
        return p1


async def create_admin(email: str, password: str | None) -> None:
    email = auth.clean_email(email)
    if not email:
        sys.exit("Проверьте адрес почты.")
    password = password or await ask_password()
    u = await db.user_by_email(email)
    if u:
        await db.execute("UPDATE users SET role='admin', blocked=0 WHERE id=?", (u["id"],))
        await db.set_password(u["id"], auth.hash_password(password))
        uid = u["id"]
    else:
        uid = await db.create_user(email, auth.hash_password(password), "Администратор", None, "admin")
    await db.confirm_user(uid)
    print(f"Администратор {email} готов. Вход: {config.site_url}/login")


async def set_password(email: str, password: str | None) -> None:
    u = await db.user_by_email(auth.clean_email(email) or "")
    if not u:
        sys.exit("Пользователь не найден.")
    await db.set_password(u["id"], auth.hash_password(password or await ask_password()))
    await db.drop_tokens(u["id"], "session")
    print("Пароль изменён.")


# Тестовые входы для учебного стенда: администратор и клиент
TEST_ACCOUNTS = [
    ("admin@metida.local", "test-admin-1", "Администратор", "admin"),
    ("klient@metida.local", "test-klient-1", "Петров Иван Сергеевич", "client"),
]


async def seed_demo() -> None:
    for email, password, name, role in TEST_ACCOUNTS:
        u = await db.user_by_email(email)
        if u:
            await db.set_password(u["id"], auth.hash_password(password))
            uid = u["id"]
        else:
            uid = await db.create_user(email, auth.hash_password(password), name, None, role)
        await db.confirm_user(uid)
    print("Тестовые входы: " + "; ".join(f"{e} / {p}" for e, p, _, _ in TEST_ACCOUNTS))


async def test_mail(to: str) -> None:
    import mailer
    if not config.smtp_host:
        sys.exit("Почта не настроена: в файле .env пустой SMTP_HOST.")
    ok = await mailer.send(to, ("Проверка почты сайта «Лига-Документы»", "Если вы читаете это письмо, почта сайта настроена правильно."))
    if not ok:
        row = await db.one("SELECT error FROM outbox ORDER BY id DESC LIMIT 1")
        sys.exit("Письмо не ушло: " + (row["error"] if row else "неизвестная ошибка"))
    print(f"Письмо отправлено на {to}. Проверьте почту, в том числе папку «Спам».")


async def main():
    p = argparse.ArgumentParser(description="Служебные команды сайта «Лига-Документы»")
    sub = p.add_subparsers(dest="cmd", required=True)
    a = sub.add_parser("create-admin")
    a.add_argument("email")
    a.add_argument("--password", help="без этого параметра пароль спросят")
    s = sub.add_parser("set-password")
    s.add_argument("email")
    s.add_argument("--password")
    sub.add_parser("seed-demo")
    sub.add_parser("stats")
    m = sub.add_parser("test-mail")
    m.add_argument("email")
    args = p.parse_args()
    await db.init(config.db_path)
    try:
        if args.cmd == "create-admin":
            await create_admin(args.email, args.password)
        elif args.cmd == "set-password":
            await set_password(args.email, args.password)
        elif args.cmd == "seed-demo":
            await seed_demo()
        elif args.cmd == "test-mail":
            await test_mail(args.email)
        else:
            print({"users": (await db.one("SELECT COUNT(*) c FROM users"))["c"],
                   "orders": (await db.one("SELECT COUNT(*) c FROM doc_orders WHERE status='paid'"))["c"]})
    finally:
        await db.close()


if __name__ == "__main__":
    asyncio.run(main())
