"""Storage adapters. Each one has a zero-install default and a real backend
that is switched on by an environment variable."""
import json
import logging
import os
import threading
import time
from pathlib import Path

from sqlalchemy import JSON, Boolean, DateTime, ForeignKey, Integer, String, create_engine, text
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, sessionmaker

DATA = Path(os.getenv("DATA_DIR", Path(__file__).resolve().parent.parent / "data"))
DATA.mkdir(parents=True, exist_ok=True)


# ---------- Relational: SQLite, or Postgres via DATABASE_URL ----------
class Base(DeclarativeBase):
    pass


class Employee(Base):
    __tablename__ = "employees"
    id: Mapped[int] = mapped_column(primary_key=True)
    username: Mapped[str] = mapped_column(String(40), unique=True)
    name: Mapped[str] = mapped_column(String(80))
    code: Mapped[str] = mapped_column(String(12), unique=True)  # employee ID
    title: Mapped[str] = mapped_column(String(60))
    password_hash: Mapped[str] = mapped_column(String(200))
    role: Mapped[str] = mapped_column(String(20))  # employee | manager | payroll
    certs: Mapped[list] = mapped_column(JSON, default=list)
    leave_balance: Mapped[int] = mapped_column(Integer, default=12)


class Profile(Base):
    """Details for the profile page. A separate table, so older databases upgrade by themselves."""
    __tablename__ = "profiles"
    employee_id: Mapped[int] = mapped_column(ForeignKey("employees.id"), primary_key=True)
    joined: Mapped[str] = mapped_column(String(10))  # YYYY-MM-DD
    email: Mapped[str] = mapped_column(String(80))
    location: Mapped[str] = mapped_column(String(60))
    manager_id: Mapped[int | None] = mapped_column(ForeignKey("employees.id"), nullable=True)


class Shift(Base):
    __tablename__ = "shifts"
    id: Mapped[int] = mapped_column(primary_key=True)
    employee_id: Mapped[int | None] = mapped_column(ForeignKey("employees.id"))
    start: Mapped[object] = mapped_column(DateTime)
    end: Mapped[object] = mapped_column(DateTime)
    cert: Mapped[str] = mapped_column(String(30))
    status: Mapped[str] = mapped_column(String(20), default="scheduled")  # scheduled|offered|open|pending
    claimed_by: Mapped[int | None] = mapped_column(ForeignKey("employees.id"))


class Leave(Base):
    __tablename__ = "leave_requests"
    id: Mapped[int] = mapped_column(primary_key=True)
    employee_id: Mapped[int] = mapped_column(ForeignKey("employees.id"))
    start: Mapped[str] = mapped_column(String(10))  # YYYY-MM-DD
    end: Mapped[str] = mapped_column(String(10))
    days: Mapped[int] = mapped_column(Integer)
    status: Mapped[str] = mapped_column(String(20), default="pending")


class Expense(Base):
    __tablename__ = "expenses"
    id: Mapped[int] = mapped_column(primary_key=True)
    employee_id: Mapped[int] = mapped_column(ForeignKey("employees.id"))
    amount_paise: Mapped[int] = mapped_column(Integer)
    category: Mapped[str] = mapped_column(String(20))
    receipt_id: Mapped[str] = mapped_column(String(40))
    status: Mapped[str] = mapped_column(String(20), default="submitted")


class Outbox(Base):
    """Written in the same transaction as the change it describes."""
    __tablename__ = "outbox"
    id: Mapped[int] = mapped_column(primary_key=True)
    topic: Mapped[str] = mapped_column(String(40))
    payload: Mapped[dict] = mapped_column(JSON)
    published: Mapped[bool] = mapped_column(Boolean, default=False)


class Change(Base):
    """Change data capture: database triggers write one row here for every change,
    including edits made straight in the database, outside the app."""
    __tablename__ = "cdc_log"
    id: Mapped[int] = mapped_column(primary_key=True)
    table_name: Mapped[str] = mapped_column(String(30))
    op: Mapped[str] = mapped_column(String(10))
    row_id: Mapped[int] = mapped_column(Integer)
    status_before: Mapped[str | None] = mapped_column(String(20))
    status_after: Mapped[str | None] = mapped_column(String(20))
    published: Mapped[bool] = mapped_column(Boolean, default=False, server_default="0")


