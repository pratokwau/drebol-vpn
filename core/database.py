import logging
import os
import aiosqlite
from config import INSTALL_DIR

log = logging.getLogger(__name__)

DB_PATH = os.path.join(INSTALL_DIR, "bot.db")
MSGS_PER_PAGE = 5


async def init_db():
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("""
            CREATE TABLE IF NOT EXISTS users (
                id INTEGER PRIMARY KEY,
                first_name TEXT NOT NULL DEFAULT '',
                username TEXT NOT NULL DEFAULT '',
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        """)
        # Вход в кабинет по почте и паролю: почта — логин, пароль хранится
        # только хешем (scrypt). Пустые значения — вход только через Telegram.
        for col in ("login_email TEXT", "password_hash TEXT"):
            try:
                await db.execute(f"ALTER TABLE users ADD COLUMN {col}")
            except Exception:
                pass  # на свежих базах колонки уже есть в CREATE TABLE
        await db.execute(
            "CREATE UNIQUE INDEX IF NOT EXISTS idx_users_login_email "
            "ON users(login_email) WHERE login_email IS NOT NULL")
        await db.execute("""
            CREATE TABLE IF NOT EXISTS support_messages (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER NOT NULL,
                text TEXT NOT NULL,
                from_admin INTEGER NOT NULL DEFAULT 0,
                is_read INTEGER NOT NULL DEFAULT 0,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        """)
        try:
            await db.execute("ALTER TABLE support_messages ADD COLUMN is_read INTEGER NOT NULL DEFAULT 0")
        except Exception:
            pass
        for col in ("file_id TEXT", "file_type TEXT"):
            try:
                await db.execute(f"ALTER TABLE support_messages ADD COLUMN {col}")
            except Exception:
                pass
        # Темы обращений в группе поддержки (бот поддержки): один юзер —
        # одна тема. status: open — идёт диалог, closed — тема закрыта.
        await db.execute("""
            CREATE TABLE IF NOT EXISTS support_topics (
                user_id INTEGER PRIMARY KEY,
                topic_id INTEGER NOT NULL,
                group_id INTEGER NOT NULL,
                status TEXT NOT NULL DEFAULT 'open',
                topic_name TEXT,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                last_msg_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        """)
        try:
            await db.execute("ALTER TABLE support_topics ADD COLUMN topic_name TEXT")
        except Exception:
            pass
        # origin: кто создал тему — 'user' (человек сам написал в бота
        # поддержки) или 'admin' (админ написал первым из основного бота).
        # У старых тем NULL — это 'user': темы тогда создавал только бот
        # поддержки по обращению человека.
        try:
            await db.execute("ALTER TABLE support_topics ADD COLUMN origin TEXT")
        except Exception:
            pass
        await db.execute("""
            CREATE TABLE IF NOT EXISTS admin_subs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                tg_id INTEGER,
                email TEXT NOT NULL,
                uuid TEXT NOT NULL,
                sub_id TEXT NOT NULL,
                sub_url TEXT NOT NULL,
                expire_date TEXT NOT NULL,
                limit_ip INTEGER NOT NULL DEFAULT 0,
                limit_hwid INTEGER NOT NULL DEFAULT 0,
                total_gb INTEGER NOT NULL DEFAULT 0,
                lte_gb INTEGER,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        """)
        await db.execute("""
            CREATE TABLE IF NOT EXISTS paid_sub_requests (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                tg_id INTEGER NOT NULL,
                status TEXT NOT NULL DEFAULT 'pending',
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        """)
        await db.execute("""
            CREATE TABLE IF NOT EXISTS paid_subs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                tg_id INTEGER,
                email TEXT NOT NULL,
                uuid TEXT NOT NULL,
                sub_id TEXT NOT NULL,
                sub_url TEXT NOT NULL,
                expire_date TEXT NOT NULL,
                limit_ip INTEGER NOT NULL DEFAULT 0,
                limit_hwid INTEGER NOT NULL DEFAULT 0,
                total_gb INTEGER NOT NULL DEFAULT 0,
                lte_gb INTEGER,
                lte_fallback_month TEXT,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        """)
        # миграции для существующих баз
        try:
            await db.execute("ALTER TABLE admin_subs ADD COLUMN tg_id INTEGER")
        except Exception:
            pass
        try:
            await db.execute("ALTER TABLE paid_subs ADD COLUMN status TEXT NOT NULL DEFAULT 'active'")
        except Exception:
            pass
        try:
            await db.execute("ALTER TABLE paid_subs ADD COLUMN payment_pending INTEGER NOT NULL DEFAULT 0")
        except Exception:
            pass
        try:
            await db.execute("ALTER TABLE paid_subs ADD COLUMN times_renewed INTEGER NOT NULL DEFAULT 0")
        except Exception:
            pass
        for col in ("ind_trial_period", "ind_pay_period", "ind_renew_time", "ind_price", "ind_pay_url"):
            try:
                if col == "ind_pay_url":
                    await db.execute(f"ALTER TABLE paid_subs ADD COLUMN {col} TEXT")
                else:
                    await db.execute(f"ALTER TABLE paid_subs ADD COLUMN {col} INTEGER")
            except Exception:
                pass
        # period_end — конец пробного/оплаченного периода. Хранится явно.
        # Раньше он вычислялся как expire_date − время_на_оплату, поэтому правка
        # времени на оплату двигала конец периода задним числом у всех подписок.
        try:
            await db.execute("ALTER TABLE paid_subs ADD COLUMN period_end TEXT")
        except Exception:
            pass
        # lte_gb — свой месячный лимит LTE-трафика подписки (NULL = пресет).
        for _table in ("paid_subs", "admin_subs"):
            try:
                await db.execute(f"ALTER TABLE {_table} ADD COLUMN lte_gb INTEGER")
            except Exception:
                pass
        # lte_fallback_month — месяц «ГГГГ-ММ», в котором подписку уже
        # перевели на fallback-сквад из-за конца LTE. Пусто — не переводили.
        try:
            await db.execute("ALTER TABLE paid_subs ADD COLUMN lte_fallback_month TEXT")
        except Exception:
            pass

        from config import load_config as _load_cfg
        try:
            _cfg = _load_cfg()
        except Exception:
            _cfg = {}

        # Фиксируем текущие общие настройки в подписках, созданных до этого механизма.
        # Дальше правка общих настроек не должна менять условия уже выданных подписок.
        # Срок и цену платного периода теперь задают тарифы, поэтому из общих
        # настроек переносим только пробный период.
        for _col, _key in (
            ("ind_trial_period", "paid_trial_period"),
        ):
            _val = _cfg.get(_key)
            if _val:
                try:
                    await db.execute(
                        f"UPDATE paid_subs SET {_col} = ? WHERE {_col} IS NULL", (_val,)
                    )
                except Exception:
                    pass

        # Окна оплаты больше нет: конец периода всегда совпадает с датой
        # окончания, а подписки, ждавшие продления, снова активны до своей даты.
        # Правки идемпотентные: гонять их каждый запуск безопасно, зато база
        # чинится сама, даже если конфиг потеряется или запись делали руками.
        for _fix in (
            "UPDATE paid_subs SET ind_renew_time = 0 "
            "WHERE ind_renew_time IS NOT NULL AND ind_renew_time != 0",
            "UPDATE paid_subs SET status = 'active' WHERE status = 'renewal'",
            "UPDATE paid_subs SET period_end = expire_date "
            "WHERE period_end IS NULL OR period_end != expire_date",
        ):
            try:
                await db.execute(_fix)
            except Exception:
                pass
        await db.execute("""
            CREATE TABLE IF NOT EXISTS paid_sub_history (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                tg_id INTEGER NOT NULL,
                action TEXT NOT NULL,
                details TEXT,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        """)
        try:
            await db.execute("ALTER TABLE paid_sub_history ADD COLUMN details TEXT")
        except Exception:
            pass
        await db.execute("""
            CREATE TABLE IF NOT EXISTS referrals (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                tg_id INTEGER NOT NULL,
                referred_by INTEGER NOT NULL,
                rewarded INTEGER NOT NULL DEFAULT 0,
                bonus_seconds INTEGER NOT NULL DEFAULT 0,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        """)
        # промокоды (скидка %)
        await db.execute("""
            CREATE TABLE IF NOT EXISTS promo_codes (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                code TEXT NOT NULL UNIQUE,
                percent INTEGER NOT NULL,
                expires_at TEXT,
                active INTEGER NOT NULL DEFAULT 1,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        """)
        await db.execute("""
            CREATE TABLE IF NOT EXISTS promo_uses (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                code TEXT NOT NULL,
                tg_id INTEGER NOT NULL,
                used_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        """)
        try:
            await db.execute("ALTER TABLE paid_subs ADD COLUMN pending_promo TEXT")
        except Exception:
            pass
        # frozen_at — момент заморозки («дд.мм.гггг чч:мм:сс»). NULL —
        # подписка не заморожена. Заморозка = выключена в панели + срок
        # на паузе: при разморозке дата окончания сдвигается на время
        # заморозки (paidsub.service.unfreeze_sub).
        try:
            await db.execute("ALTER TABLE paid_subs ADD COLUMN frozen_at TEXT")
        except Exception:
            pass
        # Промокоды: личные (привязаны к человеку), общий лимит использований,
        # тип награды — скидка в % или подаренные дни.
        for col, decl in (
            ("owner_tg_id", "INTEGER"),          # NULL — код для всех
            ("max_uses", "INTEGER NOT NULL DEFAULT 0"),   # 0 — без лимита
            ("kind", "TEXT NOT NULL DEFAULT 'percent'"),  # percent | days
            ("days", "INTEGER NOT NULL DEFAULT 0"),
            ("note", "TEXT"),                    # за что выдан, видит только админ
            ("source", "TEXT NOT NULL DEFAULT 'manual'"),  # manual|personal|segment|winback
            ("first_only", "INTEGER NOT NULL DEFAULT 0"),  # 1 — только тем, кто ещё не платил
        ):
            try:
                await db.execute(f"ALTER TABLE promo_codes ADD COLUMN {col} {decl}")
            except Exception:
                pass
        await db.execute(
            "CREATE INDEX IF NOT EXISTS idx_promo_owner ON promo_codes(owner_tg_id)")
        # Журнал действий в боте: тип действия без содержимого сообщений.
        await db.execute("""
            CREATE TABLE IF NOT EXISTS activity_log (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                tg_id INTEGER NOT NULL,
                is_admin INTEGER NOT NULL DEFAULT 0,
                action TEXT NOT NULL,
                details TEXT,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        """)
        # Личный кабинет: вход через Telegram, сессия живёт токеном в браузере
        await db.execute("""
            CREATE TABLE IF NOT EXISTS web_sessions (
                token TEXT PRIMARY KEY,
                tg_id INTEGER NOT NULL,
                source TEXT NOT NULL DEFAULT 'widget',
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                seen_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                expires_at TIMESTAMP NOT NULL
            )
        """)
        await db.execute(
            "CREATE INDEX IF NOT EXISTS idx_web_sessions_user ON web_sessions(tg_id)")
        # Сброс пароля от кабинета: код приходит человеку в Telegram,
        # хранится только хеш, живёт 15 минут, одноразовый.
        await db.execute("""
            CREATE TABLE IF NOT EXISTS password_resets (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                tg_id INTEGER NOT NULL,
                code_hash TEXT NOT NULL,
                expires_at TIMESTAMP NOT NULL,
                used INTEGER NOT NULL DEFAULT 0,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        """)
        await db.execute(
            "CREATE INDEX IF NOT EXISTS idx_password_resets_user ON password_resets(tg_id)")
        # Веб-админка (фаза 1): второй админ (Muse) — почта + пароль.
        # Mark входит через Telegram (tg_id == ADMIN_ID) и пароля не имеет.
        # password_hash пустой — аккаунт создан, но пароль ещё не задан
        # (одноразовая ссылка на установку); пустой хеш никогда не проходит
        # проверку, поэтому такой аккаунт войти не может.
        await db.execute("""
            CREATE TABLE IF NOT EXISTS admin_accounts (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                email TEXT NOT NULL UNIQUE,
                password_hash TEXT NOT NULL DEFAULT '',
                role TEXT NOT NULL DEFAULT 'admin',
                created_by_tg_id INTEGER NOT NULL,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                last_login_at TIMESTAMP,
                disabled INTEGER NOT NULL DEFAULT 0
            )
        """)
        # Сессии веб-админки: account_id = 0 — Mark (Telegram), tg_id
        # заполнен; account_id > 0 — аккаунт из admin_accounts.
        await db.execute("""
            CREATE TABLE IF NOT EXISTS admin_sessions (
                token TEXT PRIMARY KEY,
                account_id INTEGER NOT NULL DEFAULT 0,
                tg_id INTEGER,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                seen_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                expires_at TIMESTAMP NOT NULL,
                ip TEXT,
                user_agent TEXT
            )
        """)
        # Одноразовые ссылки на установку/сброс пароля админа: хранится
        # только хеш токена, живёт 15 минут, гасится после первого использования.
        await db.execute("""
            CREATE TABLE IF NOT EXISTS admin_setup_tokens (
                token_hash TEXT PRIMARY KEY,
                account_id INTEGER NOT NULL,
                expires_at TIMESTAMP NOT NULL,
                used INTEGER NOT NULL DEFAULT 0,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        """)
        # Счётчик неверных входов в веб-админку — в базе, а не в памяти:
        # перезапуск бота не должен сбрасывать блокировку.
        await db.execute("""
            CREATE TABLE IF NOT EXISTS admin_login_fails (
                account_id INTEGER NOT NULL,
                ip TEXT NOT NULL,
                fails INTEGER NOT NULL DEFAULT 0,
                first_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
                PRIMARY KEY (account_id, ip)
            )
        """)
        await db.execute("CREATE INDEX IF NOT EXISTS idx_activity_time ON activity_log(created_at)")
        await db.execute("CREATE INDEX IF NOT EXISTS idx_activity_user ON activity_log(tg_id, created_at)")
        # Журнал ошибок: падения бота, ошибки панели и платёжки.
        # Текст сообщений, пароли, токены и ключи сюда не попадают —
        # log_error чистит всё подозрительное до записи.
        await db.execute("""
            CREATE TABLE IF NOT EXISTS error_log (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                source TEXT NOT NULL,
                level TEXT NOT NULL DEFAULT 'error',
                message TEXT NOT NULL,
                details TEXT,
                tg_id INTEGER
            )
        """)
        await db.execute("CREATE INDEX IF NOT EXISTS idx_error_time ON error_log(created_at)")
        await db.execute("CREATE INDEX IF NOT EXISTS idx_error_source ON error_log(source, created_at)")
        # Помощь с подключением: кому уже написали и кто подключался хоть раз.
        # Время ставим только у отправленных подсказок — для отметки
        # «подключался» ни время, ни адрес подключения не храним.
        await db.execute("""
            CREATE TABLE IF NOT EXISTS connect_help (
                tg_id INTEGER PRIMARY KEY,
                kind TEXT NOT NULL,
                created_at TIMESTAMP
            )
        """)
        # Чёрный список: общий (из GitHub, перезаписывается при обновлении),
        # ручные записи админа и исключения из общего. Удержания — остаток
        # срока подписки, остановленной из-за ЧС, чтобы вернуть его при снятии.
        await db.execute(
            "CREATE TABLE IF NOT EXISTS blacklist_remote (tg_id INTEGER PRIMARY KEY, reason TEXT, "
            "src TEXT NOT NULL DEFAULT 'main')")
        try:
            await db.execute(
                "ALTER TABLE blacklist_remote ADD COLUMN src TEXT NOT NULL DEFAULT 'main'")
        except Exception:
            pass  # на свежих базах колонка уже есть в CREATE TABLE
        # Доп. источник общего списка (ban-vpn): кэшируется отдельно и
        # обновляется раз в неделю, а в blacklist_remote вливается вместе
        # с основным — чтобы основной синк не вымывал его записи
        await db.execute(
            "CREATE TABLE IF NOT EXISTS blacklist_remote_extra (tg_id INTEGER PRIMARY KEY, reason TEXT)")
        await db.execute("""
            CREATE TABLE IF NOT EXISTS blacklist_manual (
                tg_id INTEGER PRIMARY KEY,
                reason TEXT NOT NULL,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        """)
        await db.execute("""
            CREATE TABLE IF NOT EXISTS blacklist_allow (
                tg_id INTEGER PRIMARY KEY,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        """)
        await db.execute("""
            CREATE TABLE IF NOT EXISTS blacklist_hold (
                tg_id INTEGER NOT NULL,
                kind TEXT NOT NULL,
                sub_id INTEGER NOT NULL,
                remaining INTEGER NOT NULL DEFAULT 0,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                PRIMARY KEY (tg_id, kind)
            )
        """)
        # Тарифы: варианты продления, которые видит клиент.
        await db.execute("""
            CREATE TABLE IF NOT EXISTS tariffs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL,
                period_seconds INTEGER NOT NULL,
                price INTEGER NOT NULL,
                active INTEGER NOT NULL DEFAULT 1,
                sort_order INTEGER NOT NULL DEFAULT 0,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        """)
        # Платежи через платёжную систему.
        # Сумма и период кладутся снимком: правка тарифа не должна задним
        # числом менять уже созданный счёт.
        await db.execute("""
            CREATE TABLE IF NOT EXISTS payments (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                tg_id INTEGER NOT NULL,
                provider TEXT NOT NULL,
                external_id TEXT,
                amount INTEGER NOT NULL,
                period_seconds INTEGER,
                promo_code TEXT,
                status TEXT NOT NULL DEFAULT 'pending',
                pay_url TEXT,
                error TEXT,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                paid_at TIMESTAMP
            )
        """)
        await db.execute(
            "CREATE UNIQUE INDEX IF NOT EXISTS idx_payments_external "
            "ON payments(provider, external_id)"
        )
        # Журнал начислений по оплаченным счетам: один счёт — одна запись.
        # Первичный ключ по payment_id не даёт записать второе начисление
        # за тот же платёж, а сверка по нему проверяет, что каждый оплаченный
        # счёт начислен ровно один раз и на тот срок, что в счёте.
        await db.execute("""
            CREATE TABLE IF NOT EXISTS payment_credits (
                payment_id INTEGER PRIMARY KEY,
                tg_id INTEGER NOT NULL,
                amount INTEGER NOT NULL,
                seconds INTEGER NOT NULL DEFAULT 0,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        """)
        # Серверы, за которые платит админ: ежемесячные расходы.
        # pay_day — день месяца (1..31); если в месяце дней меньше,
        # оплата приходится на последний день месяца.
        await db.execute("""
            CREATE TABLE IF NOT EXISTS servers (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL,
                price_rub INTEGER NOT NULL,
                pay_day INTEGER NOT NULL,
                active INTEGER NOT NULL DEFAULT 1,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        """)
        # Отметки об оплате серверов: один сервер — одна запись за месяц.
        # status: 'paid' — оплачен, 'unpaid' — не оплачен.
        await db.execute("""
            CREATE TABLE IF NOT EXISTS server_payments (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                server_id INTEGER NOT NULL,
                period TEXT NOT NULL,
                status TEXT NOT NULL,
                marked_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                marked_by INTEGER,
                UNIQUE(server_id, period)
            )
        """)
        # Докуп устройств: счёт бывает за срок ('period') и за слоты ('devices'),
        # extra — сколько устройств куплено. Слоты живут вместе с подпиской.
        for table, col, decl in (
            ("payments", "kind", "TEXT NOT NULL DEFAULT 'period'"),
            ("payments", "extra", "INTEGER NOT NULL DEFAULT 0"),
            # получатель подарка: счёт оплатил один человек, а подписка
            # открывается у другого. Пусто — обычная оплата за себя.
            ("payments", "gift_tg_id", "INTEGER"),
            ("paid_subs", "extra_devices", "INTEGER NOT NULL DEFAULT 0"),
            # какое напоминание о скором конце уже отправлено: 0 — ни одного
            ("paid_subs", "remind_stage", "INTEGER NOT NULL DEFAULT 0"),
        ):
            try:
                await db.execute(f"ALTER TABLE {table} ADD COLUMN {col} {decl}")
            except Exception:
                pass
        # Тикет — одна переписка с человеком. Статус и тема живут здесь,
        # сами сообщения остаются в support_messages.
        await db.execute("""
            CREATE TABLE IF NOT EXISTS tickets (
                user_id INTEGER PRIMARY KEY,
                topic TEXT NOT NULL DEFAULT 'other',
                status TEXT NOT NULL DEFAULT 'open',
                waiting_since TIMESTAMP,
                updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                closed_at TIMESTAMP
            )
        """)
        # Переписки, начатые до появления статусов, заводим как открытые:
        # иначе они пропали бы из списка «открытые»
        await db.execute("""
            INSERT OR IGNORE INTO tickets (user_id, topic, status, waiting_since, updated_at)
            SELECT sm.user_id, 'other',
                   CASE WHEN MAX(CASE WHEN sm.from_admin = 0 THEN sm.id ELSE 0 END) >
                             MAX(CASE WHEN sm.from_admin = 1 THEN sm.id ELSE 0 END)
                        THEN 'open' ELSE 'answered' END,
                   MAX(sm.created_at), MAX(sm.created_at)
            FROM support_messages sm GROUP BY sm.user_id
        """)

        # Отпечатки подписок: с каких устройств и адресов они работают.
        # Нужны, чтобы заметить второй триал с того же телефона.
        await db.execute("""
            CREATE TABLE IF NOT EXISTS device_seen (
                email TEXT NOT NULL,
                tg_id INTEGER,
                kind TEXT NOT NULL,
                value TEXT NOT NULL,
                first_seen TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                last_seen TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                UNIQUE(email, kind, value)
            )
        """)
        await db.execute(
            "CREATE INDEX IF NOT EXISTS idx_device_seen_value ON device_seen(kind, value)"
        )
        # Найденные пары аккаунтов: одну пару показываем админу один раз
        await db.execute("""
            CREATE TABLE IF NOT EXISTS fraud_pairs (
                tg_a INTEGER NOT NULL,
                tg_b INTEGER NOT NULL,
                kind TEXT,
                value TEXT,
                status TEXT NOT NULL DEFAULT 'new',
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                PRIMARY KEY (tg_a, tg_b)
            )
        """)
        # Улики по паре копятся отдельно: одна пара может совпасть и по
        # устройству, и по адресу, и по реферальной связи — вердикт строится
        # по сумме улик (score), а не по первому совпадению.
        await db.execute("""
            CREATE TABLE IF NOT EXISTS fraud_evidence (
                tg_a INTEGER NOT NULL,
                tg_b INTEGER NOT NULL,
                kind TEXT NOT NULL,
                value TEXT NOT NULL,
                weight INTEGER NOT NULL DEFAULT 0,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                PRIMARY KEY (tg_a, tg_b, kind, value)
            )
        """)
        try:
            await db.execute(
                "ALTER TABLE fraud_pairs ADD COLUMN score INTEGER NOT NULL DEFAULT 0")
        except Exception:
            pass
        await db.execute(
            "CREATE INDEX IF NOT EXISTS idx_payments_status ON payments(status)"
        )
        # поля возврата: отзывать ли срок и когда возврат завершился;
        # partial_refunded — сколько уже вернули частями (платёж при этом
        # остаётся «оплачен», срок не трогается)
        for _col in ("refund_revoke INTEGER", "refunded_at TIMESTAMP",
                     "partial_refunded INTEGER NOT NULL DEFAULT 0"):
            try:
                await db.execute(f"ALTER TABLE payments ADD COLUMN {_col}")
            except Exception:
                pass
        # Чёрный список: срок и автор записи
        for _col in ("until TIMESTAMP", "by_id INTEGER"):
            try:
                await db.execute(f"ALTER TABLE blacklist_manual ADD COLUMN {_col}")
            except Exception:
                pass
        # Журнал: кого, когда и за что вносили и снимали
        await db.execute("""
            CREATE TABLE IF NOT EXISTS blacklist_log (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                tg_id INTEGER NOT NULL,
                action TEXT NOT NULL,
                reason TEXT,
                by_id INTEGER,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        """)
        await db.execute(
            "CREATE INDEX IF NOT EXISTS idx_bl_log_user ON blacklist_log(tg_id, created_at)")
        # Winback: stage — какая волна уже уходила человеку
        await db.execute("""
            CREATE TABLE IF NOT EXISTS winback_sent (
                tg_id INTEGER PRIMARY KEY,
                sent_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        """)
        try:
            await db.execute(
                "ALTER TABLE winback_sent ADD COLUMN stage INTEGER NOT NULL DEFAULT 1")
        except Exception:
            pass
        # убираем :443/:80 из существующих sub_url
        from services.panel import strip_default_port
        async with db.execute("SELECT id, sub_url FROM admin_subs") as cur:
            rows = await cur.fetchall()
        for row_id, old_url in rows:
            new_url = strip_default_port(old_url)
            if new_url != old_url:
                await db.execute("UPDATE admin_subs SET sub_url = ? WHERE id = ?", (new_url, row_id))
        # Падения серверов: одно событие на каждое падение цели.
        # target: panel | sub | node:<имя> | site:<домен>; ended_at NULL —
        # цель всё ещё лежит. Пишет проверка здоровья (bot.py, раз в 5 мин).
        await db.execute("""
            CREATE TABLE IF NOT EXISTS downtime_events (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                target TEXT NOT NULL,
                kind TEXT NOT NULL,
                started_at INTEGER NOT NULL,
                ended_at INTEGER,
                detail TEXT NOT NULL DEFAULT ''
            )
        """)
        await db.execute(
            "CREATE INDEX IF NOT EXISTS idx_downtime_target "
            "ON downtime_events(target, started_at)")
        await db.commit()


