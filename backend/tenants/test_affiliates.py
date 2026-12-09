"""The "Earn with us" affiliate application and its email verification."""
import re
from datetime import timedelta
from unittest.mock import patch
from urllib.parse import parse_qs, urlparse

from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.test import override_settings
from django.utils import timezone
from rest_framework.test import APITestCase

from tenants.models import AffiliateProfile, Tenant

User = get_user_model()

APPLY = '/api/tenants/public/affiliates/apply/'
VERIFY = '/api/tenants/public/affiliates/verify/'
RESEND = '/api/tenants/public/affiliates/resend/'

FORM = {
    'first_name': 'Chidi',
    'last_name': 'Okeke',
    'email': 'Chidi.Affiliate@example.com',
    'phone': '+234 803 000 1111',
    'location': 'Enugu',
    'how_they_promote': 'I visit private schools in Enugu every week.',
    'password': 'a-long-Passphrase-9',
    'agree_to_terms': True,
}


def link_in(send):
    """The verification link from the last email the mock was asked to send."""
    html = send.call_args[0][1]
    return re.search(r'href="([^"]+/affiliate/verify\?[^"]+)"', html).group(1).replace('&amp;', '&')


@override_settings(PASSWORD_HASHERS=['django.contrib.auth.hashers.MD5PasswordHasher'],
                   FRONTEND_URL='https://nuventacloud.com')
