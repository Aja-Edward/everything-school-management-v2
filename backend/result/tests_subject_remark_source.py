"""
The Remark column on term reports: the grading scale's remark or the teacher's.

God's Treasure's JSS and SSS results held each grade's long description
("This is fourt best in school or subject"), which squeezed the score columns.
A school now chooses per level: the remark its grading scale gives the grade
(A+ -> Distinction), or what was saved on the result.
"""
from decimal import Decimal
from unittest import mock

from .models import Grade, PrimaryResult, PrimaryTermReport
from .report_generation import JuniorSecondaryReportGenerator, PrimaryReportGenerator
from . import tests_section_ranking as ranking

LONG = "This is fourt best in school or subject"


class SubjectRemarkSourceTest(ranking.SectionRankingTest):
    test_whole_class_by_default = None
    test_within_section_when_switched_on = None
    test_subject_position_and_highest_lowest_follow_the_section = None
    test_published_term_keeps_its_positions_when_the_switch_changes = None
    test_printed_report_counts_the_section = None
    test_school_switches_it_on_from_settings = None

    def setUp(self):
        super().setUp()
        for letter, low, high, remark, description in [
            ("A+", 80, 100, "Distinction", "Wonderful performance"),
            ("B", 60, 69, "V.Good", "3rd best in the class"),
            ("C", 50, 59, "Merit", LONG),
            ("D", 45, 49, "", "No remark set"),
        ]:
            Grade.objects.create(
                tenant=self.tenant, grading_system=self.grading, grade=letter,
                min_score=Decimal(low), max_score=Decimal(high), remark=remark,
                description=description)
        self.result = self.primary_result("ade", score=55, grade="C", remark=LONG)

    def primary_result(self, name, score, grade, remark):
        result = PrimaryResult.objects.create(
            tenant=self.tenant, student=self.pupils[name], subject=self.maths,
            exam_session=self.first_term, grading_system=self.grading, status="PUBLISHED",
            teacher_remark=remark)
        PrimaryResult.objects.filter(pk=result.pk).update(
            percentage=Decimal(score), total_score=Decimal(score), grade=grade, teacher_remark=remark)
        result.refresh_from_db()
        return result

    def remark(self, result, generator_class=PrimaryReportGenerator):
        return generator_class().subject_remark(result, result.teacher_remark or "")

    def test_teachers_remark_by_default(self):
        self.assertEqual(self.remark(self.result), LONG)

    def test_grading_scale_remark_when_the_level_is_switched(self):
        self.settings.primary_subject_remark_from_grade = True
        self.settings.save()

        self.assertEqual(self.remark(self.result), "Merit")

    def test_each_level_has_its_own_switch(self):
        self.settings.junior_secondary_subject_remark_from_grade = True
        self.settings.save()

        self.assertEqual(self.remark(self.result), LONG)  # Primary still custom
        self.assertEqual(self.remark(self.result, JuniorSecondaryReportGenerator), "Merit")

    def test_grade_without_a_remark_keeps_the_teachers(self):
        self.settings.primary_subject_remark_from_grade = True
        self.settings.save()
        result = self.primary_result("bisi", score=47, grade="D", remark="Can do better")

        self.assertEqual(self.remark(result), "Can do better")

    def test_unknown_letter_falls_back_to_the_score(self):
        self.settings.primary_subject_remark_from_grade = True
        self.settings.save()
        result = self.primary_result("chidi", score=85, grade="", remark="")

        self.assertEqual(self.remark(result), "Distinction")

    def test_printed_report_shows_the_grading_scale_remark(self):
        self.settings.primary_subject_remark_from_grade = True
        self.settings.save()
        report, _ = PrimaryTermReport.objects.get_or_create(
            tenant=self.tenant, student=self.pupils["ade"], exam_session=self.first_term,
            defaults={"average_score": Decimal(55)})
        PrimaryTermReport.objects.filter(pk=report.pk).update(status="PUBLISHED")
        PrimaryResult.objects.filter(pk=self.result.pk).update(term_report=report)
        generator = PrimaryReportGenerator()

        with mock.patch.object(generator, "generate_pdf", side_effect=lambda html, filename: html):
            html = generator.generate_term_report(report.id)

        self.assertIsInstance(html, str, getattr(html, "content", html))
        self.assertIn("Merit", html)
        self.assertNotIn(LONG, html)

    def test_school_switches_it_from_settings(self):
        admin = ranking.User.objects.create_user(
            username="remark_admin", email="remark@rank.example.com", role="admin",
            password=None, is_active=True, tenant=self.tenant)
        self.client.force_authenticate(user=admin)

        response = self.client.patch(
            "/api/tenants/settings/current/",
            {"senior_secondary_subject_remark_from_grade": True}, format="json",
            HTTP_X_TENANT_SLUG=self.tenant.slug)

        self.assertEqual(response.status_code, 200, response.data)
        self.settings.refresh_from_db()
        self.assertTrue(self.settings.senior_secondary_subject_remark_from_grade)
        self.assertFalse(self.settings.primary_subject_remark_from_grade)