# ── Падения серверов ────────────────────────────────────────────────────────

async def get_probe_sub_url() -> str | None:
    """Ссылка любой подписки из базы — для пробы страницы подписки.

    key.drbl.tech без sub ID отдаёт 502 даже когда всё работает,
    поэтому здоровье страницы проверяется только по настоящей ссылке.
    Ссылка используется только для HEAD-запроса с самого сервера
    и никуда не уходит.
    """
    async with aiosqlite.connect(DB_PATH) as db:
        for table in ("paid_subs", "admin_subs"):
            async with db.execute(
                f"SELECT sub_url FROM {table} ORDER BY id DESC LIMIT 1"
            ) as cur:
                row = await cur.fetchone()
            if row and row[0]:
                return row[0]
    return None


async def record_downtime_status(target: str, kind: str, ok: bool,
                                detail: str = "", now: int | None = None):
    """Фиксирует переход состояния цели. ok=True закрывает открытое
    падение, ok=False открывает новое, если его ещё нет. Вызывается
    проверкой здоровья раз в 5 минут — повторные одинаковые состояния
    ничего не пишут."""
    import time
    now = now if now is not None else int(time.time())
    async with aiosqlite.connect(DB_PATH) as db:
        async with db.execute(
                "SELECT id FROM downtime_events "
                "WHERE target = ? AND ended_at IS NULL",
                (target,)) as cur:
            row = await cur.fetchone()
        if ok:
            if row:
                await db.execute(
                    "UPDATE downtime_events SET ended_at = ? WHERE id = ?",
                    (now, row[0]))
                await db.commit()
        elif not row:
            await db.execute(
                "INSERT INTO downtime_events (target, kind, started_at, detail) "
                "VALUES (?, ?, ?, ?)",
                (target, kind, now, detail or ""))
            await db.commit()


async def get_open_downtime_events() -> list[dict]:
    """Все незакрытые падения (ended_at IS NULL), новые первыми."""
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        async with db.execute(
                "SELECT id, target, kind, started_at, ended_at, detail "
                "FROM downtime_events "
                "WHERE ended_at IS NULL "
                "ORDER BY started_at DESC") as cur:
            rows = await cur.fetchall()
    return [dict(r) for r in rows]


async def get_downtime_events(since_ts: int) -> list[dict]:
    """Все падения, начавшиеся не раньше since_ts, плюс открытые,
    начавшиеся раньше. Новые первыми."""
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        async with db.execute(
                "SELECT id, target, kind, started_at, ended_at, detail "
                "FROM downtime_events "
                "WHERE started_at >= ? OR ended_at IS NULL "
                "ORDER BY started_at DESC",
                (since_ts,)) as cur:
            rows = await cur.fetchall()
    return [dict(r) for r in rows]


def downtime_summary(events: list[dict], since_ts: int, now: int) -> dict:
    """Считает по событиям статистику за окно [since_ts, now]:
    {target: {incidents, downtime_sec, open_since, last_start, last_end}}.
    Чистая функция — без БД."""
    out: dict[str, dict] = {}
    for ev in events:
        start = max(int(ev["started_at"]), since_ts)
        end = int(ev["ended_at"]) if ev.get("ended_at") else now
        if end <= since_ts or start >= now:
            continue
        t = out.setdefault(ev["target"], {
            "kind": ev.get("kind") or "",
            "incidents": 0, "downtime_sec": 0,
            "open_since": None, "last_start": None, "last_end": None,
        })
        t["incidents"] += 1
        t["downtime_sec"] += max(0, end - start)
        if ev.get("ended_at") is None:
            t["open_since"] = int(ev["started_at"])
        if t["last_start"] is None or int(ev["started_at"]) > t["last_start"]:
            t["last_start"] = int(ev["started_at"])
            t["last_end"] = (int(ev["ended_at"])
                             if ev.get("ended_at") else None)
    return out


async def upsert_user(user_id: int, first_name: str, username: str | None):
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("""
            INSERT OR IGNORE INTO users (id, first_name, username) VALUES (?, ?, ?)
        """, (user_id, first_name, username or ""))
        await db.execute("""
            UPDATE users SET first_name = ?, username = ? WHERE id = ?
        """, (first_name, username or "", user_id))
        await db.commit()


async def get_dashboard_stats() -> dict:
    async def _one(db, q, params=()):
        async with db.execute(q, params) as cur:
            row = await cur.fetchone()
            return row[0] if row else 0

    import re

    async with aiosqlite.connect(DB_PATH) as db:
        # локальная дата сервера — чтобы «сегодня» совпадало с реальными сутками,
        # а не с UTC-сутками, в которых SQLite пишет CURRENT_TIMESTAMP
        today_local = await _one(db, "SELECT date('now','localtime')")

        users_total = await _one(db, "SELECT COUNT(*) FROM users")
        users_today = await _one(db, "SELECT COUNT(*) FROM users WHERE date(created_at,'localtime') = date('now','localtime')")
        users_week = await _one(db, "SELECT COUNT(*) FROM users WHERE created_at >= datetime('now','-7 days')")

        paid_total = await _one(db, "SELECT COUNT(*) FROM paid_subs")
        paid_active = await _one(db, "SELECT COUNT(*) FROM paid_subs WHERE status IN ('active','renewal')")
        paid_expired = await _one(db, "SELECT COUNT(*) FROM paid_subs WHERE status = 'expired'")
        # обе метрики считаем по одному срезу — только активные, иначе сумма не сходится с paid_active
        trial_active = await _one(db, "SELECT COUNT(*) FROM paid_subs WHERE times_renewed = 0 AND status IN ('active','renewal')")
        paying_active = await _one(db, "SELECT COUNT(*) FROM paid_subs WHERE times_renewed > 0 AND status IN ('active','renewal')")
        paying_total = await _one(db, "SELECT COUNT(*) FROM paid_subs WHERE times_renewed > 0")
        paid_other = await _one(db, "SELECT COUNT(*) FROM paid_subs WHERE status NOT IN ('active','renewal','expired')")

        admin_subs = await _one(db, "SELECT COUNT(*) FROM admin_subs")

        ref_total = await _one(db, "SELECT COUNT(*) FROM referrals")
        ref_rewarded = await _one(db, "SELECT COUNT(*) FROM referrals WHERE rewarded = 1")

        promos_active = await _one(db, "SELECT COUNT(*) FROM promo_codes WHERE active = 1")
        promo_uses = await _one(db, "SELECT COUNT(*) FROM promo_uses")

        payments_confirmed = await _one(db, "SELECT COUNT(*) FROM paid_sub_history WHERE action = 'payment_confirmed'")
        payments_today = await _one(db, "SELECT COUNT(*) FROM paid_sub_history WHERE action = 'payment_confirmed' AND date(created_at,'localtime') = date('now','localtime')")
        # триалы считаем по факту создания подписки — покрывает и авто-выдачу,
        # и одобрение админом, и ручное создание из админки
        trials_issued = await _one(db, "SELECT COUNT(*) FROM paid_sub_history WHERE action = 'sub_created' AND details LIKE '%пробный период%'")
        open_tickets_unread = await _one(db, "SELECT COUNT(DISTINCT user_id) FROM support_messages WHERE from_admin = 0 AND is_read = 0")

        # реальная выручка из истории: details содержит "Сумма: N ₽"
        async with db.execute("""
            SELECT details, date(created_at,'localtime') FROM paid_sub_history
            WHERE action = 'payment_confirmed'
        """) as cur:
            pay_rows = await cur.fetchall()

    revenue_total = 0
    revenue_today = 0
    revenue_known = 0
    for details, day in pay_rows:
        m = re.search(r"Сумма:\s*(\d+)", details or "")
        if not m:
            continue
        amount = int(m.group(1))
        revenue_known += 1
        revenue_total += amount
        if day == today_local:
            revenue_today += amount

    return {
        "users_total": users_total, "users_today": users_today, "users_week": users_week,
        "paid_total": paid_total, "paid_active": paid_active, "paid_expired": paid_expired,
        "paid_other": paid_other,
        "trial_active": trial_active, "paying_active": paying_active, "paying_total": paying_total,
        "admin_subs": admin_subs,
        "ref_total": ref_total, "ref_rewarded": ref_rewarded,
        "promos_active": promos_active, "promo_uses": promo_uses,
        "payments_confirmed": payments_confirmed, "payments_today": payments_today,
        "trials_issued": trials_issued, "unread_tickets": open_tickets_unread,
        "revenue_total": revenue_total, "revenue_today": revenue_today,
        "revenue_known": revenue_known,
    }


async def web_session_new(tg_id: int, source: str = "widget", days: int = 7) -> str:
    """Заводит сессию кабинета и отдаёт её токен."""
    import secrets
    token = secrets.token_urlsafe(32)
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            "INSERT INTO web_sessions (token, tg_id, source, expires_at) "
            "VALUES (?, ?, ?, datetime('now', ?))",
            (token, tg_id, source, f"+{int(days)} days"))
        await db.commit()
    return token


async def web_session_user(token: str) -> int:
    """Чей это токен. 0 — нет такого или срок вышел."""
    if not token:
        return 0
    async with aiosqlite.connect(DB_PATH) as db:
        async with db.execute(
            "SELECT tg_id FROM web_sessions WHERE token = ? AND expires_at > CURRENT_TIMESTAMP",
            (token,),
        ) as cur:
            row = await cur.fetchone()
        if row:
            await db.execute("UPDATE web_sessions SET seen_at = CURRENT_TIMESTAMP "
                             "WHERE token = ?", (token,))
            await db.commit()
    return row[0] if row else 0


async def web_session_drop(token: str):
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("DELETE FROM web_sessions WHERE token = ?", (token,))
        await db.commit()


async def web_sessions_drop_user(tg_id: int, keep_token: str = ""):
    """Закрывает все сессии человека, кроме указанной (смена пароля)."""
    async with aiosqlite.connect(DB_PATH) as db:
        if keep_token:
            await db.execute(
                "DELETE FROM web_sessions WHERE tg_id = ? AND token != ?",
                (tg_id, keep_token))
        else:
            await db.execute("DELETE FROM web_sessions WHERE tg_id = ?", (tg_id,))
        await db.commit()


# ── Вход в кабинет по почте и паролю ─────────────────────────────────────────

async def get_user_by_login_email(email: str):
    """Строка users по почте-логину: (tg_id, password_hash) или None."""
    email = (email or "").strip().lower()
    if not email:
        return None
    async with aiosqlite.connect(DB_PATH) as db:
        async with db.execute(
            "SELECT id, password_hash FROM users WHERE login_email = ?",
            (email,)) as cur:
            return await cur.fetchone()


async def get_login_info(tg_id: int):
    """Почта и есть ли пароль: (login_email | None, has_password)."""
    async with aiosqlite.connect(DB_PATH) as db:
        async with db.execute(
            "SELECT login_email, password_hash FROM users WHERE id = ?",
            (tg_id,)) as cur:
            row = await cur.fetchone()
    if not row:
        return None, False
    return row[0], bool(row[1])


async def get_password_hash(tg_id: int):
    """Хеш пароля человека или None."""
    async with aiosqlite.connect(DB_PATH) as db:
        async with db.execute(
            "SELECT password_hash FROM users WHERE id = ?", (tg_id,)) as cur:
            row = await cur.fetchone()
    return row[0] if row else None


async def set_login_email(tg_id: int, email: str | None) -> bool:
    """Ставит почту-логин (None — убирает). False — почта занята другим."""
    email = (email or "").strip().lower() or None
    async with aiosqlite.connect(DB_PATH) as db:
        try:
            await db.execute(
                "UPDATE users SET login_email = ? WHERE id = ?", (email, tg_id))
            await db.commit()
        except Exception:
            return False
    return True


async def set_password_hash(tg_id: int, password_hash: str | None):
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            "UPDATE users SET password_hash = ? WHERE id = ?",
            (password_hash, tg_id))
        await db.commit()


