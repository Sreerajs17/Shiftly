"""Changes -> event stream -> live screens.

Two kinds of change are picked up:
  * domain events, written to the outbox in the same transaction as the change
  * row changes captured by database triggers (CDC), even edits made outside the app
With KAFKA_BOOTSTRAP set both travel through Kafka and a consumer delivers them.
Without it they are delivered directly inside the app."""
import itertools
import json
import logging
import os
import socket
import threading
import time
from collections import deque
from datetime import datetime

from .store import Change, Outbox, Session, cache, docs

EVENTS_TOPIC, CDC_TOPIC = "shiftly.events", "shiftly.cdc"

log = logging.getLogger("shiftly")
notifications: deque = deque(maxlen=50)  # manager's recent activity
stream: deque = deque(maxlen=200)  # (number, event) for open browsers
state = {"mode": "in-process", "problem": "", "published": 0, "delivered": 0, "captured": 0}

_numbers = itertools.count(1)
_stream_lock = threading.Lock()
_relay_lock = threading.Lock()
_stop = threading.Event()
_producer = _consumer = _thread = None


# ---------- delivery to people ----------
def deliver(event: dict):
    """The consumer side: hand an event to open screens and the activity list."""
    with _stream_lock:
        stream.append((next(_numbers), event))
    state["delivered"] += 1
    if not event["topic"].startswith(("cdc.", "health.")):
        notifications.appendleft(event)


def latest() -> int:
    with _stream_lock:
        return stream[-1][0] if stream else 0


def since(number: int) -> list:
    with _stream_lock:
        return [item for item in stream if item[0] > number]


# ---------- Kafka ----------
def start():
    """Connect to Kafka if it is configured. Falls back to in-process delivery."""
    global _producer, _consumer, _thread
    servers = os.getenv("KAFKA_BOOTSTRAP")
    state.update(mode="in-process", problem="")
    if not servers:
        return
    try:
        from kafka import KafkaConsumer, KafkaProducer, TopicPartition
        _producer = KafkaProducer(bootstrap_servers=servers, max_block_ms=8000)
        for topic in (EVENTS_TOPIC, CDC_TOPIC):  # makes sure both topics exist
            _producer.send(topic, json.dumps({"topic": "system.started"}).encode()).get(timeout=20)
        _consumer = KafkaConsumer(bootstrap_servers=servers, group_id=None, enable_auto_commit=False)
        parts = [TopicPartition(topic, n) for topic in (EVENTS_TOPIC, CDC_TOPIC)
                 for n in sorted(_consumer.partitions_for_topic(topic) or {0})]
        _consumer.assign(parts)
        _consumer.seek_to_end(*parts)
        for part in parts:
            _consumer.position(part)  # fix the starting point before anything new is sent
        _stop.clear()
        _thread = threading.Thread(target=_consume, name="shiftly-consumer", daemon=True)
        _thread.start()
        state["mode"] = "kafka"
        log.info("Kafka connected at %s", servers)
    except Exception as e:
        state["problem"] = f"not reachable ({type(e).__name__})"
        log.warning("Kafka %s, delivering events inside the app", state["problem"])
        stop()


def _consume():
    while not _stop.is_set():
        try:
            for records in _consumer.poll(timeout_ms=300).values():
                for record in records:
                    event = json.loads(record.value)
                    if event.get("topic") != "system.started":
                        deliver(event)
        except Exception:
            log.exception("Kafka consumer error")
            time.sleep(1)


def healthy() -> bool:
    if state["problem"]:
        return False
    if state["mode"] != "kafka":
        return True
    host, _, port = os.environ["KAFKA_BOOTSTRAP"].split(",")[0].rpartition(":")
    try:
        socket.create_connection((host, int(port)), timeout=1).close()
    except OSError:
        return False
    return bool(_thread and _thread.is_alive())


def stop():
    global _producer, _consumer, _thread
    _stop.set()
    if _thread:
        _thread.join(timeout=3)
    for client in (_consumer, _producer):
        if client:
            try:
                client.close(timeout_ms=2000) if client is _consumer else client.close(timeout=2)
            except Exception:
                log.warning("Kafka client did not close cleanly")
    _producer = _consumer = _thread = None
    state["mode"] = "in-process"


# ---------- outbox and CDC relay ----------
def emit(session, topic: str, **payload):
    """Call inside the transaction that makes the change."""
    session.add(Outbox(topic=topic, payload=payload))


def _publish(topic: str, event: dict):
    if _producer:
        try:
            _producer.send(topic, json.dumps(event).encode()).get(timeout=5)
        except Exception:
            state["problem"] = "send failed"
            raise
        state["problem"] = ""
    else:
        deliver(event)
    state["published"] += 1
    docs.audit(event)


def _drain(model, topic, to_event):
    """Publish unpublished rows. A row is only marked once it has been sent."""
    with Session() as s:
        rows = s.query(model).filter_by(published=False).order_by(model.id).limit(100).all()
    if not rows:
        return 0
    cache.clear()
    sent = []
    try:
        for row in rows:
            _publish(topic, {"at": datetime.now().isoformat(timespec="seconds"), **to_event(row)})
            sent.append(row.id)
    finally:
        with Session.begin() as s:
            s.query(model).filter(model.id.in_(sent)).update({"published": True})
    return len(sent)


def relay():
    """Publish anything not yet published. Safe to call repeatedly."""
    with _relay_lock:
        state["captured"] += _drain(Change, CDC_TOPIC, lambda c: {
            "topic": f"cdc.{c.table_name}", "op": c.op, "row": c.row_id,
            "before": c.status_before, "after": c.status_after})
        _drain(Outbox, EVENTS_TOPIC, lambda o: {"topic": o.topic, **o.payload})


def backlog() -> int:
    with Session() as s:
        return sum(s.query(m).filter_by(published=False).count() for m in (Change, Outbox))
