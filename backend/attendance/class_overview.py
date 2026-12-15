"""
A class's attendance register at a glance, for school and section admins.

Admins could not tell whether a teacher had marked the register: they had to
open each pupil. This puts one class's term on one page: each pupil's counts,
each school day's registers (morning, and afternoon for twice-a-day schools)
with who marked them, and the school days on which nobody did.

School days come from academics.closures, as the report card counts them, so
a mid-term break is not flagged as a missed register. Some schools took no
register at all and typed attendance onto the report instead: for them every
day comes back unmarked and has_registers is False, which the page shows as
"no registers taken" rather than a wall of red.
"""
from collections import defaultdict
from datetime import date

from django.utils import timezone

from academics.closures import school_days

from .models import Attendance, AttendanceSession

STATUSES = {"P": "present", "A": "absent", "L": "late", "E": "excused"}
PRESENT = ("P", "L")


def _parse_date(value):
    try:
        return date.fromisoformat(value) if value else None
    except (TypeError, ValueError):
        return None


def _term_payload(term):
    return {
        "id": term.id,
        "name": str(term),
        "start_date": term.start_date.isoformat() if term.start_date else None,
        "end_date": term.end_date.isoformat() if term.end_date else None,
        "is_current": term.is_current,
    }


def _rate(present, marked):
    return round(present / marked * 100, 1) if marked else None


def class_attendance(classroom, term=None, start=None, end=None):
    """
    The register for `classroom` from start to end (default: `term`'s dates,
    stopping at today: a day still to come is not a missed register).

    Pupils are the classroom's active enrolments; a class with none falls
    back to the active pupils placed in its section. Register rows are the
    section's, since that is what the teacher's register saves them under.
    """
    from academics.models import Term
    from students.models import Student
    from tenants.models import TenantSettings

    tenant_id = classroom.tenant_id
    section_id = classroom.section_id
    today = timezone.localdate()

    start = _parse_date(start) if isinstance(start, str) else start
    end = _parse_date(end) if isinstance(end, str) else end
    if term is not None:
        start = start or term.start_date
        end = end or term.end_date
    if start is None or end is None:
        start = start or end or today
        end = end or start
    end = min(end, today)

    per_day = (
        TenantSettings.objects.filter(tenant_id=tenant_id)
        .values_list("attendance_registers_per_day", flat=True).first()
    ) or 2

    pupils = list(
        Student.objects.filter(
            tenant_id=tenant_id, is_active=True,
            studentenrollment__classroom=classroom,
            studentenrollment__is_active=True,
        ).select_related("user").distinct()
    )
    if not pupils:
        pupils = list(
            Student.objects.filter(
                tenant_id=tenant_id, is_active=True, section_id=section_id,
            ).select_related("user")
        )

    rows = []
    if start <= end:
        rows = list(
            Attendance.objects.filter(
                tenant_id=tenant_id, section_id=section_id, date__range=(start, end),
            ).values(
                "student_id", "date", "session", "status",
                "teacher__user__first_name", "teacher__user__last_name",
            )
        )

    days = set(school_days(tenant_id, start, end)) if start <= end else set()
    sessions = [AttendanceSession.MORNING.value]
    if per_day == 2 or any(r["session"] == AttendanceSession.AFTERNOON for r in rows):
        sessions.append(AttendanceSession.AFTERNOON.value)

    # ── Per pupil ─────────────────────────────────────────────────────────────
    counts = defaultdict(lambda: dict.fromkeys(STATUSES.values(), 0))
    for r in rows:
        counts[r["student_id"]][STATUSES[r["status"]]] += 1

    def pupil_row(student, enrolled=True):
        c = counts.get(student.id, dict.fromkeys(STATUSES.values(), 0))
        marked = sum(c.values())
        return {
            "id": student.id,
            "name": student.full_name,
            "registration_number": student.registration_number or "",
            "enrolled": enrolled,
            **c,
            "marked": marked,
            "rate": _rate(c["present"] + c["late"], marked),
        }

    pupil_rows = [pupil_row(s) for s in pupils]
    known = {s.id for s in pupils}
    # Pupils with marks here who have since left the class: their marks still
    # count towards the registers below, so show where they came from.
    strays = {r["student_id"] for r in rows} - known
    if strays:
        pupil_rows += [
            pupil_row(s, enrolled=False)
            for s in Student.objects.filter(id__in=strays, tenant_id=tenant_id).select_related("user")
        ]
    pupil_rows.sort(key=lambda p: (not p["enrolled"], (p["name"] or "").lower()))

    # ── Per day and register ──────────────────────────────────────────────────
    registers = defaultdict(lambda: {
        "marked": 0, **dict.fromkeys(STATUSES.values(), 0), "marked_by": set(),
    })
    for r in rows:
        reg = registers[(r["date"], r["session"])]
        reg["marked"] += 1
        reg[STATUSES[r["status"]]] += 1
        name = " ".join(
            part for part in (r["teacher__user__first_name"], r["teacher__user__last_name"]) if part
        ).strip()
        reg["marked_by"].add(name or "Unknown")

    day_rows = []
    for day in sorted(days | {r["date"] for r in rows}):
        day_sessions = {}
        for session in sessions:
            reg = registers.get((day, session))
            if reg:
                day_sessions[session] = {
                    **{k: v for k, v in reg.items() if k != "marked_by"},
                    "taken": True,
                    "marked_by": sorted(reg["marked_by"]),
                }
            else:
                day_sessions[session] = {
                    "taken": False, "marked": 0,
                    **dict.fromkeys(STATUSES.values(), 0), "marked_by": [],
                }
        day_rows.append({
            "date": day.isoformat(),
            "weekday": day.strftime("%a"),
            "is_school_day": day in days,
            "sessions": day_sessions,
        })

    expected = len(days) * len(sessions)
    taken = sum(
        1 for d in day_rows if d["is_school_day"]
        for s in d["sessions"].values() if s["taken"]
    )
    never_marked = sum(
        1 for d in day_rows
        if d["is_school_day"] and not any(s["taken"] for s in d["sessions"].values())
    )
    present = sum(1 for r in rows if r["status"] in PRESENT)

    terms = Term.objects.filter(tenant_id=tenant_id).select_related(
        "term_type", "academic_session").order_by("-start_date")[:12]

    return {
        "classroom": {"id": classroom.id, "name": classroom.name, "section_id": section_id},
        "term": _term_payload(term) if term else None,
        "terms": [_term_payload(t) for t in terms],
        "start": start.isoformat(),
        "end": end.isoformat(),
        "registers_per_day": per_day,
        "sessions": sessions,
        "has_registers": bool(rows),
        "summary": {
            "pupils": len(pupils),
            "school_days": len(days),
            "registers_expected": expected,
            "registers_taken": taken,
            "registers_missed": max(expected - taken, 0),
            "days_never_marked": never_marked,
            "attendance_rate": _rate(present, len(rows)),
        },
        "pupils": pupil_rows,
        "days": day_rows,
    }
