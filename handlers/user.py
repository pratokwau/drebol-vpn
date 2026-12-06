from html import escape

from config import ADMIN_ID, load_config
from core.keyboards import main_keyboard, back_main, back_info


def _pay_urls() -> dict:
    """Редиректы после оплаты — на страницы сайта (или пусто, если
    домен не задан: тогда действуют редиректы магазина)."""
    try:
        from web.site_deploy import pay_redirect_urls
        return pay_redirect_urls()
    except Exception:
        return {}



def _pay_consent_line() -> str:
    """Строка согласия с документами для экранов оплаты (ссылки кликабельны)."""
    from web.site_deploy import doc_url
    terms = doc_url("terms")
    privacy = doc_url("privacy")
    if terms and privacy:
        return ("<i>Оплачивая, вы соглашаетесь с "
                f'<a href="{terms}">Пользовательским соглашением</a> и '
                f'<a href="{privacy}">Политикой конфиденциальности</a></i>')
    return "<i>Оплачивая, вы соглашаетесь с документами сервиса — они в разделе «О сервисе».</i>"

def _support_row() -> list:
    """Ряд с кнопкой поддержки: ссылка на аккаунт или переписка в боте."""
    from handlers.support import support_row
    return support_row()


def _kb(*rows):
    """Клавиатура без пустых рядов — поддержку могут выключить совсем."""
    from telegram import InlineKeyboardMarkup
    return InlineKeyboardMarkup([r for r in rows if r])


async def handle_my_sub(query):
    user_id = query.from_user.id
    from adminsub.storage import get_sub_by_tg_id
    row = await get_sub_by_tg_id(user_id)
    if not row:
        await query.edit_message_text(
            "📋 <b>Админская подписка</b>\n\nУ вас пока нет активной подписки.",
            parse_mode="HTML",
            reply_markup=back_main(),
        )
        return
    _, tg_id, email, uuid_val, sub_id, sub_url, expire, limit_ip, limit_hwid, total_gb, created_at = row[:11]
    sub_url = primary_sub_url(sub_url)
    traffic = f"{total_gb} ГБ" if total_gb > 0 else "безлимит"

    from services.panel import get_client_info
    info = await get_client_info(email)
    if info.get("success"):
        enabled = info.get("enabled", True)
        status_line = "🟢 Статус: <b>активна</b>" if enabled else "🔴 Статус: <b>отключена</b>"
    else:
        status_line = "⚪ Статус: <b>неизвестен</b>"

    from telegram import InlineKeyboardButton, InlineKeyboardMarkup
    from services.remnawave import lte_limit_off as _lte_off_a
    _sub_rows = []
    if not _lte_off_a():
        _sub_rows.append([InlineKeyboardButton("📡 LTE-интернет", callback_data="my_lte_admin")])
    _sub_rows.append([InlineKeyboardButton("◀️ Назад", callback_data="back_start")])
    await query.edit_message_text(
        "📋 <b>Админская подписка</b>\n\n"
        f"📅 Действует до: <b>{expire}</b>\n"
        f"📶 Трафик: <b>{traffic}</b>\n"
        f"{status_line}\n\n"
        f"🔗 <b>Ссылка подписки:</b>\n<code>{sub_url}</code>\n\n"
        "Скопируй ссылку и вставь в приложение (INCY, Happ и др.)",
        parse_mode="HTML",
        reply_markup=InlineKeyboardMarkup(_sub_rows),
    )


def _fmt_bytes_user(b: int) -> str:
    if b < 1024 ** 2:
        return f"{b / 1024:.1f} КБ"
    if b < 1024 ** 3:
        return f"{b / 1024 ** 2:.1f} МБ"
    return f"{b / 1024 ** 3:.2f} ГБ"


def _progress_bar(used_gb: float, total_gb: int) -> str:
    if total_gb <= 0:
        return ""
    ratio = min(used_gb / total_gb, 1.0)
    filled = int(ratio * 10)
    empty = 10 - filled
    bar = "▓" * filled + "░" * empty
    pct = int(ratio * 100)
    return f"[{bar}] {pct}%"


# Название месяца в предложном падеже: «в октябре», «в ноябре»…
_MONTH_PREP = ("", "январе", "феврале", "марте", "апреле", "мае", "июне",
               "июле", "августе", "сентябре", "октябре", "ноябре", "декабре")


def _format_lte(result: dict, limit: int | None, month: int | None = None) -> str:
    """Текст блока LTE-трафика по уже полученному результату статистики.

    Разбивки по узлам здесь нет сознательно: человеку важен только
    итог за месяц и остаток. Заголовок — с названием текущего месяца.
    """
    from datetime import datetime
    month_name = _MONTH_PREP[month or datetime.now().month]
    used_gb = result["used_bytes"] / 1024 ** 3
    if limit is None:
        # Лимит отключён тумблером в админке — только расход, без cap.
        lines = [f"🌐 <b>LTE-трафик в {month_name}</b>",
                 f"Использовано: <b>{used_gb:.2f} ГБ</b>",
                 "<i>Лимит отключён — серверы через CDN доступны "
                 "без ограничения.</i>"]
        if result.get("failed"):
            lines.append("<i>Часть LTE-серверов не ответила — "
                         "цифра может быть неполной.</i>")
        return "\n".join(lines)
    left_gb = max(0.0, limit - used_gb)
    lines = [f"🌐 <b>LTE-трафик в {month_name}</b>",
             f"Использовано: <b>{used_gb:.2f} ГБ</b> "
             f"из <b>{limit} ГБ</b>",
             f"Осталось: <b>{left_gb:.2f} ГБ</b>"]
    bar = _progress_bar(used_gb, limit)
    if bar:
        lines.append(bar)
    lines.append(f"<i>Лимит {limit} ГБ на LTE-серверы обновляется каждый месяц.</i>")
    if result.get("failed"):
        lines.append("<i>Часть LTE-серверов не ответила — "
                     "цифра может быть неполной.</i>")
    return "\n".join(lines)


async def handle_my_lte(query, kind: str = "paid"):
    """Отдельный экран «🌐 LTE-интернет»: вся LTE-информация и кнопка назад.

    kind="paid" — платная подписка (назад в «Моя подписка»),
    kind="admin" — админская (назад в «Админская подписка»).
    """
    from telegram import InlineKeyboardButton, InlineKeyboardMarkup
    user_id = query.from_user.id
    from services.remnawave import lte_limit_off
    if lte_limit_off():
        # Учёт CDN выключен тумблером в админке — раздела у пользователя
        # нет, возвращаем на экран его подписки.
        if kind == "admin":
            await handle_my_sub(query)
        else:
            await handle_my_paid_sub(query)
        return
    if kind == "admin":
        from adminsub.storage import get_sub_by_tg_id
        from config import load_config as _lc
        from services.remnawave import lte_limit_gb as _lim
        row = await get_sub_by_tg_id(user_id)
        if not row:
            await query.edit_message_text(
                "📡 <b>LTE-интернет</b>\n\n<blockquote>Админской подписки пока нет.</blockquote>",
                parse_mode="HTML",
                reply_markup=InlineKeyboardMarkup([[
                    InlineKeyboardButton("◀️ Назад", callback_data="back_start")]]),
            )
            return
        email = row[2]
        limit = _lim(row[11] if len(row) > 11 else None, _lc().get("preset_lte"))
        back_cb, refresh_cb = "my_sub", "my_lte_admin"
    else:
        from paidsub.storage import get_paid_sub_by_tg_id
        from config import load_config as _lc
        from services.remnawave import lte_limit_gb as _lim
        row = await get_paid_sub_by_tg_id(user_id)
        if not row:
            await query.edit_message_text(
                "📡 <b>LTE-интернет</b>\n\n<blockquote>Подписки пока нет.</blockquote>",
                parse_mode="HTML",
                reply_markup=InlineKeyboardMarkup([[
                    InlineKeyboardButton("◀️ Назад", callback_data="back_start")]]),
            )
            return
        email = row[2]
        limit = _lim(row[19] if len(row) > 19 else None, _lc().get("paid_preset_lte"))
        back_cb, refresh_cb = "my_paid_sub", "my_lte"

    try:
        from services.remnawave import is_configured, make_username, user_cdn_usage
        if not is_configured():
            body = "<i>Панель не настроена — статистику LTE показать не могу.</i>"
        else:
            r = await user_cdn_usage(make_username(email or "", 0))
            if not r.get("ok"):
                body = ("⚠️ <i>Не удалось получить статистику LTE. "
                        "Попробуйте обновить через минуту.</i>")
            elif not r.get("cdn_nodes"):
                body = ("<i>В панели пока нет LTE-узлов — узлов, чьё название "
                        "кончается на [CDN]. Как только появятся, расход "
                        "будет считаться здесь.</i>")
            else:
                from services.remnawave import lte_limit_off
                body = _format_lte(r, None if lte_limit_off() else limit)
    except Exception:
        body = "⚠️ <i>Не удалось получить статистику LTE. Попробуйте обновить через минуту.</i>"

    await query.edit_message_text(
        "📡 <b>LTE-интернет</b>\n\n"
        + body + "\n\n"
        "<i>LTE-серверы — используйте только тогда, когда в вашем городе "
        "включают ограничения интернета.</i>",
        parse_mode="HTML",
        reply_markup=InlineKeyboardMarkup([
            [InlineKeyboardButton("🔄 Обновить", callback_data=refresh_cb)],
            [InlineKeyboardButton("◀️ Назад", callback_data=back_cb)],
        ]),
        disable_web_page_preview=True,
    )


