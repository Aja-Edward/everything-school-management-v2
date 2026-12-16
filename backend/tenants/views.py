# tenants/views.py
from datetime import timedelta
from decimal import Decimal, InvalidOperation

from rest_framework import viewsets, status, permissions, serializers
from rest_framework.decorators import action
from rest_framework.response import Response
from rest_framework.views import APIView
from rest_framework.filters import SearchFilter, OrderingFilter
from rest_framework.permissions import AllowAny, IsAuthenticated, IsAdminUser
from rest_framework_simplejwt.tokens import RefreshToken
from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError as DjangoValidationError
from django_filters.rest_framework import DjangoFilterBackend
from django.db import transaction
from django.db.models import Sum, Q, TextField
from django.db.models.functions import Cast
from authentication.utils import get_tenant_session_timeout
from django.utils import timezone
from django.conf import settings
from django.conf import settings as django_settings
from django.shortcuts import get_object_or_404
from django.utils.decorators import method_decorator
from django.core.cache import cache
from django_ratelimit.decorators import ratelimit
import dns.resolver
import logging
import re
import json as _json
import urllib.request
import urllib.error

import cloudinary.uploader

from utils.pagination import StandardResultsPagination

from . import billing
from . import pricing as school_pricing
from .models import (
    Tenant, TenantService, ServicePricing, TenantSettings,
    TenantInvoice, TenantInvoiceLineItem, TenantPayment, TenantInvitation,
    TenantSetupToken, PlatformContent, DemoRequest, ReviewInvite, ClientReview,
    SeasonalDecoration,
)
from .serializers import (
    DemoRequestSerializer,
    ReviewInviteSerializer,
    ClientReviewSubmitSerializer,
    ClientReviewAdminSerializer,
    DemoRequestAdminSerializer,
    TenantSerializer,
    TenantSettingsSerializer,
    DesignSettingsSerializer,
    NurseryReportStyleSerializer,
    TenantServiceSerializer,
    ServicePricingSerializer,
    AvailableServiceSerializer,
    TenantInvoiceSerializer,
    TenantInvoiceLineItemSerializer,
    TenantPaymentSerializer,
    PendingPaymentSerializer,
    TenantInvitationSerializer,
    SchoolRegistrationSerializer,
    ServiceToggleSerializer,
    CustomDomainSerializer,
    ManualPaymentSerializer,
    PaystackInitializeSerializer,
    PaystackVerifySerializer,
    SlugCheckSerializer,
    DomainCheckSerializer,
    PlatformContentSerializer,
    SeasonalDecorationSerializer,
    PlatformUserSerializer,
)

logger = logging.getLogger(__name__)
User = get_user_model()


# ============ Custom Permissions ============

class IsTenantOwner(permissions.BasePermission):
    """Permission check for tenant owner (superadmin)."""

    ADMIN_ROLES = {"superadmin", "admin", "secondary_admin"}

    def has_permission(self, request, view):
        return request.user.is_authenticated and request.user.role in self.ADMIN_ROLES


class IsTenantMember(permissions.BasePermission):
    """Permission check for tenant member."""

    def has_permission(self, request, view):
        if not request.user.is_authenticated:
            return False
        tenant = getattr(request, 'tenant', None)
        if not tenant:
            return False
        # Check if user belongs to this tenant
        return getattr(request.user, 'school', None) == tenant or request.user.is_superuser


class IsPlatformAdmin(permissions.BasePermission):
    """
    Full platform admin: the root superuser account, or a platform_admin
    created through the platform admin's own Platform Users panel. Both can
    manage tenants, platform content, and other platform users. Marketers
    are deliberately excluded here - see IsPlatformAdminOrMarketer for the
    narrower, read-only surface they get.
    """

    def has_permission(self, request, view):
        user = request.user
        if not user.is_authenticated:
            return False
        # is_platform_staff requires tenant_id is None, so a schools own
        # admin (role='superadmin' but tenant-scoped) is correctly excluded.
        return user.is_platform_staff


class IsPlatformAdminOrMarketer(permissions.BasePermission):
    """
    Platform admins (see IsPlatformAdmin), plus marketers. Intended only for
    read-only views/actions - the corresponding get_queryset() is what
    actually restricts a marketer to the tenants referred to them; this
    class alone does not scope anything.
    """

    def has_permission(self, request, view):
        user = request.user
        if not user.is_authenticated:
            return False
        # is_platform_user requires tenant_id is None, so a schools own
        # admin/staff never qualifies just by sharing a role name.
        return user.is_platform_user


class PlatformInfoView(APIView):
    """Platform landing page information (NO authentication required)"""

    permission_classes = [AllowAny]
    authentication_classes = []

    def get(self, request):
        return Response(
            {
                "platform_name": getattr(
                    settings, "PLATFORM_NAME", "School Management Platform"
                ),
                "site_name": getattr(settings, "SITE_NAME", "School Platform"),
                "school_name": "School Management Platform",  # For your HeroSection
                "logo": None,  # Platform logo if you have one
                "allow_registration": True,
                "platform_mode": True,
            }
        )


# ============ School Registration ============

class SchoolRegistrationView(APIView):
    """Register a new school on the platform."""
    permission_classes = [AllowAny]

    def post(self, request):
        serializer = SchoolRegistrationSerializer(data=request.data)
        if serializer.is_valid():
            result = serializer.save()
            tenant = result['tenant']
            admin_user = result['admin_user']
            username = result['username']
            setup_token = result['setup_token']

            # Build the subdomain setup URL for redirect
            # In development: http://bay-school.localhost:5173/setup?token=xxx
            # In production: https://bay-school.nuventacloud.com/setup?token=xxx
            frontend_port = getattr(settings, 'FRONTEND_PORT', '5173')
            is_development = getattr(settings, 'DEBUG', False)

            if is_development:
                # Development: use localhost with subdomain
                setup_url = f"http://{tenant.slug}.localhost:{frontend_port}/setup?token={setup_token}"
            else:
                # Production: use actual domain
                platform_domain = getattr(
                    settings, "PLATFORM_DOMAIN", "nuventacloud.com"
                )
                setup_url = f"https://{tenant.slug}.{platform_domain}/setup?token={setup_token}"

            return Response({
                'message': 'School registered successfully',
                'tenant': TenantSerializer(tenant).data,
                'subdomain': tenant.subdomain_url,
                'setup_url': setup_url,
                'setup_token': setup_token,
                'admin_credentials': {
                    'username': username,
                    'email': admin_user.email,
                },
                'user': {
                    'id': admin_user.id,
                    'email': admin_user.email,
                    'first_name': admin_user.first_name,
                    'last_name': admin_user.last_name,
                    'role': admin_user.role,
                }
            }, status=status.HTTP_201_CREATED)

        return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)


class CheckSlugView(APIView):
    """Check if a slug is available."""
    permission_classes = [AllowAny]

    def post(self, request):
        serializer = SlugCheckSerializer(data=request.data)
        if serializer.is_valid():
            slug = serializer.validated_data['slug']
            exists = Tenant.objects.filter(slug=slug).exists()
            return Response({
                'slug': slug,
                'available': not exists,
            })
        return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)


class CheckDomainView(APIView):
    """Check if a custom domain is available."""
    permission_classes = [AllowAny]

    def post(self, request):
        serializer = DomainCheckSerializer(data=request.data)
        if serializer.is_valid():
            domain = serializer.validated_data['domain'].lower()
            exists = Tenant.objects.filter(custom_domain=domain).exists()
            return Response({
                'domain': domain,
                'available': not exists,
            })
        return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)


class PublicTenantView(APIView):
    """
    Get public tenant information by slug.
    Used for subdomain login pages to display school branding.
    No authentication required.
    """
    permission_classes = [AllowAny]

    def get(self, request, slug):
        try:
            tenant = Tenant.objects.select_related("settings").get(slug=slug)
        except Tenant.DoesNotExist:
            return Response(
                {"error": "School not found"}, status=status.HTTP_404_NOT_FOUND
            )

        settings_obj = getattr(tenant, 'settings', None)
        settings_data = None

        if settings_obj:
            # Handle both CloudinaryField objects and plain string URLs
            def safe_url(field):
                if not field:
                    return None
                return str(
                    field
                )  # str() works on both CloudinaryField and plain strings

            settings_data = {
                "logo": safe_url(settings_obj.logo),
                "favicon": safe_url(settings_obj.favicon),
                "primary_color": settings_obj.primary_color,
                "secondary_color": settings_obj.secondary_color,
                "school_motto": settings_obj.school_motto,
                "student_portal_enabled": settings_obj.student_portal_enabled,
                "teacher_portal_enabled": settings_obj.teacher_portal_enabled,
                "parent_portal_enabled": settings_obj.parent_portal_enabled,
                "academics_tab_enabled": settings_obj.academics_tab_enabled,
            }

        return Response({
            'tenant': {
                'id': str(tenant.id),
                'name': tenant.name,
                'slug': tenant.slug,
                'status': tenant.status,
                'is_active': tenant.is_active,
                'subdomain_url': tenant.subdomain_url,
            },
            'settings': settings_data,
        })


class PublicTenantByDomainView(APIView):
    """
    Get public tenant information by verified custom domain.
    Called by the frontend when it detects a custom domain hostname.
    No authentication required.
    """
    permission_classes = [AllowAny]

    def get(self, request):
        domain = request.query_params.get('domain', '').strip().lower()
        if not domain:
            return Response({'error': 'domain query param required'}, status=400)
        try:
            tenant = Tenant.objects.select_related('settings').get(
                custom_domain=domain,
                custom_domain_verified=True,
                is_active=True,
                status='active',
            )
        except Tenant.DoesNotExist:
            return Response({'error': 'No verified tenant for this domain'}, status=404)

        settings_obj = getattr(tenant, 'settings', None)
        settings_data = None
        if settings_obj:
            def safe_url(field):
                return str(field) if field else None
            settings_data = {
                'logo': safe_url(settings_obj.logo),
                'favicon': safe_url(settings_obj.favicon),
                'primary_color': settings_obj.primary_color,
                'secondary_color': settings_obj.secondary_color,
                'school_motto': settings_obj.school_motto,
                'student_portal_enabled': settings_obj.student_portal_enabled,
                'teacher_portal_enabled': settings_obj.teacher_portal_enabled,
                'parent_portal_enabled': settings_obj.parent_portal_enabled,
                'academics_tab_enabled': settings_obj.academics_tab_enabled,
            }
        return Response({
            'tenant': {
                'id': str(tenant.id),
                'name': tenant.name,
                'slug': tenant.slug,
                'status': tenant.status,
                'is_active': tenant.is_active,
                'subdomain_url': tenant.subdomain_url,
                'custom_domain': tenant.custom_domain,
            },
            'settings': settings_data,
        })


