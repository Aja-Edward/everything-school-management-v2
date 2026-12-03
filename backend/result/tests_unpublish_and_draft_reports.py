"""
Correcting results after approval, and draft reports that add up.

A teacher at a school recorded Agricultural Science for Primary by mistake;
the admin had already approved and published it, so the teacher could no
longer delete it and the admin page had no way to undo or delete it.

While teachers were still recording, printed draft reports disagreed with
themselves: every draft subject printed "1st", MAX/MIN counted only approved
scores, totals kept scores that had since been deleted, and a component left
blank printed as an empty column.
"""
from decimal import Decimal

from .models import (
    AssessmentComponent, ComponentScore, PrimaryResult, PrimaryTermReport,
)
from academics.models import EducationLevel
from classroom.models import Class
from students.models import Student
from subject.models import Subject
from .report_generation import PrimaryReportGenerator
from . import tests_section_ranking as ranking

User = ranking.User

RESULTS = "/api/results/primary/results/"
REPORTS = "/api/results/primary/term-reports/"


class DraftReportTestBase(ranking.SectionRankingTest):
    # Only the fixture is shared; SectionRankingTest's own tests run there.
    test_whole_class_by_default = None
    test_within_section_when_switched_on = None
    test_subject_position_and_highest_lowest_follow_the_section = None
    test_published_term_keeps_its_positions_when_the_switch_changes = None
    test_printed_report_counts_the_section = None
    test_school_switches_it_on_from_settings = None

    def setUp(self):
        super().setUp()
        self.agric = Subject.objects.create(tenant=self.tenant, name="Agricultural Science", code="AGR")
        self.admin = User.objects.create_user(
            username="fix_admin", email="admin@fix.example.com", role="admin",
            password=None, is_active=True, tenant=self.tenant)
        self.teacher = User.objects.create_user(
            username="fix_teacher", email="teacher@fix.example.com", role="teacher",
            password=None, is_active=True, tenant=self.tenant)

    def result(self, name, subject, status="DRAFT", score=None):
        pupil = self.pupils[name]
        report, _ = PrimaryTermReport.objects.get_or_create(
            tenant=self.tenant, student=pupil, exam_session=self.first_term,
            defaults={"status": status})
        r = PrimaryResult.objects.create(
            tenant=self.tenant, student=pupil, subject=subject, exam_session=self.first_term,
            grading_system=self.grading, status=status, term_report=report)
        score = self.scores[name] if score is None else score
        # save() works scores out from component scores; set them directly.
        PrimaryResult.objects.filter(pk=r.pk).update(
            percentage=Decimal(score), total_score=Decimal(score))
        return r

    def post(self, url, data, user=None):
        self.client.force_authenticate(user=user or self.admin)
        return self.client.post(url, data, format="json", HTTP_X_TENANT_SLUG=self.tenant.slug)


class UnpublishTest(DraftReportTestBase):
    def publish_agric(self):
        ids = [str(self.result(n, self.agric, status="PUBLISHED").pk) for n in self.pupils]
        PrimaryTermReport.objects.update(status="PUBLISHED", is_published=True)
        return ids

    def test_admin_returns_published_results_to_draft_and_the_teacher_can_delete_them(self):
        ids = self.publish_agric()

        response = self.post(RESULTS + "bulk-unpublish/", {"result_ids": ids})

        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(response.json()["unpublished_count"], 5)
        self.assertEqual(set(PrimaryResult.objects.values_list("status", flat=True)), {"DRAFT"})
        # Their reports go back to draft too, out of parents' sight.
        self.assertEqual(
            set(PrimaryTermReport.objects.values_list("status", "is_published")), {("DRAFT", False)})
        self.assertTrue(PrimaryResult.objects.first().can_delete(self.teacher))

    def test_a_teacher_cannot_unpublish(self):
        ids = self.publish_agric()

        response = self.post(RESULTS + "bulk-unpublish/", {"result_ids": ids}, user=self.teacher)

        self.assertEqual(response.status_code, 403)
        self.assertEqual(set(PrimaryResult.objects.values_list("status", flat=True)), {"PUBLISHED"})

    def test_returning_a_term_report_to_draft_returns_its_subject_results(self):
        self.publish_agric()
        report = PrimaryTermReport.objects.get(student=self.pupils["ade"])

        response = self.post(f"{REPORTS}{report.pk}/unpublish/", {})

        self.assertEqual(response.status_code, 200, response.content)
        report.refresh_from_db()
        self.assertEqual((report.status, report.is_published), ("DRAFT", False))
        self.assertEqual(report.subject_results.get().status, "DRAFT")
        # The other pupils' reports are untouched.
        self.assertEqual(PrimaryTermReport.objects.filter(status="PUBLISHED").count(), 4)

    def test_admin_deletes_published_results_and_the_reports_are_retotalled(self):
        maths = {n: self.result(n, self.maths, status="PUBLISHED") for n in self.pupils}
        agric = [str(self.result(n, self.agric, status="PUBLISHED", score=10).pk) for n in self.pupils]
        PrimaryTermReport.objects.update(status="PUBLISHED")
        for report in PrimaryTermReport.objects.all():
            report.calculate_metrics()
        ade = PrimaryTermReport.objects.get(student=self.pupils["ade"])
        self.assertEqual(ade.average_score, Decimal("50.00"))  # (90 + 10) / 2

        response = self.post(RESULTS + "bulk-delete/", {"result_ids": agric})

        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(response.json()["deleted_count"], 5)
        self.assertFalse(PrimaryResult.objects.filter(subject=self.agric).exists())
        ade.refresh_from_db()
        self.assertEqual(ade.average_score, Decimal("90.00"))
        self.assertEqual(ade.class_position, 1)
        self.assertEqual(PrimaryResult.objects.get(pk=maths["ebun"].pk).status, "PUBLISHED")