async def handle_my_paid_sub(query):
    """Действия с подпиской: сама информация живёт на главном экране."""
    from telegram import InlineKeyboardButton, InlineKeyboardMarkup
    user_id = query.from_user.id
    from paidsub.storage import get_paid_sub_by_tg_id
    row = await get_paid_sub_by_tg_id(user_id)
    if not row:
        await query.edit_message_text(
            "⚙️ <b>Моя подписка</b>\n\n"
            "<blockquote>Подписки пока нет.</blockquote>",
            parse_mode="HTML",
            reply_markup=back_main(),
        )
        return
    email, sub_url, limit_hwid = row[2], primary_sub_url(row[5]), row[8]
    status = row[11] if len(row) > 11 else "active"
    renewed = row[12] if len(row) > 12 else 0

    from services.panel import get_client_info
    info = await get_client_info(email)
    enabled = info.get("enabled", True) if info.get("success") else True

    plan = "💎 Премиум" if renewed else "🆓 Пробный период"
    if status == "expired":
        mark = "🔴 Закончилась"
    elif not enabled:
        mark = "❄️ Заморожена"
    elif status == "renewal":
        mark = "🟡 Ждёт оплаты"
    else:
        mark = "🟢 Активна"

    # выключенные функции прячем от пользователей, админ видит всё
    import core.maintenance as mnt
    _is_adm = user_id == ADMIN_ID

    def _on(key: str) -> bool:
        return _is_adm or mnt.feature_enabled(key)

    kb_rows = []
    # Кнопка "Скопировать ссылку": CopyTextButton если поддерживается, иначе callback
    try:
        from telegram import CopyTextButton
        copy_btn = InlineKeyboardButton("📋 Скопировать ссылку", copy_text=CopyTextButton(text=sub_url))
    except (ImportError, TypeError):
        copy_btn = InlineKeyboardButton("📋 Скопировать ссылку", callback_data="copy_sub")
    # подключение в один тап — первым делом, дальше ручные способы
    if _on("subscription"):
        kb_rows += _app_rows(sub_url)
    kb_rows.append([copy_btn, InlineKeyboardButton("🔳 QR-код", callback_data="qr_code")])
    # продлевать можно в любой момент: остаток срока при оплате не сгорает
    if _on("payments"):
        kb_rows.append([InlineKeyboardButton("💳 Продлить подписку", callback_data="renew_sub")])
    # устройства и перевыпуск — второстепенное, кладём парой в один ряд
    pair = []
    if limit_hwid and _on("subscription"):
        pair.append(InlineKeyboardButton("📱 Устройства", callback_data="my_devices"))
    # во время окна оплаты доступ ещё работает — перевыпуск должен быть доступен,
    # иначе при утечке ключа человеку нечего сделать до продления
    if status in ("active", "renewal") and enabled and _on("reissue"):
        pair.append(InlineKeyboardButton("🔁 Новый ключ", callback_data="reissue_key"))
    if pair:
        kb_rows.append(pair)
    cab = _cabinet_row()
    if cab:
        kb_rows.append(cab)
    from services.remnawave import lte_limit_off as _lte_off_p
    if not _lte_off_p():
        kb_rows.append([InlineKeyboardButton("📡 LTE-интернет", callback_data="my_lte")])
    kb_rows.append([InlineKeyboardButton("◀️ Назад", callback_data="back_start")])

    await query.edit_message_text(
        "⚙️ <b>Моя подписка</b>\n\n"
        f"<blockquote>{plan}  ·  {mark}</blockquote>\n\n"
        "<i>Скопируйте ссылку, продлите подписку или управляйте устройствами.</i>",
        parse_mode="HTML",
        reply_markup=InlineKeyboardMarkup(kb_rows),
        disable_web_page_preview=True,
    )


MAIN_SUB_DOMAIN = "key.drbl.tech"
MIRROR_SUB_DOMAIN = "sub.drbl.tech"


def primary_sub_url(sub_url: str) -> str:
    """Ссылка подписки, которую даём пользователю.

    В базе и в панели ссылка хранится с key.drbl.tech. Показываемый
    домен выбирается настройкой sub_link_domain в веб-админке
    (по умолчанию sub.drbl.tech — тот же токен и origin, но через
    Yandex CDN: DPI режет TLS до key). Логика — config.sub_url_for_display,
    одна на бот, кабинет и админку.
    """
    from config import sub_url_for_display
    return sub_url_for_display(sub_url)


# ── Добавление подписки в приложение ─────────────────────────────────────────

APPS = {
    "happ": {"name": "Happ", "emoji": "📲",
             "ios": "https://apps.apple.com/us/app/happ-proxy-utility/id6504287215",
             "android": "https://play.google.com/store/apps/details?id=com.happproxy"},
    "incy": {"name": "INCY", "emoji": "📲",
             "ios": "https://apps.apple.com/ru/app/incy/id6756943388",
             "android": "https://play.google.com/store/apps/details?id=llc.itdev.incy"},
}


def _cabinet_row() -> list:
    """Кнопка личного кабинета: внутри телеграма — мини-приложением."""
    from telegram import InlineKeyboardButton
    import web.site_deploy as site
    link = site.cabinet_link()
    if not link:
        return []
    try:
        from telegram import WebAppInfo
        return [InlineKeyboardButton("🪪 Личный кабинет", web_app=WebAppInfo(url=link))]
    except ImportError:
        return [InlineKeyboardButton("🪪 Личный кабинет", url=link)]


def _app_rows(sub_url: str) -> list:
    """Кнопки «добавить в приложение».

    Телеграм пускает в кнопки только http(s), а приложения ловят свои схемы
    (happ://, incy://). Поэтому, когда развёрнут сайт, ведём через его
    страницу-переходник — это один тап. Без сайта копируем ссылку схемой:
    приложения умеют импорт из буфера обмена.
    """
    from telegram import InlineKeyboardButton
    import web.site_deploy as site
    if not sub_url:
        return []
    row = []
    for key, app in APPS.items():
        label = app['name'].upper()
        url = site.add_url(key, sub_url)
        if url:
            row.append(InlineKeyboardButton(label, url=url))
            continue
        try:
            from telegram import CopyTextButton
            row.append(InlineKeyboardButton(
                label, copy_text=CopyTextButton(text=site.deeplink(key, sub_url))))
        except ImportError:
            row.append(InlineKeyboardButton(label, callback_data=f"app_add:{key}"))
    return [row] if row else []


async def handle_app_add(query, app_key: str):
    """Запасной экран: ссылка схемой и что с ней делать."""
    from telegram import InlineKeyboardButton, InlineKeyboardMarkup
    import web.site_deploy as site
    from paidsub.storage import get_paid_sub_by_tg_id
    app = APPS.get(app_key) or APPS["happ"]
    row = await get_paid_sub_by_tg_id(query.from_user.id)
    if not row:
        await query.answer("Подписка не найдена. Откройте главное меню — там ваш актуальный статус и оформление", show_alert=True)
        return
    link = site.deeplink(app_key, primary_sub_url(row[5]))
    await query.edit_message_text(
        f"📲 <b>Добавить подписку в {app['name']}</b>\n\n"
        f"<blockquote>1. Установите {app['name']}, если ещё не стоит\n"
        "2. Скопируйте ссылку ниже — нажмите на неё\n"
        f"3. Откройте {app['name']} → «Добавить» → «Из буфера обмена»</blockquote>\n\n"
        f"<code>{escape(link)}</code>",
        parse_mode="HTML",
        reply_markup=InlineKeyboardMarkup([
            [InlineKeyboardButton("🍏 App Store", url=app["ios"]),
             InlineKeyboardButton("🤖 Google Play", url=app["android"])],
            [InlineKeyboardButton("◀️ К подписке", callback_data="my_paid_sub")],
        ]),
        disable_web_page_preview=True,
    )


async def _sub_end(row):
    """Когда кончается текущий срок и сколько его осталось.

    Остаток не сгорает — оплата прибавляется к этой дате, поэтому её видно
    и на выборе тарифа, и в карточке.
    """
    from datetime import datetime
    from paidsub.storage import get_paid_sub, parse_sub_date
    now = datetime.now()
    if not row:
        return now, 0
    full = await get_paid_sub(row[0])
    raw = full[18] if full and len(full) > 18 and full[18] else None
    end = parse_sub_date(raw) if raw else parse_sub_date(row[6])
    if not end or end <= now:
        return now, 0
    return end, int((end - now).total_seconds())


MONTH = 30 * 86400


def _per_month(price: int, seconds: int) -> int:
    """Во сколько обходится месяц по этому тарифу."""
    months = max(1, round(seconds / MONTH))
    return round(price / months)


def _tariff_extras(tariffs, discount=None):
    """Для каждого тарифа: цена со скидкой, цена за месяц и выгода к самому короткому."""
    from paidsub.handlers import apply_discount
    out = {}
    base = None
    for t_id, _name, seconds, price, _a, _s in tariffs:
        final = apply_discount(price, discount) if discount else price
        per = _per_month(final, seconds)
        out[t_id] = {"final": final, "per_month": per, "seconds": seconds, "save": 0}
        if base is None or seconds < base[0]:
            base = (seconds, per)
    if base:
        for t_id, data in out.items():
            months = max(1, round(data["seconds"] / MONTH))
            data["save"] = max(0, base[1] * months - data["final"])
    return out


async def _sub_state_block(row) -> str:
    """Что с подпиской прямо сейчас — первым делом на экране продления."""
    from datetime import datetime
    from paidsub.storage import parse_sub_date
    from paidsub.time_parser import fmt_duration_precise
    if not row:
        return ""
    end, left = await _sub_end(row)
    status = row[11] if len(row) > 11 else "active"
    if left >= 60:
        return ("<blockquote>📅 Работает до: <b>{}</b>\n⏳ Осталось: <b>{}</b></blockquote>"
                .format(end.strftime("%d.%m.%Y %H:%M"), fmt_duration_precise(left)))
    gone = parse_sub_date(row[6])
    when = f" {gone.strftime('%d.%m.%Y')}" if gone else ""
    if status == "expired" or (gone and gone <= datetime.now()):
        return ("<blockquote>🔴 Подписка закончилась{}\n"
                "Доступ включится сразу после оплаты</blockquote>".format(when))
    return ""


