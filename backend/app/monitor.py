"""Observability: request log, live numbers, service checks and automatic alerts."""
import logging
import re
import threading
import time
from collections import deque
from datetime import datetime
from logging.handlers import RotatingFileHandler

from sqlalchemy import text

from . import events
from .store import DATA, cache, docs, engine

WINDOW = 5 * 60  # seconds the live numbers cover
SLOW_MS = 800

log = logging.getLogger("shiftly")
recent: deque = deque(maxlen=200)  # newest log lines, shown on the health page
requests: deque = deque(maxlen=5000)  # (time, method path, status, ms)
failed_logins: deque = deque(maxlen=200)
active: dict = {}  # alert key -> alert
history: deque = deque(maxlen=20)
_lock = threading.Lock()


class _Recent(logging.Handler):
    def emit(self, record):
        recent.appendleft({"at": datetime.fromtimestamp(record.created).strftime("%H:%M:%S"),
                           "level": record.levelname, "text": record.getMessage()})


def setup():
    if log.handlers:
        return
    log.setLevel(logging.INFO)
    to_file = RotatingFileHandler(DATA / "app.log", maxBytes=1_000_000, backupCount=2, encoding="utf-8")
    to_file.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
    log.addHandler(to_file)
    log.addHandler(_Recent())


def reset():
    """Forget the live numbers (used by tests)."""
    for store in (recent, requests, failed_logins, active, history):
        store.clear()


def record(method: str, path: str, status: int, ms: float):
    name = f"{method} {re.sub(r'/[0-9]+', '/{id}', path)}"
    with _lock:
        requests.append((time.time(), name, status, ms))
        if path == "/api/login" and status in (401, 429):
            failed_logins.append(time.time())
    # no query strings, bodies or names in the log
    log.log(logging.ERROR if status >= 500 else logging.INFO, "%s %s %.0fms", name, status, ms)


class Middleware:
    """Times every API call. The live stream and the health page itself are left out."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        path = scope.get("path", "")
        if scope["type"] != "http" or not path.startswith("/api/") or path in ("/api/stream", "/api/system"):
            return await self.app(scope, receive, send)
        started, seen = time.perf_counter(), []

        async def watch(message):
            if message["type"] == "http.response.start":
                seen.append(message["status"])
                record(scope["method"], path, message["status"], (time.perf_counter() - started) * 1000)
            await send(message)

        try:
            await self.app(scope, receive, watch)
        except Exception:
            if not seen:
                record(scope["method"], path, 500, (time.perf_counter() - started) * 1000)
            log.exception("Unhandled error on %s", path)
            raise


def numbers() -> dict:
    now = time.time()
    with _lock:
        rows = [r for r in requests if now - r[0] <= WINDOW]
        fails = sum(1 for t in failed_logins if now - t <= WINDOW)
    times = sorted(r[3] for r in rows)

    def at(share):
        return round(times[min(len(times) - 1, int(len(times) * share))]) if times else 0

    paths: dict = {}
    for _, name, _, ms in rows:
        paths.setdefault(name, []).append(ms)
    per_minute = [0] * 5
    for when, *_ in rows:
        per_minute[4 - min(4, int((now - when) // 60))] += 1
    total = cache.hits + cache.misses
    return {"requests": len(rows), "errors": sum(r[2] >= 500 for r in rows),
            "rejected": sum(400 <= r[2] < 500 for r in rows), "p50": at(0.5), "p95": at(0.95),
            "failed_logins": fails, "per_minute": per_minute,
            "cache_hit_rate": round(100 * cache.hits / total) if total else 0,
            "events_published": events.state["published"], "events_delivered": events.state["delivered"],
            "changes_captured": events.state["captured"], "backlog": events.backlog(),
            "slowest": sorted(([name, round(sum(v) / len(v)), len(v)] for name, v in paths.items()),
                              key=lambda r: -r[1])[:6]}


def _ping(check) -> bool:
    try:
        check()
        return True
    except Exception:
        return False


def _select_one():
    with engine.connect() as c:
        c.execute(text("select 1"))


def services() -> list:
    """Each entry: name, what it is used for, what is running, and whether it is up."""
    sql = "SQLite" if engine.dialect.name == "sqlite" else engine.dialect.name.title()
    mongo_up = docs.db is not None and _ping(lambda: docs.client.admin.command("ping"))
    mongo_bad = docs.problem or (docs.db is not None and not mongo_up)
    redis_up = cache.redis is None or _ping(cache.redis.ping)
    kafka_on = events.state["mode"] == "kafka"
    return [
        {"name": "SQL database", "use": "staff, shifts, leave, claims", "running": sql, "up": _ping(_select_one)},
        {"name": "Document store", "use": "receipt photos, audit trail",
         "running": "MongoDB" if docs.db is not None else "local files", "up": not mongo_bad},
        {"name": "Event stream", "use": "live updates and triggers",
         "running": "Kafka" if kafka_on else "inside the app", "up": events.healthy()},
        {"name": "Change capture", "use": "database triggers (CDC)",
         "running": "on" if engine.dialect.name == "sqlite" else "off", "up": True},
        {"name": "Cache", "use": "weekly roster", "running": "Redis" if cache.redis else "in memory", "up": redis_up},
    ]


def check_alerts():
    """Raise and clear alerts by rule. Each new one is logged and pushed to managers."""
    now = numbers()
    found = {}
    for s in services():
        if not s["up"]:
            found[s["name"]] = ("critical", f"{s['name']} is unreachable")
    if now["errors"]:
        found["errors"] = ("critical", f"{now['errors']} server error(s) in the last 5 minutes")
    if now["failed_logins"] >= 5:
        found["logins"] = ("warning", f"{now['failed_logins']} failed sign-ins in the last 5 minutes")
    if now["p95"] > SLOW_MS and now["requests"] >= 20:
        found["slow"] = ("warning", f"Slow responses: 95% finish within {now['p95']} ms")
    if now["backlog"] > 20:
        found["backlog"] = ("warning", f"{now['backlog']} events are waiting to be sent")
    at = datetime.now().isoformat(timespec="seconds")
    for key, (level, message) in found.items():
        if key not in active:
            active[key] = {"level": level, "text": message, "since": at}
            history.appendleft(active[key])
            log.warning("ALERT %s: %s", level, message)
            events.deliver({"topic": "health.alert", "text": message, "at": at})
        else:
            active[key]["text"] = message
    for key in [k for k in active if k not in found]:
        log.info("Alert cleared: %s", active.pop(key)["text"])
    return list(active.values())
