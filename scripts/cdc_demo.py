"""Change a shift straight in the database, without using the app.
Change data capture notices it and open screens update on their own."""
import sqlite3
from datetime import datetime
from pathlib import Path

DB = Path(__file__).resolve().parents[1] / "backend" / "data" / "shiftly.db"

with sqlite3.connect(DB) as db:
    row = db.execute("select s.id, e.name, s.start from shifts s join employees e on e.id = s.employee_id "
                     "where s.status = 'scheduled' and s.start > ? order by s.start limit 1",
                     (datetime.now().isoformat(sep=" "),)).fetchone()
    if row:
        db.execute("update shifts set status = 'open', employee_id = null where id = ?", (row[0],))
        print(f"Removed {row[1]} from the shift on {row[2][:16]} directly in the database.")
        print("Watch the manager's screen: it updates within a few seconds.")
    else:
        print("No scheduled shift left to change. Restart the app for fresh demo data.")
