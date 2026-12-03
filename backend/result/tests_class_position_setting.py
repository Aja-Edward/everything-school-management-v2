"""
Report cards print the overall class position ("4th of 18") only when the
school wants it (TenantSettings.show_position_on_result). The position in
each subject always prints: every school wants that.

Primary, JSS and SSS used to have the class position commented out of the
template for everyone, while Nursery printed it for everyone.
"""
from django.template.loader import render_to_string
from django.test import SimpleTestCase

from .report_generation import PrimaryReportGenerator
from . import tests_section_ranking as ranking

TERM_TEMPLATES = [
    "results/nursery_term_report.html",
    "results/nursery_standard_term_report.html",
    "results/primary_term_report.html",
    "results/junior_secondary_term_report.html",
    "results/senior_secondary_term_report.html",
]
SESSION_TEMPLATES = [
    "results/shared_session_report.html",
    "results/senior_secondary_session_report.html",
]


def context(hide):
    return {
        "school": {"name": "Test School", "hide_class_position": hide},
        "student": {"name": "Ade Test"},
        "summary": {"position": "4th", "total_students": 18,
                    "overall_position": "7th", "total_subjects": 1},
        "subjects": [{"name": "Mathematics", "position": "2nd", "total_score": 90}],
        "term_totals": [{"term_name": "First Term", "total_score": 900,
                         "average_score": 90, "class_position": "3rd"}],
    }


class TemplatesFollowTheSwitchTest(SimpleTestCase):
    def test_term_reports_show_class_position_when_on(self):
        for template in TERM_TEMPLATES:
            with self.subTest(template=template):
                html = render_to_string(template, context(hide=False))
                self.assertIn("4th of 18", html)

    def test_term_reports_leave_it_out_when_off_but_keep_subject_positions(self):
        for template in TERM_TEMPLATES:
            with self.subTest(template=template):
                html = render_to_string(template, context(hide=True))
                self.assertNotIn("4th of 18", html)
                self.assertNotIn("POSITION:", html)
                self.assertIn("2nd", html)  # Mathematics

    def test_session_reports_follow_it_too(self):
        for template in SESSION_TEMPLATES:
            with self.subTest(template=template):
                shown = render_to_string(template, context(hide=False))
                hidden = render_to_string(template, context(hide=True))
                self.assertIn("7th", shown)
                self.assertIn("3rd", shown)
                self.assertIn("Class Position", shown)
                self.assertNotIn("7th", hidden)
                self.assertNotIn("3rd", hidden)
                self.assertNotIn("Class Position", hidden)


class SchoolSettingTest(ranking.SectionRankingTest):
    test_whole_class_by_default = None
    test_within_section_when_switched_on = None
    test_subject_position_and_highest_lowest_follow_the_section = None
    test_published_term_keeps_its_positions_when_the_switch_changes = None
    test_printed_report_counts_the_section = None
    test_school_switches_it_on_from_settings = None

    def test_hidden_by_default(self):
        school = PrimaryReportGenerator().get_school_info(student=self.pupils["ade"])

        self.assertTrue(school["hide_class_position"])

    def test_admin_switches_it_on_from_settings(self):
        admin = ranking.User.objects.create_user(
            username="pos_admin", email="pos@rank.example.com", role="admin",
            password=None, is_active=True, tenant=self.tenant)
        self.client.force_authenticate(user=admin)

        response = self.client.patch(
            "/api/tenants/settings/current/", {"show_position_on_result": True}, format="json",
            HTTP_X_TENANT_SLUG=self.tenant.slug)

        self.assertEqual(response.status_code, 200, response.data)
        self.assertTrue(response.data["show_position_on_result"])
        self.tenant.refresh_from_db()  # drop the cached settings row
        school = PrimaryReportGenerator().get_school_info(student=self.pupils["ade"])
        self.assertFalse(school["hide_class_position"])
