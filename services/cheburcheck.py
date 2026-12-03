"""Проверка наших доменов и IP по спискам блокировок — Cheburcheck.

Слои проверки операторов (handlers/netcheck.py):
1. Статус доменов и IP прямых хостов по спискам блокировок
   РКН/ТСПУ — цель в списках, заблокированные подсети, дневные
   счётчики жалоб (check_all).
2. Сетевые сканеры /probe (probe_all): живые пробы из сетей
   российских провайдеров с вердиктами tspu_block / sni_block /
   dns_spoofing / cdn_block. Требуют API-токен (config.json,
   ключ netcheck.cheburcheck_token; токен задал пользователь
   2026-11-30, в код и репозиторий он не попадает). Нет токена —
   слой молча выключен, списки работают как раньше.

API: GET https://cheburcheck.ru/api/v1/check?target=<домен|IPv4>.
Авторизация для /check НЕ требуется (публичный эндпоинт, см.
https://cheburcheck.ru/kb/api). Для /probe сначала берётся id из
ответа /check, затем GET /probe/<id> с заголовком
Authorization: Bearer <токен>, ответы — SSE-поток до события done.
Вердикты сканеров (методика — cheburcheck.ru/kb/probing): для
домена сканер подставляет имя в SNI на контрольных и CDN-хостах и
сверяет DNS; для IP — TCP-трассировка сразу за прыжком DPI
(tspu_block = ни одного ответа за DPI). cdn_block означает блок
на зарубежных CDN при доступности на контрольных хостах — это
сигнал про имя, а не про наш сервер. Результаты сканеров кешируются
сервисом на 3 часа.

ВАЖНО про лимиты: у /check жёсткий рейт-лимит — пачка параллельных
запросов ловит HTTP 429, и цель остаётся «не проверенной» (так
2026-11-28 Швеция с реальным блоком IP показала «не проверено»).
Поэтому запросы идут СТРОГО по одному, с паузой между целями, а на
429/5xx/сетевой сбой — повторы с растущей паузой (или Retry-After),
пока сервис не даст окончательный ответ (200 или 404). Проверка
7 целей занимает обычно ~30 секунд, при лимитах — до нескольких
минут, но результат всегда окончательный, а не «не проверено».

Цели: домены TARGETS (выбор — в настройках проверки, config.json
ключ "netcheck") плюс IP прямых хостов. Адреса хостов не
захардкожены, а получаются резолвом публичных имён в момент
проверки (de/se/lv/app.balticway.space), чтобы не протухали.

Исходы по цели:
- ok — не найдено в списках блокировок;
- blocked — домен/IP в списках или попадает в заблокированную подсеть;
- unknown — Cheburcheck вернул 404: цели нет в его базе (для доменов
  это обычное дело — базы списков ведутся по жалобам и выгрузкам);
- error — окончательный ответ не получен даже после всех повторов.
"""

from __future__ import annotations

import asyncio
import json
import socket
from urllib.parse import quote

import aiohttp

from config import load_config

API_BASE = "https://cheburcheck.ru/api/v1"

# (подпись, домен) — домены проверки; выбор хранится в config.json.
TARGETS: list[tuple[str, str]] = [
    ("Сайт", "vpn.drbl.tech"),
    ("Подписка", "key.drbl.tech"),
    ("Германия", "berlin.tembadr.tech"),
]

# Прямые хосты выдачи: (подпись, публичное имя). IP не храним —
# резолвим на каждой проверке.
DIRECT_HOSTS: list[tuple[str, str]] = [
    ("Германия — прямой", "de.balticway.space"),
    ("Швеция — прямой", "se.balticway.space"),
    ("Латвия — прямой", "lv.balticway.space"),
    ("Германия-2 — прямой", "app.balticway.space"),
    ("Финляндия — прямой", "fi.balticway.space"),
]

