"""Backend-for-frontend: one API for the three micro-frontends."""
import asyncio
import contextlib
import json
import logging
import mimetypes
import os
import time
import urllib.request
import uuid
from datetime import date, datetime, timedelta
from pathlib import Path

from fastapi import Depends, FastAPI, File, Form, Header, HTTPException, Response, UploadFile
from fastapi.responses import StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from . import events, legacy, monitor, rules
from .auth import make_token, require, sign_in
from .events import emit, notifications, relay
from .seed import seed
from .store import Employee, Expense, Leave, Profile, Session, Shift, cache, docs

MAX_OFF_SAME_DAY = 1  # alert the manager when more than this many are off
MAX_RECEIPT = 5 * 1024 * 1024
STREAM_SECONDS = 55  # then the browser reconnects
ROOT = Path(__file__).resolve().parents[2]
log = logging.getLogger("shiftly")


async def every(seconds, job):
    while True:
        try:
            await asyncio.to_thread(job)
        except Exception:
            log.exception("Background job %s failed", job.__name__)
        await asyncio.sleep(seconds)


@contextlib.asynccontextmanager
async def lifespan(_app):
    monitor.setup()
    seed(reset=bool(os.getenv("RESET_DEMO")))
    cache.clear()
    await asyncio.to_thread(events.start)
    # the relay also picks up anything a request failed to publish, and CDC rows
    tasks = [asyncio.create_task(every(0.5, relay)), asyncio.create_task(every(3, monitor.check_alerts))]
    yield
    for task in tasks:
        task.cancel()
    events.stop()


app = FastAPI(title="Shiftly BFF", lifespan=lifespan)
app.add_middleware(monitor.Middleware)


def publish():
    cache.clear()
    if events.state["mode"] == "kafka":
        return  # the background relay sends it, so a request never waits on Kafka
    try:
        relay()
    except Exception:
        log.exception("Publishing failed, will retry")


def names(s):
    return {e.id: e.name for e in s.query(Employee)}


def leave_ranges(s, employee_id):
    return [(x.start, x.end) for x in s.query(Leave).filter_by(employee_id=employee_id, status="approved")]


def check(s, employee, shift):
    mine = s.query(Shift).filter_by(employee_id=employee.id).all()
    # shifts claimed but not yet approved also count towards the limits
    mine += s.query(Shift).filter(Shift.claimed_by == employee.id, Shift.status == "pending").all()
    return rules.violations(employee, shift, mine, leave_ranges(s, employee.id))


def get(s, model, key):
    row = s.get(model, key, with_for_update=True)
    if not row:
        raise HTTPException(404, "Not found")
    return row


# ---------- auth ----------
class Login(BaseModel):
    username: str
    password: str


@app.post("/api/login")
def login(body: Login):
    u = sign_in(body.username, body.password)
    return {"token": make_token(u.id), "id": u.id, "name": u.name, "role": u.role,
            "code": u.code, "title": u.title}


# ---------- shifts ----------
@app.get("/api/shifts")
def roster(user=Depends(require("employee", "manager", "hr"))):
    data = cache.get("roster")
    if data is None:
        with Session() as s:
            who = names(s)
            since = datetime.now() - timedelta(days=1)
            data = [{"id": x.id, "employee_id": x.employee_id, "employee": who.get(x.employee_id),
                     "claimed_by": who.get(x.claimed_by), "claimed_by_id": x.claimed_by,
                     "cert": x.cert, "status": x.status,
                     "start": x.start.isoformat(), "end": x.end.isoformat()}
                    for x in s.query(Shift).filter(Shift.end > since).order_by(Shift.start)]
        cache.set("roster", data, 30)
    if user.role == "employee":  # staff get their own shifts and ones up for grabs
        data = [x for x in data if user.id in (x["employee_id"], x["claimed_by_id"])
                or x["status"] in ("open", "offered")]
    return data


