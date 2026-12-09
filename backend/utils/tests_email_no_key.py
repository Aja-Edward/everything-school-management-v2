"""send_email_via_brevo must not report success in production when it has no key."""
from unittest.mock import patch

from django.test import SimpleTestCase, override_settings

from utils import email


class NoBrevoKeyTest(SimpleTestCase):
    @override_settings(ENV='prod')
    @patch.object(email, 'api_key', '')
    @patch('django.core.mail.send_mail')
    def test_production_without_a_key_reports_failure(self, send_mail):
        status_code, message = email.send_email_via_brevo('Subject', '<p>Hi</p>', 'a@example.com')
        self.assertIsNone(status_code)
        self.assertIn('not configured', message)
        send_mail.assert_not_called()

    @override_settings(ENV='dev')
    @patch.object(email, 'api_key', '')
    @patch('django.core.mail.send_mail')
    def test_development_without_a_key_still_prints_to_the_console(self, send_mail):
        status_code, _ = email.send_email_via_brevo('Subject', '<p>Hi</p>', 'a@example.com')
        self.assertEqual(status_code, 200)
        send_mail.assert_called_once()
