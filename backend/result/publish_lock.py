"""
Published work is locked for teachers.

Once a report card is published, only an admin changes it or the subject
results on it. To let a teacher correct something the admin unpublishes it,
which sends the report card and its subject results back to draft together
(TermReportUnpublishMixin, BaseResultViewSetMixin._unpublish).
"""
from rest_framework.exceptions import PermissionDenied

from .permissions import is_results_admin

LOCKED = "This has been published. Ask your school admin to unpublish it before changing it."


def is_locked_for(user, record):
    """Is this report card (or older result row) published, and `user` not an admin?"""
    return record.status == "PUBLISHED" and not is_results_admin(user)


def _ids(*values):
    try:
        return tuple(int(v) if v not in (None, "") else None for v in values)
    except (TypeError, ValueError):
        return None  # not ids at all: the endpoint's own validation says so


def locked_results(user, ResultModel, tenant, entries):
    """
    The indexes of `entries` that `user` may not save because the subject
    result, or the report card it goes on, is published. Each entry is
    (student id, subject id, exam session id); a class costs two queries.
    """
    if is_results_admin(user):
        return set()
    wanted = {i: ids for i, e in enumerate(entries) if (ids := _ids(*e)) and ids[0] and ids[2]}
    if not wanted:
        return set()
    ReportModel = ResultModel._meta.get_field("term_report").related_model
    published = {
        "tenant": tenant, "status": "PUBLISHED",
        "student_id__in": {v[0] for v in wanted.values()},
        "exam_session_id__in": {v[2] for v in wanted.values()},
    }
    reports = set(ReportModel.objects.filter(**published)
                  .order_by().values_list("student_id", "exam_session_id"))
    results = set(ResultModel.objects.filter(**published)
                  .order_by().values_list("student_id", "subject_id", "exam_session_id"))
    return {i for i, v in wanted.items() if (v[0], v[2]) in reports or v in results}


class PublishedLockMixin:
    """
    Refuses a teacher's change to a published record before the endpoint runs,
    so every way of changing one gives the same 403 and message.
    """

    LOCKED_ACTIONS = ("update", "partial_update", "destroy", "compute", "calculate_metrics")

    def initial(self, request, *args, **kwargs):
        super().initial(request, *args, **kwargs)
        if is_results_admin(request.user):
            return
        action = getattr(self, "action", None)
        if action == "create" or action in self.LOCKED_ACTIONS:
            record = None if action == "create" else self.get_object()
            if self.is_locked(request, record):
                raise PermissionDenied(LOCKED)

    def is_locked(self, request, record):
        """`record` is None when creating."""
        return record is not None and is_locked_for(request.user, record)


class ResultLockMixin(PublishedLockMixin):
    """For subject results: also locked by the report card they are on."""

    LOCKED_ACTIONS = ("update", "partial_update", "destroy", "component_scores")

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
