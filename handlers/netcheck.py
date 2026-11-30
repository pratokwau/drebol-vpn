"""Проверка наших доменов и IP по блокировкам и доступности из РФ.

Экран в админке «🌐 Проверка операторов», три слоя:

1. q2ip (services/q2ip.py) — TCP-подключения на реальные порты
   прямых хостов с резидентных (домашних) сетей российских
   провайдеров в 6 регионах + контрольная проба из-за рубежа.
2. Cheburcheck (services/cheburcheck.py) — статус доменов
   и IP прямых хостов по спискам блокировок РКН: в списках
   или нет, заблокированные подсети, счётчики жалоб.
3. Сканеры Cheburcheck (/probe, тот же модуль) — живые пробы
   доменов и IP прямых хостов из сетей провайдеров РФ: вердикты
   ТСПУ/SNI/DNS/CDN. Работают только при заданном API-токене
   (config.json, netcheck.cheburcheck_token); без токена слоя
   нет, остальные два работают как раньше.

Все сервисы режут частые запросы лимитами, поэтому запросы идут
по одному, с паузами и повторами до окончательного ответа —
проверка занимает от минуты до нескольких минут. Сначала
показываем «⏳ Проверяю…», потом таблицу. Сбой одного слоя не
роняет остальные — его блок показывается как недоступный.

Настройки («⚙️ Настройки»): какие домены проверять (IP прямых
хостов проверяются всегда). Хранятся в config.json, ключ
"netcheck": {"domains": [подписи], "operators": [подписи]} — поле
operators осталось от Globalping-эпохи и нужно только веб-админке;
здесь оно не трогается. Хотя бы один домен остаётся включённым
всегда.
"""

from datetime import datetime
from zoneinfo import ZoneInfo

from telegram import InlineKeyboardButton, InlineKeyboardMarkup
from telegram.ext import ContextTypes

from config import load_config, save_config
import services.cheburcheck as cc
import services.q2ip as q2
import services.globalping as gp  # только OPERATORS для веб-админки


def get_netcheck_selection() -> tuple[list[tuple[str, str]],
                                      list[tuple[str, str]]]:
    """Включённые домены (и legacy-операторы для веб-админки).

    Возвращает пару (домены, операторы): домены — из
    services.cheburcheck.TARGETS по config.json, операторы —
    полный список Globalping, который по-прежнему читает
    веб-админка. Телеграм-проверка операторов не использует.
    """
    cfg = load_config().get("netcheck") or {}
    dom_labels = set(cfg.get("domains") or [])
    op_labels = set(cfg.get("operators") or [])
    domains = [(label, d) for label, d in cc.TARGETS
               if not dom_labels or label in dom_labels]
    operators = [(label, a) for label, a in gp.OPERATORS
                 if not op_labels or label in op_labels]
    return (domains or cc.TARGETS, operators or gp.OPERATORS)


def _save_selection(domains: list[str], operators: list[str]) -> None:
    cfg = load_config()
    net = dict(cfg.get("netcheck") or {})
    net["domains"] = domains
    net["operators"] = operators
    cfg["netcheck"] = net
    save_config(cfg)


def _render_q2(results: list[dict] | None) -> list[str]:
    """Блок q2ip: TCP на порты хостов с резидентных сетей РФ."""
    lines = ["🏠 <b>Порты хостов с домашних сетей (q2ip)</b>"]
    if results is None:
        lines.append("⚠️ q2ip недоступен — проверка портов в этот "
                     "раз не удалась.")
        return lines
    problems: list[str] = []
    for r in results:
        head = f"<b>{r['label']}</b> — {r['shown']}"
        state = r.get("state")
        if state == "ok":
            tail = (f"✅ подключается из всех регионов "
                    f"({r['regions_ok']} из {r['regions_total']})")
            lines.append(f"{head}\n{tail}")
        elif state == "partial":
            bad = ", ".join(r.get("bad_regions", [])[:4])
            tail = (f"⚠️ <b>частично недоступен</b>: подключилось "
                    f"{r['regions_ok']} из {r['regions_total']}")
            if bad:
                tail += f" · нет связи: {bad}"
            lines.append(f"{head}\n{tail}")
        elif state == "blocked":
            bad = ", ".join(r.get("bad_regions", [])[:5])
            tail = (f"❌ <b>блок ТСПУ</b>: подключилось "
                    f"{r['regions_ok']} из {r['regions_total']} регионов")
            if bad:
                tail += f" · нет связи: {bad}"
            lines.append(f"{head}\n{tail}")
            problems.append(r["label"])
        elif state == "down":
            lines.append(f"{head}\n🔌 <b>сервер не отвечает</b> — "
                         "недоступен и из-за рубежа, это не блок")
            problems.append(r["label"])
        else:
            lines.append(f"{head}\n⚠️ не проверено ({r.get('error') or 'ошибка'})")
    ok, partial, blocked, down, error = q2.summarize(results)
    lines.append("")
    if problems:
        lines.append(f"❌ <b>Проблемы:</b> {', '.join(problems)} · "
                     f"✅ доступно: {ok} · ⚠️ частично: {partial} · "
                     f"не проверено: {error}")
    elif partial:
        lines.append(f"⚠️ Полных блоков нет · ✅ доступно: {ok} · "
                     f"частично: {partial} · не проверено: {error}")
    else:
        lines.append(f"✅ Все порты хостов доступны · доступно: {ok} · "
                     f"⚠️ не проверено: {error}")
    return lines


