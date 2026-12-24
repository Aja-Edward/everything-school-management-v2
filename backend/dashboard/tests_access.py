"""Whose student or teacher dashboard a signed-in user may load by id."""
from rest_framework.test import APITestCase

from assignment.tests import School
from classroom.models import ClassroomCoTeacher, ClassroomTeacherAssignment, StudentEnrollment


class DashboardRecordsAccessTest(APITestCase):
    def setUp(self):
        self.school = School("records-one")
        self.child = self.school.jss1_child
        self.child.student_class = self.school.jss1.section.class_grade
        self.child.save()

    def status(self, user, whose, record_id, part="extended"):
        self.client.force_authenticate(user)
        return self.client.get(
            f"/api/dashboard/{whose}/{record_id}/{part}/",
            HTTP_X_TENANT_SLUG=self.school.slug).status_code

    def sees_child(self, user):
        return self.status(user, "student", self.child.id) == 200

    def test_a_student_sees_only_their_own(self):
        self.assertTrue(self.sees_child(self.child.user))
        other = self.school.jss2_child.user
        self.assertEqual(self.status(other, "student", self.child.id), 403)
        self.assertEqual(self.status(other, "student", self.child.id, "summary"), 403)

    def test_a_parent_is_sent_to_their_own_dashboard(self):
        for parent in (self.school.jss1_parent, self.school.jss2_parent):
            self.assertEqual(self.status(parent.user, "student", self.child.id), 403)

    def test_only_teachers_of_the_class_see_a_student(self):
        self.assertTrue(self.sees_child(self.school.form_teacher.user))
        self.assertTrue(self.sees_child(self.school.maths_teacher.user))
        self.assertFalse(self.sees_child(self.school.jss2_teacher.user))
        ClassroomCoTeacher.objects.create(
            tenant=self.school.tenant, classroom=self.school.jss1, teacher=self.school.jss2_teacher)
        self.assertTrue(self.sees_child(self.school.jss2_teacher.user))

    def test_access_ends_with_the_assignment_or_the_enrolment(self):
        ClassroomTeacherAssignment.objects.filter(
            teacher=self.school.maths_teacher).update(is_active=False)
        self.assertFalse(self.sees_child(self.school.maths_teacher.user))
        StudentEnrollment.objects.filter(student=self.child).update(is_active=False)
        self.assertFalse(self.sees_child(self.school.form_teacher.user))

    def test_admins_see_students_within_their_section(self):
        for role, allowed in (
            ("superadmin", True), ("admin", True), ("secondary_admin", True),
            ("junior_secondary_admin", True), ("senior_secondary_admin", False),
            ("primary_admin", False), ("nursery_admin", False),
        ):
            with self.subTest(role=role):
                self.assertEqual(self.sees_child(self.school.user(f"x_{role}", role)), allowed)

    def test_a_teacher_dashboard_is_for_the_teacher_and_admins(self):
        teacher = self.school.maths_teacher
        for part in ("summary", "extended"):
            for user in (teacher.user, self.school.admin, self.school.user(f"pri_{part}", "primary_admin")):
                self.assertEqual(self.status(user, "teacher", teacher.id, part), 200)
            for user in (self.child.user, self.school.jss1_parent.user, self.school.form_teacher.user):
                self.assertEqual(self.status(user, "teacher", teacher.id, part), 403)

    def test_a_teacher_dashboard_loads_without_an_id(self):
        self.client.force_authenticate(self.school.maths_teacher.user)
        response = self.client.get(
            "/api/dashboard/teacher/summary/", HTTP_X_TENANT_SLUG=self.school.slug)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["teacher"]["id"], self.school.maths_teacher.id)

    def test_another_school_is_out_of_reach(self):
        outside = School("records-two")
        for user in (outside.admin, outside.form_teacher.user, outside.jss1_child.user):
            self.assertEqual(self.status(user, "student", self.child.id), 403)
            self.assertEqual(self.status(user, "teacher", self.school.maths_teacher.id), 403)
        # Nor through your own school with the other school's number.
        self.assertEqual(self.status(self.school.form_teacher.user, "student", outside.jss1_child.id), 403)
