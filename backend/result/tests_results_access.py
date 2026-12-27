"""
Who can change results, and who can open whose, at every level.

Students and parents used to be able to rewrite or delete their own report
cards and add results, and anyone signed in, at any school, could list and
download report cards that were not published yet.
"""
from datetime import date
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.http import HttpResponse
from rest_framework.test import APITestCase

from academics.models import AcademicSession, EducationLevel, Term, TermType
from classroom.models import Class, Classroom, Section, StudentEnrollment
from parent.models import ParentProfile, ParentStudentRelationship
from students.models import Student
from subject.models import Subject
from teacher.models import Teacher
from tenants.models import Tenant, TenantSettings

from . import models as m
from .report_generation import ReportGenerator

User = get_user_model()
B = "/api/results/"
LEVELS = {
    "NURSERY": (m.NurseryTermReport, m.NurserySessionReport, m.NurseryResult, "nursery"),
    "PRIMARY": (m.PrimaryTermReport, m.PrimarySessionReport, m.PrimaryResult, "primary"),
    "JUNIOR_SECONDARY": (m.JuniorSecondaryTermReport, m.JuniorSecondarySessionReport,
                         m.JuniorSecondaryResult, "junior-secondary"),
    "SENIOR_SECONDARY": (m.SeniorSecondaryTermReport, m.SeniorSecondarySessionReport,
                         m.SeniorSecondaryResult, "senior-secondary"),
}
STATUSES = ("DRAFT", "APPROVED", "PUBLISHED")