async def password_reset_new(tg_id: int, code_hash: str, minutes: int = 15):
    """Заводит код сброса; старые коды человека гасятся."""
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            "UPDATE password_resets SET used = 1 WHERE tg_id = ? AND used = 0",
            (tg_id,))
        await db.execute(
            "INSERT INTO password_resets (tg_id, code_hash, expires_at) "
            "VALUES (?, ?, datetime('now', ?))",
            (tg_id, code_hash, f"+{int(minutes)} minutes"))
        await db.commit()


async def password_reset_get(tg_id: int):
    """Живой неиспользованный код: (id, code_hash) или None."""
    async with aiosqlite.connect(DB_PATH) as db:
        async with db.execute(
            "SELECT id, code_hash FROM password_resets WHERE tg_id = ? "
            "AND used = 0 AND expires_at > CURRENT_TIMESTAMP "
            "ORDER BY id DESC LIMIT 1", (tg_id,)) as cur:
            return await cur.fetchone()


async def password_reset_use(reset_id: int):
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            "UPDATE password_resets SET used = 1 WHERE id = ?", (reset_id,))
        await db.commit()


async def password_resets_purge():
    """Убирает просроченные и использованные коды сброса."""
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            "DELETE FROM password_resets "
            "WHERE used = 1 OR expires_at <= CURRENT_TIMESTAMP")
        await db.commit()


async def web_sessions_purge():
    """Убирает просроченные сессии — чтобы таблица не росла вечно."""
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("DELETE FROM web_sessions WHERE expires_at <= CURRENT_TIMESTAMP")
        await db.commit()


async def web_sessions_stats() -> dict:
    async with aiosqlite.connect(DB_PATH) as db:
        async def one(q):
            async with db.execute(q) as cur:
                return (await cur.fetchone())[0]
        return {
            "live": await one("SELECT COUNT(*) FROM web_sessions "
                              "WHERE expires_at > CURRENT_TIMESTAMP"),
            "people": await one("SELECT COUNT(DISTINCT tg_id) FROM web_sessions "
                                "WHERE expires_at > CURRENT_TIMESTAMP"),
            "today": await one("SELECT COUNT(*) FROM web_sessions "
                               "WHERE date(created_at, 'localtime') = date('now', 'localtime')"),
        }


# ── Веб-админка: аккаунты, сессии, одноразовые токены, блокировки ──────
# Хеши паролей/токенов — только через hash_secret()/check_secret() из
# web/webapi.py (scrypt); здесь их не считаем, чтобы не плодить копии.

async def admin_account_create(email: str, created_by_tg_id: int):
    """Создаёт отключённый аккаунт админа (пароль задаётся по ссылке).
    Возвращает id или None, если такая почта уже есть."""
    email = (email or "").strip().lower()
    if not email:
        return None
    async with aiosqlite.connect(DB_PATH) as db:
        try:
            cur = await db.execute(
                "INSERT INTO admin_accounts (email, created_by_tg_id) "
                "VALUES (?, ?)", (email, int(created_by_tg_id)))
            await db.commit()
            return cur.lastrowid
        except Exception:
            return None


async def admin_account_by_email(email: str):
    """Строка аккаунта: (id, email, password_hash, role, created_by_tg_id,
    last_login_at, disabled) или None."""
    email = (email or "").strip().lower()
    if not email:
        return None
    async with aiosqlite.connect(DB_PATH) as db:
        async with db.execute(
            "SELECT id, email, password_hash, role, created_by_tg_id, "
            "last_login_at, disabled FROM admin_accounts WHERE email = ?",
            (email,)) as cur:
            return await cur.fetchone()


async def admin_account_by_id(account_id: int):
    async with aiosqlite.connect(DB_PATH) as db:
        async with db.execute(
            "SELECT id, email, password_hash, role, created_by_tg_id, "
            "last_login_at, disabled FROM admin_accounts WHERE id = ?",
            (int(account_id),)) as cur:
            return await cur.fetchone()


async def admin_account_list():
    """Все аккаунты без хешей: (id, email, role, created_by_tg_id,
    created_at, last_login_at, disabled)."""
    async with aiosqlite.connect(DB_PATH) as db:
        async with db.execute(
            "SELECT id, email, role, created_by_tg_id, created_at, "
            "last_login_at, disabled FROM admin_accounts ORDER BY id") as cur:
            return await cur.fetchall()


async def admin_account_set_password(account_id: int, password_hash: str):
    """Ставит пароль и включает аккаунт (установка/сброс по ссылке)."""
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            "UPDATE admin_accounts SET password_hash = ?, disabled = 0 "
            "WHERE id = ?", (password_hash, int(account_id)))
        await db.commit()


async def admin_account_disable(account_id: int):
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            "UPDATE admin_accounts SET disabled = 1 WHERE id = ?",
            (int(account_id),))
        await db.execute(
            "DELETE FROM admin_sessions WHERE account_id = ?",
            (int(account_id),))
        await db.commit()


async def admin_account_touch_login(account_id: int):
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            "UPDATE admin_accounts SET last_login_at = CURRENT_TIMESTAMP "
            "WHERE id = ?", (int(account_id),))
        await db.commit()


async def admin_session_new(account_id: int, tg_id: int | None,
                            ip: str = "", user_agent: str = "",
                            days: int = 7) -> str:
    """Заводит сессию веб-админки и отдаёт её токен."""
    import secrets
    token = secrets.token_urlsafe(48)
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            "INSERT INTO admin_sessions "
            "(token, account_id, tg_id, expires_at, ip, user_agent) "
            "VALUES (?, ?, ?, datetime('now', ?), ?, ?)",
            (token, int(account_id), tg_id, f"+{int(days)} days",
             (ip or "")[:64], (user_agent or "")[:200]))
        await db.commit()
    return token


async def admin_session_user(token: str):
    """Чья это сессия: {account_id, tg_id, expires_at} или None.
    Токен из URL (?token=) и из Authorization сюда не попадает вовсе —
    его читает только кука в web/admin_api.py."""
    if not token:
        return None
    async with aiosqlite.connect(DB_PATH) as db:
        async with db.execute(
            "SELECT account_id, tg_id, expires_at FROM admin_sessions "
            "WHERE token = ? AND expires_at > CURRENT_TIMESTAMP",
            (token,)) as cur:
            row = await cur.fetchone()
        if row:
            await db.execute(
                "UPDATE admin_sessions SET seen_at = CURRENT_TIMESTAMP "
                "WHERE token = ?", (token,))
            await db.commit()
    if not row:
        return None
    return {"account_id": int(row[0]), "tg_id": row[1],
            "expires_at": str(row[2])}


async def admin_session_drop(token: str):
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            "DELETE FROM admin_sessions WHERE token = ?", (token,))
        await db.commit()


async def admin_sessions_drop_account(account_id: int):
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            "DELETE FROM admin_sessions WHERE account_id = ?",
            (int(account_id),))
        await db.commit()


async def admin_sessions_purge():
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            "DELETE FROM admin_sessions WHERE expires_at <= CURRENT_TIMESTAMP")
        await db.commit()


async def admin_setup_token_new(account_id: int, token_hash: str,
                                minutes: int = 15):
    """Заводит одноразовый токен установки пароля; живые старые гасятся."""
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            "UPDATE admin_setup_tokens SET used = 1 WHERE account_id = ? "
            "AND used = 0", (int(account_id),))
        await db.execute(
            "INSERT INTO admin_setup_tokens (token_hash, account_id, expires_at) "
            "VALUES (?, ?, datetime('now', ?))",
            (token_hash, int(account_id), f"+{int(minutes)} minutes"))
        await db.commit()


async def admin_setup_token_live(account_id: int):
    """Живые неиспользованные токены аккаунта: [(token_hash, expires_at)]."""
    async with aiosqlite.connect(DB_PATH) as db:
        async with db.execute(
            "SELECT token_hash, expires_at FROM admin_setup_tokens "
            "WHERE account_id = ? AND used = 0 "
            "AND expires_at > CURRENT_TIMESTAMP ORDER BY rowid DESC",
            (int(account_id),)) as cur:
            return await cur.fetchall()


async def admin_setup_token_use(token_hash: str):
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            "UPDATE admin_setup_tokens SET used = 1 WHERE token_hash = ?",
            (token_hash,))
        await db.commit()


async def admin_setup_purge():
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            "DELETE FROM admin_setup_tokens "
            "WHERE used = 1 OR expires_at <= CURRENT_TIMESTAMP")
        await db.commit()


# Блокировка входа: 5 неверных попыток за 15 минут — на пару
# (аккаунт, IP). Окно живёт в базе, поэтому перезапуск бота её не сбрасывает.
ADMIN_PW_MAX_FAILS = 5
ADMIN_PW_FAIL_WINDOW = 15 * 60


async def admin_login_locked(account_id: int, ip: str) -> bool:
    """Закрыт ли вход: 5 неверных попыток за последние 15 минут.
    Окно считаем часами SQLite (UTC), а не локальным временем процесса,
    чтобы не зависеть от часового пояса сервера."""
    async with aiosqlite.connect(DB_PATH) as db:
        async with db.execute(
            "SELECT 1 FROM admin_login_fails WHERE account_id = ? AND ip = ? "
            "AND fails >= ? AND first_at > datetime('now', '-900 seconds')",
            (int(account_id), ip or "", ADMIN_PW_MAX_FAILS)) as cur:
            return await cur.fetchone() is not None


async def admin_login_fail_hit(account_id: int, ip: str):
    async with aiosqlite.connect(DB_PATH) as db:
        async with db.execute(
            "SELECT fails FROM admin_login_fails WHERE account_id = ? AND ip = ? "
            "AND first_at > datetime('now', '-900 seconds')",
            (int(account_id), ip or "")) as cur:
            row = await cur.fetchone()
        if row:
            await db.execute(
                "UPDATE admin_login_fails SET fails = fails + 1 "
                "WHERE account_id = ? AND ip = ?", (int(account_id), ip or ""))
        else:
            await db.execute(
                "INSERT INTO admin_login_fails (account_id, ip, fails) "
                "VALUES (?, ?, 1) ON CONFLICT(account_id, ip) DO UPDATE SET "
                "fails = 1, first_at = CURRENT_TIMESTAMP",
                (int(account_id), ip or ""))
        await db.commit()


async def admin_login_fail_clear(account_id: int, ip: str):
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            "DELETE FROM admin_login_fails WHERE account_id = ? AND ip = ?",
            (int(account_id), ip or ""))
        await db.commit()


async def control_today() -> dict:
    """Что произошло за сегодня: деньги, люди, подписки, сбои."""
    today = "date(?1, 'localtime') = date('now', 'localtime')"
    async with aiosqlite.connect(DB_PATH) as db:
        async def one(q, args=()):
            async with db.execute(q, args) as cur:
                row = await cur.fetchone()
                return row[0] if row else 0

        pays, amount = 0, 0
        async with db.execute(
            "SELECT COUNT(*), COALESCE(SUM(amount), 0) FROM payments "
            f"WHERE status = 'paid' AND {today.replace('?1', 'COALESCE(paid_at, created_at)')}"
        ) as cur:
            pays, amount = await cur.fetchone()
        return {
            "pays": pays, "amount": amount,
            "refunds": await one(
                "SELECT COUNT(*) FROM payments WHERE status = 'refunded' AND "
                + today.replace("?1", "COALESCE(refunded_at, created_at)")),
            "failed": await one(
                "SELECT COUNT(*) FROM payments WHERE status IN ('canceled','expired','error') "
                "AND " + today.replace("?1", "created_at")),
            "new_users": await one(
                "SELECT COUNT(*) FROM users WHERE " + today.replace("?1", "created_at")),
            "trials": await one(
                "SELECT COUNT(*) FROM activity_log WHERE action = 'ev:trial_approved' AND "
                + today.replace("?1", "created_at")),
            "expired": await one(
                "SELECT COUNT(*) FROM activity_log WHERE action = 'ev:expired' AND "
                + today.replace("?1", "created_at")),
            "tickets": await one(
                "SELECT COUNT(DISTINCT user_id) FROM support_messages "
                "WHERE from_admin = 0 AND " + today.replace("?1", "created_at")),
            "blocked": await one(
                "SELECT COUNT(*) FROM blacklist_log WHERE action IN ('added','readded','banned') "
                "AND " + today.replace("?1", "created_at")),
        }


async def search_users(needle: str, limit: int = 12) -> list:
    """Поиск людей: по ID, @username, имени или имени клиента в панели."""
    needle = (needle or "").strip().lstrip("@")
    if not needle:
        return []
    like = f"%{needle.lower()}%"
    async with aiosqlite.connect(DB_PATH) as db:
        async with db.execute("""
            SELECT u.id, u.first_name, u.username,
                   (SELECT status FROM paid_subs p WHERE p.tg_id = u.id
                    ORDER BY p.id DESC LIMIT 1)
            FROM users u
            WHERE CAST(u.id AS TEXT) LIKE ?
               OR lower(u.username) LIKE ?
               OR lower(u.first_name) LIKE ?
               OR EXISTS (SELECT 1 FROM paid_subs p
                          WHERE p.tg_id = u.id AND lower(p.email) LIKE ?)
            ORDER BY (CAST(u.id AS TEXT) = ?) DESC, u.created_at DESC
            LIMIT ?
        """, (like, like, like, like, needle, int(limit))) as cur:
            return await cur.fetchall()


async def recent_visitors(limit: int = 6) -> list:
    """Кто заходил в бота последним — для быстрых кнопок в поиске."""
    async with aiosqlite.connect(DB_PATH) as db:
        async with db.execute("""
            SELECT a.tg_id, u.first_name, u.username, MAX(a.created_at)
            FROM activity_log a LEFT JOIN users u ON u.id = a.tg_id
            WHERE a.is_admin = 0
            GROUP BY a.tg_id ORDER BY MAX(a.id) DESC LIMIT ?
        """, (int(limit),)) as cur:
            return await cur.fetchall()


async def get_payments_by_day(days: int = 30) -> list[tuple]:
    async with aiosqlite.connect(DB_PATH) as db:
        async with db.execute("""
            SELECT date(created_at,'localtime') as d, COUNT(*) as cnt
            FROM paid_sub_history
            WHERE action = 'payment_confirmed'
              AND created_at >= datetime('now', ?)
            GROUP BY d ORDER BY d ASC
        """, (f"-{days} days",)) as cur:
            return await cur.fetchall()


async def get_users_by_segment(segment: str) -> list[int]:
    """Возвращает tg_id пользователей по сегменту для рассылки."""
    async with aiosqlite.connect(DB_PATH) as db:
        if segment == "all":
            q = "SELECT id FROM users"
        elif segment == "active":
            q = "SELECT DISTINCT tg_id FROM paid_subs WHERE tg_id IS NOT NULL AND status IN ('active','renewal')"
        elif segment == "expired":
            q = "SELECT DISTINCT tg_id FROM paid_subs WHERE tg_id IS NOT NULL AND status = 'expired'"
        elif segment == "trial":
            q = "SELECT DISTINCT tg_id FROM paid_subs WHERE tg_id IS NOT NULL AND times_renewed = 0 AND status IN ('active','renewal')"
        elif segment == "paying":
            q = "SELECT DISTINCT tg_id FROM paid_subs WHERE tg_id IS NOT NULL AND times_renewed > 0"
        elif segment == "no_sub":
            q = "SELECT id FROM users WHERE id NOT IN (SELECT tg_id FROM paid_subs WHERE tg_id IS NOT NULL)"
        else:
            q = "SELECT id FROM users"
        async with db.execute(q) as cur:
            return [r[0] for r in await cur.fetchall()]


async def add_support_message(user_id: int, text: str, from_admin: bool = False,
                              file_id: str | None = None, file_type: str | None = None):
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            "INSERT INTO support_messages (user_id, text, from_admin, is_read, file_id, file_type) VALUES (?, ?, ?, ?, ?, ?)",
            (user_id, text, 1 if from_admin else 0, 1 if from_admin else 0, file_id, file_type),
        )
        await db.commit()


# Подписи-заглушки для сообщений без текста (единый словарь, план §3):
# ключ — file_type из extract_support_message. У document подпись
# зависит от имени файла — шаблон с {name}; остальные — готовые строки.
# Переиспользуется в web/admin_users.py (user_dm); core/admin_dm._preview
# намеренно не сведён сюда — у него свои короткие строчные подписи
# для лог-канала, а не для истории.
SUPPORT_PLACEHOLDERS = {
    "photo": "🖼 Фото",
    "document": "📎 {name}",
    "voice": "🎤 Голосовое сообщение",
    "video": "🎬 Видео",
    "video_note": "⭕ Видеосообщение",
    "audio": "🎵 Аудио",
    "animation": "🎞 GIF",
    "sticker": "🙂 Стикер",
    "location": "📍 Геопозиция",
    "contact": "👤 Контакт",
    "poll": "📊 Опрос",
}

# Текст для сообщения, которое не удалось никак отобразить.
SUPPORT_FALLBACK_TEXT = "📎 Вложение"


def extract_support_message(msg) -> tuple:
    """Сообщение Telegram → (text, file_id, file_type) для support_messages.

    Единый маппинг для всех писателей истории поддержки (support_bot,
    core/admin_dm, web/admin_users): text — всегда непустой (колонка
    NOT NULL), file_type="photo" — картинка, остальное с file_id —
    вложение. Подписи-заглушки — из SUPPORT_PLACEHOLDERS выше.
    Работает и на фейковых объектах (только getattr), без telegram.
    """
    text = getattr(msg, "text", None)
    if text:
        return text, None, None
    caption = getattr(msg, "caption", None) or ""
    photo = getattr(msg, "photo", None)
    if photo:
        fid = getattr(photo[-1], "file_id", None)
        return caption or SUPPORT_PLACEHOLDERS["photo"], fid, "photo"
    document = getattr(msg, "document", None)
    if document:
        name = getattr(document, "file_name", None) or "файл"
        return (caption
                or SUPPORT_PLACEHOLDERS["document"].format(name=name),
                getattr(document, "file_id", None), "document")
    voice = getattr(msg, "voice", None)
    if voice:
        return (SUPPORT_PLACEHOLDERS["voice"],
                getattr(voice, "file_id", None), "voice")
    video = getattr(msg, "video", None)
    if video:
        return (caption or SUPPORT_PLACEHOLDERS["video"],
                getattr(video, "file_id", None), "video")
    video_note = getattr(msg, "video_note", None)
    if video_note:
        return (SUPPORT_PLACEHOLDERS["video_note"],
                getattr(video_note, "file_id", None), "video_note")
    audio = getattr(msg, "audio", None)
    if audio:
        return (caption or SUPPORT_PLACEHOLDERS["audio"],
                getattr(audio, "file_id", None), "audio")
    animation = getattr(msg, "animation", None)
    if animation:
        return (caption or SUPPORT_PLACEHOLDERS["animation"],
                getattr(animation, "file_id", None), "animation")
    sticker = getattr(msg, "sticker", None)
    if sticker:
        return (getattr(sticker, "emoji", None)
                or SUPPORT_PLACEHOLDERS["sticker"],
                getattr(sticker, "file_id", None), "sticker")
    if getattr(msg, "location", None):
        return SUPPORT_PLACEHOLDERS["location"], None, None
    if getattr(msg, "contact", None):
        return SUPPORT_PLACEHOLDERS["contact"], None, None
    if getattr(msg, "poll", None):
        return SUPPORT_PLACEHOLDERS["poll"], None, None
    return SUPPORT_FALLBACK_TEXT, None, None



