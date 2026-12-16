"""
A teacher logs professional development, attaches the certificate, and the
school's admins review it. Each side hears about the other's step in their
bell: admins when a record comes in for review, the teacher when it is
approved or sent back.
"""

from unittest.mock import patch

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase
from rest_framework import status
from rest_framework.test import APIClient

from inbox.models import Notification, NotificationKind
from teacher.models import ProfessionalDevelopment, Teacher
from tenants.models import Tenant
from users.models import CustomUser

PD = "/api/teachers/professional-development/"
UPLOAD = f"{PD}upload-certificate/"
CERT_URL = "https://res.cloudinary.com/demo/raw/upload/pd-certificates/cert.pdf"


class ProfessionalDevelopmentFlowTest(TestCase):
    client_class = APIClient

    def setUp(self):
        self.school = self.make_school("hill-school")
        self.admin = self.make_user("head", "superadmin", self.school, is_staff=True)
        self.teacher_user = self.make_user("ada", "teacher", self.school)
        self.teacher = Teacher.objects.create(user=self.teacher_user, employee_id="EMP-1", tenant=self.school)

    def make_school(self, slug):
        return Tenant.objects.create(name=slug.title(), slug=slug, status="active", is_active=True,
                                     owner_email=f"owner@{slug}.example.com")

    def make_user(self, name, role, school, **extra):
        return CustomUser.objects.create_user(
            username=f"{name}_{school.slug}", email=f"{name}@{school.slug}.example.com", password=None,
            role=role, first_name=name.title(), last_name="Test", is_active=True, tenant=school, **extra)

    def as_user(self, user, method, path, data=None, school=None, fmt="json"):
        self.client.force_authenticate(user=user)
        return getattr(self.client, method)(
            path, data or {}, format=fmt, HTTP_X_TENANT_SLUG=(school or self.school).slug)

    def log_pd(self, **overrides):
        data = {"title": "Phonics workshop", "dev_type": "workshop", "date_completed": "2026-11-20"}
        data.update(overrides)
        return self.as_user(self.teacher_user, "post", PD, data)

    def review(self, record_id, action, reason=""):
        return self.as_user(self.admin, "post", f"{PD}{record_id}/review/",
                            {"action": action, "rejection_reason": reason})

    def bell(self, user, kind):
        return list(Notification.objects.filter(recipient=user, kind=kind))

    # ── certificate upload ──────────────────────────────────────────────────

    @patch("teacher.pd_views._upload_certificate", return_value=CERT_URL)
    def test_a_teacher_can_upload_a_certificate(self, upload):
        pdf = SimpleUploadedFile("certificate.pdf", b"%PDF-1.4 test", content_type="application/pdf")

        response = self.as_user(self.teacher_user, "post", UPLOAD, {"file": pdf}, fmt="multipart")

        self.assertEqual(response.status_code, status.HTTP_201_CREATED, response.data)
        self.assertEqual(response.data["url"], CERT_URL)
        self.assertEqual(upload.call_args.args[1], self.school)

    @patch("teacher.pd_views._upload_certificate", return_value=CERT_URL)
    def test_a_photo_of_the_certificate_is_accepted(self, upload):
        jpg = SimpleUploadedFile("certificate.JPG", b"\xff\xd8\xff", content_type="image/jpeg")

        response = self.as_user(self.teacher_user, "post", UPLOAD, {"file": jpg}, fmt="multipart")

        self.assertEqual(response.status_code, status.HTTP_201_CREATED, response.data)

    @patch("teacher.pd_views._upload_certificate", return_value=CERT_URL)
    def test_other_file_types_are_refused(self, upload):
        exe = SimpleUploadedFile("certificate.exe", b"MZ", content_type="application/octet-stream")

        response = self.as_user(self.teacher_user, "post", UPLOAD, {"file": exe}, fmt="multipart")

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        upload.assert_not_called()

    @patch("teacher.pd_views._upload_certificate", return_value=CERT_URL)
    @patch("teacher.pd_views.MAX_CERTIFICATE_BYTES", 10)
    def test_a_file_over_the_limit_is_refused(self, upload):
        big = SimpleUploadedFile("certificate.pdf", b"x" * 11, content_type="application/pdf")

        response = self.as_user(self.teacher_user, "post", UPLOAD, {"file": big}, fmt="multipart")

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        upload.assert_not_called()

    @patch("teacher.pd_views._upload_certificate", side_effect=RuntimeError("cloudinary down"))
    def test_a_failed_upload_says_so(self, upload):
        pdf = SimpleUploadedFile("certificate.pdf", b"%PDF", content_type="application/pdf")

        response = self.as_user(self.teacher_user, "post", UPLOAD, {"file": pdf}, fmt="multipart")

        self.assertEqual(response.status_code, 502)

    def test_the_uploaded_link_is_saved_on_the_record(self):
        response = self.log_pd(certificate_url=CERT_URL)

        self.assertEqual(response.status_code, status.HTTP_201_CREATED, response.data)
        self.assertEqual(ProfessionalDevelopment.objects.get().certificate_url, CERT_URL)

    # ── admins hear about submissions ───────────────────────────────────────

    def test_logging_pd_puts_a_line_in_each_admins_bell(self):
        second_admin = self.make_user("deputy", "admin", self.school)

        response = self.log_pd()

        self.assertEqual(response.status_code, status.HTTP_201_CREATED, response.data)
        for admin in (self.admin, second_admin):
            lines = self.bell(admin, NotificationKind.PD_SUBMITTED)
            self.assertEqual(len(lines), 1)
            self.assertIn("Ada Test submitted", lines[0].title)
            self.assertIn("no certificate attached", lines[0].body)
            self.assertEqual(lines[0].link, "/admin/pd-review")
        self.assertEqual(self.bell(self.teacher_user, NotificationKind.PD_SUBMITTED), [])

    def test_admins_of_another_school_hear_nothing(self):
        other = self.make_school("rival-school")
        rival_admin = self.make_user("head", "superadmin", other)

        self.log_pd(certificate_url=CERT_URL)

        self.assertEqual(self.bell(rival_admin, NotificationKind.PD_SUBMITTED), [])
        self.assertNotIn("no certificate", self.bell(self.admin, NotificationKind.PD_SUBMITTED)[0].body)

    # ── the teacher hears the outcome ───────────────────────────────────────

    def test_approving_it_tells_the_teacher(self):
        record_id = self.log_pd(certificate_url=CERT_URL).data["id"]

        response = self.review(record_id, "approve")

        self.assertEqual(response.status_code, status.HTTP_200_OK, response.data)
        lines = self.bell(self.teacher_user, NotificationKind.PD_REVIEWED)
        self.assertEqual(len(lines), 1)
        self.assertIn("Approved", lines[0].title)
        self.assertEqual(lines[0].link, "/teacher/profile?tab=professional")

    def test_asking_for_the_certificate_tells_the_teacher_why(self):
        record_id = self.log_pd().data["id"]

        self.review(record_id, "reject", "Please attach your certificate.")

        line = self.bell(self.teacher_user, NotificationKind.PD_REVIEWED)[0]
        self.assertIn("Needs your attention", line.title)
        self.assertIn("Please attach your certificate.", line.body)

    def test_attaching_it_sends_the_record_back_for_review_and_tells_admins(self):
        record_id = self.log_pd().data["id"]
        self.review(record_id, "reject", "Please attach your certificate.")

        edited = self.as_user(self.teacher_user, "patch", f"{PD}{record_id}/", {"certificate_url": CERT_URL})

        self.assertEqual(edited.status_code, status.HTTP_200_OK, edited.data)
        self.assertEqual(edited.data["id"], record_id)
        self.assertEqual(edited.data["approval_status"], "pending")
        self.assertEqual(edited.data["certificate_url"], CERT_URL)
        lines = self.bell(self.admin, NotificationKind.PD_SUBMITTED)
        self.assertEqual(len(lines), 2)
        self.assertIn("updated", lines[0].title)

    def test_editing_a_pending_record_does_not_ping_admins_again(self):
        record_id = self.log_pd().data["id"]

        self.as_user(self.teacher_user, "patch", f"{PD}{record_id}/", {"provider": "SUBEB"})

        self.assertEqual(len(self.bell(self.admin, NotificationKind.PD_SUBMITTED)), 1)

    # ── admins logging on a teacher's behalf ────────────────────────────────

    def test_an_admin_cannot_log_pd_for_another_schools_teacher(self):
        other = self.make_school("rival-school")
        rival_user = self.make_user("bayo", "teacher", other)
        rival = Teacher.objects.create(user=rival_user, employee_id="EMP-9", tenant=other)

        response = self.as_user(self.admin, "post", PD, {
            "teacher": rival.id, "title": "x", "dev_type": "training", "date_completed": "2026-11-20",
        })

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertFalse(ProfessionalDevelopment.objects.exists())
