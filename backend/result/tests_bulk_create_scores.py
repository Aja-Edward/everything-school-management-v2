"""
bulk_create saves the component scores sent with each result.

POST /api/results/<level>/results/bulk_create/ takes a list of results, each
with optional "scores": [{"component_id", "score"}]. Nursery dropped those
scores (only directly-entered marks were kept, and even then total_score
stayed 0). The other levels failed outright: the shared score
recalculation was written for Nursery and touched mark_obtained, a field
only NurseryResult has.
"""
from datetime import date
from decimal import Decimal

from academics.models import EducationLevel
from classroom.models import Class

from .models import AssessmentComponent, ComponentScore, NurseryResult, PrimaryResult
from . import tests_section_ranking as ranking


class BulkCreateScoresTest(ranking.SectionRankingTest):
    test_whole_class_by_default = None
    test_within_section_when_switched_on = None
    test_subject_position_and_highest_lowest_follow_the_section = None
    test_published_term_keeps_its_positions_when_the_switch_changes = None
    test_printed_report_counts_the_section = None
    test_school_switches_it_on_from_settings = None

    def setUp(self):
        super().setUp()
        nursery, _ = EducationLevel.objects.update_or_create(
            tenant=self.tenant, code="nur",
            defaults={"name": "Nursery", "level_type": "NURSERY"})
        primary = EducationLevel.objects.get(tenant=self.tenant, code="pri")
        self.pre_nursery = Class.objects.create(
            tenant=self.tenant, name="Pre-Nursery", code="PN", education_level=nursery,
            grade_number=0, order=0)
        # Only the components below are active, so blank seeded ones don't
        # add to the totals.
        AssessmentComponent.objects.filter(tenant=self.tenant).update(is_active=False)
        self.nursery_exam = AssessmentComponent.objects.create(
            tenant=self.tenant, education_level=nursery, name="Exam", code="n_exam",
            component_type="EXAM", max_score=Decimal("100"))
        self.ca = AssessmentComponent.objects.create(
            tenant=self.tenant, education_level=primary, name="CA", code="p_ca",
            component_type="CA", max_score=Decimal("40"), contributes_to_ca=True)
        self.exam = AssessmentComponent.objects.create(
            tenant=self.tenant, education_level=primary, name="Exam", code="p_exam",
            component_type="EXAM", max_score=Decimal("60"), contributes_to_ca=False)
        self.kid = ranking.Student.objects.create(
            tenant=self.tenant, user=ranking.User.objects.create_user(
                username="bc_kid", email="kid@bc.example.com", first_name="Kid",
                last_name="Test", role="student", password=None, is_active=True,
                tenant=self.tenant),
            gender="F", date_of_birth=date(2023, 5, 1), student_class=self.pre_nursery)
        self.client.force_authenticate(user=ranking.User.objects.create_user(
            username="bc_admin", email="admin@bc.example.com", role="admin",
            password=None, is_active=True, tenant=self.tenant))

    def bulk_create(self, level, results):
        response = self.client.post(
            f"/api/results/{level}/results/bulk_create/", {"results": results},
            format="json", HTTP_X_TENANT_SLUG=self.tenant.slug)
        self.assertEqual(response.status_code, 201, getattr(response, "data", response))
        return response

    def row(self, student, **extra):
        return {"student": str(student.pk), "subject": self.maths.pk,
                "exam_session": str(self.first_term.pk),
                "grading_system": self.grading.pk, **extra}

    def test_nursery_component_scores_are_saved(self):
        self.bulk_create("nursery", [self.row(
            self.kid, scores=[{"component_id": self.nursery_exam.pk, "score": 94}])])

        result = NurseryResult.objects.get(student=self.kid)
        self.assertEqual(
            list(ComponentScore.objects.filter(nursery_result=result)
                 .values_list("component_id", "score")),
            [(self.nursery_exam.pk, Decimal("94.00"))])
        self.assertEqual((result.mark_obtained, result.max_marks_obtainable),
                         (Decimal("94"), Decimal("100")))
        self.assertEqual((result.total_score, result.percentage),
                         (Decimal("94"), Decimal("94")))
        self.assertTrue(result.grade)

    def test_nursery_marks_entered_directly_still_work(self):
        self.bulk_create("nursery", [self.row(
            self.kid, mark_obtained="45", max_marks_obtainable="50")])

        result = NurseryResult.objects.get(student=self.kid)
        self.assertFalse(ComponentScore.objects.filter(nursery_result=result).exists())
        self.assertEqual((result.mark_obtained, result.max_marks_obtainable),
                         (Decimal("45"), Decimal("50")))
        self.assertEqual((result.total_score, result.percentage),
                         (Decimal("45"), Decimal("90")))

    def test_primary_component_scores_are_saved(self):
        pupil = self.pupils["ade"]

        self.bulk_create("primary", [self.row(pupil, scores=[
            {"component_id": self.ca.pk, "score": 30},
            {"component_id": self.exam.pk, "score": 50},
        ])])

        result = PrimaryResult.objects.get(student=pupil)
        self.assertEqual(result.ca_total, Decimal("30"))
        self.assertEqual(result.total_score, Decimal("80"))
        self.assertEqual(result.percentage, Decimal("80"))
        self.assertTrue(result.grade)

    def test_recording_a_score_again_updates_it(self):
        result = PrimaryResult.objects.create(
            tenant=self.tenant, student=self.pupils["ade"], subject=self.maths,
            exam_session=self.first_term, grading_system=self.grading)
        admin = ranking.User.objects.get(username="bc_admin")

        PrimaryResult.bulk_record(
            [{"result_id": result.pk, "component_id": self.exam.pk, "score": 50}], admin)
        PrimaryResult.bulk_record(
            [{"result_id": result.pk, "component_id": self.exam.pk, "score": 55},
             {"result_id": result.pk, "component_id": self.ca.pk, "score": 20}], admin)

        self.assertEqual(ComponentScore.objects.filter(primary_result=result).count(), 2)
        result.refresh_from_db()
        self.assertEqual((result.total_score, result.ca_total), (Decimal("75"), Decimal("20")))

    def test_primary_without_scores_is_created_at_zero(self):
        pupil = self.pupils["ade"]

        self.bulk_create("primary", [self.row(pupil)])

        result = PrimaryResult.objects.get(student=pupil)
        self.assertEqual((result.total_score, result.percentage), (0, 0))