# Окно best-effort дедупликации реплик (ретраи Telegram): две одинаковые
# записи подряд внутри окна схлопываются в одну. Точная дедупликация
# требует колонки tg_message_id — изменение схемы, вне мандата.
_DEDUP_WINDOW_SECONDS = 30


async def record_support_message(user_id: int, text: str,
                                 from_admin: bool = False,
                                 file_id: str | None = None,
                                 file_type: str | None = None) -> bool:
    """Записать реплику в историю поддержки с защитой от дублей.

    Перед вставкой смотрит последнюю запись юзера: совпали
    (text, file_id, from_admin) и создана в пределах окна —
    вставку пропускаем. Возвращает True при вставке, False при
    пропуске/ошибке. Ошибка записи никогда не бросается наружу:
    доставка сообщения первична, запись — вторична.
    """
    try:
        text = text or SUPPORT_FALLBACK_TEXT
        async with aiosqlite.connect(DB_PATH) as conn:
            async with conn.execute(
                "SELECT text, file_id, from_admin, created_at "
                "FROM support_messages WHERE user_id = ? "
                "ORDER BY id DESC LIMIT 1", (user_id,)) as cur:
                last = await cur.fetchone()
        if last:
            try:
                from datetime import datetime, timezone
                created = datetime.strptime(
                    last[3], "%Y-%m-%d %H:%M:%S").replace(tzinfo=timezone.utc)
                age = (datetime.now(timezone.utc) - created).total_seconds()
            except Exception as e:
                # Битый created_at: дедупликация невозможна, но запись
                # не должна молча терять защиту — пишем в лог и идём
                # дальше без неё (age=None → вставка состоится).
                log.warning("record_support_message user=%s: "
                            "bad created_at %r: %s", user_id, last[3], e)
                age = None
            if (last[0] == text and last[1] == file_id
                    and bool(last[2]) == bool(from_admin)
                    and age is not None and 0 <= age <= _DEDUP_WINDOW_SECONDS):
                return False
        await add_support_message(user_id, text, from_admin, file_id, file_type)
        return True
    except Exception as e:
        log.error("record_support_message user=%s type=%s: %s",
                  user_id, file_type, e)
        return False


