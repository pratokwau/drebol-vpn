"""Оплаты по периодам: границы, нетто, свой период, пустой период.

Временная база, даты от «сейчас» — как в payments_summary():
день = сегодня (localtime), неделя = 7 дней, месяц = 30 дней.

Запуск: venv/bin/python tests/test_payments_period.py
"""

import asyncio
import os
import sqlite3
import sys
import tempfile
from datetime import date

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import core.database as db  # noqa: E402
from handlers.payments import parse_period_input  # noqa: E402

FAILURES = []


def check(name, cond):
    print(("OK  " if cond else "FAIL"), name)
    if not cond:
        FAILURES.append(name)


def seed(path):
    con = sqlite3.connect(path)
    con.executescript("""
        CREATE TABLE users (id INTEGER PRIMARY KEY, first_name TEXT,
                            username TEXT);
        CREATE TABLE payments (
            id INTEGER PRIMARY KEY AUTOINCREMENT, tg_id INTEGER NOT NULL,
            provider TEXT NOT NULL, external_id TEXT, amount INTEGER NOT NULL,
            period_seconds INTEGER, promo_code TEXT,
            status TEXT NOT NULL DEFAULT 'pending', pay_url TEXT, error TEXT,
            created_at TIMESTAMP, paid_at TIMESTAMP,
            partial_refunded INTEGER DEFAULT 0);
        INSERT INTO users VALUES (1, 'Тест', 'test');
    """)
    rows = [
        # amount, status, paid_at expr, partial_refunded
        (100, "paid", "datetime('now', '-1 hour')", 0),          # сегодня
        (200, "paid", "datetime('now', '-6 days')", 50),         # неделя, нетто 150
        (300, "paid", "datetime('now', '-8 days')", 0),          # месяц, не неделя
        (400, "paid", "datetime('now', '-40 days')", 0),         # только всё время
        (500, "refunded", "datetime('now', '-2 days')", 0),      # полный возврат
        (600, "pending", "datetime('now', '-1 hour')", 0),       # не оплата
        (700, "paid", "'2025-12-01 12:00:00'", 0),              # свой период
        (800, "paid", "'2025-12-07 12:00:00'", 100),            # свой, нетто 700
        (900, "paid", "'2025-12-08 12:00:00'", 0),              # вне своего
    ]
    for amount, status, expr, partial in rows:
        con.execute(
            "INSERT INTO payments (tg_id, provider, amount, status,"
            f" created_at, paid_at, partial_refunded) VALUES"
            f" (1, 'platega', ?, ?, {expr}, {expr}, ?)",
            (amount, status, partial))
    con.commit()
    con.close()


async def main():
    tmp = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
    tmp.close()
    seed(tmp.name)
    db.DB_PATH = tmp.name
    try:
        s = await db.payments_summary()

        d = await db.payments_period("day")
        check("день: только сегодняшняя оплата",
              d["count"] == s["today"][0] and d["net_sum"] == s["today"][1])

        w = await db.payments_period("week")
        check("неделя сходится со сводкой",
              w["count"] == s["week"][0] and w["net_sum"] == s["week"][1])
        check("неделя: нетто с частичным возвратом учтено",
              any(r[3] == 200 and r[10] == 50 for r in w["rows"]))
        check("неделя: возвраты отдельной цифрой (полный + частичный)",
              w["refund_count"] == 2 and w["refund_sum"] == 550)

        m = await db.payments_period("month")
        check("месяц сходится со сводкой",
              m["count"] == s["month"][0] and m["net_sum"] == s["month"][1])

        a = await db.payments_period("all")
        check("всё время сходится со сводкой",
              a["count"] == s["total_count"] and a["net_sum"] == s["total_sum"])
        check("всё время: pending не в списке",
              all(r[4] == "paid" for r in a["rows"]))

        c = await db.payments_period("custom", start="2025-12-01",
                                     end="2025-12-07")
        check("свой период включительно по краям",
              c["count"] == 2 and c["net_sum"] == 1400)
        check("свой период: частичный возврат в итогах",
              c["refund_count"] == 1 and c["refund_sum"] == 100)

        e = await db.payments_period("custom", start="2020-01-01",
                                     end="2020-01-31")
        check("пустой период: нули и одна страница",
              e["count"] == 0 and e["net_sum"] == 0 and not e["rows"]
              and e["total_pages"] == 1)

        p2 = await db.payments_period("all", page=2, per_page=2)
        check("пагинация: вторая страница есть",
              len(p2["rows"]) == 2 and p2["total_pages"] >= 3)
    finally:
        os.unlink(tmp.name)

    today = date(2026, 12, 7)
    check("парсер: полная форма",
          parse_period_input("01.12.2026-07.12.2026", today)
          == ("2026-12-01", "2026-12-07"))
    check("парсер: короткая форма",
          parse_period_input("01.12-07.12", today)
          == ("2026-12-01", "2026-12-07"))
    check("парсер: одна дата",
          parse_period_input("07.12", today) == ("2026-12-07", "2026-12-07"))
    check("парсер: через новый год",
          parse_period_input("28.12-03.01", today)
          == ("2026-12-28", "2027-01-03"))
    check("парсер: мусор отклонён",
          parse_period_input("привет", today) is None)
    check("парсер: конец раньше начала отклонён",
          parse_period_input("07.12.2026-01.12.2026", today) is None)
    check("парсер: несуществующая дата отклонена",
          parse_period_input("31.02-01.03", today) is None)

    print("ALL_OK" if not FAILURES else f"FAILURES: {FAILURES}")
    return 1 if FAILURES else 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
