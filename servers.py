"""Загрузка и разбор списка серверов (VPN Gate + свои .ovpn)."""
import base64
import csv
import json
import os
import re
import socket
import sys
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, asdict
from pathlib import Path

# Источники списка. Если один заблокирован — пробуется следующий.
# Сюда можно добавить свои зеркала.
API_URLS = [
    "https://www.vpngate.net/api/iphone/",
    "http://www.vpngate.net/api/iphone/",
]

APP_DIR = Path(os.environ.get("APPDATA", str(Path.home()))) / "ShowVPN"
CACHE_FILE = APP_DIR / "servers.json"


def base_dir() -> Path:
    """Папка, где лежит exe (или исходники)."""
    if getattr(sys, "frozen", False):
        return Path(sys.executable).parent
    return Path(__file__).parent


@dataclass
class Server:
    host: str
    ip: str
    country: str
    country_code: str
    ping: int
    speed_mbps: float
    sessions: int
    operator: str
    score: int
    config: str          # текст .ovpn
    own: bool = False    # свой сервер из папки my_servers


def _int(v, default=0) -> int:
    try:
        return int(str(v).strip())
    except (ValueError, TypeError):
        return default


def parse_csv(text: str) -> list:
    lines = [l for l in text.splitlines() if l.strip() and not l.startswith("*")]
    if not lines:
        return []
    lines[0] = lines[0].lstrip("#")
    result = []
    for row in csv.DictReader(lines):
        b64 = row.get("OpenVPN_ConfigData_Base64") or ""
        if not b64:
            continue
        try:
            cfg = base64.b64decode(b64).decode("utf-8", "replace")
        except Exception:
            continue
        result.append(Server(
            host=row.get("HostName", ""),
            ip=row.get("IP", ""),
            country=row.get("CountryLong", "?"),
            country_code=row.get("CountryShort", "?"),
            ping=_int(row.get("Ping")),
            speed_mbps=round(_int(row.get("Speed")) / 1_000_000, 1),
            sessions=_int(row.get("NumVpnSessions")),
            operator=row.get("Operator", ""),
            score=_int(row.get("Score")),
            config=cfg,
        ))
    return result


def fetch_servers() -> list:
    last = None
    for url in API_URLS:
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "ShowVPN/1.0"})
            with urllib.request.urlopen(req, timeout=25) as r:
                text = r.read().decode("utf-8", "replace")
            servers = parse_csv(text)
            if servers:
                save_cache(servers)
                return servers
            last = RuntimeError("пустой список")
        except Exception as e:  # сеть, блокировка, таймаут
            last = e
    raise RuntimeError(f"не удалось загрузить список: {last}")


def save_cache(servers: list) -> None:
    try:
        APP_DIR.mkdir(parents=True, exist_ok=True)
        CACHE_FILE.write_text(json.dumps([asdict(s) for s in servers]), encoding="utf-8")
    except OSError:
        pass


def load_cache() -> list:
    try:
        return [Server(**d) for d in json.loads(CACHE_FILE.read_text(encoding="utf-8"))]
    except Exception:
        return []


def load_own() -> list:
    """Свои серверы: любые .ovpn в папке my_servers рядом с программой."""
    folder = base_dir() / "my_servers"
    out = []
    if not folder.is_dir():
        return out
    for f in sorted(folder.glob("*.ovpn")):
        try:
            cfg = f.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        m = re.search(r"^\s*remote\s+(\S+)", cfg, re.M)
        ip = m.group(1) if m else ""
        out.append(Server(host=f.stem, ip=ip, country="Свой сервер", country_code="--",
                          ping=0, speed_mbps=0.0, sessions=0, operator="Ваш",
                          score=10**9, config=cfg, own=True))
    return out


# ---- проверка «живости» ----
KEEP = 100          # сколько серверов оставить в списке
POOL = 500          # сколько лучших по рейтингу проверять
TCP_TIMEOUT = 3.0


def remote_of(cfg: str):
    """(host, port, proto) из .ovpn."""
    proto = "udp"
    m = re.search(r"^\s*proto\s+(\w+)", cfg, re.M)
    if m:
        proto = m.group(1).lower()
    m = re.search(r"^\s*remote\s+(\S+)\s+(\d+)(?:\s+(\w+))?", cfg, re.M)
    if not m:
        return None
    if m.group(3):
        proto = m.group(3).lower()
    return m.group(1), int(m.group(2)), proto


def tcp_ping(server: Server):
    """Задержка TCP-подключения в мс; -1 — не отвечает; None — UDP, проверить нельзя."""
    r = remote_of(server.config)
    if not r or not r[2].startswith("tcp"):
        return None
    t0 = time.perf_counter()
    try:
        socket.create_connection((r[0], r[1]), timeout=TCP_TIMEOUT).close()
    except OSError:
        return -1
    return max(1, round((time.perf_counter() - t0) * 1000))


def pick_alive(servers: list, limit: int = KEEP):
    """Оставляет до `limit` серверов, которые реально отвечают (проверка с вашего ПК).
    Сначала TCP-серверы с ответом (по скорости), остаток добирается UDP-серверами по рейтингу."""
    pool = sorted(servers, key=lambda s: s.score, reverse=True)[:POOL]
    with ThreadPoolExecutor(max_workers=64) as ex:
        pings = list(ex.map(tcp_ping, pool))
    alive, udp = [], []
    for s, ms in zip(pool, pings):
        if ms is None:
            udp.append(s)
        elif ms >= 0:
            s.ping = ms            # теперь это пинг с вашего компьютера
            alive.append(s)
    alive.sort(key=lambda s: s.speed_mbps, reverse=True)
    picked = (alive + udp)[:limit]
    return picked, len(servers), len(alive)


def fetch_alive():
    """Загрузить список, проверить доступность, сохранить лучшие в кэш."""
    all_servers = fetch_servers()
    picked, total, tcp_ok = pick_alive(all_servers)
    save_cache(picked)
    return picked, total, tcp_ok
