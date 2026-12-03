"""
Nursery marks are stored when scores are entered as components.

God's Treasure's Nursery results were stored with mark_obtained and
max_marks_obtainable at 0 beside total_score 94 and percentage 94. Their
scores are component scores (Exam 94 of 100). NurseryResult.calculate_scores()
sums those into the marks, but the score sheet (bulk-record-scores), the
Add/Edit Result forms (component-scores) and BaseResult.save() then saved
with an update_fields list that left the marks out. recalculate_all_results
repairs the rows already stored, and fills subject positions left empty.
"""
from datetime import date
from decimal import Decimal
from io import StringIO

from django.core.management import call_command

from academics.models import EducationLevel
from classroom.models import Class

from .models import AssessmentComponent, ComponentScore, NurseryResult
from . import tests_section_ranking as ranking


class NurseryMarksSavedTest(ranking.SectionRankingTest):
    test_whole_class_by_default = None
    test_within_section_when_switched_on = None
    test_subject_position_and_highest_lowest_follow_the_section = None
    test_published_term_keeps_its_positions_when_the_switch_changes = None
    test_printed_report_counts_the_section = None
    test_school_switches_it_on_from_settings = None

    def setUp(self):
        super().setUp()
        level, _ = EducationLevel.objects.update_or_create(
            tenant=self.tenant, code="nur",
            defaults={"name": "Nursery", "level_type": "NURSERY"})
        self.nursery = Class.objects.create(
            tenant=self.tenant, name="Pre-Nursery", code="PN", education_level=level,
            grade_number=0, order=0)
        self.exam = AssessmentComponent.objects.create(
            tenant=self.tenant, education_level=level, name="Exam", code="exam",
            component_type="EXAM", max_score=Decimal("100"))
        # Exam is God's Treasure's only Nursery component; switch off any
        # the new tenant was seeded with, or blank ones add to the max marks.
        AssessmentComponent.objects.filter(tenant=self.tenant).exclude(
            pk=self.exam.pk).update(is_active=False)
        self.kids = {
            name: ranking.Student.objects.create(
                tenant=self.tenant, user=ranking.User.objects.create_user(
                    username=f"nm_{name}", email=f"{name}@nm.example.com",
                    first_name=name.title(), last_name="Test", role="student",
                    password=None, is_active=True, tenant=self.tenant),
                gender="F", date_of_birth=date(2023, 5, 1), student_class=self.nursery)
            for name in ("solihat", "tobi")
        }
        self.admin = ranking.User.objects.create_user(
            username="nm_admin", email="admin@nm.example.com", role="admin",
            password=None, is_active=True, tenant=self.tenant)
        self.client.force_authenticate(user=self.admin)

    def post(self, url, data):
        response = self.client.post(
            url, data, format="json", HTTP_X_TENANT_SLUG=self.tenant.slug)
        self.assertEqual(response.status_code, 200, getattr(response, "data", response))
        return response

    def stored(self, kid):
        return NurseryResult.objects.get(student=self.kids[kid])

    def test_score_sheet_stores_the_marks(self):
        self.post("/api/results/nursery/results/bulk-record-scores/", {"results": [{
            "student": str(self.kids["solihat"].pk), "subject": self.maths.pk,
            "exam_session": str(self.first_term.pk), "grading_system": self.grading.pk,
            "scores": [{"component_id": self.exam.pk, "score": 94}],
        }]})

        result = self.stored("solihat")
        self.assertEqual(result.mark_obtained, Decimal("94"))
        self.assertEqual(result.max_marks_obtainable, Decimal("100"))
        self.assertEqual(result.percentage, Decimal("94"))

    def test_result_form_stores_the_marks(self):
        result = NurseryResult.objects.create(
            tenant=self.tenant, student=self.kids["solihat"], subject=self.maths,
            exam_session=self.first_term, grading_system=self.grading)

        self.post(f"/api/results/nursery/results/{result.pk}/component-scores/",
                  {"scores": [{"component_id": self.exam.pk, "score": 94}]})

        result.refresh_from_db()
        self.assertEqual(result.mark_obtained, Decimal("94"))
        self.assertEqual(result.max_marks_obtainable, Decimal("100"))

    def test_saving_a_result_stores_the_marks(self):
        result = NurseryResult.objects.create(
            tenant=self.tenant, student=self.kids["solihat"], subject=self.maths,
            exam_session=self.first_term, grading_system=self.grading)
        ComponentScore.objects.create(
            tenant=self.tenant, nursery_result=result, component=self.exam, score=Decimal("94"))

        result.save()

        result.refresh_from_db()
        self.assertEqual(result.mark_obtained, Decimal("94"))
        self.assertEqual(result.max_marks_obtainable, Decimal("100"))

    def broken(self, kid, score, status="PUBLISHED"):
        """Stored the way God's Treasure's are: marks 0, no position."""
        result = NurseryResult.objects.create(
            tenant=self.tenant, student=self.kids[kid], subject=self.maths,
            exam_session=self.first_term, grading_system=self.grading, status=status)
        ComponentScore.objects.create(
            tenant=self.tenant, nursery_result=result, component=self.exam, score=Decimal(score))
        NurseryResult.objects.filter(pk=result.pk).update(
            mark_obtained=0, max_marks_obtainable=0, total_score=Decimal(score),
            percentage=Decimal(score), subject_position=None, highest_in_class=0)

    def repair(self, *extra):
        out = StringIO()
        call_command(
            "recalculate_all_results", "--level", "NURSERY",
            "--tenant-slug", self.tenant.slug, "--with-positions",
            "--empty-positions-only", "--statuses", "DRAFT", "APPROVED", "PUBLISHED",
            *extra, stdout=out, stderr=StringIO())
        return out.getvalue()

    def test_dry_run_lists_the_repair_and_changes_nothing(self):
        self.broken("solihat", 94)
        self.broken("tobi", 97)

        output = self.repair("--dry-run")

        self.assertIn("mark_obtained 0.00 -> 94.00", output)
        self.assertIn("max_marks_obtainable 0.00 -> 100.00", output)
        self.assertIn("Subject results changed: 2", output)
        self.assertIn("Position groups that would be ranked: 1", output)
        self.assertEqual(self.stored("solihat").mark_obtained, 0)
        self.assertIsNone(self.stored("solihat").subject_position)

    def test_repair_sets_the_marks_and_positions(self):
        self.broken("solihat", 94)
        self.broken("tobi", 97, status="DRAFT")

        self.repair()

        solihat, tobi = self.stored("solihat"), self.stored("tobi")
        self.assertEqual((solihat.mark_obtained, solihat.max_marks_obtainable),
                         (Decimal("94"), Decimal("100")))
        self.assertEqual(tobi.mark_obtained, Decimal("97"))
        self.assertEqual((solihat.subject_position, tobi.subject_position), (2, 1))
        self.assertEqual(solihat.highest_in_class, Decimal("97"))
        self.assertEqual(solihat.percentage, Decimal("94"))

    def test_ranked_groups_are_left_alone(self):
        self.broken("solihat", 94)
        self.broken("tobi", 97)
        NurseryResult.objects.update(subject_position=5)

        self.repair()

        self.assertEqual(self.stored("solihat").subject_position, 5)
        self.assertEqual(self.stored("solihat").mark_obtained, Decimal("94"))
