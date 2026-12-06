"""
The attendance rate a parent or pupil sees on their dashboard.

It is the report card's figure for the current term (Times Present over
Times School Opened), so the dashboard and the report never disagree. The
dashboards used to divide Present marks by every register row the pupil ever
had, every term, morning and afternoon, with Late counted as absent: a KEBI
pupil who missed no day showed 76.8%.
"""
from types import SimpleNamespace

from django.utils import timezone


def current_term(tenant_id):
    """The term the school marked current, else the one today falls in."""
    from academics.models import Term

    terms = Term.objects.filter(tenant_id=tenant_id)
    term = terms.filter(is_current=True).order_by("-start_date").first()
    if term:
        return term
    today = timezone.localdate()
    return terms.filter(start_date__lte=today, end_date__gte=today).first()


def term_attendance(student):
    """
    {"term", "times_opened", "times_present", "percentage"} for the current
    term, counted as the report card counts them (see
    ReportGenerator.get_attendance). percentage is None when there is no
    current term or the pupil's class has taken no register this term:
    nothing to judge on is not 0%.
    """
    # Imported here: report_generation pulls in WeasyPrint.
    from result.report_generation import ReportGenerator

    empty = {"term": None, "times_opened": 0, "times_present": 0, "percentage": None}
    term = current_term(student.tenant_id)
    if not term:
        return empty
    data = ReportGenerator().get_attendance(
        student, SimpleNamespace(id=None, term=term, start_date=None, end_date=None),
    )
    opened, present = data["times_opened"], data["times_present"]
    return {
        "term": str(term),
        "times_opened": opened,
        "times_present": present,
        "percentage": (
            round(present / opened * 100, 1)
            if data["uses_register"] and opened else None
        ),
    }