log = logging.getLogger("shiftly")
CAPTURED = ("shifts", "leave_requests", "expenses")


DB_URL = os.getenv("DATABASE_URL", f"sqlite:///{DATA / 'shiftly.db'}")
engine = create_engine(DB_URL, connect_args={"check_same_thread": False} if DB_URL.startswith("sqlite") else {})
Session = sessionmaker(engine, expire_on_commit=False)


def install_triggers() -> bool:
    """Turn on change capture (SQLite). Returns False for other databases."""
    if engine.dialect.name != "sqlite":
        return False
    with engine.begin() as c:
        for table in CAPTURED:
            for op in ("insert", "update", "delete"):
                row = "OLD" if op == "delete" else "NEW"
                before = "NULL" if op == "insert" else "OLD.status"
                after = "NULL" if op == "delete" else "NEW.status"
                # every value comes from the fixed lists above, never from a user
                c.execute(text(f"CREATE TRIGGER IF NOT EXISTS cdc_{table}_{op} AFTER {op.upper()} ON {table} BEGIN "  # nosec B608
                               "INSERT INTO cdc_log (table_name, op, row_id, status_before, status_after) "
                               f"VALUES ('{table}', '{op}', {row}.id, {before}, {after}); END"))
    return True


# ---------- Cache: in-process, or Redis via REDIS_URL ----------
class Cache:
    def __init__(self):
        url = os.getenv("REDIS_URL")
        self.redis = None
        if url:
            import redis
            self.redis = redis.from_url(url, decode_responses=True)
        self.local: dict = {}
        self.hits = self.misses = 0

    def get(self, key):
        if self.redis:
            raw = self.redis.get(f"shiftly:{key}")
            value = json.loads(raw) if raw else None
        else:
            hit = self.local.get(key)
            value = hit[1] if hit and hit[0] > time.time() else None
        if value is None:
            self.misses += 1
        else:
            self.hits += 1
        return value

    def set(self, key, value, ttl=60):
        if self.redis:
            self.redis.setex(f"shiftly:{key}", ttl, json.dumps(value))
        else:
            self.local[key] = (time.time() + ttl, value)

    def clear(self):
        if self.redis:
            for k in self.redis.scan_iter("shiftly:*"):
                self.redis.delete(k)
        self.local.clear()


# ---------- Documents (receipts, audit): files, or MongoDB via MONGO_URL ----------
class Documents:
    def __init__(self):
        url = os.getenv("MONGO_URL")
        self.db = self.client = None
        self.problem = ""  # why MongoDB is not in use, if it was asked for
        if url:
            try:
                from pymongo import MongoClient
                client = MongoClient(url, serverSelectionTimeoutMS=3000)
                client.admin.command("ping")
                self.client, self.db = client, client.shiftly
            except Exception as e:  # keep the app usable on local files
                self.problem = f"not reachable ({type(e).__name__})"
                log.warning("MongoDB %s, using local files", self.problem)
        self.lock = threading.Lock()

    def save_receipt(self, rid: str, content_type: str, data: bytes):
        if self.db is not None:
            self.db.receipts.insert_one({"_id": rid, "content_type": content_type, "data": data})
            return
        (DATA / f"receipt-{rid}").write_bytes(data)
        (DATA / f"receipt-{rid}.type").write_text(content_type)

    def load_receipt(self, rid: str):
        if self.db is not None:
            doc = self.db.receipts.find_one({"_id": rid})
            return (doc["content_type"], bytes(doc["data"])) if doc else None
        path = DATA / f"receipt-{rid}"
        if not path.exists():
            return None
        return (DATA / f"receipt-{rid}.type").read_text(), path.read_bytes()

    def audit(self, event: dict):
        if self.db is not None:
            try:
                self.db.audit.insert_one(dict(event))
                return
            except Exception:  # never lose an audit line: write it to the file instead
                log.warning("MongoDB audit write failed, writing to audit.jsonl")
        with self.lock, (DATA / "audit.jsonl").open("a") as f:
            f.write(json.dumps(event) + "\n")


cache = Cache()
docs = Documents()
