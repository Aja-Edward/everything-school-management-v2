"""
The platform's seasonal decoration: one setting for every school's public
pages, edited only by platform admins, shown inside the landing payload.
"""
from datetime import date, timedelta
from unittest import mock

from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase
from django.utils import timezone
from rest_framework.test import APITestCase

from schoolSettings.models import TenantLandingPage
from tenants.models import SeasonalDecoration, Tenant

User = get_user_model()

ADMIN_URL = "/api/tenants/seasonal-decoration/"
IMAGE_URL = "/api/tenants/seasonal-decoration/image/"
LANDING_URL = "/api/school-settings/landing/"
HAT = "https://res.cloudinary.com/demo/image/upload/v1/platform/seasonal/hat.png"


class PublicPayloadTest(TestCase):
    def setUp(self):
        cache.clear()

    def test_nothing_shows_by_default(self):
        self.assertIsNone(SeasonalDecoration.public_payload())

    def test_switched_on_with_an_image_shows(self):
        SeasonalDecoration.objects.create(is_enabled=True, image_url=HAT, message=" Merry Christmas ")
        self.assertEqual(
            SeasonalDecoration.public_payload(),
            {"image_url": HAT, "message": "Merry Christmas"},
        )

    def test_switched_off_shows_nothing(self):
        SeasonalDecoration.objects.create(is_enabled=False, image_url=HAT, message="Hi")
        self.assertIsNone(SeasonalDecoration.public_payload())

    def test_switched_on_but_empty_shows_nothing(self):
        SeasonalDecoration.objects.create(is_enabled=True)
        self.assertIsNone(SeasonalDecoration.public_payload())

    def test_dates_bound_it(self):
        today = date(2026, 12, 20)
        SeasonalDecoration.objects.create(
            is_enabled=True, image_url=HAT,
            starts_on=date(2026, 12, 15), ends_on=date(2026, 12, 26),
        )
        self.assertIsNone(SeasonalDecoration.public_payload(date(2026, 12, 14)))
        self.assertIsNotNone(SeasonalDecoration.public_payload(date(2026, 12, 15)))
        self.assertIsNotNone(SeasonalDecoration.public_payload(today))
        self.assertIsNotNone(SeasonalDecoration.public_payload(date(2026, 12, 26)))
        self.assertIsNone(SeasonalDecoration.public_payload(date(2026, 12, 27)))

    def test_is_cached_and_saving_clears_the_cache(self):
        obj = SeasonalDecoration.load()
        obj.is_enabled = True
        obj.image_url = HAT
        obj.save()
        SeasonalDecoration.public_payload()
        with self.assertNumQueries(0):
            self.assertIsNotNone(SeasonalDecoration.public_payload())
        obj.is_enabled = False
        obj.save()
        self.assertIsNone(SeasonalDecoration.public_payload())

    def test_is_a_singleton(self):
        SeasonalDecoration(message="a").save()
        SeasonalDecoration(message="b").save()
        self.assertEqual(SeasonalDecoration.objects.count(), 1)
        self.assertEqual(SeasonalDecoration.load().message, "b")


class LandingPayloadTest(APITestCase):
    def setUp(self):
        cache.clear()
        self.school = Tenant.objects.create(
            name="Seasonal School", slug="seasonal-school", status="active",
            is_active=True, owner_email="seasonal@example.com",
        )
        TenantLandingPage.objects.get_or_create(tenant=self.school)
        self.headers = {"HTTP_X_TENANT_SLUG": self.school.slug}

    def test_landing_carries_null_when_off(self):
        response = self.client.get(LANDING_URL, **self.headers)
        self.assertEqual(response.status_code, 200)
        self.assertIsNone(response.json()["seasonal"])

    def test_exempt_school_gets_nothing(self):
        other = Tenant.objects.create(
            name="Other", slug="other-seasonal", status="active",
            is_active=True, owner_email="o@example.com",
        )
        TenantLandingPage.objects.get_or_create(tenant=other)
        obj = SeasonalDecoration.objects.create(is_enabled=True, image_url=HAT, message="Merry Christmas")
        obj.exempt_schools.add(self.school)
        SeasonalDecoration.clear_cache()
        response = self.client.get(LANDING_URL, **self.headers)
        self.assertIsNone(response.json()["seasonal"])
        response = self.client.get(LANDING_URL, HTTP_X_TENANT_SLUG=other.slug)
        self.assertEqual(response.json()["seasonal"]["message"], "Merry Christmas")

    def test_landing_carries_the_decoration_when_on(self):
        SeasonalDecoration.objects.create(is_enabled=True, image_url=HAT, message="Eid Mubarak")
        response = self.client.get(LANDING_URL, **self.headers)
        self.assertEqual(response.json()["seasonal"], {"image_url": HAT, "message": "Eid Mubarak"})


