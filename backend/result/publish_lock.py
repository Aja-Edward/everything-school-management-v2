"""
Finished work is locked for teachers.

Scores lock once an admin approves them. A report card locks once it is
published, and its scores with it; until then an approved one still takes
remarks, ratings and signatures, which often come after the scores. To let a
teacher correct something the admin returns it to draft, which sends the
report card and its subject results back together
(TermReportUnpublishMixin, BaseResultViewSetMixin._unpublish).
"""
from rest_framework.exceptions import PermissionDenied

from .permissions import is_results_admin

LOCKED = "This has been published. Ask your school admin to return it to draft before changing it."
SCORES_LOCKED = (
    "These scores have been approved or published. "
    "Ask your school admin to return them to draft before changing them.")

REPORT_LOCKS = ("PUBLISHED",)
SCORE_LOCKS = ("APPROVED", "PUBLISHED")


def is_locked_for(user, record, statuses=REPORT_LOCKS):
    """Is this record past the point where only an admin changes it?"""
    return record.status in statuses and not is_results_admin(user)


def _ids(*values):
    try:
        return tuple(int(v) if v not in (None, "") else None for v in values)
    except (TypeError, ValueError):
        return None  # not ids at all: the endpoint's own validation says so


def locked_results(user, ResultModel, tenant, entries):
    """
    The indexes of `entries` that `user` may not save because the subject
    result is approved, or the report card it goes on published. Each entry is
    (student id, subject id, exam session id); a class costs two queries.
    """
    if is_results_admin(user):
        return set()
    wanted = {i: ids for i, e in enumerate(entries) if (ids := _ids(*e)) and ids[0] and ids[2]}
    if not wanted:
        return set()
    ReportModel = ResultModel._meta.get_field("term_report").related_model
    rows = {
        "tenant": tenant,
        "student_id__in": {v[0] for v in wanted.values()},
        "exam_session_id__in": {v[2] for v in wanted.values()},
    }
    reports = set(ReportModel.objects.filter(**rows, status__in=REPORT_LOCKS)
                  .order_by().values_list("student_id", "exam_session_id"))
    results = set(ResultModel.objects.filter(**rows, status__in=SCORE_LOCKS)
                  .order_by().values_list("student_id", "subject_id", "exam_session_id"))
    return {i for i, v in wanted.items() if (v[0], v[2]) in reports or v in results}


class PublishedLockMixin:
    """
    Refuses a teacher's change to a locked record before the endpoint runs,
    so every way of changing one gives the same 403 and message.
    """

    LOCKED_ACTIONS = ("update", "partial_update", "destroy", "compute", "calculate_metrics")
    LOCKED_STATUSES = REPORT_LOCKS
    LOCKED_MESSAGE = LOCKED

    def initial(self, request, *args, **kwargs):
        super().initial(request, *args, **kwargs)
        if is_results_admin(request.user):
            return
        action = getattr(self, "action", None)
        if action == "create" or action in self.LOCKED_ACTIONS:
            record = None if action == "create" else self.get_object()
            if self.is_locked(request, record):
                raise PermissionDenied(self.LOCKED_MESSAGE)

    def is_locked(self, request, record):
        """`record` is None when creating."""
        return record is not None and is_locked_for(
            request.user, record, self.LOCKED_STATUSES)


class ResultLockMixin(PublishedLockMixin):
    """For subject results: also locked by the report card they are on."""

    LOCKED_ACTIONS = ("update", "partial_update", "destroy", "component_scores")
    LOCKED_MESSAGE = SCORES_LOCKED

    def is_locked(self, request, record):
        entries = []
        if record is not None:
            entries.append((record.student_id, record.subject_id, record.exam_session_id))
        # Where it is going: a draft can't be moved onto a published report card.
        data = request.data if hasattr(request.data, "get") else {}
        entries.append(tuple(
            data.get(name) or getattr(record, f"{name}_id", None)
            for name in ("student", "subject", "exam_session")))
        return bool(locked_results(
            request.user, self.queryset.model, request.tenant, entries))
