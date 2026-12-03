"""
Repair one school's results for a term before its reports are printed.

    python manage.py repair_term_results --tenant <slug>              # report only
    python manage.py repair_term_results --tenant <slug> --apply      # make the changes
    python manage.py repair_term_results --tenant <slug> --exam-session <id> --apply

Without --exam-session it works on every exam session of the school's
current academic session. It:

1. Finds results recorded under a level the pupil is not in -- e.g. an SS1
   pupil with Junior Secondary scores, which gave them a second, Junior
   Secondary term report. With --apply a result is deleted when the pupil
   has the same subject under their own level too; one found nowhere else
   is kept and listed for a teacher to re-enter. Any term report under the
   wrong level with no subject results left is deleted.
2. Gives each result a 0 for every active component of its level that has
   no score, so a component a teacher left blank prints as 0 instead of an
   empty column.
3. Re-totals every term report and recalculates subject and class positions,
   so reports stop carrying figures from scores that were since deleted.

Without --apply it only reads: it writes nothing and prints what it would do.

It is meant to run from a developer's machine against the production
database, where every query is a slow round trip and a long-open
transaction can be cut off. So it reads in batches, and --apply commits in
small steps (deletes in chunks, then one class at a time). Every step only
does what is still left to do, so after an interruption run it again.
"""

from collections import Counter, defaultdict

from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.db.models import Count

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
    StudentResult,
    fill_missing_component_scores,
)
from result.signals import _sync_to_student_result, quiet_result_deletes
from tenants.models import Tenant

LEVELS = (
    ("NURSERY", NurseryResult, NurseryTermReport),
    ("PRIMARY", PrimaryResult, PrimaryTermReport),
    ("JUNIOR_SECONDARY", JuniorSecondaryResult, JuniorSecondaryTermReport),
    ("SENIOR_SECONDARY", SeniorSecondaryResult, SeniorSecondaryTermReport),
)
RESULT_MODELS = {level: ResultModel for level, ResultModel, _ in LEVELS}
APPROVED_OR_PUBLISHED = ("APPROVED", "PUBLISHED")
ALL_STATUSES = ("DRAFT",) + APPROVED_OR_PUBLISHED
DELETE_CHUNK = 20


