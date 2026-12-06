"""Проверка реферальных бонусов на временной базе, без панели и Telegram.

Покрывает: начисление обеих частей, идемпотентность повторного вызова,
сбой панели без потери бонуса (повтор доначисляет), реферера без активной
подписки (бонус не сгорает), тик доначисления и его отбор кандидатов.

Запуск: venv/bin/python tests/test_referral_bonus.py
"""

import asyncio
import os
import sqlite3
import sys
import tempfile
from datetime import datetime, timedelta

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import paidsub.storage as storage  # noqa: E402
import paidsub.handlers as handlers  # noqa: E402
import services.panel as panel  # noqa: E402

FMT = "%d.%m.%Y %H:%M:%S"
FAILURES = []


def check(name, cond):
    print(("OK  " if cond else "FAIL"), name)
    if not cond:
        FAILURES.append(name)


class FakeBot:
    def __init__(self):
        self.sent = []

    async def send_message(self, chat_id, text, parse_mode=None):
        self.sent.append((chat_id, text))


class Ctx:
    def __init__(self):
        self.bot = FakeBot()


def make_db():
    fd, path = tempfile.mkstemp(suffix=".db")
    os.close(fd)
    db = sqlite3.connect(path)
    db.executescript("""
        CREATE TABLE referrals (
            id INTEGER PRIMARY KEY, tg_id INTEGER, referred_by INTEGER,
            rewarded INTEGER DEFAULT 0, bonus_seconds INTEGER DEFAULT 0,
            created_at TEXT DEFAULT CURRENT_TIMESTAMP);
        CREATE TABLE paid_subs (
            id INTEGER PRIMARY KEY, tg_id INTEGER, email TEXT, uuid TEXT,
            sub_id TEXT, sub_url TEXT, expire_date TEXT, limit_ip INTEGER,
            limit_hwid INTEGER, total_gb INTEGER, created_at TEXT,
            status TEXT, times_renewed INTEGER, ind_trial_period INTEGER,
            ind_pay_period INTEGER, ind_renew_time INTEGER, ind_price INTEGER,
            ind_pay_url TEXT, extra_devices INTEGER, lte_gb REAL,
            lte_fallback_month TEXT, period_end TEXT, remind_stage INTEGER);
        CREATE TABLE paid_sub_history (
            id INTEGER PRIMARY KEY, tg_id INTEGER, action TEXT,
            created_at TEXT DEFAULT CURRENT_TIMESTAMP, details TEXT);
        CREATE TABLE activity_log (
            id INTEGER PRIMARY KEY, tg_id INTEGER, is_admin INTEGER,
            action TEXT, details TEXT,
            created_at TEXT DEFAULT CURRENT_TIMESTAMP);
    """)
    db.commit()
    return path, db


def add_sub(db, sub_id, tg_id, expire, status="active"):
    db.execute(
        "INSERT INTO paid_subs (id, tg_id, email, expire_date, status,"
        " created_at) VALUES (?, ?, ?, ?, ?, CURRENT_TIMESTAMP)",
        (sub_id, tg_id, f"paid_{tg_id}", expire, status))
    db.commit()


def expire_of(db, tg_id):
    return db.execute(
        "SELECT expire_date, status FROM paid_subs WHERE tg_id = ?",
        (tg_id,)).fetchone()


