"""Бот поддержки Drebol VPN (отдельный бот).

Пользователь пишет сюда: после /start любое его сообщение (текст,
фото, файл, голосовое) уходит в его тему в группе поддержки, а ответ
из темы возвращается ему сюда же. Команды после /start не нужны —
всё, что он пишет, это обращение в поддержку.

Запуск: ~/workspace/venv-bot/bin/python support_bot.py
Токен — в config.json (support_bot_token), ID группы — support_group_id
(задаётся в админке основного бота: «👥 Группа поддержки»).
Оба бота должны быть админами в группе, в группе включены темы.
"""
import asyncio
import logging
import sys

sys.path.insert(0, __file__.rsplit("/", 1)[0])

from telegram import Update
from telegram.ext import (
    Application, CommandHandler, MessageHandler, filters,
)

from config import load_config
import core.database as db

logging.basicConfig(
    format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    level=logging.INFO)
log = logging.getLogger("support_bot")


def _topic_name(first_name, username, tg_id: str) -> str:
    """Имя темы: клиент в едином формате, не длиннее 128 символов."""
    label = db.format_client(first_name, username, tg_id, html=False)
    return label[:120]


# Иконки тем по статусу тикета: ❗ — открыт, ✅ — закрыт. ID кастомных
# эмодзи не хардкодим: бот сам забирает набор значков тем через
# getForumTopicIconStickers и находит нужные по самому эмодзи.
_ICON_IDS: dict = {"open": None, "closed": None}
_WANT_ICONS = {"open": "❗", "closed": "✅"}
_MARKS = ("❗️", "✅")


def _strip_marks(name: str) -> str:
    """Убрать отметки-префиксы из названия (остатки прежней схемы)."""
    out = (name or "").strip()
    changed = True
    while changed:
        changed = False
        for m in _MARKS:
            if out.startswith(m):
                out = out[len(m):].lstrip()
                changed = True
    return out


async def _load_icon_ids(bot) -> None:
    """Один раз за процесс: ID значков ❗ и ✅ из набора тем Telegram."""
    if _ICON_IDS["open"] and _ICON_IDS["closed"]:
        return
    try:
        stickers = await bot.get_forum_topic_icon_stickers()
    except Exception as e:
        log.warning("get_forum_topic_icon_stickers failed: %s", e)
        return
    for st in stickers:
        emoji = (getattr(st, "emoji", "") or "").replace("️", "")
        for status, want in _WANT_ICONS.items():
            if emoji == want and not _ICON_IDS[status]:
                _ICON_IDS[status] = st.custom_emoji_id
    log.info("topic icons: open=%s closed=%s",
             _ICON_IDS["open"], _ICON_IDS["closed"])


async def _get_topic_row(user_id: int):
    """(topic_id, group_id, status, topic_name) из support_topics."""
    import aiosqlite
    async with aiosqlite.connect(db.DB_PATH) as conn:
        cur = await conn.execute(
            "SELECT topic_id, group_id, status, topic_name "
            "FROM support_topics WHERE user_id = ?", (user_id,))
        return await cur.fetchone()


async def _set_topic_name(user_id: int, name: str) -> None:
    import aiosqlite
    async with aiosqlite.connect(db.DB_PATH) as conn:
        await conn.execute(
            "UPDATE support_topics SET topic_name = ? WHERE user_id = ?",
            (name, user_id))
        await conn.commit()


async def _sync_topic_icon(bot, user_id: int) -> None:
    """Иконка темы по статусу тикета + чистка названия от старых отметок."""
    await _load_icon_ids(bot)
    row = await _get_topic_row(user_id)
    if not row:
        return
    topic_id, group_id, status, topic_name = row
    icon = _ICON_IDS["closed" if status == "closed" else "open"]
    kwargs = {}
    if icon:
        kwargs["icon_custom_emoji_id"] = icon
    clean = _strip_marks(topic_name or "")
    if clean and topic_name and clean != topic_name:
        kwargs["name"] = clean
    if not kwargs:
        return
    try:
        await bot.edit_forum_topic(
            chat_id=int(group_id), message_thread_id=int(topic_id),
            **kwargs)
    except Exception as e:
        log.warning("edit_forum_topic %s failed: %s", user_id, e)
        return
    if "name" in kwargs:
        await _set_topic_name(user_id, clean)