@app.post("/api/shifts/{sid}/offer")
def offer(sid: int, user=Depends(require("employee"))):
    with Session.begin() as s:
        x = get(s, Shift, sid)
        if x.employee_id != user.id or x.status != "scheduled":
            raise HTTPException(409, "You can only offer your own scheduled shift")
        x.status = "offered"
        emit(s, "shift.offered", shift_id=sid, by=user.name, by_id=user.id)
    publish()
    return {"ok": True}


@app.post("/api/shifts/{sid}/claim")
def claim(sid: int, user=Depends(require("employee"))):
    with Session.begin() as s:
        x = get(s, Shift, sid)
        if x.status not in ("offered", "open") or x.employee_id == user.id or x.start < datetime.now():
            raise HTTPException(409, "This shift cannot be claimed")
        problems = check(s, user, x)
        if problems:
            raise HTTPException(422, "; ".join(problems))
        x.status, x.claimed_by = "pending", user.id
        emit(s, "shift.claimed", shift_id=sid, by=user.name)
    publish()
    return {"ok": True}


@app.post("/api/shifts/{sid}/{decision}")
def decide_shift(sid: int, decision: str, user=Depends(require("manager"))):
    if decision not in ("approve", "reject"):
        raise HTTPException(404, "Not found")
    with Session.begin() as s:
        x = get(s, Shift, sid)
        if x.status != "pending":
            raise HTTPException(409, "Nothing to decide")
        if decision == "approve":
            claimer = s.get(Employee, x.claimed_by)
            x.status = "scheduled"  # so the pending claim is not counted twice
            problems = check(s, claimer, x)
            if problems:
                raise HTTPException(422, "; ".join(problems))
            x.employee_id, x.claimed_by = claimer.id, None
            emit(s, "shift.swapped", shift_id=sid, to=claimer.name, for_id=claimer.id)
        else:
            claimer_id = x.claimed_by
            x.status, x.claimed_by = ("offered" if x.employee_id else "open"), None
            emit(s, "shift.claim_rejected", shift_id=sid, for_id=claimer_id)
    publish()
    return {"ok": True}


@app.get("/api/shifts/{sid}/cover")
def suggest_cover(sid: int, user=Depends(require("manager"))):
    """Ranks who could take a shift. This is the tool an AI agent would call."""
    with Session() as s:
        x = get(s, Shift, sid)
        out = []
        for e in s.query(Employee).filter_by(role="employee"):
            if e.id == x.employee_id:
                continue
            mine = s.query(Shift).filter_by(employee_id=e.id).all()
            out.append({"name": e.name, "week_hours": rules.week_hours(mine, x.start), "problems": check(s, e, x)})
    return sorted(out, key=lambda r: (bool(r["problems"]), r["week_hours"]))


@app.get("/api/alerts")
def alerts(user=Depends(require("manager"))):
    now = datetime.now()
    with Session() as s:
        rows = s.query(Shift).filter(Shift.status.in_(["open", "pending"]), Shift.employee_id.is_(None),
                                     Shift.start > now, Shift.start <= now + timedelta(hours=2))
        return [{"shift_id": x.id, "message": f"Uncovered {x.cert} shift starts at {x.start:%H:%M}"} for x in rows]


@app.get("/api/notifications")
def recent(user=Depends(require("manager"))):
    return list(notifications)[:10]


# ---------- live updates ----------
AREAS = {"employee": {"shifts", "leave", "expenses"}, "manager": {"shifts", "leave", "expenses", "health"},
         "payroll": {"expenses"}, "hr": {"shifts", "leave"}}
TABLES = {"shifts": "shifts", "leave_requests": "leave", "expenses": "expenses"}
MINE = {"shift.swapped": "You got the shift you claimed", "shift.claim_rejected": "Your shift claim was not approved",
        "leave.approved": "Your leave was approved", "leave.rejected": "Your leave was not approved",
        "expense.manager_approved": "Your claim passed the manager, now with payroll",
        "expense.payroll_approved": "Your claim was approved for payment",
        "expense.rejected": "Your claim was rejected"}


