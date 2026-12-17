"""Feedback links sent to schools, and the reviews they leave on the homepage."""
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.cache import cache
from rest_framework.test import APITestCase

from tenants.models import ClientReview, ReviewInvite, Tenant

User = get_user_model()

FORM = {
    'reviewer_name': 'Ada Okafor',
    'reviewer_role': 'Proprietor',
    'location': 'Gwarinpa, Abuja',
    'rating': 5,
    'comment': 'Results used to take us a week. Now they are out the day after exams.',
    'consent': True,
}


def form_url(token):
    return f'/api/tenants/public/review-form/{token}/'


@patch('utils.email.send_email_via_brevo', return_value=(201, 'ok'))
class FeedbackLinkTest(APITestCase):
    def setUp(self):
        cache.clear()
        self.school = Tenant.objects.create(
            name='Bright Stars Academy', slug='bright-stars',
            owner_email='owner@bright.example', owner_name='Owner')
        self.invite = ReviewInvite.objects.create(
            tenant=self.school, school_name='Bright Stars Academy')

    def post(self, data, token=None):
        return self.client.post(form_url(token or self.invite.token), data,
                                format='json', HTTP_HOST='localhost')

    def test_the_link_opens_with_the_school_name(self, send):
        res = self.client.get(form_url(self.invite.token), HTTP_HOST='localhost')
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.data['school_name'], 'Bright Stars Academy')
        self.assertFalse(res.data['submitted'])

    def test_a_made_up_link_is_not_found(self, send):
        res = self.client.get(form_url('not-a-real-token'), HTTP_HOST='localhost')
        self.assertEqual(res.status_code, 404)

    def test_a_school_leaves_a_review_and_it_shows_on_the_homepage(self, send):
        res = self.post(FORM)
        self.assertEqual(res.status_code, 201, res.content)
        review = ClientReview.objects.get()
        self.assertEqual(review.school_name, 'Bright Stars Academy')
        self.assertEqual(review.tenant, self.school)
        self.assertTrue(review.is_published)
        send.assert_called_once()

        res = self.client.get('/api/tenants/public/reviews/', HTTP_HOST='localhost')
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.data['count'], 1)
        self.assertEqual(res.data['average'], 5.0)
        self.assertEqual(res.data['results'][0]['reviewer_name'], 'Ada Okafor')

    def test_a_link_takes_only_one_review(self, send):
        self.assertEqual(self.post(FORM).status_code, 201)
        self.assertEqual(self.post(FORM).status_code, 409)
        self.assertEqual(ClientReview.objects.count(), 1)
        res = self.client.get(form_url(self.invite.token), HTTP_HOST='localhost')
        self.assertTrue(res.data['submitted'])

    def test_the_rating_must_be_one_to_five(self, send):
        self.assertEqual(self.post({**FORM, 'rating': 6}).status_code, 400)
        self.assertEqual(self.post({**FORM, 'rating': 0}).status_code, 400)
        self.assertFalse(ClientReview.objects.exists())

    def test_permission_to_publish_is_required(self, send):
        res = self.post({**FORM, 'consent': False})
        self.assertEqual(res.status_code, 400)
        self.assertIn('consent', res.data)

    def test_a_visitor_cannot_hide_or_publish_reviews(self, send):
        self.post({**FORM, 'is_published': False})
        self.assertTrue(ClientReview.objects.get().is_published)

    def test_a_bot_filling_the_honeypot_saves_nothing(self, send):
        res = self.post({**FORM, 'website': 'http://spam.example'})
        self.assertEqual(res.status_code, 201)
        self.assertFalse(ClientReview.objects.exists())

    def test_a_stale_login_cookie_does_not_block_the_form(self, send):
        self.client.cookies['access_token'] = 'expired-garbage'
        self.assertEqual(self.post(FORM).status_code, 201)

    def test_a_failed_email_still_saves_the_review(self, send):
        send.side_effect = RuntimeError('Brevo is down')
        self.assertEqual(self.post(FORM).status_code, 201)
        self.assertEqual(ClientReview.objects.count(), 1)


