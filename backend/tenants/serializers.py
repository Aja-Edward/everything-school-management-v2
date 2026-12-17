# tenants/serializers.py
from rest_framework import serializers
from django.contrib.auth import get_user_model
from django.db import transaction
from django.utils import timezone
import secrets
import string

from .models import (
    Tenant, TenantService, ServicePricing, TenantSettings,
    TenantInvoice, TenantInvoiceLineItem, TenantPayment, TenantInvitation,
    TenantSetupToken, PlatformContent, DemoRequest, ReviewInvite, ClientReview,
    SeasonalDecoration,
)

User = get_user_model()

PLATFORM_ROLES = ('superadmin', 'platform_admin', 'marketer')


class TenantSerializer(serializers.ModelSerializer):
    """Serializer for Tenant model."""
    subdomain_url = serializers.ReadOnlyField()
    referred_by_name = serializers.SerializerMethodField()

    class Meta:
        model = Tenant
        fields = [
            'id', 'name', 'slug', 'custom_domain', 'custom_domain_verified',
            'status', 'is_active', 'owner_email', 'owner_name', 'owner_phone',
            'subdomain_url', 'created_at', 'activated_at',
            'referred_by', 'referred_by_name', 'show_on_homepage',
        ]
        read_only_fields = ['id', 'slug', 'status',
                            'is_active', 'created_at', 'activated_at']

    def get_referred_by_name(self, obj):
        if not obj.referred_by_id:
            return None
        u = obj.referred_by
        name = f"{u.first_name} {u.last_name}".strip()
        return name or u.username

    def validate_referred_by(self, value):
        if value is not None and getattr(value, 'role', None) not in PLATFORM_ROLES:
            raise serializers.ValidationError(
                "referred_by must be a platform user (superadmin, platform_admin, or marketer)."
            )
        return value


class SeasonalDecorationSerializer(serializers.ModelSerializer):
    """The platform-wide seasonal decoration, as the platform admin edits it."""
    is_showing = serializers.SerializerMethodField()
    exempt_schools = serializers.PrimaryKeyRelatedField(
        many=True, required=False, queryset=Tenant.objects.all(),
    )

    class Meta:
        model = SeasonalDecoration
        fields = [
            'image_url', 'message', 'is_enabled', 'starts_on', 'ends_on',
            'exempt_schools', 'is_showing', 'updated_at',
        ]
        read_only_fields = ['updated_at']

    def get_is_showing(self, obj):
        return obj.is_showing()

    def validate_image_url(self, value):
        # Only images we uploaded ourselves: every school's page loads it.
        if value and not value.startswith('https://res.cloudinary.com/'):
            raise serializers.ValidationError('Upload the image here instead of pasting a link.')
        return value

    def validate_message(self, value):
        return value.strip()

    def validate(self, attrs):
        starts = attrs.get('starts_on', getattr(self.instance, 'starts_on', None))
        ends = attrs.get('ends_on', getattr(self.instance, 'ends_on', None))
        if starts and ends and ends < starts:
            raise serializers.ValidationError({'ends_on': 'The end date is before the start date.'})
        return attrs


class PlatformContentSerializer(serializers.ModelSerializer):
    """The main marketing site's editable About/Contact copy (singleton)."""
    updated_by_name = serializers.SerializerMethodField()

    class Meta:
        model = PlatformContent
        fields = [
            'about_hero_title', 'about_hero_subtitle',
            'about_mission_title', 'about_mission_body',
            'about_vision_title', 'about_vision_body',
            'about_story_title', 'about_story_body',
            'about_values', 'about_stats',
            'contact_intro', 'contact_email', 'contact_phone',
            'contact_address', 'contact_office_hours', 'contact_whatsapp',
            'demo_video_url',
            'updated_at', 'updated_by_name',
        ]
        read_only_fields = ['updated_at']

    def get_updated_by_name(self, obj):
        if not obj.updated_by_id:
            return None
        u = obj.updated_by
        name = f"{u.first_name} {u.last_name}".strip()
        return name or u.username

    def validate_contact_whatsapp(self, value):
        digits = ''.join(ch for ch in value if ch.isdigit())
        if value and not 8 <= len(digits) <= 15:
            raise serializers.ValidationError(
                "Enter the number in international format, e.g. 2348012345678.")
        return digits


