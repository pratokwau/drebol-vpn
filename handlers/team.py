"""🤖 Команда агентов — экран в админке.

Командой управляет внешний директор (агенты, которые по расписанию
улучшают проект). Состояние он публикует в team/state.json в корне
чекаута: кто сейчас работает, последние запуски и бэклог. Бот этот
файл только читает — нет файла или он битый, экран честно говорит,
что состояние не опубликовано, и не падает.

Управление идёт в обратную сторону: кнопки «Пауза» и «Стоп всем»
пишут team_control.json в рабочую директорию бота, директор его
подхватывает при следующей сверке. «Стоп всем» — опасное действие,
поэтому проходит через общий confirm_gate (handlers/confirm.py).
"""

import json
import os
import tempfile
from datetime import datetime, timezone
from html import escape

from telegram import InlineKeyboardButton, InlineKeyboardMarkup

from config import INSTALL_DIR

STATE_PATH = os.path.join(INSTALL_DIR, "team", "state.json")
LIVE_STATE_PATH = os.path.join(INSTALL_DIR, "team", "state.live.json")
CONTROL_PATH = os.path.join(INSTALL_DIR, "team_control.json")


def _load_state_file(path: str) -> dict | None:
    """Один файл состояния или None — файла нет или он битый."""
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
    except Exception:
        return None
    return data if isinstance(data, dict) else None


def load_team_state(path: str | None = None) -> dict | None:
    """Состояние команды или None — файла нет или он битый.

    Без явного пути: сначала team/state.live.json (свежее состояние
    директор кладёт на сервер по SSH мимо git, чтобы не пачкать
    чекаут), при его отсутствии или битости — team/state.json.
    """
    if path is not None:
        return _load_state_file(path)
    state = _load_state_file(LIVE_STATE_PATH)
    if state is not None:
        return state
    return _load_state_file(STATE_PATH)


def load_team_control(path: str = CONTROL_PATH) -> dict:
    """Флаги управления от админа; нет файла — команда не управлялась."""
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
    except Exception:
        return {"paused": False, "stop_all": False}
    if not isinstance(data, dict):
        return {"paused": False, "stop_all": False}
    return {"paused": bool(data.get("paused")),
            "stop_all": bool(data.get("stop_all"))}


def save_team_control(paused: bool, stop_all: bool, by: int,
                      path: str = CONTROL_PATH) -> dict:
    """Атомарная запись, как save_config: временный файл + os.replace."""
    data = {
        "paused": bool(paused),
        "stop_all": bool(stop_all),
        "updated_at": datetime.now(timezone.utc).isoformat(),
        "by": int(by),
    }
    parent = os.path.dirname(os.path.abspath(path)) or "."
    os.makedirs(parent, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=".team-control-", dir=parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise
    return data


def _status_line(state: dict | None, control: dict) -> str:
    if control.get("stop_all"):
        return "🛑 <b>Остановлена</b>"
    if control.get("paused") or (state and state.get("paused")):
        return "⏸ <b>На паузе</b>"
    return "🟢 <b>Работает</b>"


def _as_list(value) -> list:
    """Поле состояния списком: не-список (битый state.json) — пустой список."""
    return value if isinstance(value, list) else []


def _item_text(item) -> str:
    """Элемент бэклога: строка или словарь с полем task/title."""
    if isinstance(item, dict):
        return str(item.get("task") or item.get("title") or "?")
    return str(item)


def render_team_text(state: dict | None, control: dict) -> str:
    """Текст экрана. Чистая функция — экран можно проверять без Telegram."""
    lines = ["🤖 <b>Команда агентов</b>", ""]
    lines.append(f"Статус: {_status_line(state, control)}")
    if state is None:
        lines.append("")
        lines.append("<i>Состояние команды пока не опубликовано.</i>")
        return "\n".join(lines)

    upd = state.get("updated_at")
    if upd:
        lines[1] += f" · <i>обновлено: {escape(str(upd))}</i>"

    lines.append("")
    lines.append("⚙️ <b>Сейчас работают</b>")
    current = _as_list(state.get("current"))
    if current:
        rows = []
        for c in current:
            if isinstance(c, dict):
                row = f"• <b>{escape(str(c.get('role', '?')))}</b>"
                if c.get("task"):
                    row += f" — {escape(str(c['task']))}"
                if c.get("since"):
                    row += f" · <i>с {escape(str(c['since']))}</i>"
                rows.append(row)
            else:
                rows.append(f"• {escape(str(c))}")
        lines.append("<blockquote>" + "\n".join(rows) + "</blockquote>")
    else:
        lines.append("<i>Сейчас никто не работает.</i>")

    runs = _as_list(state.get("last_runs"))
    if runs:
        lines.append("")
        lines.append("🕐 <b>Последние запуски</b>")
        rows = []
        for r in runs[:5]:
            if isinstance(r, dict):
                row = f"<b>{escape(str(r.get('role', '?')))}</b>"
                if r.get("task"):
                    row += f" — {escape(str(r['task']))}"
                if r.get("result"):
                    row += f" · {escape(str(r['result']))}"
                if r.get("when"):
                    row = f"{escape(str(r['when']))} · {row}"
                rows.append(f"• {row}")
            else:
                rows.append(f"• {escape(str(r))}")
        lines.append("<blockquote>" + "\n".join(rows) + "</blockquote>")

    backlog = _as_list(state.get("backlog"))
    if backlog:
        lines.append("")
        lines.append("📋 <b>Бэклог</b>")
        rows = [f"• {escape(_item_text(x))}" for x in backlog[:10]]
        lines.append("<blockquote>" + "\n".join(rows) + "</blockquote>")

    return "\n".join(lines)


def team_keyboard(control: dict) -> InlineKeyboardMarkup:
    rows = []
    if control.get("stop_all") or control.get("paused"):
        rows.append([InlineKeyboardButton("▶️ Возобновить", callback_data="team_resume"),
                     InlineKeyboardButton("🔄 Обновить", callback_data="team_menu")])
    else:
        rows.append([InlineKeyboardButton("⏸ Пауза", callback_data="team_pause"),
                     InlineKeyboardButton("🔄 Обновить", callback_data="team_menu")])
    if not control.get("stop_all"):
        rows.append([InlineKeyboardButton("🛑 Стоп всем", callback_data="team_stop")])
    rows.append([InlineKeyboardButton("◀️ Назад в админку", callback_data="admin_panel")])
    return InlineKeyboardMarkup(rows)


async def handle_team_menu(query):
    from handlers.admin import _redraw
    state = load_team_state()
    control = load_team_control()
    await _redraw(query, render_team_text(state, control), team_keyboard(control))


async def handle_team_pause(query):
    control = load_team_control()
    save_team_control(True, control["stop_all"], query.from_user.id)
    await query.answer("⏸ Команда на паузе", show_alert=True)
    await handle_team_menu(query)


async def handle_team_resume(query):
    save_team_control(False, False, query.from_user.id)
    await query.answer("▶️ Команда снова работает", show_alert=True)
    await handle_team_menu(query)


async def handle_team_stop(query):
    # сюда попадаем только после «Да» в confirm_gate (callback team_stop)
    control = load_team_control()
    save_team_control(control["paused"], True, query.from_user.id)
    await query.answer("🛑 Команда остановлена", show_alert=True)
    await handle_team_menu(query)