async def get_support_messages(user_id: int, page: int = 1):
    offset = (page - 1) * MSGS_PER_PAGE
    async with aiosqlite.connect(DB_PATH) as db:
        async with db.execute(
            "SELECT COUNT(*) FROM support_messages WHERE user_id = ?", (user_id,)
        ) as cur:
            total = (await cur.fetchone())[0]
        async with db.execute("""
            SELECT text, from_admin, datetime(created_at, 'localtime'), file_id, file_type
            FROM support_messages
            WHERE user_id = ?
            ORDER BY created_at ASC, id ASC
            LIMIT ? OFFSET ?
        """, (user_id, MSGS_PER_PAGE, offset)) as cur:
            msgs = await cur.fetchall()
    total_pages = max(1, (total + MSGS_PER_PAGE - 1) // MSGS_PER_PAGE)
    return msgs, total_pages


# ── Тарифы ───────────────────────────────────────────────────────────────────

async def add_tariff(name: str, period_seconds: int, price: int) -> int:
    async with aiosqlite.connect(DB_PATH) as db:
        async with db.execute("SELECT COALESCE(MAX(sort_order), 0) + 1 FROM tariffs") as cur:
            order = (await cur.fetchone())[0]
        cur = await db.execute(
            "INSERT INTO tariffs (name, period_seconds, price, sort_order) VALUES (?, ?, ?, ?)",
            (name, period_seconds, price, order),
        )
        await db.commit()
        return cur.lastrowid


async def list_tariffs(only_active: bool = False) -> list[tuple]:
    q = "SELECT id, name, period_seconds, price, active, sort_order FROM tariffs"
    if only_active:
        q += " WHERE active = 1"
    q += " ORDER BY sort_order ASC, id ASC"
    async with aiosqlite.connect(DB_PATH) as db:
        async with db.execute(q) as cur:
            return await cur.fetchall()


async def last_paid_period(tg_id: int) -> int:
    """Срок из последней удачной оплаты — чтобы подсветить привычный тариф."""
    async with aiosqlite.connect(DB_PATH) as db:
        async with db.execute(
            "SELECT period_seconds FROM payments WHERE tg_id = ? AND status = 'paid' "
            "AND period_seconds IS NOT NULL AND period_seconds > 0 "
            "ORDER BY COALESCE(paid_at, created_at) DESC LIMIT 1", (tg_id,),
        ) as cur:
            row = await cur.fetchone()
    return int(row[0]) if row else 0


async def get_tariff(tariff_id: int) -> tuple | None:
    async with aiosqlite.connect(DB_PATH) as db:
        async with db.execute(
            "SELECT id, name, period_seconds, price, active, sort_order "
            "FROM tariffs WHERE id = ?", (tariff_id,)
        ) as cur:
            return await cur.fetchone()


async def update_tariff_field(tariff_id: int, field: str, value):
    if field not in {"name", "period_seconds", "price", "active", "sort_order"}:
        return
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(f"UPDATE tariffs SET {field} = ? WHERE id = ?", (value, tariff_id))
        await db.commit()


async def delete_tariff(tariff_id: int):
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("DELETE FROM tariffs WHERE id = ?", (tariff_id,))
        await db.commit()


# ── Платежи ──────────────────────────────────────────────────────────────────

async def add_payment(tg_id: int, provider: str, external_id: str, amount: int,
                      period_seconds: int | None, pay_url: str,
                      promo_code: str | None = None,
                      kind: str = "period", extra: int = 0,
                      gift_tg_id: int | None = None) -> int:
    async with aiosqlite.connect(DB_PATH) as db:
        cur = await db.execute("""
            INSERT INTO payments (tg_id, provider, external_id, amount,
                                  period_seconds, promo_code, status, pay_url, kind, extra,
                                  gift_tg_id)
            VALUES (?, ?, ?, ?, ?, ?, 'pending', ?, ?, ?, ?)
        """, (tg_id, provider, external_id, amount, period_seconds, promo_code,
              pay_url, kind, int(extra), gift_tg_id))
        await db.commit()
        return cur.lastrowid


async def get_pending_payments(provider: str | None = None, limit: int = 50) -> list[tuple]:
    """Счета, ожидающие оплаты — их опрашивает фоновая задача."""
    # kind, extra и gift_tg_id в конце: старые распаковки по индексам продолжают работать
    q = """SELECT id, tg_id, provider, external_id, amount, period_seconds,
                  promo_code, created_at, kind, extra, gift_tg_id
           FROM payments WHERE status = 'pending'"""
    params: list = []
    if provider:
        q += " AND provider = ?"
        params.append(provider)
    q += " ORDER BY id ASC LIMIT ?"
    params.append(limit)
    async with aiosqlite.connect(DB_PATH) as db:
        async with db.execute(q, params) as cur:
            return await cur.fetchall()


async def get_payment(payment_id: int) -> tuple | None:
    async with aiosqlite.connect(DB_PATH) as db:
        async with db.execute("""
            SELECT id, tg_id, provider, external_id, amount, period_seconds,
                   promo_code, status, pay_url, created_at, paid_at
            FROM payments WHERE id = ?
        """, (payment_id,)) as cur:
            return await cur.fetchone()


async def get_payment_by_external(external_id: str) -> tuple | None:
    """Счёт по id из платёжной системы — по нему ищет вебхук.

    Колонки — как у get_pending_payments, чтобы найденную строку можно
    было сразу отдать в подтверждение оплаты; статус в конце (индекс 11) —
    для сверки, подтверждение по индексам не трогает.
    """
    async with aiosqlite.connect(DB_PATH) as db:
        async with db.execute("""
            SELECT id, tg_id, provider, external_id, amount, period_seconds,
                   promo_code, created_at, kind, extra, gift_tg_id, status
            FROM payments WHERE external_id = ?
        """, (external_id,)) as cur:
            return await cur.fetchone()


async def get_active_payment(tg_id: int, provider: str) -> tuple | None:
    """Последний неоплаченный счёт юзера — чтобы не плодить дубли."""
    async with aiosqlite.connect(DB_PATH) as db:
        async with db.execute("""
            SELECT id, tg_id, provider, external_id, amount, period_seconds,
                   promo_code, status, pay_url, created_at, kind, extra, gift_tg_id
            FROM payments
            WHERE tg_id = ? AND provider = ? AND status = 'pending'
            ORDER BY id DESC LIMIT 1
        """, (tg_id, provider)) as cur:
            return await cur.fetchone()


async def set_payment_external_id(payment_id: int, external_id: str,
                                pay_url: str | None = None):
    """Ставит id счёта в платёжной системе (и ссылку на оплату).

    Строка создаётся в базе ДО запроса к платёжке: её id едет в
    payload, а по payload колбэк находит счёт обратно. Поэтому
    external_id и ссылка заполняются отдельным UPDATE после создания
    счёта.
    """
    async with aiosqlite.connect(DB_PATH) as db:
        if pay_url is None:
            await db.execute(
                "UPDATE payments SET external_id = ? WHERE id = ?",
                (external_id, payment_id),
            )
        else:
            await db.execute(
                "UPDATE payments SET external_id = ?, pay_url = ? WHERE id = ?",
                (external_id, pay_url, payment_id),
            )
        await db.commit()


async def set_payment_status(payment_id: int, status: str, error: str | None = None):
    async with aiosqlite.connect(DB_PATH) as db:
        if status == "paid":
            await db.execute(
                "UPDATE payments SET status = ?, paid_at = CURRENT_TIMESTAMP, error = ? "
                "WHERE id = ?", (status, error, payment_id)
            )
        else:
            await db.execute(
                "UPDATE payments SET status = ?, error = ? WHERE id = ?",
                (status, error, payment_id)
            )
        await db.commit()


async def claim_payment_paid(payment_id: int) -> bool:
    """Атомарно переводит счёт в «оплачен». True — если перевёл именно этот вызов.

    Один SQL-оператор: кто первым перевёл счёт из pending в paid, тот и
    начисляет. Второй подтверждающий (вебхук + опрос одновременно) получает
    False и ничего не начисляет — двойное продление за один платёж
    невозможно. Зеркало claim_refund.
    """
    async with aiosqlite.connect(DB_PATH) as db:
        cur = await db.execute(
            "UPDATE payments SET status = 'paid', paid_at = CURRENT_TIMESTAMP "
            "WHERE id = ? AND status = 'pending'", (payment_id,),
        )
        await db.commit()
        return (cur.rowcount or 0) > 0


async def record_payment_credit(payment_id: int, tg_id: int, amount: int,
                               seconds: int) -> bool:
    """Пишет начисление в журнал. True — если записал, False — уже есть.

    INSERT OR IGNORE + первичный ключ по payment_id: второе начисление за
    тот же счёт не запишется никогда.
    """
    async with aiosqlite.connect(DB_PATH) as db:
        cur = await db.execute(
            "INSERT OR IGNORE INTO payment_credits "
            "(payment_id, tg_id, amount, seconds) VALUES (?, ?, ?, ?)",
            (payment_id, tg_id, amount, int(seconds or 0)),
        )
        await db.commit()
        return (cur.rowcount or 0) > 0


async def get_payment_credit(payment_id: int) -> tuple | None:
    """Запись журнала начислений по счёту: (payment_id, tg_id, amount, seconds)."""
    async with aiosqlite.connect(DB_PATH) as db:
        async with db.execute(
            "SELECT payment_id, tg_id, amount, seconds FROM payment_credits "
            "WHERE payment_id = ?", (payment_id,),
        ) as cur:
            return await cur.fetchone()


async def count_payment_credits(payment_id: int) -> int:
    """Сколько начислений записано за счёт — в норме 0 или 1."""
    async with aiosqlite.connect(DB_PATH) as db:
        async with db.execute(
            "SELECT COUNT(*) FROM payment_credits WHERE payment_id = ?",
            (payment_id,),
        ) as cur:
            row = await cur.fetchone()
            return int(row[0]) if row else 0


async def expire_stale_payments(minutes: int = 60) -> int:
    """Гасит счета, по которым так и не заплатили.

    Счёт в платёжной системе живёт ограниченное время (у Platega —
    15 минут), после чего опрашивать его бессмысленно. Берём запас
    вдвое, чтобы не потерять оплату, подтверждённую у самого края срока.
    """
    async with aiosqlite.connect(DB_PATH) as db:
        cur = await db.execute("""
            UPDATE payments SET status = 'expired'
            WHERE status = 'pending'
              AND created_at < datetime('now', ?)
        """, (f"-{minutes} minutes",))
        await db.commit()
        return cur.rowcount or 0


async def payments_summary() -> dict:
    """Сводка по деньгам. Считаем только фактически оплаченные счета."""
    async def _row(db, q, params=()):
        async with db.execute(q, params) as cur:
            return await cur.fetchone()

    # суммы — нетто: частичные возвраты вычтены (раньше платёж с
    # частичным возвратом шёл в итоги целиком)
    paid = "status = 'paid'"
    _net = "amount - COALESCE(partial_refunded, 0)"
    async with aiosqlite.connect(DB_PATH) as db:
        def period(expr):
            return (f"SELECT COUNT(*), COALESCE(SUM({_net}), 0) FROM payments "
                    f"WHERE {paid} AND {expr}")

        today = await _row(db, period(
            "date(COALESCE(paid_at, created_at), 'localtime') = date('now', 'localtime')"))
        week = await _row(db, period(
            "COALESCE(paid_at, created_at) >= datetime('now', '-7 days')"))
        month = await _row(db, period(
            "COALESCE(paid_at, created_at) >= datetime('now', '-30 days')"))
        total = await _row(db, f"SELECT COUNT(*), COALESCE(SUM({_net}), 0) FROM payments WHERE {paid}")
        pending = await _row(db, "SELECT COUNT(*), COALESCE(SUM(amount), 0) FROM payments WHERE status = 'pending'")
        failed = await _row(db, "SELECT COUNT(*) FROM payments WHERE status IN ('canceled','expired','error')")
        refunds = await _row(db, "SELECT COUNT(*), COALESCE(SUM(amount), 0) FROM payments WHERE status IN ('refunded','refund_pending','chargebacked')")
        partial = await _row(db, f"SELECT COUNT(*), COALESCE(SUM(partial_refunded), 0) FROM payments WHERE {paid} AND partial_refunded > 0")

        async with db.execute(
            f"SELECT provider, COUNT(*), COALESCE(SUM({_net}), 0) FROM payments "
            f"WHERE {paid} GROUP BY provider ORDER BY 3 DESC"
        ) as cur:
            by_provider = await cur.fetchall()

        async with db.execute(
            f"SELECT COUNT(DISTINCT tg_id) FROM payments WHERE {paid}"
        ) as cur:
            payers = (await cur.fetchone())[0]

    cnt_total, sum_total = total
    return {
        "today": today, "week": week, "month": month,
        "total_count": cnt_total, "total_sum": sum_total,
        "pending_count": pending[0], "pending_sum": pending[1],
        "failed_count": failed[0],
        # возвратов: полные (счета) + частичные (суммы по оплаченным)
        "refund_count": refunds[0] + partial[0],
        "refund_sum": refunds[1] + partial[1],
        "by_provider": by_provider,
        "payers": payers,
        "avg": round(sum_total / cnt_total) if cnt_total else 0,
    }


async def dashboard_series(days: int = 30) -> dict:
    """Ряды для графиков дашборда за последние N дней (N ≤ 30).

    Выручка — нетто, как в payments_summary(): только оплаченные счета,
    частичные возвраты вычтены, полные возвраты не считаются вовсе.
    Пустые дни добиваются нулями, чтобы график не рвался."""
    import datetime as _dt

    days = max(1, min(int(days), 30))
    today = _dt.date.today()
    labels = [(today - _dt.timedelta(days=i)).isoformat()
              for i in range(days - 1, -1, -1)]
    start = labels[0]
    _net = "amount - COALESCE(partial_refunded, 0)"
    async with aiosqlite.connect(DB_PATH) as db:
        async with db.execute(
            "SELECT date(COALESCE(paid_at, created_at), 'localtime'), "
            f"COALESCE(SUM({_net}), 0) FROM payments WHERE status = 'paid' "
            "AND date(COALESCE(paid_at, created_at), 'localtime') >= ? "
            "GROUP BY 1", (start,)) as cur:
            revenue = {d: int(v) for d, v in await cur.fetchall()}
        async with db.execute(
            "SELECT date(created_at, 'localtime'), COUNT(*) FROM users "
            "WHERE date(created_at, 'localtime') >= ? GROUP BY 1",
            (start,)) as cur:
            users = {d: int(v) for d, v in await cur.fetchall()}
        async with db.execute(
            "SELECT status, COUNT(*) FROM paid_subs GROUP BY status"
        ) as cur:
            by_status = [(s, int(c)) for s, c in await cur.fetchall()]
        # Срок тарифа: период ПОСЛЕДНЕЙ оплаты каждой подписки.
        # Раньше группировали по ind_pay_period — индивидуальному
        # периоду из настроек, который у всех оказался одинаковым
        # (60 дн.), и график врал. Подписки без оплат — срок 0 (триал).
        async with db.execute(
            "SELECT tg_id, period_seconds FROM payments "
            "WHERE status = 'paid' "
            "ORDER BY COALESCE(paid_at, created_at) DESC, id DESC"
        ) as cur:
            latest_period = {}
            for tg_id, period in await cur.fetchall():
                latest_period.setdefault(tg_id, period)
        async with db.execute("SELECT tg_id FROM paid_subs") as cur:
            sub_owners = [r[0] for r in await cur.fetchall()]
    from collections import Counter
    _terms = Counter()
    for tg_id in sub_owners:
        period = latest_period.get(tg_id)
        _terms[int(period) // 86400 if period else 0] += 1
    by_term = sorted(_terms.items())
    return {
        "days": days,
        "revenue": [{"date": d, "sum": revenue.get(d, 0)} for d in labels],
        "users": [{"date": d, "count": users.get(d, 0)} for d in labels],
        "by_status": [{"status": s, "count": c} for s, c in by_status],
        "by_term": [{"term_days": t, "count": c} for t, c in by_term],
    }


async def admin_list_paid_subs(page: int = 1, per_page: int = 25,
                               q: str = "", status: str = "") -> tuple[list, int]:
    """Все платные подписки для админки: поиск + фильтр по статусу + страницы.

    Строка: колонки в порядке web.admin_users._paid_sub_dict (как
    paidsub.storage.get_paid_sub_by_tg_id) + имя и username юзера
    (два последних поля). НЕ использовать SELECT * — физический порядок
    колонок в таблице другой, и _paid_sub_dict тогда врёт.
    Поиск: цифры — по tg_id или id подписки, иначе — по имени, username,
    email. Сортировка — новые подписки первыми.
    """
    page = max(1, int(page))
    per_page = max(1, min(int(per_page), 25))
    offset = (page - 1) * per_page
    q = (q or "").strip()
    status = (status or "").strip()
    where = []
    params: list = []
    if status:
        where.append("s.status = ?")
        params.append(status)
    if q:
        like = f"%{q.lower()}%"
        if q.isdigit():
            where.append("(s.tg_id = ? OR s.id = ? OR lower(u.username) LIKE ?"
                         " OR lower(u.first_name) LIKE ? OR lower(s.email) LIKE ?)")
            params.extend([int(q), int(q), like, like, like])
        else:
            where.append("(lower(u.username) LIKE ? OR lower(u.first_name) LIKE ?"
                         " OR lower(s.email) LIKE ?)")
            params.extend([like, like, like])
    where_sql = ("WHERE " + " AND ".join(where)) if where else ""
    cols = ("s.id, s.tg_id, s.email, s.uuid, s.sub_id, s.sub_url, s.expire_date,"
            " s.limit_ip, s.limit_hwid, s.total_gb, s.created_at, s.status,"
            " s.times_renewed, s.ind_trial_period, s.ind_pay_period,"
            " s.ind_renew_time, s.ind_price, s.ind_pay_url,"
            " s.extra_devices, s.lte_gb, s.lte_fallback_month,"
            " u.first_name, u.username")
    async with aiosqlite.connect(DB_PATH) as db:
        async with db.execute(
            f"SELECT COUNT(*) FROM paid_subs s LEFT JOIN users u ON u.id = s.tg_id "
            f"{where_sql}", params) as cur:
            total = (await cur.fetchone())[0]
        async with db.execute(
            f"""SELECT {cols} FROM paid_subs s
                LEFT JOIN users u ON u.id = s.tg_id
                {where_sql}
                ORDER BY (s.status IN ('active', 'renewal')) DESC,
                         (substr(s.expire_date, 7, 4) || substr(s.expire_date, 4, 2)
                          || substr(s.expire_date, 1, 2) || substr(s.expire_date, 11)) ASC,
                         s.id DESC
                LIMIT ? OFFSET ?""", (*params, per_page, offset)) as cur:
            rows = await cur.fetchall()
    return rows, max(1, (total + per_page - 1) // per_page)


async def admin_list_users(page: int = 1, per_page: int = 25,
                           q: str = "") -> tuple[list, int]:
    """Все пользователи для админки: поиск + страницы.

    Строка: tg_id, имя, username, статус последней подписки, created_at.
    Поиск — как search_users: цифры — по tg_id, иначе — по имени, username
    или email подписки. Сортировка — новые сверху.
    """
    page = max(1, int(page))
    per_page = max(1, min(int(per_page), 25))
    offset = (page - 1) * per_page
    q = (q or "").strip()
    where = ""
    params: list = []
    if q:
        like = f"%{q.lower()}%"
        where = """WHERE CAST(u.id AS TEXT) LIKE ?
               OR lower(u.username) LIKE ?
               OR lower(u.first_name) LIKE ?
               OR EXISTS (SELECT 1 FROM paid_subs p
                          WHERE p.tg_id = u.id AND lower(p.email) LIKE ?)"""
        params = [like, like, like, like]
    cols = """u.id, u.first_name, u.username,
              (SELECT status FROM paid_subs p WHERE p.tg_id = u.id
               ORDER BY p.id DESC LIMIT 1), u.created_at"""
    async with aiosqlite.connect(DB_PATH) as db:
        async with db.execute(
                f"SELECT COUNT(*) FROM users u {where}", params) as cur:
            total = (await cur.fetchone())[0]
        async with db.execute(f"""SELECT {cols} FROM users u
                {where}
                ORDER BY u.created_at DESC, u.id DESC
                LIMIT ? OFFSET ?""", (*params, per_page, offset)) as cur:
            rows = await cur.fetchall()
    return rows, max(1, (total + per_page - 1) // per_page)


def _expire_to_iso(expire_date) -> str | None:
    """expire_date из paid_subs («dd.mm.yyyy hh:mm:ss») → ISO
    «yyyy-mm-dd hh:mm:ss». Что не парсится — вернуть как есть."""
    if not expire_date:
        return None
    import datetime as _dt
    text = str(expire_date).strip()
    for fmt in ("%d.%m.%Y %H:%M:%S", "%d.%m.%Y %H:%M", "%d.%m.%Y"):
        try:
            return _dt.datetime.strptime(text, fmt).strftime("%Y-%m-%d %H:%M:%S")
        except ValueError:
            continue
    return text


async def dashboard_paid_subs(page: int = 1, per_page: int = 25) -> tuple[list, int]:
    """Платные подписки для дашборда: ОДНА строка на подписку (не на оплату).

    Раньше список строился от таблицы payments — одна строка на каждый
    оплаченный счёт: у юзера с пятью оплатами было пять «подписок»-дублей,
    а дата истечения подтягивалась текущей и не билась со сроком строки.
    Теперь: подписки, у которых есть хотя бы одна оплата; сумма, срок и
    дата — от ПОСЛЕДНЕЙ оплаты; статус и истечение — самой подписки.
    Сортировка — по дате последней оплаты, свежие сверху.

    Строка: id подписки, tg_id, имя, username, сумма нетто последней
    оплаты, её срок (секунды), дата оплаты (ISO, локальное время),
    дата истечения подписки (ISO), статус подписки."""
    page = max(1, int(page))
    per_page = max(1, min(int(per_page), 25))
    async with aiosqlite.connect(DB_PATH) as db:
        async with db.execute(
            "SELECT tg_id, amount - COALESCE(partial_refunded, 0), "
            "period_seconds, datetime(COALESCE(paid_at, created_at), 'localtime'), "
            "COALESCE(paid_at, created_at) FROM payments "
            "WHERE status = 'paid' "
            "ORDER BY COALESCE(paid_at, created_at) DESC, id DESC"
        ) as cur:
            latest_pay = {}
            for tg_id, amount, period, paid_iso, paid_raw in await cur.fetchall():
                latest_pay.setdefault(tg_id, (amount, period, paid_iso, paid_raw))
        async with db.execute(
            "SELECT s.id, s.tg_id, u.first_name, u.username, s.expire_date, s.status "
            "FROM paid_subs s LEFT JOIN users u ON u.id = s.tg_id"
        ) as cur:
            subs = await cur.fetchall()
    rows = []
    for sub_id, tg_id, first_name, username, expire_date, status in subs:
        pay = latest_pay.get(tg_id)
        if not pay:
            continue
        amount, period, paid_iso, paid_raw = pay
        rows.append((sub_id, tg_id, first_name, username, amount, period,
                     paid_iso, _expire_to_iso(expire_date), status, paid_raw))
    rows.sort(key=lambda r: (r[9] or "",), reverse=True)
    total_pages = max(1, (len(rows) + per_page - 1) // per_page)
    page = min(page, total_pages)
    offset = (page - 1) * per_page
    return [r[:9] for r in rows[offset:offset + per_page]], total_pages


async def dashboard_expiring(days: int = 3, limit: int = 50) -> list:
    """Активные подписки, истекающие в ближайшие N дней. Сортировка —
    по дате истечения, самые скорые первыми.

    ВНИМАНИЕ: expire_date в paid_subs хранится ТЕКСТОМ «dd.mm.yyyy
    hh:mm:ss», поэтому datetime(expire_date) даёт NULL и сравнивать
    напрямую нельзя (так список и пустовал). Сравниваем по переставленному
    ключу «yyyy-mm-dd hh:mm:ss» — тот же приём, что _EXP_KEY в
    paidsub.storage. Ключ же и возвращаем как expire_date (это ISO)."""
    days = max(1, min(int(days), 30))
    key = ("substr(s.expire_date, 7, 4) || '-' || substr(s.expire_date, 4, 2) "
           "|| '-' || substr(s.expire_date, 1, 2) || substr(s.expire_date, 11)")
    async with aiosqlite.connect(DB_PATH) as db:
        async with db.execute(
            "SELECT s.id, s.tg_id, u.first_name, u.username, "
            f"{key}, s.status FROM paid_subs s "
            "LEFT JOIN users u ON u.id = s.tg_id "
            "WHERE s.status IN ('active', 'renewal') "
            f"AND {key} > strftime('%Y-%m-%d %H:%M:%S', 'now', 'localtime') "
            f"AND {key} <= strftime('%Y-%m-%d %H:%M:%S', 'now', 'localtime', ?) "
            f"ORDER BY {key} ASC LIMIT ?",
            (f"+{days} days", limit)) as cur:
            return await cur.fetchall()


# ── Серверы (расходы) ────────────────────────────────────────────────────────

async def add_server(name: str, price_rub: int, pay_day: int) -> int:
    """Новый сервер в учёте расходов. Возвращает его id."""
    async with aiosqlite.connect(DB_PATH) as db:
        cur = await db.execute(
            "INSERT INTO servers (name, price_rub, pay_day) VALUES (?, ?, ?)",
            (name.strip(), int(price_rub), int(pay_day)),
        )
        await db.commit()
        return cur.lastrowid


async def list_servers(only_active: bool = True) -> list[tuple]:
    """Серверы: id, name, price_rub, pay_day, active. Сортировка — по дню оплаты."""
    q = "SELECT id, name, price_rub, pay_day, active FROM servers"
    if only_active:
        q += " WHERE active = 1"
    q += " ORDER BY pay_day, name"
    async with aiosqlite.connect(DB_PATH) as db:
        async with db.execute(q) as cur:
            return await cur.fetchall()


async def get_server(server_id: int) -> tuple | None:
    async with aiosqlite.connect(DB_PATH) as db:
        async with db.execute(
            "SELECT id, name, price_rub, pay_day, active FROM servers WHERE id = ?",
            (server_id,),
        ) as cur:
            return await cur.fetchone()


async def update_server_field(server_id: int, field: str, value) -> None:
    """Правит одно поле сервера: name, price_rub или pay_day."""
    if field not in ("name", "price_rub", "pay_day"):
        raise ValueError(field)
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            f"UPDATE servers SET {field} = ? WHERE id = ?", (value, server_id)
        )
        await db.commit()


async def delete_server(server_id: int) -> None:
    """Мягкое удаление: сервер скрывается из списка, история оплат остаётся."""
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("UPDATE servers SET active = 0 WHERE id = ?", (server_id,))
        await db.commit()


async def set_server_payment(server_id: int, period: str, status: str,
                             marked_by: int | None = None) -> None:
    """Отметка об оплате сервера за месяц 'YYYY-MM': 'paid' или 'unpaid'."""
    if status not in ("paid", "unpaid"):
        raise ValueError(status)
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            "INSERT INTO server_payments (server_id, period, status, marked_by)"
            " VALUES (?, ?, ?, ?)"
            " ON CONFLICT(server_id, period) DO UPDATE"
            " SET status = excluded.status, marked_at = CURRENT_TIMESTAMP,"
            "     marked_by = excluded.marked_by",
            (server_id, period, status, marked_by),
        )
        await db.commit()


async def get_server_payment(server_id: int, period: str) -> str | None:
    """Статус оплаты сервера за месяц: 'paid' / 'unpaid' / None (не отмечен)."""
    async with aiosqlite.connect(DB_PATH) as db:
        async with db.execute(
            "SELECT status FROM server_payments WHERE server_id = ? AND period = ?",
            (server_id, period),
        ) as cur:
            row = await cur.fetchone()
            return row[0] if row else None


async def servers_with_status(period: str) -> list[dict]:
    """Активные серверы со статусом оплаты за месяц."""
    rows = await list_servers()
    out = []
    for sid, name, price, day, _active in rows:
        out.append({
            "id": sid, "name": name, "price": price, "day": day,
            "status": await get_server_payment(sid, period),
        })
    return out


async def get_digest_stats() -> dict:
    """Цифры для утренней сводки: вчерашний день нетто.

    Выручка — из таблицы платежей (оплаченные минус частичные
    возвраты, полностью возвращённые исключены); возвраты — по дате
    refunded_at. Даты — местное время сервера.
    """
    async with aiosqlite.connect(DB_PATH) as db:
        async def _one(q, params=()):
            async with db.execute(q, params) as cur:
                row = await cur.fetchone()
                return row[0] if row else 0

        y = "date('now', '-1 day', 'localtime')"
        revenue_y = await _one(
            "SELECT COALESCE(SUM(amount - COALESCE(partial_refunded, 0)), 0)"
            " FROM payments WHERE status = 'paid'"
            f" AND date(COALESCE(paid_at, created_at), 'localtime') = {y}")
        pays_y = await _one(
            "SELECT COUNT(*) FROM payments WHERE status = 'paid'"
            f" AND date(COALESCE(paid_at, created_at), 'localtime') = {y}")
        users_y = await _one(
            "SELECT COUNT(*) FROM users"
            f" WHERE date(created_at, 'localtime') = {y}")
        refunds_y = await _one(
            "SELECT COALESCE(SUM(amount), 0) FROM payments"
            " WHERE status IN ('refunded', 'chargebacked')"
            f" AND date(refunded_at, 'localtime') = {y}")
    return {
        "revenue_yesterday": int(revenue_y),
        "payments_yesterday": int(pays_y),
        "users_yesterday": int(users_y),
        "refunds_yesterday": int(refunds_y),
    }


async def refunds_total() -> tuple[int, int]:
    """Возвраты за всё время: (полные, частичные).

    Полные — суммы счетов в статусе refunded/chargebacked; частичные —
    накопленные partial_refunded по оплаченным счетам. Нужно, чтобы
    выручка считалась нетто: раньше возвраты нигде не вычитались,
    и платёж с частичным возвратом шёл в чистую прибыль целиком.
    """
    async with aiosqlite.connect(DB_PATH) as db:
        async with db.execute(
            "SELECT COALESCE(SUM(amount), 0) FROM payments"
            " WHERE status IN ('refunded', 'chargebacked')"
        ) as cur:
            full = (await cur.fetchone())[0]
        async with db.execute(
            "SELECT COALESCE(SUM(partial_refunded), 0) FROM payments"
            " WHERE status = 'paid'"
        ) as cur:
            partial = (await cur.fetchone())[0]
    return int(full), int(partial)


async def finance_summary(period: str) -> dict:
    """Доходы и расходы за календарный месяц 'YYYY-MM'.

    Доходы — фактически оплаченные счета (по дате оплаты, местное время
    сервера) НЕТТО: частичные возвраты вычтены, полностью возвращённые
    счета исключены. Расходы — активные серверы из учёта; оплаченные —
    по отметкам. Период возвратов — по дате оплаты счёта, чтобы цифры
    месяца сходились: income = income_gross - refunds.
    """
    async with aiosqlite.connect(DB_PATH) as db:
        async with db.execute(
            "SELECT COALESCE(SUM(amount - COALESCE(partial_refunded, 0)), 0)"
            " FROM payments WHERE status = 'paid'"
            " AND strftime('%Y-%m', COALESCE(paid_at, created_at), 'localtime') = ?",
            (period,),
        ) as cur:
            income = (await cur.fetchone())[0]
        async with db.execute(
            "SELECT COALESCE(SUM(amount), 0) FROM payments"
            " WHERE status IN ('refunded', 'chargebacked')"
            " AND strftime('%Y-%m', COALESCE(paid_at, created_at), 'localtime') = ?",
            (period,),
        ) as cur:
            full_refunds = (await cur.fetchone())[0]
        async with db.execute(
            "SELECT COALESCE(SUM(partial_refunded), 0) FROM payments"
            " WHERE status = 'paid'"
            " AND strftime('%Y-%m', COALESCE(paid_at, created_at), 'localtime') = ?",
            (period,),
        ) as cur:
            partial_refunds = (await cur.fetchone())[0]
        async with db.execute(
            "SELECT COALESCE(SUM(price_rub), 0) FROM servers WHERE active = 1"
        ) as cur:
            expenses = (await cur.fetchone())[0]
        async with db.execute(
            "SELECT COALESCE(SUM(s.price_rub), 0) FROM server_payments sp"
            " JOIN servers s ON s.id = sp.server_id"
            " WHERE sp.period = ? AND sp.status = 'paid' AND s.active = 1",
            (period,),
        ) as cur:
            paid = (await cur.fetchone())[0]
        async with db.execute(
            "SELECT COALESCE(SUM(s.price_rub), 0) FROM server_payments sp"
            " JOIN servers s ON s.id = sp.server_id"
            " WHERE sp.period = ? AND sp.status = 'unpaid' AND s.active = 1",
            (period,),
        ) as cur:
            unpaid = (await cur.fetchone())[0]
    refunds = int(full_refunds) + int(partial_refunds)
    return {
        "income": income,
        "income_gross": int(income) + refunds,
        "refunds": refunds,
        "expenses": expenses,
        "expenses_paid": paid,
        "expenses_unpaid": unpaid,
        "profit": income - expenses,
    }


async def list_reconcile_payments(days: int = 60,
                                    limit: int = 40) -> list[tuple]:
    """Счета Platega за последние дни — для сверки с платёжной системой.

    Возвращает (id, tg_id, external_id, amount, status, partial_refunded,
    paid_at). Ручные счета (manual-*) исключены: их в Platega нет.
    """
    async with aiosqlite.connect(DB_PATH) as db:
        async with db.execute(
            "SELECT id, tg_id, external_id, amount, status,"
            " COALESCE(partial_refunded, 0), paid_at"
            " FROM payments"
            " WHERE provider = 'platega' AND external_id IS NOT NULL"
            " AND external_id NOT LIKE 'manual-%'"
            " AND created_at >= datetime('now', ?)"
            " ORDER BY id DESC LIMIT ?",
            (f"-{int(days)} days", int(limit)),
        ) as cur:
            return await cur.fetchall()


async def get_payment_money(payment_id: int) -> tuple[int, str | None]:
    """(частично возвращено, когда полностью возвращён) для карточки счёта."""
    async with aiosqlite.connect(DB_PATH) as db:
        async with db.execute(
            "SELECT COALESCE(partial_refunded, 0), refunded_at FROM payments"
            " WHERE id = ?",
            (payment_id,),
        ) as cur:
            row = await cur.fetchone()
    return (row[0], row[1]) if row else (0, None)


async def list_payments(page: int = 1, status: str = "paid",
                        per_page: int = 25) -> tuple[list, int]:
    """Платежи с пагинацией. status='all' — все подряд."""
    offset = (page - 1) * per_page
    where, params = "", []
    if status == "paid":
        where = "WHERE p.status = 'paid'"
    elif status == "pending":
        where = "WHERE p.status = 'pending'"
    elif status == "failed":
        where = "WHERE p.status IN ('canceled','expired','error')"
    elif status == "refunds":
        where = "WHERE p.status IN ('refunded','refund_pending','chargebacked')"

    async with aiosqlite.connect(DB_PATH) as db:
        async with db.execute(f"SELECT COUNT(*) FROM payments p {where}", params) as cur:
            total = (await cur.fetchone())[0]
        async with db.execute(f"""
            SELECT p.id, p.tg_id, p.provider, p.amount, p.status,
                   datetime(COALESCE(p.paid_at, p.created_at), 'localtime') AS ts,
                   u.first_name, u.username, p.promo_code, p.period_seconds
            FROM payments p
            LEFT JOIN users u ON u.id = p.tg_id
            {where}
            ORDER BY p.id DESC LIMIT ? OFFSET ?
        """, params + [per_page, offset]) as cur:
            rows = await cur.fetchall()
    return rows, max(1, (total + per_page - 1) // per_page)


# Периоды экрана «Оплаты по периодам». Выражения дат — те же, что в
# payments_summary(), чтобы итоги периода сходились со сводкой:
# день — сегодня (localtime), неделя/месяц — последние 7/30 дней от
# текущего момента, свой период — даты включительно (localtime).
_PAY_PERIOD_EXPR = {
    "day": ("date(COALESCE(p.paid_at, p.created_at), 'localtime') "
            "= date('now', 'localtime')", ()),
    "week": ("COALESCE(p.paid_at, p.created_at) >= datetime('now', '-7 days')", ()),
    "month": ("COALESCE(p.paid_at, p.created_at) >= datetime('now', '-30 days')", ()),
    "all": ("1 = 1", ()),
}


async def payments_period(period: str, page: int = 1, per_page: int = 25,
                          start: str | None = None,
                          end: str | None = None) -> dict:
    """Полный список оплаченных счетов за период + итоги.

    period: day | week | month | all | custom (custom — start/end
    'YYYY-MM-DD', включительно). Суммы нетто: частичные возвраты
    вычтены, как в payments_summary(). Возвраты периода отдельной
    цифрой: полные возвраты счетов + частичные по оплаченным.
    """
    if period == "custom":
        expr = ("date(COALESCE(p.paid_at, p.created_at), 'localtime') "
                "BETWEEN ? AND ?")
        params = [start, end]
    else:
        expr, fixed = _PAY_PERIOD_EXPR.get(period, _PAY_PERIOD_EXPR["all"])
        params = list(fixed)
    _net = "p.amount - COALESCE(p.partial_refunded, 0)"
    offset = (page - 1) * per_page
    async with aiosqlite.connect(DB_PATH) as db:
        async with db.execute(
            f"SELECT COUNT(*), COALESCE(SUM({_net}), 0) FROM payments p "
            f"WHERE p.status = 'paid' AND {expr}", params,
        ) as cur:
            count, net_sum = await cur.fetchone()
        async with db.execute(
            "SELECT COUNT(*), COALESCE(SUM(p.amount), 0) FROM payments p "
            "WHERE p.status IN ('refunded','refund_pending','chargebacked') "
            f"AND {expr}", params,
        ) as cur:
            full_refunds = await cur.fetchone()
        async with db.execute(
            "SELECT COUNT(*), COALESCE(SUM(p.partial_refunded), 0) "
            "FROM payments p WHERE p.status = 'paid' "
            f"AND p.partial_refunded > 0 AND {expr}", params,
        ) as cur:
            partial_refunds = await cur.fetchone()
        async with db.execute(f"""
            SELECT p.id, p.tg_id, p.provider, p.amount, p.status,
                   datetime(COALESCE(p.paid_at, p.created_at), 'localtime') AS ts,
                   u.first_name, u.username, p.promo_code, p.period_seconds,
                   COALESCE(p.partial_refunded, 0)
            FROM payments p
            LEFT JOIN users u ON u.id = p.tg_id
            WHERE p.status = 'paid' AND {expr}
            ORDER BY p.id DESC LIMIT ? OFFSET ?
        """, params + [per_page, offset]) as cur:
            rows = await cur.fetchall()
    return {
        "rows": rows,
        "count": count,
        "net_sum": net_sum,
        "refund_count": full_refunds[0] + partial_refunds[0],
        "refund_sum": full_refunds[1] + partial_refunds[1],
        "total_pages": max(1, (count + per_page - 1) // per_page),
    }


async def get_payment_full(payment_id: int) -> tuple | None:
    async with aiosqlite.connect(DB_PATH) as db:
        async with db.execute("""
            SELECT p.id, p.tg_id, p.provider, p.external_id, p.amount,
                   p.period_seconds, p.promo_code, p.status, p.pay_url,
                   p.error, datetime(p.created_at, 'localtime'), datetime(p.paid_at, 'localtime'),
                   u.first_name, u.username
            FROM payments p
            LEFT JOIN users u ON u.id = p.tg_id
            WHERE p.id = ?
        """, (payment_id,)) as cur:
            return await cur.fetchone()


async def user_payments(tg_id: int, limit: int = 10) -> tuple[list, int, int]:
    """Оплаты конкретного юзера: строки, всего оплат, сумма."""
    async with aiosqlite.connect(DB_PATH) as db:
        async with db.execute(
            "SELECT COUNT(*), COALESCE(SUM(amount - COALESCE(partial_refunded, 0)), 0) "
            "FROM payments WHERE tg_id = ? AND status = 'paid'", (tg_id,)
        ) as cur:
            cnt, total = await cur.fetchone()
        async with db.execute("""
            SELECT id, provider, amount, status,
                   datetime(COALESCE(paid_at, created_at), 'localtime'), promo_code
            FROM payments WHERE tg_id = ?
            ORDER BY id DESC LIMIT ?
        """, (tg_id, limit)) as cur:
            rows = await cur.fetchall()
    return rows, cnt, total


async def claim_refund(payment_id: int) -> bool:
    """Переводит платёж в «возвращён». True — если перевёл именно этот вызов.

    Атомарный переход не даёт отозвать срок дважды за один возврат.
    """
    async with aiosqlite.connect(DB_PATH) as db:
        cur = await db.execute(
            "UPDATE payments SET status = 'refunded', refunded_at = CURRENT_TIMESTAMP "
            "WHERE id = ? AND status != 'refunded'", (payment_id,),
        )
        await db.commit()
        return (cur.rowcount or 0) > 0


async def get_refund_revoke(payment_id: int):
    async with aiosqlite.connect(DB_PATH) as db:
        async with db.execute(
            "SELECT refund_revoke FROM payments WHERE id = ?", (payment_id,)
        ) as cur:
            r = await cur.fetchone()
    return r[0] if r else None


async def set_refund_revoke(payment_id: int, revoke: int):
    """Запоминает выбор админа при запуске возврата: отзывать ли срок."""
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            "UPDATE payments SET refund_revoke = ? WHERE id = ?",
            (int(revoke), payment_id),
        )
        await db.commit()


async def set_partial_refunded(payment_id: int, amount: int):
    """Записывает итоговую сумму частичных возвратов по счёту
    (refundedAmount у Platega — накопительная). Платёж при этом
    остаётся оплаченным."""
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            "UPDATE payments SET partial_refunded = ? WHERE id = ?",
            (int(amount), payment_id),
        )
        await db.commit()


# ── Журнал действий ──────────────────────────────────────────────────────────

async def log_activity(tg_id: int, action: str, details: str | None = None,
                       is_admin: bool = False):
    """Одна запись журнала. Ошибки глотаем: журнал не должен ломать бота."""
    try:
        async with aiosqlite.connect(DB_PATH) as db:
            await db.execute(
                "INSERT INTO activity_log (tg_id, is_admin, action, details) VALUES (?, ?, ?, ?)",
                (tg_id, 1 if is_admin else 0, str(action)[:120],
                 str(details)[:200] if details else None),
            )
            await db.commit()
    except Exception:
        pass


# ── Журнал ошибок ────────────────────────────────────────────────────────────

_SECRET_RE = None


def _sanitize_error_text(text: str | None, limit: int = 500) -> str | None:
    """Чистит текст ошибки перед записью в журнал: пароли, токены, ключи
    и заголовки авторизации заменяются на <скрыто>. Текст сообщений,
    адреса и содержимое ответов сюда не попадают вовсе — их не передают
    вызывающие места, а не этот фильтр."""
    import re
    if text is None:
        return None
    global _SECRET_RE
    if _SECRET_RE is None:
        _SECRET_RE = re.compile(
            r"(?i)(token|secret|password|passwd|pwd|api[-_]?key|apikey|"
            r"auth|authorization|bearer|session|private[-_]?key)"
            r"(\s*[:=]\s*|\s+)([\"']?)([^\s\"',;}]+)")
    out = _SECRET_RE.sub(r"\1\2\3<скрыто>", str(text))
    return out[:limit]


async def log_error(source: str, level: str = "error", message: str = "",
                    details: str | None = None, tg_id: int | None = None) -> bool:
    """Одна запись журнала ошибок. Одинаковые ошибки чаще раза в 10 минут
    не пишутся — иначе опрос платёжки при лежащем API завалил бы журнал
    одинаковыми строками. Ошибки глотаем: журнал не должен ломать бота."""
    try:
        msg = (_sanitize_error_text(str(message), 300) or "").strip()
        if not msg:
            return False
        det = _sanitize_error_text(details, 500) if details else None
        lvl = level if level in ("error", "warning") else "error"
        async with aiosqlite.connect(DB_PATH) as db:
            async with db.execute(
                "SELECT COUNT(*) FROM error_log WHERE source = ? AND level = ? "
                "AND message = ? AND created_at > datetime('now', '-10 minutes')",
                (source, lvl, msg),
            ) as cur:
                if (await cur.fetchone())[0]:
                    return False
            await db.execute(
                "INSERT INTO error_log (source, level, message, details, tg_id) "
                "VALUES (?, ?, ?, ?, ?)",
                (source, lvl, msg, det, tg_id),
            )
            await db.commit()
        return True
    except Exception:
        return False


async def list_errors(page: int = 1, per_page: int = 15):
    """Журнал ошибок с пагинацией. Время отдаём по Москве (UTC+3)."""
    offset = (page - 1) * per_page
    async with aiosqlite.connect(DB_PATH) as db:
        async with db.execute("SELECT COUNT(*) FROM error_log") as cur:
            total = (await cur.fetchone())[0]
        async with db.execute("""
            SELECT id, source, level, message, details,
                   datetime(created_at, '+3 hours'), tg_id
            FROM error_log
            ORDER BY id DESC LIMIT ? OFFSET ?
        """, (per_page, offset)) as cur:
            rows = await cur.fetchall()
    return rows, max(1, (total + per_page - 1) // per_page)


async def get_error_entry(entry_id: int):
    """Одна запись журнала ошибок для подробностей."""
    async with aiosqlite.connect(DB_PATH) as db:
        async with db.execute("""
            SELECT id, source, level, message, details,
                   datetime(created_at, 'localtime'), tg_id
            FROM error_log WHERE id = ?
        """, (int(entry_id),)) as cur:
            return await cur.fetchone()


async def count_errors() -> int:
    async with aiosqlite.connect(DB_PATH) as db:
        async with db.execute("SELECT COUNT(*) FROM error_log") as cur:
            return (await cur.fetchone())[0]


async def purge_errors(days: int = 90) -> int:
    async with aiosqlite.connect(DB_PATH) as db:
        cur = await db.execute(
            "DELETE FROM error_log WHERE created_at < datetime('now', ?)",
            (f"-{int(days)} days",),
        )
        await db.commit()
        return cur.rowcount or 0


async def get_activity_entry(entry_id: int):
    """Одна запись журнала действий для подробностей."""
    async with aiosqlite.connect(DB_PATH) as db:
        async with db.execute("""
            SELECT a.id, a.tg_id, a.action, a.details,
                   datetime(a.created_at, 'localtime'), u.first_name, u.username
            FROM activity_log a LEFT JOIN users u ON u.id = a.tg_id
            WHERE a.id = ?
        """, (int(entry_id),)) as cur:
            return await cur.fetchone()


async def activity_stats() -> dict:
    """Сколько записей в журналах, самая старая и размер файла базы."""
    import os
    async with aiosqlite.connect(DB_PATH) as db:
        async def one(q):
            async with db.execute(q) as cur:
                row = await cur.fetchone()
                return row[0] if row else 0
        act_rows = await one("SELECT COUNT(*) FROM activity_log")
        err_rows = await one("SELECT COUNT(*) FROM error_log")
        oldest_act = await one(
            "SELECT datetime(MIN(created_at), 'localtime') FROM activity_log")
        oldest_err = await one(
            "SELECT datetime(MIN(created_at), 'localtime') FROM error_log")
    try:
        db_bytes = os.path.getsize(DB_PATH)
    except OSError:
        db_bytes = 0
    return {"activity_rows": act_rows, "error_rows": err_rows,
            "oldest_activity": oldest_act, "oldest_error": oldest_err,
            "db_bytes": db_bytes}


def _activity_where(scope: str):
    from config import ADMIN_ID
    if scope == "important":
        return "a.action LIKE 'ev:%'", []
    if scope == "admin":
        return "a.is_admin = 1", []
    if scope == "helpers":
        # только помощники: сам админ в этой вкладке не мешает
        return "a.is_admin = 1 AND a.tg_id != ?", [ADMIN_ID]
    if scope.startswith("user_important:"):
        return "a.tg_id = ? AND a.action LIKE 'ev:%'", [int(scope.split(":", 1)[1])]
    if scope.startswith("user:"):
        return "a.tg_id = ?", [int(scope.split(":", 1)[1])]
    return "a.is_admin = 0", []


async def list_activity(scope: str = "all", page: int = 1, per_page: int = 15,
                        user_id: int | None = None, kind: str | None = None,
                        date_from: str | None = None,
                        date_to: str | None = None):
    """Журнал с пагинацией. Время отдаём по Москве (UTC+3, фиксированный
    сдвиг — у Москвы нет летнего времени). Раньше был 'localtime' сервера
    (Берлин, UTC+1) — журнал врал владельцу на 2 часа.

    Фильтры (все опционально, сочетаются с областью):
    user_id — только этот человек (tg_id, индекс есть);
    kind — вид действия: cb / cmd / msg / ev (префиксный LIKE);
    date_from/date_to — даты «ГГГГ-ММ-ДД» в местном поясе, включительно.
    Строки: (id, tg_id, action, details, время, имя, username)."""
    where, params = _activity_where(scope)
    conds = [where]
    if user_id is not None:
        conds.append("a.tg_id = ?")
        params = params + [int(user_id)]
    if kind in ("cb", "cmd", "msg", "ev"):
        conds.append("a.action LIKE ?")
        params = params + [f"{kind}:%"]
    if date_from:
        conds.append("date(a.created_at, '+3 hours') >= ?")
        params = params + [date_from]
    if date_to:
        conds.append("date(a.created_at, '+3 hours') <= ?")
        params = params + [date_to]
    where = " AND ".join(f"({c})" for c in conds)
    offset = (page - 1) * per_page
    async with aiosqlite.connect(DB_PATH) as db:
        async with db.execute(f"SELECT COUNT(*) FROM activity_log a WHERE {where}", params) as cur:
            total = (await cur.fetchone())[0]
        async with db.execute(f"""
            SELECT a.id, a.tg_id, a.action, a.details, datetime(a.created_at, '+3 hours'),
                   u.first_name, u.username
            FROM activity_log a LEFT JOIN users u ON u.id = a.tg_id
            WHERE {where}
            ORDER BY a.id DESC LIMIT ? OFFSET ?
        """, params + [per_page, offset]) as cur:
            rows = await cur.fetchall()
    return rows, max(1, (total + per_page - 1) // per_page)


async def activity_summary() -> dict:
    today = "date(created_at, 'localtime') = date('now', 'localtime')"
    async with aiosqlite.connect(DB_PATH) as db:
        async with db.execute(
            f"SELECT COUNT(DISTINCT tg_id), COUNT(*) FROM activity_log WHERE is_admin = 0 AND {today}"
        ) as cur:
            active_today, events_today = await cur.fetchone()
        async with db.execute(
            "SELECT COUNT(DISTINCT tg_id) FROM activity_log "
            "WHERE is_admin = 0 AND created_at >= datetime('now', '-7 days')"
        ) as cur:
            active_week = (await cur.fetchone())[0]
        async with db.execute(
            f"SELECT action FROM activity_log WHERE is_admin = 0 AND {today} AND action NOT LIKE 'ev:%'"
        ) as cur:
            actions = [r[0] for r in await cur.fetchall()]
        async with db.execute("""
            SELECT a.tg_id, a.action, a.details, datetime(a.created_at, 'localtime'),
                   u.first_name, u.username
            FROM activity_log a LEFT JOIN users u ON u.id = a.tg_id
            WHERE a.action LIKE 'ev:%' ORDER BY a.id DESC LIMIT 5
        """) as cur:
            recent = await cur.fetchall()

    counts = {}
    for a in actions:
        kind, _, rest = a.partition(":")
        key = f"{kind}:{rest.split(':')[0]}"
        counts[key] = counts.get(key, 0) + 1
    top = sorted(counts.items(), key=lambda kv: -kv[1])[:5]
    return {"active_today": active_today, "events_today": events_today,
            "active_week": active_week, "top_today": top, "recent_events": recent}


async def users_by_emails(emails: list) -> dict:
    """email клиента в панели → (tg_id, имя, username)."""
    emails = [e for e in emails if e]
    if not emails:
        return {}
    marks = ",".join("?" * len(emails))
    out = {}
    async with aiosqlite.connect(DB_PATH) as db:
        for table in ("paid_subs", "admin_subs"):
            async with db.execute(f"""
                SELECT s.email, s.tg_id, u.first_name, u.username
                FROM {table} s LEFT JOIN users u ON u.id = s.tg_id
                WHERE s.email IN ({marks})
            """, emails) as cur:
                for email, tg_id, fn, un in await cur.fetchall():
                    out.setdefault(email, (tg_id, fn, un))
    return out


async def users_by_ids(tg_ids: list) -> dict:
    """TG ID -> (first_name, username) из таблицы users."""
    tg_ids = [t for t in tg_ids if t]
    if not tg_ids:
        return {}
    marks = ",".join("?" * len(tg_ids))
    out = {}
    async with aiosqlite.connect(DB_PATH) as db:
        async with db.execute(f"""
            SELECT id, first_name, username FROM users WHERE id IN ({marks})
        """, tg_ids) as cur:
            for tg_id, fn, un in await cur.fetchall():
                out[tg_id] = (fn, un)
    return out


async def subs_by_tg_ids(tg_ids: list) -> dict:
    """TG ID -> {email, expire, total_gb, status} самой свежей подписки.

    Платные подписки в приоритете, админские — запасной вариант.
    """
    tg_ids = [t for t in tg_ids if t]
    if not tg_ids:
        return {}
    marks = ",".join("?" * len(tg_ids))
    out = {}
    async with aiosqlite.connect(DB_PATH) as db:
        async with db.execute(f"""
            SELECT tg_id, email, expire_date, total_gb, status
            FROM paid_subs WHERE tg_id IN ({marks})
            ORDER BY created_at DESC
        """, tg_ids) as cur:
            for tg_id, email, expire, total_gb, status in await cur.fetchall():
                out.setdefault(tg_id, {"email": email, "expire": expire,
                                       "total_gb": total_gb, "status": status})
        async with db.execute(f"""
            SELECT tg_id, email, expire_date, total_gb
            FROM admin_subs WHERE tg_id IN ({marks})
            ORDER BY created_at DESC
        """, tg_ids) as cur:
            for tg_id, email, expire, total_gb in await cur.fetchall():
                out.setdefault(tg_id, {"email": email, "expire": expire,
                                       "total_gb": total_gb, "status": None})
    return out


async def recent_subs_for_connect_help(window_hours: int) -> list[tuple]:
    """Свежие подписки, по которым ещё не решили, помогать ли с подключением.

    (tg_id, email, status, возраст подписки в секундах)
    """
    async with aiosqlite.connect(DB_PATH) as db:
        async with db.execute("""
            SELECT s.tg_id, s.email, s.status,
                   CAST((julianday('now') - julianday(s.created_at)) * 86400 AS INTEGER)
            FROM paid_subs s
            WHERE s.tg_id IS NOT NULL
              AND s.created_at >= datetime('now', ?)
              AND s.tg_id NOT IN (SELECT tg_id FROM connect_help)
        """, (f"-{int(window_hours)} hours",)) as cur:
            return await cur.fetchall()


async def mark_connect_help(tg_id: int, kind: str) -> bool:
    """Отметка: 'seen' — подключался, 'sent' — ему написали.

    True, если отметка новая: два прохода не напишут одному человеку дважды.
    """
    async with aiosqlite.connect(DB_PATH) as db:
        cur = await db.execute(
            "INSERT OR IGNORE INTO connect_help (tg_id, kind, created_at) "
            "VALUES (?, ?, CASE WHEN ? = 'sent' THEN CURRENT_TIMESTAMP END)",
            (tg_id, kind, kind),
        )
        await db.commit()
        return cur.rowcount == 1


async def connect_help_stats() -> dict:
    async with aiosqlite.connect(DB_PATH) as db:
        async with db.execute("""
            SELECT COUNT(*),
                   SUM(CASE WHEN created_at >= datetime('now', '-7 days') THEN 1 ELSE 0 END)
            FROM connect_help WHERE kind = 'sent'
        """) as cur:
            total, week = await cur.fetchone()
    return {"total": total or 0, "week": week or 0}


async def find_user_by_username(username: str) -> tuple | None:
    """(id, first_name, username) по @username без учёта регистра."""
    name = username.strip().lstrip("@")
    if not name:
        return None
    async with aiosqlite.connect(DB_PATH) as db:
        async with db.execute(
            "SELECT id, first_name, username FROM users WHERE lower(username) = lower(?)", (name,)
        ) as cur:
            return await cur.fetchone()


# ── Чёрный список ────────────────────────────────────────────────────────────

async def bl_lookup(tg_id: int) -> dict:
    """Всё про ID: ручная запись, запись общего списка, исключение."""
    async with aiosqlite.connect(DB_PATH) as db:
        async with db.execute(
            "SELECT reason, datetime(created_at, 'localtime'), "
            "datetime(until, 'localtime'), by_id FROM blacklist_manual WHERE tg_id = ?",
            (tg_id,),
        ) as cur:
            manual = await cur.fetchone()
        async with db.execute("SELECT reason, src FROM blacklist_remote WHERE tg_id = ?", (tg_id,)) as cur:
            remote = await cur.fetchone()
        async with db.execute("SELECT 1 FROM blacklist_allow WHERE tg_id = ?", (tg_id,)) as cur:
            allowed = await cur.fetchone() is not None
    return {"manual": manual, "remote_listed": remote is not None,
            "remote": remote[0] if remote else None,
            "remote_src": remote[1] if remote else None, "allowed": allowed}


async def bl_replace_remote(entries: dict) -> tuple[set, set]:
    """Перезаписывает общий список одной транзакцией: (новые ID, пропавшие ID).

    entries: {tg_id: (reason, src)} — src 'main' (основной список) или
    'extra' (доп. источник). Источник нужен карточке человека: показать,
    откуда именно он прилетел.
    """
    async with aiosqlite.connect(DB_PATH) as db:
        async with db.execute("SELECT tg_id FROM blacklist_remote") as cur:
            old = {r[0] for r in await cur.fetchall()}
        await db.execute("DELETE FROM blacklist_remote")
        await db.executemany("INSERT INTO blacklist_remote (tg_id, reason, src) VALUES (?, ?, ?)",
                             [(tg_id, reason, src) for tg_id, (reason, src) in entries.items()])
        await db.commit()
    new = set(entries)
    return new - old, old - new


async def bl_replace_extra(entries: dict) -> None:
    """Перезаписывает кэш доп. источника целиком (он обновляется раз в неделю)."""
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("DELETE FROM blacklist_remote_extra")
        await db.executemany("INSERT INTO blacklist_remote_extra (tg_id, reason) VALUES (?, ?)",
                             list(entries.items()))
        await db.commit()


async def bl_extra_entries() -> dict:
    """Кэш доп. источника: {tg_id: reason}."""
    async with aiosqlite.connect(DB_PATH) as db:
        async with db.execute("SELECT tg_id, reason FROM blacklist_remote_extra") as cur:
            return {r[0]: r[1] for r in await cur.fetchall()}


async def bl_add_manual(tg_id: int, reason: str, until: str | None = None,
                        by_id: int | None = None):
    """until — до какого момента (ISO-строка) держать в ЧС. None — бессрочно."""
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            "INSERT OR REPLACE INTO blacklist_manual (tg_id, reason, until, by_id) "
            "VALUES (?, ?, ?, ?)", (tg_id, reason, until, by_id))
        await db.execute("DELETE FROM blacklist_allow WHERE tg_id = ?", (tg_id,))
        await db.commit()


async def bl_log(tg_id: int, action: str, reason: str | None = None,
                 by_id: int | None = None):
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            "INSERT INTO blacklist_log (tg_id, action, reason, by_id) VALUES (?, ?, ?, ?)",
            (tg_id, action, reason, by_id))
        await db.commit()


async def bl_history(tg_id: int, limit: int = 5) -> list:
    async with aiosqlite.connect(DB_PATH) as db:
        async with db.execute(
            "SELECT action, reason, by_id, datetime(created_at, 'localtime') "
            "FROM blacklist_log WHERE tg_id = ? ORDER BY id DESC LIMIT ?",
            (tg_id, int(limit)),
        ) as cur:
            return await cur.fetchall()


async def bl_times_listed(tg_id: int) -> int:
    async with aiosqlite.connect(DB_PATH) as db:
        async with db.execute(
            "SELECT COUNT(*) FROM blacklist_log WHERE tg_id = ? AND action IN ('added', 'readded')",
            (tg_id,),
        ) as cur:
            return (await cur.fetchone())[0]


async def bl_expired_now() -> list:
    """Кому срок в ЧС уже вышел."""
    async with aiosqlite.connect(DB_PATH) as db:
        async with db.execute(
            "SELECT tg_id, reason FROM blacklist_manual "
            "WHERE until IS NOT NULL AND until <= CURRENT_TIMESTAMP"
        ) as cur:
            return await cur.fetchall()


async def bl_remove(tg_id: int):
    """Снимает с ЧС: ручную запись удаляет, для общего списка ставит исключение."""
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("DELETE FROM blacklist_manual WHERE tg_id = ?", (tg_id,))
        await db.execute(
            "INSERT OR IGNORE INTO blacklist_allow (tg_id) "
            "SELECT tg_id FROM blacklist_remote WHERE tg_id = ?", (tg_id,))
        await db.commit()


async def bl_unallow(tg_id: int):
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("DELETE FROM blacklist_allow WHERE tg_id = ?", (tg_id,))
        await db.commit()


# кто сейчас в ЧС: ручные записи плюс общий список без исключений
_BL_CTE = """
    WITH bl AS (
        SELECT tg_id FROM blacklist_manual
        UNION
        SELECT tg_id FROM blacklist_remote
        WHERE ? = 1 AND tg_id NOT IN (SELECT tg_id FROM blacklist_allow)
    )
"""


async def bl_effective_ids(use_remote: bool) -> set:
    async with aiosqlite.connect(DB_PATH) as db:
        async with db.execute(_BL_CTE + "SELECT tg_id FROM bl", (1 if use_remote else 0,)) as cur:
            return {r[0] for r in await cur.fetchall()}


async def bl_counts(use_remote: bool) -> dict:
    flag = (1 if use_remote else 0,)
    async with aiosqlite.connect(DB_PATH) as db:
        async def one(q, params=()):
            async with db.execute(q, params) as cur:
                return (await cur.fetchone())[0]
        return {
            "remote": await one("SELECT COUNT(*) FROM blacklist_remote"),
            "extra": await one("SELECT COUNT(*) FROM blacklist_remote_extra"),
            "manual": await one("SELECT COUNT(*) FROM blacklist_manual"),
            "allow": await one("SELECT COUNT(*) FROM blacklist_allow"),
            "ours": await one(_BL_CTE + "SELECT COUNT(*) FROM users u JOIN bl ON bl.tg_id = u.id", flag),
            "ours_active": await one(
                _BL_CTE + "SELECT COUNT(DISTINCT s.tg_id) FROM paid_subs s "
                "JOIN bl ON bl.tg_id = s.tg_id WHERE s.status IN ('active', 'renewal')", flag),
        }


async def bl_stats() -> dict:
    """Итоги по блокировкам: сколько, каких и что было за месяц."""
    async with aiosqlite.connect(DB_PATH) as db:
        async def one(q, args=()):
            async with db.execute(q, args) as cur:
                return (await cur.fetchone())[0]
        return {
            "temporary": await one(
                "SELECT COUNT(*) FROM blacklist_manual WHERE until IS NOT NULL"),
            "forever": await one(
                "SELECT COUNT(*) FROM blacklist_manual WHERE until IS NULL"),
            "added_30d": await one(
                "SELECT COUNT(*) FROM blacklist_log WHERE action IN ('added', 'readded') "
                "AND created_at >= datetime('now', '-30 days')"),
            "removed_30d": await one(
                "SELECT COUNT(*) FROM blacklist_log WHERE action IN ('removed', 'expired') "
                "AND created_at >= datetime('now', '-30 days')"),
            "held": await one("SELECT COUNT(*) FROM blacklist_hold"),
            "held_seconds": await one(
                "SELECT COALESCE(SUM(remaining), 0) FROM blacklist_hold"),
        }


async def bl_list(scope: str, use_remote: bool, page: int = 1, per_page: int = 10):
    """Строки (tg_id, имя, username, причина, источник) и число страниц."""
    if scope == "manual":
        base = "FROM blacklist_manual m LEFT JOIN users u ON u.id = m.tg_id"
        cols = "m.tg_id, u.first_name, u.username, m.reason, 'manual'"
        order, params = "m.created_at DESC", []
    elif scope == "allow":
        base = ("FROM blacklist_allow a LEFT JOIN users u ON u.id = a.tg_id "
                "LEFT JOIN blacklist_remote r ON r.tg_id = a.tg_id")
        cols = "a.tg_id, u.first_name, u.username, r.reason, 'allow'"
        order, params = "a.created_at DESC", []
    elif scope == "people":
        # Только те, кто уже был в боте (есть строка в users): вручную
        # (сначала) и из общих списков (потом). Ручная запись побеждает
        # удалённую, просроченная ручная не считается, исключение убирает
        # из списка. Чужие ID из списков, не открывавшие бота, не показываем.
        base = ("(SELECT m.tg_id AS tg_id, u.first_name AS first_name, "
                "u.username AS username, m.reason AS reason, 'manual' AS src, "
                "m.created_at AS ord "
                "FROM blacklist_manual m JOIN users u ON u.id = m.tg_id "
                "WHERE m.until IS NULL OR m.until > CURRENT_TIMESTAMP "
                "UNION ALL "
                "SELECT r.tg_id, u.first_name, u.username, r.reason, 'remote', NULL "
                "FROM blacklist_remote r JOIN users u ON u.id = r.tg_id "
                "WHERE ? = 1 AND r.tg_id NOT IN (SELECT tg_id FROM blacklist_allow) "
                "AND r.tg_id NOT IN (SELECT tg_id FROM blacklist_manual "
                "WHERE until IS NULL OR until > CURRENT_TIMESTAMP))")
        params = [1 if use_remote else 0]
        async with aiosqlite.connect(DB_PATH) as db:
            async with db.execute(f"SELECT COUNT(*) FROM {base}", params) as cur:
                total = (await cur.fetchone())[0]
            pages = max(1, (total + per_page - 1) // per_page)
            page = min(max(1, page), pages)
            async with db.execute(
                f"SELECT tg_id, first_name, username, reason, src FROM {base} "
                "ORDER BY (src = 'remote'), ord DESC, tg_id DESC LIMIT ? OFFSET ?",
                params + [per_page, (page - 1) * per_page]) as cur:
                return await cur.fetchall(), pages
    else:
        base = ("FROM users u LEFT JOIN blacklist_manual m ON m.tg_id = u.id "
                "LEFT JOIN blacklist_remote r ON r.tg_id = u.id AND ? = 1 "
                "AND u.id NOT IN (SELECT tg_id FROM blacklist_allow) "
                "WHERE m.tg_id IS NOT NULL OR r.tg_id IS NOT NULL")
        cols = ("u.id, u.first_name, u.username, COALESCE(m.reason, r.reason), "
                "CASE WHEN m.tg_id IS NOT NULL THEN 'manual' ELSE 'remote' END")
        order, params = "(m.tg_id IS NULL), m.created_at DESC, u.id DESC", [1 if use_remote else 0]
    async with aiosqlite.connect(DB_PATH) as db:
        async with db.execute(f"SELECT COUNT(*) {base}", params) as cur:
            total = (await cur.fetchone())[0]
        pages = max(1, (total + per_page - 1) // per_page)
        page = min(max(1, page), pages)
        async with db.execute(f"SELECT {cols} {base} ORDER BY {order} LIMIT ? OFFSET ?",
                              params + [per_page, (page - 1) * per_page]) as cur:
            return await cur.fetchall(), pages


async def bl_hold_set(tg_id: int, kind: str, sub_id: int, remaining: int):
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            "INSERT OR REPLACE INTO blacklist_hold (tg_id, kind, sub_id, remaining) VALUES (?, ?, ?, ?)",
            (tg_id, kind, sub_id, int(remaining)))
        await db.commit()


async def bl_holds(tg_id: int | None = None) -> list:
    """Удержания: (tg_id, вид, id подписки, остаток в секундах)."""
    q = "SELECT tg_id, kind, sub_id, remaining FROM blacklist_hold"
    params = ()
    if tg_id is not None:
        q += " WHERE tg_id = ?"
        params = (tg_id,)
    async with aiosqlite.connect(DB_PATH) as db:
        async with db.execute(q, params) as cur:
            return await cur.fetchall()


async def bl_hold_take(tg_id: int) -> list:
    """Забирает удержания человека: (вид, id подписки, остаток). Второй раз их не вернуть."""
    async with aiosqlite.connect(DB_PATH) as db:
        async with db.execute(
            "SELECT kind, sub_id, remaining FROM blacklist_hold WHERE tg_id = ?", (tg_id,)
        ) as cur:
            rows = await cur.fetchall()
        await db.execute("DELETE FROM blacklist_hold WHERE tg_id = ?", (tg_id,))
        await db.commit()
    return rows


async def bl_remote_admin_subs() -> list:
    """TG ID админских подписок людей из общего списка без исключений."""
    async with aiosqlite.connect(DB_PATH) as db:
        async with db.execute("""
            SELECT s.tg_id FROM admin_subs s
            JOIN blacklist_remote r ON r.tg_id = s.tg_id
            WHERE s.tg_id NOT IN (SELECT tg_id FROM blacklist_allow)
        """) as cur:
            return [r[0] for r in await cur.fetchall()]


async def bl_remote_subs() -> list:
    """Подписки людей из общего списка без исключений: (tg_id, статус, продлений)."""
    async with aiosqlite.connect(DB_PATH) as db:
        async with db.execute("""
            SELECT s.tg_id, s.status, s.times_renewed FROM paid_subs s
            JOIN blacklist_remote r ON r.tg_id = s.tg_id
            WHERE s.tg_id NOT IN (SELECT tg_id FROM blacklist_allow)
            ORDER BY s.created_at DESC
        """) as cur:
            return await cur.fetchall()


async def digest_stats(day_offset: int = 1) -> dict:
    """Цифры за сутки в местном времени: 1 — вчера, 0 — сегодня."""
    day = f"date('now', 'localtime', '-{int(day_offset)} day')"

    def on(col: str) -> str:
        return f"date({col}, 'localtime') = {day}"

    async with aiosqlite.connect(DB_PATH) as db:
        async def one(q):
            async with db.execute(q) as cur:
                return await cur.fetchone()

        new_users = (await one(f"SELECT COUNT(*) FROM users WHERE {on('created_at')}"))[0]
        active, actions = await one(
            f"SELECT COUNT(DISTINCT tg_id), COUNT(*) FROM activity_log "
            f"WHERE is_admin = 0 AND {on('created_at')}")
        trials = (await one(
            f"SELECT COUNT(*) FROM paid_sub_history WHERE action = 'sub_created' "
            f"AND details LIKE '%пробный период%' AND {on('created_at')}"))[0]
        paid_cnt, paid_sum = await one(
            f"SELECT COUNT(*), COALESCE(SUM(amount), 0) FROM payments "
            f"WHERE paid_at IS NOT NULL AND {on('paid_at')}")
        ref_cnt, ref_sum = await one(
            f"SELECT COUNT(*), COALESCE(SUM(amount), 0) FROM payments "
            f"WHERE refunded_at IS NOT NULL AND {on('refunded_at')}")
        ended = (await one(
            f"SELECT COUNT(*) FROM activity_log WHERE action = 'ev:period_ended' AND {on('created_at')}"))[0]
        expired = (await one(
            f"SELECT COUNT(*) FROM activity_log WHERE action = 'ev:expired' AND {on('created_at')}"))[0]
        sup_msgs, sup_users = await one(
            f"SELECT COUNT(*), COUNT(DISTINCT user_id) FROM support_messages "
            f"WHERE from_admin = 0 AND {on('created_at')}")
        active_subs = (await one(
            "SELECT COUNT(*) FROM paid_subs WHERE status IN ('active','renewal')"))[0]
        label = (await one(f"SELECT strftime('%d.%m', {day})"))[0]

    return {"new_users": new_users, "active": active, "actions": actions,
            "trials": trials, "paid_cnt": paid_cnt, "paid_sum": paid_sum,
            "ref_cnt": ref_cnt, "ref_sum": ref_sum, "ended": ended, "expired": expired,
            "sup_msgs": sup_msgs, "sup_users": sup_users,
            "active_subs": active_subs, "label": label}


async def remind_stats(days: int = 30) -> dict:
    """Сколько напоминаний ушло и сколько людей после них заплатили."""
    window = f"-{int(days)} days"
    async with aiosqlite.connect(DB_PATH) as db:
        async with db.execute(
            "SELECT COUNT(*) FROM activity_log WHERE action = 'ev:reminded' "
            "AND created_at >= datetime('now', ?)", (window,),
        ) as cur:
            sent = (await cur.fetchone())[0]
        async with db.execute(
            "SELECT COUNT(DISTINCT tg_id) FROM activity_log WHERE action = 'ev:reminded' "
            "AND created_at >= datetime('now', ?)", (window,),
        ) as cur:
            people = (await cur.fetchone())[0]
        # заплатил после того, как получил напоминание
        async with db.execute("""
            SELECT COUNT(*) FROM (
                SELECT a.tg_id, MIN(a.created_at) AS first_rem
                FROM activity_log a
                WHERE a.action = 'ev:reminded' AND a.created_at >= datetime('now', ?)
                GROUP BY a.tg_id
            ) r
            WHERE EXISTS (
                SELECT 1 FROM payments p
                WHERE p.tg_id = r.tg_id AND p.status = 'paid'
                  AND p.paid_at IS NOT NULL AND p.paid_at >= r.first_rem
            )
        """, (window,)) as cur:
            paid = (await cur.fetchone())[0]
    return {"sent": sent, "people": people, "paid": paid,
            "percent": round(paid * 100 / people) if people else 0}


async def purge_activity(days: int = 90) -> int:
    async with aiosqlite.connect(DB_PATH) as db:
        cur = await db.execute(
            "DELETE FROM activity_log WHERE created_at < datetime('now', ?)",
            (f"-{int(days)} days",),
        )
        await db.commit()
        return cur.rowcount or 0


async def mark_ticket_read(user_id: int):
    """Помечает все сообщения юзера как прочитанные админом."""
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            "UPDATE support_messages SET is_read = 1 WHERE user_id = ? AND from_admin = 0",
            (user_id,),
        )
        await db.commit()


async def get_user_info(user_id: int) -> tuple | None:
    async with aiosqlite.connect(DB_PATH) as db:
        async with db.execute(
            "SELECT id, first_name, username FROM users WHERE id = ?", (user_id,)
        ) as cur:
            return await cur.fetchone()


def format_client(first_name, username, tg_id, html: bool = True) -> str:
    """Единый формат клиента везде в админке: имя • @юзернейм • tg_id.

    Пустые части пропускаются. html=True — tg_id в <code> (текст сообщения),
    False — голый id (подписи кнопок, там HTML не работает).
    """
    import html as _html

    def esc(v):
        return _html.escape(str(v)) if html else str(v)

    name = esc(first_name) if first_name else None
    uname = f"@{esc(username)}" if username else None
    tid = f"<code>{tg_id}</code>" if (tg_id and html) else (str(tg_id) if tg_id else None)
    parts = [p for p in (name, uname, tid) if p]
    return " • ".join(parts) if parts else "—"


# ── Темы обращений в группе поддержки ─────────────────────────────────────────

async def get_support_topic(user_id: int) -> tuple | None:
    """Тема юзера в группе поддержки: (topic_id, group_id, status)."""
    async with aiosqlite.connect(DB_PATH) as db:
        async with db.execute(
            "SELECT topic_id, group_id, status FROM support_topics "
            "WHERE user_id = ?", (user_id,)
        ) as cur:
            return await cur.fetchone()


async def set_support_topic(user_id: int, topic_id: int, group_id: int,
                          topic_name: str | None = None,
                          origin: str | None = None) -> None:
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            "INSERT INTO support_topics (user_id, topic_id, group_id, status, topic_name, origin) "
            "VALUES (?, ?, ?, 'open', ?, ?) "
            "ON CONFLICT(user_id) DO UPDATE SET topic_id = excluded.topic_id, "
            "group_id = excluded.group_id, status = 'open', "
            "topic_name = COALESCE(excluded.topic_name, support_topics.topic_name), "
            "origin = COALESCE(excluded.origin, support_topics.origin), "
            "last_msg_at = CURRENT_TIMESTAMP",
            (user_id, topic_id, group_id, topic_name, origin))
        await db.commit()


async def get_support_topic_full(user_id: int) -> tuple | None:
    """Тема юзера целиком: (topic_id, group_id, status, origin).

    origin: 'user' — тему создал сам человек обращением в бота
    поддержки (или тема старая, origin пуст); 'admin' — тему завёл
    админ первым сообщением из основного бота, диалога в боте
    поддержки у человека ещё не было.
    """
    async with aiosqlite.connect(DB_PATH) as db:
        async with db.execute(
            "SELECT topic_id, group_id, status, origin FROM support_topics "
            "WHERE user_id = ?", (user_id,)
        ) as cur:
            return await cur.fetchone()


async def set_support_topic_origin(user_id: int, origin: str) -> None:
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            "UPDATE support_topics SET origin = ? WHERE user_id = ?",
            (origin, user_id))
        await db.commit()


async def get_open_support_topics() -> list:
    """Все открытые темы поддержки: (user_id, topic_id, group_id, topic_name)."""
    async with aiosqlite.connect(DB_PATH) as db:
        async with db.execute(
            "SELECT user_id, topic_id, group_id, topic_name FROM support_topics "
            "WHERE status = 'open' ORDER BY last_msg_at DESC"
        ) as cur:
            return await cur.fetchall()


async def support_stats() -> dict:
    """Цифры поддержки для сводки и админки: открытые темы, новые за вчера.

    Считается по support_topics (живая система бота поддержки), а не по
    support_messages — хотя та таблица пополняется каждой репликой
    диалога (с фикса истории 2026-12-02), статистика по ней не ведётся.
    """
    async with aiosqlite.connect(DB_PATH) as db:
        async def _one(q, params=()):
            async with db.execute(q, params) as cur:
                row = await cur.fetchone()
                return row[0] if row else 0
        y = "date('now', '-1 day', 'localtime')"
        open_topics = await _one(
            "SELECT COUNT(*) FROM support_topics WHERE status = 'open'")
        new_y = await _one(
            "SELECT COUNT(*) FROM support_topics "
            f"WHERE date(created_at, 'localtime') = {y}")
        closed_total = await _one(
            "SELECT COUNT(*) FROM support_topics WHERE status = 'closed'")
    return {"open_topics": int(open_topics), "new_yesterday": int(new_y),
            "closed_total": int(closed_total)}


async def touch_support_topic(user_id: int) -> None:
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            "UPDATE support_topics SET last_msg_at = CURRENT_TIMESTAMP "
            "WHERE user_id = ?", (user_id,))
        await db.commit()