async def handle_renew_sub(query):
    """Выбор срока: что с подпиской сейчас, сколько стоит месяц и где выгоднее."""
    from telegram import InlineKeyboardButton, InlineKeyboardMarkup
    user = query.from_user

    from paidsub.storage import get_paid_sub_by_tg_id
    row = await get_paid_sub_by_tg_id(user.id)

    # Применённый промокод (если валиден)
    from paidsub.storage import get_pending_promo, update_paid_sub_field
    from paidsub.handlers import validate_promo
    promo_line = ""
    promo_btn_row = [InlineKeyboardButton("🎟 Ввести промокод", callback_data="enter_promo")]
    discount = None
    pending = await get_pending_promo(user.id)
    if pending:
        promo, _err = await validate_promo(pending, user.id)
        if promo:
            discount = promo[2]
            promo_line = (f"🎟 Промокод <b>{escape(str(promo[1]))}</b> · "
                          f"скидка <b>−{discount}%</b>")
            promo_btn_row = [InlineKeyboardButton("❌ Убрать промокод",
                                                  callback_data="remove_promo")]
        elif row:
            # промокод стал невалидным — снимаем
            await update_paid_sub_field(row[0], "pending_promo", None)

    # Счёт выставляет бот, оплата засчитывается автоматически
    import services.platega_api as pg
    if pg.is_configured():
        from core.database import last_paid_period, list_tariffs
        from paidsub.time_parser import fmt_duration
        tariffs = await list_tariffs(only_active=True)

        # Есть тарифы — клиент выбирает срок сам
        if tariffs:
            extras = _tariff_extras(tariffs, discount)
            # привычный срок — наверх, и «выгодный» отмечаем по цене за месяц
            usual = await last_paid_period(user.id)
            best = min(extras, key=lambda tid: extras[tid]["per_month"]) if extras else None
            ordered = sorted(
                tariffs,
                key=lambda t: (0 if usual and t[2] == usual else 1, t[2]))

            kb = []
            for t_id, _name, t_period, t_price, _a, _s in ordered:
                data = extras[t_id]
                label = f"{fmt_duration(t_period)} · {data['final']} ₽"
                if data["seconds"] >= 2 * MONTH:
                    label += f" · {data['per_month']}/мес"
                marks = ""
                if usual and t_period == usual:
                    marks += " ↻"
                if t_id == best and len(tariffs) > 1 and data["save"]:
                    marks += " 🔥"
                kb.append([InlineKeyboardButton((label + marks)[:64],
                                                callback_data=f"tariff_pick:{t_id}")])
            kb.append(promo_btn_row)
            kb.append([InlineKeyboardButton("🎁 Подарить подписку", callback_data="gift_pick")])
            kb.append([InlineKeyboardButton("◀️ Назад", callback_data="my_paid_sub")])

            hints = []
            if usual and any(t[2] == usual for t in tariffs):
                hints.append("↻ — ваш прошлый выбор")
            if best is not None and len(tariffs) > 1 and extras[best]["save"]:
                hints.append(f"🔥 — выгоднее всего: экономия {extras[best]['save']} ₽")
            _end, left = await _sub_end(row)
            tail = ("Остаток не сгорит — новые дни прибавятся к нынешним."
                    if left >= 60 else "Доступ включится сразу после оплаты.")

            body = [await _sub_state_block(row)]
            if promo_line:
                body.append(promo_line)
            body.append("<b>Выберите срок</b>")
            if hints:
                body.append("<blockquote>" + "\n".join(hints) + "</blockquote>")
            body.append(f"<i>{tail} Оплата проходит здесь, в боте.</i>")

            await query.edit_message_text(
                "💳 <b>Продление подписки</b>\n\n"
                + "\n\n".join(x for x in body if x),
                parse_mode="HTML",
                reply_markup=InlineKeyboardMarkup(kb),
            )
            return

        # Тарифов нет — срок и цена берутся из самой подписки,
        # но экран тот же: там же добираются устройства
        await handle_tariff_pick(query, None, 0)
        return

    # Ключи платёжки не заданы — честно говорим, что оплатить сейчас нельзя
    await query.edit_message_text(
        "💳 <b>Продление подписки</b>\n\n"
        "<blockquote>Оплата сейчас недоступна — мы её настраиваем.</blockquote>\n\n"
        "<i>Напишите в поддержку: подскажем, когда всё заработает, "
        "и не дадим подписке закончиться.</i>",
        parse_mode="HTML",
        reply_markup=_kb(_support_row(),
                         [InlineKeyboardButton("◀️ Назад", callback_data="my_paid_sub")]),
    )


def _device_state(row) -> tuple:
    """Цена слота, потолок докупа, текущий лимит и сколько слотов оплачено."""
    cfg = load_config()
    price = int(cfg.get("device_price", 0) or 0)
    max_extra = int(cfg.get("device_max_extra", 0) or 0)
    limit_now = int(row[8] or 0) if row else 0
    bought = int(row[18] or 0) if row and len(row) > 18 else 0
    return price, max_extra, limit_now, bought


async def handle_tariff_pick(query, context, tariff_id: int = 0, devices=None):
    """Карточка тарифа: цена, до какого числа продлится, устройства — и сразу оплата."""
    from telegram import InlineKeyboardButton, InlineKeyboardMarkup
    from datetime import timedelta
    from core.database import get_tariff
    from paidsub.storage import get_paid_sub_by_tg_id, sub_settings, get_pending_promo
    from paidsub.handlers import validate_promo, apply_discount
    from paidsub.time_parser import fmt_duration

    user = query.from_user
    row = await get_paid_sub_by_tg_id(user.id)
    if not row:
        await query.answer("Подписка не найдена. Откройте главное меню — там ваш актуальный статус и оформление", show_alert=True)
        return
    settings = sub_settings(row)

    if tariff_id:
        t = await get_tariff(tariff_id)
        if not t or not t[4]:
            await query.answer("Этот тариф больше недоступен. Выберите другой из списка", show_alert=True)
            await handle_renew_sub(query)
            return
        pay_seconds, price = t[2], int(t[3])
    else:
        # тарифов нет — срок и цену брать неоткуда, продлевать нечем
        pay_seconds = int(settings["pay_period"] or 0)
        if not pay_seconds or not int(settings["price"] or 0):
            await query.edit_message_text(
                "💳 <b>Продление подписки</b>\n\n"
                "<blockquote>Сейчас нет доступных тарифов.</blockquote>\n\n"
                "<i>Напишите в поддержку — подскажем, когда появятся, "
                "и не дадим подписке закончиться.</i>",
                parse_mode="HTML",
                reply_markup=_kb(_support_row(),
                                 [InlineKeyboardButton("◀️ Назад", callback_data="my_paid_sub")]),
            )
            return
        price = int(settings["price"])

    # Промокод действует на срок, устройства считаются отдельно —
    # иначе скидка растекается на разовую покупку слотов
    discount = None
    promo_btn = [InlineKeyboardButton("🎟 Есть промокод", callback_data="enter_promo")]
    pending = await get_pending_promo(user.id)
    if pending:
        promo, _err = await validate_promo(pending, user.id)
        if promo:
            discount = promo[2]
            promo_btn = [InlineKeyboardButton(f"❌ Убрать промокод −{discount}%",
                                              callback_data="remove_promo")]
    period_price = apply_discount(price, discount) if discount else price

    # Устройства выбираются на новый период: по умолчанию столько же,
    # сколько сейчас, но можно отказаться и не платить за них
    from paidsub.storage import base_hwid as _base_hwid
    dev_price, dev_max, limit_now, bought = _device_state(row)
    own_limit = _base_hwid(limit_now, bought)
    if not own_limit:
        dev_price = 0
    devices = bought if devices is None else int(devices)
    devices = max(0, min(devices, dev_max))
    dev_sum = devices * dev_price
    total = period_price + dev_sum

    end, _left = await _sub_end(row)
    new_end = end + timedelta(seconds=pay_seconds)

    price_line = (f"💵 Цена: <s>{price} ₽</s> <b>{period_price} ₽</b>  "
                  f"(−{discount}% · минус {price - period_price} ₽)"
                  if discount else f"💵 Цена: <b>{price} ₽</b>")
    card = [f"⏱ Срок: <b>{fmt_duration(pay_seconds)}</b>", price_line]
    if pay_seconds >= 2 * MONTH:
        card.append(f"📊 Выходит <b>{_per_month(period_price, pay_seconds)} ₽</b> в месяц")
    if _left >= 60:
        card.append(f"📅 Сейчас до <b>{end.strftime('%d.%m.%Y')}</b> → "
                    f"станет до <b>{new_end.strftime('%d.%m.%Y')}</b>")
    else:
        card.append(f"📅 Заработает до: <b>{new_end.strftime('%d.%m.%Y')}</b>")
    lines = []

    kb = []
    if dev_price:
        dev_line = f"📱 Устройств: <b>{own_limit + devices}</b>"
        if devices:
            dev_line += f"  (+{devices} · {dev_sum} ₽)"
        card.append(dev_line)
        lines += ["<i>Нужно больше устройств? Добавьте места кнопками ниже.</i>"]
        row_btns = [InlineKeyboardButton(
            "✅ Без доп." if devices == 0 else "Без доп.",
            callback_data=f"tariff_pick:{tariff_id}:0")]
        for n in range(1, dev_max + 1):
            row_btns.append(InlineKeyboardButton(
                f"{'✅ ' if devices == n else ''}+{n}",
                callback_data=f"tariff_pick:{tariff_id}:{n}"))
            if len(row_btns) == 4:
                kb.append(row_btns)
                row_btns = []
        if row_btns:
            kb.append(row_btns)

    total_line = f"💰 К оплате: <b>{total} ₽</b>"
    if dev_sum:
        total_line += f"  <i>({period_price} ₽ подписка + {dev_sum} ₽ устройства)</i>"
    lines = ([f"💳 <b>{fmt_duration(pay_seconds)}</b>", "",
              "<blockquote>" + "\n".join(card) + "</blockquote>", ""]
             + lines + ([""] if lines else [])
             + [total_line, "", _pay_consent_line()])

    kb.append(promo_btn)
    kb.append([InlineKeyboardButton(f"💳 Оплатить {total} ₽",
                                    callback_data=f"pay_invoice:{tariff_id}:{devices}")])
    kb.append([InlineKeyboardButton("◀️ К тарифам", callback_data="renew_sub")])

    await query.edit_message_text(
        "\n".join(lines),
        parse_mode="HTML",
        reply_markup=InlineKeyboardMarkup(kb),
    )


# ── Подарок подписки ─────────────────────────────────────────────────────────

async def handle_gift_pick(query):
    """Подарок: выбор срока — оплачивает даритель, подписка достаётся другу."""
    from telegram import InlineKeyboardButton, InlineKeyboardMarkup
    from core.database import list_tariffs
    from paidsub.time_parser import fmt_duration
    tariffs = await list_tariffs(only_active=True)
    if not tariffs:
        await query.edit_message_text(
            "🎁 <b>Подарок подписки</b>\n\n"
            "<blockquote>Сейчас нет доступных тарифов.</blockquote>",
            parse_mode="HTML",
            reply_markup=InlineKeyboardMarkup([
                [InlineKeyboardButton("◀️ Назад", callback_data="renew_sub")],
            ]),
        )
        return
    extras = _tariff_extras(tariffs)
    best = min(extras, key=lambda tid: extras[tid]["per_month"]) if extras else None
    ordered = sorted(tariffs, key=lambda t: t[2])
    kb = []
    for t_id, _name, t_period, t_price, _a, _s in ordered:
        data = extras[t_id]
        label = f"{fmt_duration(t_period)} · {data['final']} ₽"
        if data["seconds"] >= 2 * MONTH:
            label += f" · {data['per_month']}/мес"
        if t_id == best and len(tariffs) > 1 and data["save"]:
            label += " 🔥"
        kb.append([InlineKeyboardButton(label[:64], callback_data=f"gift_tariff:{t_id}")])
    kb.append([InlineKeyboardButton("◀️ Назад", callback_data="renew_sub")])
    await query.edit_message_text(
        "🎁 <b>Подарок подписки</b>\n\n"
        "Выберите срок — оплатите вы, а подписка откроется у друга "
        "сразу после оплаты.\n\n"
        "<i>🔥 — выгоднее всего по цене за месяц.</i>",
        parse_mode="HTML",
        reply_markup=InlineKeyboardMarkup(kb),
    )


