"""The envelope button on the platform admin page: emailing a school's owner or a marketer."""
from unittest.mock import patch

from django.contrib.auth import get_user_model
from rest_framework.test import APITestCase

from tenants.models import Tenant

User = get_user_model()

MESSAGE = {
    'subject': 'Your affiliate account is active',
    'message': 'Thank you for signing up.\nYou can sign in now.\n\nWelcome <aboard>!',
}


@patch('utils.email.send_email_via_brevo', return_value=(201, 'ok'))
class PlatformEmailTest(APITestCase):
    def setUp(self):
        self.admin = User.objects.create_user(
            username='ops_admin_mail', email='ops@example.com', role='platform_admin',
            password=None, is_active=True, tenant=None)
        self.marketer = User.objects.create_user(
            username='marketer_mail', email='chidi.marketer@example.com', first_name='Chidi',
            role='marketer', password=None, is_active=True, tenant=None)
        self.school = Tenant.objects.create(
            name='Bright Stars', slug='bright-stars-mail',
            owner_email='owner@brightstars.example', owner_name='Ngozi Eze')
        self.school.referred_by = self.marketer
        self.school.save()

    def post(self, url, data=MESSAGE, user=None):
        self.client.force_authenticate(user or self.admin)
        return self.client.post(url, data, format='json', HTTP_HOST='localhost')

    def school_url(self, school=None):
        return f'/api/tenants/list/{(school or self.school).id}/send-email/'

    def user_url(self, user=None):
        return f'/api/tenants/platform-users/{(user or self.marketer).id}/send-email/'

    def test_the_school_owner_gets_the_message(self, send):
        res = self.post(self.school_url())
        self.assertEqual(res.status_code, 200, res.content)
        self.assertEqual(res.json(), {'sent': True, 'to': 'owner@brightstars.example'})

        subject, html, to = send.call_args[0]
        self.assertEqual(subject, MESSAGE['subject'])
        self.assertEqual(to, 'owner@brightstars.example')
        self.assertIn('Dear Ngozi,', html)

    def test_a_marketer_gets_the_message_with_paragraphs_kept_and_html_escaped(self, send):
        res = self.post(self.user_url())
        self.assertEqual(res.status_code, 200, res.content)

        _, html, to = send.call_args[0]
        self.assertEqual(to, 'chidi.marketer@example.com')
        self.assertIn('Dear Chidi,', html)
        self.assertIn('Thank you for signing up.<br>You can sign in now.', html)
        self.assertIn('Welcome &lt;aboard&gt;!', html)
        self.assertNotIn('<aboard>', html)

    def test_the_email_carries_the_brand_and_the_senders_name(self, send):
        self.admin.first_name, self.admin.last_name = 'Edward', 'Aja'
        self.admin.save()
        with self.settings(FRONTEND_URL='http://localhost:5173'):
            self.post(self.user_url())

        _, html, _ = send.call_args[0]
        # Always the public site, so the logo loads in the recipient's mail app.
        self.assertIn('src="https://www.nuventacloud.com/images/nuventa-logo.png"', html)
        self.assertIn('NUVENTA CLOUD', html)
        self.assertIn('<h1', html)
        self.assertIn('Your affiliate account is active</h1>', html)
        self.assertIn('Edward Aja', html)

    def test_a_failed_send_is_reported(self, send):
        send.return_value = (401, 'Key not found')
        res = self.post(self.school_url())
        self.assertEqual(res.status_code, 502)
        self.assertIn('could not be sent', res.json()['detail'])

    def test_subject_and_message_are_required(self, send):
        res = self.post(self.user_url(), {'subject': '  ', 'message': ''})
        self.assertEqual(res.status_code, 400)
        self.assertIn('subject', res.json())
        self.assertIn('message', res.json())
        send.assert_not_called()

    def test_a_school_without_an_owner_email_is_refused(self, send):
        self.school.owner_email = ''
        self.school.save()
        res = self.post(self.school_url())
        self.assertEqual(res.status_code, 400)
        send.assert_not_called()

    def test_only_platform_admins_can_send(self, send):
        # A marketer can see the schools they referred, but not email them from here.
        self.assertEqual(self.post(self.school_url(), user=self.marketer).status_code, 403)
        self.assertEqual(self.post(self.user_url(), user=self.marketer).status_code, 403)

        head = User.objects.create_user(
            username='bright_head_mail', email='head@brightstars.example', role='superadmin',
            password=None, is_active=True, tenant=self.school)
        self.assertEqual(self.post(self.school_url(), user=head).status_code, 403)
        send.assert_not_called()