async def _backfill_topic_icons(app) -> None:
    """Стартовая сверка: иконки по статусам на всех существующих темах."""
    await _load_icon_ids(app.bot)
    import aiosqlite
    async with aiosqlite.connect(db.DB_PATH) as conn:
        cur = await conn.execute("SELECT user_id FROM support_topics")
        rows = await cur.fetchall()
    for (user_id,) in rows:
        await _sync_topic_icon(app.bot, user_id)
        await asyncio.sleep(0.05)
    log.info("topic icons backfill done: %s topics", len(rows))


async def _create_topic(bot, user, group_id) -> int | None:
    """Создать юзеру новую тему в группе и записать её в базу."""
    topic_name = _topic_name(user.first_name, user.username, user.id)
    await _load_icon_ids(bot)
    try:
        topic = await bot.create_forum_topic(
            chat_id=group_id, name=topic_name,
            icon_custom_emoji_id=_ICON_IDS["open"])
    except Exception as e:
        log.error("create_forum_topic failed for %s: %s", user.id, e)
        return None
    topic_id = int(topic.message_thread_id)
    await db.set_support_topic(user.id, topic_id, int(group_id), topic_name,
                               origin="user")
    # карточка в теме: кто это, чтобы было видно без открытия профиля
    try:
        await bot.send_message(
            chat_id=group_id, message_thread_id=topic_id,
            text=f"🎫 Новое обращение\n\n"
                 f"{db.format_client(user.first_name, user.username, user.id)}",
            parse_mode="HTML")
    except Exception:
        pass
    return topic_id


async def _ensure_topic(bot, user) -> int | None:
    """Тема юзера в группе: одна на человека, навсегда.

    Закрытие (/close) — только пометка в базе: если человек пишет снова,
    обращение продолжается в той же теме (статус возвращается в open),
    новая тема не создаётся — вся история переписки в одном месте.
    Новая тема нужна лишь если старой нет или группа сменилась.
    """
    cfg = load_config()
    group_id = cfg.get("support_group_id")
    if not group_id:
        return None
    row = await db.get_support_topic(user.id)
    if row and int(row[1]) == int(group_id):
        # Тему мог завести админ первым сообщением из основного бота:
        # человек написал сам — диалог в боте поддержки теперь есть.
        full = await db.get_support_topic_full(user.id)
        if full and full[3] == "admin":
            await db.set_support_topic_origin(user.id, "user")
        if row[2] != "open":
            await db.set_support_topic_status(user.id, "open")
            await _sync_topic_icon(bot, user.id)
            try:
                await bot.send_message(
                    chat_id=group_id, message_thread_id=int(row[0]),
                    text="♻️ <b>Обращение продолжено</b> — человек написал "
                         "снова после закрытия.",
                    parse_mode="HTML")
            except Exception:
                pass
        return int(row[0])
    return await _create_topic(bot, user, group_id)


async def _register_user(user) -> None:
    """Юзер в общей базе (имя/ник для формата клиента и истории)."""
    import aiosqlite
    async with aiosqlite.connect(db.DB_PATH) as conn:
        await conn.execute(
            "INSERT INTO users (id, first_name, username) VALUES (?, ?, ?) "
            "ON CONFLICT(id) DO UPDATE SET first_name = excluded.first_name, "
            "username = excluded.username",
            (user.id, user.first_name or "", user.username or ""))
        await conn.commit()


async def cmd_start(update: Update, context) -> None:
    user = update.effective_user
    await _register_user(user)
    await update.message.reply_text(
        "👋 <b>Поддержка Drebol VPN</b>\n\n"
        "Напишите ваш вопрос — он сразу уйдёт в поддержку, а ответ "
        "придёт сюда же.\n\n"
        "<i>Команды вводить не нужно: всё, что вы пишете, — это обращение. "
        "Можно прислать текст, фото или файл.\n\n"
        "👍 на вашем сообщении — значит, оно отправлено в поддержку.</i>",
        parse_mode="HTML")