def _render_chebur(results: list[dict] | None) -> list[str]:
    """Блок Cheburcheck: статус целей по спискам блокировок РКН."""
    lines = ["🛡 <b>Списки блокировок (Cheburcheck)</b>"]
    if results is None:
        lines.append("⚠️ Cheburcheck недоступен — статус по спискам "
                     "в этот раз не проверен.")
        return lines
    problems: list[str] = []
    for r in results:
        head = f"<b>{r['label']}</b> — {r['shown']}"
        state = r.get("state")
        if state == "ok":
            tail = "✅ не в списках"
            if r.get("complaints"):
                tail += f" · ⚠️ жалоб за 14 дней: {r['complaints']}"
            lines.append(f"{head}\n{tail}")
        elif state == "blocked":
            tail = "❌ <b>в списках блокировок</b>"
            if r.get("subnets"):
                tail += " · подсети: " + ", ".join(
                    str(s) for s in r["subnets"][:3])
            lines.append(f"{head}\n{tail}")
            problems.append(r["label"])
        elif state == "unknown":
            lines.append(f"{head}\n❔ нет данных в базе Cheburcheck")
        else:
            lines.append(f"{head}\n⚠️ не проверено ({r.get('error') or 'ошибка'})")
    ok, blocked, unknown, error = cc.summarize(results)
    lines.append("")
    if blocked:
        lines.append(f"❌ <b>В списках: {blocked}</b> · ✅ чисто: {ok} · "
                     f"❔ нет данных: {unknown} · ⚠️ ошибок: {error}")
    else:
        lines.append(f"✅ В списках никого нет · чисто: {ok} · "
                     f"❔ нет данных: {unknown} · ⚠️ ошибок: {error}")
    return lines


def _render_probe(results: list[dict] | None,
                  token_set: bool) -> list[str]:
    """Блок сканеров Cheburcheck: живые вердикты ТСПУ/SNI по целям."""
    lines = ["🔎 <b>Сканеры ТСПУ (Cheburcheck)</b>"]
    if not token_set:
        lines.append("ℹ️ Выключены: нет API-токена Cheburcheck "
                     "в настройках.")
        return lines
    if results is None:
        lines.append("⚠️ Сканеры недоступны — живые пробы в этот "
                     "раз не удались.")
        return lines
    problems: list[str] = []
    for r in results:
        head = f"<b>{r['label']}</b> — {r['shown']}"
        state = r.get("state")
        counts = r.get("verdicts") or {}
        total = r.get("probes") or 0
        hard = counts.get("tspu_block", 0) + counts.get("sni_block", 0)
        if state == "blocked":
            kind = ("ТСПУ" if counts.get("tspu_block", 0)
                    >= counts.get("sni_block", 0) else "по SNI")
            lines.append(f"{head}\n❌ <b>блок {kind}</b>: {hard} из "
                         f"{total} сканеров")
            problems.append(r["label"])
        elif state == "partial":
            lines.append(f"{head}\n⚠️ <b>частичный блок</b>: признаки "
                         f"у {hard} из {total} сканеров")
            problems.append(r["label"])
        elif state == "dns":
            lines.append(f"{head}\n⚠️ <b>подмена DNS</b>: "
                         f"{counts.get('dns_spoofing', 0)} из {total} "
                         "сканеров")
        elif state == "cdn":
            lines.append(f"{head}\n⚠️ блок на зарубежных CDN: "
                         f"{counts.get('cdn_block', 0)} из {total} "
                         "сканеров · на контрольных хостах доступен")
        elif state == "ok":
            lines.append(f"{head}\n✅ доступен ({total} сканеров)")
        elif state == "uncertain":
            lines.append(f"{head}\n❔ неясно: ответы {total} сканеров "
                         "противоречивы")
        else:
            lines.append(f"{head}\n⚠️ не проверено "
                         f"({r.get('error') or 'ошибка'})")
    blocked, partial, ok, other = cc.probe_summarize(results)
    lines.append("")
    if problems:
        lines.append(f"❌ <b>Блоки видят:</b> {', '.join(problems)} · "
                     f"✅ чисто: {ok} · прочее: {other}")
    else:
        lines.append(f"✅ Блоков ТСПУ/SNI сканеры не видят · чисто: "
                     f"{ok} · прочее: {other}")
    return lines


