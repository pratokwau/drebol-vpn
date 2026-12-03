"""Проверка портов прямых хостов с резидентных сетей РФ — q2ip.

Слой проверки операторов (handlers/netcheck.py): сервис
tools.q2ip.com («Проверка блокировки в России») гоняет запросы
через домашние подключения российских провайдеров в 6 регионах
(Москва, СПб, Новосибирск, Красноярск, Екатеринбург, Приморье) —
не дата-центры, а такие же линии, как у клиентов.

Режим tcp: обычное TCP-подключение на IP:порт цели. Это
единственный из наших слоёв, который проверяет именно порты
прямых хостов (34568/23522/44568/34569), а не 443. В ответе также
есть контрольная проба из-за рубежа (Нидерланды): если цель не
отвечает и снаружи — это даун сервера, а не блок; и сверка с
реестром blockedin.org.

API: POST https://tools.q2ip.com/api/v1/jobs, тело
{"kind": "rublock", "input": {"target": <IP>},
 "options": {"mode": "tcp", "port": <порт>, "ua": "chrome"}}.
Ответа — SSE-поток событий (шаги resolve/registry/control/
region:<id>, прогресс и финал), читаем до конца. Ключ и капча не
нужны (так же работает сам сайт). Лимиты мягкие (429 RATE_LIMITED
возможен, но пачки наших 4 заданий подряд его не ловили) —
задания идут по одному с паузой, на 429/503 один повтор после
паузы.

Состояния регионов: ok — подключился; refused — сброс соединения;
blocked — недостижим (unreachable); stub — заглушка провайдера.
Итог по хосту (контроль = проба из-за рубежа):
- down — не отвечает даже снаружи: проблема сервера, не блок;
- ok — все регионы подключились;
- blocked — не подключился почти никто (доступен максимум
  1 регион из 6);
- partial — недоступен из части регионов;
- error — проверка не удалась.

Шум: отдельные резидентные выходы бывают мертвы сами по себе
(2026-11-28 Красноярск и Приморье отваливались и на здоровой
Германии) — поэтому вердикт строится на большинстве регионов,
а не на одном.
"""

from __future__ import annotations

import asyncio
import json

import aiohttp

from services.cheburcheck import _resolve_ipv4

API_JOBS = "https://tools.q2ip.com/api/v1/jobs"

# Прямые хосты и их Reality-порты: (подпись, публичное имя, порт).
HOST_PORTS: list[tuple[str, str, int]] = [
    ("Германия — прямой", "de.balticway.space", 34568),
    ("Швеция — прямой", "se.balticway.space", 23522),
    ("Латвия — прямой", "lv.balticway.space", 44568),
    ("Германия-2 — прямой", "app.balticway.space", 34569),
    ("Финляндия — прямой", "fi.balticway.space", 54568),
]

_TIMEOUT = aiohttp.ClientTimeout(total=120)
_PAUSE_BETWEEN = 3.0

_REGION_NAMES = {
    "moscow": "Москва",
    "saint-petersburg": "СПб",
    "novosibirsk": "Новосибирск",
    "krasnoyarsk": "Красноярск",
    "sverdlovsk": "Екатеринбург",
    "primorsky": "Приморье",
}


async def _run_job(session: aiohttp.ClientSession,
                   ip: str, port: int) -> dict | None:
    """Одно задание rublock/tcp; возвращает собранные события или None."""
    payload = {"kind": "rublock", "input": {"target": ip},
               "options": {"mode": "tcp", "port": port, "ua": "chrome"}}
    for attempt in range(2):
        try:
            async with session.post(
                    API_JOBS, json=payload,
                    headers={"Accept": "text/event-stream"},
                    timeout=_TIMEOUT) as resp:
                if resp.status == 429 or resp.status == 503:
                    if attempt == 0:
                        raw = (resp.headers.get("Retry-After") or "").strip()
                        await asyncio.sleep(
                            min(float(raw), 60.0) if raw.isdigit() else 30.0)
                        continue
                    return None
                if resp.status != 200:
                    return None
                collected: dict = {"regions": []}
                async for raw in resp.content:
                    line = raw.decode("utf-8", "replace").strip()
                    if not line.startswith("data:"):
                        continue
                    try:
                        event = json.loads(line[5:].strip())
                    except ValueError:
                        continue
                    _collect(collected, event)
                return collected
        except (aiohttp.ClientError, asyncio.TimeoutError):
            if attempt == 0:
                await asyncio.sleep(5)
                continue
            return None
    return None


def _collect(collected: dict, event: dict) -> None:
    """Раскладывает SSE-события задания по полочкам."""
    if not isinstance(event, dict):
        return
    key = event.get("key") or ""
    if key == "control":
        collected["control"] = event.get("state")
    elif key.startswith("region:"):
        collected["regions"].append({
            "region": event.get("region") or key.split(":", 1)[1],
            "state": event.get("state"),
            "org": ((event.get("exit") or {}).get("asOrg") or ""),
            "ms": event.get("ms"),
        })
    elif key == "registry":
        data = (event.get("result") or {}).get("data") or {}
        collected["listed"] = bool(data.get("listed"))


def _verdict(out: dict, collected: dict) -> dict:
    regions = [r for r in collected.get("regions", [])
               if r.get("state") != "proxy"]
    total = len(regions)
    control_ok = collected.get("control") == "ok"
    bad_states = {"blocked", "stub"}
    bad = [r for r in regions
           if r.get("state") in bad_states
           or (r.get("state") == "refused" and control_ok)]
    ok_regions = [r for r in regions if r.get("state") == "ok"]
    if not total:
        state = "error"
    elif not control_ok:
        state = "down"
    elif not bad:
        state = "ok"
    elif len(bad) >= total - 1:
        state = "blocked"
    else:
        state = "partial"
    return {
        **out,
        "state": state,
        "regions_total": total,
        "regions_ok": len(ok_regions),
        "bad_regions": [_REGION_NAMES.get(r["region"], r["region"])
                        for r in bad],
        "control": collected.get("control"),
        "listed": collected.get("listed"),
    }


async def _check_host(session: aiohttp.ClientSession,
                      label: str, host: str, port: int) -> dict:
    ip = await _resolve_ipv4(host)
    shown = f"{host} · {ip}:{port}" if ip else f"{host}:{port} · IP не разрешился"
    out = {"label": label, "target": ip or host, "shown": shown}
    if not ip:
        return {**out, "state": "error", "error": "IP не разрешился"}
    collected = await _run_job(session, ip, port)
    if collected is None:
        return {**out, "state": "error", "error": "q2ip не ответил"}
    return _verdict(out, collected)


async def check_all() -> list[dict]:
    """Проверяет порты всех прямых хостов, задания — по одному."""
    async with aiohttp.ClientSession(trust_env=True) as session:
        results = []
        for i, (label, host, port) in enumerate(HOST_PORTS):
            if i:
                await asyncio.sleep(_PAUSE_BETWEEN)
            results.append(await _check_host(session, label, host, port))
        return results


def summarize(results: list[dict]) -> tuple[int, int, int, int, int]:
    """(ok, partial, blocked, down, error) по всем хостам."""
    ok = partial = blocked = down = error = 0
    for r in results:
        state = r.get("state")
        if state == "ok":
            ok += 1
        elif state == "partial":
            partial += 1
        elif state == "blocked":
            blocked += 1
        elif state == "down":
            down += 1
        else:
            error += 1
    return ok, partial, blocked, down, error