async def _record_message(user_id: int, msg, from_admin: bool) -> bool:
    """Реплика диалога → support_messages (история в веб-админке).

    Вызывается только после успешной доставки; ошибка записи не роняет
    доставку и никогда не бросается наружу (см. db.record_support_message:
    там же best-effort защита от дублей при ретраях Telegram).
    """
    try:
        text, file_id, file_type = db.extract_support_message(msg)
        return await db.record_support_message(
            user_id, text, from_admin, file_id, file_type)
    except Exception as e:
        log.error("record message user=%s from_admin=%s: %s",
                  user_id, from_admin, e)
        return False


async def _react_sent(msg) -> None:
    """👍 на сообщение юзера — подтверждение, что оно ушло в поддержку.

    Важно: ✅ в реакциях Telegram НЕТ, поэтому используем 👍 —
    он есть в списке доступных реакций и означает «принято».
    Реакция — приятный бонус, а не обязательная часть: если Telegram
    её не принял, пересылка всё равно уже выполнена, молча идём дальше.
    """
    try:
        await msg.set_reaction("👍")
    except Exception as e:
        log.debug("set_reaction failed: %s", e)


async def on_user_message(update: Update, context) -> None:
    """Любое сообщение юзера в личку → в его тему в группе."""
    msg = update.message
    user = update.effective_user
    if not msg or not user:
        return
    cfg = load_config()
    group_id = cfg.get("support_group_id")
    if not group_id:
        await msg.reply_text(
            "⚠️ Поддержка временно недоступна — группа не настроена. "
            "Напишите, пожалуйста, позже.",
            parse_mode="HTML")
        return
    await _register_user(user)
    topic_id = await _ensure_topic(context.bot, user)
    if not topic_id:
        await msg.reply_text(
            "⚠️ Не удалось создать обращение — попробуйте ещё раз чуть позже.",
            parse_mode="HTML")
        return
    try:
        await msg.copy(chat_id=group_id, message_thread_id=topic_id)
        await _record_message(user.id, msg, False)
        await db.touch_support_topic(user.id)
        await _react_sent(msg)
    except Exception as e:
        # Возможно, тему удалили из группы вручную: создать свежую
        # и повторить отправку один раз, а не терять обращение.
        log.error("copy to topic failed for %s: %s", user.id, e)
        new_topic = await _create_topic(context.bot, user, group_id)
        if new_topic and new_topic != topic_id:
            try:
                await msg.copy(chat_id=group_id, message_thread_id=new_topic)
                await _record_message(user.id, msg, False)
                await db.touch_support_topic(user.id)
                await _react_sent(msg)
                return
            except Exception as e2:
                log.error("copy to new topic failed for %s: %s", user.id, e2)
        await msg.reply_text(
            "⚠️ Не удалось отправить — попробуйте ещё раз чуть позже.",
            parse_mode="HTML")


async def _main_bot(context):
    """Основной бот как запасной доставщик: его токен — в том же .env,
    config при импорте его уже подхватил. Собираем один раз и кэшируем."""
    bot = context.application.bot_data.get("main_bot")
    if bot is None:
        from config import BOT_TOKEN
        if not BOT_TOKEN:
            return None
        from telegram import Bot
        bot = Bot(BOT_TOKEN)
        await bot.initialize()
        context.application.bot_data["main_bot"] = bot
    return bot


def _unreachable(e: Exception) -> bool:
    """Этим ботом человека не достать: заблокировал бота, удалил
    аккаунт или ни разу не запускал. Класс — telegram.error.Forbidden."""
    return type(e).__name__ == "Forbidden"


def _main_footer() -> str:
    """Приписка к ответу, ушедшему ОСНОВНЫМ ботом.

    Диалога в боте поддержки у человека нет (не писал туда или
    заблокировал) — ответ из темы дошёл основным ботом, и снизу
    всегда подсказываем, где продолжить общение.
    """
    name = str(load_config().get("support_bot_username") or ""
               ).strip().lstrip("@")
    if name:
        return (f"\n\n✉️ Продолжить общение можно в боте поддержки: "
                f"@{name}")
    return ("\n\n✉️ Продолжить общение можно через кнопку "
            "«🛟 Поддержка» в меню этого бота.")


