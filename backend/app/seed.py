"""Demo data, dated relative to now so the demo works on any day."""
import secrets
from datetime import datetime, time, timedelta
from pathlib import Path

from .auth import attempts, hash_password
from .store import Base, Employee, Profile, Session, Shift, engine, install_triggers


PASSWORDS = Path(__file__).resolve().parents[2] / "DEMO_PASSWORDS.txt"

# Sample details for the profile pages. Change them here.
JOINED = {"meera": "2018-04-02", "anjali": "2019-07-15", "pranav": "2020-01-06", "sreeraj": "2021-06-14",
          "bisni": "2022-03-07", "rahul": "2022-11-21", "annmary": "2023-08-01", "sriram": "2024-02-12"}
LOCATION = "Trivandrum store"
MANAGER = "meera"  # everyone else reports to her


USERNAMES = ["sreeraj", "bisni", "rahul", "annmary", "sriram", "meera", "pranav", "anjali"]


def demo_passwords() -> dict:
    if not PASSWORDS.exists():  # a fresh copy of the code makes its own; none are shipped with it
        new = [f"{u} {secrets.token_urlsafe(6)}" for u in USERNAMES]
        PASSWORDS.write_text("# Demo sign-ins: username password (keep private)\n" + "\n".join(new) + "\n")
    lines = PASSWORDS.read_text().splitlines()
    return dict(line.split() for line in lines if line.strip() and not line.startswith("#"))


def seed(reset=False):
    if reset:
        Base.metadata.drop_all(engine)
        attempts.clear()
    Base.metadata.create_all(engine)
    _add_demo_data()
    _add_profiles()
    install_triggers()  # after the demo data, so seeding is not captured as change


def _add_demo_data():
    with Session.begin() as s:
        if s.query(Employee).count():
            return
        people = [("meera", "Meera (Manager)", "manager", []),
                  ("pranav", "Pranav (Payroll)", "payroll", []),
                  ("anjali", "Anjali (HR)", "hr", []),
                  ("sreeraj", "Sreeraj", "employee", ["sales", "cashier"]),
                  ("bisni", "Bisni", "employee", ["sales"]),
                  ("rahul", "Rahul", "employee", ["sales"]),
                  ("annmary", "Annmary", "employee", ["cashier"]),
                  ("sriram", "Sriram", "employee", ["sales"])]
        titles = {"meera": "Senior Sales Manager", "pranav": "Payroll Officer", "anjali": "HR Executive",
                  "sreeraj": "Senior Sales Associate", "bisni": "Sales Associate", "rahul": "Sales Executive",
                  "annmary": "Cashier", "sriram": "Sales Associate"}
        ids = {u: f"SH-{1001 + i}" for i, u in enumerate(
            ["meera", "anjali", "pranav", "sreeraj", "bisni", "rahul", "annmary", "sriram"])}
        emp = {}
        passwords = demo_passwords()
        for username, name, role, certs in people:
            emp[username] = Employee(username=username, name=name, code=ids[username], title=titles[username],
                                     role=role, certs=certs, password_hash=hash_password(passwords[username]))
            s.add(emp[username])
        s.flush()

        now = datetime.now().replace(second=0, microsecond=0)
        day = now.date() + timedelta(days=3)

        def at(d, h):
            return datetime.combine(d, time(h))

        def add(who, start, end, cert="sales", status="scheduled"):
            s.add(Shift(employee_id=emp[who].id if who else None, start=start, end=end,
                        cert=cert, status=status))

        # Sreeraj wants to give this one away
        add("sreeraj", at(day, 14), at(day, 22), status="offered")
        # Rahul is already at 45h that week, so claiming it breaks the overtime rule
        monday = day - timedelta(days=day.weekday())
        for d in [monday + timedelta(days=i) for i in range(7) if monday + timedelta(days=i) != day][:5]:
            add("rahul", at(d, 8), at(d, 17))
        add("annmary", at(day, 9), at(day, 17), cert="cashier")
        # Sriram works that morning, so claiming the 14:00 shift breaks the rest rule
        add("sriram", at(day, 6), at(day, 13))
        # Uncovered and starting soon: triggers the manager alert
        add(None, now + timedelta(minutes=90), now + timedelta(minutes=330), status="open")


def _add_profiles():
    with Session.begin() as s:
        if s.query(Profile).count():
            return
        people = {e.username: e for e in s.query(Employee)}
        for username, e in people.items():
            boss = people.get(MANAGER)
            s.add(Profile(employee_id=e.id, joined=JOINED.get(username, "2024-01-01"),
                          email=f"{username}@veltora.example", location=LOCATION,
                          manager_id=boss.id if boss and boss.id != e.id else None))
