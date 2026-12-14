"""
The subject remark stored when scores are saved.

God's Treasure's JSS and SSS remarks came from the teacher's "+ Record All"
form, which worked a remark out in the browser from the scores typed so far
(and from the grade's description), and the server kept whatever it was sent.
Now the server decides:

- a remark the teacher typed is kept as typed;
- blank, or one of the grading scale's own texts, gets the scale's remark for
  the FINAL grade, so an automatic remark follows the grade when scores change;
- a save that sends no remark (Record by Component, the admin forms) keeps a
  teacher's own remark and only refreshes an automatic one.
"""
from decimal import Decimal

from academics.models import EducationLevel

from .models import AssessmentComponent, Grade, PrimaryResult
from .views import _resolve_subject_remark
from . import tests_section_ranking as ranking

SHEET = "/api/results/primary/results/bulk-record-scores/"


class SubjectRemarkOnSaveTest(ranking.SectionRankingTest):
    test_whole_class_by_default = None
    test_within_section_when_switched_on = None
    test_subject_position_and_highest_lowest_follow_the_section = None
    test_published_term_keeps_its_positions_when_the_switch_changes = None
    test_printed_report_counts_the_section = None
    test_school_switches_it_on_from_settings = None

    def setUp(self):
        super().setUp()
        for letter, low, high, remark, description in [
            ("A", 70, 100, "Excellent", "Wonderful performance"),
            ("C", 50, 69, "Merit", "This is fourt best in school or subject"),
            ("F", 0, 49, "Fail", "Needs serious help"),
        ]:
            Grade.objects.create(
                tenant=self.tenant, grading_system=self.grading, grade=letter,
                min_score=Decimal(low), max_score=Decimal(high), remark=remark,
                description=description)
        level = EducationLevel.objects.get(tenant=self.tenant, code="pri")
        self.ca = AssessmentComponent.objects.create(
            tenant=self.tenant, education_level=level, name="CA", code="ca",
            component_type="CA", max_score=Decimal("40"), display_order=1)
        self.exam = AssessmentComponent.objects.create(
            tenant=self.tenant, education_level=level, name="Exam", code="exam",
            component_type="EXAM", max_score=Decimal("60"), display_order=2)
        AssessmentComponent.objects.filter(tenant=self.tenant).exclude(
            pk__in=[self.ca.pk, self.exam.pk]).update(is_active=False)
        self.admin = ranking.User.objects.create_user(
            username="rs_admin", email="admin@rs.example.com", role="admin",
            password=None, is_active=True, tenant=self.tenant)
        self.client.force_authenticate(user=self.admin)

    def save(self, ca, exam=None, **remark):
        scores = [{"component_id": self.ca.pk, "score": ca}]
        if exam is not None:
            scores.append({"component_id": self.exam.pk, "score": exam})
        entry = {"student": str(self.pupils["ade"].pk), "subject": self.maths.pk,
                 "exam_session": str(self.first_term.pk),
                 "grading_system": self.grading.pk, "scores": scores, **remark}
        response = self.client.post(SHEET, {"results": [entry]}, format="json",
                                    HTTP_X_TENANT_SLUG=self.tenant.slug)
        self.assertEqual(response.status_code, 200, getattr(response, "data", response))
        return PrimaryResult.objects.get(student=self.pupils["ade"], subject=self.maths)

    def test_blank_remark_gets_the_scales_remark_not_its_description(self):
        result = self.save(30, 25, teacher_remark="")  # 55 -> C

        self.assertEqual(result.grade, "C")
        self.assertEqual(result.teacher_remark, "Merit")

    def test_typed_remark_is_kept(self):
        result = self.save(30, 25, teacher_remark="  Good effort, keep practising  ")

        self.assertEqual(result.teacher_remark, "Good effort, keep practising")

    def test_automatic_remark_follows_the_final_grade(self):
        # CA alone (30) is an F; the old form sent "Fail" and it stuck.
        self.assertEqual(self.save(30, teacher_remark="Fail").teacher_remark, "Fail")

        result = self.save(30, 50, teacher_remark="Fail")  # 80 -> A

        self.assertEqual(result.grade, "A")
        self.assertEqual(result.teacher_remark, "Excellent")

    def test_a_stored_description_is_replaced_too(self):
        result = self.save(30, 25, teacher_remark="This is fourt best in school or subject")

        self.assertEqual(result.teacher_remark, "Merit")

    def test_score_only_save_keeps_the_teachers_remark(self):
        self.save(30, 25, teacher_remark="Very attentive in class")

        result = self.save(35, 45)  # Record by Component: no remark sent

        self.assertEqual(result.grade, "A")
        self.assertEqual(result.teacher_remark, "Very attentive in class")

    def test_score_only_save_refreshes_an_automatic_remark(self):
        self.save(30, 25, teacher_remark="")  # Merit

        result = self.save(35, 45)

        self.assertEqual(result.teacher_remark, "Excellent")

    def test_clearing_the_box_goes_back_to_the_scale(self):
        self.save(30, 25, teacher_remark="Very attentive in class")

        result = self.save(30, 25, teacher_remark="")

        self.assertEqual(result.teacher_remark, "Merit")

    def test_admin_form_save_refreshes_an_automatic_remark(self):
        result = self.save(30, 25, teacher_remark="")  # Merit
        url = f"/api/results/primary/results/{result.pk}/component-scores/"
        response = self.client.post(url, {"scores": [
            {"component_id": self.ca.pk, "score": 35},
            {"component_id": self.exam.pk, "score": 45}]},
            format="json", HTTP_X_TENANT_SLUG=self.tenant.slug)
        self.assertEqual(response.status_code, 200, getattr(response, "data", response))

        result.refresh_from_db()
        self.assertEqual(result.teacher_remark, "Excellent")

    def test_no_grading_system_keeps_what_is_there(self):
        self.assertEqual(_resolve_subject_remark(None, "Kind words", "A", 80, None), "Kind words")
        self.assertEqual(_resolve_subject_remark("", "", "A", 80, None), "")