async def _deliver_to_user(context, msg, user_id: int) -> str:
    """Доставка ответа из темы человеку.

    "support" — ушло ботом поддержки; "main" — бот поддержки
    заблокирован, ушло основным ботом (снизу — приписка, где
    продолжить общение); "failed" — не ушло никак.
    """
    try:
        await msg.copy(chat_id=user_id)
        return "support"
    except Exception as e:
        if not _unreachable(e):
            log.error("copy to user %s failed: %s", user_id, e)
            return "failed"
    main_bot = await _main_bot(context)
    if main_bot is None:
        log.error("user %s blocked support bot, main bot token missing", user_id)
        return "failed"
    try:
        footer = _main_footer()
        if msg.text:
            # Копия текст не дополнить — шлём текстом с припиской.
            await main_bot.send_message(
                chat_id=user_id, text=msg.text + footer)
        elif msg.caption is not None:
            caption = msg.caption or ""
            new_caption = (caption + footer) if caption else footer.strip()
            if len(new_caption) <= 1024:
                await main_bot.copy_message(
                    chat_id=user_id, from_chat_id=msg.chat_id,
                    message_id=msg.message_id, caption=new_caption)
            else:
                await main_bot.copy_message(
                    chat_id=user_id, from_chat_id=msg.chat_id,
                    message_id=msg.message_id)
                await main_bot.send_message(
                    chat_id=user_id, text=footer.strip())
        else:
            await main_bot.copy_message(
                chat_id=user_id, from_chat_id=msg.chat_id,
                message_id=msg.message_id)
            await main_bot.send_message(
                chat_id=user_id, text=footer.strip())
        return "main"
    except Exception as e:
        if not _unreachable(e):
            log.error("main-bot copy to user %s failed: %s", user_id, e)
        return "failed"


def _is_recordable_admin(msg, group_id: int) -> bool:
    """Реплика человека для истории поддержки или нет.

    Обычный человек (from_user, не бот) — да. Анонимный админ пишет
    от имени самой группы: from_user None, а sender_chat — группа
    поддержки; это тоже реплика человека. Сообщения ботов — нет
    (веб-ответы и DM уже записаны в своих точках происхождения).
    Сообщения чужих каналов (sender_chat — не группа) — нет.
    """
    if msg.from_user:
        return not msg.from_user.is_bot
    sender = getattr(msg, "sender_chat", None)
    sender_id = getattr(sender, "id", None)
    try:
        return sender_id is not None and int(sender_id) == int(group_id)
    except (TypeError, ValueError):
        return False