async def handle_gift_tariff(query, context, tariff_id: int):
    """Подарок: срок выбран — спрашиваем, кому дарим."""
    from telegram import InlineKeyboardButton, InlineKeyboardMarkup
    from core.database import get_tariff
    from paidsub.time_parser import fmt_duration
    from core.states import AWAITING_GIFT_USER
    t = await get_tariff(tariff_id)
    if not t or not t[4]:
        await query.answer("Этот тариф больше недоступен. Выберите другой из списка", show_alert=True)
        await handle_gift_pick(query)
        return
    context.user_data["gift_tariff"] = tariff_id
    context.user_data.pop("gift_tg_id", None)
    context.user_data.pop("gift_name", None)
    context.user_data["state"] = AWAITING_GIFT_USER
    await query.edit_message_text(
        f"🎁 <b>Подарок: {fmt_duration(t[2])} — {int(t[3])} ₽</b>\n\n"
        "Пришли <b>@ник друга</b> или его <b>TG ID</b> одним сообщением.\n\n"
        "<i>Если друг ещё не запускал бота, после оплаты пришлите ему "
        "ссылку сами — она будет у вас на экране.</i>",
        parse_mode="HTML",
        reply_markup=InlineKeyboardMarkup([
            [InlineKeyboardButton("◀️ Назад", callback_data="gift_pick")],
        ]),
    )


async def apply_gift_user(message, context, text: str):
    """Даритель прислал ник или TG ID — проверяем и показываем подтверждение."""
    from telegram import InlineKeyboardButton, InlineKeyboardMarkup
    from core.database import get_tariff
    from paidsub.storage import get_paid_sub_by_tg_id
    from paidsub.time_parser import fmt_duration
    raw = (text or "").strip().lstrip("@")
    tg_id = None
    display = None
    if raw.isdigit():
        tg_id = int(raw)
        display = f"id{tg_id}"
    elif raw:
        try:
            chat = await context.bot.get_chat("@" + raw)
        except Exception:
            chat = None
        if chat is None:
            await message.reply_text(
                "❌ <b>Не нашли такого пользователя</b>\n\n"
                "<i>Проверьте ник и пришлите ещё раз.</i>",
                parse_mode="HTML",
            )
            return
        tg_id = chat.id
        display = (f"@{chat.username}" if getattr(chat, "username", None)
                   else (chat.first_name or f"id{tg_id}"))
    if not tg_id:
        await message.reply_text(
            "❌ <b>Не поняли, кого вы ищете</b>\n\n<i>Пришлите @ник друга или его TG ID.</i>",
            parse_mode="HTML",
        )
        return
    if tg_id == message.from_user.id:
        await message.reply_text(
            "🎁 <b>Себе дарить не нужно</b> — это обычное продление.\n\n"
            "<i>Пришлите ник друга или вернитесь к тарифам.</i>",
            parse_mode="HTML",
        )
        return
    from features.blacklist import is_blacklisted
    if await is_blacklisted(tg_id):
        await message.reply_text(
            "⛔ <b>Этому человеку подарить нельзя</b>\n\n"
            "<i>Он в чёрном списке сервиса.</i>",
            parse_mode="HTML",
        )
        return
    tariff_id = context.user_data.get("gift_tariff")
    t = await get_tariff(tariff_id) if tariff_id else None
    if not t or not t[4]:
        context.user_data.pop("state", None)
        await message.reply_text(
            "😕 <b>Тариф больше недоступен</b>\n\n<i>Выберите другой.</i>",
            parse_mode="HTML",
            reply_markup=InlineKeyboardMarkup([
                [InlineKeyboardButton("🎁 К подаркам", callback_data="gift_pick")],
            ]),
        )
        return
    context.user_data["gift_tg_id"] = tg_id
    context.user_data["gift_name"] = display
    context.user_data.pop("state", None)
    already = await get_paid_sub_by_tg_id(tg_id)
    extra = ""
    if already and already[3]:
        extra = (f"\n<i>У друга уже есть подписка до <b>{str(already[3])[:16]}</b> — "
                 "срок прибавится к ней.</i>")
    await message.reply_text(
        f"🎁 <b>Подарок для {escape(display)}</b>\n\n"
        f"<blockquote>⏱ Срок: <b>{fmt_duration(t[2])}</b>\n"
        f"💵 Цена: <b>{int(t[3])} ₽</b></blockquote>{extra}\n\n"
        "<i>Оплатите счёт — подписка откроется у друга сразу после оплаты.</i>",
        parse_mode="HTML",
        reply_markup=InlineKeyboardMarkup([
            [InlineKeyboardButton(f"💳 Оплатить {int(t[3])} ₽", callback_data="gift_pay")],
            [InlineKeyboardButton("◀️ Назад", callback_data="gift_pick")],
        ]),
    )


async def handle_gift_pay(query, context):
    """Подарок: подтверждение — создаём счёт с получателем."""
    tariff_id = context.user_data.get("gift_tariff")
    gift_tg_id = context.user_data.get("gift_tg_id")
    gift_name = context.user_data.get("gift_name")
    if not tariff_id or not gift_tg_id:
        await query.answer("Сначала выберите срок и получателя", show_alert=True)
        await handle_gift_pick(query)
        return
    await handle_pay_invoice(query, context, tariff_id, devices=0,
                             gift_tg_id=int(gift_tg_id), gift_name=gift_name)


async def handle_pay_invoice(query, context, tariff_id: int | None = None,
                             devices=None, gift_tg_id: int | None = None,
                             gift_name: str | None = None):
    """Создаёт счёт в Platega и отдаёт ссылку на оплату.

    gift_tg_id — счёт оплачивает один человек, а подписка откроется
    у другого: тогда без устройств и с пометкой о подарке в счёте.
    """
    from telegram import InlineKeyboardButton
    import services.platega_api as pg
    from core.database import add_payment, get_active_payment, get_tariff
    from paidsub.storage import get_paid_sub_by_tg_id, sub_settings, get_pending_promo
    from paidsub.handlers import validate_promo, apply_discount

    user = query.from_user
    if not pg.is_configured():
        await query.answer("Оплата временно недоступна. Попробуйте позже или напишите в поддержку", show_alert=True)
        return

    row = await get_paid_sub_by_tg_id(user.id)
    settings = sub_settings(row)

    # Тариф задаёт и цену, и срок; иначе берём условия самой подписки
    if tariff_id:
        t = await get_tariff(tariff_id)
        if not t or not t[4]:
            await query.answer("Этот тариф больше недоступен. Выберите другой из списка", show_alert=True)
            await handle_renew_sub(query)
            return
        pay_seconds, price = t[2], int(t[3])
    else:
        price = int(settings["price"] or 0)
        pay_seconds = int(settings["pay_period"] or 0)
        if not price or not pay_seconds:
            await query.answer("Сейчас нет доступных тарифов. Загляните позже или напишите в поддержку", show_alert=True)
            return

    promo_code = None
    pending = await get_pending_promo(user.id)
    if pending:
        promo, err = await validate_promo(pending, user.id)
        if promo:
            promo_code = promo[1]
            price = apply_discount(price, promo[2])

    # Устройства едут тем же счётом: сколько выбрал, столько и будет
    # на новый период. Количество перепроверяем здесь — callback можно
    # прислать и руками, а слоты это деньги
    from paidsub.storage import base_hwid as _base_hwid
    dev_price, dev_max, limit_now, bought = _device_state(row)
    if not _base_hwid(limit_now, bought):
        dev_price = 0
    devices = bought if devices is None else int(devices)
    devices = max(0, min(devices, dev_max if dev_price else 0))
    if gift_tg_id:
        # подарок — только срок: устройства друг докупит себе сам
        devices = 0
    dev_sum = devices * dev_price
    price += dev_sum
    # по этой пометке фоновая задача поймёт, что в счёте был выбор устройств
    pay_kind = "period" if gift_tg_id else ("period_dev" if dev_price else "period")

    # уже есть неоплаченный счёт на ту же сумму, срок, набор устройств
    # и того же получателя — переиспользуем ссылку, чтобы не плодить счета
    existing = await get_active_payment(user.id, "platega")
    same_extra = (len(existing) < 12 or existing[11] == devices) if existing else False
    same_gift = (len(existing) < 13 or (existing[12] or 0) == (gift_tg_id or 0)) if existing else False
    if existing and existing[4] == price and existing[5] == pay_seconds and existing[8] and same_extra and same_gift:
        await _send_invoice(query, existing[8], price, pay_seconds, devices,
                            gift_name=gift_name)
        return

    await query.edit_message_text("⏳ Готовлю счёт…")
    desc = "Подписка Drebol VPN"
    if gift_tg_id:
        desc += f" · 🎁 Подарок для {gift_name or gift_tg_id}"
    if devices:
        desc += f" · +{devices} устр."
    urls = _pay_urls()
    # строку создаём ДО запроса к платёжке: её id едет в payload,
    # а по payload колбэк находит счёт обратно
    from core.database import set_payment_external_id, set_payment_status
    pay_id = await add_payment(
        tg_id=user.id, provider="platega",
        external_id=None, amount=price,
        period_seconds=pay_seconds, pay_url="",
        promo_code=promo_code, kind=pay_kind, extra=devices,
        gift_tg_id=gift_tg_id,
    )
    result = await pg.create_payment(
        amount=price,
        description=f"{desc} · {user.id}",
        tg_id=user.id,
        username=user.username,
        order_id=f"drebol-{pay_id}",
        success_url=urls.get("success"),
        fail_url=urls.get("fail"),
        back_url=urls.get("back"),
    )
    if not result["ok"]:
        await set_payment_status(pay_id, "error", result["error"])
        # подарок при повторе идёт тем же путём — через gift_pay,
        # иначе счёт создался бы уже за себя
        retry_cb = "gift_pay" if gift_tg_id else f"pay_invoice:{tariff_id or 0}:{devices}"
        back_cb = "gift_pick" if gift_tg_id else "renew_sub"
        await query.edit_message_text(
            "😕 <b>Не получилось создать счёт</b>\n\n"
            "<blockquote>Платёжная система не ответила. Деньги не списаны.</blockquote>\n\n"
            "<i>Попробуйте ещё раз через минуту или напишите нам.</i>",
            parse_mode="HTML",
            reply_markup=_kb([InlineKeyboardButton(
                                 "🔁 Попробовать ещё раз",
                                 callback_data=retry_cb)],
                             _support_row()
                             + [InlineKeyboardButton("◀️ Назад", callback_data=back_cb)]),
        )
        from config import ADMIN_ID
        try:
            await context.bot.send_message(
                chat_id=ADMIN_ID,
                text=(
                    "⚠️ <b>Ошибка создания счёта платёжной системы</b>\n\n"
                    f"👤 <code>{user.id}</code>\n"
                    f"<code>{result['error']}</code>"
                ),
                parse_mode="HTML",
            )
        except Exception:
            pass
        return

    await set_payment_external_id(pay_id, result["payment_id"], result["url"])
    await _send_invoice(query, result["url"], price, pay_seconds, devices,
                        gift_name=gift_name)


