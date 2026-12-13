"""Shift eligibility rules. Pure functions, so they are easy to test and to
hand to an AI agent as a tool."""
from datetime import timedelta

MAX_WEEKLY_HOURS = 48
MIN_REST_HOURS = 10


def hours(shift) -> float:
    return (shift.end - shift.start).total_seconds() / 3600


def week_hours(shifts, day) -> float:
    return sum(hours(s) for s in shifts if s.start.isocalendar()[:2] == day.isocalendar()[:2])


def violations(employee, target, their_shifts, leave_ranges) -> list[str]:
    """Why `employee` cannot take `target`. An empty list means eligible."""
    out = []
    others = [s for s in their_shifts if s.id != target.id]
    if target.cert not in employee.certs:
        out.append(f"Not trained for {target.cert}")
    total = week_hours(others, target.start) + hours(target)
    if total > MAX_WEEKLY_HOURS:
        out.append(f"Overtime: {total:g} hours this week (limit {MAX_WEEKLY_HOURS} hours)")
    rest = timedelta(hours=MIN_REST_HOURS)
    if any(s.start < target.end and target.start < s.end for s in others):
        out.append("Overlaps another shift")
    elif any(s.start < target.end + rest and target.start < s.end + rest for s in others):
        out.append(f"Less than {MIN_REST_HOURS} hours rest between shifts")
    day = target.start.date().isoformat()
    if any(a <= day <= b for a, b in leave_ranges):
        out.append("On approved leave that day")
    return out