def view(event: dict, user):
    """What this person is told about an event, or None if it is not for their role."""
    topic = event["topic"]
    kind, _, rest = topic.partition(".")
    if kind == "cdc":
        area = TABLES.get(rest)
    else:
        area = {"shift": "shifts", "leave": "leave", "expense": "expenses", "health": "health"}.get(kind)
    if area not in AREAS[user.role]:
        return None
    out = {"area": area}
    if user.role == "manager":
        if kind == "cdc":
            out["quiet"] = f"Database change: {rest.replace('_', ' ')} row {event['row']}"
        elif kind == "health":
            out["text"] = f"Alert: {event['text']}"
        elif event.get("by_id") != user.id:
            out["text"] = topic.replace(".", " ").replace("_", " ").capitalize()
            if event.get("by") or event.get("to"):
                out["text"] += f" · {event.get('by') or event.get('to')}"
    elif event.get("for_id") == user.id:
        out["text"] = MINE.get(topic)
    elif user.role == "employee" and topic == "shift.offered" and event.get("by_id") != user.id:
        out["text"] = "A shift is up for grabs"
    elif user.role == "payroll" and topic == "expense.manager_approved":
        out["text"] = "A claim is waiting for you"
    return out


@app.get("/api/stream")
async def live(last_event_id: str = Header(""), user=Depends(require("employee", "manager", "payroll", "hr"))):
    """Server push. The browser sends its token in a header, never in the address."""
    newest = events.latest()
    start_after = min(int(last_event_id), newest) if last_event_id.isdigit() else newest

    async def body(seen=start_after):
        yield f"id: {seen}\n\n"
        until = time.monotonic() + STREAM_SECONDS
        while time.monotonic() < until:
            for number, event in events.since(seen):
                seen = number
                message = view(event, user)
                if message:
                    yield f"id: {number}\ndata: {json.dumps(message)}\n\n"
            await asyncio.sleep(0.3)

    return StreamingResponse(body(), media_type="text/event-stream", headers={"Cache-Control": "no-store"})


# ---------- health ----------
@app.get("/api/health")
def health():
    return {"ok": True}