_TIMEOUT = aiohttp.ClientTimeout(total=30)
_PAUSE_BETWEEN = 2.5          # пауза между целями, секунды
_BACKOFF = [4, 8, 16, 32, 60]  # паузы между повторами одной цели
_MAX_ATTEMPTS = 1 + len(_BACKOFF)


async def _resolve_ipv4(host: str) -> str | None:
    """Первый IPv4-адрес публичного имени или None."""
    loop = asyncio.get_running_loop()
    try:
        infos = await loop.getaddrinfo(host, 443, family=socket.AF_INET,
                                       type=socket.SOCK_STREAM)
    except OSError:
        return None
    for info in infos or []:
        sockaddr = info[4]
        if sockaddr and ":" not in sockaddr[0]:
            return sockaddr[0]
    return None


def _retry_pause(resp: aiohttp.ClientResponse, attempt: int) -> float:
    """Пауза перед повтором: Retry-After сервиса, иначе наш бэкофф."""
    raw = (resp.headers.get("Retry-After") or "").strip()
    if raw.isdigit():
        return min(float(raw), 90.0)
    return _BACKOFF[min(attempt, len(_BACKOFF) - 1)]


async def _check_one(session: aiohttp.ClientSession,
                     label: str, target: str, shown: str) -> dict:
    """Одна цель: GET /check с повторами до окончательного ответа."""
    out = {"label": label, "target": target, "shown": shown}
    last_error = "нет ответа"
    for attempt in range(_MAX_ATTEMPTS):
        pause = None
        try:
            async with session.get(f"{API_BASE}/check",
                                   params={"target": target},
                                   timeout=_TIMEOUT) as resp:
                if resp.status == 200:
                    body = await resp.json(content_type=None)
                    if isinstance(body, dict):
                        return _parse(out, body)
                    last_error = "странный ответ"
                elif resp.status == 404:
                    return {**out, "state": "unknown"}
                elif resp.status == 429 or resp.status >= 500:
                    last_error = f"HTTP {resp.status}"
                    pause = _retry_pause(resp, attempt)
                else:
                    return {**out, "state": "error",
                            "error": f"HTTP {resp.status}"}
        except (aiohttp.ClientError, asyncio.TimeoutError, ValueError):
            last_error = "нет ответа"
            pause = _BACKOFF[min(attempt, len(_BACKOFF) - 1)]
        if attempt < _MAX_ATTEMPTS - 1:
            await asyncio.sleep(
                pause if pause is not None
                else _BACKOFF[min(attempt, len(_BACKOFF) - 1)])
    return {**out, "state": "error", "error": last_error}


def _parse(out: dict, body: dict) -> dict:
    blocked = bool(body.get("blocked"))
    subnets = body.get("blocked_subnets") or []
    complaints = body.get("complaints") or []
    complaints_total = sum(int(c.get("count") or 0) for c in complaints
                           if isinstance(c, dict))
    geo = body.get("geo") or {}
    return {
        **out,
        "state": "blocked" if (blocked or subnets) else "ok",
        "subnets": subnets,
        "complaints": complaints_total,
        "location": geo.get("location"),
        "asn": geo.get("asn"),
    }


async def check_all(domains: list[tuple[str, str]] | None = None) -> list[dict]:
    """Проверяет выбранные домены и IP прямых хостов.

    Запросы — строго последовательно, с паузами и повторами при
    лимитах (см. шапку модуля): каждая цель доводится до
    окончательного ответа. Возвращает список словарей из _check_one.
    """
    jobs: list[tuple[str, str, str]] = []  # (label, target, shown)
    for label, domain in (domains or TARGETS):
        jobs.append((label, domain, domain))
    async with aiohttp.ClientSession(trust_env=True) as session:
        for label, host in DIRECT_HOSTS:
            ip = await _resolve_ipv4(host)
            if ip:
                jobs.append((label, ip, f"{host} · {ip}"))
            else:
                jobs.append((label, host, f"{host} · IP не разрешился"))
        results = []
        for i, (label, target, shown) in enumerate(jobs):
            if i:
                await asyncio.sleep(_PAUSE_BETWEEN)
            results.append(await _check_one(session, label, target, shown))
        return results


