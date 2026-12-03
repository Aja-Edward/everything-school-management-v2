"""
The admin Term Reports tab lists one session's term at a time.

It sends ?exam_session__academic_session=<id>&exam_session__term=<id>. The
term-report endpoints ignored session filters, so a school with last
session's reports saw them under this term's tab: Kebi's First Term showed
354 reports for 199 pupils.
"""
from datetime import date

from django.contrib.auth import get_user_model

from academics.models import AcademicSession, Term, TermType

from .models import ExamSession, PrimaryResult, PrimaryTermReport
from . import tests_section_ranking as ranking

User = get_user_model()


class TermReportSessionFilterTest(ranking.SectionRankingTest):
    # Only the fixture is shared; SectionRankingTest's own tests run there.
    test_whole_class_by_default = None
    test_within_section_when_switched_on = None
    test_subject_position_and_highest_lowest_follow_the_section = None
    test_published_term_keeps_its_positions_when_the_switch_changes = None
    test_printed_report_counts_the_section = None
    test_school_switches_it_on_from_settings = None

    def setUp(self):
        super().setUp()
        self.admin = User.objects.create_user(
            username="filter_admin", email="filter@rank.example.com", role="admin",
            password=None, is_active=True, tenant=self.tenant)
        last = AcademicSession.objects.create(
            tenant=self.tenant, name="2025/2026", start_date=date(2025, 9, 8),
            end_date=date(2026, 7, 24))
        third = TermType.objects.create(
            tenant=self.tenant, code="THIRD_TERM", name="Third Term", display_order=3)
        term = Term.objects.create(
            tenant=self.tenant, term_type=third, academic_session=last,
            start_date=date(2026, 4, 20), end_date=date(2026, 7, 24))
        self.last_third = ExamSession.objects.create(
            tenant=self.tenant, name="Third Term Exam", exam_type=self.first_term.exam_type,
            academic_session=last, term=term,
            start_date=date(2026, 7, 6), end_date=date(2026, 7, 17))
        self.term_reports(self.first_term)   # 5 this term
        self.term_reports(self.last_third)   # 5 last session

    def count(self, **params):
        self.client.force_authenticate(user=self.admin)
        res = self.client.get("/api/results/primary/term-reports/", {"summary": 1, **params},
                              HTTP_X_TENANT_SLUG=self.tenant.slug)
        self.assertEqual(res.status_code, 200, res.content[:300])
        return res.json()["count"]

    def test_session_and_term_narrow_the_list(self):
        this_session = self.first_term.academic_session_id

        self.assertEqual(self.count(), 10)
        self.assertEqual(self.count(exam_session__academic_session=this_session), 5)
        self.assertEqual(self.count(exam_session__academic_session=this_session,
                                    exam_session__term=self.first_term.term_id), 5)
        self.assertEqual(self.count(exam_session__academic_session=this_session,
                                    exam_session__term=self.second_term.term_id), 0)
        self.assertEqual(self.count(
            exam_session__academic_session=self.last_third.academic_session_id), 5)

    def test_subject_results_take_the_same_session_and_term(self):
        # The Subject Results tab's endpoint, with Maths this term and last
        # session's Third Term. term_name=First alone matched every session.
        for exam_session in (self.first_term, self.last_third):
            for pupil in self.pupils.values():
                PrimaryResult.objects.create(
                    tenant=self.tenant, student=pupil, subject=self.maths,
                    exam_session=exam_session, grading_system=self.grading, status="DRAFT")
        this_session = self.first_term.academic_session_id

        def count(**params):
            self.client.force_authenticate(user=self.admin)
            res = self.client.get("/api/results/subject-results/", params,
                                  HTTP_X_TENANT_SLUG=self.tenant.slug)
            self.assertEqual(res.status_code, 200, res.content[:300])
            return res.json()["count"]

        self.assertEqual(count(), 10)
        self.assertEqual(count(exam_session__academic_session=this_session), 5)
        self.assertEqual(count(exam_session__academic_session=this_session,
                               exam_session__term=self.first_term.term_id), 5)
        self.assertEqual(count(exam_session__term=self.last_third.term_id), 5)
        self.assertEqual(count(exam_session__term="not-a-number"), 10)