class DemoRequestSerializer(serializers.ModelSerializer):
    """What a school sends from the marketing site's demo form."""
    # Honeypot: hidden from people, filled in by bots. The view drops any
    # request that has it before it gets here.
    website = serializers.CharField(
        write_only=True, required=False, allow_blank=True)

    class Meta:
        model = DemoRequest
        fields = [
            'id', 'school_name', 'contact_name', 'role', 'phone', 'email',
            'location', 'student_count', 'preferred_contact', 'message',
            'source', 'website', 'created_at',
        ]
        read_only_fields = ['id', 'created_at']

    def validate_phone(self, value):
        digits = ''.join(ch for ch in value if ch.isdigit())
        if not 10 <= len(digits) <= 15:
            raise serializers.ValidationError(
                "Enter a phone number we can reach you on, e.g. 0801 234 5678.")
        return value.strip()

    def validate(self, attrs):
        if attrs.get('preferred_contact') == 'email' and not attrs.get('email'):
            raise serializers.ValidationError(
                {'email': "Add an email address, or choose another way to reach you."})
        attrs.pop('website', None)
        return attrs


class DemoRequestAdminSerializer(serializers.ModelSerializer):
    """A demo request as the platform admin sees it. Only the follow-up
    status and notes can be changed; what the school sent stays as sent."""

    class Meta:
        model = DemoRequest
        fields = [
            'id', 'school_name', 'contact_name', 'role', 'phone', 'email',
            'location', 'student_count', 'preferred_contact', 'message',
            'source', 'status', 'notes', 'created_at', 'updated_at',
        ]
        read_only_fields = [
            'id', 'school_name', 'contact_name', 'role', 'phone', 'email',
            'location', 'student_count', 'preferred_contact', 'message',
            'source', 'created_at', 'updated_at',
        ]

    def validate_about_values(self, value):
        return self._validate_list_of_pairs(value, 'title', 'description')

    def validate_about_stats(self, value):
        return self._validate_list_of_pairs(value, 'value', 'label')

    @staticmethod
    def _validate_list_of_pairs(value, key_a, key_b):
        if not isinstance(value, list):
            raise serializers.ValidationError("Must be a list.")
        for item in value:
            if not isinstance(item, dict) or key_a not in item or key_b not in item:
                raise serializers.ValidationError(
                    f"Each item must be an object with '{key_a}' and '{key_b}'."
                )
        return value


class PlatformUserSerializer(serializers.ModelSerializer):
    """
    Platform-level staff accounts (tenant=None): the root superadmin, other
    platform admins, and marketers. Created and managed by a platform admin
    from the platform admin dashboard.
    """
    password = serializers.CharField(write_only=True, required=False, allow_blank=True)
    full_name = serializers.SerializerMethodField()
    referred_tenant_count = serializers.SerializerMethodField()

    class Meta:
        model = User
        fields = [
            'id', 'username', 'email', 'first_name', 'last_name', 'full_name',
            'role', 'is_active', 'date_joined', 'password', 'referred_tenant_count',
            'referral_code',
        ]
        # referral_code is auto-assigned by CustomUser.save() the first time a
        # marketer is saved without one - never settable through this API.
        read_only_fields = ['id', 'date_joined', 'referral_code']

    def get_full_name(self, obj):
        name = f"{obj.first_name} {obj.last_name}".strip()
        return name or obj.username

    def get_referred_tenant_count(self, obj):
        return obj.referred_tenants.count()

    def validate_role(self, value):
        # Creating another root superadmin is deliberately not exposed here -
        # that account is provisioned once via the create_platform_admin
        # management command, not spawned casually through a web form.
        if value not in ('platform_admin', 'marketer'):
            raise serializers.ValidationError(
                "role must be 'platform_admin' or 'marketer'."
            )
        return value

    def create(self, validated_data):
        password = validated_data.pop('password', None)
        validated_data['tenant'] = None
        validated_data['is_staff'] = validated_data.get('role') == 'platform_admin'
        validated_data['is_superuser'] = False
        user = User(**validated_data)
        if password:
            user.set_password(password)
        else:
            user.set_unusable_password()
        user.save()
        return user

    def update(self, instance, validated_data):
        password = validated_data.pop('password', None)
        for attr, val in validated_data.items():
            setattr(instance, attr, val)
        if 'role' in validated_data:
            instance.is_staff = validated_data['role'] == 'platform_admin'
        if password:
            instance.set_password(password)
        instance.save()
        return instance