class DraftReportFiguresTest(DraftReportTestBase):
    def test_a_draft_report_counts_draft_results(self):
        self.result("ade", self.maths)
        report = PrimaryTermReport.objects.get(student=self.pupils["ade"])

        report.calculate_metrics()

        self.assertEqual(report.average_score, Decimal("90.00"))

    def test_an_approved_report_counts_only_approved_results(self):
        self.result("ade", self.maths, status="APPROVED")
        self.result("ade", self.agric, status="DRAFT", score=10)
        report = PrimaryTermReport.objects.get(student=self.pupils["ade"])

        report.calculate_metrics()

        self.assertEqual(report.average_score, Decimal("90.00"))

    def test_totals_are_cleared_when_every_result_is_gone(self):
        r = self.result("ade", self.maths)
        report = PrimaryTermReport.objects.get(student=self.pupils["ade"])
        report.calculate_metrics()
        r.delete()

        report.calculate_metrics()

        self.assertEqual((report.average_score, report.total_score, report.overall_grade),
                         (Decimal(0), Decimal(0), ""))

    def test_draft_subject_positions_rank_the_whole_class(self):
        for name in self.pupils:
            self.result(name, self.maths)
        generator = PrimaryReportGenerator()
        statuses = ("DRAFT", "APPROVED", "PUBLISHED")

        positions = {
            name: generator.get_subject_position_map(
                PrimaryResult, self.first_term, pupil, self.p3, statuses=statuses)[self.maths.id]
            for name, pupil in self.pupils.items()
        }
        max_min = generator.get_subject_min_max_map(
            PrimaryResult, self.first_term, self.p3, self.pupils["ade"], statuses=statuses)

        # Each pupil used to be ranked against their own row only: all 1st.
        self.assertEqual(positions, {"ade": 1, "dayo": 2, "bisi": 3, "chidi": 4, "ebun": 5})
        self.assertEqual(max_min[self.maths.id], (90.0, 60.0))

    def test_attendance_takes_opened_and_present_from_the_same_place(self):
        generator = PrimaryReportGenerator()

        attendance = generator.resolve_attendance(
            self.pupils["ade"], self.first_term, manual_opened=60, manual_present=55)

        # No register entries: both typed figures, not the calendar's count.
        self.assertEqual(
            (attendance["times_opened"], attendance["times_present"], attendance["times_absent"]),
            (60, 55, 5))


class RecordingScoresTest(DraftReportTestBase):
    def setUp(self):
        super().setUp()
        level = EducationLevel.objects.get(tenant=self.tenant, code="pri")
        # A new school is seeded with default components; use our own three.
        AssessmentComponent.objects.filter(tenant=self.tenant).update(is_active=False)
        self.ca1, self.ca2, self.exam = (
            AssessmentComponent.objects.create(
                tenant=self.tenant, education_level=level, name=name, code=code,
                max_score=Decimal(max_score), display_order=i,
                contributes_to_ca=code != "exam")
            for i, (name, code, max_score) in enumerate(
                [("CA 1", "ca1", 20), ("CA 2", "ca2", 20), ("Exam", "exam", 60)])
        )

    def record(self, pupil, scores):
        return self.post(RESULTS + "bulk-record-scores/", {"results": [{
            "student": str(pupil.pk), "subject": self.maths.id,
            "exam_session": str(self.first_term.pk), "grading_system": self.grading.id,
            "scores": [{"component_id": c.id, "score": s} for c, s in scores],
        }]})

    def scores_of(self, pupil):
        return {
            cs.component.code: cs.score
            for cs in ComponentScore.objects.filter(primary_result__student=pupil).select_related("component")
        }

    def test_components_left_blank_get_zero_and_can_be_filled_in_later(self):
        response = self.record(self.pupils["ade"], [(self.ca1, 15), (self.exam, 50)])
        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(self.scores_of(self.pupils["ade"]),
                         {"ca1": Decimal("15.00"), "ca2": Decimal("0.00"), "exam": Decimal("50.00")})

        self.record(self.pupils["ade"], [(self.ca2, 12)])

        self.assertEqual(self.scores_of(self.pupils["ade"]),
                         {"ca1": Decimal("15.00"), "ca2": Decimal("12.00"), "exam": Decimal("50.00")})
        self.assertEqual(PrimaryResult.objects.get(student=self.pupils["ade"]).total_score, Decimal("77.00"))

    def test_scores_for_a_pupil_of_another_level_are_refused(self):
        jss_level, _ = EducationLevel.objects.update_or_create(
            tenant=self.tenant, code="jss", defaults={"name": "Junior Secondary", "level_type": "JUNIOR_SECONDARY"})
        jss1 = Class.objects.create(
            tenant=self.tenant, name="JSS 1", code="JSS1", education_level=jss_level, grade_number=7, order=7)
        Student.objects.filter(pk=self.pupils["ade"].pk).update(student_class=jss1)

        response = self.record(self.pupils["ade"], [(self.ca1, 15)])

        self.assertEqual(response.status_code, 400, response.content)
        self.assertIn("JSS 1", str(response.content))
        self.assertFalse(PrimaryResult.objects.exists())
