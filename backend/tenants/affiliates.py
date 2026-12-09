"""
"Earn with us": people who apply to refer schools to Nuventa Cloud.

An applicant becomes a platform marketer account (role='marketer', no
tenant) - the role that already has a referral code, credit for schools that
sign up through ?ref=<code>, and a dashboard scoped to those schools. The
account is created inactive and only becomes usable once the applicant
follows the link in the verification email.

Verification reuses the account verification already used for sign-ups: the
code lives on the user's verification_code / verification_code_expires
fields and is checked and cleared by authentication's VerifyAccountSerializer.
The email goes out through utils.email.send_email_via_brevo, the platform
Brevo account (or the console backend when no key is set).
"""
import logging
import secrets
from datetime import timedelta
from html import escape
from urllib.parse import urlencode

from django.conf import settings
from django.contrib.auth import get_user_model
from django.contrib.auth.password_validation import validate_password
from django.db import transaction
from django.utils import timezone
from django.utils.decorators import method_decorator
from django_ratelimit.decorators import ratelimit
from rest_framework import serializers, status
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.views import APIView

from .models import AffiliateProfile

logger = logging.getLogger(__name__)
User = get_user_model()

# The link in the email has to survive someone opening it the next day, so it
# lasts longer than the 15 minutes a typed sign-up code gets.
VERIFICATION_LIFETIME = timedelta(hours=24)

EMAIL_IN_USE = (
    "This email already has a Nuventa Cloud account. "
    "Use a different email to apply as an affiliate.")


def _pending_affiliate(email):
    """The not-yet-verified affiliate with this email, or None."""
    return (User.objects
            .filter(email__iexact=email, role='marketer', tenant__isnull=True,
                    is_active=False, affiliate_profile__isnull=False)
            .first())


def _unique_username():
    while True:
        username = f"affiliate_{secrets.token_hex(4)}"
        if not User.objects.filter(username=username).exists():
            return username


def verification_link(email, code):
    base = settings.FRONTEND_URL.rstrip('/')
    return f"{base}/affiliate/verify?{urlencode({'email': email, 'code': code})}"


def send_affiliate_verification(user):
    """
    Give the user a fresh code and email them the link that confirms it.
    Returns True when the email was handed to Brevo (or the console backend).
    """
    from utils.email import send_email_via_brevo

    code = f"{secrets.randbelow(10 ** 6):06d}"
    user.verification_code = code
    user.verification_code_expires = timezone.now() + VERIFICATION_LIFETIME
    user.save(update_fields=['verification_code', 'verification_code_expires'])

    link = verification_link(user.email, code)
    html = f"""
    <div style="font-family: Arial, sans-serif; max-width: 560px; margin: 0 auto; padding: 20px;">
      <h2 style="color: #111;">Confirm your email</h2>
      <p>Hi {escape(user.first_name or 'there')},</p>
      <p>Thanks for applying to earn with Nuventa Cloud. Confirm your email to
         activate your affiliate account and get your referral link.</p>
      <p style="text-align: center; margin: 28px 0;">
        <a href="{escape(link)}" style="background: #2563eb; color: #fff; padding: 12px 22px;
           border-radius: 8px; text-decoration: none; font-weight: bold;">Confirm my email</a>
      </p>
      <p>Or enter this code on the confirmation page: <b style="letter-spacing: 3px;">{code}</b></p>
      <p style="color: #555;">The link works for 24 hours. If you did not apply, ignore this email.</p>
    </div>
    """
    try:
        status_code, _ = send_email_via_brevo(
            'Confirm your email - Nuventa Cloud affiliates', html, user.email)
    except Exception:
        logger.exception('Could not send affiliate verification to user %s', user.pk)
        return False
    if status_code not in (200, 201):
        logger.warning('Affiliate verification for user %s not sent: %s', user.pk, status_code)
        return False
    return True