class TenantSettingsSerializer(serializers.ModelSerializer):
    """Serializer for TenantSettings model."""
    school_name = serializers.CharField(source="tenant.name", read_only=True)

    class Meta:
        model = TenantSettings
        fields = [
            "tenant",
            "school_name",
            "school_code",
            "school_motto",
            "address",
            "city",
            "state",
            "country",
            "postal_code",
            "phone",
            "email",
            "website",
            "logo",
            "favicon",
            # Design & Branding
            "primary_color",
            "secondary_color",
            "theme",
            "typography",
            "border_radius",
            "shadow_style",
            "animations_enabled",
            "compact_mode",
            "dark_mode",
            "high_contrast",
            # Current Session/Term
            "current_session",
            "current_term",
            "billing_period",
            "timezone",
            "date_format",
            "language",
            "currency",
            "allow_student_registration",
            "allow_parent_registration",
            "require_email_verification",
            "session_timeout_minutes",
            "max_login_attempts",
            # The Security tab saves through this serializer. Without these it
            # silently dropped the master switch, the lockout duration and the
            # whole password policy, so each came back as its default.
            "security_features_enabled",
            "account_lock_duration_minutes",
            "password_min_length",
            "password_reset_interval_days",
            "password_require_numbers",
            "password_require_symbols",
            "password_require_uppercase",
            "password_expiration_days",
            "student_portal_enabled",
            "teacher_portal_enabled",
            "parent_portal_enabled",
            "academics_tab_enabled",
            "show_position_on_result",
            "show_class_average_on_result",
            "require_token_for_result",
            "show_subject_min_max",
            "nursery_subject_remark_from_grade",
            "primary_subject_remark_from_grade",
            "junior_secondary_subject_remark_from_grade",
            "senior_secondary_subject_remark_from_grade",
            "report_card",
            "show_physical_development",
            "physical_development_applies_to",
            "show_affective_domain",
            "show_psychomotor",
            "psychomotor_applies_to",
            "affective_domain_applies_to",
            "affective_domain_rating_mode",
            "psychomotor_rating_mode",
            # Academic Year
            "academic_year_start",
            "academic_year_end",
            "terms_per_year",
            "weeks_per_term",
            # Class Settings
            "allow_class_overflow",
            "enable_streaming",
            "enable_subject_electives",
            # Grading
            "grading_system",
            "pass_percentage",
            "enable_grade_curving",
            "enable_grade_weighting",
            # Attendance
            "require_attendance",
            "minimum_attendance_percentage",
            "enable_attendance_tracking",
            "allow_late_arrival",
            "attendance_registers_per_day",
            # Curriculum
            "enable_cross_cutting_subjects",
            "enable_subject_prerequisites",
            "allow_subject_changes",
            "enable_credit_system",
            # Teaching model per education level
            "nursery_use_subject_teachers",
            "primary_use_subject_teachers",
            "junior_secondary_use_subject_teachers",
            "senior_secondary_use_subject_teachers",
            # Positions within a section or across the whole class
            "rank_within_section",
            "created_at",
            "updated_at",
        ]
        read_only_fields = ['tenant', 'created_at', 'updated_at']

    def validate_report_card(self, value):
        from result.report_card import clean_report_card

        try:
            return clean_report_card(value)
        except ValueError as exc:
            raise serializers.ValidationError(str(exc))