async def _send_invoice(query, url: str, price: int,
                        period_seconds: int | None = None,
                        devices: int = 0, gift_name: str | None = None):
    from telegram import InlineKeyboardButton, InlineKeyboardMarkup
    from paidsub.time_parser import fmt_duration
    from html import escape as _esc

    parts = []
    if period_seconds:
        parts.append(fmt_duration(period_seconds))
    if devices:
        parts.append(f"+{devices} устр.")
    if gift_name:
        parts.append(f"🎁 Подарок для {_esc(str(gift_name))}")
    what = "  ·  ".join(parts)
    tail = ("Оплатите по кнопке ниже — подписка откроется у друга, "
            "как только платёж пройдёт." if gift_name else
            "Оплатите по кнопке ниже — подписка продлится сама, "
            "как только платёж пройдёт.")
    back_cb = "gift_pick" if gift_name else "renew_sub"

    await query.edit_message_text(
        "🧾 <b>Счёт готов</b>\n\n"
        f"<blockquote>💰 Сумма: <b>{price} ₽</b>"
        + (f"\n📦 {what}" if what else "") + "</blockquote>\n\n"
        f"<i>{tail}</i>\n\n" + _pay_consent_line(),
        parse_mode="HTML",
        reply_markup=InlineKeyboardMarkup([
            [InlineKeyboardButton(f"💳 Оплатить {price} ₽", url=url)],
            [InlineKeyboardButton("◀️ Назад", callback_data=back_cb)],
        ]),
        disable_web_page_preview=True,
    )


async def handle_enter_promo(query, context):
    from telegram import InlineKeyboardButton, InlineKeyboardMarkup
    from core.states import AWAITING_PROMO_CODE
    context.user_data["state"] = AWAITING_PROMO_CODE
    await query.edit_message_text(
        "🎟 <b>Промокод</b>\n\n"
        "Отправьте код одним сообщением — скидка сразу применится к оплате.",
        parse_mode="HTML",
        reply_markup=InlineKeyboardMarkup([
            [InlineKeyboardButton("◀️ К оплате", callback_data="renew_sub")]
        ]),
    )


async def handle_remove_promo(query, context):
    context.user_data.pop("state", None)
    from paidsub.storage import get_paid_sub_by_tg_id, update_paid_sub_field
    row = await get_paid_sub_by_tg_id(query.from_user.id)
    if row:
        await update_paid_sub_field(row[0], "pending_promo", None)
    await handle_renew_sub(query)




async def handle_how_to(query):
    from telegram import InlineKeyboardButton, InlineKeyboardMarkup
    await query.edit_message_text(
        "❓ <b>Как подключиться</b>\n"
        "Три шага, пара минут.\n\n"
        "<b>iOS, Android, Windows, macOS — INCY</b>\n"
        "<blockquote>"
        "<a href=\"https://apps.apple.com/ru/app/incy/id6756943388\">iOS</a>  ·  "
        "<a href=\"https://play.google.com/store/apps/details?id=llc.itdev.incy&amp;pli=1\">Android</a>  ·  "
        "<a href=\"https://github.com/INCY-DEV/incy-platforms/releases/latest/download/incy-windows-setup.exe\">Windows</a>  ·  "
        "<a href=\"https://apps.apple.com/ru/app/incy/id6756943388\">macOS</a>"
        "</blockquote>\n"
        "<i>Дальше всё так же: скопируйте ссылку и вставьте её в INCY.</i>\n\n"
        "🔄 <b>Если INCY не подошёл — Happ</b>\n"
        "<blockquote>"
        "<a href=\"https://apps.apple.com/us/app/happ-proxy-utility/id6504287215\">iOS</a>  ·  "
        "<a href=\"https://play.google.com/store/apps/details?id=com.happproxy\">Android</a>  ·  "
        "<a href=\"https://github.com/Happ-proxy/happ-desktop/releases/latest/download/setup-Happ.x64.exe\">Windows</a>  ·  "
        "<a href=\"https://apps.apple.com/us/app/happ-proxy-utility/id6504287215\">macOS</a>"
        "</blockquote>\n"
        "<i>Дальше всё так же: скопируйте ссылку и вставьте её в Happ.</i>",
        parse_mode="HTML",
        reply_markup=InlineKeyboardMarkup([
            [InlineKeyboardButton("◀️ Назад", callback_data="info")],
        ]),
        disable_web_page_preview=True,
    )


async def handle_about(query):
    from web.site_deploy import doc_url
    privacy_url = doc_url("privacy")
    terms_url = doc_url("terms")

    lines = [
        "📕 <b>О сервисе</b>",
        "<b>Drebol VPN</b> — быстрый VPN без логов, который живёт в Telegram.", "",
        "<blockquote>🖥 <b>Любая платформа</b>\n"
        "iOS, Android, Windows и macOS\n\n"
        "🛡 <b>Без логов</b>\n"
        "Не храним данные о вашей активности\n\n"
        "💳 <b>Честные платежи</b>\n"
        "Без скрытых списаний и автопродления</blockquote>",
    ]
    docs = []
    if privacy_url:
        docs.append(f'<a href="{privacy_url}">Политика конфиденциальности</a>')
    if terms_url:
        docs.append(f'<a href="{terms_url}">Пользовательское соглашение</a>')
    if docs:
        lines += ["", "📄 " + "  ·  ".join(docs)]

    await query.edit_message_text(
        "\n".join(lines),
        parse_mode="HTML",
        reply_markup=back_info(),
        disable_web_page_preview=True,
    )


async def handle_prices(query):
    """Витрина цен: сколько стоит и что входит."""
    from paidsub.time_parser import fmt_duration
    cfg = load_config()

    price = cfg.get("paid_price", 0) or 0
    trial_period = cfg.get("paid_trial_period")
    traffic = int(cfg.get("paid_preset_traffic", 0) or 0)
    # устройства — это лимит HWID из настроек платных подписок
    devices = int(cfg.get("paid_preset_hwid", 0) or 0)
    device_price = int(cfg.get("device_price", 0) or 0)

    lines = ["💰 <b>Цены</b>", ""]
    if trial_period:
        lines += [f"🆓 <b>Пробный период</b> — {fmt_duration(trial_period)} бесплатно", ""]

    # Тарифы — то же, что человек увидит при продлении.
    # Пока их нет, показываем одну цену из общих настроек.
    from core.database import list_tariffs
    tariffs = await list_tariffs(only_active=True)
    if tariffs:
        lines.append("💳 <b>Тарифы</b>")
        rows = []
        base = None
        for _id, _name, t_period, t_price, _a, _s in tariffs:
            per_month = t_price / (t_period / 2592000) if t_period else None
            note = ""
            # выгода длинных тарифов относительно самого короткого
            if base and per_month and per_month < base * 0.97:
                note = f"  <i>выгода {round((1 - per_month / base) * 100)}%</i>"
            if base is None and per_month:
                base = per_month
            rows.append(f"{fmt_duration(t_period)} — <b>{t_price} ₽</b>{note}")
        lines.append("<blockquote>" + "\n".join(rows) + "</blockquote>")
    elif price:
        lines.append("💳 <b>Подписка</b>")
        lines.append(f"<blockquote><b>{price} ₽</b></blockquote>")

    if devices > 0:
        word = "устройства" if devices % 10 == 1 and devices % 100 != 11 else "устройств"
        dev_line = f"📱 До {devices} {word} одновременно"
    else:
        dev_line = "📱 Без ограничения устройств"
    perks = [dev_line,
             "📶 Безлимитный трафик" if traffic <= 0 else f"📶 {traffic} ГБ трафика",
             "🖥 iOS, Android, Windows, macOS"]
    if devices > 0 and device_price > 0:
        perks.append(f"➕ Доп. устройство — {device_price} ₽")
    lines += ["", "✨ <b>В каждом тарифе</b>",
              "<blockquote>" + "\n".join(perks) + "</blockquote>"]

    await query.edit_message_text(
        "\n".join(lines),
        parse_mode="HTML",
        reply_markup=back_info(),
    )


async def handle_copy_sub(query, context):
    """Фолбэк для старых версий Telegram: присылает ссылку отдельным сообщением."""
    user_id = query.from_user.id
    from paidsub.storage import get_paid_sub_by_tg_id
    row = await get_paid_sub_by_tg_id(user_id)
    if not row:
        await query.answer("Подписка не найдена. Откройте главное меню — там ваш актуальный статус и оформление", show_alert=True)
        return
    sub_url = primary_sub_url(row[5])
    await context.bot.send_message(
        chat_id=user_id,
        text=f"<code>{sub_url}</code>",
        parse_mode="HTML",
        disable_web_page_preview=True,
    )


async def handle_qr_code(query, context):
    from paidsub.storage import get_paid_sub_by_tg_id
    user_id = query.from_user.id
    row = await get_paid_sub_by_tg_id(user_id)
    if not row:
        await query.answer("Подписка не найдена. Откройте главное меню — там ваш актуальный статус и оформление", show_alert=True)
        return
    sub_url = primary_sub_url(row[5])
    try:
        import qrcode
        from io import BytesIO
        qr = qrcode.make(sub_url)
        buf = BytesIO()
        qr.save(buf, format="PNG")
        buf.seek(0)
        await context.bot.send_photo(
            chat_id=user_id,
            photo=buf,
            caption="🔳 <b>QR-код подписки</b>\n\n"
                    "<i>Отсканируйте его в INCY или Happ — подписка добавится сама.</i>",
            parse_mode="HTML",
        )
        await query.answer()
    except ImportError:
        await query.answer("Не получилось сделать QR-код. Пользуйтесь ссылкой подписки — она работает так же", show_alert=True)