def _render(q2res: list[dict] | None,
            chebur: list[dict] | None,
            probes: list[dict] | None = None,
            token_set: bool = False) -> str:
    now = datetime.now(ZoneInfo("Europe/Moscow")).strftime("%d.%m %H:%M")
    lines = ["🌐 <b>Проверка операторов</b>",
             f"<i>Проверено {now} МСК</i>", ""]
    lines.extend(_render_q2(q2res))
    lines.append("")
    lines.extend(_render_chebur(chebur))
    lines.append("")
    lines.extend(_render_probe(probes, token_set))
    return "\n".join(lines).strip()


def _settings_keyboard(note: str = "") -> tuple[str, InlineKeyboardMarkup]:
    """Текст и клавиатура экрана настроек (только домены)."""
    sel_domains, _ = get_netcheck_selection()
    sel_dom = {label for label, _ in sel_domains}
    lines = ["⚙️ <b>Настройки проверки</b>", "",
             "<i>Выбери, какие домены проверять. IP прямых хостов "
             "(Германия, Швеция, Латвия, Германия-2) проверяются "
             "всегда. Хотя бы один домен остаётся включённым.</i>", "",
             "<b>Домены:</b>"]
    for label, domain in cc.TARGETS:
        mark = "✅" if label in sel_dom else "⬜"
        lines.append(f"{mark} {label} — {domain}")
    if note:
        lines.append("")
        lines.append(f"⚠️ {note}")

    def b(text, cb):
        return InlineKeyboardButton(text, callback_data=cb)

    rows = []
    dom_row = []
    for i, (label, _) in enumerate(cc.TARGETS):
        mark = "✅" if label in sel_dom else "⬜"
        dom_row.append(b(f"{mark} {label}", f"netcheck_toggle:domain:{i}"))
        if len(dom_row) == 2:
            rows.append(dom_row)
            dom_row = []
    if dom_row:
        rows.append(dom_row)
    rows.append([b("🔄 Проверить сейчас", "netcheck_run")])
    rows.append([b("◀️ Назад", "netcheck_menu")])
    return "\n".join(lines), InlineKeyboardMarkup(rows)


async def handle_netcheck_menu(query, context: ContextTypes.DEFAULT_TYPE = None):
    """Экран «Проверка операторов»: что проверяется и кнопка запуска."""
    if context:
        context.user_data.pop("state", None)
    domains, _ = get_netcheck_selection()
    targets = ", ".join(d for _, d in domains)
    lines = [
        "🌐 <b>Проверка операторов</b>", "",
        "<i>Три слоя. q2ip: TCP-подключения на реальные порты "
        "прямых хостов с домашних сетей российских провайдеров — "
        "ловит блоки ТСПУ по IP и порту. Cheburcheck: те же цели "
        "по спискам блокировок РКН. Сканеры Cheburcheck: живые "
        "пробы доменов и IP хостов с вердиктами ТСПУ/SNI — "
        "работают при заданном API-токене.</i>",
        "",
        f"Домены: {targets}",
        "Плюс IP прямых хостов: Германия, Швеция, Латвия, Германия-2 "
        "(адреса определяются по именам хостов в момент проверки).", "",
        "<i>Проверка занимает от минуты до нескольких минут: "
        "сервисы реально гоняют пробы, а при лимитах бот ждёт и "
        "повторяет до окончательного ответа по каждой цели. "
        "«❔ нет данных» у Cheburcheck значит, что цели нет в его "
        "базе — это не блокировка.</i>",
    ]
    await query.edit_message_text(
        "\n".join(lines), parse_mode="HTML", disable_web_page_preview=True,
        reply_markup=InlineKeyboardMarkup([
            [InlineKeyboardButton("🔄 Проверить сейчас",
                                  callback_data="netcheck_run")],
            [InlineKeyboardButton("⚙️ Настройки",
                                  callback_data="netcheck_settings")],
            [InlineKeyboardButton("◀️ Назад в админку",
                                  callback_data="admin_panel")],
        ]),
    )


