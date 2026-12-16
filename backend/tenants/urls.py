# tenants/urls.py
from django.urls import path, include
from rest_framework.routers import DefaultRouter

from .views import (
    # Registration
    SchoolRegistrationView,
    CheckSlugView,
    CheckDomainView,
    PublicTenantView,
    PublicTenantByDomainView,
    SetupTokenExchangeView,
    # Tenant management
    TenantViewSet,
    CurrentTenantView,
    # Services
    ServiceManagementViewSet,
    ServicePricingViewSet,
    # Domain
    DomainManagementViewSet,
    # Settings
    TenantSettingsViewSet,
    # Invoices and Payments
    TenantInvoiceViewSet,
    TenantPaymentViewSet,
    # Invitations
    TenantInvitationViewSet,
    PlatformInfoView,
    # Platform content and platform users
    PlatformContentView,
    SeasonalDecorationView,
    SeasonalDecorationImageView,
    ShowcaseSchoolsView,
    PlatformUserViewSet,
    DemoRequestViewSet,
    ReviewInviteViewSet,
    ClientReviewViewSet,
    ReviewFormView,
    PublicReviewsView,
)
from .affiliates import AffiliateSignupView, AffiliateResendView, AffiliateVerifyView

router = DefaultRouter()
router.register(r'list', TenantViewSet, basename='tenant')
router.register(r'pricing', ServicePricingViewSet, basename='service-pricing')
router.register(r'invoices', TenantInvoiceViewSet, basename='tenant-invoice')
router.register(r'payments', TenantPaymentViewSet, basename='tenant-payment')
router.register(r'invitations', TenantInvitationViewSet,
                basename='tenant-invitation')
router.register(r'platform-users', PlatformUserViewSet, basename='platform-user')
router.register(r'demo-requests', DemoRequestViewSet, basename='demo-request')
router.register(r'review-invites', ReviewInviteViewSet, basename='review-invite')
router.register(r'reviews', ClientReviewViewSet, basename='client-review')

# Service management as a ViewSet
service_list = ServiceManagementViewSet.as_view({
    'get': 'list',
})
service_toggle = ServiceManagementViewSet.as_view({
    'post': 'toggle',
})

# Domain management
domain_current = DomainManagementViewSet.as_view({
    'get': 'current',
})
domain_set = DomainManagementViewSet.as_view({
    'post': 'set_custom_domain',
})
domain_verify = DomainManagementViewSet.as_view({
    'post': 'verify_domain',
})
domain_remove = DomainManagementViewSet.as_view({
    'post': 'remove_custom_domain',
})

# Settings views
settings_current = TenantSettingsViewSet.as_view({
    'get': 'current',
    'patch': 'current',
})

settings_nursery_report_style = TenantSettingsViewSet.as_view({
    'get': 'nursery_report_style',
    'patch': 'nursery_report_style',
})

settings_upload_logo = TenantSettingsViewSet.as_view({"post": "upload_logo"})

settings_upload_favicon = TenantSettingsViewSet.as_view(
    {"post": "upload_favicon"})

settings_upload_hero_image = TenantSettingsViewSet.as_view(
    {"post": "upload_hero_image"})

urlpatterns = [
    # Include router URLs
    path("", include(router.urls)),
    # Public registration endpoints (no auth required)
    path("register/", SchoolRegistrationView.as_view(), name="school-register"),
    path("check-slug/", CheckSlugView.as_view(), name="check-slug"),
    path("check-domain/", CheckDomainView.as_view(), name="check-domain"),
    path("public/by-domain/", PublicTenantByDomainView.as_view(),
         name="public-tenant-by-domain"),
    # Feedback links and the homepage's reviews. Before public/<slug>/, which
    # would otherwise take "reviews" for a school's slug.
    path("public/reviews/", PublicReviewsView.as_view(), name="public-reviews"),
    path("public/review-form/<str:token>/", ReviewFormView.as_view(),
         name="review-form"),
    # "Earn with us" affiliate applications, also before public/<slug>/.
    path("public/affiliates/apply/", AffiliateSignupView.as_view(),
         name="affiliate-apply"),
    path("public/affiliates/resend/", AffiliateResendView.as_view(),
         name="affiliate-resend"),
    path("public/affiliates/verify/", AffiliateVerifyView.as_view(),
         name="affiliate-verify"),
    path("public/<slug:slug>/", PublicTenantView.as_view(), name="public-tenant"),
    path(
        "setup/exchange/", SetupTokenExchangeView.as_view(), name="setup-token-exchange"
    ),
    path("api/platform/info/", PlatformInfoView.as_view(), name="platform-info"),
    path("platform-content/", PlatformContentView.as_view(), name="platform-content"),
    path("seasonal-decoration/", SeasonalDecorationView.as_view(), name="seasonal-decoration"),
    path("seasonal-decoration/image/", SeasonalDecorationImageView.as_view(), name="seasonal-decoration-image"),
    path("showcase/", ShowcaseSchoolsView.as_view(), name="showcase-schools"),
    # Current tenant context
    path("current/", CurrentTenantView.as_view(), name="current-tenant"),

    # Service management
    path("services/", service_list, name="service-list"),
    path("services/toggle/", service_toggle, name="service-toggle"),
    # Domain management
    path("domain/", domain_current, name="domain-current"),
    path("domain/set/", domain_set, name="domain-set"),
    path("domain/verify/", domain_verify, name="domain-verify"),
    path("domain/remove/", domain_remove, name="domain-remove"),
    # Settings
    path("settings/current/", settings_current, name="tenant-settings"),
    path(
        "settings/nursery-report-style/",
        settings_nursery_report_style,
        name="tenant-settings-nursery-report-style",
    ),
    path(
        "settings/upload-logo/",
        settings_upload_logo,
        name="tenant-settings-upload-logo",
    ),
    path(
        "settings/upload-favicon/",
        settings_upload_favicon,
        name="tenant-settings-upload-favicon",
    ),
    path(
        "settings/upload-hero-image/",
        settings_upload_hero_image,
        name="tenant-settings-upload-hero-image",
    ),
]