@patch('utils.email.send_email_via_brevo', return_value=(201, 'ok'))
class AffiliateSignupTest(APITestCase):
    def setUp(self):
        cache.clear()

    def post(self, url, data):
        return self.client.post(url, data, format='json', HTTP_HOST='localhost')

    def applicant(self):
        return User.objects.get(email='chidi.affiliate@example.com')

    def apply(self, **changes):
        return self.post(APPLY, {**FORM, **changes})

    def test_applying_makes_an_inactive_marketer_and_emails_a_link(self, send):
        res = self.apply()
        self.assertEqual(res.status_code, 201, res.content)
        self.assertTrue(res.json()['email_sent'])

        user = User.objects.get(email='chidi.affiliate@example.com')
        self.assertEqual(user.role, 'marketer')
        self.assertIsNone(user.tenant_id)
        self.assertFalse(user.is_active)
        self.assertTrue(user.check_password(FORM['password']))
        self.assertTrue(user.referral_code)
        profile = user.affiliate_profile
        self.assertEqual(profile.phone, FORM['phone'])
        self.assertIsNone(profile.verified_at)

        send.assert_called_once()
        self.assertEqual(send.call_args[0][2], 'chidi.affiliate@example.com')
        link = urlparse(link_in(send))
        self.assertEqual(f'{link.scheme}://{link.netloc}{link.path}',
                         'https://nuventacloud.com/affiliate/verify')
        self.assertEqual(parse_qs(link.query)['code'], [user.verification_code])

    def test_an_unverified_affiliate_cannot_sign_in(self, send):
        self.apply()
        res = self.post('/api/auth/login/', {
            'email': 'chidi.affiliate@example.com', 'password': FORM['password']})
        self.assertNotEqual(res.status_code, 200)

    def test_the_link_activates_the_account_and_returns_the_referral_code(self, send):
        self.apply()
        query = parse_qs(urlparse(link_in(send)).query)
        res = self.post(VERIFY, {'email': query['email'][0], 'code': query['code'][0]})
        self.assertEqual(res.status_code, 200, res.content)

        user = User.objects.get(email='chidi.affiliate@example.com')
        self.assertTrue(user.is_active)
        self.assertIsNone(user.verification_code)
        self.assertEqual(res.json()['referral_code'], user.referral_code)
        self.assertIsNotNone(user.affiliate_profile.verified_at)

        again = self.post(VERIFY, {'email': query['email'][0], 'code': query['code'][0]})
        self.assertEqual(again.status_code, 200)
        self.assertTrue(again.json()['already_verified'])
        self.assertNotIn('referral_code', again.json())

    def test_a_wrong_code_does_not_activate(self, send):
        self.apply()
        wrong = '000000' if self.applicant().verification_code != '000000' else '111111'
        res = self.post(VERIFY, {'email': FORM['email'], 'code': wrong})
        self.assertEqual(res.status_code, 400)
        self.assertFalse(self.applicant().is_active)

    def test_an_expired_code_does_not_activate(self, send):
        self.apply()
        user = self.applicant()
        User.objects.filter(pk=user.pk).update(
            verification_code_expires=timezone.now() - timedelta(minutes=1))
        res = self.post(VERIFY, {'email': FORM['email'], 'code': user.verification_code})
        self.assertEqual(res.status_code, 400)
        self.assertFalse(self.applicant().is_active)

    def test_the_link_cannot_activate_someone_who_is_not_an_affiliate(self, send):
        school = Tenant.objects.create(
            name='Bright Stars', slug='bright-stars-aff',
            owner_email='owner@bright.example', owner_name='Owner')
        parent = User.objects.create_user(
            username='parent_x', email='parent@example.com', role='parent',
            tenant=school, is_active=False, verification_code='123456',
            verification_code_expires=timezone.now() + timedelta(hours=1))
        res = self.post(VERIFY, {'email': 'parent@example.com', 'code': '123456'})
        self.assertEqual(res.status_code, 400)
        parent.refresh_from_db()
        self.assertFalse(parent.is_active)

    def test_an_email_already_on_the_platform_is_refused(self, send):
        User.objects.create_user(username='someone', email='chidi.affiliate@example.com',
                                 role='teacher', is_active=True)
        res = self.apply()
        self.assertEqual(res.status_code, 400)
        self.assertIn('email', res.json())
        self.assertEqual(AffiliateProfile.objects.count(), 0)
        send.assert_not_called()

    def test_applying_again_before_confirming_updates_the_application(self, send):
        self.apply()
        res = self.apply(phone='0809 999 0000', password='another-Passphrase-7')
        self.assertEqual(res.status_code, 201, res.content)
        self.assertEqual(User.objects.filter(role='marketer').count(), 1)
        user = self.applicant()
        self.assertEqual(user.affiliate_profile.phone, '0809 999 0000')
        self.assertTrue(user.check_password('another-Passphrase-7'))
        self.assertEqual(send.call_count, 2)

    def test_terms_and_a_real_password_are_required(self, send):
        res = self.apply(agree_to_terms=False, password='password')
        self.assertEqual(res.status_code, 400)
        self.assertIn('agree_to_terms', res.json())
        self.assertFalse(User.objects.filter(role='marketer').exists())

    def test_resend_sends_a_new_link_and_answers_the_same_for_strangers(self, send):
        self.apply()
        res = self.post(RESEND, {'email': FORM['email']})
        self.assertEqual(res.status_code, 200)
        self.assertEqual(send.call_count, 2)
        self.assertEqual(parse_qs(urlparse(link_in(send)).query)['code'],
                         [self.applicant().verification_code])

        stranger = self.post(RESEND, {'email': 'nobody@example.com'})
        self.assertEqual(stranger.status_code, 200)
        self.assertEqual(stranger.json(), res.json())
        self.assertEqual(send.call_count, 2)

    def test_a_failed_email_is_reported_so_the_page_can_offer_a_resend(self, send):
        send.return_value = (401, 'Brevo API authentication failed.')
        res = self.apply()
        self.assertEqual(res.status_code, 201)
        self.assertFalse(res.json()['email_sent'])

    def test_a_failed_resend_says_so_instead_of_claiming_it_went_out(self, send):
        self.apply()
        send.return_value = (401, 'Key not found')
        res = self.post(RESEND, {'email': FORM['email']})
        self.assertEqual(res.status_code, 503)
        self.assertIn('could not send', res.json()['detail'])

    def test_the_honeypot_saves_nothing(self, send):
        res = self.apply(website='http://spam.example')
        self.assertEqual(res.status_code, 201)
        self.assertFalse(User.objects.filter(role='marketer').exists())
        send.assert_not_called()
