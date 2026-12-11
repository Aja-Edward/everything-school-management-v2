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