class DesignSettingsSerializer(serializers.ModelSerializer):
    """Simplified serializer for design/branding settings only."""

    class Meta:
        model = TenantSettings
        fields = [
            "primary_color",
            "secondary_color",
            "theme",
            "typography",
            "border_radius",
            "shadow_style",
            "animations_enabled",
            "compact_mode",
            "dark_mode",
            "high_contrast",
        ]


class NurseryReportStyleSerializer(serializers.ModelSerializer):
    """Simplified serializer for nursery report style setting only."""
    nursery_report_style_display = serializers.CharField(
        source="get_nursery_report_style_display", read_only=True
    )

    class Meta:
        model = TenantSettings
        fields = [
            "nursery_report_style",
            "nursery_report_style_display",
            "nursery_developmental_block",
        ]


class TenantServiceSerializer(serializers.ModelSerializer):
    """Serializer for TenantService model."""
    service_display = serializers.CharField(
        source='get_service_display', read_only=True)
    is_default = serializers.ReadOnlyField()
    is_removable = serializers.ReadOnlyField()

    class Meta:
        model = TenantService
        fields = [
            'id', 'tenant', 'service', 'service_display',
            'is_enabled', 'is_default', 'is_removable',
            'enabled_at', 'disabled_at', 'config'
        ]
        read_only_fields = ['id', 'tenant', 'enabled_at', 'disabled_at']


class ServicePricingSerializer(serializers.ModelSerializer):
    """Serializer for ServicePricing model."""
    service_display = serializers.CharField(
        source='get_service_display', read_only=True)
    # The price actually charged per session, whether set or derived.
    price_per_student_per_session = serializers.DecimalField(
        source='session_price', max_digits=10, decimal_places=2, read_only=True)

    class Meta:
        model = ServicePricing
        fields = [
            'id', 'service', 'service_display', 'price_per_student',
            'price_per_student_per_session',
            'is_base_service', 'description', 'is_active'
        ]


class AvailableServiceSerializer(serializers.Serializer):
    """Serializer for available services list."""
    service = serializers.CharField()
    name = serializers.CharField()
    description = serializers.CharField(allow_blank=True)
    price_per_student = serializers.DecimalField(
        max_digits=10, decimal_places=2)
    is_default = serializers.BooleanField()
    is_enabled = serializers.BooleanField()
    category = serializers.CharField()


class TenantInvoiceLineItemSerializer(serializers.ModelSerializer):
    """Serializer for TenantInvoiceLineItem model."""

    class Meta:
        model = TenantInvoiceLineItem
        fields = [
            'id', 'item_type', 'service', 'description',
            'quantity', 'unit_price', 'amount', 'created_at'
        ]
        read_only_fields = ['id', 'amount', 'created_at']


class TenantPaymentSerializer(serializers.ModelSerializer):
    """Serializer for TenantPayment model."""
    confirmed_by_name = serializers.CharField(
        source='confirmed_by.full_name', read_only=True)

    class Meta:
        model = TenantPayment
        fields = [
            'id', 'invoice', 'amount', 'payment_method', 'status',
            'reference', 'paystack_reference', 'paystack_transaction_id',
            'bank_name', 'account_name', 'payment_proof',
            'confirmed_by', 'confirmed_by_name', 'confirmed_at', 'confirmation_notes',
            'created_at'
        ]
        read_only_fields = ['id', 'reference',
                            'confirmed_by', 'confirmed_at', 'created_at']


