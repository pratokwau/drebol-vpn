"""Честные данные при недоступной панели Remnawave, без живой панели.

all_users() глотает отказ панели и возвращает [], поэтому функции
services/panel.py обязаны отличать «панель недоступна» от «панель
пустая» пробой panel_users_alive() и отдавать ok/success False,
а не нули с успехом. Панель здесь — мок services.remnawave.

Запуск: venv/bin/python tests/test_panel_honest.py
"""

import asyncio
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import types  # noqa: E402

import services.panel as panel  # noqa: E402

# services.remnawave тянет aiohttp и config — тесту нужен только мок
# с all_users/users_page, живой модуль не импортируем.
rw = types.ModuleType("services.remnawave")
sys.modules["services.remnawave"] = rw

FAILURES = []


def check(name, cond):
    print(("OK  " if cond else "FAIL"), name)
    if not cond:
        FAILURES.append(name)


def mock_panel(users, alive):
    async def fake_all_users():
        return users

    async def fake_users_page(start, size):
        if alive:
            return {"ok": True, "data": {"users": users[:size]}}
        return {"ok": False, "error": "connect timeout"}

    rw.all_users = fake_all_users
    rw.users_page = fake_users_page


async def main():
    # Панель мертва: all_users пуст, проба падает — везде честный отказ.
    mock_panel([], alive=False)
    r = await panel.get_last_online()
    check("get_last_online: мёртвая панель -> ok False", r.get("ok") is False)
    check("get_last_online: ошибка есть", bool(r.get("error")))
    r = await panel.get_online_emails()
    check("get_online_emails: мёртвая панель -> ok False",
          r.get("ok") is False)
    r = await panel.count_panel_clients()
    check("count_panel_clients: мёртвая панель -> success False",
          r.get("success") is False)
    r = await panel.get_traffic_snapshot()
    check("get_traffic_snapshot: мёртвая панель -> ok False",
          r.get("ok") is False)
    r = await panel.get_client_states()
    check("get_client_states: мёртвая панель -> ok False",
          r.get("ok") is False)

    # Панель жива, но пустая: ноль — правда, успех остаётся.
    mock_panel([], alive=True)
    r = await panel.get_last_online()
    check("get_last_online: пустая живая -> ok True, last {}",
          r.get("ok") is True and r.get("last") == {})
    r = await panel.get_online_emails()
    check("get_online_emails: пустая живая -> ok True, emails []",
          r.get("ok") is True and r.get("emails") == [])
    r = await panel.count_panel_clients()
    check("count_panel_clients: пустая живая -> success True, total 0",
          r.get("success") is True and r.get("total") == 0)
    r = await panel.get_traffic_snapshot()
    check("get_traffic_snapshot: пустая живая -> ok True, clients {}",
          r.get("ok") is True and r.get("clients") == {})

    # Панель жива с клиентами: данные как раньше, проба не нужна.
    users = [
        {"username": "paid_111", "status": "ACTIVE",
         "userTraffic": {"usedTrafficBytes": 100}},
        {"username": "bridge-de", "status": "ACTIVE",
         "userTraffic": {"usedTrafficBytes": 50}},
    ]
    mock_panel(users, alive=False)  # проба упала бы, но её не зовут
    r = await panel.get_last_online()
    check("get_last_online: клиенты есть -> ok True, оба в last",
          r.get("ok") is True and set(r.get("last") or {}) ==
          {"paid_111", "bridge-de"})
    r = await panel.count_panel_clients()
    check("count_panel_clients: total 2, paid 1, service 1",
          r.get("success") is True and r.get("total") == 2
          and r.get("paid") == 1 and r.get("service") == 1)
    r = await panel.get_traffic_snapshot()
    check("get_traffic_snapshot: клиенты есть -> ok True",
          r.get("ok") is True and len(r.get("clients") or {}) == 2)

    print("ALL_OK" if not FAILURES else f"FAILURES: {FAILURES}")
    return 1 if FAILURES else 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
