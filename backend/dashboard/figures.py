"""
Growth and upcoming dates for the admin dashboard.

The dashboard used to print the same "+12%" and "Annual Sports Day" for every
school. These read the school's own records, and return nothing where there
is nothing to say so that the dashboard can leave it out.
"""
from datetime import timedelta

from django.db.models import Count, Q
from django.db.models.functions import Coalesce

from academics.models import AcademicCalendar, Term
from classroom.models import Classroom
from parent.models import ParentProfile
from students.models import Student
from teacher.models import Teacher

GROWTH_DAYS = 30


def growth(tenant, now):
    """
    What each headcount gained in the last GROWTH_DAYS days.

    percent is against the count before then, and None when that was zero (a
    school that has just joined). Records deleted since are not known about.
    """
    since = now - timedelta(days=GROWTH_DAYS)
    out = {}
    for key, model, added_at in (
        # A pupil's record has no created_at; their account is made with it.
        ("students", Student, "user__date_joined"),
        ("teachers", Teacher, "created_at"),
        ("parents", ParentProfile, "created_at"),
        ("classrooms", Classroom, "created_at"),
    ):
        counts = model.objects.filter(tenant=tenant).aggregate(
            total=Count("pk"), added=Count("pk", filter=Q(**{f"{added_at}__gte": since})))
        before = counts["total"] - counts["added"]
        out[key] = {
            "added": counts["added"],
            "percent": round(counts["added"] / before * 100, 1) if before else None,
        }
    return {"days": GROWTH_DAYS, **out}


def upcoming_events(tenant, today, limit=4):
    """
    The next dates on the school's calendar, soonest first: its calendar
    events and closures (including one under way) and its term dates. Website
    events are left out: their dates say when a banner shows, not when
    something happens.
    """
    events = [
        {
            "title": event.title,
            "type": event.event_type.name,
            "start_date": event.start_date,
            "end_date": event.end_date,
        }
        for event in AcademicCalendar.objects
        .filter(tenant=tenant, is_active=True)
        .annotate(last_day=Coalesce("end_date", "start_date"))
        .filter(last_day__gte=today)
        .select_related("event_type")
        .order_by("start_date", "start_time")[:limit]
    ]

    def term_date(title, day):
        events.append({"title": title, "type": "Term", "start_date": day, "end_date": None})

    terms = list(
        Term.objects.filter(tenant=tenant, is_active=True)
        .filter(Q(end_date__gte=today) | Q(next_term_begins__gte=today))
        .select_related("term_type"))
    for term in terms:
        name = term.name or "Term"
        if term.start_date >= today:
            term_date(f"{name} begins", term.start_date)
        if term.end_date >= today:
            term_date(f"{name} ends", term.end_date)
    # Only needed until the next term itself has been set up.
    if not any(term.start_date >= today for term in terms):
        resumes = [t.next_term_begins for t in terms if t.next_term_begins and t.next_term_begins >= today]
        if resumes:
            term_date("Next term begins", min(resumes))

    events.sort(key=lambda event: event["start_date"])
    return events[:limit]
