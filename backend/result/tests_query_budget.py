"""
The results workflow's database traffic, pinned.

Supabase bills the bytes the database sends to the app. Lists that fetched
each row's pupil, class, term or parent count one query at a time, and a
score save that worked every result out twice, read gigabytes in a results
season. These tests keep the query count of the busiest requests flat as a
class grows, and check the bulk score save still stores what it did.
"""
from decimal import Decimal

from django.db import connection
from django.test.utils import CaptureQueriesContext

from academics.models import EducationLevel
from classroom.models import Classroom, ClassroomTeacherAssignment, Section, StudentEnrollment
from teacher.models import Teacher

from .models import (
    AssessmentComponent, ComponentScore, Grade, PrimaryResult, PrimaryTermReport,
)
from . import tests_section_ranking as ranking


class ResultsQueryBudgetTest(ranking.SectionRankingTest):
    # The fixture's own tests run in tests_section_ranking.
    test_whole_class_by_default = None
    test_within_section_when_switched_on = None
    test_subject_position_and_highest_lowest_follow_the_section = None
    test_published_term_keeps_its_positions_when_the_switch_changes = None
    test_printed_report_counts_the_section = None
    test_school_switches_it_on_from_settings = None

    def setUp(self):
        super().setUp()
        level = EducationLevel.objects.get(tenant=self.tenant, code="pri")
        self.ca = AssessmentComponent.objects.create(
            tenant=self.tenant, education_level=level, name="CA", code="ca",
            component_type="CA", max_score=Decimal("40"))
        self.exam = AssessmentComponent.objects.create(
            tenant=self.tenant, education_level=level, name="Exam", code="ex",
            component_type="EXAM", max_score=Decimal("60"), contributes_to_ca=False)
        for letter, lo, hi, remark in (("A", 70, 100, "Excellent"), ("B", 50, 69.99, "Good"),
                                       ("F", 0, 49.99, "Fail")):
            Grade.objects.create(grading_system=self.grading, grade=letter, min_score=lo,
                                 max_score=hi, remark=remark, is_passing=letter != "F")
        tuser = ranking.User.objects.create_user(
            username="qb_teacher", email="t@qb.example.com", role="teacher",
            password=None, is_active=True, tenant=self.tenant)
        self.teacher_user = tuser
        self.teacher = Teacher.objects.create(user=tuser, tenant=self.tenant, employee_id="QB1")
        self.admin = ranking.User.objects.create_user(
            username="qb_admin", email="a@qb.example.com", role="admin",
            password=None, is_active=True, tenant=self.tenant)
        self.room = Classroom.objects.create(
            tenant=self.tenant, name="P3 Gold", section=Section.objects.get(
                class_grade=self.p3, name="Gold"),
            academic_session=self.first_term.academic_session, term=self.first_term.term)
        ClassroomTeacherAssignment.objects.create(
            tenant=self.tenant, classroom=self.room, subject=self.maths,
            teacher=self.teacher, is_active=True)
        self.headers = dict(HTTP_X_TENANT_SLUG=self.tenant.slug)

    def add_pupils(self, count, prefix):
        gold = Section.objects.get(class_grade=self.p3, name="Gold")
        pupils = []
        for i in range(count):
            p = self.pupil(f"{prefix}{i}", gold)
            StudentEnrollment.objects.create(
                tenant=self.tenant, student=p, classroom=self.room, is_active=True)
            pupils.append(p)
        return pupils

    def record(self, rows):
        self.client.force_authenticate(user=self.teacher_user)
        with CaptureQueriesContext(connection) as q:
            r = self.client.post(
                "/api/results/primary/results/bulk-record-scores/", {"results": rows},
                format="json", **self.headers)
        self.assertEqual(r.status_code, 200, r.content)
        return len(q.captured_queries)

    def rows(self, pupils, ca, exam=None, remark=None):
        out = []
        for p in pupils:
            scores = [{"component_id": self.ca.pk, "score": ca}]
            if exam is not None:
                scores.append({"component_id": self.exam.pk, "score": exam})
            row = {"student": p.pk, "subject": self.maths.pk,
                   "exam_session": self.first_term.pk, "scores": scores}
            if remark is not None:
                row["teacher_remark"] = remark
            out.append(row)
        return out

    def get_count(self, user, url, params=None):
        self.client.force_authenticate(user=user)
        with CaptureQueriesContext(connection) as q:
            r = self.client.get(url, params or {}, **self.headers)
        self.assertEqual(r.status_code, 200, r.content[:300])
        return len(q.captured_queries)

    # ── the bulk score save ──────────────────────────────────────────────

    def test_bulk_save_stores_scores_grades_remarks_and_report_totals(self):
        typed, auto = self.add_pupils(2, "qs")
        self.record(self.rows([typed], 30, 50, remark="Works hard")
                    + self.rows([auto], 30, 50))
        for pupil, remark in ((typed, "Works hard"), (auto, "Excellent")):
            r = PrimaryResult.objects.get(student=pupil, subject=self.maths)
            self.assertEqual((r.ca_total, r.total_score, r.grade, r.teacher_remark),
                             (Decimal(30), Decimal(80), "A", remark))
            self.assertEqual(r.percentage, Decimal("80.00"))
            self.assertTrue(r.is_passed)
            report = PrimaryTermReport.objects.get(student=pupil, exam_session=self.first_term)
            self.assertEqual(r.term_report_id, report.pk)
            self.assertEqual(report.total_score, Decimal(80))
            self.assertEqual(report.overall_grade, "A")

        # Only the CA again: the saved exam score still counts, the grade and
        # the automatic remark follow it down, the typed remark stays.
        self.record(self.rows([typed, auto], 10))
        for pupil, remark in ((typed, "Works hard"), (auto, "Good")):
            r = PrimaryResult.objects.get(student=pupil, subject=self.maths)
            self.assertEqual((r.ca_total, r.total_score, r.grade, r.teacher_remark),
                             (Decimal(10), Decimal(60), "B", remark))
            self.assertEqual(
                sorted(ComponentScore.objects.filter(
                    primary_result=r, component__in=(self.ca, self.exam)
                ).values_list("score", flat=True)),
                [Decimal(10), Decimal(50)])
            report = PrimaryTermReport.objects.get(student=pupil, exam_session=self.first_term)
            self.assertEqual(report.total_score, Decimal(60))

    def test_a_blank_component_is_filled_with_zero(self):
        (pupil,) = self.add_pupils(1, "qz")
        self.record(self.rows([pupil], 25))
        r = PrimaryResult.objects.get(student=pupil, subject=self.maths)
        self.assertEqual(
            # (The level's own default components are filled with 0 too.)
            dict(ComponentScore.objects.filter(
                primary_result=r, component__in=(self.ca, self.exam)
            ).values_list("component_id", "score")),
            {self.ca.pk: Decimal(25), self.exam.pk: Decimal(0)})
        self.assertEqual((r.total_score, r.grade, r.teacher_remark), (Decimal(25), "F", "Fail"))

    def test_bulk_save_queries_stay_flat_as_the_class_grows(self):
        small, large = self.add_pupils(3, "qa"), self.add_pupils(15, "qb")
        # First saves create the rows; later saves update them.
        self.record(self.rows(small, 20, 40))
        self.record(self.rows(large, 20, 40))
        few = self.record(self.rows(small, 25, 45))
        many = self.record(self.rows(large, 25, 45))
        # One UPDATE and the student-result copy check per pupil; the rest is
        # per request. It was ~35 queries a pupil.
        self.assertLessEqual((many - few) / 12, 3, (few, many))

    # ── the lists the results screens load ───────────────────────────────

    def _results(self, pupils, status="APPROVED"):
        reports = {p.pk: PrimaryTermReport.objects.create(
            tenant=self.tenant, student=p, exam_session=self.first_term, status=status)
            for p in pupils}
        for p in pupils:
            PrimaryResult.objects.create(
                tenant=self.tenant, student=p, subject=self.maths, exam_session=self.first_term,
                term_report=reports[p.pk], grading_system=self.grading, status=status,
                total_score=Decimal(70))

    def assert_flat(self, user, url, params=None):
        self._results(self.add_pupils(3, "la"))
        few = self.get_count(user, url, params)
        self._results(self.add_pupils(12, "lb"))
        many = self.get_count(user, url, params)
        self.assertLessEqual(many - few, 2, f"{url}: {few} -> {many} queries for 12 more pupils")

    def test_student_results_list(self):
        self.assert_flat(self.admin, "/api/results/student-results/")

    def test_term_reports_list(self):
        self.assert_flat(self.admin, "/api/results/primary/term-reports/", {"page_size": 100})

    def test_term_reports_summary_list(self):
        self.assert_flat(self.admin, "/api/results/primary/term-reports/",
                         {"page_size": 100, "summary": 1})

    def test_subject_results_list(self):
        self.assert_flat(self.admin, "/api/results/subject-results/", {"page_size": 200})

    def test_students_list(self):
        self.assert_flat(self.admin, "/api/students/students/")

    def test_classrooms_list(self):
        self.assert_flat(self.admin, "/api/classrooms/classrooms/")

    def test_class_enrolments_list(self):
        self.assert_flat(self.admin, "/api/classrooms/student-enrollments/")

    def test_admin_dashboard(self):
        self.assert_flat(self.admin, "/api/dashboard/admin/optimized/")
