"""
A school's own wording and columns on its printed term reports.

KEBI's admin did not want "SECTION" on her reports; other schools are happy
with it. Each school now sets its own labels and hides what it does not want
(TenantSettings.report_card), and a school that changes nothing prints
exactly what it always did.
"""
import re
from decimal import Decimal
from unittest import mock

from django.http import HttpResponse
from django.test import SimpleTestCase

from tenants.models import Tenant, TenantSettings

from .models import PrimaryResult, PrimaryTermReport
from .report_card import (
    FIELDS, clean_report_card, contrast_with_white, recolor, report_card_context, report_colors)
from .report_generation import PrimaryReportGenerator
from . import tests_section_ranking as ranking


class CleanReportCardTest(SimpleTestCase):
    """What the settings screen may save (no database needed)."""

    def test_blank_and_missing_mean_nothing_changed(self):
        self.assertEqual(clean_report_card(None), {})
        self.assertEqual(clean_report_card({}), {})
        self.assertEqual(clean_report_card({"labels": {"section": "   "}, "hide": []}), {})

    def test_wording_is_tidied_and_kept(self):
        self.assertEqual(
            clean_report_card({"labels": {"section": "  Arm ", "name": "Pupil  name"},
                               "hide": ["age", "age"]}),
            {"labels": {"section": "Arm", "name": "Pupil name"}, "hide": ["age"]})

    def test_rejects_what_the_report_does_not_have(self):
        for bad in ({"labels": {"colour": "Red"}}, {"hide": ["name"]}, {"hide": ["position"]},
                    {"labels": {"section": 5}}, {"labels": "Arm"}, {"layout": "wide"}, ["section"]):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                clean_report_card(bad)

    def test_rejects_wording_too_long_to_fit(self):
        with self.assertRaises(ValueError):
            clean_report_card({"labels": {"section": "A" * 31}})
        clean_report_card({"labels": {"report_title_primary": "A" * 80}})

    def test_context_picks_this_levels_title(self):
        settings = mock.Mock(report_card={"labels": {
            "report_title_primary": "Pupil Report", "report_title_nursery": "Little Ones"},
            "hide": ["col_ca", "name"]})
        rc = report_card_context(settings, "PRIMARY")
        self.assertEqual(rc["label"]["report_title"], "Pupil Report")
        self.assertEqual(rc["hide"], {"col_ca": True})  # "name" cannot be hidden

    def test_colours(self):
        self.assertEqual(clean_report_card({"colors": {"mode": "default"}}), {})
        self.assertEqual(clean_report_card({"colors": {"mode": "brand", "primary": "#ffffff"}}),
                         {"colors": {"mode": "brand"}})
        self.assertEqual(
            clean_report_card({"colors": {"mode": "custom", "primary": "#0B6E4F ", "secondary": "#7A1F1F"}}),
            {"colors": {"mode": "custom", "primary": "#0b6e4f", "secondary": "#7a1f1f"}})
        for bad in ({"mode": "neon"}, {"mode": "custom", "primary": "#0b6e4f"},
                    {"mode": "custom", "primary": "green", "secondary": "#7a1f1f"},
                    {"mode": "custom", "primary": "#ffeb3b", "secondary": "#7a1f1f"}):  # too light
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                clean_report_card({"colors": bad})

    def test_photo_can_be_hidden_but_not_renamed(self):
        self.assertEqual(clean_report_card({"hide": ["student_photo"]}), {"hide": ["student_photo"]})
        with self.assertRaises(ValueError):
            clean_report_card({"labels": {"student_photo": "Picture"}})

    def test_brand_colours_are_darkened_until_white_writing_reads(self):
        settings = mock.Mock(report_card={"colors": {"mode": "brand"}},
                             primary_color="#013499", secondary_color="#10B981")
        colors = report_colors(settings)
        self.assertEqual(colors["primary"], "#013499")  # already dark enough
        self.assertNotEqual(colors["secondary"], "#10b981")
        self.assertGreaterEqual(contrast_with_white(colors["secondary"]), 3)

    def test_recolor_swaps_the_palette_and_leaves_the_default_alone(self):
        html = ("a{color:#1e40af} b{color:#1E3A8A} c{background:#bfdbfe} "
                "d{box-shadow:0 0 rgba(30, 64, 175, 0.06)} e{color:#374151} f{color:#3498db}")
        self.assertEqual(recolor(html, None), html)
        out = recolor(html, {"primary": "#0b6e4f", "secondary": "#7a1f1f"})
        self.assertIn("a{color:#0b6e4f}", out)
        self.assertIn("b{color:#7a1f1f}", out)
        self.assertIn("f{color:#0b6e4f}", out)
        self.assertIn("rgba(11, 110, 79, 0.06)", out)
        self.assertIn("e{color:#374151}", out)  # grey text keeps its colour
        self.assertNotIn("#bfdbfe", out)
        self.assertNotIn("1e40af", out.lower())

    def test_every_field_has_a_group_the_screen_knows(self):
        for key, (group, default, _hideable) in FIELDS.items():
            self.assertIn(group, {"header", "column", "title", "report_title", "photo"}, key)
            self.assertTrue(default, key)