def summarize(results: list[dict]) -> tuple[int, int, int, int]:
    """(ok, blocked, unknown, error) по всем целям."""
    ok = blocked = unknown = error = 0
    for r in results:
        state = r.get("state")
        if state == "ok":
            ok += 1
        elif state == "blocked":
            blocked += 1
        elif state == "unknown":
            unknown += 1
        else:
            error += 1
    return ok, blocked, unknown, error


# --- Сетевые сканеры (/probe) -------------------------------------------
# Лимиты у /probe заметно жёстче, чем у /check: два запуска подряд
# без паузы ловят 429 (проверено 2026-11-30). Поэтому цели идут по
# одной с большой паузой, а 429/5xx до открытия потока повторяются
# с длинным бэкоффом. Один полный проход — 8 целей (домен и IP
# каждого прямого хоста); повторный в течение 3 часов отвечает
# из кеша сервиса (cached=true) и проходит быстро.

_PROBE_PAUSE = 15.0             # пауза между целями сканеров, секунды
_PROBE_BACKOFF = [30, 60, 120]  # повторы при 429/5xx до открытия потока
_PROBE_SOCK_READ = 200          # потолок ожидания событий потока

_HARD_BLOCKS = ("tspu_block", "sni_block")


def api_token() -> str:
    """API-токен Cheburcheck из config.json (netcheck.cheburcheck_token).

    Токен живёт только в серверном config.json. Пустой — слой
    сканеров выключен.
    """
    try:
        cfg = load_config()
    except Exception:
        return ""
    net = cfg.get("netcheck") or {}
    return str(net.get("cheburcheck_token") or "").strip()


async def _get_check_id(session: aiohttp.ClientSession,
                        target: str) -> str | None:
    """id контекста проверки из /check (нужен для /probe) или None."""
    for attempt in range(_MAX_ATTEMPTS):
        pause = None
        try:
            async with session.get(f"{API_BASE}/check",
                                   params={"target": target},
                                   timeout=_TIMEOUT) as resp:
                if resp.status == 200:
                    body = await resp.json(content_type=None)
                    if isinstance(body, dict) and body.get("id"):
                        return str(body["id"])
                    return None
                if resp.status == 404:
                    return None
                if resp.status == 429 or resp.status >= 500:
                    pause = _retry_pause(resp, attempt)
                else:
                    return None
        except (aiohttp.ClientError, asyncio.TimeoutError, ValueError):
            pause = _BACKOFF[min(attempt, len(_BACKOFF) - 1)]
        if attempt < _MAX_ATTEMPTS - 1:
            await asyncio.sleep(
                pause if pause is not None
                else _BACKOFF[min(attempt, len(_BACKOFF) - 1)])
    return None


async def _probe_stream(session: aiohttp.ClientSession, token: str,
                        cid: str) -> tuple[int, list[dict]]:
    """Один заход SSE /probe: (HTTP-статус, список result-событий)."""
    url = f"{API_BASE}/probe/{quote(cid, safe='')}"
    headers = {"Authorization": f"Bearer {token}",
               "Accept": "text/event-stream"}
    timeout = aiohttp.ClientTimeout(total=None, sock_read=_PROBE_SOCK_READ)
    results: list[dict] = []
    async with session.get(url, headers=headers, timeout=timeout) as resp:
        if resp.status != 200:
            return resp.status, results
        event = ""
        async for raw in resp.content:
            line = raw.decode("utf-8", "replace").strip()
            if line.startswith("event:"):
                event = line[6:].strip()
            elif line.startswith("data:"):
                try:
                    obj = json.loads(line[5:].strip())
                except ValueError:
                    continue
                if event == "result" and isinstance(obj, dict):
                    results.append(obj)
                elif event == "done":
                    break
    return 200, results