async def set_support_topic_status(user_id: int, status: str) -> None:
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            "UPDATE support_topics SET status = ? WHERE user_id = ?",
            (status, user_id))
        await db.commit()


async def get_user_by_topic(topic_id: int, group_id: int) -> int | None:
    """Юзер по теме группы (для ответов из темы)."""
    async with aiosqlite.connect(DB_PATH) as db:
        async with db.execute(
            "SELECT user_id FROM support_topics "
            "WHERE topic_id = ? AND group_id = ?", (topic_id, group_id)
        ) as cur:
            row = await cur.fetchone()
            return int(row[0]) if row else None


# ── Winback ──────────────────────────────────────────────────────────────────

async def winback_stage(tg_id: int) -> int:
    """Какая волна человеку уже уходила. 0 — ещё ни одной."""
    async with aiosqlite.connect(DB_PATH) as db:
        async with db.execute(
            "SELECT stage FROM winback_sent WHERE tg_id = ?", (tg_id,)) as cur:
            row = await cur.fetchone()
    return int(row[0] or 1) if row else 0


async def winback_stats() -> dict:
    """Сколько писем ушло и сколько людей после них вернулись."""
    async with aiosqlite.connect(DB_PATH) as db:
        async def one(q, args=()):
            async with db.execute(q, args) as cur:
                return (await cur.fetchone())[0]
        people = await one("SELECT COUNT(*) FROM winback_sent")
        sent = await one("SELECT COALESCE(SUM(stage), 0) FROM winback_sent")
        used = await one("SELECT COUNT(*) FROM promo_uses WHERE code LIKE 'BACK%'")
        returned = await one("""
            SELECT COUNT(*) FROM (
                SELECT w.tg_id FROM winback_sent w
                WHERE EXISTS (
                    SELECT 1 FROM payments p
                    WHERE p.tg_id = w.tg_id AND p.status = 'paid'
                      AND p.paid_at IS NOT NULL AND p.paid_at >= w.sent_at
                ) GROUP BY w.tg_id
            )
        """)
    return {"people": people, "sent": sent, "used": used, "returned": returned,
            "percent": round(returned * 100 / people) if people else 0}


