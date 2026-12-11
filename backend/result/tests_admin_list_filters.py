"""
The admin lists search and filter on the server, over every row.

The student and parent lists used to filter only the page the browser held,
so a pupil on page 5 could not be found. Subject results searched one name
field per word, so "Ade Test" found nothing, and had no class filter.
"""
from datetime import date

from academics.models import EducationLevel
from classroom.models import Class
from parent.models import ParentProfile, ParentStudentRelationship

from .models import PrimaryResult, PrimaryTermReport
from . import tests_section_ranking as ranking


class AdminListFiltersTest(ranking.SectionRankingTest):
    test_whole_class_by_default = None
    test_within_section_when_switched_on = None
    test_subject_position_and_highest_lowest_follow_the_section = None
    test_published_term_keeps_its_positions_when_the_switch_changes = None
    test_printed_report_counts_the_section = None
    test_school_switches_it_on_from_settings = None

    def setUp(self):
        super().setUp()
        primary = EducationLevel.objects.get(tenant=self.tenant, code="pri")
        jss, _ = EducationLevel.objects.update_or_create(
            tenant=self.tenant, code="jss",
            defaults={"name": "Junior Secondary", "level_type": "JUNIOR_SECONDARY"})
        self.p4 = Class.objects.create(
            tenant=self.tenant, name="Primary 4", code="P4", education_level=primary,
            grade_number=4, order=4)
        self.jss1 = Class.objects.create(
            tenant=self.tenant, name="JSS 1", code="J1", education_level=jss,
            grade_number=7, order=7)
        self.fola = self.student("fola", "Okafor", self.p4)
        self.gozie = self.student("gozie", "Okafor", self.jss1)
        self.pupils["ade"].registration_number = "GT/0042"
        self.pupils["ade"].save()

        for pupil in [*self.pupils.values(), self.fola]:
            PrimaryResult.objects.create(
                tenant=self.tenant, student=pupil, subject=self.maths,
                exam_session=self.first_term, grading_system=self.grading)
            PrimaryTermReport.objects.create(
                tenant=self.tenant, student=pupil, exam_session=self.first_term)

        self.client.force_authenticate(user=ranking.User.objects.create_user(
            username="lf_admin", email="admin@lf.example.com", role="admin",
            password=None, is_active=True, tenant=self.tenant))

    def student(self, name, last_name, student_class):
        user = ranking.User.objects.create_user(
            username=f"lf_{name}", email=f"{name}@lf.example.com", first_name=name.title(),
            last_name=last_name, role="student", password=None, is_active=True,
            tenant=self.tenant)
        return ranking.Student.objects.create(
            tenant=self.tenant, user=user, gender="M", date_of_birth=date(2015, 1, 1),
            student_class=student_class)

    def get(self, url, **params):
        response = self.client.get(url, params, HTTP_X_TENANT_SLUG=self.tenant.slug)
        self.assertEqual(response.status_code, 200, getattr(response, "data", response))
        data = response.data
        return data["results"] if isinstance(data, dict) else data

    def names(self, rows, key):
        return sorted(key(r) for r in rows)

    # ── Students ──────────────────────────────────────────────────────────────

    def student_names(self, **params):
        return self.names(self.get("/api/students/students/", **params),
                          lambda r: r["full_name"].split()[0])

    def test_students_search_by_full_name(self):
        self.assertEqual(self.student_names(search="Fola Okafor"), ["Fola"])

    def test_students_filter_by_level(self):
        self.assertEqual(self.student_names(education_level="JUNIOR_SECONDARY"), ["Gozie"])
        self.assertNotIn("Gozie", self.student_names(education_level="PRIMARY"))

    def test_students_filter_by_class(self):
        self.assertEqual(self.student_names(student_class=self.p4.pk), ["Fola"])

    # ── Parents ───────────────────────────────────────────────────────────────

    def test_parents_search_and_level_cover_their_children(self):
        mum_user = ranking.User.objects.create_user(
            username="lf_mum", email="mum@lf.example.com", first_name="Ngozi",
            last_name="Eze", role="parent", password=None, is_active=True,
            tenant=self.tenant)
        mum = ParentProfile.objects.create(tenant=self.tenant, user=mum_user, phone="0803")
        ParentStudentRelationship.objects.create(
            tenant=self.tenant, parent=mum, student=self.gozie, relationship="Mother")
        dad_user = ranking.User.objects.create_user(
            username="lf_dad", email="dad@lf.example.com", first_name="Tunde",
            last_name="Ade", role="parent", password=None, is_active=True,
            tenant=self.tenant)
        dad = ParentProfile.objects.create(tenant=self.tenant, user=dad_user)
        ParentStudentRelationship.objects.create(
            tenant=self.tenant, parent=dad, student=self.fola, relationship="Father")

        def parents(**params):
            return self.names(self.get("/api/parents/", **params), lambda r: r["id"])

        self.assertEqual(parents(search="Ngozi Eze"), [mum.pk])
        self.assertEqual(parents(search="Gozie"), [mum.pk])  # by her child
        self.assertEqual(parents(education_level="JUNIOR_SECONDARY"), [mum.pk])
        self.assertEqual(parents(education_level="PRIMARY"), [dad.pk])

    # ── Subject results ───────────────────────────────────────────────────────

    def subject_result_names(self, **params):
        return self.names(self.get("/api/results/subject-results/", **params),
                          lambda r: r["student"]["full_name"].split()[0])

    def test_subject_results_search_by_full_name(self):
        self.assertEqual(self.subject_result_names(search="Bisi Test"), ["Bisi"])

    def test_subject_results_search_by_admission_number(self):
        self.assertEqual(self.subject_result_names(search="GT/0042"), ["Ade"])

    def test_subject_results_filter_by_class(self):
        self.assertEqual(self.subject_result_names(student_class=self.p4.pk), ["Fola"])
        self.assertEqual(len(self.subject_result_names(student_class=self.p3.pk)), 5)

    # ── Term reports ──────────────────────────────────────────────────────────

    def test_term_reports_filter_by_class_and_search_admission_number(self):
        url = "/api/results/primary/term-reports/"
        self.assertEqual(len(self.get(url, student__student_class=self.p4.pk)), 1)
        self.assertEqual(len(self.get(url, search="GT/0042")), 1)

    # ── Remarks page: term reports across levels ─────────────────────────────

    def remarks(self, **params):
        response = self.client.get("/api/results/term-reports/",
                                   {"exam_session": self.first_term.pk, "summary": 1, **params},
                                   HTTP_X_TENANT_SLUG=self.tenant.slug)
        self.assertEqual(response.status_code, 200, getattr(response, "data", response))
        return response.data

    def test_remarks_pages_hold_page_size_rows_without_repeats(self):
        first = self.remarks(page=1, page_size=4)
        second = self.remarks(page=2, page_size=4)
        self.assertEqual(first["count"], 6)
        self.assertEqual(len(first["results"]), 4)
        self.assertEqual(len(second["results"]), 2)
        ids = [r["id"] for r in first["results"] + second["results"]]
        self.assertEqual(len(set(ids)), 6)
        self.assertNotIn("subject_results", first["results"][0])

    def test_remarks_filters(self):
        PrimaryTermReport.objects.filter(student=self.fola).update(head_teacher_remark="Good work")
        self.assertEqual(self.remarks(level="NURSERY")["count"], 0)
        self.assertEqual(self.remarks(level="PRIMARY")["count"], 6)
        self.assertEqual(self.remarks(has_head_remark="yes")["count"], 1)
        self.assertEqual(self.remarks(has_head_remark="no")["count"], 5)
        self.assertEqual(self.remarks(student__student_class=self.p4.pk)["count"], 1)
        self.assertEqual(self.remarks(search="Bisi Test")["count"], 1)
        stats = self.remarks()["stats"]
        self.assertEqual((stats["total"], stats["pending"], stats["completed"]), (6, 5, 1))

    # ── Classes ───────────────────────────────────────────────────────────────

    def test_classes_carry_their_level(self):
        levels = {c["name"]: c["education_level_type"]
                  for c in self.get("/api/classrooms/classes/")}
        self.assertEqual(levels["JSS 1"], "JUNIOR_SECONDARY")
        self.assertEqual(levels["Primary 4"], "PRIMARY")
