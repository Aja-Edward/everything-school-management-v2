"""
The Developmental Nursery report prints real marks, positions and remarks.

God's Treasure's printed 0 out of 0 beside 94%, N/A for every position and
no remark: their scores are component scores (Exam 94 of 100) while
mark_obtained and max_marks_obtainable stayed 0, subject_position was never
stored, and the remark is in teacher_remark. It also had no room for the
affective and psychomotor ratings; a school now picks those or physical
development.
"""
from datetime import date
from decimal import Decimal
from unittest import mock

from academics.models import EducationLevel
from classroom.models import Class, Section

from .models import AssessmentComponent, ComponentScore, NurseryResult, NurseryTermReport
from .report_generation import NurseryReportGenerator
from . import tests_section_ranking as ranking


class DevelopmentalNurseryReportTest(ranking.SectionRankingTest):
    test_whole_class_by_default = None
    test_within_section_when_switched_on = None
    test_subject_position_and_highest_lowest_follow_the_section = None
    test_published_term_keeps_its_positions_when_the_switch_changes = None
    test_printed_report_counts_the_section = None
    test_school_switches_it_on_from_settings = None

    def setUp(self):
        super().setUp()
        self.settings.nursery_report_style = "DEVELOPMENTAL"
        self.settings.save()
        level, _ = EducationLevel.objects.update_or_create(
            tenant=self.tenant, code="nur",
            defaults={"name": "Nursery", "level_type": "NURSERY"})
        self.nursery = Class.objects.create(
            tenant=self.tenant, name="Pre-Nursery", code="PN", education_level=level,
            grade_number=0, order=0)
        gold = Section.objects.create(tenant=self.tenant, class_grade=self.nursery, name="Gold")
        self.exam = AssessmentComponent.objects.create(
            tenant=self.tenant, education_level=level, name="Exam", code="exam",
            component_type="EXAM", max_score=Decimal("100"))
        self.kids = {}
        for name, score in (("solihat", 94), ("tobi", 97)):
            user = ranking.User.objects.create_user(
                username=f"nur_{name}", email=f"{name}@nur.example.com", first_name=name.title(),
                last_name="Test", role="student", password=None, is_active=True, tenant=self.tenant)
            kid = ranking.Student.objects.create(
                tenant=self.tenant, user=user, gender="F", date_of_birth=date(2023, 5, 1),
                student_class=self.nursery, section=gold)
            self.kids[name] = kid
            self.result(kid, score)

    def result(self, kid, score):
        """Stored the way God's Treasure's are: marks 0, total and % set."""
        result = NurseryResult.objects.create(
            tenant=self.tenant, student=kid, subject=self.maths,
            exam_session=self.first_term, grading_system=self.grading,
            status="PUBLISHED", teacher_remark="Distinction")
        ComponentScore.objects.create(
            tenant=self.tenant, nursery_result=result, component=self.exam, score=Decimal(score))
        NurseryResult.objects.filter(pk=result.pk).update(
            mark_obtained=0, max_marks_obtainable=0,
            total_score=Decimal(score), percentage=Decimal(score))
        report = NurseryTermReport.objects.create(
            tenant=self.tenant, student=kid, exam_session=self.first_term, status="PUBLISHED")
        NurseryResult.objects.filter(pk=result.pk).update(term_report=report)
        return result

    def printed(self, name):
        report = NurseryTermReport.objects.get(student=self.kids[name])
        generator = NurseryReportGenerator()
        with mock.patch.object(generator, "generate_pdf", side_effect=lambda html, filename: html):
            return generator.generate_term_report(report.id)

    def test_marks_come_from_the_score_components(self):
        html = self.printed("solihat")

        self.assertIn("<td>100</td>", html)                       # obtainable
        self.assertIn('<td class="score-value">94</td>', html)    # obtained
        self.assertIn("<td>97</td>", html)                        # class highest
        self.assertNotIn('<td class="score-value">0</td>', html)

    def test_position_is_worked_out_and_the_teachers_remark_prints(self):
        html = self.printed("solihat")

        self.assertIn("<td>2nd</td>", html)
        self.assertNotIn("N/A", html)
        self.assertIn("Distinction", html)

    def test_summary_totals_and_grade_come_from_the_subjects(self):
        html = self.printed("solihat")

        self.assertIn("94.00%", html)

    def test_physical_development_by_default(self):
        html = self.printed("solihat")

        self.assertIn("Development &amp; Conduct", html)
        self.assertIn("Height &amp; Weight", html)
        self.assertNotIn("Affective Domain", html)

    def test_school_can_show_the_affective_and_psychomotor_ratings_instead(self):
        self.settings.nursery_developmental_block = "TRAITS"
        self.settings.save()
        self.tenant.refresh_from_db()

        html = self.printed("solihat")

        self.assertIn("Affective Domain", html)
        self.assertNotIn("Development &amp; Conduct", html)
        self.assertNotIn("Height &amp; Weight", html)

    def test_admin_picks_it_in_settings(self):
        admin = ranking.User.objects.create_user(
            username="nur_admin", email="nur@rank.example.com", role="admin",
            password=None, is_active=True, tenant=self.tenant)
        self.client.force_authenticate(user=admin)

        response = self.client.patch(
            "/api/tenants/settings/nursery-report-style/",
            {"nursery_developmental_block": "TRAITS"}, format="json",
            HTTP_X_TENANT_SLUG=self.tenant.slug)

        self.assertEqual(response.status_code, 200, response.data)
        self.settings.refresh_from_db()
        self.assertEqual(self.settings.nursery_developmental_block, "TRAITS")
