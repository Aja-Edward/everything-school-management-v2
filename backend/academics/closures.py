"""
Days the school is shut within a term: mid-term break, public holidays and
other holidays a school puts on its calendar.

They are AcademicCalendar events whose type is one of CLOSURE_KINDS. The
report card leaves them out of "Times School Opened"; a school that sets
none has nothing left out.
"""
from datetime import timedelta

from django.db.models import Q

from .models import AcademicCalendar, CalendarEventType

# code -> display name. The event type is created for a school the first time
# it adds a closure of that kind.
CLOSURE_KINDS = {
    "mid_term_break": "Mid-term break",
    "public_holiday": "Public holiday",
    "holiday": "Other holiday",
}


def closure_type(tenant, kind):
    event_type, _ = CalendarEventType.objects.get_or_create(
        tenant=tenant, code=kind,
        defaults={"name": CLOSURE_KINDS[kind], "is_active": True},
    )
    return event_type


def closures(tenant_id, start, end):
    """The school's closure events overlapping start..end."""
    return (
        AcademicCalendar.objects
        .filter(tenant_id=tenant_id, is_active=True,
                event_type__code__in=CLOSURE_KINDS, start_date__lte=end)
        .filter(Q(end_date__gte=start) | Q(end_date__isnull=True, start_date__gte=start))
        .select_related("event_type")
    )


def closed_dates(tenant_id, start, end):
    """Every date from start to end that falls in one of the school's closures."""
    shut = set()
    for event in closures(tenant_id, start, end):
        day = max(event.start_date, start)
        last = min(event.end_date or event.start_date, end)
        while day <= last:
            shut.add(day)
            day += timedelta(days=1)
    return shut


def school_days(tenant_id, start, end):
    """Weekdays from start to end, less the school's closures."""
    shut = closed_dates(tenant_id, start, end)
    days, day = [], start
    while day <= end:
        if day.weekday() < 5 and day not in shut:
            days.append(day)
        day += timedelta(days=1)
    return days