def _probe_parse(out: dict, results: list[dict]) -> dict:
    """Агрегат вердиктов сканеров по одной цели.

    Состояния: blocked — блок ТСПУ/SNI у большинства сканеров;
    partial — признаки блока хотя бы у одного; dns — подмена DNS
    у большинства; cdn — блок на зарубежных CDN у большинства
    (на контрольных хостах цель доступна); ok — доступна у
    большинства; uncertain — ответы противоречивы.
    """
    counts: dict[str, int] = {}
    for r in results:
        for v in r.get("verdicts") or []:
            key = str(v)
            counts[key] = counts.get(key, 0) + 1
    total = len(results)
    if not total:
        return {**out, "state": "error", "error": "сканеры не ответили"}
    majority = total // 2 + 1
    hard = sum(counts.get(v, 0) for v in _HARD_BLOCKS)
    good = counts.get("ok", 0) + counts.get("whitelist", 0)
    if hard >= majority:
        state = "blocked"
    elif hard > 0:
        state = "partial"
    elif counts.get("dns_spoofing", 0) >= majority:
        state = "dns"
    elif counts.get("cdn_block", 0) >= majority:
        state = "cdn"
    elif good >= majority:
        state = "ok"
    else:
        state = "uncertain"
    return {**out, "state": state, "verdicts": counts, "probes": total,
            "cached": any(bool(r.get("cached")) for r in results)}


async def _probe_one(session: aiohttp.ClientSession, token: str,
                     label: str, target: str, shown: str) -> dict:
    """Одна цель сканеров: /check за id, затем SSE /probe."""
    out = {"label": label, "target": target, "shown": shown}
    cid = await _get_check_id(session, target)
    if not cid:
        return {**out, "state": "error",
                "error": "нет контекста проверки"}
    last = "нет ответа"
    for attempt in range(1 + len(_PROBE_BACKOFF)):
        try:
            status, results = await _probe_stream(session, token, cid)
        except (aiohttp.ClientError, asyncio.TimeoutError):
            status, results = 0, []
        if status == 200:
            return _probe_parse(out, results)
        if status:
            last = f"HTTP {status}"
        if status in (401, 403):
            return {**out, "state": "error",
                    "error": "токен сканеров отклонён"}
        if status and status != 429 and status < 500:
            return {**out, "state": "error", "error": last}
        if attempt < len(_PROBE_BACKOFF):
            await asyncio.sleep(_PROBE_BACKOFF[attempt])
    return {**out, "state": "error", "error": last}


async def probe_all() -> list[dict] | None:
    """Сканеры по доменам и IP прямых хостов.

    None — токен не задан, слой выключен. Цели — по одной, с
    паузами и повторами при лимитах, как и /check выше.
    """
    token = api_token()
    if not token:
        return None
    jobs: list[tuple[str, str, str]] = []  # (label, target, shown)
    for label, host in DIRECT_HOSTS:
        jobs.append((label, host, host))
        ip = await _resolve_ipv4(host)
        if ip:
            jobs.append((f"{label} · IP", ip, f"{host} · {ip}"))
    results = []
    async with aiohttp.ClientSession(trust_env=True) as session:
        for i, (label, target, shown) in enumerate(jobs):
            if i:
                await asyncio.sleep(_PROBE_PAUSE)
            results.append(await _probe_one(session, token,
                                            label, target, shown))
    return results


def probe_summarize(results: list[dict]) -> tuple[int, int, int, int]:
    """(blocked, partial, ok, прочее) по целям сканеров."""
    blocked = partial = ok = other = 0
    for r in results:
        state = r.get("state")
        if state == "blocked":
            blocked += 1
        elif state == "partial":
            partial += 1
        elif state == "ok":
            ok += 1
        else:
            other += 1
    return blocked, partial, ok, other