class SetupTokenExchangeView(APIView):
    """
    Exchange a one-time setup token for JWT authentication.

    In production (HTTPS): Tokens set in httpOnly cookies for XSS protection
    In development (HTTP): Tokens also returned in body for cross-origin support
    """
    # Explicitly disable authentication - this endpoint uses its own token validation
    authentication_classes = []
    permission_classes = [AllowAny]

    def post(self, request):
        from authentication.cookie_auth import set_auth_cookies

        token = request.data.get('token')
        if not token:
            return Response(
                {'error': 'Setup token is required'},
                status=status.HTTP_400_BAD_REQUEST
            )

        try:
            setup_token = TenantSetupToken.objects.get(token=token)
        except TenantSetupToken.DoesNotExist:
            return Response(
                {'error': 'Invalid setup token'},
                status=status.HTTP_404_NOT_FOUND
            )

        # Validate the token
        if not setup_token.is_valid:
            if setup_token.is_used:
                return Response(
                    {'error': 'Setup token has already been used'},
                    status=status.HTTP_400_BAD_REQUEST
                )
            if setup_token.is_expired:
                return Response(
                    {'error': 'Setup token has expired'},
                    status=status.HTTP_400_BAD_REQUEST
                )

        # Mark the token as used
        setup_token.use()

        # Get the user and tenant
        user = setup_token.user
        tenant = setup_token.tenant
        timeout_minutes = get_tenant_session_timeout(user)
        # Generate JWT tokens
        refresh = RefreshToken.for_user(user)
        access_token = refresh.access_token
        access_token.set_exp(
            from_time=timezone.now(),
            lifetime=timedelta(minutes=timeout_minutes)
        )
        # Add custom claims to access token
        access_token['id'] = user.id
        access_token['email'] = user.email
        access_token['role'] = user.role
        access_token['is_staff'] = user.is_staff
        access_token['tenant_id'] = str(tenant.id)

        # Build response data
        response_data = {
            'message': 'Authentication successful',
            "session_timeout_minutes": timeout_minutes,
            'user': {
                'id': user.id,
                'email': user.email,
                'first_name': user.first_name,
                'last_name': user.last_name,
                'role': user.role,
                'is_superuser': user.is_superuser,
                'is_staff': user.is_staff,
                'is_active': user.is_active,
            },
            'tenant': TenantSerializer(tenant).data,
        }

        # In development, also include tokens in body for cross-origin HTTP support
        if getattr(settings, 'AUTH_RETURN_TOKENS_IN_BODY', False):
            response_data['tokens'] = {
                'access': str(access_token),
                'refresh': str(refresh),
            }

        response = Response(response_data)

        # Set tokens in httpOnly cookies (works in production with HTTPS)
        set_auth_cookies(response, str(access_token), str(
            refresh), max_age_minutes=timeout_minutes)

        logger.info(
            f"Setup token exchanged for user {user.email}, tenant {tenant.slug}")
        return response


# ============ Tenant Management ============

class TenantViewSet(viewsets.ModelViewSet):
    """
    ViewSet for managing tenants.

    Marketers get read-only access (list/retrieve), scoped by get_queryset()
    to only the tenants referred to them - everything else (create, update,
    delete, activate, suspend, dashboard_stats) stays platform-admin-only.
    """
    queryset = Tenant.objects.all()
    serializer_class = TenantSerializer
    permission_classes = [IsAuthenticated, IsPlatformAdmin]
    filter_backends = [DjangoFilterBackend, SearchFilter, OrderingFilter]
    filterset_fields = ['status', 'is_active']
    search_fields = ['name', 'slug', 'owner_email']
    ordering_fields = ['name', 'created_at', 'status']
    ordering = ['-created_at']

    def get_permissions(self):
        if self.action in ('list', 'retrieve'):
            return [IsAuthenticated(), IsPlatformAdminOrMarketer()]
        return [IsAuthenticated(), IsPlatformAdmin()]

    def get_queryset(self):
        qs = super().get_queryset()
        user = self.request.user
        if user.is_platform_staff:
            return qs
        if getattr(user, 'role', None) == 'marketer' and user.tenant_id is None:
            return qs.filter(referred_by=user)
        # Fail closed - IsPlatformAdminOrMarketer should already have refused
        # anyone else, but never fall through to an unscoped list.
        return qs.none()

    @action(detail=True, methods=['post'])
    def activate(self, request, pk=None):
        """Activate a tenant."""
        tenant = self.get_object()
        if tenant.status == 'active':
            return Response({'error': 'Tenant is already active'}, status=400)

        tenant.status = 'active'
        tenant.is_active = True
        tenant.activated_at = timezone.now()
        tenant.save()

        return Response({
            'message': 'Tenant activated successfully',
            'tenant': TenantSerializer(tenant).data
        })

    @action(detail=True, methods=['get', 'put', 'delete'])
    def pricing(self, request, pk=None):
        """
        What this school pays, as agreed when it subscribed (tenants.pricing).
        PUT records the agreement; DELETE puts the school back on the
        standard prices. Either way, invoices nobody has paid are repriced.
        """
        tenant = self.get_object()
        if request.method == 'GET':
            return Response(school_pricing.summary(tenant))
        if request.method == 'DELETE':
            summary = school_pricing.reset(tenant)
        else:
            try:
                summary = school_pricing.save(tenant, request.data, request.user)
            except school_pricing.PricingError as error:
                return Response({'error': str(error)}, status=400)
        repriced = billing.reprice_unpaid(tenant)
        return Response({**summary, 'invoices_repriced': repriced})

    @action(detail=True, methods=['post'], url_path='send-email')
    def send_email(self, request, pk=None):
        """Email the school's owner from the platform admin page."""
        from .platform_email import send_platform_message

        tenant = self.get_object()
        first_name = (tenant.owner_name or '').split(' ')[0]
        return send_platform_message(request, tenant.owner_email, first_name,
                                     f'tenant {tenant.pk} ({tenant.slug})')

    @action(detail=True, methods=['post'])
    def suspend(self, request, pk=None):
        """Suspend a tenant."""
        tenant = self.get_object()
        reason = request.data.get('reason', '')

        tenant.status = 'suspended'
        tenant.is_active = False
        tenant.save()

        return Response({
            'message': 'Tenant suspended',
            'reason': reason,
            'tenant': TenantSerializer(tenant).data
        })

    @action(detail=True, methods=['get'])
    def dashboard_stats(self, request, pk=None):
        """Get dashboard statistics for a tenant."""
        tenant = self.get_object()

        # Get student count (will need to update when models have tenant FK)
        # student_count = Student.objects.filter(school=tenant).count()

        # Get invoice stats
        invoices = TenantInvoice.objects.filter(tenant=tenant)
        total_invoiced = invoices.aggregate(
            total=Sum('total_amount'))['total'] or 0
        total_paid = invoices.aggregate(total=Sum('amount_paid'))['total'] or 0
        total_outstanding = total_invoiced - total_paid

        # Get enabled services
        enabled_services = tenant.services.filter(is_enabled=True).count()

        return Response({
            'student_count': 0,  # Placeholder until models updated
            'enabled_services': enabled_services,
            'total_invoiced': float(total_invoiced),
            'total_paid': float(total_paid),
            'total_outstanding': float(total_outstanding),
            'status': tenant.status,
        })


# ============ Platform Content (About/Contact) ============