class AdminEndpointTest(APITestCase):
    def setUp(self):
        cache.clear()
        self.platform_admin = User.objects.create_user(
            username="plat", email="plat@example.com", password="pw-123456",
            is_superuser=True, is_staff=True, role="superadmin",
        )
        self.platform_admin.is_active = True
        self.platform_admin.save()
        self.school = Tenant.objects.create(
            name="Other School", slug="other-school", status="active",
            is_active=True, owner_email="other@example.com",
        )
        self.school_admin = User.objects.create_user(
            username="schooladmin", email="sa@example.com", password="pw-123456",
            role="superadmin", tenant=self.school,
        )
        self.school_admin.is_active = True
        self.school_admin.save()

    def test_anonymous_cannot_read_or_edit(self):
        self.assertIn(self.client.get(ADMIN_URL).status_code, (401, 403))
        self.assertIn(self.client.patch(ADMIN_URL, {"is_enabled": True}, format="json").status_code, (401, 403))

    def test_school_admin_cannot_edit(self):
        self.client.force_authenticate(self.school_admin)
        response = self.client.patch(
            ADMIN_URL, {"is_enabled": True}, format="json",
            HTTP_X_TENANT_SLUG=self.school.slug,
        )
        self.assertIn(response.status_code, (401, 403))
        self.assertFalse(SeasonalDecoration.load().is_enabled)

    def test_platform_admin_edits_it(self):
        self.client.force_authenticate(self.platform_admin)
        today = timezone.localdate()
        response = self.client.patch(ADMIN_URL, {
            "is_enabled": True, "message": "  Merry Christmas from all of us ",
            "image_url": HAT,
            "starts_on": str(today - timedelta(days=1)), "ends_on": str(today + timedelta(days=1)),
        }, format="json")
        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(response.json()["message"], "Merry Christmas from all of us")
        self.assertTrue(response.json()["is_showing"])
        self.assertEqual(SeasonalDecoration.public_payload()["message"], "Merry Christmas from all of us")

        response = self.client.patch(ADMIN_URL, {"is_enabled": False}, format="json")
        self.assertFalse(response.json()["is_showing"])
        self.assertIsNone(SeasonalDecoration.public_payload())

    def test_platform_admin_exempts_schools(self):
        self.client.force_authenticate(self.platform_admin)
        self.client.patch(ADMIN_URL, {"is_enabled": True, "message": "Eid Mubarak"}, format="json")
        # Warm the cache, so the exempt list must clear it.
        self.assertIsNotNone(SeasonalDecoration.public_payload(tenant=self.school))

        response = self.client.patch(ADMIN_URL, {"exempt_schools": [str(self.school.pk)]}, format="json")
        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(response.json()["exempt_schools"], [str(self.school.pk)])
        self.assertIn({"id": str(self.school.pk), "name": "Other School"}, response.json()["schools"])
        self.assertIsNone(SeasonalDecoration.public_payload(tenant=self.school))
        # Other schools, and the payload with no school given, still show it.
        self.assertIsNotNone(SeasonalDecoration.public_payload())

        self.client.patch(ADMIN_URL, {"exempt_schools": []}, format="json")
        self.assertIsNotNone(SeasonalDecoration.public_payload(tenant=self.school))

    def test_rejects_an_unknown_school(self):
        self.client.force_authenticate(self.platform_admin)
        response = self.client.patch(
            ADMIN_URL, {"exempt_schools": ["00000000-0000-0000-0000-000000000000"]}, format="json")
        self.assertEqual(response.status_code, 400)

    def test_rejects_an_outside_image_link(self):
        self.client.force_authenticate(self.platform_admin)
        response = self.client.patch(ADMIN_URL, {"image_url": "https://evil.example.com/x.png"}, format="json")
        self.assertEqual(response.status_code, 400)

    def test_rejects_end_before_start(self):
        self.client.force_authenticate(self.platform_admin)
        response = self.client.patch(ADMIN_URL, {"starts_on": "2026-12-20", "ends_on": "2026-12-10"}, format="json")
        self.assertEqual(response.status_code, 400)

    @mock.patch("tenants.views.cloudinary.uploader.upload")
    def test_upload_and_remove_image(self, upload):
        upload.return_value = {"secure_url": HAT}
        self.client.force_authenticate(self.platform_admin)
        image = SimpleUploadedFile("hat.png", b"\x89PNG\r\n\x1a\n" + b"0" * 64, content_type="image/png")
        response = self.client.post(IMAGE_URL, {"image": image}, format="multipart")
        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(SeasonalDecoration.load().image_url, HAT)

        response = self.client.delete(IMAGE_URL)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(SeasonalDecoration.load().image_url, "")

    def test_upload_refuses_non_images_and_big_files(self):
        self.client.force_authenticate(self.platform_admin)
        bad = SimpleUploadedFile("x.txt", b"hello", content_type="text/plain")
        self.assertEqual(self.client.post(IMAGE_URL, {"image": bad}, format="multipart").status_code, 400)
        big = SimpleUploadedFile("big.png", b"0" * (1024 * 1024 + 1), content_type="image/png")
        self.assertEqual(self.client.post(IMAGE_URL, {"image": big}, format="multipart").status_code, 400)

    def test_school_admin_cannot_upload(self):
        self.client.force_authenticate(self.school_admin)
        image = SimpleUploadedFile("hat.png", b"x", content_type="image/png")
        response = self.client.post(IMAGE_URL, {"image": image}, format="multipart",
                                    HTTP_X_TENANT_SLUG=self.school.slug)
        self.assertIn(response.status_code, (401, 403))