class PendingPaymentSerializer(serializers.ModelSerializer):
    """
    A bank transfer awaiting a platform admin, shaped for the Pending
    Payments page: the school and invoice it is for, alongside what the
    school reported when recording it. Expects invoice__tenant selected and
    invoice__line_items prefetched.
    """
    school_name = serializers.CharField(source='invoice.tenant.name', read_only=True)
    tenant_id = serializers.UUIDField(source='invoice.tenant_id', read_only=True)
    invoice_number = serializers.CharField(source='invoice.invoice_number', read_only=True)
    student_count = serializers.IntegerField(source='invoice.student_count', read_only=True)
    due_date = serializers.DateField(source='invoice.due_date', read_only=True)
    payment_reference = serializers.CharField(source='reference', read_only=True)
    submitted_at = serializers.DateTimeField(source='created_at', read_only=True)
    features = serializers.SerializerMethodField()

    class Meta:
        model = TenantPayment
        fields = [
            'id', 'school_name', 'tenant_id', 'invoice', 'invoice_number',
            'student_count', 'due_date', 'amount', 'payment_reference',
            'bank_name', 'account_name', 'payment_proof', 'submitted_at',
            'features',
        ]
        read_only_fields = fields

    def get_features(self, obj):
        # .all() rather than .filter() so the prefetch is used.
        return [
            item.description for item in obj.invoice.line_items.all()
            if item.item_type == 'service'
        ]


class TenantInvoiceSerializer(serializers.ModelSerializer):
    """Serializer for TenantInvoice model."""
    school_name = serializers.CharField(source="tenant.name", read_only=True)
    line_items = TenantInvoiceLineItemSerializer(many=True, read_only=True)
    payments = TenantPaymentSerializer(many=True, read_only=True)
    academic_session_name = serializers.CharField(
        source='academic_session.name', read_only=True)
    term_name = serializers.SerializerMethodField()

    class Meta:
        model = TenantInvoice
        fields = [
            "id",
            "invoice_number",
            "tenant",
            "school_name",
            "billing_period",
            "academic_session",
            "academic_session_name",
            "term",
            "term_name",
            "base_price_per_student",
            "student_count",
            "min_student_count",
            "min_student_reason",
            "base_amount",
            "services_amount",
            "subtotal",
            "discount_amount",
            "discount_reason",
            "total_amount",
            "amount_paid",
            "balance_due",
            "status",
            "issue_date",
            "due_date",
            "paid_at",
            "notes",
            "line_items",
            "payments",
            "created_at",
            "updated_at",
        ]
        read_only_fields = [
            'id', 'invoice_number', 'base_amount', 'services_amount',
            'subtotal', 'total_amount', 'balance_due', 'paid_at',
            'created_at', 'updated_at'
        ]

    def get_term_name(self, obj):
        return obj.term.get_name_display() if obj.term else None


class TenantInvitationSerializer(serializers.ModelSerializer):
    """Serializer for TenantInvitation model."""
    school_name = serializers.CharField(source="tenant.name", read_only=True)
    invited_by_name = serializers.SerializerMethodField()
    is_valid = serializers.ReadOnlyField()
    is_expired = serializers.ReadOnlyField()

    class Meta:
        model = TenantInvitation
        fields = [
            "id",
            "tenant",
            "school_name",
            "email",
            "role",
            "section",
            "token",
            "status",
            "is_valid",
            "is_expired",
            "invited_by",
            "invited_by_name",
            "created_at",
            "expires_at",
            "accepted_at",
        ]
        read_only_fields = ['id', 'token', 'status',
                            'invited_by', 'created_at', 'accepted_at']

    def get_invited_by_name(self, obj):
        return obj.invited_by.full_name if obj.invited_by else None


# ============ Registration Serializers ============