async def mark_winback_sent(tg_id: int, stage: int = 1):
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            "INSERT OR REPLACE INTO winback_sent (tg_id, stage, sent_at) "
            "VALUES (?, ?, CURRENT_TIMESTAMP)", (tg_id, int(stage)))
        await db.commit()


# ── Отпечатки подписок и находки антифрода ───────────────────────────────────

async def remember_fingerprints(email: str, tg_id: int, kind: str, values) -> list:
    """Запоминает отпечатки подписки. Возвращает те, что увидели впервые.

    Только новые и возвращаем: сверять заново каждый раз одно и то же —
    это лишние тревоги админу про давно известную пару.
    """
    values = [str(v) for v in (values or []) if v]
    if not values:
        return []
    fresh = []
    async with aiosqlite.connect(DB_PATH) as db:
        for value in values:
            cur = await db.execute(
                "UPDATE device_seen SET last_seen = CURRENT_TIMESTAMP, tg_id = ? "
                "WHERE email = ? AND kind = ? AND value = ?",
                (tg_id, email, kind, value),
            )
            if not cur.rowcount:
                await db.execute(
                    "INSERT OR IGNORE INTO device_seen (email, tg_id, kind, value) "
                    "VALUES (?, ?, ?, ?)", (email, tg_id, kind, value),
                )
                fresh.append(value)
        await db.commit()
    return fresh


