"""
A school without a website yet answers the public landing endpoint with an
empty 200, not a 404.

Every visitor to such a school's homepage asks for its landing page. A 404
was logged in their browser console as an error, which Lighthouse counted
against the school's site, even though "not set up yet" is a normal state.
The frontend shows its "being set up" page when the body is empty.
"""
from rest_framework.test import APITestCase

from schoolSettings.models import TenantLandingPage
from tenants.models import Tenant

URL = "/api/school-settings/landing/"


class PublicLandingPageTest(APITestCase):
    def setUp(self):
        self.school = Tenant.objects.create(
            name="Landing School", slug="landing-school", status="active",
            is_active=True, owner_email="landing@example.com",
        )
        self.headers = {"HTTP_X_TENANT_SLUG": self.school.slug}

    def test_school_without_a_landing_page_gets_an_empty_200(self):
        TenantLandingPage.objects.filter(tenant=self.school).delete()
        response = self.client.get(URL, **self.headers)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.content, b"")

    def test_school_with_a_landing_page_gets_it(self):
        TenantLandingPage.objects.get_or_create(tenant=self.school)
        response = self.client.get(URL, **self.headers)
        self.assertEqual(response.status_code, 200)
        self.assertIn("sections", response.json())


class EnrollingBadgeAndStatsTest(APITestCase):
    """The hero's "Now Enrolling" badge shows only when a school turns it on,
    and the stats strip carries no figures the school did not enter."""

    def setUp(self):
        self.school = Tenant.objects.create(
            name="Badge School", slug="badge-school", status="active",
            is_active=True, owner_email="badge@example.com",
        )
        self.headers = {"HTTP_X_TENANT_SLUG": self.school.slug}
        self.page, _ = TenantLandingPage.objects.get_or_create(tenant=self.school)

    def test_a_new_page_has_the_badge_off_and_no_stat_figures(self):
        data = self.client.get(URL, **self.headers).json()
        self.assertFalse(data["enrolling_badge_enabled"])
        self.assertEqual(data["enrolling_badge_text"], "")
        for n in range(1, 5):
            self.assertEqual(data[f"stat_{n}_value"], "")

    def test_the_badge_and_its_wording_reach_the_public_page(self):
        self.page.enrolling_badge_enabled = True
        self.page.enrolling_badge_text = "Admissions open for 2027/28"
        self.page.save()
        data = self.client.get(URL, **self.headers).json()
        self.assertTrue(data["enrolling_badge_enabled"])
        self.assertEqual(data["enrolling_badge_text"], "Admissions open for 2027/28")

    def test_the_migration_clears_only_untouched_placeholder_stats(self):
        from importlib import import_module
        from django.apps import apps
        migration = import_module("schoolSettings.migrations.0014_landing_enrolling_badge_live_stats")
        TenantLandingPage.objects.filter(pk=self.page.pk).update(
            stat_1_label="Students", stat_1_value="1,000+",
            stat_2_label="Teachers", stat_2_value="64",  # the school typed this
            stat_3_label="Programmes", stat_3_value="20+",
            stat_4_label="Years of Excellence", stat_4_value="15+",
        )

        migration.use_live_figures(apps, None)

        self.page.refresh_from_db()
        self.assertEqual(self.page.stat_1_value, "")
        self.assertEqual(self.page.stat_2_value, "64")
        self.assertEqual((self.page.stat_3_label, self.page.stat_3_value), ("Classes", ""))
        self.assertEqual(self.page.stat_4_value, "")


class LiveStatsTest(APITestCase):
    """A stat left blank shows the school's real figure, which grows with it."""

    def setUp(self):
        from django.core.cache import cache
        cache.clear()
        self.school = Tenant.objects.create(
            name="Count School", slug="count-school", status="active",
            is_active=True, owner_email="count@example.com",
        )
        self.headers = {"HTTP_X_TENANT_SLUG": self.school.slug}
        self.page, _ = TenantLandingPage.objects.get_or_create(tenant=self.school)

    def _person(self, username):
        from django.contrib.auth import get_user_model
        return get_user_model().objects.create_user(
            username=username, email=f"{username}@example.com", password=None,
            is_active=True, tenant=self.school)

    def test_counts_active_students_and_teaching_staff_only(self):
        from datetime import date
        from students.models import Student
        from teacher.models import Teacher
        for i, active in enumerate([True, True, True, False]):
            Student.objects.create(
                tenant=self.school, user=self._person(f"pupil{i}"), gender="M",
                date_of_birth=date(2015, 1, 1), is_active=active,
            )
        Teacher.objects.create(tenant=self.school, user=self._person("t1"), employee_id="T1")
        Teacher.objects.create(tenant=self.school, user=self._person("t2"), employee_id="T2",
                               staff_type="non-teaching")
        Teacher.objects.create(tenant=self.school, user=self._person("t3"), employee_id="T3",
                               is_active=False)

        stats = self.client.get(URL, **self.headers).json()["live_stats"]

        self.assertEqual(stats["students"], 3)
        self.assertEqual(stats["teachers"], 1)
        self.assertIsNone(stats["years"])

    def test_years_come_from_the_founding_year(self):
        from django.utils import timezone
        self.page.founded_year = timezone.now().year - 12
        self.page.save()
        stats = self.client.get(URL, **self.headers).json()["live_stats"]
        self.assertEqual(stats["years"], 12)

    def test_a_founding_year_in_the_future_is_refused(self):
        from schoolSettings.serializers import TenantLandingPageUpdateSerializer
        from django.utils import timezone
        serializer = TenantLandingPageUpdateSerializer(
            self.page, data={"founded_year": timezone.now().year + 1}, partial=True)
        self.assertFalse(serializer.is_valid())