class SchoolRegistrationSerializer(serializers.Serializer):
    """Serializer for school registration."""
    # School Info
    school_name = serializers.CharField(max_length=255)

    # Admin Info
    admin_email = serializers.EmailField()
    admin_first_name = serializers.CharField(max_length=150)
    admin_last_name = serializers.CharField(max_length=150)
    admin_phone = serializers.CharField(
        max_length=20, required=False, allow_blank=True)
    password = serializers.CharField(min_length=8, write_only=True)
    confirm_password = serializers.CharField(min_length=8, write_only=True)

    # Optional
    billing_period = serializers.ChoiceField(
        choices=TenantInvoice.BILLING_PERIOD_CHOICES,
        default='term',
        required=False
    )
    # Affiliate attribution - the ?ref=<code> query param a marketer shares.
    # Write-only: looked up in create() below, never echoed back.
    referral_code = serializers.CharField(
        max_length=12, required=False, allow_blank=True, write_only=True
    )

    def validate(self, data):
        if data['password'] != data['confirm_password']:
            raise serializers.ValidationError(
                {'confirm_password': 'Passwords do not match'})

        # Check if email already exists
        if User.objects.filter(email=data['admin_email']).exists():
            raise serializers.ValidationError(
                {'admin_email': 'Email already registered'})

        return data

    @transaction.atomic
    def create(self, validated_data):
        """Create tenant and super admin user."""
        from utils import generate_unique_username

        # Create tenant - set as active immediately for onboarding to work
        # Can be changed to 'pending' if manual approval is needed
        tenant = Tenant.objects.create(
            name=validated_data['school_name'],
            owner_email=validated_data['admin_email'],
            owner_name=f"{validated_data['admin_first_name']} {validated_data['admin_last_name']}",
            owner_phone=validated_data.get('admin_phone', ''),
            status='active',
            is_active=True,
        )

        # Attribute this signup to a marketer if a valid referral code was
        # supplied. Invalid/unknown codes are ignored rather than blocking
        # registration - a bad ?ref= link should never stop a school signing up.
        ref_code = (validated_data.get('referral_code') or '').strip()
        if ref_code:
            marketer = User.objects.filter(
                role='marketer', tenant__isnull=True, referral_code__iexact=ref_code
            ).first()
            if marketer:
                tenant.referred_by = marketer
                tenant.save(update_fields=['referred_by'])

        # Enable default services
        for service in TenantService.DEFAULT_SERVICES:
            TenantService.objects.create(
                tenant=tenant, service=service, is_enabled=True)

        # Create tenant settings
        TenantSettings.objects.create(
            tenant=tenant,
            billing_period=validated_data.get('billing_period', 'term'),
        )

        # Generate username
        username = generate_unique_username('superadmin', tenant=tenant)

        # Create super admin user
        admin_user = User.objects.create_user(
            username=username,
            email=validated_data['admin_email'],
            password=validated_data['password'],
            first_name=validated_data['admin_first_name'],
            last_name=validated_data['admin_last_name'],
            phone=validated_data.get('admin_phone', ''),
            role='superadmin',
            is_staff=True,
            is_superuser=False,
            is_active=True,
            email_verified=True,
            tenant=tenant,
        )

        # Create one-time setup token for subdomain redirect
        setup_token = TenantSetupToken.create_for_user(
            user=admin_user, tenant=tenant)

        return {
            'tenant': tenant,
            'admin_user': admin_user,
            'username': username,
            'setup_token': setup_token.token,
        }


class ServiceToggleSerializer(serializers.Serializer):
    """Serializer for toggling a service."""
    service = serializers.ChoiceField(choices=TenantService.SERVICE_CHOICES)
    enable = serializers.BooleanField()


class CustomDomainSerializer(serializers.Serializer):
    """Serializer for setting custom domain."""
    domain = serializers.CharField(max_length=255)

    def validate_domain(self, value):
        import re
        # Basic domain validation
        pattern = r'^([a-zA-Z0-9]([a-zA-Z0-9-]*[a-zA-Z0-9])?\.)+[a-zA-Z]{2,}$'
        if not re.match(pattern, value):
            raise serializers.ValidationError('Invalid domain format')

        # Check if domain is already in use
        if Tenant.objects.filter(custom_domain=value).exists():
            raise serializers.ValidationError('Domain is already in use')

        return value.lower()