async def main():
    path, db = make_db()
    storage.DB_PATH = path
    import core.database as core_db
    core_db.DB_PATH = path

    handlers.load_config = lambda: {
        "referral_bonus": 432000, "referral_invited_bonus": 259200}
    panel_ok = {"success": True}

    async def fake_panel(email, expire, limit_hwid=None):
        return panel_ok
    panel.update_client_expire = fake_panel

    now = datetime.now()
    ref_expire = (now + timedelta(days=30)).strftime(FMT)
    inv_expire = (now + timedelta(days=5)).strftime(FMT)

    # 1. Обычное начисление обеих частей + идемпотентность
    add_sub(db, 1, 1001, ref_expire)
    add_sub(db, 2, 1002, inv_expire)
    db.execute("INSERT INTO referrals (tg_id, referred_by) VALUES (1002, 1001)")
    db.commit()
    ctx = Ctx()
    await handlers._process_referral_bonus(1002, ctx)
    check("реферер +5 дн.",
          expire_of(db, 1001)[0] == (now + timedelta(days=35)).strftime(FMT))
    check("приглашённый +3 дн.",
          expire_of(db, 1002)[0] == (now + timedelta(days=8)).strftime(FMT))
    check("rewarded = 1",
          db.execute("SELECT rewarded FROM referrals WHERE tg_id=1002")
          .fetchone()[0] == 1)
    await handlers._process_referral_bonus(1002, ctx)
    check("повторный вызов не начисляет второй раз",
          expire_of(db, 1001)[0] == (now + timedelta(days=35)).strftime(FMT)
          and expire_of(db, 1002)[0] == (now + timedelta(days=8)).strftime(FMT))

    # 2. Сбой панели: бонус не теряется, повтор доначисляет
    add_sub(db, 3, 2001, ref_expire)
    add_sub(db, 4, 2002, inv_expire)
    db.execute("INSERT INTO referrals (tg_id, referred_by) VALUES (2002, 2001)")
    db.commit()
    panel_ok = {"success": False, "error": "панель недоступна"}
    try:
        await handlers._process_referral_bonus(2002, ctx)
        raised = False
    except RuntimeError:
        raised = True
    check("сбой панели пробрасывается наверх", raised)
    check("при сбое панели срок в базе не изменился",
          expire_of(db, 2001)[0] == ref_expire)
    check("при сбое панели rewarded остался 0",
          db.execute("SELECT rewarded FROM referrals WHERE tg_id=2002")
          .fetchone()[0] == 0)
    panel_ok = {"success": True}
    await handlers._process_referral_bonus(2002, ctx)
    check("повтор после сбоя доначисляет обе части",
          expire_of(db, 2001)[0] == (now + timedelta(days=35)).strftime(FMT)
          and expire_of(db, 2002)[0] == (now + timedelta(days=8)).strftime(FMT))

    # 3. Реферер без активной подписки: его часть не сгорает,
    #    приглашённый свой бонус получает, отметка не ставится
    add_sub(db, 5, 3001, (now - timedelta(days=1)).strftime(FMT), "expired")
    add_sub(db, 6, 3002, inv_expire)
    db.execute("INSERT INTO referrals (tg_id, referred_by) VALUES (3002, 3001)")
    db.commit()
    await handlers._process_referral_bonus(3002, ctx)
    check("приглашённый получил бонус при истёкшем реферере",
          expire_of(db, 3002)[0] == (now + timedelta(days=8)).strftime(FMT))
    check("rewarded не поставлен, пока реферер не получил своё",
          db.execute("SELECT rewarded FROM referrals WHERE tg_id=3002")
          .fetchone()[0] == 0)
    db.execute("UPDATE paid_subs SET status='active', expire_date=? WHERE tg_id=3001",
               (ref_expire,))
    db.commit()
    await handlers._process_referral_bonus(3002, ctx)
    check("реферер доначислен после возврата подписки, без дубля приглашённому",
          expire_of(db, 3001)[0] == (now + timedelta(days=35)).strftime(FMT)
          and expire_of(db, 3002)[0] == (now + timedelta(days=8)).strftime(FMT)
          and db.execute("SELECT rewarded FROM referrals WHERE tg_id=3002")
          .fetchone()[0] == 1)

    # 4. Тик: берёт необработанных с подпиской старше 2 минут,
    #    без подписки и свежих не трогает
    add_sub(db, 7, 4001, ref_expire)
    add_sub(db, 8, 4002, inv_expire)
    db.execute("INSERT INTO referrals (tg_id, referred_by, created_at)"
               " VALUES (4002, 4001, datetime('now', '-1 hour'))")
    db.execute("INSERT INTO referrals (tg_id, referred_by, created_at)"
               " VALUES (4003, 4001, datetime('now', '-1 hour'))")  # без подписки
    add_sub(db, 9, 4004, inv_expire)
    db.execute("INSERT INTO referrals (tg_id, referred_by)"
               " VALUES (4004, 4001)")  # свежий
    db.commit()
    await handlers.referral_bonus_tick(ctx)
    check("тик доначислил потерянный бонус",
          expire_of(db, 4001)[0] == (now + timedelta(days=35)).strftime(FMT)
          and expire_of(db, 4002)[0] == (now + timedelta(days=8)).strftime(FMT))
    check("тик не тронул приглашённого без подписки",
          db.execute("SELECT rewarded FROM referrals WHERE tg_id=4003")
          .fetchone()[0] == 0)
    check("тик не тронул свежий реферал",
          db.execute("SELECT rewarded FROM referrals WHERE tg_id=4004")
          .fetchone()[0] == 0
          and expire_of(db, 4004)[0] == inv_expire)

    # 5. Истёкший приглашённый в тике: бонус от сейчас, статус active
    add_sub(db, 10, 5001, ref_expire)
    add_sub(db, 11, 5002, (now - timedelta(days=2)).strftime(FMT), "expired")
    db.execute("INSERT INTO referrals (tg_id, referred_by, created_at)"
               " VALUES (5002, 5001, datetime('now', '-3 days'))")
    db.commit()
    await handlers.referral_bonus_tick(ctx)
    exp, status = expire_of(db, 5002)
    check("истёкший приглашённый получил +3 дн. от сейчас и статус active",
          status == "active"
          and abs((datetime.strptime(exp, FMT) - now).total_seconds()
                  - 3 * 86400) < 120)

    print("\nИТОГО:", "ALL_OK" if not FAILURES else f"FAILURES: {FAILURES}")
    return 1 if FAILURES else 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
