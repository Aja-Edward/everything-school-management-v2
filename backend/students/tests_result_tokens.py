"""
Generating result tokens for a term must not replace tokens students already
hold. Schools print and hand them out, so a second run (after new students
enrol) used to void every token in circulation.
"""
from datetime import date

from django.contrib.auth import get_user_model
from rest_framework.test import APITestCase

from academics.models import AcademicSession, EducationLevel, Term, TermType
from classroom.models import Class
from students.models import ResultCheckToken, Student
from tenants.models import Tenant

User = get_user_model()

URL = "/api/students/admin/generate-result-tokens/"


class GenerateResultTokensTest(APITestCase):
    def setUp(self):
        self.school = Tenant.objects.create(
            name="Token School", slug="token-school", status="active",
            is_active=True, owner_email="owner@token-school.example.com")
        level, _ = EducationLevel.objects.update_or_create(
            tenant=self.school, code="nursery",
            defaults={"name": "Nursery", "level_type": "NURSERY"})
        self.kg = Class.objects.create(
            tenant=self.school, name="KG (tok)", code="KG_TOK",
            education_level=level, grade_number=1, order=1)
        session = AcademicSession.objects.create(
            tenant=self.school, name="2026/2027", start_date=date(2026, 9, 7),
            end_date=date(2027, 7, 23), is_current=True)
        term_type, _ = TermType.objects.get_or_create(
            tenant=self.school, code="FT", defaults={"name": "First Term", "display_order": 1})
        self.term = Term.objects.create(
            tenant=self.school, term_type=term_type, academic_session=session,
            start_date=date(2026, 9, 7), end_date=date(2027, 1, 30), is_current=True)

        admin = User.objects.create_user(
            username="tok_admin", email="tok_admin@example.com", role="superadmin",
            password=None, is_active=True, is_staff=True, tenant=self.school)
        self.client.force_authenticate(user=admin)

    def add_student(self, n):
        user = User.objects.create_user(
            username=f"tok_stu_{n}", email=f"tok_stu_{n}@example.com", role="student",
            password=None, is_active=True, tenant=self.school,
            first_name=f"Pupil{n}", last_name="Test")
        return Student.objects.create(
            tenant=self.school, user=user, gender="F",
            date_of_birth=date(2022, 1, 1), student_class=self.kg)

    def generate(self):
        return self.client.post(
            URL, {"school_term_id": self.term.id}, format="json",
            HTTP_X_TENANT_SLUG=self.school.slug)

    def tokens(self):
        return dict(ResultCheckToken.objects.filter(
            school_term=self.term).values_list("student_id", "token"))

    def test_second_run_keeps_existing_tokens_and_adds_new_students(self):
        first_pupils = [self.add_student(i) for i in range(3)]
        response = self.generate()
        self.assertEqual(response.status_code, 201, response.data)
        self.assertEqual(response.data["tokens_created"], 3)
        before = self.tokens()

        # One token was already used to check results.
        used = ResultCheckToken.objects.get(student=first_pupils[0], school_term=self.term)
        used.mark_as_used()

        newcomer = self.add_student(99)
        response = self.generate()

        self.assertEqual(response.status_code, 201, response.data)
        self.assertEqual(response.data["tokens_created"], 1)
        self.assertEqual(response.data["tokens_skipped"], 3)
        self.assertEqual(response.data["tokens_updated"], 0)
        after = self.tokens()
        for pupil in first_pupils:
            self.assertEqual(after[pupil.id], before[pupil.id])
        self.assertIn(newcomer.id, after)
        used.refresh_from_db()
        self.assertTrue(used.is_used)