async def handle_reissue_key(query, context):
    """Спрашивает подтверждение: перевыпуск рвёт доступ на всех устройствах."""
    from telegram import InlineKeyboardButton, InlineKeyboardMarkup
    from paidsub.storage import get_paid_sub_by_tg_id
    row = await get_paid_sub_by_tg_id(query.from_user.id)
    if not row:
        await query.answer("Подписка не найдена. Откройте главное меню — там ваш актуальный статус и оформление", show_alert=True)
        return
    await query.edit_message_text(
        "🔁 <b>Перевыпустить ключ?</b>\n\n"
        "<blockquote>⚠️ Старая ссылка перестанет работать на всех устройствах. "
        "Новую нужно будет заново вставить в приложение.</blockquote>\n\n"
        "<i>Пригодится, если ссылка попала в чужие руки.</i>",
        parse_mode="HTML",
        reply_markup=InlineKeyboardMarkup([
            [InlineKeyboardButton("🔁 Да, перевыпустить", callback_data="reissue_do")],
            [InlineKeyboardButton("❌ Отмена", callback_data="my_paid_sub")],
        ]),
    )


async def handle_reissue_do(query, context):
    """Меняет ссылку подписки: новый subId и UUID, данные подписки на месте."""
    from telegram import InlineKeyboardButton, InlineKeyboardMarkup
    from paidsub.storage import get_paid_sub_by_tg_id
    from core.log_channel import send_log

    user_id = query.from_user.id
    row = await get_paid_sub_by_tg_id(user_id)
    if not row:
        await query.answer("Подписка не найдена. Откройте главное меню — там ваш актуальный статус и оформление", show_alert=True)
        return
    sub_id = row[0]

    await query.edit_message_text("⏳ Перевыпускаю ключ…")

    from paidsub import service as _svc
    bot = context.bot if hasattr(context, "bot") else None
    result = await _svc.reissue_sub(sub_id, kind="paid", bot=bot)
    if not result.get("ok"):
        # техническая причина нужна админу, человеку — что делать дальше
        await send_log(context.bot,
            f"⚠️ Перевыпуск не удался: <code>{user_id}</code>" + chr(10)
            + f"<code>{escape(str(result.get('error')))}</code>")
        await query.edit_message_text(
            "😕 <b>Не получилось</b>" + chr(10) + chr(10)
            + "<blockquote>Ничего не сломалось — старая ссылка продолжает работать.</blockquote>" + chr(10) + chr(10)
            + "<i>Попробуйте чуть позже или напишите в поддержку.</i>",
            parse_mode="HTML",
            reply_markup=_kb(_support_row()
                             + [InlineKeyboardButton("◀️ Назад", callback_data="my_paid_sub")]),
        )
        return

    # человеку — только sub.drbl.tech (в базе/панели ссылка хранится с key)
    new_url = primary_sub_url(result["new_url"])
    await send_log(context.bot,
        f"🔁 Перевыпуск ключа: <code>{user_id}</code>" + chr(10)
        + f"🔗 {escape(new_url)}"
    )

    try:
        from telegram import CopyTextButton
        copy_btn = InlineKeyboardButton("📋 Скопировать ссылку",
                                        copy_text=CopyTextButton(text=new_url))
    except (ImportError, TypeError):
        copy_btn = InlineKeyboardButton("📋 Скопировать ссылку", callback_data="copy_sub")

    await query.edit_message_text(
        "✅ <b>Ключ перевыпущен</b>" + chr(10) + chr(10)
        + "🔑 <b>Новая ссылка</b>" + chr(10)
        + f"<code>{escape(new_url)}</code>" + chr(10) + chr(10)
        + "<i>Удалите старую подписку в приложении и вставьте эту.</i>",
        parse_mode="HTML",
        reply_markup=InlineKeyboardMarkup([
            [copy_btn, InlineKeyboardButton("🔳 QR-код", callback_data="qr_code")],
            [InlineKeyboardButton("◀️ К подписке", callback_data="my_paid_sub")],
        ]),
        disable_web_page_preview=True,
    )


async def handle_referral(query, context):
    user = query.from_user
    bot_info = await context.bot.get_me()
    ref_link = f"https://t.me/{bot_info.username}?start=ref_{user.id}"

    from paidsub.storage import get_referral_stats, get_referral_list
    from paidsub.time_parser import fmt_duration
    from core.database import get_user_info

    stats = await get_referral_stats(user.id)
    ref_rows = await get_referral_list(user.id)
    cfg = load_config()
    bonus = cfg.get("referral_bonus")
    invited_bonus = cfg.get("referral_invited_bonus")
    head = ["👥 <b>Приглашайте друзей</b>",
            "И получайте дни к подписке за каждого."]
    gifts = []
    if bonus:
        gifts.append(f"🎁 Вам: <b>+{fmt_duration(bonus)}</b> за каждого друга")
    if invited_bonus:
        gifts.append(f"🤝 Другу: <b>+{fmt_duration(invited_bonus)}</b> при регистрации")
    if gifts:
        head += ["", "<blockquote>" + "\n".join(gifts) + "</blockquote>"]

    stat = [f"👤 Приглашено: <b>{stats['total']}</b>",
            f"✅ Получили бонус: <b>{stats['rewarded']}</b>"]
    if stats["total_bonus"] > 0:
        stat.append(f"⏱ Вам начислено: <b>+{fmt_duration(stats['total_bonus'])}</b>")
    body = ["📊 <b>Ваша статистика</b>",
            "<blockquote>" + "\n".join(stat) + "</blockquote>"]

    link = ["🔗 <b>Ваша ссылка</b>",
            f"<code>{ref_link}</code>",
            "<i>Нажмите, чтобы скопировать, или поделитесь кнопкой ниже.</i>"]

    blocks = ["\n".join(head), "\n".join(body), "\n".join(link)]

    if ref_rows:
        invited = []
        for tg_id, rewarded, bonus_sec, created_at in ref_rows[:10]:
            u_info = await get_user_info(tg_id)
            name = escape(str(u_info[1] if u_info and u_info[1] else tg_id))
            when = _ref_date(created_at)
            mark = "✅" if rewarded else "⏳"
            gift = (f"+{fmt_duration(bonus_sec)}" if rewarded and bonus_sec
                    else "бонус после оплаты")
            invited.append(f"{mark} <b>{name}</b> · {when} · {gift}")
        if len(ref_rows) > 10:
            invited.append(f"<i>…и ещё {len(ref_rows) - 10}</i>")
        blocks.append("👥 <b>Приглашённые</b>\n<blockquote expandable>"
                      + "\n".join(invited) + "</blockquote>")

    from telegram import InlineKeyboardButton, InlineKeyboardMarkup
    share_text = "Попробуй Drebol VPN — быстрый и безопасный VPN!"
    share_url = f"https://t.me/share/url?url={ref_link}&text={share_text}"
    kb = InlineKeyboardMarkup([
        [InlineKeyboardButton("📤 Поделиться с другом", url=share_url)],
        [InlineKeyboardButton("◀️ Назад", callback_data="back_start")],
    ])

    await query.edit_message_text(
        "\n\n".join(blocks),
        parse_mode="HTML",
        reply_markup=kb,
        disable_web_page_preview=True,
    )


def _ref_date(raw) -> str:
    """Дата приглашения в привычном виде. База хранит её как YYYY-MM-DD."""
    from datetime import datetime
    text = str(raw or "")[:10]
    try:
        return datetime.strptime(text, "%Y-%m-%d").strftime("%d.%m.%Y")
    except ValueError:
        return text


async def handle_info(query):
    """Раздел «Инфо»: как подключиться, цены, документы."""
    from telegram import InlineKeyboardButton, InlineKeyboardMarkup
    await query.edit_message_text(
        "ℹ️ <b>Информация</b>\n\n"
        "<i>Как подключиться, сколько стоит и кто мы.</i>",
        parse_mode="HTML",
        reply_markup=InlineKeyboardMarkup([
            [InlineKeyboardButton("❓ Как подключиться", callback_data="how_to")],
            [InlineKeyboardButton("💰 Цены", callback_data="prices"),
             InlineKeyboardButton("📕 О сервисе", callback_data="about")],
            [InlineKeyboardButton("◀️ Назад", callback_data="back_start")],
        ]),
    )


# Приложения, которыми подключаются: как оно представляется → как показываем.
# Панель кладёт название по-разному (userAgent, appName…), поэтому ищем по всему
_APPS = (
    ("happ", "Happ"), ("incy", "INCY"), ("hiddify", "Hiddify"),
    ("streisand", "Streisand"), ("shadowrocket", "Shadowrocket"),
    ("v2rayng", "v2RayNG"), ("v2rayn", "v2RayN"), ("v2box", "V2Box"),
    ("nekobox", "NekoBox"), ("nekoray", "NekoRay"), ("sing-box", "sing-box"),
    ("singbox", "sing-box"), ("clash", "Clash"), ("foxray", "FoXray"),
    ("karing", "Karing"), ("exclave", "Exclave"), ("throne", "Throne"),
    ("husi", "Husi"), ("loon", "Loon"), ("stash", "Stash"), ("quantumult", "Quantumult"),
)

_OS_ICONS = (("ios", "🍎"), ("mac", "🍎"), ("iphone", "🍎"), ("ipad", "🍎"),
             ("android", "🤖"), ("windows", "🪟"), ("win", "🪟"),
             ("linux", "🐧"), ("tv", "📺"))


def _pick(item: dict, *keys) -> str:
    for k in keys:
        val = item.get(k)
        if val:
            return str(val).strip()
    return ""


def _device_app(item: dict) -> str:
    """Каким приложением подключались — Happ, INCY и так далее."""
    blob = " ".join(str(item.get(k, "")) for k in
                    ("userAgent", "user_agent", "ua", "appName", "app", "client",
                     "clientName", "deviceApp", "software", "platform")).lower()
    for needle, name in _APPS:
        if needle in blob:
            return name
    # «Happ/2.1.0 (iPhone)» — берём то, что стоит до слеша
    raw = _pick(item, "userAgent", "user_agent", "ua", "appName", "client")
    head = raw.split("/")[0].strip()
    return head if 1 < len(head) <= 20 else ""


def _device_title(item: dict) -> str:
    """Что за устройство: модель и система, насколько панель их знает."""
    model = _pick(item, "deviceModel", "model", "deviceName", "device", "name")
    system = _pick(item, "deviceOs", "os", "osVersion", "system", "platform")
    parts = [p for p in (model, system) if p]
    # «Windows 11 · Windows» или «iPhone · iPhone 15» — оставляем подробное
    if len(parts) == 2:
        a, b = parts[0].lower(), parts[1].lower()
        if a in b:
            parts.pop(0)
        elif b in a:
            parts.pop(1)
    return " · ".join(parts) or "устройство"


