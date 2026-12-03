"""
Repair one school's results for a term before its reports are printed.

    python manage.py repair_term_results --tenant <slug>              # report only
    python manage.py repair_term_results --tenant <slug> --apply      # make the changes
    python manage.py repair_term_results --tenant <slug> --exam-session <id> --apply

Without --exam-session it works on every exam session of the school's
current academic session. It:

1. Finds results recorded under a level the pupil is not in -- e.g. an SS1
   pupil with Junior Secondary scores, which gave them a second, Junior
   Secondary term report. With --apply those results are deleted, and so is
   any term report of that level left with no subject results.
2. Gives each result a 0 for every active component of its level that has
   no score, so a component a teacher left blank prints as 0 instead of an
   empty column.
3. Re-totals every term report and recalculates subject and class positions,
   so reports stop carrying figures from scores that were since deleted.

Only steps 1 and 2 write anything that was not derived; without --apply the
command changes nothing and prints what it would do.
"""

from collections import Counter

from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from academics.models import AcademicSession
from result.models import (
    ExamSession,
    JuniorSecondaryResult,
    JuniorSecondaryTermReport,
    NurseryResult,
    NurseryTermReport,
    PrimaryResult,
    PrimaryTermReport,
    SeniorSecondaryResult,
    SeniorSecondaryTermReport,
    fill_missing_component_scores,
)
from tenants.models import Tenant

LEVELS = (
    ("NURSERY", NurseryResult, NurseryTermReport),
    ("PRIMARY", PrimaryResult, PrimaryTermReport),
    ("JUNIOR_SECONDARY", JuniorSecondaryResult, JuniorSecondaryTermReport),
    ("SENIOR_SECONDARY", SeniorSecondaryResult, SeniorSecondaryTermReport),
)
APPROVED_OR_PUBLISHED = ("APPROVED", "PUBLISHED")


class _DryRun(Exception):
    pass


class Command(BaseCommand):
    help = "Repair a school's term results: wrong-level results, blank components, stale totals."

    def add_arguments(self, parser):
        parser.add_argument("--tenant", required=True, help="School slug")
        parser.add_argument("--exam-session", type=int, action="append",
                            help="Exam session id (repeatable). Default: the current session's.")
        parser.add_argument("--apply", action="store_true",
                            help="Make the changes. Without it nothing is written.")

    def handle(self, *args, **opts):
        try:
            tenant = Tenant.objects.get(slug=opts["tenant"])
        except Tenant.DoesNotExist:
            raise CommandError(f"No school with slug {opts['tenant']!r}")

        sessions = ExamSession.objects.filter(tenant=tenant)
        if opts["exam_session"]:
            sessions = sessions.filter(pk__in=opts["exam_session"])
        else:
            current = AcademicSession.objects.filter(tenant=tenant, is_current=True).first()
            if current is None:
                raise CommandError("The school has no current academic session; pass --exam-session.")
            sessions = sessions.filter(academic_session=current)
        sessions = list(sessions)
        if not sessions:
            raise CommandError("No exam sessions matched.")

        apply = opts["apply"]
        self.stdout.write(f"{tenant.name}: {', '.join(str(s) for s in sessions)}")
        self.stdout.write("APPLYING CHANGES" if apply else "Dry run: nothing will be saved")

        try:
            with transaction.atomic():
                for level, ResultModel, ReportModel in LEVELS:
                    self._repair_level(tenant, sessions, level, ResultModel, ReportModel)
                if not apply:
                    raise _DryRun
        except _DryRun:
            self.stdout.write(self.style.WARNING("Dry run rolled back. Re-run with --apply to keep it."))
            return
        self.stdout.write(self.style.SUCCESS("Done."))

    def _repair_level(self, tenant, sessions, level, ResultModel, ReportModel):
        results = ResultModel.objects.filter(tenant=tenant, exam_session__in=sessions)
        if not results.exists():
            return
        self.stdout.write(f"\n== {level.replace('_', ' ').title()} ==")

        # 1. Results under the wrong level.
        wrong = [
            r for r in results.select_related(
                "student__user", "student__student_class__education_level", "subject")
            if r.student.education_level and r.student.education_level != level
        ]
        if wrong:
            by_class = Counter(
                (str(r.student.student_class), r.subject.name if r.subject else "?") for r in wrong)
            self.stdout.write(f"  {len(wrong)} result(s) belong to pupils of another level:")
            for (cls, subject), n in sorted(by_class.items()):
                self.stdout.write(f"    {cls:<20} {subject:<30} {n}")
            pairs = {(r.student_id, r.exam_session_id) for r in wrong}
            ResultModel.objects.filter(pk__in=[r.pk for r in wrong]).delete()
            emptied = [
                rep.pk for rep in ReportModel.objects.filter(
                    tenant=tenant, exam_session__in=sessions,
                    student_id__in={s for s, _ in pairs})
                if (rep.student_id, rep.exam_session_id) in pairs and not rep.subject_results.exists()
            ]
            ReportModel.objects.filter(pk__in=emptied).delete()
            self.stdout.write(f"  -> deleted them and {len(emptied)} term report(s) left empty")

        # 2. Blank components get 0.
        with_scores = results.filter(component_scores__isnull=False).values_list("pk", flat=True).distinct()
        filled = fill_missing_component_scores(ResultModel, list(with_scores))
        self.stdout.write(f"  {filled} blank component score(s) set to 0")
        if filled and level == "NURSERY":
            ResultModel._bulk_recalculate_scores(results)

        # 3. Re-total reports, then re-rank subjects and classes.
        reports = ReportModel.objects.filter(tenant=tenant, exam_session__in=sessions)
        for report in reports:
            report.calculate_metrics()
        groups = set(results.order_by().values_list(
            "exam_session_id", "subject_id", "student__student_class_id"))
        for exam_session_id, subject_id, class_id in groups:
            if class_id:
                ResultModel.bulk_recalculate_positions(results.filter(
                    exam_session_id=exam_session_id, subject_id=subject_id,
                    student__student_class_id=class_id, status__in=APPROVED_OR_PUBLISHED))
        for exam_session_id, class_id in {(es, c) for es, _, c in groups if c}:
            ReportModel.bulk_recalculate_positions(
                exam_session=exam_session_id, student_class=class_id,
                statuses=("DRAFT",) + APPROVED_OR_PUBLISHED)
        self.stdout.write(f"  re-totalled {reports.count()} term report(s), "
                          f"re-ranked {len(groups)} subject group(s)")