class ManualPaymentSerializer(serializers.Serializer):
    """Serializer for recording manual payment."""
    amount = serializers.DecimalField(max_digits=12, decimal_places=2)
    bank_name = serializers.CharField(
        max_length=100, required=False, allow_blank=True)
    account_name = serializers.CharField(
        max_length=255, required=False, allow_blank=True)
    payment_proof = serializers.URLField(required=False, allow_blank=True)
    notes = serializers.CharField(required=False, allow_blank=True)


class PaystackInitializeSerializer(serializers.Serializer):
    """Serializer for initializing Paystack payment."""
    invoice_id = serializers.UUIDField()
    callback_url = serializers.URLField(required=False)


class PaystackVerifySerializer(serializers.Serializer):
    """Serializer for verifying Paystack payment."""
    reference = serializers.CharField(max_length=100)


class SlugCheckSerializer(serializers.Serializer):
    """Serializer for checking slug availability."""
    slug = serializers.SlugField(max_length=100)


class DomainCheckSerializer(serializers.Serializer):
    """Serializer for checking domain availability."""
    domain = serializers.CharField(max_length=255)


# ============ Client reviews (feedback links) ============

class ReviewInviteSerializer(serializers.ModelSerializer):
    """A feedback link as the platform admin sees it, with the review it got."""
    tenant = serializers.PrimaryKeyRelatedField(
        queryset=Tenant.objects.all(), required=False, allow_null=True)
    school_name = serializers.CharField(max_length=200, required=False, allow_blank=True)
    review = serializers.SerializerMethodField()

    class Meta:
        model = ReviewInvite
        fields = ['id', 'token', 'tenant', 'school_name', 'sent_to', 'created_at', 'review']
        read_only_fields = ['id', 'token', 'created_at', 'review']

    def get_review(self, obj):
        review = getattr(obj, 'review', None)
        if review is None:
            return None
        return {'id': review.id, 'rating': review.rating,
                'is_published': review.is_published}

    def validate(self, attrs):
        # A school on the platform is named after itself unless told otherwise.
        name = (attrs.get('school_name') or '').strip()
        tenant = attrs.get('tenant')
        if not name and tenant:
            name = tenant.name
        if not name:
            raise serializers.ValidationError(
                {'school_name': "Choose a school or type the school's name."})
        attrs['school_name'] = name
        return attrs


class ClientReviewSubmitSerializer(serializers.ModelSerializer):
    """What the school sends from its feedback link."""
    # Honeypot, as on the demo form.
    website = serializers.CharField(write_only=True, required=False, allow_blank=True)
    consent = serializers.BooleanField(write_only=True)

    class Meta:
        model = ClientReview
        fields = ['school_name', 'reviewer_name', 'reviewer_role', 'location',
                  'rating', 'comment', 'website', 'consent']
        extra_kwargs = {'school_name': {'required': False, 'allow_blank': True}}

    def validate_comment(self, value):
        value = value.strip()
        if len(value) < 10:
            raise serializers.ValidationError(
                "Tell us a little more - a sentence or two is plenty.")
        return value

    def validate_consent(self, value):
        if not value:
            raise serializers.ValidationError(
                "Tick the box to let us show your review on our website.")
        return value

    def validate(self, attrs):
        attrs.pop('website', None)
        attrs.pop('consent', None)
        return attrs


class ClientReviewAdminSerializer(serializers.ModelSerializer):
    """A review as the platform admin sees it. Whether it is shown can change,
    and so can the school it is credited to, which comes from the invite we
    wrote, not from the reviewer (one went out as "Nuventa Cloud"). What the
    school wrote, its rating and who wrote it stay as sent, so a school's
    words are never put in its mouth."""

    class Meta:
        model = ClientReview
        fields = ['id', 'school_name', 'reviewer_name', 'reviewer_role', 'location',
                  'rating', 'comment', 'is_published', 'tenant', 'created_at']
        read_only_fields = ['id', 'reviewer_name', 'reviewer_role',
                            'location', 'rating', 'comment', 'tenant', 'created_at']

    def validate_school_name(self, value):
        value = value.strip()
        if not value:
            raise serializers.ValidationError("Enter the school's name.")
        return value