class PlatformContentView(APIView):
    """
    The main marketing site's About/Contact copy. GET is public (the
    marketing site itself needs to read it, logged out); editing is
    platform-admin only. Marketers cannot edit site content.
    """

    def get_permissions(self):
        if self.request.method == 'GET':
            return [AllowAny()]
        return [IsAuthenticated(), IsPlatformAdmin()]

    def get(self, request):
        content = PlatformContent.load()
        return Response(PlatformContentSerializer(content).data)

    def patch(self, request):
        content = PlatformContent.load()
        serializer = PlatformContentSerializer(content, data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        serializer.save(updated_by=request.user)
        return Response(serializer.data)


# ============ Seasonal decoration (every school's public pages) ============

class SeasonalDecorationView(APIView):
    """
    The platform-wide seasonal decoration: a hat on every school's Portal
    Login button and a message in its hero. Platform admins only; the public
    pages get the shown part inside the landing page payload instead.
    """
    permission_classes = [IsAuthenticated, IsPlatformAdmin]

    def _response(self, obj):
        data = dict(SeasonalDecorationSerializer(obj).data)
        # Every school, for picking which are exempt. Names only: small.
        data['schools'] = [
            {'id': str(pk), 'name': name}
            for pk, name in Tenant.objects.order_by('name').values_list('pk', 'name')
        ]
        return Response(data)

    def get(self, request):
        return self._response(SeasonalDecoration.load())

    def patch(self, request):
        obj = SeasonalDecoration.load()
        serializer = SeasonalDecorationSerializer(obj, data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        serializer.save(updated_by=request.user)
        # The exempt list is saved after the row, so clear the cache again.
        SeasonalDecoration.clear_cache()
        return self._response(obj)


class SeasonalDecorationImageView(APIView):
    """Upload the decoration's image to Cloudinary (POST), or remove it (DELETE)."""
    permission_classes = [IsAuthenticated, IsPlatformAdmin]

    MAX_BYTES = 1024 * 1024
    TYPES = {'image/png', 'image/webp', 'image/gif', 'image/jpeg', 'image/svg+xml'}

    def post(self, request):
        file = request.FILES.get('image')
        if not file:
            return Response({'detail': 'No image provided.'}, status=status.HTTP_400_BAD_REQUEST)
        if file.content_type not in self.TYPES:
            return Response({'detail': 'Use a PNG, WebP, GIF, JPEG or SVG image.'},
                            status=status.HTTP_400_BAD_REQUEST)
        if file.size > self.MAX_BYTES:
            return Response({'detail': 'Keep the image under 1 MB: it is small on the page.'},
                            status=status.HTTP_400_BAD_REQUEST)
        result = cloudinary.uploader.upload(
            file,
            folder='platform/seasonal',
            resource_type='image',
            # Shown at about 40px; keep the stored copy small too.
            transformation=[{'width': 256, 'height': 256, 'crop': 'limit'}],
        )
        obj = SeasonalDecoration.load()
        obj.image_url = result['secure_url']
        obj.updated_by = request.user
        obj.save()
        return Response(SeasonalDecorationSerializer(obj).data)

    def delete(self, request):
        obj = SeasonalDecoration.load()
        obj.image_url = ''
        obj.updated_by = request.user
        obj.save()
        return Response(SeasonalDecorationSerializer(obj).data)


# ============ Schools shown on the marketing homepage ============

_CLOUDINARY_URL = re.compile(r'https://res\.cloudinary\.com/\S+')


def showcase_logo_url(stored):
    """
    A web-sized copy of a school's uploaded logo, or None.

    The logo column holds the upload's URL, but not always cleanly: some rows
    carry a stray 'image/upload/' in front of it. So the Cloudinary URL is
    picked out of whatever is stored, and Cloudinary is asked for a copy no
    taller than 200px in the best format the visitor's browser takes.
    """
    match = _CLOUDINARY_URL.search(stored or '')
    if not match:
        return None
    url = match.group(0)
    return url.replace('/image/upload/', '/image/upload/c_fit,h_200,f_auto,q_auto/', 1)


class ShowcaseSchoolsView(APIView):
    """
    GET /api/tenants/showcase/ - the schools whose logos scroll across the
    marketing homepage. Public, since the homepage is read logged out.

    Every active school with an uploaded logo is listed, unless a platform
    admin has switched show_on_homepage off for it. A school appears as soon
    as it uploads a logo, with nothing to deploy.
    """
    permission_classes = [AllowAny]
    authentication_classes = []

    def get(self, request):
        rows = (
            TenantSettings.objects
            .filter(tenant__status='active', tenant__is_active=True,
                    tenant__deleted_at__isnull=True, tenant__show_on_homepage=True)
            .exclude(logo__isnull=True).exclude(logo='')
            .annotate(logo_raw=Cast('logo', TextField()))
            .order_by('tenant__activated_at', 'tenant__created_at')
            .values('tenant__name', 'tenant__slug', 'logo_raw')
        )
        schools = []
        for row in rows:
            logo = showcase_logo_url(row['logo_raw'])
            if logo:
                schools.append({
                    'name': row['tenant__name'],
                    'slug': row['tenant__slug'],
                    'logo': logo,
                })
        return Response(schools)


# ============ Demo requests from the marketing site ============

DEFAULT_DEMO_NOTIFY_EMAIL = 'support@nuventacloud.com'


def notify_demo_request(demo):
    """Email the platform team about a new demo request. A failure is only
    logged: the request is already saved and shows in the platform dashboard."""
    from html import escape
    from utils.email import send_email_via_brevo

    to_email = (getattr(settings, 'DEMO_REQUEST_NOTIFY_EMAIL', '')
                or PlatformContent.load().contact_email
                or DEFAULT_DEMO_NOTIFY_EMAIL)
    rows = [
        ('School', demo.school_name),
        ('Contact', demo.contact_name),
        ('Role', demo.role),
        ('Phone', demo.phone),
        ('Email', demo.email),
        ('Location', demo.location),
        ('Students', demo.student_count),
        ('Reach them by', demo.get_preferred_contact_display()),
        ('Message', demo.message),
        ('Came from', demo.source),
    ]
    html = '<h2>New demo request</h2><table>' + ''.join(
        f'<tr><td><b>{label}</b></td><td>{escape(value)}</td></tr>'
        for label, value in rows if value
    ) + '</table>'
    try:
        send_email_via_brevo(f'Demo request: {demo.school_name}', html, to_email)
    except Exception:
        logger.exception('Could not email demo request %s', demo.pk)


class DemoRequestViewSet(viewsets.ModelViewSet):
    """
    POST is the marketing site's public demo form: no login, limited per IP,
    and a filled-in honeypot is answered as a success without saving anything.
    Reading the requests and updating their follow-up status is platform-admin
    only. Nothing is deleted; a request no longer wanted is marked lost.
    """
    queryset = DemoRequest.objects.all()
    http_method_names = ['get', 'post', 'patch', 'head', 'options']
    filter_backends = [SearchFilter]
    search_fields = ['school_name', 'contact_name', 'phone', 'email', 'location']

    def get_serializer_class(self):
        if self.action == 'create':
            return DemoRequestSerializer
        return DemoRequestAdminSerializer

    def get_authenticators(self):
        # A visitor's stale or expired login cookie must not turn the public
        # form into a 401.
        if self.request.method == 'POST':
            return []
        return super().get_authenticators()

    def get_permissions(self):
        if self.action == 'create':
            return [AllowAny()]
        return [IsAuthenticated(), IsPlatformAdmin()]

    def get_queryset(self):
        qs = super().get_queryset()
        status_filter = self.request.query_params.get('status')
        if status_filter:
            qs = qs.filter(status=status_filter)
        return qs

    @method_decorator(ratelimit(key='ip', rate='5/h', method='POST', block=True))
    def create(self, request, *args, **kwargs):
        if request.data.get('website'):
            return Response({'ok': True}, status=status.HTTP_201_CREATED)
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        demo = serializer.save()
        notify_demo_request(demo)
        return Response(serializer.data, status=status.HTTP_201_CREATED)


# ============ Client reviews (feedback links) ============

def _school_logos(tenant_ids):
    """{tenant id: web-sized logo URL} for the schools that have one."""
    rows = (
        TenantSettings.objects.filter(tenant_id__in=[t for t in tenant_ids if t])
        .exclude(logo__isnull=True).exclude(logo='')
        .annotate(logo_raw=Cast('logo', TextField()))
        .values('tenant_id', 'logo_raw')
    )
    logos = {}
    for row in rows:
        logo = showcase_logo_url(row['logo_raw'])
        if logo:
            logos[row['tenant_id']] = logo
    return logos


def notify_client_review(review):
    """Email the platform team about a new review. A failure is only logged."""
    from html import escape
    from utils.email import send_email_via_brevo

    to_email = (getattr(settings, 'DEMO_REQUEST_NOTIFY_EMAIL', '')
                or PlatformContent.load().contact_email
                or DEFAULT_DEMO_NOTIFY_EMAIL)
    who = ', '.join(x for x in (review.reviewer_name, review.reviewer_role) if x)
    html = (
        f'<h2>New review: {review.rating}/5</h2>'
        f'<p><b>{escape(review.school_name)}</b> - {escape(who)}</p>'
        f'<p>{escape(review.comment)}</p>'
        '<p>It is showing on the homepage. Hide it from Platform Dashboard &rarr; Reviews.</p>'
    )
    try:
        send_email_via_brevo(f'New review from {review.school_name}', html, to_email)
    except Exception:
        logger.exception('Could not email review %s', review.pk)


class ReviewInviteViewSet(viewsets.ModelViewSet):
    """
    Feedback links, made and listed by platform admins only. A link that has
    not been used can be deleted; one that has a review is kept with it.
    """
    serializer_class = ReviewInviteSerializer
    permission_classes = [IsAuthenticated, IsPlatformAdmin]
    http_method_names = ['get', 'post', 'delete', 'head', 'options']
    queryset = ReviewInvite.objects.select_related('review')

    def perform_create(self, serializer):
        serializer.save(created_by=self.request.user)

    def perform_destroy(self, instance):
        if getattr(instance, 'review', None) is not None:
            raise serializers.ValidationError(
                "This link already has a review. Hide the review instead.")
        instance.delete()


class ClientReviewViewSet(viewsets.ModelViewSet):
    """Every review, for the platform admin to show or hide (or delete)."""
    serializer_class = ClientReviewAdminSerializer
    permission_classes = [IsAuthenticated, IsPlatformAdmin]
    http_method_names = ['get', 'patch', 'delete', 'head', 'options']
    queryset = ClientReview.objects.all()


class ReviewFormView(APIView):
    """
    GET/POST /api/tenants/public/review-form/<token>/ - the page a school
    opens from its feedback link. Public: whoever has the link may leave the
    one review it allows.
    """
    permission_classes = [AllowAny]
    authentication_classes = []

    def _invite(self, token):
        return get_object_or_404(
            ReviewInvite.objects.select_related('tenant'), token=token)

    def get(self, request, token):
        invite = self._invite(token)
        logo = _school_logos([invite.tenant_id]).get(invite.tenant_id)
        return Response({
            'school_name': invite.school_name,
            'logo': logo,
            'submitted': hasattr(invite, 'review'),
        })

    @method_decorator(ratelimit(key='ip', rate='10/h', method='POST', block=True))
    def post(self, request, token):
        invite = self._invite(token)
        if request.data.get('website'):
            return Response({'ok': True}, status=status.HTTP_201_CREATED)
        serializer = ClientReviewSubmitSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        with transaction.atomic():
            invite = ReviewInvite.objects.select_for_update().get(pk=invite.pk)
            if ClientReview.objects.filter(invite=invite).exists():
                return Response(
                    {'detail': 'A review has already been sent from this link. Thank you!'},
                    status=status.HTTP_409_CONFLICT)
            review = serializer.save(
                invite=invite, tenant=invite.tenant,
                school_name=(serializer.validated_data.get('school_name') or '').strip()
                or invite.school_name)
        notify_client_review(review)
        return Response({'ok': True}, status=status.HTTP_201_CREATED)


class PublicReviewsView(APIView):
    """
    GET /api/tenants/public/reviews/ - the published reviews for the
    homepage's reviews section, newest first, with the average rating.
    """
    permission_classes = [AllowAny]
    authentication_classes = []

    def get(self, request):
        reviews = list(ClientReview.objects.filter(is_published=True)[:30])
        logos = _school_logos({r.tenant_id for r in reviews})
        count = len(reviews)
        average = round(sum(r.rating for r in reviews) / count, 1) if count else None
        return Response({
            'count': count,
            'average': average,
            'results': [{
                'id': r.id,
                'school_name': r.school_name,
                'reviewer_name': r.reviewer_name,
                'reviewer_role': r.reviewer_role,
                'location': r.location,
                'rating': r.rating,
                'comment': r.comment,
                'logo': logos.get(r.tenant_id),
                'created_at': r.created_at,
            } for r in reviews],
        })


# ============ Platform Users (admins, marketers) ============

class PlatformUserViewSet(viewsets.ModelViewSet):
    """
    Platform-level staff accounts: other platform admins and marketers.
    Platform-admin only end to end - a marketer can see their own referred
    tenants (via TenantViewSet) but never the roster of platform staff.
    """
    serializer_class = PlatformUserSerializer
    permission_classes = [IsAuthenticated, IsPlatformAdmin]
    filter_backends = [SearchFilter, OrderingFilter]
    search_fields = ['username', 'email', 'first_name', 'last_name']
    ordering_fields = ['date_joined', 'role']
    ordering = ['-date_joined']

    def get_queryset(self):
        return User.objects.filter(
            role__in=('superadmin', 'platform_admin', 'marketer')
        ).order_by('-date_joined')

    @action(detail=True, methods=['post'], url_path='send-email')
    def send_email(self, request, pk=None):
        """Email this marketer (or platform admin) from the platform admin page."""
        from .platform_email import send_platform_message

        user = self.get_object()
        return send_platform_message(request, user.email, user.first_name, f'user {user.pk}')

    def perform_destroy(self, instance):
        if instance.id == self.request.user.id:
            raise serializers.ValidationError("You can't delete your own account.")
        if instance.role == 'superadmin':
            raise serializers.ValidationError(
                "The root superadmin account can't be deleted here."
            )
        instance.delete()


class CurrentTenantView(APIView):
    """Get the current tenant from request context."""
    permission_classes = [IsAuthenticated]

    def get(self, request):
        tenant = getattr(request, 'tenant', None)
        if not tenant:
            return Response({'error': 'No tenant context'}, status=404)

        try:
            settings_data = TenantSettingsSerializer(tenant.settings).data
        except Exception:
            settings_data = None
        return Response(
            {"tenant": TenantSerializer(
                tenant).data, "settings": settings_data}
        )


# ============ Service Management ============

class ServiceManagementViewSet(viewsets.ViewSet):
    """Manage services for a tenant."""
    permission_classes = [IsAuthenticated]

    def get_permissions(self):
        """
        Instantiates and returns the list of permissions that this view requires.
        List action only requires authentication, toggle requires owner permission.
        """
        if self.action == 'toggle':
            return [IsAuthenticated(), IsTenantOwner()]
        return [IsAuthenticated()]

    def list(self, request):
        """
        Every service and whether the school has it on, led by a 'basic' row
        for the Basic package. 'basic' is not a TenantService - it is how
        the package price reaches the page. Services in the package carry no
        price of their own; add-ons are priced individually.
        """
        logger.info(
            f"ServiceManagementViewSet.list called by user: {request.user}, tenant: {getattr(request, 'tenant', None)}")
        tenant = getattr(request, 'tenant', None)
        if not tenant:
            logger.warning(f"No tenant context for user {request.user}")
            return Response({'error': 'No tenant context'}, status=400)

        switched = dict(tenant.services.values_list('service', 'is_enabled'))

        # Descriptions from the standard price list; prices are this school's
        # own where the platform agreed them (tenants.pricing).
        pricing = {
            p.service: p for p in ServicePricing.objects.filter(is_active=True)}
        agreed = school_pricing.agreement(tenant)
        add_on_prices = school_pricing.add_on_prices(
            tenant, school_pricing.per_student_add_ons())

        services = [{
            'service': 'basic',
            'name': 'Basic Package',
            'description': 'Every service except add-ons, whichever of them you use.',
            'price_per_student': float(school_pricing.basic_price(tenant, agreed=agreed)),
            'price_per_student_per_session': float(
                school_pricing.basic_price(tenant, per_session=True, agreed=agreed)),
            'price_per_message': None,
            'is_default': True,
            'is_enabled': True,
            'is_add_on': False,
            'category': 'core',
        }]
        for service_code, service_name in TenantService.SERVICE_CHOICES:
            service_pricing = pricing.get(service_code)
            is_default = service_code in TenantService.DEFAULT_SERVICES
            is_add_on = service_code in TenantService.ADD_ON_SERVICES
            per_message = service_code in TenantService.PER_MESSAGE_ADD_ONS
            priced = is_add_on and not per_message and service_code in add_on_prices
            # As TenantService.is_on, from the rows already fetched.
            is_enabled = switched.get(
                service_code,
                is_default or service_code in TenantService.ON_BY_DEFAULT)
            needed = TenantService.REQUIRES.get(service_code)
            if needed and not switched.get(needed, False):
                is_enabled = False  # it can't work without what it needs

            services.append({
                'service': service_code,
                'name': service_name,
                'description': (service_pricing.description if service_pricing else '')
                               or TenantService.SERVICE_DESCRIPTIONS.get(service_code, ''),
                'price_per_student': float(add_on_prices[service_code][0]) if priced else 0,
                'price_per_student_per_session': float(add_on_prices[service_code][1]) if priced else 0,
                'price_per_message': (float(school_pricing.sms_price(tenant, agreed=agreed))
                                      if per_message else None),
                'is_default': is_default,
                'is_enabled': is_enabled,
                'is_add_on': is_add_on,
                'requires': TenantService.REQUIRES.get(service_code),
                'category': self._get_service_category(service_code),
            })

        return Response(services)

    def _get_service_category(self, service_code):
        """Get the category for a service."""
        for category, codes in TenantService.SERVICE_CATEGORIES.items():
            if service_code in codes:
                return category
        return 'other'

    @action(detail=False, methods=['post'])
    def toggle(self, request):
        """Enable or disable a service."""
        tenant = getattr(request, 'tenant', None)
        if not tenant:
            return Response({'error': 'No tenant context'}, status=400)

        serializer = ServiceToggleSerializer(data=request.data)
        if not serializer.is_valid():
            return Response(serializer.errors, status=400)

        service_code = serializer.validated_data['service']
        enable = serializer.validated_data['enable']

        # Check if service is a default (cannot disable)
        if not enable and service_code in TenantService.DEFAULT_SERVICES:
            return Response({
                'error': 'Cannot disable default services (Exams, Results)'
            }, status=400)

        names = dict(TenantService.SERVICE_CHOICES)
        needed = TenantService.REQUIRES.get(service_code)
        if enable and needed and not TenantService.is_on(tenant, needed):
            return Response({
                'error': f"Switch on {names[needed]} first. {names[service_code]} "
                         f"works with it: alerts are sent when a student's card "
                         f"is scanned at the gate.",
                'requires': needed,
            }, status=400)

        # enabled_at can't be null: switching off keeps when it was last
        # switched on. Setting it to None made every switch-off of a service
        # the school already had a row for fail with a 500.
        changes = {'is_enabled': enable,
                   'disabled_at': None if enable else timezone.now()}
        if enable:
            changes['enabled_at'] = timezone.now()
        tenant_service, created = TenantService.objects.update_or_create(
            tenant=tenant, service=service_code, defaults=changes)

        # Whatever only works alongside this service goes off with it.
        also_disabled = []
        if not enable:
            dependents = [s for s, need in TenantService.REQUIRES.items()
                          if need == service_code]
            for row in TenantService.objects.filter(
                    tenant=tenant, service__in=dependents, is_enabled=True):
                row.is_enabled = False
                row.disabled_at = timezone.now()
                row.save(update_fields=['is_enabled', 'disabled_at'])
                also_disabled.append(row.service)

        # Recalculate current invoice if exists
        self._recalculate_current_invoice(tenant)

        return Response({
            'success': True,
            'service': service_code,
            'is_enabled': enable,
            'also_disabled': also_disabled,
            'message': f"Service {'enabled' if enable else 'disabled'} successfully"
        })

    def _recalculate_current_invoice(self, tenant):
        """Reprice unpaid invoices, so a switched add-on shows up on them."""
        billing.reprice_unpaid(tenant)


class ServicePricingViewSet(viewsets.ReadOnlyModelViewSet):
    """View service pricing (read-only for tenants)."""
    queryset = ServicePricing.objects.filter(is_active=True)
    serializer_class = ServicePricingSerializer
    permission_classes = [AllowAny]

    def list(self, request):
        """Get all active service pricing."""
        queryset = self.get_queryset()
        serializer = self.get_serializer(queryset, many=True)
        return Response(serializer.data)


# ============ Cloudflare for SaaS domain helpers ============

logger_cf = logging.getLogger(__name__)


def _cf_request(method: str, path: str, body: dict | None = None) -> dict | None:
    """Make an authenticated request to the Cloudflare API. Returns parsed JSON or None."""
    token = getattr(settings, 'CLOUDFLARE_API_TOKEN', '')
    if not token:
        logger_cf.warning(
            "CLOUDFLARE_API_TOKEN not set — skipping Cloudflare domain sync")
        return None
    try:
        data = _json.dumps(body).encode() if body else None
        req = urllib.request.Request(
            f"https://api.cloudflare.com/client/v4{path}",
            data=data,
            headers={
                "Authorization": f"Bearer {token}",
                "Content-Type": "application/json",
            },
            method=method,
        )
        with urllib.request.urlopen(req, timeout=15) as resp:
            return _json.loads(resp.read())
    except urllib.error.HTTPError as e:
        body_text = e.read().decode(errors="replace")
        logger_cf.error("Cloudflare API %s %s → HTTP %s: %s",
                        method, path, e.code, body_text)
        return None
    except Exception as e:
        logger_cf.error("Cloudflare API %s %s → %s", method, path, e)
        return None


def _register_cloudflare_hostname(domain: str, tenant=None) -> None:
    """
    Register apex + www as Cloudflare for SaaS custom hostnames.
    Cloudflare provisions SSL and routes traffic to the fallback origin automatically.
    Stores the apex hostname ID on the tenant for reliable cleanup later.
    """
    zone_id = getattr(settings, 'CLOUDFLARE_ZONE_ID', '')
    if not zone_id:
        logger_cf.warning(
            "CLOUDFLARE_ZONE_ID not set — skipping Cloudflare domain registration")
        return

    for d in [domain, f"www.{domain}"]:
        origin_server = getattr(
            settings, 'CLOUDFLARE_ORIGIN_SERVER', 'www.nuventacloud.com')
        result = _cf_request(
            "POST",
            f"/zones/{zone_id}/custom_hostnames",
            {
                "hostname": d,
                "custom_origin_server": origin_server,
                "ssl": {
                    "method": "http",
                    "type": "dv",
                    "settings": {"http2": "on", "min_tls_version": "1.2"},
                },
            },
        )
        if result and result.get("success"):
            cf_id = result.get("result", {}).get("id")
            logger_cf.info(
                "Cloudflare: registered custom hostname %s → %s", d, cf_id)
            # Store apex hostname ID on tenant for deletion
            if cf_id and tenant and d == domain:
                tenant.cloudflare_hostname_id = cf_id
                tenant.save(update_fields=["cloudflare_hostname_id"])
        else:
            errors = result.get("errors") if result else "no response"
            logger_cf.error(
                "Cloudflare: failed to register %s — %s", d, errors)


def _remove_cloudflare_hostname(domain: str, hostname_id: str | None = None) -> None:
    """
    Remove apex + www custom hostnames from Cloudflare for SaaS.
    Uses stored ID for apex (fast), looks up www by hostname.
    """
    zone_id = getattr(settings, 'CLOUDFLARE_ZONE_ID', '')
    if not zone_id:
        return

    def delete_by_id(cf_id: str) -> None:
        _cf_request("DELETE", f"/zones/{zone_id}/custom_hostnames/{cf_id}")
        logger_cf.info("Cloudflare: removed custom hostname ID %s", cf_id)

    def lookup_and_delete(hostname: str) -> None:
        result = _cf_request(
            "GET", f"/zones/{zone_id}/custom_hostnames?hostname={hostname}")
        if result and result.get("success"):
            for item in result.get("result", []):
                delete_by_id(item["id"])

    # Apex: use stored ID if available, otherwise look up
    if hostname_id:
        delete_by_id(hostname_id)
    else:
        lookup_and_delete(domain)

    # www: always look up
    lookup_and_delete(f"www.{domain}")


# ============ Domain Management ============

class DomainManagementViewSet(viewsets.ViewSet):
    """Manage custom domain for tenant."""
    permission_classes = [IsAuthenticated, IsTenantOwner]

    @action(detail=False, methods=["get", "patch"])
    def current(self, request):
        tenant = getattr(request, 'tenant', None)
        if not tenant:
            return Response({'error': 'No tenant context'}, status=400)

        settings_obj, created = TenantSettings.objects.get_or_create(
            tenant=tenant)

        if request.method == "PATCH":
            serializer = self.get_serializer(
                settings_obj, data=request.data, partial=True
            )
            if serializer.is_valid():
                serializer.save()
                cache.delete(f"tenant_settings_{tenant.id}")
                return Response(serializer.data)
            return Response(serializer.errors, status=400)

        # GET — return both domain info and settings
        return Response(
            {
                "subdomain": tenant.slug,
                "subdomain_url": tenant.subdomain_url,
                "custom_domain": tenant.custom_domain,
                "custom_domain_verified": tenant.custom_domain_verified,
                "verification_token": (
                    tenant.domain_verification_token
                    if not tenant.custom_domain_verified
                    else None
                ),
                "settings": TenantSettingsSerializer(settings_obj).data,
            }
        )

    @action(detail=False, methods=['post'])
    def set_custom_domain(self, request):
        """Set custom domain (requires DNS verification)."""
        tenant = getattr(request, 'tenant', None)
        if not tenant:
            return Response({'error': 'No tenant context'}, status=400)

        serializer = CustomDomainSerializer(data=request.data)
        if not serializer.is_valid():
            return Response(serializer.errors, status=400)

        domain = serializer.validated_data['domain']

        # Check if domain is already taken
        if Tenant.objects.filter(custom_domain=domain).exclude(id=tenant.id).exists():
            return Response({'error': 'Domain is already in use'}, status=400)

        # Generate verification token
        import secrets
        verification_token = secrets.token_urlsafe(32)

        tenant.custom_domain = domain
        tenant.custom_domain_verified = False
        tenant.domain_verification_token = verification_token
        tenant.save()

        platform_domain = getattr(
            settings, "PLATFORM_DOMAIN", "nuventacloud.com")
        platform_ip = getattr(settings, 'PLATFORM_IP', '0.0.0.0')

        return Response({
            'domain': domain,
            'verification_token': verification_token,
            'instructions': {
                'step1': f"Add a TXT record — Host: _nuventacloud-verify.{domain}  Value: {verification_token}",
                'step2': f"Add a CNAME record — Host: www  Value: proxy.{platform_domain}",
                'step3': f"Add an A record — Host: @  Value: {platform_ip}  (or ALIAS/CNAME @ → proxy.{platform_domain} if your DNS provider supports it)",
                'note': "SSL is provisioned automatically by Cloudflare once verification passes — no extra steps needed.",
            },
            'message': 'Domain set. Please configure DNS records and verify.'
        })

    @action(detail=False, methods=['post'])
    def verify_domain(self, request):
        """Verify custom domain via DNS TXT record."""
        tenant = getattr(request, 'tenant', None)
        if not tenant:
            return Response({'error': 'No tenant context'}, status=400)

        if not tenant.custom_domain:
            return Response({'error': 'No custom domain configured'}, status=400)

        if tenant.custom_domain_verified:
            return Response({'message': 'Domain already verified'})

        # Check DNS TXT record using public resolvers for reliable propagation
        try:
            txt_record_name = f"_nuventacloud-verify.{tenant.custom_domain}"
            resolver = dns.resolver.Resolver()
            resolver.nameservers = ['8.8.8.8', '1.1.1.1', '8.8.4.4']
            resolver.timeout = 5
            resolver.lifetime = 10
            answers = resolver.resolve(txt_record_name, 'TXT')

            for rdata in answers:
                txt_value = rdata.to_text().strip('"')
                if txt_value == tenant.domain_verification_token:
                    tenant.custom_domain_verified = True
                    tenant.save()
                    # Register with Cloudflare for SaaS — provisions SSL automatically
                    _register_cloudflare_hostname(tenant.custom_domain, tenant)
                    return Response({
                        'verified': True,
                        'message': 'Domain verified successfully!',
                        'domain': tenant.custom_domain,
                    })

            return Response({
                'verified': False,
                'error': 'Verification token not found in DNS records',
            }, status=400)

        except dns.resolver.NXDOMAIN:
            return Response({
                'verified': False,
                'error': f'DNS record not found. Please add TXT record for _nuventacloud-verify.{tenant.custom_domain}'
            }, status=400)
        except dns.resolver.NoAnswer:
            return Response({
                'verified': False,
                'error': 'No TXT records found for verification domain'
            }, status=400)
        except Exception as e:
            logger.error(f"DNS verification error: {str(e)}")
            return Response({
                'verified': False,
                'error': 'DNS lookup failed. Please try again later.'
            }, status=500)

    @action(detail=False, methods=['post'])
    def remove_custom_domain(self, request):
        """Remove custom domain."""
        tenant = getattr(request, 'tenant', None)
        if not tenant:
            return Response({'error': 'No tenant context'}, status=400)

        # Remove from Cloudflare for SaaS before clearing the DB record
        if tenant.custom_domain and tenant.custom_domain_verified:
            _remove_cloudflare_hostname(
                tenant.custom_domain, tenant.cloudflare_hostname_id)

        tenant.custom_domain = None
        tenant.custom_domain_verified = False
        tenant.domain_verification_token = None
        tenant.save()

        return Response({
            'message': 'Custom domain removed',
            'subdomain_url': tenant.subdomain_url,
        })


# ============ Tenant Settings ============

class TenantSettingsViewSet(viewsets.ModelViewSet):
    """ViewSet for managing tenant settings."""
    serializer_class = TenantSettingsSerializer
    permission_classes = [IsAuthenticated]

    def get_queryset(self):
        tenant = getattr(self.request, 'tenant', None)
        if tenant:
            return TenantSettings.objects.filter(tenant=tenant)
        return TenantSettings.objects.none()

    def get_permissions(self):
        """
        GET (read) — any authenticated tenant member can read settings.
        PATCH/POST/PUT/DELETE — only tenant owners can modify.
        """
        if self.request.method in ("PATCH", "POST", "PUT", "DELETE"):
            return [IsAuthenticated(), IsTenantOwner()]
        return [IsAuthenticated()]

    def get_object(self):
        tenant = getattr(self.request, 'tenant', None)
        if not tenant:
            return Response({'error': 'No tenant context'}, status=400)
        return get_object_or_404(TenantSettings, tenant=tenant)

    @action(detail=False, methods=["post"], url_path="upload-logo")
    def upload_logo(self, request):
        """POST /api/tenants/settings/upload-logo/ - Upload school logo"""
        if "logo" not in request.FILES:
            return Response(
                {"error": "No logo file provided"}, status=status.HTTP_400_BAD_REQUEST
            )

        logo_file = request.FILES["logo"]

        # Validate file size (2MB max)
        if logo_file.size > 2 * 1024 * 1024:
            return Response(
                {"error": "Logo file size must be less than 2MB"},
                status=status.HTTP_400_BAD_REQUEST,
            )

        # Validate file type
        allowed_types = ["image/jpeg", "image/png",
                         "image/svg+xml", "image/webp"]
        if logo_file.content_type not in allowed_types:
            return Response(
                {"error": "Invalid file type. Allowed: JPG, PNG, SVG, WEBP"},
                status=status.HTTP_400_BAD_REQUEST,
            )

        try:
            # Try to get tenant from request (middleware)
            tenant = getattr(request, "tenant", None)

            # Fallback: Get tenant from user's association
            if not tenant and request.user.is_authenticated:
                tenant = getattr(request.user, "tenant", None)

                if not tenant:
                    from tenants.models import TenantUser

                    tenant_user = TenantUser.objects.filter(
                        user=request.user).first()
                    if tenant_user:
                        tenant = tenant_user.tenant

            if not tenant:
                return Response(
                    {
                        "error": "No tenant context found. Please ensure you are logged in to a school."
                    },
                    status=status.HTTP_400_BAD_REQUEST,
                )

            # Use tenant_settings instead of settings to avoid naming conflict
            tenant_settings, created = TenantSettings.objects.get_or_create(
                tenant=tenant
            )

            # Check if Cloudinary is configured (using django_settings)
            if not all(
                [
                    django_settings.CLOUDINARY_CLOUD_NAME,
                    django_settings.CLOUDINARY_API_KEY,
                    django_settings.CLOUDINARY_API_SECRET,
                ]
            ):
                return Response(
                    {"error": "Cloudinary is not configured"},
                    status=status.HTTP_500_INTERNAL_SERVER_ERROR,
                )

            # Upload to Cloudinary
            upload_result = cloudinary.uploader.upload(
                logo_file,
                folder=f"school_logos/{tenant.slug}",
                public_id=f"logo_{tenant.slug}",
                overwrite=True,
                resource_type="image",
                transformation=[
                    {"width": 500, "height": 500, "crop": "limit"},
                    {"quality": "auto"},
                    {"fetch_format": "auto"},
                ],
            )

            # Save Cloudinary URL to tenant_settings
            logo_url = upload_result["secure_url"]
            tenant_settings.logo = logo_url
            tenant_settings.save()

            return Response(
                {"logoUrl": logo_url, "message": "Logo uploaded successfully"},
                status=status.HTTP_200_OK,
            )

        except Exception as e:
            import traceback

            traceback.print_exc()
            return Response(
                {"error": f"Upload failed: {str(e)}"},
                status=status.HTTP_500_INTERNAL_SERVER_ERROR,
            )

    @action(detail=False, methods=["post"], url_path="upload-favicon")
    def upload_favicon(self, request):
        """POST /api/tenants/settings/upload-favicon/ - Upload school favicon"""
        if "favicon" not in request.FILES:
            return Response(
                {"error": "No favicon file provided"},
                status=status.HTTP_400_BAD_REQUEST,
            )

        favicon_file = request.FILES["favicon"]

        # Validate file size (1MB max)
        if favicon_file.size > 1 * 1024 * 1024:
            return Response(
                {"error": "Favicon file size must be less than 1MB"},
                status=status.HTTP_400_BAD_REQUEST,
            )

        # Validate file type
        allowed_types = [
            "image/x-icon",
            "image/png",
            "image/jpeg",
            "image/webp",
            "image/vnd.microsoft.icon",
        ]
        if favicon_file.content_type not in allowed_types:
            return Response(
                {"error": "Invalid file type. Allowed: ICO, PNG, JPG, WEBP"},
                status=status.HTTP_400_BAD_REQUEST,
            )

        try:
            # Try to get tenant from request (middleware)
            tenant = getattr(request, "tenant", None)

            # Fallback: Get tenant from user's association
            if not tenant and request.user.is_authenticated:
                tenant = getattr(request.user, "tenant", None)

                if not tenant:
                    from tenants.models import TenantUser

                    tenant_user = TenantUser.objects.filter(
                        user=request.user).first()
                    if tenant_user:
                        tenant = tenant_user.tenant

            if not tenant:
                return Response(
                    {
                        "error": "No tenant context found. Please ensure you are logged in to a school."
                    },
                    status=status.HTTP_400_BAD_REQUEST,
                )

            # Use tenant_settings instead of settings to avoid naming conflict
            tenant_settings, created = TenantSettings.objects.get_or_create(
                tenant=tenant
            )

            # Check if Cloudinary is configured (using django_settings)
            if not all(
                [
                    django_settings.CLOUDINARY_CLOUD_NAME,
                    django_settings.CLOUDINARY_API_KEY,
                    django_settings.CLOUDINARY_API_SECRET,
                ]
            ):
                return Response(
                    {"error": "Cloudinary is not configured"},
                    status=status.HTTP_500_INTERNAL_SERVER_ERROR,
                )

            # Upload to Cloudinary
            upload_result = cloudinary.uploader.upload(
                favicon_file,
                folder=f"school_favicons/{tenant.slug}",
                public_id=f"favicon_{tenant.slug}",
                overwrite=True,
                resource_type="image",
                transformation=[
                    {"width": 64, "height": 64, "crop": "limit"},
                    {"quality": "auto"},
                    {"fetch_format": "auto"},
                ],
            )

            # Save Cloudinary URL to tenant_settings
            favicon_url = upload_result["secure_url"]
            tenant_settings.favicon = favicon_url
            tenant_settings.save()

            return Response(
                {"faviconUrl": favicon_url, "message": "Favicon uploaded successfully"},
                status=status.HTTP_200_OK,
            )

        except Exception as e:
            import traceback

            traceback.print_exc()
            return Response(
                {"error": f"Upload failed: {str(e)}"},
                status=status.HTTP_500_INTERNAL_SERVER_ERROR,
            )

    @action(detail=False, methods=["post"], url_path="upload-hero-image")
    def upload_hero_image(self, request):
        """POST /api/tenants/settings/upload-hero-image/ - Upload landing page hero image"""
        if "image" not in request.FILES:
            return Response({"error": "No image file provided"}, status=status.HTTP_400_BAD_REQUEST)

        image_file = request.FILES["image"]

        if image_file.size > 5 * 1024 * 1024:
            return Response({"error": "Image must be less than 5MB"}, status=status.HTTP_400_BAD_REQUEST)

        allowed_types = ["image/jpeg", "image/png", "image/webp", "image/gif"]
        if image_file.content_type not in allowed_types:
            return Response({"error": "Invalid file type. Allowed: JPG, PNG, WEBP, GIF"}, status=status.HTTP_400_BAD_REQUEST)

        try:
            tenant = getattr(request, "tenant", None)
            if not tenant and request.user.is_authenticated:
                tenant = getattr(request.user, "tenant", None)

            if not tenant:
                return Response({"error": "No tenant context found."}, status=status.HTTP_400_BAD_REQUEST)

            upload_result = cloudinary.uploader.upload(
                image_file,
                folder=f"tenants/{tenant.slug}/landing",
                public_id=f"hero_{tenant.slug}",
                overwrite=True,
                resource_type="image",
                transformation=[
                    {"width": 1920, "height": 1080, "crop": "limit"},
                    {"quality": "auto"},
                    {"fetch_format": "auto"},
                ],
            )

            hero_url = upload_result["secure_url"]

            from schoolSettings.models import TenantLandingPage
            landing, _ = TenantLandingPage.objects.get_or_create(tenant=tenant)
            landing.hero_image = hero_url
            landing.save(update_fields=["hero_image"])

            return Response({"url": hero_url, "message": "Hero image uploaded successfully"}, status=status.HTTP_200_OK)

        except Exception as e:
            import traceback
            traceback.print_exc()
            return Response({"error": f"Upload failed: {str(e)}"}, status=status.HTTP_500_INTERNAL_SERVER_ERROR)

    @action(detail=False, methods=['get', 'patch'])
    def current(self, request):
        """Get or update current tenant settings."""
        tenant = getattr(request, 'tenant', None)
        if not tenant:
            logger.error("TenantSettings.current: No tenant context found")
            return Response({'error': 'No tenant context'}, status=400)

        settings_obj, created = TenantSettings.objects.get_or_create(
            tenant=tenant)
        logger.info(
            f"TenantSettings.current: tenant={tenant.slug}, created={created}")

        if request.method == 'PATCH':
            logger.warning(
                f"PATCH school_name={request.data.get('school_name')} tenant={tenant} tenant.name={tenant.name}"
            )
            serializer = TenantSettingsSerializer(
                settings_obj, data=request.data, partial=True
            )
            if serializer.is_valid():
                serializer.save()
                school_name = request.data.get("school_name", "").strip()
                if school_name:
                    tenant.name = school_name
                    tenant.save(update_fields=["name"])
                cache.delete(f"tenant_settings_{tenant.id}")
                settings_obj.refresh_from_db()
                settings_obj.tenant.refresh_from_db()
                return Response(TenantSettingsSerializer(settings_obj).data)

            logger.error(
                f"TenantSettings PATCH validation errors: {serializer.errors}")
            return Response(serializer.errors, status=400)

        logger.info(
            f"TenantSettings GET: Returning settings for {tenant.slug}")
        return Response(TenantSettingsSerializer(settings_obj).data)

    @action(detail=False, methods=['get', 'patch'], url_path='nursery-report-style')
    def nursery_report_style(self, request):
        """Get or update the nursery report style (STANDARD vs DEVELOPMENTAL)."""
        tenant = getattr(request, 'tenant', None)
        if not tenant:
            return Response({'error': 'No tenant context'}, status=400)

        settings_obj, created = TenantSettings.objects.get_or_create(
            tenant=tenant)

        if request.method == 'PATCH':
            serializer = NurseryReportStyleSerializer(
                settings_obj, data=request.data, partial=True
            )
            if serializer.is_valid():
                serializer.save()
                cache.delete(f"tenant_settings_{tenant.id}")
                return Response(serializer.data)
            return Response(serializer.errors, status=400)

        return Response(NurseryReportStyleSerializer(settings_obj).data)


# ============ Invoice Management ============

class TenantInvoiceViewSet(viewsets.ReadOnlyModelViewSet):
    """
    A school's invoices. Read-only over the API: amounts and status change
    only through generate, payments, and the platform admin - a writable
    serializer let any signed-in user set amount_paid on their own invoice.
    """
    serializer_class = TenantInvoiceSerializer
    permission_classes = [IsAuthenticated]
    pagination_class = StandardResultsPagination
    filter_backends = [DjangoFilterBackend, SearchFilter, OrderingFilter]
    filterset_fields = ['status', 'billing_period', 'tenant']
    search_fields = ['invoice_number', 'tenant__name']
    ordering_fields = ['issue_date', 'due_date', 'total_amount']
    ordering = ['-issue_date', '-created_at']

    def get_queryset(self):
        invoices = TenantInvoice.objects.select_related(
            'tenant', 'academic_session', 'term__term_type',
        ).prefetch_related('line_items', 'payments')
        tenant = getattr(self.request, 'tenant', None)
        if tenant:
            return invoices.filter(tenant=tenant)
        # Platform admins see every school's
        if self.request.user.is_platform_staff:
            return invoices
        return TenantInvoice.objects.none()

    @action(detail=False, methods=['get'])
    def current(self, request):
        """Get current active invoice."""
        tenant = getattr(request, 'tenant', None)
        if not tenant:
            return Response({'error': 'No tenant context'}, status=400)

        invoice = TenantInvoice.objects.filter(
            tenant=tenant,
            status__in=['draft', 'pending', 'partially_paid']
        ).first()

        if not invoice:
            return Response({'message': 'No active invoice'}, status=404)

        return Response(TenantInvoiceSerializer(invoice).data)

    def _billing_period(self, data):
        billing_period = data.get('billing_period', 'term')
        if billing_period not in dict(TenantInvoice.BILLING_PERIOD_CHOICES):
            return None
        return billing_period

    def _billed_tenant(self, request, data):
        """The school to bill: the request's own, or one a platform admin names."""
        tenant_id = data.get('tenant')
        if tenant_id and request.user.is_platform_staff:
            try:
                return Tenant.objects.filter(id=tenant_id).first()
            except (ValueError, DjangoValidationError):
                return None
        return getattr(request, 'tenant', None)

    @action(detail=False, methods=['get'],
            permission_classes=[IsAuthenticated, IsTenantOwner | IsPlatformAdmin])
    def quote(self, request):
        """What an invoice for the current term or session would come to."""
        tenant = self._billed_tenant(request, request.query_params)
        if not tenant:
            return Response({'error': 'No tenant context'}, status=400)
        billing_period = self._billing_period(request.query_params)
        if billing_period is None:
            return Response({'error': "billing_period must be 'term' or 'session'"}, status=400)

        try:
            q = billing.quote(tenant, billing_period)
        except billing.BillingError as e:
            return Response({'error': str(e)}, status=400)

        return Response({
            'billing_period': q.billing_period,
            'academic_session': q.academic_session.id,
            'academic_session_name': q.academic_session.name,
            'term': q.term.id if q.term else None,
            'term_name': q.term.get_name_display() if q.term else None,
            'student_count': q.student_count,
            'lines': [
                {
                    'item_type': line.item_type,
                    'service': line.service,
                    'description': line.description,
                    'quantity': line.quantity,
                    'unit_price': str(line.unit_price),
                    'amount': str(line.amount),
                }
                for line in q.lines
            ],
            'total': str(q.total),
        })

    @action(detail=False, methods=['post'],
            permission_classes=[IsAuthenticated, IsTenantOwner | IsPlatformAdmin])
    def generate(self, request):
        """
        Raise the invoice for the current term or session, or bring the
        unpaid one already raised up to date. A platform admin names the
        school with `tenant`.
        """
        tenant = self._billed_tenant(request, request.data)
        if not tenant:
            return Response({'error': 'No tenant context'}, status=400)
        billing_period = self._billing_period(request.data)
        if billing_period is None:
            return Response({'error': "billing_period must be 'term' or 'session'"}, status=400)

        try:
            invoice, created = billing.invoice_for_period(tenant, billing_period)
        except billing.BillingError as e:
            return Response({'error': str(e)}, status=400)

        return Response(
            TenantInvoiceSerializer(invoice).data,
            status=status.HTTP_201_CREATED if created else status.HTTP_200_OK)

    @action(detail=True, methods=['get'],
            permission_classes=[IsAuthenticated, IsTenantOwner | IsPlatformAdmin])
    def pdf(self, request, pk=None):
        """
        The invoice as a PDF, for a school admin to pass to whoever approves
        the payment.
        """
        from django.http import HttpResponse
        from .invoice_pdf import invoice_filename, render_invoice_pdf

        invoice = self.get_object()
        response = HttpResponse(render_invoice_pdf(invoice), content_type='application/pdf')
        response['Content-Disposition'] = f'attachment; filename="{invoice_filename(invoice)}"'
        return response

    @action(detail=False, methods=['get'], url_path='platform-summary',
            permission_classes=[IsAuthenticated, IsPlatformAdmin])
    def platform_summary(self, request):
        """What the platform has billed, collected, and is still owed."""
        invoices = TenantInvoice.objects.exclude(status='cancelled')
        unpaid = invoices.filter(balance_due__gt=0)
        overdue = unpaid.filter(due_date__lt=timezone.localdate())
        totals = invoices.aggregate(invoiced=Sum('total_amount'), paid=Sum('amount_paid'))
        outstanding = unpaid.aggregate(total=Sum('balance_due'))['total']
        overdue_total = overdue.aggregate(total=Sum('balance_due'))['total']

        collected = {'paystack': 0.0, 'manual': 0.0}
        for row in (TenantPayment.objects.filter(status='confirmed')
                    .values('payment_method').annotate(total=Sum('amount'))):
            collected[row['payment_method']] = float(row['total'] or 0)

        return Response({
            'total_invoiced': float(totals['invoiced'] or 0),
            'total_collected': float(totals['paid'] or 0),
            'collected_by_paystack': collected['paystack'],
            'collected_by_transfer': collected['manual'],
            'total_outstanding': float(outstanding or 0),
            'unpaid_count': unpaid.count(),
            'schools_owing': unpaid.values('tenant').distinct().count(),
            'overdue_total': float(overdue_total or 0),
            'overdue_count': overdue.count(),
            'transfers_awaiting_confirmation': TenantPayment.objects.filter(
                payment_method='manual', status='pending').count(),
        })

    def _money(self, value):
        try:
            amount = Decimal(str(value))
        except (InvalidOperation, TypeError, ValueError):
            return None
        return amount if amount.is_finite() else None

    @action(detail=True, methods=['post'], permission_classes=[IsAuthenticated, IsPlatformAdmin])
    def discount(self, request, pk=None):
        """Take an amount off an invoice, with the reason recorded on it."""
        invoice = self.get_object()
        if invoice.status in ('paid', 'cancelled'):
            return Response({'error': f'A {invoice.status} invoice cannot be discounted'}, status=400)

        amount = self._money(request.data.get('amount'))
        if amount is None or amount < 0 or amount > invoice.subtotal:
            return Response(
                {'error': 'Discount must be between 0 and the invoice subtotal'}, status=400)

        invoice.discount_amount = amount
        invoice.discount_reason = (request.data.get('reason') or '').strip()[:255]
        invoice.save()
        return Response(TenantInvoiceSerializer(invoice).data)

    @action(detail=True, methods=['post'], url_path='min-students',
            permission_classes=[IsAuthenticated, IsPlatformAdmin])
    def min_students(self, request, pk=None):
        """
        Bill at least `count` students, for ones the school has admitted but
        not yet enrolled in the app, with the `reason` printed on the invoice.
        0 goes back to billing just the enrolled students.
        """
        invoice = self.get_object()
        if invoice.status == 'cancelled' or billing.is_settled_or_settling(invoice):
            return Response(
                {'error': 'Only an invoice nothing has been paid towards can be changed'},
                status=400)
        try:
            count = int(request.data.get('count'))
        except (TypeError, ValueError):
            return Response({'error': 'count must be a whole number'}, status=400)
        if not 0 <= count <= 100000:
            return Response({'error': 'count must be between 0 and 100000'}, status=400)

        invoice.min_student_count = count
        invoice.min_student_reason = (
            (request.data.get('reason') or '').strip()[:255] if count else '')
        invoice.save()
        billing.refresh_invoice(invoice)
        invoice.refresh_from_db()
        return Response(TenantInvoiceSerializer(invoice).data)

    @action(detail=True, methods=['post'], permission_classes=[IsAuthenticated, IsPlatformAdmin])
    def cancel(self, request, pk=None):
        """Cancel an invoice nobody has paid anything towards."""
        invoice = self.get_object()
        if invoice.status == 'cancelled':
            return Response({'error': 'Invoice is already cancelled'}, status=400)
        if billing.is_settled_or_settling(invoice):
            return Response(
                {'error': 'An invoice with payments against it cannot be cancelled'}, status=400)

        reason = (request.data.get('reason') or '').strip()
        invoice.status = 'cancelled'
        if reason:
            invoice.admin_notes = f"{invoice.admin_notes}\nCancelled: {reason}".strip()
        invoice.save()
        # The texts it charged for were still sent: the next invoice bills them.
        invoice.sent_sms.update(invoice=None)
        return Response(TenantInvoiceSerializer(invoice).data)

    @action(detail=True, methods=['post'], url_path='record-payment',
            permission_classes=[IsAuthenticated, IsPlatformAdmin])
    def record_payment(self, request, pk=None):
        """
        Record money the platform received outside the app - cash, cheque, a
        transfer the school never reported - as a confirmed payment.
        """
        invoice = self.get_object()
        if invoice.status == 'cancelled':
            return Response({'error': 'Cannot record a payment on a cancelled invoice'}, status=400)

        amount = self._money(request.data.get('amount'))
        if amount is None or amount <= 0 or amount > invoice.balance_due:
            return Response(
                {'error': 'Amount must be more than 0 and no more than the balance due'}, status=400)

        with transaction.atomic():
            TenantPayment.objects.create(
                invoice=invoice, amount=amount, payment_method='manual',
                status='confirmed', confirmed_by=request.user,
                confirmed_at=timezone.now(),
                confirmation_notes=(request.data.get('notes') or '').strip(),
            )
            invoice.record_payment(amount)

        invoice.refresh_from_db()
        return Response(TenantInvoiceSerializer(invoice).data)

    @action(detail=True, methods=['post'])
    def recalculate(self, request, pk=None):
        """Recalculate invoice totals."""
        invoice = self.get_object()

        if invoice.status in ['paid', 'cancelled']:
            return Response({
                'error': 'Cannot recalculate paid or cancelled invoices'
            }, status=400)

        invoice.recalculate_totals()
        return Response({
            'message': 'Invoice recalculated',
            'invoice': TenantInvoiceSerializer(invoice).data
        })

    @action(detail=False, methods=['get'])
    def summary(self, request):
        """Get invoice summary for tenant."""
        tenant = getattr(request, 'tenant', None)
        if not tenant:
            return Response({'error': 'No tenant context'}, status=400)

        invoices = TenantInvoice.objects.filter(tenant=tenant)

        summary = invoices.aggregate(
            total_invoiced=Sum('total_amount'),
            total_paid=Sum('amount_paid'),
        )

        total_invoiced = summary['total_invoiced'] or 0
        total_paid = summary['total_paid'] or 0

        return Response({
            'total_invoices': invoices.count(),
            'total_invoiced': float(total_invoiced),
            'total_paid': float(total_paid),
            'total_outstanding': float(total_invoiced - total_paid),
            'pending_count': invoices.filter(status='pending').count(),
            'overdue_count': invoices.filter(status='overdue').count(),
        })


# ============ Payment Management ============

class TenantPaymentViewSet(viewsets.ReadOnlyModelViewSet):
    """
    A school's payments. Read-only over the API: they are created and settled
    only through the actions below, since a writable serializer let a school
    post a payment as already confirmed.
    """
    serializer_class = TenantPaymentSerializer
    permission_classes = [IsAuthenticated]
    filter_backends = [DjangoFilterBackend, SearchFilter, OrderingFilter]
    filterset_fields = ['status', 'payment_method']
    search_fields = ['reference', 'paystack_reference']
    ordering = ['-created_at']

    def get_queryset(self):
        tenant = getattr(self.request, 'tenant', None)
        if tenant:
            return TenantPayment.objects.filter(invoice__tenant=tenant)
        if self.request.user.is_platform_staff:
            return TenantPayment.objects.all()
        return TenantPayment.objects.none()

    @action(detail=False, methods=['post'])
    def record_manual(self, request):
        """Record a manual payment (bank transfer)."""
        tenant = getattr(request, 'tenant', None)
        if not tenant:
            return Response({'error': 'No tenant context'}, status=400)

        invoice_id = request.data.get('invoice_id')
        if not invoice_id:
            return Response({'error': 'invoice_id is required'}, status=400)

        try:
            invoice = TenantInvoice.objects.get(id=invoice_id, tenant=tenant)
        except TenantInvoice.DoesNotExist:
            return Response({'error': 'Invoice not found'}, status=404)

        serializer = ManualPaymentSerializer(data=request.data)
        if not serializer.is_valid():
            return Response(serializer.errors, status=400)

        # Create pending payment
        payment = TenantPayment.objects.create(
            invoice=invoice,
            amount=serializer.validated_data['amount'],
            payment_method='manual',
            status='pending',
            bank_name=serializer.validated_data.get('bank_name', ''),
            account_name=serializer.validated_data.get('account_name', ''),
            payment_proof=serializer.validated_data.get('payment_proof', ''),
            confirmation_notes=serializer.validated_data.get('notes', ''),
        )

        return Response({
            'message': 'Payment recorded and pending confirmation',
            'payment': TenantPaymentSerializer(payment).data
        }, status=status.HTTP_201_CREATED)

    @action(detail=False, methods=['post'])
    def initialize_paystack(self, request):
        """Initialize Paystack payment."""
        tenant = getattr(request, 'tenant', None)
        if not tenant:
            return Response({'error': 'No tenant context'}, status=400)

        serializer = PaystackInitializeSerializer(data=request.data)
        if not serializer.is_valid():
            return Response(serializer.errors, status=400)

        invoice_id = serializer.validated_data['invoice_id']
        callback_url = serializer.validated_data.get('callback_url')

        try:
            invoice = TenantInvoice.objects.get(id=invoice_id, tenant=tenant)
        except TenantInvoice.DoesNotExist:
            return Response({'error': 'Invoice not found'}, status=404)

        if invoice.balance_due <= 0:
            return Response({'error': 'Invoice already paid'}, status=400)

        # Initialize Paystack payment
        import requests
        import secrets

        paystack_secret = getattr(settings, 'PAYSTACK_SECRET_KEY', '') or ''
        if not paystack_secret.strip():
            logger.error("initialize_paystack: PAYSTACK_SECRET_KEY is not set")
            return Response(
                {'error': 'Online payment is not set up on the platform yet. '
                          'Pay by bank transfer, or contact Nuventa.'}, status=503)
        reference = f"TNT-{tenant.slug}-{secrets.token_hex(8).upper()}"

        # Create pending payment record
        payment = TenantPayment.objects.create(
            invoice=invoice,
            amount=invoice.balance_due,
            payment_method='paystack',
            status='pending',
            reference=reference,
        )

        # Call Paystack API
        try:
            response = requests.post(
                'https://api.paystack.co/transaction/initialize',
                headers={
                    'Authorization': f'Bearer {paystack_secret}',
                    'Content-Type': 'application/json'
                },
                json={
                    'email': tenant.owner_email,
                    # Paystack uses kobo
                    'amount': int(invoice.balance_due * 100),
                    'reference': reference,
                    'callback_url': callback_url,
                    'metadata': {
                        'tenant_id': str(tenant.id),
                        'invoice_id': str(invoice.id),
                        'payment_id': str(payment.id),
                    }
                },
                timeout=30,
            )

            try:
                data = response.json()
            except ValueError:
                data = {}
            if response.status_code == 200 and data.get('status'):
                return Response({
                    'message': 'Payment initialized',
                    'authorization_url': data['data']['authorization_url'],
                    'access_code': data['data']['access_code'],
                    'reference': reference,
                })

            # Paystack says why it refused; that used to be thrown away, which
            # left only "Failed to initialize payment" in the logs.
            reason = data.get('message') or response.text[:200]
            logger.error(
                "initialize_paystack refused for %s invoice %s: HTTP %s, %s",
                tenant.slug, invoice.id, response.status_code, reason)
            payment.status = 'failed'
            payment.save()
            return Response(
                {'error': f"Paystack refused the payment: {reason}"}, status=502)

        except Exception as e:
            logger.error(f"Paystack initialization error: {str(e)}")
            payment.status = 'failed'
            payment.save()
            return Response({'error': 'Payment gateway error'}, status=500)

    @action(detail=False, methods=['post'])
    def verify_paystack(self, request):
        """Verify Paystack payment."""
        serializer = PaystackVerifySerializer(data=request.data)
        if not serializer.is_valid():
            return Response(serializer.errors, status=400)

        reference = serializer.validated_data['reference']

        try:
            payment = TenantPayment.objects.get(reference=reference)
        except TenantPayment.DoesNotExist:
            return Response({'error': 'Payment not found'}, status=404)

        if payment.status == 'confirmed':
            return Response({
                'message': 'Payment already verified',
                'payment': TenantPaymentSerializer(payment).data
            })

        # Verify with Paystack
        import requests

        paystack_secret = getattr(settings, 'PAYSTACK_SECRET_KEY', '')

        try:
            response = requests.get(
                f'https://api.paystack.co/transaction/verify/{reference}',
                headers={'Authorization': f'Bearer {paystack_secret}'}
            )

            if response.status_code == 200:
                data = response.json()
                if data['status'] and data['data']['status'] == 'success':
                    payment.status = 'confirmed'
                    payment.paystack_reference = data['data']['reference']
                    payment.paystack_transaction_id = str(data['data']['id'])
                    payment.confirmed_at = timezone.now()
                    payment.save()

                    # Update invoice
                    payment.invoice.record_payment(payment.amount)

                    return Response({
                        'message': 'Payment verified successfully',
                        'payment': TenantPaymentSerializer(payment).data
                    })
                else:
                    payment.status = 'failed'
                    payment.save()
                    return Response({'error': 'Payment was not successful'}, status=400)

            return Response({'error': 'Verification failed'}, status=500)

        except Exception as e:
            logger.error(f"Paystack verification error: {str(e)}")
            return Response({'error': 'Verification error'}, status=500)

    @action(detail=False, methods=['get'], url_path='pending-verification')
    def pending_verification(self, request):
        """
        Bank transfers from every school awaiting a platform admin, oldest
        first - the queue behind confirm and reject, so it takes the same
        check. Paystack payments are left out: they also sit at 'pending'
        from checkout until verify_paystack, but settle themselves.
        """
        if not request.user.is_platform_staff:
            return Response({'error': 'Permission denied'}, status=403)

        payments = (
            TenantPayment.objects
            .filter(payment_method='manual', status='pending')
            .select_related('invoice__tenant')
            .prefetch_related('invoice__line_items')
            .order_by('created_at')
        )
        paginator = StandardResultsPagination()
        page = paginator.paginate_queryset(payments, request, view=self)
        return paginator.get_paginated_response(
            PendingPaymentSerializer(page, many=True).data)

    @action(detail=True, methods=['post'], permission_classes=[IsAuthenticated, IsPlatformAdmin])
    def receipt(self, request, pk=None):
        """
        A receipt PDF for a confirmed payment, for the platform admin to send
        the school. `received_from` replaces the school's name as the payer
        (say, the proprietor's), and `note` is printed on it.
        """
        from django.http import HttpResponse
        from .invoice_pdf import receipt_filename, render_receipt_pdf

        payment = self.get_object()
        if payment.status != 'confirmed':
            return Response({'error': 'Only a confirmed payment has a receipt'}, status=400)

        pdf = render_receipt_pdf(
            payment,
            received_from=str(request.data.get('received_from') or '')[:255],
            note=str(request.data.get('note') or '')[:1000],
            issued_by=request.user.get_full_name(),
        )
        response = HttpResponse(pdf, content_type='application/pdf')
        response['Content-Disposition'] = f'attachment; filename="{receipt_filename(payment)}"'
        return response

    @action(detail=True, methods=['get'], url_path='receipt-recipients',
            permission_classes=[IsAuthenticated, IsPlatformAdmin])
    def receipt_recipients(self, request, pk=None):
        """Who a receipt would be emailed to: the owner email, and admins to copy in."""
        from .receipts import school_admins

        tenant = self.get_object().invoice.tenant
        return Response({
            'school_name': tenant.name,
            'owner_email': tenant.owner_email or '',
            'admins': school_admins(tenant),
        })

    @action(detail=True, methods=['post'], url_path='send-receipt',
            permission_classes=[IsAuthenticated, IsPlatformAdmin])
    def send_receipt(self, request, pk=None):
        """
        Email a confirmed payment's receipt to the school's owner email,
        copying in the addresses in `cc`. Takes `received_from` and `note` as
        the receipt download does.
        """
        from .receipts import ReceiptEmailError, send_receipt

        payment = self.get_object()
        if payment.status != 'confirmed':
            return Response({'error': 'Only a confirmed payment has a receipt'}, status=400)
        cc = request.data.get('cc') or []
        if not isinstance(cc, list):
            return Response({'error': 'cc must be a list of email addresses'}, status=400)

        try:
            sent = send_receipt(
                payment, cc=cc,
                received_from=str(request.data.get('received_from') or '')[:255],
                note=str(request.data.get('note') or '')[:1000],
                issued_by=request.user.get_full_name(),
            )
        except ReceiptEmailError as e:
            return Response({'error': str(e)}, status=400)
        return Response({'to': sent.to, 'cc': sent.cc})

    @action(detail=True, methods=['post'])
    def confirm(self, request, pk=None):
        """Confirm a manual payment (admin only)."""
        if not request.user.is_platform_staff:
            return Response({'error': 'Permission denied'}, status=403)

        payment = self.get_object()

        if payment.status == 'confirmed':
            return Response({'error': 'Payment already confirmed'}, status=400)

        payment.status = 'confirmed'
        payment.confirmed_by = request.user
        payment.confirmed_at = timezone.now()
        payment.confirmation_notes = request.data.get(
            'notes', payment.confirmation_notes)
        payment.save()

        # Update invoice
        payment.invoice.record_payment(payment.amount)

        return Response({
            'message': 'Payment confirmed',
            'payment': TenantPaymentSerializer(payment).data
        })

    @action(detail=True, methods=['post'])
    def reject(self, request, pk=None):
        """Reject a manual payment (admin only)."""
        if not request.user.is_platform_staff:
            return Response({'error': 'Permission denied'}, status=403)

        payment = self.get_object()

        if payment.status != 'pending':
            return Response({'error': 'Can only reject pending payments'}, status=400)

        payment.status = 'failed'
        payment.confirmation_notes = request.data.get(
            'reason', 'Payment rejected')
        payment.save()

        return Response({
            'message': 'Payment rejected',
            'payment': TenantPaymentSerializer(payment).data
        })


# ============ Tenant Invitation ============

class TenantInvitationViewSet(viewsets.ModelViewSet):
    """ViewSet for managing tenant invitations."""
    serializer_class = TenantInvitationSerializer
    permission_classes = [IsAuthenticated, IsTenantOwner]
    filter_backends = [DjangoFilterBackend, SearchFilter, OrderingFilter]
    filterset_fields = ['status', 'role']
    search_fields = ['email']
    ordering = ['-created_at']

    def get_queryset(self):
        tenant = getattr(self.request, 'tenant', None)
        if tenant:
            return TenantInvitation.objects.filter(tenant=tenant)
        return TenantInvitation.objects.none()

    def perform_create(self, serializer):
        tenant = getattr(self.request, 'tenant', None)
        serializer.save(tenant=tenant, invited_by=self.request.user)

    @action(detail=False, methods=['post'], permission_classes=[AllowAny])
    def accept(self, request):
        """Accept an invitation."""
        token = request.data.get('token')
        if not token:
            return Response({'error': 'Token is required'}, status=400)

        try:
            invitation = TenantInvitation.objects.get(token=token)
        except TenantInvitation.DoesNotExist:
            return Response({'error': 'Invalid invitation'}, status=404)

        if not invitation.is_valid:
            if invitation.is_expired:
                return Response({'error': 'Invitation has expired'}, status=400)
            return Response({'error': 'Invitation is no longer valid'}, status=400)

        # Return invitation details for registration
        return Response({
            'invitation': TenantInvitationSerializer(invitation).data,
            'message': 'Please complete registration'
        })

    @action(detail=True, methods=['post'])
    def resend(self, request, pk=None):
        """Resend invitation email."""
        invitation = self.get_object()

        if invitation.status != 'pending':
            return Response({'error': 'Can only resend pending invitations'}, status=400)

        # Regenerate token and extend expiry
        invitation.regenerate_token()

        # Send email with new invitation link
        from utils.email import send_email_via_brevo

        # Build invitation URL
        frontend_port = getattr(settings, 'FRONTEND_PORT', '5173')
        is_development = getattr(settings, 'DEBUG', False)
        tenant = invitation.tenant

        if is_development:
            # Development: use localhost with subdomain
            invitation_url = f"http://{tenant.slug}.localhost:{frontend_port}/accept-invitation?token={invitation.token}"
        else:
            # Production: use actual domain
            platform_domain = getattr(
                settings, "PLATFORM_DOMAIN", "nuventacloud.com")
            invitation_url = f"https://{tenant.slug}.{platform_domain}/accept-invitation?token={invitation.token}"

        # Create email content
        subject = f"Invitation to join {tenant.name} - Reminder"
        html_content = f"""
        <html>
            <body style="font-family: Arial, sans-serif; line-height: 1.6; color: #333;">
                <div style="max-width: 600px; margin: 0 auto; padding: 20px;">
                    <h2 style="color: #2563eb;">You're Invited to Join {tenant.name}</h2>
                    <p>Hello,</p>
                    <p>This is a reminder that you have been invited to join <strong>{tenant.name}</strong> as a <strong>{invitation.get_role_display()}</strong>.</p>
                    <p>This invitation was sent by {invitation.invited_by.get_full_name() if invitation.invited_by else 'the school administrator'}.</p>
                    <div style="margin: 30px 0;">
                        <a href="{invitation_url}"
                           style="background-color: #2563eb; color: white; padding: 12px 24px; text-decoration: none; border-radius: 5px; display: inline-block;">
                            Accept Invitation
                        </a>
                    </div>
                    <p style="color: #666; font-size: 14px;">
                        Or copy and paste this link into your browser:<br>
                        <a href="{invitation_url}" style="color: #2563eb;">{invitation_url}</a>
                    </p>
                    <p style="color: #666; font-size: 14px;">
                        This invitation will expire on {invitation.expires_at.strftime('%B %d, %Y at %I:%M %p')}.
                    </p>
                    <hr style="border: none; border-top: 1px solid #e5e7eb; margin: 30px 0;">
                    <p style="color: #999; font-size: 12px;">
                        If you didn't expect this invitation, you can safely ignore this email.
                    </p>
                </div>
            </body>
        </html>
        """

        # Send the email
        try:
            status_code, response_text = send_email_via_brevo(
                subject=subject,
                html_content=html_content,
                to_email=invitation.email
            )

            if status_code in [200, 201]:
                logger.info(
                    f"Invitation resent to {invitation.email} for tenant {tenant.slug}")
                return Response({
                    'message': 'Invitation resent successfully',
                    'invitation': TenantInvitationSerializer(invitation).data
                })
            else:
                logger.warning(
                    f"Email sending returned status {status_code}: {response_text}")
                # Still return success since invitation was regenerated
                return Response({
                    'message': 'Invitation regenerated, but email delivery may have failed',
                    'invitation': TenantInvitationSerializer(invitation).data,
                    'email_status': 'warning'
                })

        except Exception as e:
            logger.error(f"Failed to send invitation email: {str(e)}")
            # Still return success since invitation was regenerated
            return Response({
                'message': 'Invitation regenerated, but email sending failed',
                'invitation': TenantInvitationSerializer(invitation).data,
                'email_status': 'failed',
                'email_error': str(e)
            })

    @action(detail=True, methods=['post'])
    def revoke(self, request, pk=None):
        """Revoke an invitation."""
        invitation = self.get_object()

        if invitation.status != 'pending':
            return Response({'error': 'Can only revoke pending invitations'}, status=400)

        invitation.status = 'revoked'
        invitation.save()

        return Response({
            'message': 'Invitation revoked',
            'invitation': TenantInvitationSerializer(invitation).data
        })