class ReviewAdminTest(APITestCase):
    def setUp(self):
        self.platform_admin = User.objects.create_user(
            username='ops_admin', email='ops@example.com', role='platform_admin',
            password=None, is_active=True, tenant=None)
        self.school = Tenant.objects.create(
            name='Alpha Academy', slug='alpha-academy',
            owner_email='owner@alpha.example', owner_name='Owner')

    def test_the_platform_admin_makes_a_link_for_a_school(self):
        self.client.force_authenticate(self.platform_admin)
        res = self.client.post('/api/tenants/review-invites/',
                               {'tenant': str(self.school.pk), 'sent_to': 'Mrs Bello'},
                               format='json', HTTP_HOST='localhost')
        self.assertEqual(res.status_code, 201, res.content)
        self.assertEqual(res.data['school_name'], 'Alpha Academy')
        self.assertTrue(res.data['token'])

    def test_a_link_for_a_school_not_on_the_platform_needs_a_name(self):
        self.client.force_authenticate(self.platform_admin)
        res = self.client.post('/api/tenants/review-invites/', {},
                               format='json', HTTP_HOST='localhost')
        self.assertEqual(res.status_code, 400)
        res = self.client.post('/api/tenants/review-invites/',
                               {'school_name': 'Kings College'},
                               format='json', HTTP_HOST='localhost')
        self.assertEqual(res.status_code, 201)

    def test_a_school_admin_cannot_make_links_or_read_reviews(self):
        admin = User.objects.create_user(
            username='alpha_admin', email='admin@alpha.example', role='superadmin',
            password=None, is_active=True, tenant=self.school)
        self.client.force_authenticate(admin)
        self.assertEqual(self.client.post('/api/tenants/review-invites/',
                                          {'school_name': 'X'}, format='json',
                                          HTTP_HOST='localhost').status_code, 403)
        self.assertEqual(self.client.get('/api/tenants/reviews/',
                                         HTTP_HOST='localhost').status_code, 403)

    def test_a_hidden_review_leaves_the_homepage_but_its_words_stay_as_sent(self):
        review = ClientReview.objects.create(
            school_name='Alpha Academy', reviewer_name='Ada', rating=4,
            comment='Good support from the team.')
        self.client.force_authenticate(self.platform_admin)
        res = self.client.patch(f'/api/tenants/reviews/{review.pk}/',
                                {'is_published': False, 'rating': 5, 'comment': 'Perfect'},
                                format='json', HTTP_HOST='localhost')
        self.assertEqual(res.status_code, 200, res.content)
        review.refresh_from_db()
        self.assertFalse(review.is_published)
        self.assertEqual(review.rating, 4)
        self.assertEqual(review.comment, 'Good support from the team.')

        self.client.force_authenticate(None)
        res = self.client.get('/api/tenants/public/reviews/', HTTP_HOST='localhost')
        self.assertEqual(res.data['count'], 0)
        self.assertIsNone(res.data['average'])

    def test_the_school_credited_can_be_corrected_but_not_the_review(self):
        # One went out credited to "Nuventa Cloud" instead of the school.
        review = ClientReview.objects.create(
            tenant=self.school, school_name='Nuventa Cloud', reviewer_name='Ada',
            rating=4, comment='Good support from the team.')
        self.client.force_authenticate(self.platform_admin)
        res = self.client.patch(f'/api/tenants/reviews/{review.pk}/',
                                {'school_name': '  Alpha Academy ', 'reviewer_name': 'Someone else',
                                 'comment': 'Perfect'},
                                format='json', HTTP_HOST='localhost')
        self.assertEqual(res.status_code, 200, res.content)
        review.refresh_from_db()
        self.assertEqual(review.school_name, 'Alpha Academy')
        self.assertEqual(review.reviewer_name, 'Ada')
        self.assertEqual(review.comment, 'Good support from the team.')

        res = self.client.patch(f'/api/tenants/reviews/{review.pk}/', {'school_name': '  '},
                                format='json', HTTP_HOST='localhost')
        self.assertEqual(res.status_code, 400)

        self.client.force_authenticate(None)
        res = self.client.get('/api/tenants/public/reviews/', HTTP_HOST='localhost')
        self.assertEqual(res.data['results'][0]['school_name'], 'Alpha Academy')

    def test_a_used_link_cannot_be_deleted(self):
        invite = ReviewInvite.objects.create(school_name='Alpha Academy')
        ClientReview.objects.create(invite=invite, school_name='Alpha Academy',
                                    reviewer_name='Ada', rating=5, comment='Great.')
        self.client.force_authenticate(self.platform_admin)
        res = self.client.delete(f'/api/tenants/review-invites/{invite.pk}/',
                                 HTTP_HOST='localhost')
        self.assertEqual(res.status_code, 400)
        self.assertTrue(ReviewInvite.objects.filter(pk=invite.pk).exists())
