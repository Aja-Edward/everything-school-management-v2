"""
repair_term_results on a school shaped like Kebi's.

Teachers recorded Hausa for JSS pupils under Primary, giving each a second
term report. Most of those pupils also had Hausa under Junior Secondary, but
a few did not: deleting every wrong-level score would have lost those. And
reports left empty by an earlier delete were never removed.
"""
from decimal import Decimal
from io import StringIO

from django.core.management import call_command

from academics.models import EducationLevel
from classroom.models import Class
from students.models import Student
from subject.models import Subject

from .models import (
    JuniorSecondaryResult, JuniorSecondaryTermReport, PrimaryResult, PrimaryTermReport,
    StudentResult,
)
from . import tests_section_ranking as ranking


class RepairTermResultsTest(ranking.SectionRankingTest):
    # Only the fixture is shared; SectionRankingTest's own tests run there.
    test_whole_class_by_default = None
    test_within_section_when_switched_on = None
    test_subject_position_and_highest_lowest_follow_the_section = None
    test_published_term_keeps_its_positions_when_the_switch_changes = None
    test_printed_report_counts_the_section = None
    test_school_switches_it_on_from_settings = None

    def setUp(self):
        super().setUp()
        jss, _ = EducationLevel.objects.update_or_create(
            tenant=self.tenant, code="jss",
            defaults={"name": "Junior Secondary", "level_type": "JUNIOR_SECONDARY"})
        self.jss1 = Class.objects.create(
            tenant=self.tenant, name="JSS 1", code="JSS1", education_level=jss, grade_number=7, order=7)
        # Ade and Bisi are in JSS 1 now; Chidi stays in Primary 3.
        Student.objects.filter(pk__in=[self.pupils["ade"].pk, self.pupils["bisi"].pk]).update(
            student_class=self.jss1)
        self.hausa = Subject.objects.create(tenant=self.tenant, name="Hausa Language", code="HAU")

    def primary_result(self, name):
        pupil = self.pupils[name]
        report, _ = PrimaryTermReport.objects.get_or_create(
            tenant=self.tenant, student=pupil, exam_session=self.first_term)
        r = PrimaryResult.objects.create(
            tenant=self.tenant, student=pupil, subject=self.hausa, exam_session=self.first_term,
            grading_system=self.grading, status="PUBLISHED", term_report=report)
        PrimaryResult.objects.filter(pk=r.pk).update(total_score=Decimal(40))
        return r

    def run_repair(self, *args):
        out = StringIO()
        call_command("repair_term_results", "--tenant", self.tenant.slug,
                     "--exam-session", str(self.first_term.pk), *args, stdout=out)
        return out.getvalue()

    def kebi_shape(self):
        # Ade: Hausa under Primary AND under Junior Secondary (a duplicate).
        self.primary_result("ade")
        JuniorSecondaryResult.objects.create(
            tenant=self.tenant, student=self.pupils["ade"], subject=self.hausa,
            exam_session=self.first_term, grading_system=self.grading, status="PUBLISHED")
        # Bisi: Hausa only under Primary (the sole copy).
        self.primary_result("bisi")
        # Chidi (Primary): an empty Junior Secondary report left by an earlier delete.
        JuniorSecondaryTermReport.objects.create(
            tenant=self.tenant, student=self.pupils["chidi"], exam_session=self.first_term,
            status="APPROVED")

    def test_duplicates_go_sole_copies_stay_and_empty_reports_are_removed(self):
        self.kebi_shape()

        out = self.run_repair("--apply")

        self.assertFalse(PrimaryResult.objects.filter(student=self.pupils["ade"]).exists())
        self.assertFalse(PrimaryTermReport.objects.filter(student=self.pupils["ade"]).exists())
        self.assertTrue(JuniorSecondaryResult.objects.filter(student=self.pupils["ade"]).exists())
        # Bisi's score is found nowhere else: kept, and named for re-entry.
        self.assertTrue(PrimaryResult.objects.filter(student=self.pupils["bisi"]).exists())
        self.assertIn("KEPT 1", out)
        self.assertIn("Bisi", out)
        self.assertFalse(JuniorSecondaryTermReport.objects.filter(student=self.pupils["chidi"]).exists())

    def test_deleting_the_duplicate_keeps_the_dashboard_copy(self):
        # StudentResult (dashboards, parents) has one row per pupil and
        # subject whatever the level; deleting Ade's Primary copy must not
        # take his Junior Secondary score with it.
        self.kebi_shape()
        jss = JuniorSecondaryResult.objects.get(student=self.pupils["ade"], subject=self.hausa)
        JuniorSecondaryResult.objects.filter(pk=jss.pk).update(total_score=Decimal(55))

        self.run_repair("--apply")

        mirror = StudentResult.objects.get(student=self.pupils["ade"], subject=self.hausa,
                                           exam_session=self.first_term)
        jss.refresh_from_db()
        self.assertEqual(mirror.status, "PUBLISHED")
        self.assertEqual(mirror.ca_score + mirror.exam_score, jss.total_score)

    def test_deleting_the_only_copy_still_removes_the_dashboard_copy(self):
        r = self.primary_result("bisi")
        self.assertTrue(StudentResult.objects.filter(student=self.pupils["bisi"]).exists())
        r.delete()
        self.assertFalse(StudentResult.objects.filter(student=self.pupils["bisi"]).exists())

    def test_a_dry_run_changes_nothing(self):
        self.kebi_shape()
        counts = lambda: (PrimaryResult.objects.count(), PrimaryTermReport.objects.count(),
                          JuniorSecondaryTermReport.objects.count(), StudentResult.objects.count())
        before = counts()

        out = self.run_repair()

        self.assertIn("Dry run", out)
        self.assertEqual(counts(), before)
        # It still says what --apply would do.
        self.assertIn("would delete the 1 duplicated", out)
        self.assertIn("KEPT 1", out)
        # Ade's Primary report would be emptied, and Chidi's JSS one already is.
        self.assertIn("would remove 1 empty term report(s)", out)

    def test_apply_can_be_run_again(self):
        self.kebi_shape()
        self.run_repair("--apply")

        out = self.run_repair("--apply")

        self.assertIn("deleted the 0 duplicated", out)
        self.assertTrue(PrimaryResult.objects.filter(student=self.pupils["bisi"]).exists())