class ResultsAccessTest(APITestCase):
    @classmethod
    def setUpTestData(cls):
        cls.school = cls.make_school("gaps-one")
        cls.other = cls.make_school("gaps-two")
        TenantSettings.objects.update_or_create(
            tenant=cls.school, defaults={"academics_tab_enabled": True})
        cls.session = AcademicSession.objects.create(
            tenant=cls.school, name="2026/2027", start_date=date(2026, 9, 7),
            end_date=date(2027, 7, 23), is_current=True)
        exam_type, _ = m.ExamType.objects.get_or_create(
            tenant=cls.school, code="exam", defaults={"name": "Exam"})
        cls.exams, cls.terms = {}, {}
        for n, status in enumerate(STATUSES, 1):
            term_type, _ = TermType.objects.get_or_create(
                tenant=cls.school, code=("FIRST_TERM", "SECOND_TERM", "THIRD_TERM")[n - 1],
                defaults={"name": f"Term {n}", "display_order": n})
            cls.terms[status] = Term.objects.create(
                tenant=cls.school, term_type=term_type, academic_session=cls.session,
                start_date=date(2026, 9, 7), end_date=date(2026, 12, 16))
            cls.exams[status] = m.ExamSession.objects.create(
                tenant=cls.school, name=f"Exam {n}", exam_type=exam_type,
                academic_session=cls.session, term=cls.terms[status],
                start_date=date(2026, 12, 1), end_date=date(2026, 12, 10))
        cls.grading = m.GradingSystem.objects.create(
            tenant=cls.school, name="Percent", grading_type="PERCENTAGE", max_score=100)
        cls.subject = Subject.objects.create(tenant=cls.school, name="Mathematics", code="MTH")

        cls.people, cls.reports, cls.session_reports, cls.rooms = {}, {}, {}, {}
        for n, (level, (Report, SessionReport, _, _)) in enumerate(LEVELS.items(), 1):
            education_level = EducationLevel.objects.filter(
                tenant=cls.school, level_type=level).first() or EducationLevel.objects.create(
                tenant=cls.school, name=level, code=level[:8].lower(), level_type=level)
            grade = Class.objects.create(
                tenant=cls.school, name=f"Class {level}", code=f"GAP{n}",
                education_level=education_level, grade_number=n, order=n)
            section = Section.objects.create(tenant=cls.school, class_grade=grade, name="A")
            cls.rooms[level] = Classroom.objects.create(
                tenant=cls.school, name=f"Room {level}", section=section,
                academic_session=cls.session, term=cls.terms["DRAFT"])
            student_user = cls.make_user(f"kid{n}", "student", cls.school)
            student = Student.objects.create(
                tenant=cls.school, user=student_user, gender="F",
                date_of_birth=date(2015, 1, 1), student_class=grade)
            StudentEnrollment.objects.create(
                tenant=cls.school, student=student, classroom=cls.rooms[level])
            parent_user = cls.make_user(f"mum{n}", "parent", cls.school)
            parent = ParentProfile.objects.create(tenant=cls.school, user=parent_user)
            ParentStudentRelationship.objects.create(
                tenant=cls.school, parent=parent, student=student, relationship="Mother")
            cls.people[level] = (student, student_user, parent_user)
            cls.reports[level] = {
                status: Report.objects.create(
                    tenant=cls.school, student=student,
                    exam_session=cls.exams[status], status=status)
                for status in STATUSES}
            cls.session_reports[level] = SessionReport.objects.create(
                tenant=cls.school, student=student, academic_session=cls.session, status="DRAFT")
        for level, reports in cls.reports.items():
            for status, report in reports.items():
                type(report).objects.filter(pk=report.pk).update(status=status)

        cls.admin = cls.make_user("boss", "superadmin", cls.school)
        cls.primary_admin = cls.make_user("prihead", "primary_admin", cls.school)
        cls.teacher = cls.make_teacher("priteach")
        cls.rooms["PRIMARY"].class_teacher = cls.teacher
        cls.rooms["PRIMARY"].save()
        cls.stranger = cls.make_user("stranger", "student", cls.other)
        cls.other_admin = cls.make_user("otherboss", "superadmin", cls.other)

    @staticmethod
    def make_school(slug):
        return Tenant.objects.create(
            name=slug, slug=slug, status="active", is_active=True, owner_email=f"{slug}@example.com")

    @staticmethod
    def make_user(name, role, school):
        return User.objects.create_user(
            username=name, email=f"{name}@example.com", first_name=name, last_name="Test",
            role=role, password=None, is_active=True, tenant=school)

    @classmethod
    def make_teacher(cls, name):
        return Teacher.objects.create(
            tenant=cls.school, user=cls.make_user(name, "teacher", cls.school), employee_id=name)

    def call(self, user, method, path, data=None, fmt="json"):
        self.client.force_authenticate(user)
        kwargs = {"HTTP_X_TENANT_SLUG": user.tenant.slug}
        if method != "get":
            kwargs["format"] = fmt
        return getattr(self.client, method)(B + path, data, **kwargs)

    def opens(self, user, level, report, session=False):
        kind = "session" if session else "term"
        with patch.object(ReportGenerator, "generate_pdf", lambda *a, **k: HttpResponse("pdf")):
            status = self.call(
                user, "get",
                f"report-generation/download-{kind}-report/"
                f"?report_id={report.pk}&education_level={level}").status_code
        self.assertIn(status, (200, 404))
        return status == 200

    # -- Changing results --------------------------------------------------

    def test_families_cannot_change_a_report_card(self):
        for level, (_, _, _, path) in LEVELS.items():
            _, *family = self.people[level]
            report = self.reports[level]["PUBLISHED"]
            url = f"{path}/term-reports/{report.pk}/"
            for user in family:
                with self.subTest(level=level, role=user.role):
                    self.assertEqual(self.call(user, "patch", url, {
                        "head_teacher_remark": "Excellent", "times_present": 99}).status_code, 403)
                    self.assertEqual(self.call(user, "put", url, {}).status_code, 403)
                    self.assertEqual(self.call(user, "delete", url).status_code, 403)
                    self.assertEqual(self.call(user, "get", url).status_code, 200)
            report.refresh_from_db()
            self.assertEqual(report.head_teacher_remark or "", "")

    def test_families_cannot_create_anything(self):
        student, *family = self.people["PRIMARY"]
        exam = self.exams["PUBLISHED"]
        body = {"student": student.pk, "subject": self.subject.pk, "exam_session": exam.pk,
                "grading_system": self.grading.pk, "academic_session": self.session.pk,
                "term": exam.term_id, "name": "x", "comment": "x", "comment_type": "GENERAL"}
        paths = [f"{path}/{kind}/" for *_, path in LEVELS.values()
                 for kind in ("results", "term-reports", "session-reports")]
        paths += ["student-results/", "student-term-results/", "result-comments/", "result-sheets/",
                  "assessment-scores/", "grading-systems/", "grades/", "assessment-components/",
                  "assessment-types/", "exam-types/", "exam-sessions/", "scoring-configurations/",
                  "trait-fields/", "result-templates/", "import-export/import_results/",
                  "professional-assignment/upload-signature/",
                  "head-teacher-assignment/upload-head-signature/",
                  "head-teacher-assignment/update-head-remark/",
                  "bulk-operations/bulk_publish_results/", "primary/term-reports/get-or-create/"]
        for user in family:
            for path in paths:
                with self.subTest(role=user.role, path=path):
                    fmt = "multipart" if "assignment" in path else "json"
                    self.assertEqual(self.call(user, "post", path, body, fmt).status_code, 403)

    def test_staff_can_still_work_on_a_report_card(self):
        draft = self.reports["PRIMARY"]["DRAFT"]
        for user in (self.admin, self.primary_admin, self.teacher.user):
            with self.subTest(role=user.role):
                response = self.call(user, "patch", f"primary/term-reports/{draft.pk}/", {
                    "class_teacher_remark": f"by {user.role}"})
                self.assertEqual(response.status_code, 200, response.content)
                draft.refresh_from_db()
                self.assertEqual(draft.class_teacher_remark, f"by {user.role}")

    def test_only_admins_touch_the_head_teachers_signature_and_remark(self):
        upload = "head-teacher-assignment/upload-head-signature/"
        self.assertEqual(self.call(self.teacher.user, "post", upload, {}, "multipart").status_code, 403)
        for user in (self.admin, self.primary_admin):
            self.assertEqual(self.call(user, "post", upload, {}, "multipart").status_code, 400)
        report = self.reports["PRIMARY"]["APPROVED"]
        body = {"term_report_id": str(report.pk), "education_level": "PRIMARY",
                "head_teacher_remark": "A very good term. She has worked hard in every subject; keep it up."}
        url = "head-teacher-assignment/update-head-remark/"
        self.assertEqual(self.call(self.other_admin, "post", url, body, "multipart").status_code, 404)
        self.assertEqual(self.call(self.primary_admin, "post", url, body, "multipart").status_code, 200)

    # -- Opening report cards ----------------------------------------------

    def test_families_open_only_their_own_published_report_cards(self):
        for level in LEVELS:
            _, student, parent = self.people[level]
            classmate = self.people["PRIMARY" if level != "PRIMARY" else "NURSERY"][1]
            for status, report in self.reports[level].items():
                with self.subTest(level=level, status=status):
                    published = status == "PUBLISHED"
                    self.assertEqual(self.opens(student, level, report), published)
                    self.assertEqual(self.opens(parent, level, report), published)
                    self.assertFalse(self.opens(classmate, level, report))
                    self.assertFalse(self.opens(self.stranger, level, report))
                    self.assertFalse(self.opens(self.other_admin, level, report))
                    self.assertTrue(self.opens(self.admin, level, report))

    def test_staff_open_their_own_section_or_classes(self):
        for user in (self.primary_admin, self.teacher.user):
            for level in LEVELS:
                with self.subTest(role=user.role, level=level):
                    self.assertEqual(
                        self.opens(user, level, self.reports[level]["DRAFT"]), level == "PRIMARY")

    def test_a_parent_waits_for_the_academics_tab(self):
        TenantSettings.objects.filter(tenant=self.school).update(academics_tab_enabled=False)
        report = self.reports["PRIMARY"]["PUBLISHED"]
        self.assertFalse(self.opens(self.people["PRIMARY"][2], "PRIMARY", report))

    def test_session_report_cards_follow_the_same_rule(self):
        for level in LEVELS:
            _, student, parent = self.people[level]
            report = self.session_reports[level]
            with self.subTest(level=level):
                for user in (student, parent, self.stranger, self.other_admin):
                    self.assertFalse(self.opens(user, level, report, session=True))
                type(report).objects.filter(pk=report.pk).update(status="PUBLISHED")
                self.assertFalse(self.opens(self.stranger, level, report, session=True))

    def test_checking_a_report_says_nothing_about_a_hidden_one(self):
        report = self.reports["PRIMARY"]["DRAFT"]
        url = "report-generation/verify-report/?education_level=PRIMARY&report_id="
        for user in (self.people["PRIMARY"][1], self.stranger, self.other_admin):
            response = self.call(user, "get", f"{url}{report.pk}")
            self.assertEqual(response.status_code, 404)
            self.assertNotIn("student", response.json())
        self.assertEqual(self.call(self.admin, "get", f"{url}{report.pk}").json()["status"], "DRAFT")
        self.assertEqual(self.call(self.admin, "get", f"{url}not-an-id").status_code, 404)

    # -- Lists and figures about everyone ----------------------------------

    def test_reports_awaiting_review_are_for_the_schools_admins(self):
        exam = self.exams["APPROVED"].pk
        url = f"head-teacher-assignment/pending-reviews/?exam_session={exam}"
        for user in (*self.people["PRIMARY"][1:], self.teacher.user, self.stranger):
            self.assertEqual(self.call(user, "get", url).status_code, 403)
        self.assertEqual(self.call(self.admin, "get", url).json()["total_pending"], 4)
        section = self.call(self.primary_admin, "get", url).json()["pending_reviews"]
        self.assertEqual([r["education_level"] for r in section], ["PRIMARY"])
        # Another school's admin reaches neither this session nor its reports.
        self.assertEqual(self.call(self.other_admin, "get", url).status_code, 400)

    def test_statistics_are_for_staff_of_the_school(self):
        exam = self.exams["APPROVED"].pk
        student = self.people["PRIMARY"][0]
        result = m.PrimaryResult.objects.create(
            tenant=self.school, student=student, subject=self.subject,
            exam_session=self.exams["APPROVED"], grading_system=self.grading)
        m.PrimaryResult.objects.filter(pk=result.pk).update(status="APPROVED")
        summary = f"analytics/result_summary/?exam_session_id={exam}"
        subjects = f"analytics/subject_performance/?exam_session_id={exam}&education_level=PRIMARY"
        for user in (*self.people["PRIMARY"][1:], self.stranger):
            for url in (summary, subjects):
                self.assertEqual(self.call(user, "get", url).status_code, 403)
        for user, count in ((self.admin, 1), (self.teacher.user, 1), (self.other_admin, 0)):
            self.assertEqual(self.call(user, "get", summary).json()["total_results"], count)
            self.assertEqual(len(self.call(user, "get", subjects).json()), count)

    def test_old_term_results_show_a_student_only_published_ones(self):
        student, user, _ = self.people["PRIMARY"]
        for status in STATUSES:
            m.StudentTermResult.objects.create(
                tenant=self.school, student=student, academic_session=self.session,
                term=self.terms[status], status=status)
        rows = self.call(user, "get", "student-term-results/").json()
        rows = rows["results"] if isinstance(rows, dict) else rows
        self.assertEqual([r["status"] for r in rows], ["PUBLISHED"])

    def test_exporting_is_for_admins(self):
        for user in (*self.people["PRIMARY"][1:], self.teacher.user, self.stranger):
            self.assertEqual(
                self.call(user, "post", "import-export/export_results/", {}).status_code, 403)
        self.assertEqual(
            self.call(self.admin, "post", "import-export/export_results/", {}).status_code, 400)