async def fingerprint_owners(kind: str, value: str, exclude_tg: int) -> list:
    """Чьи ещё подписки засветились с этим отпечатком."""
    async with aiosqlite.connect(DB_PATH) as db:
        async with db.execute(
            "SELECT DISTINCT tg_id, email FROM device_seen "
            "WHERE kind = ? AND value = ? AND tg_id IS NOT NULL AND tg_id != ?",
            (kind, value, exclude_tg),
        ) as cur:
            return await cur.fetchall()


async def note_fraud_pair(a: int, b: int, kind: str, value: str) -> bool:
    """Записывает находку. False — про эту пару уже говорили."""
    lo, hi = (a, b) if a <= b else (b, a)
    async with aiosqlite.connect(DB_PATH) as db:
        cur = await db.execute(
            "INSERT OR IGNORE INTO fraud_pairs (tg_a, tg_b, kind, value) VALUES (?, ?, ?, ?)",
            (lo, hi, kind, value),
        )
        await db.commit()
        return bool(cur.rowcount)


async def ignore_fraud_pair(a: int, b: int):
    lo, hi = (a, b) if a <= b else (b, a)
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            "UPDATE fraud_pairs SET status = 'ignored' WHERE tg_a = ? AND tg_b = ?", (lo, hi)
        )
        await db.commit()


async def set_fraud_pair_status(a: int, b: int, status: str):
    lo, hi = (a, b) if a <= b else (b, a)
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            "UPDATE fraud_pairs SET status = ? WHERE tg_a = ? AND tg_b = ?", (status, lo, hi)
        )
        await db.commit()


async def get_fraud_pair(a: int, b: int) -> tuple | None:
    lo, hi = (a, b) if a <= b else (b, a)
    async with aiosqlite.connect(DB_PATH) as db:
        async with db.execute(
            "SELECT tg_a, tg_b, kind, value, status, created_at, score FROM fraud_pairs "
            "WHERE tg_a = ? AND tg_b = ?", (lo, hi),
        ) as cur:
            return await cur.fetchone()


async def list_fraud_pairs(status: str | None = None, limit: int = 15) -> list:
    """Находки для экрана. status=None — все, иначе new / ignored / blocked.
    Сортировка — сначала самые убедительные (по сумме улик)."""
    q = ("SELECT tg_a, tg_b, kind, value, status, created_at, score FROM fraud_pairs")
    args: list = []
    if status:
        q += " WHERE status = ?"
        args.append(status)
    q += " ORDER BY score DESC, created_at DESC LIMIT ?"
    args.append(int(limit))
    async with aiosqlite.connect(DB_PATH) as db:
        async with db.execute(q, args) as cur:
            return await cur.fetchall()


async def fingerprint_cluster(kind: str, value: str) -> list:
    """Все аккаунты, засветившиеся с этим отпечатком, с датами."""
    async with aiosqlite.connect(DB_PATH) as db:
        async with db.execute(
            "SELECT tg_id, email, MIN(first_seen), MAX(last_seen) FROM device_seen "
            "WHERE kind = ? AND value = ? AND tg_id IS NOT NULL GROUP BY tg_id, email "
            "ORDER BY MIN(first_seen)",
            (kind, value),
        ) as cur:
            return await cur.fetchall()


async def user_fingerprint_stats(tg_id: int) -> dict:
    """Сколько устройств и адресов запомнено у человека."""
    async with aiosqlite.connect(DB_PATH) as db:
        async with db.execute(
            "SELECT kind, COUNT(DISTINCT value) FROM device_seen "
            "WHERE tg_id = ? GROUP BY kind", (tg_id,),
        ) as cur:
            return {k: n for k, n in await cur.fetchall()}


async def fraud_stats() -> dict:
    async with aiosqlite.connect(DB_PATH) as db:
        async def one(q):
            async with db.execute(q) as cur:
                return (await cur.fetchone())[0]
        return {
            "fingerprints": await one("SELECT COUNT(*) FROM device_seen"),
            "devices": await one("SELECT COUNT(DISTINCT value) FROM device_seen WHERE kind = 'hwid'"),
            "ips": await one("SELECT COUNT(DISTINCT value) FROM device_seen WHERE kind = 'ip'"),
            "pairs": await one("SELECT COUNT(*) FROM fraud_pairs"),
            "new": await one("SELECT COUNT(*) FROM fraud_pairs WHERE status = 'new'"),
            "ignored": await one("SELECT COUNT(*) FROM fraud_pairs WHERE status = 'ignored'"),
            "blocked": await one("SELECT COUNT(*) FROM fraud_pairs WHERE status = 'blocked'"),
            # отпечаток, который светится больше чем у двух аккаунтов, — уже не совпадение
            "clusters": await one(
                "SELECT COUNT(*) FROM (SELECT value FROM device_seen WHERE kind = 'hwid' "
                "AND tg_id IS NOT NULL GROUP BY value HAVING COUNT(DISTINCT tg_id) > 2)"),
            "abuse": await one(
                "SELECT COUNT(*) FROM fraud_pairs WHERE score >= 50 AND status = 'new'"),
        }


async def record_fraud_evidence(a: int, b: int, kind: str, value: str,
                                weight: int) -> bool:
    """Добавляет улику по паре. True — улика новая."""
    lo, hi = (a, b) if a <= b else (b, a)
    async with aiosqlite.connect(DB_PATH) as db:
        cur = await db.execute(
            "INSERT OR IGNORE INTO fraud_evidence (tg_a, tg_b, kind, value, weight) "
            "VALUES (?, ?, ?, ?, ?)", (lo, hi, kind, str(value)[:200], int(weight)),
        )
        await db.commit()
        return bool(cur.rowcount)


async def get_fraud_evidence(a: int, b: int) -> list:
    """Все улики по паре: (kind, value, weight, created_at), сильные первыми."""
    lo, hi = (a, b) if a <= b else (b, a)
    async with aiosqlite.connect(DB_PATH) as db:
        async with db.execute(
            "SELECT kind, value, weight, created_at FROM fraud_evidence "
            "WHERE tg_a = ? AND tg_b = ? ORDER BY weight DESC, created_at",
            (lo, hi),
        ) as cur:
            return await cur.fetchall()


async def set_fraud_pair_score(a: int, b: int, score: int):
    lo, hi = (a, b) if a <= b else (b, a)
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            "UPDATE fraud_pairs SET score = ? WHERE tg_a = ? AND tg_b = ?",
            (int(score), lo, hi),
        )
        await db.commit()


async def shared_fingerprints(a: int, b: int) -> list:
    """Отпечатки, которые есть у обоих аккаунтов: (kind, value)."""
    async with aiosqlite.connect(DB_PATH) as db:
        async with db.execute(
            "SELECT kind, value FROM device_seen WHERE tg_id = ? AND value IN "
            "(SELECT value FROM device_seen WHERE tg_id = ?) "
            "GROUP BY kind, value ORDER BY kind, value",
            (a, b),
        ) as cur:
            return await cur.fetchall()


async def fraud_account_facts(tg_id: int) -> dict:
    """Всё, по чему аккаунт можно сшить с другим: имя, ник, почта, рефералы,
    промокоды, даты. Для полной сверки пары в антифроде."""
    out = {"tg_id": tg_id, "first_name": "", "username": "", "login_email": "",
           "user_created": None, "referred_by": None, "sub_created": None,
           "times_renewed": 0, "promo_uses": []}
    async with aiosqlite.connect(DB_PATH) as db:
        async with db.execute(
            "SELECT first_name, username, login_email, created_at FROM users "
            "WHERE id = ?", (tg_id,),
        ) as cur:
            row = await cur.fetchone()
        if row:
            out["first_name"], out["username"] = row[0] or "", row[1] or ""
            out["login_email"], out["user_created"] = row[2] or "", row[3]
        async with db.execute(
            "SELECT referred_by FROM referrals WHERE tg_id = ? "
            "ORDER BY id LIMIT 1", (tg_id,),
        ) as cur:
            row = await cur.fetchone()
        if row:
            out["referred_by"] = row[0]
        async with db.execute(
            "SELECT created_at, times_renewed FROM paid_subs WHERE tg_id = ? "
            "ORDER BY created_at LIMIT 1", (tg_id,),
        ) as cur:
            row = await cur.fetchone()
        if row:
            out["sub_created"], out["times_renewed"] = row[0], row[1] or 0
        async with db.execute(
            "SELECT pu.code, pc.owner_tg_id, pu.used_at FROM promo_uses pu "
            "LEFT JOIN promo_codes pc ON pc.code = pu.code WHERE pu.tg_id = ?",
            (tg_id,),
        ) as cur:
            out["promo_uses"] = await cur.fetchall()
    return out
