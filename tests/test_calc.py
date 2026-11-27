"""Калькуляторы: госпошлина, неустойка, проценты по ст. 395 ГК РФ. Запуск: python tests/test_calc.py"""
import os
import sys
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
os.environ.update(SITE_URL='http://test.local', SMTP_HOST='')
import calc
from auth import ApiError

n = 0


def check(label, cond):
    global n
    assert cond, label
    n += 1
    print('OK', label)


check('пошлина 50 000 ₽ по иску: 4 000', calc.duty('property', 50_000)['sum'] == 4000)
check('пошлина 200 000 ₽: 7 000', calc.duty('property', 200_000)['sum'] == 7000)
check('судебный приказ — половина', calc.duty('order', 200_000)['sum'] == 3500)
check('потребитель до 1 млн не платит', calc.duty('consumer', 900_000)['sum'] == 0)
check('потребитель свыше 1 млн платит разницу', calc.duty('consumer', 1_500_000)['sum'] == calc.docgen.duty_property(1_500_000) - calc.docgen.duty_property(1_000_000))
check('развод 5 000', calc.duty('divorce', None)['sum'] == 5000)

p = calc.penalty('contract', 100_000, date(2026, 1, 1), date(2026, 1, 10), 0.1, None)
check('0,1% в день за 10 дней от 100 000 = 1 000', p['days'] == 10 and p['sum'] == 1000)
p = calc.penalty('contract', 100_000, date(2026, 1, 1), date(2026, 1, 10), 0.1, 0.5)
check('предел 0,5% от суммы режет расчёт', p['sum'] == 500)
p = calc.penalty('consumer', 10_000, date(2026, 1, 1), date(2027, 1, 1), None, None)
check('потребитель: не больше цены товара', p['sum'] == 10_000)

# ставка 21% весь 2025 до 9 июня: 100 000 ₽ с 1 по 31 января 2025 = 31 день при 365
i = calc.interest(100_000, date(2025, 1, 1), date(2025, 1, 31), [])
check('ст. 395 за январь 2025 при 21%', i['sum'] == round(100_000 * 0.21 / 365 * 31, 2) and len(i['rows']) == 1)
# смена ставки 9 июня 2025: 21→20
i = calc.interest(100_000, date(2025, 6, 1), date(2025, 6, 30), [])
check('смена ставки делит период', len(i['rows']) == 2 and i['rows'][0]['rate'] == 21 and i['rows'][1]['rate'] == 20 and sum(r['days'] for r in i['rows']) == 30)
# високосный год: 2024
i = calc.interest(100_000, date(2024, 1, 1), date(2024, 1, 10), [])
check('високосный год делится на 366', i['rows'][0]['year_days'] == 366)
# смена года
i = calc.interest(100_000, date(2024, 12, 25), date(2025, 1, 5), [])
check('конец года делит период', len(i['rows']) == 2 and i['rows'][0]['year_days'] == 366 and i['rows'][1]['year_days'] == 365)
# частичная оплата
i = calc.interest(100_000, date(2025, 1, 1), date(2025, 1, 20), [(date(2025, 1, 10), 60_000)])
check('частичная оплата уменьшает долг со следующего дня', len(i['rows']) == 2 and i['rows'][0]['to'] == '2025-01-10' and i['rows'][1]['debt'] == 40_000)
# оплата погасила всё
i = calc.interest(100_000, date(2025, 1, 1), date(2025, 1, 20), [(date(2025, 1, 10), 100_000)])
check('после полной оплаты проценты не идут', len(i['rows']) == 1 and i['rows'][0]['to'] == '2025-01-10')
try:
    calc.interest(1, date(2025, 2, 1), date(2025, 1, 1), [])
    check('обратный период — ошибка', False)
except ApiError:
    check('обратный период — ошибка', True)
check('ставка на 2026-08-01 — 14%', calc.rate_on(date(2026, 8, 1), calc.load_rates()[0]) == 14)
print(n, 'проверок')
