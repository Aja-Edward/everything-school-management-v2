"""
A pupil's photo is optional and only the school's admins set it: through
/students/<id>/photo/ (Edit Student). Students and parents can't, not even
through their own profile, which the report card falls back to.
"""

from datetime import date
from types import SimpleNamespace
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import SimpleTestCase, override_settings
from rest_framework.test import APITestCase

from academics.models import EducationLevel
from classroom.models import Class
from students.models import Student
from tenants.models import Tenant

User = get_user_model()

UPLOADED = "https://res.cloudinary.com/demo/image/upload/v1/student_photos/photo-school/student_1.jpg"


def png(name="pupil.png", size=None, content_type="image/png"):
    body = b"\x89PNG\r\n\x1a\n" + b"0" * (size or 100)
    return SimpleUploadedFile(name, body, content_type=content_type)


@patch("cloudinary.uploader.upload", return_value={"secure_url": UPLOADED})
class StudentPhotoTest(APITestCase):
    def setUp(self):
        self.school = self.make_school("Photo School", "photo-school")
        level, _ = EducationLevel.objects.update_or_create(
            tenant=self.school, code="primary",
            defaults={"name": "Primary", "level_type": "PRIMARY"})
        self.primary_1 = Class.objects.create(
            tenant=self.school, name="Primary 1 (photo)", code="PRIMARY_1_PHOTO",
            education_level=level, grade_number=1, order=1)
        pupil_user = self.make_user("photo_pupil", "student")
        self.student = Student.objects.create(
            user=pupil_user, gender="F", date_of_birth=date(2016, 3, 1),
            student_class=self.primary_1, tenant=self.school)
        self.url = f"/api/students/students/{self.student.id}/photo/"

    def make_school(self, name, slug):
        return Tenant.objects.create(
            name=name, slug=slug, status="active", is_active=True,
            owner_email=f"owner@{slug}.example.com")

    def make_user(self, username, role, school=None, **extra):
        return User.objects.create_user(
            username=username, email=f"{username}@example.com", role=role,
            password="testpass123", is_active=True, tenant=school or self.school, **extra)

    def as_user(self, user, school=None):
        self.client.force_authenticate(user=user)
        return dict(HTTP_X_TENANT_SLUG=(school or self.school).slug)

    def upload(self, headers, photo=None):
        return self.client.post(self.url, {"photo": photo or png()}, format="multipart", **headers)

    def test_school_admin_adds_changes_and_removes_a_photo(self, upload):
        headers = self.as_user(self.make_user("photo_admin", "admin", is_staff=True))

        r = self.upload(headers)
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(r.json()["profile_picture"], UPLOADED)
        self.student.refresh_from_db()
        self.assertEqual(self.student.profile_picture, UPLOADED)
        # Stored small, one file per pupil, in the school's own folder.
        kwargs = upload.call_args.kwargs
        self.assertEqual(kwargs["folder"], "student_photos/photo-school")
        self.assertEqual(kwargs["public_id"], f"student_{self.student.id}")
        self.assertTrue(kwargs["overwrite"])

        r = self.client.delete(self.url, **headers)
        self.assertEqual(r.status_code, 200, r.content)
        self.student.refresh_from_db()
        self.assertIsNone(self.student.profile_picture)

    def test_school_admin_without_staff_flag_can_set_a_photo(self, upload):
        """The super-admin-only restriction is gone: a school's own admin role is enough."""
        headers = self.as_user(self.make_user("photo_superadmin", "superadmin"))
        self.assertEqual(self.upload(headers).status_code, 200)

    def test_section_admin_of_the_pupils_level_can_set_a_photo(self, upload):
        headers = self.as_user(self.make_user("photo_primary_admin", "primary_admin"))
        self.assertEqual(self.upload(headers).status_code, 200)

    def test_students_and_parents_are_refused(self, upload):
        for username, role in (("photo_self", "student"), ("photo_parent", "parent")):
            with self.subTest(role=role):
                headers = self.as_user(self.make_user(username, role))
                self.assertEqual(self.upload(headers).status_code, 403)
                self.assertEqual(self.client.delete(self.url, **headers).status_code, 403)
        upload.assert_not_called()
        self.student.refresh_from_db()
        self.assertFalse(self.student.profile_picture)

    def test_teacher_is_refused(self, upload):
        headers = self.as_user(self.make_user("photo_teacher", "teacher"))
        self.assertEqual(self.upload(headers).status_code, 403)
        upload.assert_not_called()

    def test_another_schools_admin_is_refused(self, upload):
        other = self.make_school("Other Photo School", "other-photo-school")
        headers = self.as_user(self.make_user("other_admin", "admin", school=other, is_staff=True), other)
        self.assertIn(self.upload(headers).status_code, (403, 404))
        upload.assert_not_called()

    def test_not_an_image_or_too_large_is_refused(self, upload):
        headers = self.as_user(self.make_user("photo_admin2", "admin", is_staff=True))
        r = self.upload(headers, png("notes.pdf", content_type="application/pdf"))
        self.assertEqual(r.status_code, 400)
        r = self.upload(headers, png(size=9 * 1024 * 1024))
        self.assertEqual(r.status_code, 400)
        r = self.client.post(self.url, {}, format="multipart", **headers)
        self.assertEqual(r.status_code, 400)
        upload.assert_not_called()

    def test_failed_upload_leaves_the_photo_unchanged(self, upload):
        upload.side_effect = RuntimeError("cloudinary down")
        headers = self.as_user(self.make_user("photo_admin3", "admin", is_staff=True))
        self.assertEqual(self.upload(headers).status_code, 502)
        self.student.refresh_from_db()
        self.assertFalse(self.student.profile_picture)

    def test_pupil_without_a_photo_still_loads(self, upload):
        headers = self.as_user(self.make_user("photo_admin4", "admin", is_staff=True))
        r = self.client.get(f"/api/students/students/{self.student.id}/", **headers)
        self.assertEqual(r.status_code, 200, r.content)
        self.assertIsNone(r.json()["profile_picture"])

    def test_students_and_parents_cannot_set_their_own_profile_photo(self, upload):
        for username, role in (("own_pupil", "student"), ("own_parent", "parent")):
            with self.subTest(role=role):
                # Verified, so the upload gets past the email check to the photo rule.
                headers = self.as_user(self.make_user(username, role, email_verified=True))
                r = self.client.patch(
                    "/api/profiles/profiles/1/", {"profile_picture": UPLOADED}, format="json", **headers)
                self.assertEqual(r.status_code, 403, r.content)
                self.assertIn("Only the school's admins", r.json().get("error", ""))
                r = self.client.post(
                    "/api/profiles/profiles/upload_profile_picture/", {"profile_picture": png()},
                    format="multipart", **headers)
                self.assertEqual(r.status_code, 403, r.content)
                self.assertIn("Only the school's admins", r.json().get("error", ""))


class PhotoStorageTest(SimpleTestCase):
    """
    Photos live on Cloudinary, never the web server's disk: Django ignores
    DEFAULT_FILE_STORAGE since 5.1, and each deploy wipes that disk.
    """

    def test_profile_photos_go_to_cloudinary_outside_development(self):
        from cloudinary_storage.storage import MediaCloudinaryStorage
        from userprofile.models import profile_picture_storage

        with override_settings(DEBUG=False):
            self.assertIsInstance(profile_picture_storage(), MediaCloudinaryStorage)

    def test_report_prints_the_profile_photo_as_a_full_link(self):
        from result.report_generation import ReportGenerator

        class StoredPhoto:
            url = UPLOADED

            def __bool__(self):
                return True

            def __str__(self):
                return "profile_pics/2026/12/pupil.jpg"

        user = SimpleNamespace(profile_picture=None,
                               profile=SimpleNamespace(profile_picture=StoredPhoto()))
        pupil = SimpleNamespace(profile_picture=None, user=user)

        self.assertEqual(ReportGenerator.get_student_picture(None, pupil), UPLOADED)