def _os_icon(text: str) -> str:
    low = text.lower()
    for needle, icon in _OS_ICONS:
        if needle in low:
            return icon
    return "📱"


async def handle_my_devices(query, context=None):
    """Устройства клиента: что подключено, откуда и чем — и что можно отключить."""
    from telegram import InlineKeyboardButton, InlineKeyboardMarkup
    from paidsub.storage import get_paid_sub_by_tg_id
    from paidsub import service as _svc
    user = query.from_user
    row = await get_paid_sub_by_tg_id(user.id)
    if not row:
        await query.answer("Подписка не найдена. Откройте главное меню — там ваш актуальный статус и оформление", show_alert=True)
        return
    limit = int(row[8] or 0)
    await query.edit_message_text("📱 Смотрю устройства…")
    r = await _svc.list_devices(row[0], kind="paid")
    cfg = load_config()
    price = int(cfg.get("device_price") or 0)
    max_extra = int(cfg.get("device_max_extra") or 5)
    bought = int(row[18]) if len(row) > 18 and row[18] else 0

    kb = []
    if not limit:
        lines = ["📱 <b>Устройства</b>", "",
                 "<blockquote>Без ограничений — подключайте сколько нужно.</blockquote>"]
    elif not r.get("ok"):
        lines = ["📱 <b>Устройства</b>", "",
                 f"<blockquote>Можно подключить: <b>до {limit}</b></blockquote>", "",
                 "<i>Список сейчас недоступен — загляните чуть позже.</i>"]
    else:
        items = r["items"]
        lines = ["📱 <b>Устройства</b>",
                 f"Подключено <b>{len(items)} из {limit}</b>", ""]
        for i, d in enumerate(items[:10], 1):
            title = _device_title(d)
            app = _device_app(d)
            when = _when_ms(_pick(d, "lastSeen", "lastUpdate", "updatedAt",
                                  "lastOnline", "createdAt", "time"))
            lines.append(f"{i}. {_os_icon(title)} <b>{escape(title)}</b>")
            tail = " · ".join(x for x in (f"📲 {escape(app)}" if app else "",
                                          f"был {when}" if when else "") if x)
            if tail:
                lines.append(f"      <i>{tail}</i>")
            # на кнопке только модель: длинный хвост с системой всё равно обрежется
            short = title.split(" · ")[0]
            if len(short) > 16:
                short = short[:15].rstrip() + "…"
            kb.append([InlineKeyboardButton(
                f"🗑 Отключить {i} · {short}",
                callback_data=f"dev_del:{str(d.get('id'))[:20]}")])
        if not items:
            lines.append("<blockquote>Пока ни одного — подключитесь в приложении.</blockquote>")
        else:
            if len(items) >= limit:
                lines += ["", "<blockquote>⚠️ Все места заняты — отключите лишнее "
                          "или добавьте ещё.</blockquote>"]
            lines += ["", "<i>Не узнали устройство? Отключите его "
                      "и перевыпустите ключ.</i>"]
    if limit and price > 0 and bought < max_extra:
        kb.append([InlineKeyboardButton(f"➕ Добавить место · {price} ₽",
                                        callback_data="dev_buy_menu")])
    kb.append([InlineKeyboardButton("◀️ К подписке", callback_data="my_paid_sub")])
    await query.edit_message_text("\n".join(lines), parse_mode="HTML",
                                  reply_markup=InlineKeyboardMarkup(kb))


def _when_ms(value) -> str:
    """Когда устройство было на связи.

    Панель отдаёт то миллисекунды, то секунды, то строку с датой —
    разбираем все варианты, а непонятное просто не показываем.
    """
    from datetime import datetime
    if value in (None, "", 0, "0"):
        return ""
    try:
        num = int(float(value))
        # секунды это или миллисекунды — видно по порядку числа
        if num > 10 ** 12:
            num //= 1000
        if num <= 0:
            return ""
        dt = datetime.fromtimestamp(num)
    except (TypeError, ValueError, OSError, OverflowError):
        text = str(value).strip().replace("T", " ")[:19]
        for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M", "%d.%m.%Y %H:%M:%S",
                    "%d.%m.%Y %H:%M", "%Y-%m-%d"):
            try:
                dt = datetime.strptime(text, fmt)
                break
            except ValueError:
                continue
        else:
            return ""
    today = datetime.now().date()
    if dt.date() == today:
        return f"сегодня в {dt.strftime('%H:%M')}"
    return dt.strftime("%d.%m в %H:%M")


async def handle_dev_del(query, context, ref: str):
    """Клиент сам отключает своё устройство и освобождает слот."""
    from paidsub.storage import get_paid_sub_by_tg_id
    from paidsub import service as _svc
    row = await get_paid_sub_by_tg_id(query.from_user.id)
    if not row:
        await query.answer("Подписка не найдена. Откройте главное меню — там ваш актуальный статус и оформление", show_alert=True)
        return
    res = await _svc.delete_device(row[0], ref, kind="paid", history=False)
    if res.get("ok"):
        await query.answer("Устройство отключено")
    elif res.get("error") == "gone":
        await query.answer("Это устройство уже отключено", show_alert=True)
    else:
        await query.answer("Не получилось отключить устройство. Попробуйте позже или напишите в поддержку", show_alert=True)
    await handle_my_devices(query, context)


async def handle_dev_buy_menu(query, context):
    from telegram import InlineKeyboardButton, InlineKeyboardMarkup
    from paidsub.storage import get_paid_sub_by_tg_id
    cfg = load_config()
    price = int(cfg.get("device_price") or 0)
    max_extra = int(cfg.get("device_max_extra") or 5)
    row = await get_paid_sub_by_tg_id(query.from_user.id)
    if not row or price <= 0:
        await query.answer("Сейчас недоступно. Проверьте, что подписка активна, или напишите в поддержку", show_alert=True)
        return
    bought = int(row[18]) if len(row) > 18 and row[18] else 0
    left = max(0, max_extra - bought)
    if left <= 0:
        await query.answer("Больше устройств добавить нельзя — у вас уже максимум. Если мест не хватает, напишите в поддержку", show_alert=True)
        return
    kb = [[InlineKeyboardButton(f"+{n} — {n * price} ₽", callback_data=f"dev_buy:{n}")]
          for n in range(1, min(3, left) + 1)]
    kb.append([InlineKeyboardButton("◀️ Назад", callback_data="my_devices")])
    await query.edit_message_text(
        "➕ <b>Добавить устройства</b>\n\n"
        f"<blockquote>Одно место — <b>{price} ₽</b>\n"
        "Действует до конца оплаченного срока.</blockquote>\n\n"
        "<i>Сколько мест добавить?</i>",
        parse_mode="HTML", reply_markup=InlineKeyboardMarkup(kb),
    )


async def handle_dev_buy(query, context, count: int):
    """Счёт на докуп устройств — теми же платежами, что и продление."""
    from telegram import InlineKeyboardButton, InlineKeyboardMarkup
    import services.platega_api as pg
    from core.database import add_payment
    from paidsub.storage import get_paid_sub_by_tg_id
    user = query.from_user
    cfg = load_config()
    price = int(cfg.get("device_price") or 0)
    max_extra = int(cfg.get("device_max_extra") or 5)
    row = await get_paid_sub_by_tg_id(user.id)
    if not row or price <= 0 or not int(row[8] or 0):
        await query.answer("Сейчас недоступно. Проверьте, что подписка активна, или напишите в поддержку", show_alert=True)
        return
    bought = int(row[18]) if len(row) > 18 and row[18] else 0
    count = max(1, min(int(count), max(0, max_extra - bought)))
    if not count:
        await query.answer("Больше устройств добавить нельзя — у вас уже максимум. Если мест не хватает, напишите в поддержку", show_alert=True)
        return
    if not pg.is_configured():
        await query.edit_message_text(
            "➕ <b>Оплата сейчас недоступна</b>\n\n"
            "<blockquote>Напишите в поддержку — добавим устройства вручную.</blockquote>",
            parse_mode="HTML",
            reply_markup=_kb(_support_row(),
                             [InlineKeyboardButton("◀️ Назад", callback_data="my_devices")]),
        )
        return

    amount = count * price
    await query.edit_message_text("⏳ Готовлю счёт…")
    urls = _pay_urls()
    from core.database import set_payment_external_id, set_payment_status
    pay_id = await add_payment(
        tg_id=user.id, provider="platega", external_id=None,
        amount=amount, period_seconds=None, pay_url="",
        kind="devices", extra=count,
    )
    result = await pg.create_payment(
        amount=amount, description=f"Устройства Drebol VPN · +{count} · {user.id}",
        tg_id=user.id, username=user.username,
        order_id=f"drebol-{pay_id}",
        success_url=urls.get("success"),
        fail_url=urls.get("fail"),
        back_url=urls.get("back"),
    )
    if not result["ok"]:
        await set_payment_status(pay_id, "error", result["error"])
        await query.edit_message_text(
            "😕 <b>Не получилось создать счёт</b>\n\n"
            "<blockquote>Платёжная система не ответила. Деньги не списаны.</blockquote>",
            parse_mode="HTML",
            reply_markup=_kb([InlineKeyboardButton("🔁 Попробовать ещё раз",
                                                   callback_data="dev_buy_menu")],
                             _support_row()),
        )
        return
    await set_payment_external_id(pay_id, result["payment_id"], result["url"])
    await query.edit_message_text(
        "🧾 <b>Счёт готов</b>\n\n"
        f"<blockquote>💰 Сумма: <b>{amount} ₽</b>\n"
        f"📱 Устройств: <b>+{count}</b></blockquote>\n\n"
        "<i>Оплатите по кнопке ниже — места добавятся сами.</i>\n\n" + _pay_consent_line(),
        parse_mode="HTML",
        reply_markup=InlineKeyboardMarkup([
            [InlineKeyboardButton(f"💳 Оплатить {amount} ₽", url=result["url"])],
            [InlineKeyboardButton("📱 Мои устройства", callback_data="my_devices")],
        ]),
    )


# ── Главный экран ─────────────────────────────────────────────────────────────

# Кому прямо сейчас выдаётся триал: двойное нажатие «Я подписался» иначе
# создало бы в панели два клиента на одного человека
_ISSUING: set = set()