async def on_group_message(update: Update, context) -> None:
    """Сообщение в группе (в теме) → переслать юзеру в бота поддержки.

    Сюда попадают и ответы Марка/помощников, и служебные сообщения
    бота (карточка темы), и ответы основного бота из веб-админки.
    Не пересылаем только свои сообщения (карточка темы и т.п.):
    сообщения других ботов — в первую очередь основного бота —
    пересылаем, иначе ответ из веб-админки остался бы в теме
    и не дошёл бы до юзера. Исключение — темы, заведенные админом
    из основного бота (origin='admin'): их архивные копии человеку
    уже ушли в основной бот, пересылка дала бы дубль.
    """
    msg = update.message
    if not msg or not msg.message_thread_id:
        return
    if msg.from_user and msg.from_user.is_bot:
        if msg.from_user.id == context.bot.id:
            return
    cfg = load_config()
    group_id = cfg.get("support_group_id")
    if not group_id or msg.chat_id != int(group_id):
        return
    user_id = await db.get_user_by_topic(msg.message_thread_id, int(group_id))
    if not user_id:
        return
    # Тема заведена админом из основного бота (origin='admin'): копии
    # сообщений основного бота в ней — это архив первого обращения,
    # человеку они уже ушли в основной бот. Не пересылаем, иначе он
    # получит дубль сюда. Сообщения людей (админ, помощники) —
    # пересылаем как обычно.
    if msg.from_user and msg.from_user.is_bot:
        full = await db.get_support_topic_full(user_id)
        if full and full[3] == "admin":
            return
    delivered = await _deliver_to_user(context, msg, user_id)
    if delivered in ("support", "main"):
        await db.touch_support_topic(user_id)
        # В историю — только реплики людей: ответы основного бота
        # (веб-админка, DM админа) уже записаны в своих точках
        # происхождения, иначе каждый веб-ответ здесь задвоится.
        # Анонимный админ (сообщение от самой группы) — тоже человек.
        if _is_recordable_admin(msg, int(group_id)):
            await _record_message(user_id, msg, True)
    if delivered == "main":
        # Тихий знак прямо на сообщении: ушло основным ботом, потому что
        # бота поддержки человек заблокировал.
        try:
            await context.bot.set_message_reaction(
                chat_id=msg.chat_id, message_id=msg.message_id,
                reaction="📨")
        except Exception:
            pass
    elif delivered == "failed":
        # Не доставлено никак — говорим об этом прямо в теме, ответом
        # на то самое сообщение, чтобы было видно, что именно не ушло.
        try:
            await context.bot.send_message(
                chat_id=msg.chat_id, message_thread_id=msg.message_thread_id,
                reply_to_message_id=msg.message_id,
                text=("⚠️ <b>Не доставлено.</b> Человек заблокировал бота "
                      "поддержки и основного бота — это сообщение до него "
                      "не дойдёт, пока он сам не напишет одному из ботов."),
                parse_mode="HTML")
        except Exception:
            pass


async def cmd_close(update: Update, context) -> None:
    """ /close в теме — закрыть обращение (тема остаётся для истории)."""
    msg = update.message
    if not msg or not msg.message_thread_id:
        return
    cfg = load_config()
    group_id = cfg.get("support_group_id")
    if not group_id or msg.chat_id != int(group_id):
        return
    user_id = await db.get_user_by_topic(msg.message_thread_id, int(group_id))
    if not user_id:
        return
    row = await db.get_support_topic(user_id)
    if row and row[2] == "closed":
        # Повторный /close: пользователю «закрыто» второй раз не шлём,
        # отвечаем только сюда, в тему.
        await _sync_topic_icon(context.bot, user_id)
        await msg.reply_text(
            "ℹ️ Обращение уже закрыто — повторно пользователю ничего "
            "не отправлено.")
        return
    await db.set_support_topic_status(user_id, "closed")
    await _sync_topic_icon(context.bot, user_id)
    try:
        await context.bot.send_message(
            chat_id=user_id,
            text="✅ <b>Обращение закрыто.</b>\n\n"
                 "<i>Если появится новый вопрос — просто напишите сюда.</i>",
            parse_mode="HTML")
    except Exception:
        pass
    await msg.reply_text(
        "✅ Обращение закрыто. Если человек напишет снова — переписка "
        "продолжится прямо здесь, в этой же теме.", parse_mode="HTML")


def main() -> None:
    cfg = load_config()
    token = cfg.get("support_bot_token")
    if not token:
        print("support_bot_token не задан в config.json. "
              "Создай бота у @BotFather и впиши токен в config.json "
              "(ключ support_bot_token).")
        sys.exit(1)
    app = (Application.builder().token(token)
           .post_init(_backfill_topic_icons).build())
    app.add_handler(CommandHandler("start", cmd_start))
    app.add_handler(CommandHandler("close", cmd_close))
    # личка: любое сообщение — обращение
    app.add_handler(MessageHandler(filters.ChatType.PRIVATE & ~filters.COMMAND,
                                   on_user_message))
    # группа: сообщения в темах — ответы юзеру
    app.add_handler(MessageHandler(filters.ChatType.GROUPS & ~filters.COMMAND,
                                   on_group_message))
    log.info("support bot started")
    app.run_polling()


if __name__ == "__main__":
    main()