class AffiliateSignupSerializer(serializers.Serializer):
    first_name = serializers.CharField(max_length=150)
    last_name = serializers.CharField(max_length=150)
    email = serializers.EmailField()
    phone = serializers.CharField(max_length=30)
    location = serializers.CharField(max_length=120, required=False, allow_blank=True)
    how_they_promote = serializers.CharField(max_length=1000, required=False, allow_blank=True)
    password = serializers.CharField(write_only=True, min_length=8, max_length=128)
    agree_to_terms = serializers.BooleanField()

    def validate_first_name(self, value):
        return value.strip()

    def validate_last_name(self, value):
        return value.strip()

    def validate_email(self, value):
        email = value.strip().lower()
        # Someone who applied but never confirmed may apply again; any other
        # account with this email (a school user, another affiliate) may not,
        # since the email is how the account is found when it is confirmed.
        if (User.objects.filter(email__iexact=email).exists()
                and not _pending_affiliate(email)):
            raise serializers.ValidationError(EMAIL_IN_USE)
        return email

    def validate_phone(self, value):
        phone = value.strip()
        if sum(ch.isdigit() for ch in phone) < 7:
            raise serializers.ValidationError("Enter a phone number we can reach you on.")
        return phone

    def validate_agree_to_terms(self, value):
        if not value:
            raise serializers.ValidationError("Tick the box to agree to the affiliate terms.")
        return value

    def validate(self, attrs):
        try:
            validate_password(attrs['password'], User(
                email=attrs['email'], first_name=attrs['first_name'],
                last_name=attrs['last_name']))
        except Exception as exc:  # django.core.exceptions.ValidationError
            raise serializers.ValidationError({'password': list(getattr(exc, 'messages', [str(exc)]))})
        return attrs

    @transaction.atomic
    def save(self):
        data = self.validated_data
        profile_fields = {
            'phone': data['phone'],
            'location': (data.get('location') or '').strip(),
            'how_they_promote': (data.get('how_they_promote') or '').strip(),
        }
        user = _pending_affiliate(data['email'])
        if user is None:
            user = User.objects.create_user(
                username=_unique_username(),
                email=data['email'],
                password=data['password'],
                first_name=data['first_name'],
                last_name=data['last_name'],
                role='marketer',
                phone_number=data['phone'],
                agree_to_terms=True,
                is_active=False,
            )
            AffiliateProfile.objects.create(user=user, **profile_fields)
        else:
            user.first_name = data['first_name']
            user.last_name = data['last_name']
            user.phone_number = data['phone']
            user.set_password(data['password'])
            user.save()
            AffiliateProfile.objects.filter(user=user).update(**profile_fields)
        return user


def _honeypot(request):
    return bool(request.data.get('website'))


class AffiliateSignupView(APIView):
    """
    POST /api/tenants/public/affiliates/apply/ - the "Earn with us" form.
    Creates the inactive affiliate account and emails the verification link.
    """
    permission_classes = [AllowAny]
    authentication_classes = []

    @method_decorator(ratelimit(key='ip', rate='5/h', method='POST', block=True))
    def post(self, request):
        if _honeypot(request):
            return Response({'ok': True, 'email_sent': True}, status=status.HTTP_201_CREATED)
        serializer = AffiliateSignupSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        user = serializer.save()
        sent = send_affiliate_verification(user)
        return Response({'ok': True, 'email': user.email, 'email_sent': sent},
                        status=status.HTTP_201_CREATED)


class AffiliateResendView(APIView):
    """
    POST /api/tenants/public/affiliates/resend/ - send the link again. Answers
    the same whether or not the email belongs to a pending affiliate, so it
    cannot be used to find out who has applied - except when the email could
    not be sent, which it reports with a 503 rather than claim it went out.
    """
    permission_classes = [AllowAny]
    authentication_classes = []

    @method_decorator(ratelimit(key='ip', rate='5/h', method='POST', block=True))
    def post(self, request):
        email = str(request.data.get('email') or '').strip()
        user = _pending_affiliate(email) if email else None
        if user is not None and not send_affiliate_verification(user):
            # Saying "we sent a new link" when the send failed leaves the
            # applicant waiting for an email that is never coming.
            return Response(
                {'detail': 'We could not send the email just now. Try again later, '
                           'or contact us and we will activate your account.'},
                status=status.HTTP_503_SERVICE_UNAVAILABLE)
        return Response({'ok': True})


class AffiliateVerifyView(APIView):
    """
    POST /api/tenants/public/affiliates/verify/ {email, code} - the page the
    email links to. Activates the account and returns the referral code for
    the applicant's share link. Does not sign them in.
    """
    permission_classes = [AllowAny]
    authentication_classes = []

    @method_decorator(ratelimit(key='ip', rate='30/h', method='POST', block=True))
    @method_decorator(ratelimit(key='post:email', rate='10/15m', method='POST', block=True))
    def post(self, request):
        from authentication.serializers import VerifyAccountSerializer

        email = str(request.data.get('email') or '').strip()
        code = str(request.data.get('code') or '').strip()
        user = (User.objects
                .filter(email__iexact=email, role='marketer', tenant__isnull=True,
                        affiliate_profile__isnull=False)
                .first()) if email else None
        if user is None:
            return Response({'detail': 'This link is not valid. Apply again, or ask us for help.'},
                            status=status.HTTP_400_BAD_REQUEST)
        if user.is_active:
            return Response({'ok': True, 'already_verified': True})

        serializer = VerifyAccountSerializer(
            data={'email': user.email, 'verification_code': code})
        if not serializer.is_valid():
            errors = serializer.errors.get('non_field_errors') or ['This code is not valid.']
            return Response({'detail': str(errors[0])}, status=status.HTTP_400_BAD_REQUEST)

        user.refresh_from_db()
        AffiliateProfile.objects.filter(user=user).update(verified_at=timezone.now())
        return Response({
            'ok': True,
            'first_name': user.first_name,
            'referral_code': user.referral_code,
        })