async def handle_netcheck_settings(query,
                                   context: ContextTypes.DEFAULT_TYPE):
    """Экран настроек: вкл/выкл домены проверки."""
    text, markup = _settings_keyboard()
    await query.edit_message_text(
        text, parse_mode="HTML", disable_web_page_preview=True,
        reply_markup=markup,
    )


async def handle_netcheck_toggle(query, context: ContextTypes.DEFAULT_TYPE,
                                 kind: str, idx: int):
    """Переключает домен в настройках и перерисовывает экран.

    kind="operator" — наследие Globalping-эпохи (кнопки на старых
    сообщениях): просто перерисовываем экран, операторы больше
    не настраиваются.
    """
    note = ""
    if kind == "domain":
        domains, operators = get_netcheck_selection()
        labels = [label for label, _ in domains]
        all_labels = [label for label, _ in cc.TARGETS]
        if 0 <= idx < len(all_labels):
            toggled = all_labels[idx]
            if toggled in labels and len(labels) <= 1:
                note = "Должен остаться хотя бы один домен."
            else:
                labels = ([l for l in labels if l != toggled]
                          if toggled in labels else labels + [toggled])
                _save_selection(labels,
                                [label for label, _ in operators])
    text, markup = _settings_keyboard(note)
    await query.edit_message_text(
        text, parse_mode="HTML", disable_web_page_preview=True,
        reply_markup=markup,
    )


async def handle_netcheck_run(query, context: ContextTypes.DEFAULT_TYPE):
    """Запускает проверку и показывает таблицу результатов."""
    await query.edit_message_text(
        "⏳ <b>Проверяю порты, списки и сканеры…</b>\n\n"
        "<i>q2ip подключается к портам хостов с домашних сетей, "
        "Cheburcheck смотрит списки РКН, а его сканеры гоняют "
        "живые пробы по доменам и IP хостов. От минуты до "
        "нескольких минут: при лимитах жду и повторяю до "
        "окончательного ответа. Повторный запуск в течение "
        "3 часов отвечает сканерами из кеша — быстрее.</i>",
        parse_mode="HTML",
    )
    domains, _ = get_netcheck_selection()
    q2res = chebur = probes = None
    token_set = bool(cc.api_token())
    try:
        q2res = await q2.check_all()
    except Exception:
        q2res = None
    try:
        chebur = await cc.check_all(domains)
    except Exception:
        chebur = None
    if token_set:
        try:
            probes = await cc.probe_all()
        except Exception:
            probes = None
    if q2res is None and chebur is None and probes is None:
        await query.edit_message_text(
            "❌ <b>Не удалось проверить</b>\n\n"
            "<i>Все сервисы недоступны. Попробуй ещё раз через минуту.</i>",
            parse_mode="HTML",
            reply_markup=InlineKeyboardMarkup([
                [InlineKeyboardButton("🔁 Ещё раз",
                                      callback_data="netcheck_run"),
                 InlineKeyboardButton("◀️ Назад",
                                      callback_data="netcheck_menu")],
            ]),
        )
        return
    await query.edit_message_text(
        _render(q2res, chebur, probes, token_set), parse_mode="HTML",
        disable_web_page_preview=True,
        reply_markup=InlineKeyboardMarkup([
            [InlineKeyboardButton("🔄 Проверить ещё раз",
                                  callback_data="netcheck_run"),
             InlineKeyboardButton("◀️ Назад",
                                  callback_data="netcheck_menu")],
        ]),
    )