class ReportCardOnTheReportTest(ranking.SectionRankingTest):
    test_whole_class_by_default = None
    test_within_section_when_switched_on = None
    test_subject_position_and_highest_lowest_follow_the_section = None
    test_published_term_keeps_its_positions_when_the_switch_changes = None
    test_printed_report_counts_the_section = None
    test_school_switches_it_on_from_settings = None

    def setUp(self):
        super().setUp()
        pupil = self.pupils["ade"]
        self.report, _ = PrimaryTermReport.objects.get_or_create(
            tenant=self.tenant, student=pupil, exam_session=self.first_term,
            defaults={"average_score": Decimal(55)})
        PrimaryTermReport.objects.filter(pk=self.report.pk).update(status="PUBLISHED")
        result = PrimaryResult.objects.create(
            tenant=self.tenant, student=pupil, subject=self.maths, exam_session=self.first_term,
            grading_system=self.grading, status="PUBLISHED", teacher_remark="Good work")
        PrimaryResult.objects.filter(pk=result.pk).update(
            percentage=Decimal(55), total_score=Decimal(55), grade="C", term_report=self.report)

    def html(self):
        generator = PrimaryReportGenerator()
        # The pupil sits in the Gold section of a P3 classroom.
        with mock.patch.object(generator, "generate_pdf", side_effect=lambda html, filename: html), \
                mock.patch.object(PrimaryReportGenerator, "get_classroom_context",
                                  return_value={"name": "Primary 3", "section": "Gold"}):
            html = generator.generate_term_report(self.report.id)
        self.assertIsInstance(html, str, getattr(html, "content", html))
        return html

    def set(self, value):
        self.settings.report_card = clean_report_card(value)
        self.settings.save()

    @staticmethod
    def results_table(html):
        table = re.search(r'<div class="table-wrapper">.*?</table>', html, re.S).group(0)
        head = re.search(r"<thead>.*?</thead>", table, re.S).group(0)
        first_row = re.search(r"<tbody>\s*<tr>(.*?)</tr>", table, re.S).group(1)
        return head, first_row

    def test_default_wording_when_the_school_changed_nothing(self):
        html = self.html()
        for text in ("SECTION:", "NO. IN CLASS:", "ADM NO:", "Primary School Termly Report",
                     "Academic Performance", ">REMARK<", ">CA<", "Class Teacher's Remark"):
            self.assertIn(text, html)

    def test_school_renames_section(self):
        self.set({"labels": {"section": "Arm"}})
        html = self.html()

        self.assertIn('<span class="info-label">ARM:</span>', html)
        self.assertNotIn("SECTION:", html)
        self.assertIn("Gold", html)  # the pupil's section still prints beside it

    def test_titles_and_column_headings_follow_the_school(self):
        self.set({"labels": {"report_title_primary": "End of Term Report",
                             "report_title_nursery": "Little Ones",
                             "academic_performance": "Subjects", "col_grade": "Grade",
                             "class_teacher_remark": "Form Tutor's Comment"}})
        html = self.html()

        self.assertIn('<div class="report-title">End of Term Report</div>', html)
        self.assertNotIn("Little Ones", html)
        self.assertIn('<div class="section-title">Subjects</div>', html)
        self.assertIn('<th rowspan="2">GRADE</th>', html)
        # The school's own text is escaped: it prints the same and can't inject HTML.
        self.assertIn("Form Tutor&#x27;s Comment", html)

    def test_hidden_columns_leave_the_table_lined_up(self):
        self.set({"hide": ["col_ca", "col_position", "col_remark"]})
        head, row = self.results_table(self.html())

        for heading in ("CA", "POS", "REMARK"):
            self.assertNotIn(f">{heading}<", head)
        self.assertNotIn("Good work", row)
        # Every heading but the "CONTINUOUS ASSESSMENT" group has a cell below it.
        headings = len(re.findall(r"<th[ >]", head))
        ca_group = len(re.findall(r"<th colspan", head))
        cells = len(re.findall(r"<td[ >]", row))
        self.assertEqual(cells, headings - ca_group, (head, row))

    def test_school_text_cannot_inject_html(self):
        self.set({"labels": {"section": "<b>Arm</b>"}})
        html = self.html()

        self.assertIn("&lt;B&gt;ARM&lt;/B&gt;:", html)
        self.assertNotIn("<B>ARM</B>", html)

    def test_student_photo_can_be_left_off(self):
        from django.template.loader import render_to_string

        # The fixture pupil has no photo, so render the template with one.
        ctx = {"student": {"picture": "https://example.com/p.jpg", "name": "Ade"},
               "school": {"rc": {"hide": {}}}}
        # "nursery" is the Developmental Nursery report.
        for tpl in ("primary", "junior_secondary", "senior_secondary", "nursery_standard", "nursery"):
            with self.subTest(tpl=tpl):
                name = f"results/{tpl}_term_report.html"
                ctx["school"]["rc"]["hide"] = {}
                self.assertIn('class="student-photo"', render_to_string(name, ctx))
                ctx["school"]["rc"]["hide"] = {"student_photo": True}
                self.assertNotIn('class="student-photo"', render_to_string(name, ctx))

    def test_report_prints_in_the_schools_colours(self):
        self.set({"colors": {"mode": "custom", "primary": "#0b6e4f", "secondary": "#7a1f1f"}})
        generator = PrimaryReportGenerator()
        captured = {}
        with mock.patch("result.report_fit.render_fitted",
                        side_effect=lambda html, base_url=None: captured.setdefault("html", html) and b"%PDF"):
            generator.generate_pdf(self.html_with(generator), "x.pdf")

        self.assertIn("#0b6e4f", captured["html"])
        self.assertIn("#7a1f1f", captured["html"])
        self.assertNotIn("#1e40af", captured["html"].lower())

    def test_default_colours_leave_the_report_as_it_was(self):
        generator = PrimaryReportGenerator()
        html = self.html_with(generator)
        captured = {}
        with mock.patch("result.report_fit.render_fitted",
                        side_effect=lambda html, base_url=None: captured.setdefault("html", html) and b"%PDF"):
            generator.generate_pdf(html, "x.pdf")
        self.assertEqual(captured["html"], html)

    def html_with(self, generator):
        with mock.patch.object(generator, "generate_pdf", side_effect=lambda html, filename: html), \
                mock.patch.object(PrimaryReportGenerator, "get_classroom_context",
                                  return_value={"name": "Primary 3", "section": "Gold"}):
            return generator.generate_term_report(self.report.id)

    def test_hidden_header_details(self):
        self.set({"hide": ["age", "no_in_class", "section", "adm_no", "next_term"]})
        html = self.html()

        for text in ("AGE:", "NO. IN CLASS:", "SECTION:", "ADM NO:", "NEXT TERM:"):
            self.assertNotIn(text, html)
        self.assertIn("NAME:", html)
        self.assertIn("CLASS:", html)

    def test_one_schools_wording_never_reaches_another(self):
        self.set({"labels": {"section": "Arm"}, "hide": ["age"]})
        other = Tenant.objects.create(name="Other School", slug="other-rc", status="active")
        other_settings = TenantSettings.objects.create(tenant=other)

        self.assertEqual(report_card_context(other_settings, "PRIMARY"), {"label": {}, "hide": {}, "colors": None})
        self.assertIn("ARM:", self.html())

    def admin_client(self, role="admin"):
        user = ranking.User.objects.create_user(
            username=f"rc_{role}", email=f"rc_{role}@rank.example.com", role=role,
            password=None, is_active=True, tenant=self.tenant)
        self.client.force_authenticate(user=user)

    def test_school_saves_it_from_settings(self):
        self.admin_client()
        response = self.client.patch(
            "/api/tenants/settings/current/",
            {"report_card": {"labels": {"section": " Arm "}, "hide": ["age"]}}, format="json",
            HTTP_X_TENANT_SLUG=self.tenant.slug)

        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(response.data["report_card"], {"labels": {"section": "Arm"}, "hide": ["age"]})
        self.settings.refresh_from_db()
        self.assertEqual(self.settings.report_card["labels"], {"section": "Arm"})

    def test_settings_refuse_what_the_report_cannot_do(self):
        self.admin_client()
        response = self.client.patch(
            "/api/tenants/settings/current/", {"report_card": {"hide": ["name"]}}, format="json",
            HTTP_X_TENANT_SLUG=self.tenant.slug)

        self.assertEqual(response.status_code, 400)
        self.assertIn("report_card", response.data)
        self.settings.refresh_from_db()
        self.assertEqual(self.settings.report_card, {})

    def test_preview_prints_the_newest_report(self):
        self.set({"labels": {"section": "Arm"}})
        self.admin_client()
        with mock.patch.object(PrimaryReportGenerator, "generate_pdf",
                               lambda self, html, filename: HttpResponse(html, content_type="application/pdf")), \
                mock.patch.object(PrimaryReportGenerator, "get_classroom_context",
                                  return_value={"name": "Primary 3", "section": "Gold"}):
            response = self.client.get(
                "/api/results/report-generation/preview-term-report/",
                {"education_level": "PRIMARY"}, HTTP_X_TENANT_SLUG=self.tenant.slug)

        self.assertEqual(response.status_code, 200, getattr(response, "data", None))
        self.assertIn(b"ARM:", response.content)

    def test_preview_needs_a_report_and_an_admin(self):
        self.admin_client()
        response = self.client.get(
            "/api/results/report-generation/preview-term-report/",
            {"education_level": "SENIOR_SECONDARY"}, HTTP_X_TENANT_SLUG=self.tenant.slug)
        self.assertEqual(response.status_code, 404)

        self.admin_client(role="teacher")
        response = self.client.get(
            "/api/results/report-generation/preview-term-report/",
            {"education_level": "PRIMARY"}, HTTP_X_TENANT_SLUG=self.tenant.slug)
        self.assertEqual(response.status_code, 403)