@app.get("/api/system")
def system(user=Depends(require("manager"))):
    checks = ROOT / "reports" / "summary.json"
    try:
        scans = json.loads(checks.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        scans = None
    return {"services": monitor.services(), "numbers": monitor.numbers(), "alerts": monitor.check_alerts(),
            "history": list(monitor.history)[:8], "log": list(monitor.recent)[:14], "scans": scans}


# ---------- HR ----------
@app.get("/api/team")
def team(user=Depends(require("hr"))):
    with Session() as s:
        return [{"name": e.name, "code": e.code, "title": e.title, "skills": e.certs, "leave_balance": e.leave_balance}
                for e in s.query(Employee).filter_by(role="employee").order_by(Employee.name)]


# ---------- people ----------
EVERYONE = ("employee", "manager", "payroll", "hr")
DEPARTMENTS = {"manager": "Managers", "employee": "Staff", "hr": "HR Department", "payroll": "Payroll"}


def contact(e):
    return {"id": e.id, "name": e.name.split(" (")[0], "code": e.code, "title": e.title,
            "role": e.role, "department": DEPARTMENTS[e.role]}


@app.get("/api/people")
def people(user=Depends(require(*EVERYONE))):
    with Session() as s:
        return [contact(e) for e in s.query(Employee).order_by(Employee.name)]


@app.get("/api/people/{pid}")
def person(pid: int, user=Depends(require(*EVERYONE))):
    with Session() as s:
        e = s.get(Employee, pid)
        if not e:
            raise HTTPException(404, "Not found")
        p = s.get(Profile, pid)
        boss = s.get(Employee, p.manager_id) if p and p.manager_id else None
        data = {**contact(e), "skills": e.certs, "joined": p and p.joined, "email": p and p.email,
                "location": p and p.location, "manager": contact(boss) if boss else None}
        if user.id == e.id or user.role == "hr":  # private: the person and HR only
            data["leave_balance"] = e.leave_balance
        return data


# ---------- leave ----------
class LeaveRequest(BaseModel):
    start: date
    end: date


def days_of(start: str, end: str):
    a, b = date.fromisoformat(start), date.fromisoformat(end)
    return [(a + timedelta(days=i)).isoformat() for i in range((b - a).days + 1)]


@app.get("/api/leave")
def leave_view(user=Depends(require("employee", "manager", "hr"))):
    with Session() as s:
        who = names(s)
        info = {e.id: e for e in s.query(Employee)}
        rows = s.query(Leave).filter(Leave.status != "rejected").order_by(Leave.start).all()
        off: dict = {}
        for r in rows:
            for d in days_of(r.start, r.end):
                off.setdefault(d, set()).add(r.employee_id)
        oversees = user.role in ("manager", "hr")
        return {
            "balance": s.get(Employee, user.id).leave_balance,
            "requests": [{"id": r.id, "employee": who[r.employee_id],
                          "code": info[r.employee_id].code, "title": info[r.employee_id].title, "start": r.start, "end": r.end,
                          "days": r.days, "status": r.status}
                         for r in rows if oversees or r.employee_id == user.id],
            "warnings": [f"{d}: {len(p)} people off ({', '.join(sorted(who[i] for i in p))})"
                         for d, p in sorted(off.items()) if len(p) > MAX_OFF_SAME_DAY] if oversees else [],
        }


@app.post("/api/leave")
def request_leave(body: LeaveRequest, user=Depends(require("employee"))):
    span = (body.end - body.start).days + 1
    if body.start < date.today() or span < 1:
        raise HTTPException(422, "Pick a valid future date range")
    with Session.begin() as s:
        me = get(s, Employee, user.id)
        mine = s.query(Leave).filter(Leave.employee_id == user.id, Leave.status != "rejected").all()
        start, end = body.start.isoformat(), body.end.isoformat()
        if any(r.start <= end and start <= r.end for r in mine):
            raise HTTPException(409, "You already have leave on those dates")
        waiting = sum(r.days for r in mine if r.status == "pending")
        if span + waiting > me.leave_balance:
            raise HTTPException(422, "Not enough leave balance")
        s.add(Leave(employee_id=user.id, start=start, end=end, days=span))
        emit(s, "leave.requested", by=user.name, start=start, end=end)
    publish()
    return {"ok": True}


@app.post("/api/leave/{lid}/{decision}")
def decide_leave(lid: int, decision: str, user=Depends(require("manager"))):
    if decision not in ("approve", "reject"):
        raise HTTPException(404, "Not found")
    with Session.begin() as s:
        r = get(s, Leave, lid)
        if r.status != "pending":
            raise HTTPException(409, "Already decided")
        r.status = "approved" if decision == "approve" else "rejected"
        if decision == "approve":
            e = get(s, Employee, r.employee_id)
            e.leave_balance -= r.days
            # their shifts in that window now need cover
            off = set(days_of(r.start, r.end))
            for x in s.query(Shift).filter(Shift.employee_id == e.id, Shift.start > datetime.now()):
                if x.start.date().isoformat() in off:
                    x.employee_id, x.claimed_by, x.status = None, None, "open"
            # and they give up anything they had claimed for those days
            for x in s.query(Shift).filter_by(claimed_by=e.id, status="pending"):
                if x.start.date().isoformat() in off:
                    x.claimed_by, x.status = None, "offered" if x.employee_id else "open"
        emit(s, f"leave.{r.status}", leave_id=lid, for_id=r.employee_id)
    publish()
    return {"ok": True}


# ---------- expenses ----------
def sniff(data: bytes):
    if data.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    return None


@app.get("/api/expenses")
def expenses(user=Depends(require("employee", "manager", "payroll"))):
    with Session() as s:
        who = names(s)
        codes = {e.id: e.code for e in s.query(Employee)}
        q = s.query(Expense)
        if user.role == "employee":
            q = q.filter_by(employee_id=user.id)
        return [{"id": x.id, "employee": who[x.employee_id], "code": codes[x.employee_id], "amount": x.amount_paise / 100,
                 "category": x.category, "status": x.status} for x in q.order_by(Expense.id.desc())]


@app.post("/api/expenses")
def add_expense(amount: float = Form(..., gt=0, le=100000), category: str = Form(..., pattern="^(meal|travel)$"),
                receipt: UploadFile = File(...), user=Depends(require("employee"))):
    data = receipt.file.read(MAX_RECEIPT + 1)
    kind = sniff(data)
    if len(data) > MAX_RECEIPT or not kind:
        raise HTTPException(422, "Upload a JPG or PNG photo under 5 MB")
    rid = uuid.uuid4().hex
    docs.save_receipt(rid, kind, data)
    with Session.begin() as s:
        s.add(Expense(employee_id=user.id, amount_paise=round(amount * 100), category=category, receipt_id=rid))
        emit(s, "expense.submitted", by=user.name, amount=amount)
    publish()
    return {"ok": True}


@app.get("/api/expenses/{eid}/receipt")
def receipt_image(eid: int, user=Depends(require("employee", "manager", "payroll"))):
    with Session() as s:
        x = s.get(Expense, eid)
    if not x or (user.role == "employee" and x.employee_id != user.id):
        raise HTTPException(404, "Not found")
    found = docs.load_receipt(x.receipt_id)
    if not found:
        raise HTTPException(404, "Not found")
    return Response(found[1], media_type=found[0], headers={"X-Content-Type-Options": "nosniff"})


@app.post("/api/expenses/{eid}/{decision}")
def decide_expense(eid: int, decision: str, user=Depends(require("manager", "payroll"))):
    steps = {"manager": ("submitted", "manager_approved"), "payroll": ("manager_approved", "payroll_approved")}
    if decision not in ("approve", "reject"):
        raise HTTPException(404, "Not found")
    with Session.begin() as s:
        x = get(s, Expense, eid)
        before, after = steps[user.role]
        if x.status != before:
            raise HTTPException(409, "Not waiting for your step")
        x.status = after if decision == "approve" else "rejected"
        emit(s, f"expense.{x.status}", expense_id=eid, for_id=x.employee_id)
    publish()
    return {"ok": True}


# ---------- legacy payroll ----------
@app.get("/api/payroll/export")
def payroll_export(user=Depends(require("payroll"))):
    """Approved hours (last 7 days) and reimbursements as a SOAP batch."""
    now = datetime.now()
    with Session() as s:
        rows = []
        for e in s.query(Employee).filter_by(role="employee"):
            worked = s.query(Shift).filter(Shift.employee_id == e.id, Shift.end <= now,
                                           Shift.end > now - timedelta(days=7))
            paise = sum(x.amount_paise for x in s.query(Expense).filter_by(employee_id=e.id, status="payroll_approved"))
            rows.append({"EmployeeId": e.id, "Hours": sum(rules.hours(x) for x in worked),
                         "Reimbursement": f"{paise / 100:.2f}"})
    body = legacy.envelope(rows)
    url = os.getenv("LEGACY_SOAP_URL")
    if url:
        if not url.startswith(("https://", "http://")):  # never file: or other schemes
            raise HTTPException(500, "LEGACY_SOAP_URL must be a web address")
        req = urllib.request.Request(url, body.encode(), {"Content-Type": "text/xml; charset=utf-8"})
        urllib.request.urlopen(req, timeout=10).close()  # scheme checked above # nosec B310
    return Response(body, media_type="text/xml")


# The built web app, served from the same port (created by run.sh)
DIST = ROOT / "web" / "dist"
if DIST.is_dir():
    # some Windows registries label .js as text/plain, which browsers refuse to run
    mimetypes.add_type("text/javascript", ".js")
    mimetypes.add_type("text/css", ".css")
    mimetypes.add_type("application/manifest+json", ".webmanifest")
    app.mount("/", StaticFiles(directory=DIST, html=True), name="web")