def _key(result):
    return (result.student_id, result.exam_session_id, result.subject_id)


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

        self.apply = opts["apply"]
        self.stdout.write(f"{tenant.name}: {', '.join(str(s) for s in sessions)}")
        self.stdout.write("APPLYING CHANGES" if self.apply else "Dry run: nothing will be saved")

        for level, ResultModel, ReportModel in LEVELS:
            self._repair_level(tenant, sessions, level, ResultModel, ReportModel)

        if self.apply:
            self.stdout.write(self.style.SUCCESS("\nDone."))
        else:
            self.stdout.write(self.style.WARNING(
                "\nDry run: nothing was saved. Re-run with --apply to make these changes."))

    def _repair_level(self, tenant, sessions, level, ResultModel, ReportModel):
        results = ResultModel.objects.filter(tenant=tenant, exam_session__in=sessions)
        reports = ReportModel.objects.filter(tenant=tenant, exam_session__in=sessions)
        if not (results.exists() or reports.exists()):
            return
        self.stdout.write(f"\n== {level.replace('_', ' ').title()} ==")

        # 1. Results under the wrong level. A copy is deleted only when the
        #    pupil has the same subject under their own level too; a sole
        #    copy is kept and listed, so no score is lost. A teacher
        #    re-enters it under the right class, then it can go.
        wrong = [
            r for r in results.select_related(
                "student__user", "student__student_class__education_level", "subject")
            if r.student.education_level and r.student.education_level != level
        ]
        duplicates = []
        if wrong:
            twins = self._twins(tenant, wrong)
            duplicates = [r for r in wrong if _key(r) in twins]
            sole = [r for r in wrong if _key(r) not in twins]
            self.stdout.write(f"  {len(wrong)} result(s) belong to pupils of another level:")
            by_class = Counter(
                (str(r.student.student_class), r.subject.name if r.subject else "?") for r in duplicates)
            for (cls, subject), n in sorted(by_class.items()):
                self.stdout.write(f"    {cls:<20} {subject:<30} {n}  (also under the pupil's own level)")
            if self.apply:
                for i in range(0, len(duplicates), DELETE_CHUNK):
                    chunk = duplicates[i:i + DELETE_CHUNK]
                    with transaction.atomic(), quiet_result_deletes():
                        ResultModel.objects.filter(pk__in=[r.pk for r in chunk]).delete()
                        self._resync_student_results(chunk, twins)
                self.stdout.write(f"  -> deleted the {len(duplicates)} duplicated by the pupil's own level")
            else:
                self.stdout.write(f"  -> would delete the {len(duplicates)} duplicated by the pupil's own level")
            if sole:
                self.stdout.write(self.style.WARNING(
                    f"  KEPT {len(sole)} score(s) found nowhere else. Re-enter each under the "
                    "pupil's own class, then run this again to remove these copies:"))
                for r in sole:
                    self.stdout.write(
                        f"    {r.student.full_name:<30} {str(r.student.student_class):<12} "
                        f"{r.subject.name if r.subject else '?':<25} total {r.total_score} ({r.status})")

        # Reports under a level their pupil is not in, with no subjects left
        # (just emptied above, or by an earlier delete), are removed: each was
        # a second report card for that pupil. A dry run deleted nothing, so
        # it counts the duplicates it would have deleted.
        pending = Counter() if self.apply else Counter(r.term_report_id for r in duplicates)
        empty_wrong = [
            rep.pk for rep in reports
            .select_related("student__student_class__education_level")
            .annotate(n_results=Count("subject_results"))
            if rep.student.education_level and rep.student.education_level != level
            and rep.n_results - pending[rep.pk] == 0
        ]
        if empty_wrong:
            if self.apply:
                with transaction.atomic():
                    ReportModel.objects.filter(pk__in=empty_wrong).delete()
                self.stdout.write(f"  removed {len(empty_wrong)} empty term report(s) under the wrong level")
            else:
                self.stdout.write(f"  would remove {len(empty_wrong)} empty term report(s) under the wrong level")

        # 2. Blank components get 0.
        gone = {r.pk for r in duplicates}
        with_scores = [
            pk for pk in results.filter(component_scores__isnull=False)
            .values_list("pk", flat=True).distinct()
            if pk not in gone
        ]
        with transaction.atomic():
            filled = fill_missing_component_scores(ResultModel, with_scores, dry_run=not self.apply)
            if filled and self.apply and level == "NURSERY":
                ResultModel._bulk_recalculate_scores(results)
        self.stdout.write(f"  {filled} blank component score(s) {'set' if self.apply else 'would be set'} to 0")

        # 3. Re-total reports, then re-rank subjects and classes, one class
        #    per transaction.
        report_classes = set(reports.values_list("student__student_class_id", flat=True))
        groups = defaultdict(set)
        for exam_session_id, subject_id, class_id in results.order_by().values_list(
                "exam_session_id", "subject_id", "student__student_class_id").distinct():
            groups[class_id].add((exam_session_id, subject_id))
        classes = report_classes | set(groups)
        n_groups = sum(len(g) for c, g in groups.items() if c)
        if not self.apply:
            self.stdout.write(f"  would re-total {reports.count()} term report(s) in {len(classes)} "
                              f"class(es) and re-rank {n_groups} subject group(s)")
            return
        for class_id in classes:
            with transaction.atomic():
                class_reports = reports.filter(student__student_class_id=class_id)
                if level == "NURSERY":
                    for report in class_reports:
                        report.calculate_metrics()
                else:
                    ReportModel.bulk_calculate_metrics(class_reports)
                if class_id is None:
                    continue
                for exam_session_id, subject_id in groups.get(class_id, ()):
                    ResultModel.bulk_recalculate_positions(results.filter(
                        exam_session_id=exam_session_id, subject_id=subject_id,
                        student__student_class_id=class_id, status__in=APPROVED_OR_PUBLISHED))
                for exam_session in sessions:
                    ReportModel.bulk_recalculate_positions(
                        exam_session=exam_session.pk, student_class=class_id, statuses=ALL_STATUSES)
        self.stdout.write(f"  re-totalled {reports.count()} term report(s) in {len(classes)} "
                          f"class(es), re-ranked {n_groups} subject group(s)")

    def _twins(self, tenant, wrong):
        """The same subject and term under each pupil's own level, by _key."""
        twins = {}
        by_level = defaultdict(list)
        for r in wrong:
            by_level[r.student.education_level].append(r)
        for own_level, rs in by_level.items():
            Model = RESULT_MODELS.get(own_level)
            if Model is None:
                continue
            wanted = {_key(r) for r in rs}
            for twin in Model.objects.filter(
                    tenant=tenant,
                    student_id__in={r.student_id for r in rs},
                    exam_session_id__in={r.exam_session_id for r in rs},
                    subject_id__in={r.subject_id for r in rs},
            ).select_related("student", "subject", "exam_session"):
                if _key(twin) in wanted:
                    twins.setdefault(_key(twin), twin)
        return twins

    def _resync_student_results(self, deleted, twins):
        """
        StudentResult (dashboards, parents) has one row per pupil, subject
        and term, whatever the level, and the delete handlers were kept
        quiet. Point each row at the copy that stays, or drop it when that
        copy is not approved yet.
        """
        for r in deleted:
            twin = twins[_key(r)]
            if twin.status in APPROVED_OR_PUBLISHED:
                _sync_to_student_result(twin)
            else:
                StudentResult.objects.filter(
                    tenant_id=r.tenant_id, student_id=r.student_id,
                    subject_id=r.subject_id, exam_session_id=r.exam_session_id,
                ).delete()