async def ensure_trial(user, context, on_start=None) -> bool:
    """Выдаёт пробный период сразу, без нажатия «Моя подписка».

    Срабатывает, только когда выдача без одобрения включена (⚡ Авто-триал),
    выдача триалов не выключена в техработах и пресеты заполнены. Админу и
    помощникам не выдаём. True — подписку только что создали.
    on_start вызывается перед созданием: показать «⏳ …», пока идёт панель.
    """
    from features.staff import is_helper
    if user.id == ADMIN_ID or is_helper(user.id):
        return False
    from paidsub.storage import (get_paid_sub_by_tg_id, get_pending_request,
                                 add_request, resolve_request, add_history)
    if await get_paid_sub_by_tg_id(user.id):
        return False
    cfg = load_config()
    if not cfg.get("auto_approve_trial", False):
        return False
    import core.maintenance as mnt
    if not mnt.feature_enabled("trial"):
        return False
    from paidsub.handlers import _paid_presets_ready, do_create_paid_sub, _process_referral_bonus
    if not _paid_presets_ready(cfg):
        return False
    if user.id in _ISSUING:
        return False

    _ISSUING.add(user.id)
    try:
        if await get_paid_sub_by_tg_id(user.id):
            return False
        if on_start:
            try:
                await on_start()
            except Exception:
                pass
        if not await get_pending_request(user.id):
            await add_request(user.id)
        await resolve_request(user.id, "approved")
        await add_history(user.id, "trial_approved", "Авто-выдача при входе")

        replies = []

        async def _collect(text, **kw):
            replies.append(text)

        await do_create_paid_sub(None, user.id, context, _collect, trial=True, for_user=True)
        created = bool(await get_paid_sub_by_tg_id(user.id))

        from core.log_channel import send_log
        uname = escape(f"@{user.username}" if user.username else f"id{user.id}")
        who = escape(str(user.first_name or user.id))
        if created:
            # Бонус и лог — побочные эффекты: их сбой не должен ронять
            # выдачу, иначе человек навсегда останется на «⏳ Готовлю
            # ваш доступ…», хотя подписка уже создана.
            try:
                await _process_referral_bonus(user.id, context)
            except Exception:
                # Молча глотать нельзя: так реферальные бонусы терялись
                # с ноября, и никто не видел причины. Тик доначисления
                # (referral_bonus_tick) доберёт этот бонус позже.
                import logging
                logging.exception(
                    "Реферальный бонус не начислен при выдаче триала %s",
                    user.id)
                try:
                    await send_log(context.bot,
                        f"⚠️ Реферальный бонус не начислен при выдаче "
                        f"триала <code>{user.id}</code> — тик доначисления "
                        f"попробует ещё раз, подробности в journalctl")
                except Exception:
                    pass
            try:
                # Предпроверка антифрода: отпечатков у новичка ещё нет, но
                # ник/почта/пригласивший уже могут совпасть с пойманными.
                from features.fraud import pre_trial_check
                warns = await pre_trial_check(user.id)
                if warns:
                    await context.bot.send_message(
                        chat_id=ADMIN_ID,
                        text=("🕵 <b>Триал выдан, но есть совпадения</b>\n\n"
                              f"{who} ({uname}) · <code>{user.id}</code>\n"
                              + "\n".join(f"· {escape(w)}" for w in warns)
                              + "\n\n<i>Триал не блокировался — проверь в "
                                "«Повторные триалы», когда появятся устройства.</i>"),
                        parse_mode="HTML")
            except Exception:
                pass
            try:
                await send_log(context.bot,
                    f"⚡ Триал выдан при входе: {who} ({uname}) · <code>{user.id}</code>")
            except Exception:
                pass
        else:
            # панель не ответила — человек увидит обычное меню, а админ причину
            reason = escape(replies[-1][:300]) if replies else "неизвестно"
            try:
                await send_log(context.bot,
                    f"⚠️ Не удалось выдать триал при входе: {who} · <code>{user.id}</code>\n"
                    f"{reason}")
            except Exception:
                pass
        return created
    except Exception as ex:
        # Сбой после создания не должен глушить выдачу: если подписка
        # в базе уже есть — для вызывающего это успех, меню покажется.
        try:
            await send_log(context.bot,
                f"⚠️ Сбой хвоста авто-триала у <code>{user.id}</code>: "
                f"{escape(str(ex)[:200])}")
        except Exception:
            pass
        try:
            return bool(await get_paid_sub_by_tg_id(user.id))
        except Exception:
            return False
    finally:
        _ISSUING.discard(user.id)


async def _sub_summary(row, frozen: bool = False, extra=None) -> tuple:
    """Карточка подписки для главного экрана — цитатой, чтобы читалась блоком.

    extra — строки с трафиком и устройствами из _sub_facts (могут быть пустыми).
    Ссылку сюда не кладём: она идёт отдельным блоком под карточкой.
    Возвращает (карточка, работает_ли_доступ) — у закончившейся ссылку
    не показываем, там одна дорога: продлить.
    """
    from datetime import datetime
    from paidsub.storage import get_paid_sub, parse_sub_date
    from paidsub.time_parser import fmt_duration_precise
    status = row[11] if len(row) > 11 else "active"
    renewed = row[12] if len(row) > 12 else 0
    plan = "💎 <b>Премиум</b>" if renewed else "🆓 <b>Пробный период</b>"

    full = await get_paid_sub(row[0])
    end = parse_sub_date(full[18]) if full and len(full) > 18 and full[18] else None
    end = end or parse_sub_date(row[6])
    left = int((end - datetime.now()).total_seconds()) if end else 0

    if status == "expired" or (left <= 0 and status != "renewal"):
        return (f"<blockquote>{plan}  ·  🔴 Закончилась\n"
                "Продлите — доступ вернётся сразу.</blockquote>"), False

    if frozen:
        mark = "❄️ Заморожена"
    elif status == "renewal":
        mark = "🟡 Ждёт оплаты"
    else:
        mark = "🟢 Активна"
    until = end.strftime("%d.%m.%Y, %H:%M") if end else escape(str(row[6]))
    lines = [f"{plan}  ·  {mark}", "",
             f"⏳ Осталось: <b>{fmt_duration_precise(max(left, 0))}</b>",
             f"📅 Действует до: <b>{until}</b>"]
    lines += extra or []
    return "<blockquote>" + "\n".join(lines) + "</blockquote>", True


async def _sub_facts(row) -> list:
    """Трафик, остаток LTE и устройства — то, что человек хочет видеть сразу.

    Панель может не ответить: тогда просто не показываем строку,
    а не пугаем ошибкой на главном экране.
    """
    email, limit_hwid, total_gb = row[2], int(row[8] or 0), int(row[9] or 0)
    lines = []
    try:
        from services.panel import get_client_traffic
        t = await get_client_traffic(email)
        if t.get("success"):
            used = t.get("up", 0) + t.get("down", 0)
            if total_gb > 0:
                lines.append(f"📊 Трафик: <b>{_fmt_bytes_user(used)}</b> из {total_gb} ГБ")
                lines.append(f"<code>{_progress_bar(used / 1024 ** 3, total_gb)}</code>")
            else:
                lines.append(f"📊 Трафик: <b>{_fmt_bytes_user(used)}</b> · без лимита")
    except Exception:
        pass
    # Остаток LTE-серверов — той же строкой в цитате подписки.
    # Панель может не ответить или LTE-узлов может не быть: тогда строку
    # просто не показываем, а не пугаем ошибкой на главном экране.
    from services.remnawave import lte_limit_off as _lte_off_s
    if not _lte_off_s():
        try:
            from config import load_config
            from services.remnawave import (is_configured, lte_limit_gb,
                                   make_username, user_cdn_usage)
            lte_limit = lte_limit_gb(row[19] if len(row) > 19 else None,
                                     load_config().get("paid_preset_lte"))
            if lte_limit == 0:
                lines.append("📡 LTE-серверы: <b>закрыты</b>")
            elif is_configured():
                r = await user_cdn_usage(make_username(email or "", 0))
                if r.get("ok") and r.get("cdn_nodes"):
                    left_gb = max(0.0, lte_limit - r["used_bytes"] / 1024 ** 3)
                    lines.append(f"📡 Остаток LTE-серверов: <b>{left_gb:.2f} ГБ</b> "
                                 f"из {lte_limit} ГБ")
        except Exception:
            pass
    if limit_hwid:
        lines.append(f"📱 Устройства: <b>до {limit_hwid}</b>")
    return lines


def _link_block(sub_url) -> str:
    """Ссылка подписки отдельным блоком: нажатие по <code> копирует её."""
    sub_url = primary_sub_url(sub_url)
    return ("🔗 <b>Ссылка для подключения</b>\n"
            f"<code>{escape(str(sub_url))}</code>\n"
            "<i>Нажмите на ссылку — она скопируется.</i>")


async def start_screen(user, fresh: bool = False):
    """Главный экран: приветствие, состояние подписки и меню."""
    from features.staff import is_helper
    from adminsub.storage import get_sub_by_tg_id
    from paidsub.storage import get_paid_sub_by_tg_id
    is_admin = user.id == ADMIN_ID
    has_sub = bool(await get_sub_by_tg_id(user.id))
    row = await get_paid_sub_by_tg_id(user.id)
    paid_status = (row[11] if len(row) > 11 else "active") if row else ""
    name = escape(str(user.first_name or user.id))

    if row:
        enabled = True
        try:
            from services.panel import get_client_info
            info = await get_client_info(row[2])
            enabled = info.get("enabled", True) if info.get("success") else True
        except Exception:
            pass
        card, alive = await _sub_summary(row, frozen=not enabled, extra=await _sub_facts(row))
        if fresh:
            text = (f"🎉 <b>{name}, пробный период активирован!</b>\n"
                    "Остался один шаг — подключиться.\n\n"
                    f"{card}\n\n"
                    f"{_link_block(row[5])}\n\n"
                    "<b>Как подключиться</b>\n"
                    "1️⃣ Скопируйте ссылку выше\n"
                    "2️⃣ Откройте INCY и вставьте её\n"
                    "3️⃣ Включите VPN — готово ✅")
        else:
            text = (f"👋 Привет, {name}!\n"
                    "Ваша подписка <b>Drebol VPN</b>:\n\n"
                    f"{card}"
                    + (f"\n\n{_link_block(row[5])}" if alive else ""))
    else:
        text = (f"👋 Привет, {name}!\n"
                "Это <b>Drebol VPN</b> — быстрый VPN без логов 🔒\n\n"
                "<blockquote>⚡ Подключение за минуту\n"
                "📱 iOS · Android · Windows · macOS\n"
                "🛟 Поддержка прямо в боте</blockquote>\n\n"
                "Выберите, что сделать 👇")
    return text, main_keyboard(is_admin, has_sub, paid_status, is_helper(user.id))


async def handle_back_start(query, user):
    text, markup = await start_screen(user)
    await query.edit_message_text(text, parse_mode="HTML", reply_markup=markup,
                                  disable_web_page_preview=True)


