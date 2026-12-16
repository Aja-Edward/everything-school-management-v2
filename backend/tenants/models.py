# tenants/models.py
import uuid
import secrets
import string
from decimal import Decimal
from django.db import models
from django.utils import timezone
from django.utils.text import slugify
from django.core.validators import RegexValidator, MinValueValidator, MaxValueValidator
from cloudinary.models import CloudinaryField

# A session is billed as its three terms.
TERMS_PER_SESSION = 3

# Every service other than an add-on is in the Basic package, one price per
# student per term whichever of them a school uses. This is the standard
# price; a platform admin sets each school's own in TenantPricing.
BASIC_PRICE_PER_STUDENT = Decimal('800.00')

# SMS is billed by the message, not by the student: a school may text every
# parent once in a term or twenty times, and the platform pays Termii for each.
# The standard price; TenantPricing can set a school's own.
SMS_PRICE_PER_MESSAGE = Decimal('10.00')


class TenantMixin(models.Model):
    """
    Abstract mixin that adds tenant field to models.
    Use this for all models that need tenant isolation.
    """
    tenant = models.ForeignKey(
        'tenants.Tenant',
        on_delete=models.CASCADE,
        related_name='%(app_label)s_%(class)s_set',
        null=True,
        blank=True,
        help_text="Tenant this record belongs to",
        db_index=True,
    )

    class Meta:
        abstract = True

    def save(self, *args, **kwargs):
        # Auto-populate tenant from user if available. tenant_id, not tenant:
        # reading the relation fetched the school's row on every save.
        if not self.tenant_id and hasattr(self, '_request') and self._request:
            self.tenant = getattr(self._request, 'tenant', None)
        super().save(*args, **kwargs)


class Tenant(models.Model):
    """
    Represents a school/organization on the platform.
    Core model for multi-tenancy.
    """

    STATUS_CHOICES = [
        ('pending', 'Pending Activation'),
        ('active', 'Active'),
        ('suspended', 'Suspended'),
        ('inactive', 'Inactive'),
    ]

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)

    # Basic Information
    name = models.CharField(
        max_length=255, help_text="School/Organization name")
    slug = models.SlugField(
        max_length=100,
        unique=True,
        validators=[
            RegexValidator(
                regex=r'^[a-z0-9-]+$',
                message='Slug must contain only lowercase letters, numbers, and hyphens'
            )
        ],
        help_text="Unique identifier for subdomain"
    )

    # Custom Domain Support
    custom_domain = models.CharField(
        max_length=255, null=True, blank=True, unique=True)
    custom_domain_verified = models.BooleanField(default=False)
    domain_verification_token = models.CharField(
        max_length=64, null=True, blank=True)
    cloudflare_hostname_id = models.CharField(
        max_length=100, null=True, blank=True)

    # Status
    status = models.CharField(
        max_length=20, choices=STATUS_CHOICES, default='pending')
    is_active = models.BooleanField(default=False)

    # Contact Information
    owner_email = models.EmailField(help_text="Primary contact email")
    owner_name = models.CharField(max_length=255, blank=True)
    owner_phone = models.CharField(max_length=20, blank=True)

    # The platform user (role='marketer', or any platform staff) who brought
    # this school onto the platform. Assigned manually by a platform admin -
    # a marketer's own dashboard is scoped to only the tenants referred to them.
    referred_by = models.ForeignKey(
        'users.CustomUser',
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='referred_tenants',
        help_text="Platform user (e.g. marketer) credited with bringing this school onto the platform",
    )

    # The marketing homepage shows the logo of every active school that has
    # uploaded one. A platform admin turns this off for test or demo schools,
    # or a school that asks not to be listed.
    show_on_homepage = models.BooleanField(default=True)

    # Timestamps
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    activated_at = models.DateTimeField(null=True, blank=True)
    deleted_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        db_table = 'tenants'
        ordering = ['-created_at']
        indexes = [
            models.Index(fields=['slug']),
            models.Index(fields=['custom_domain']),
            models.Index(fields=['status', 'is_active']),
        ]

    def __str__(self):
        return f"{self.name} ({self.slug})"

    def save(self, *args, **kwargs):
        if not self.slug:
            self.slug = self.generate_unique_slug(self.name)
        if self.custom_domain and not self.domain_verification_token:
            self.domain_verification_token = secrets.token_urlsafe(32)
        super().save(*args, **kwargs)

    @staticmethod
    def generate_unique_slug(name, max_attempts=100):
        base_slug = slugify(name)[:50]
        slug = base_slug
        for i in range(max_attempts):
            if not Tenant.objects.filter(slug=slug).exists():
                return slug
            suffix = ''.join(secrets.choice(string.digits) for _ in range(4))
            slug = f"{base_slug}-{suffix}"
        return f"{base_slug}-{uuid.uuid4().hex[:8]}"

    @property
    def subdomain_url(self):
        return f"https://{self.slug}.nuventacloud.com"

    def activate(self):
        self.is_active = True
        self.status = 'active'
        self.activated_at = timezone.now()
        self.save()

    def suspend(self):
        self.is_active = False
        self.status = 'suspended'
        self.save()


class PlatformContent(models.Model):
    """
    Editable copy for the platform's own public marketing site (the "About"
    and "Contact" pages shown on the main domain, nuventacloud.com - not any
    school's own subdomain). Singleton: always exactly one row, pk=1.

    Read publicly with no auth so the marketing site can render it; written
    only by platform admins via the platform admin dashboard.
    """

    # --- About page ---
    about_hero_title = models.CharField(max_length=255, blank=True, default='')
    about_hero_subtitle = models.TextField(blank=True, default='')
    about_mission_title = models.CharField(max_length=255, blank=True, default='')
    about_mission_body = models.TextField(blank=True, default='')
    about_vision_title = models.CharField(max_length=255, blank=True, default='')
    about_vision_body = models.TextField(blank=True, default='')
    about_story_title = models.CharField(max_length=255, blank=True, default='')
    about_story_body = models.TextField(blank=True, default='')
    # Each: {"title": str, "description": str}
    about_values = models.JSONField(blank=True, default=list)
    # Each: {"value": str, "label": str}
    about_stats = models.JSONField(blank=True, default=list)

    # --- Contact page ---
    contact_intro = models.TextField(blank=True, default='')
    contact_email = models.EmailField(blank=True, default='')
    contact_phone = models.CharField(max_length=32, blank=True, default='')
    contact_address = models.TextField(blank=True, default='')
    contact_office_hours = models.CharField(max_length=255, blank=True, default='')
    # International format without "+", e.g. 2348012345678. The site shows a
    # WhatsApp button only once this is set, so no number is ever guessed.
    contact_whatsapp = models.CharField(max_length=20, blank=True, default='')

    # --- Sales ---
    # Link to the product demo video (hosted on Cloudinary or YouTube, never in
    # the repo). The Demo Requests panel sends it to schools by WhatsApp or
    # email; its Send buttons stay hidden until this is set.
    demo_video_url = models.URLField(max_length=500, blank=True, default='')

    updated_at = models.DateTimeField(auto_now=True)
    updated_by = models.ForeignKey(
        'users.CustomUser', on_delete=models.SET_NULL, null=True, blank=True,
    )

    class Meta:
        db_table = 'platform_content'

    def __str__(self):
        return 'Platform content (About/Contact)'

    def save(self, *args, **kwargs):
        self.pk = 1  # enforce singleton regardless of how it's constructed
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        # The public pages always expect a row to exist - never let this be
        # deleted, only edited back to blank.
        pass

    @classmethod
    def load(cls):
        obj, _ = cls.objects.get_or_create(pk=1)
        return obj


class SeasonalDecoration(models.Model):
    """
    A seasonal touch the platform admin sets once for every school's public
    pages: a small image (a Santa hat, a moon and star) hung on the corner of
    the "Portal Login" button, and an optional message in the hero. Singleton,
    pk=1. One setting, not one per school: switching it off removes it
    everywhere at once. Schools do not opt out themselves; the platform admin
    exempts them (below).

    Every public page reads it, so the shown part is kept in the cache and
    sent inside the landing page payload rather than as its own request.

    The platform admin can exempt schools that do not keep the occasion (a
    Muslim school at Christmas, a Christian school at Eid). The list belongs
    to the decoration, so check it when changing the season.
    """

    CACHE_KEY = 'seasonal_decoration:v2'
    CACHE_SECONDS = 60 * 60

    image_url = models.URLField(max_length=500, blank=True, default='')
    message = models.CharField(max_length=140, blank=True, default='')
    is_enabled = models.BooleanField(default=False)
    # Optional window. Outside it nothing shows, even when switched on, so a
    # Christmas hat goes away by itself on the day set.
    starts_on = models.DateField(null=True, blank=True)
    ends_on = models.DateField(null=True, blank=True)
    exempt_schools = models.ManyToManyField(
        'tenants.Tenant', blank=True, related_name='+',
        help_text='Schools whose public pages never show the decoration.',
    )

    updated_at = models.DateTimeField(auto_now=True)
    updated_by = models.ForeignKey(
        'users.CustomUser', on_delete=models.SET_NULL, null=True, blank=True,
        related_name='+',
    )

    class Meta:
        db_table = 'platform_seasonal_decoration'

    def __str__(self):
        return 'Seasonal decoration'

    def save(self, *args, **kwargs):
        from django.core.cache import cache
        self.pk = 1
        super().save(*args, **kwargs)
        cache.delete(self.CACHE_KEY)

    def delete(self, *args, **kwargs):
        pass

    @classmethod
    def load(cls):
        obj, _ = cls.objects.get_or_create(pk=1)
        return obj

    def is_showing(self, today=None):
        from django.utils import timezone
        if not self.is_enabled or not (self.image_url or self.message.strip()):
            return False
        today = today or timezone.localdate()
        if self.starts_on and today < self.starts_on:
            return False
        if self.ends_on and today > self.ends_on:
            return False
        return True

    @classmethod
    def clear_cache(cls):
        from django.core.cache import cache
        cache.delete(cls.CACHE_KEY)

    @classmethod
    def public_payload(cls, today=None, tenant=None):
        """What a public page shows, or None. Read from the cache; the dates
        are checked on every call, so the window holds to the day. Nothing
        for a school on the exempt list."""
        from django.core.cache import cache
        row = cache.get(cls.CACHE_KEY)
        if row is None:
            obj = cls.objects.filter(pk=1).first() or cls()
            row = {
                'is_enabled': obj.is_enabled,
                'image_url': obj.image_url,
                'message': obj.message,
                'starts_on': obj.starts_on,
                'ends_on': obj.ends_on,
                'exempt': {str(pk) for pk in obj.exempt_schools.values_list('pk', flat=True)} if obj.pk else set(),
            }
            cache.set(cls.CACHE_KEY, row, cls.CACHE_SECONDS)
        row = dict(row)
        exempt = row.pop('exempt', set())
        if tenant is not None and str(tenant.pk) in exempt:
            return None
        obj = cls(**row)
        if not obj.is_showing(today):
            return None
        return {'image_url': obj.image_url or '', 'message': obj.message.strip()}


class DemoRequest(models.Model):
    """
    A school asking for a demo from the marketing site. Not tied to a tenant:
    the school is not on the platform yet. Anyone can create one; only
    platform admins can read or update them.
    """

    STATUS_CHOICES = [
        ('new', 'New'),
        ('contacted', 'Contacted'),
        ('demo_booked', 'Demo booked'),
        ('won', 'Subscribed'),
        ('lost', 'Not interested'),
    ]
    CONTACT_CHOICES = [
        ('whatsapp', 'WhatsApp'),
        ('phone', 'Phone call'),
        ('email', 'Email'),
    ]

    school_name = models.CharField(max_length=200)
    contact_name = models.CharField(max_length=120)
    role = models.CharField(max_length=60, blank=True, default='')
    phone = models.CharField(max_length=32)
    email = models.EmailField(blank=True, default='')
    location = models.CharField(max_length=120, blank=True, default='')
    student_count = models.CharField(max_length=20, blank=True, default='')
    preferred_contact = models.CharField(
        max_length=10, choices=CONTACT_CHOICES, default='whatsapp')
    message = models.TextField(blank=True, default='', max_length=2000)
    # Which page or campaign it came from, e.g. "home" or "utm:facebook/cbt".
    source = models.CharField(max_length=120, blank=True, default='')

    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default='new')
    notes = models.TextField(blank=True, default='')
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = 'demo_request'
        ordering = ['-created_at']

    def __str__(self):
        return f"{self.school_name} ({self.contact_name})"


def _review_token():
    return secrets.token_urlsafe(16)


class ReviewInvite(models.Model):
    """
    A one-off feedback link the platform team sends a school, e.g. by
    WhatsApp. Whoever opens /review/<token> can leave one review for that
    school; the link then stops taking more. Only platform admins make them.
    """
    token = models.CharField(max_length=40, unique=True, default=_review_token, editable=False)
    # The school on the platform, when there is one: its logo goes on the
    # review. A school not on the platform yet is named in school_name alone.
    tenant = models.ForeignKey(
        'tenants.Tenant', on_delete=models.SET_NULL, null=True, blank=True,
        related_name='review_invites')
    school_name = models.CharField(max_length=200)
    # Who the link was sent to, for the team's own reference.
    sent_to = models.CharField(max_length=120, blank=True, default='')
    created_by = models.ForeignKey(
        'users.CustomUser', on_delete=models.SET_NULL, null=True, blank=True,
        related_name='+')
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = 'review_invite'
        ordering = ['-created_at']

    def __str__(self):
        return f"Feedback link for {self.school_name}"


class ClientReview(models.Model):
    """
    What a school said about Nuventa Cloud through its feedback link. Shown in
    the reviews section of the marketing homepage while is_published is on;
    the platform admin can hide one without deleting it.
    """
    invite = models.OneToOneField(
        ReviewInvite, on_delete=models.SET_NULL, null=True, blank=True,
        related_name='review')
    tenant = models.ForeignKey(
        'tenants.Tenant', on_delete=models.SET_NULL, null=True, blank=True,
        related_name='client_reviews')
    school_name = models.CharField(max_length=200)
    reviewer_name = models.CharField(max_length=120)
    reviewer_role = models.CharField(max_length=80, blank=True, default='')
    location = models.CharField(max_length=120, blank=True, default='')
    rating = models.PositiveSmallIntegerField(
        validators=[MinValueValidator(1), MaxValueValidator(5)])
    comment = models.TextField(max_length=1500)
    is_published = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = 'client_review'
        ordering = ['-created_at']

    def __str__(self):
        return f"{self.school_name}: {self.rating}/5"


class AffiliateProfile(models.Model):
    """
    What someone told us when they applied from the "Earn with us" page.

    The account itself is a platform marketer (users.CustomUser with
    role='marketer' and no tenant), so it gets the referral code, the
    ?ref= attribution on school signup and the scoped marketer dashboard that
    already exist. It stays inactive, and so cannot sign in, until the
    applicant confirms their email (verified_at).
    """
    user = models.OneToOneField(
        'users.CustomUser', on_delete=models.CASCADE, related_name='affiliate_profile')
    phone = models.CharField(max_length=30)
    location = models.CharField(max_length=120, blank=True, default='')
    # How they plan to reach schools, in their own words.
    how_they_promote = models.TextField(max_length=1000, blank=True, default='')
    created_at = models.DateTimeField(auto_now_add=True)
    verified_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        db_table = 'affiliate_profile'
        ordering = ['-created_at']

    def __str__(self):
        return f"Affiliate {self.user.email}"


class TenantService(models.Model):
    """
    Services/features enabled for a tenant.
    Each service has a per-student cost that adds to the invoice.
    """

    SERVICE_CHOICES = [
        # Core Academic (Default - included in base price)
        ('exams', 'Examinations'),
        ('results', 'Results Management'),

        # Attendance & Tracking
        ('attendance', 'Attendance System'),
        ('arrival_notification', 'Arrival Notification System'),
        ('gate_tracker', 'Gate Tracker'),

        # Exam & Assessment Tools
        ('exam_proofreading', 'Exam Proofreading Assistant'),
        ('ai_question_generator', 'AI Question Generator'),
        ('question_bank', 'Question Bank'),
        ('exam_builder', 'Exam Builder'),
        ('cbt', 'Computer-Based Testing (CBT)'),

        # Communication
        ('email_notifications', 'Email Notifications'),
        ('sms_notifications', 'SMS Notifications'),

        # Finance
        ('fees', 'Fees & Payments'),

        # Scheduling
        ('timetable', 'Timetable Management'),
    ]

    # Default services (included in base price, cannot be removed)
    DEFAULT_SERVICES = ['exams', 'results']

    # Billed on top of the Basic package. Every other service is included in
    # BASIC_PRICE_PER_STUDENT.
    ADD_ON_SERVICES = ['cbt', 'gate_tracker', 'sms_notifications']

    # Add-ons billed per message sent, at SMS_PRICE_PER_MESSAGE, rather than
    # per student at a ServicePricing price.
    PER_MESSAGE_ADD_ONS = ['sms_notifications']

    # A service that only works alongside another. Arrival and departure
    # alerts are sent when a student's card is scanned at the gate, so they
    # need the Gate Tracker: they can't be switched on without it, and go off
    # with it.
    REQUIRES = {'arrival_notification': 'gate_tracker'}

    # In the Basic package and on for every school unless it switches it off,
    # so a school that has never opened the services page still emails parents.
    ON_BY_DEFAULT = ['email_notifications']

    # Service categories for grouping in UI
    SERVICE_CATEGORIES = {
        'core': ['exams', 'results'],
        'attendance': ['attendance', 'arrival_notification', 'gate_tracker'],
        'assessment': ['exam_proofreading', 'ai_question_generator', 'question_bank', 'exam_builder', 'cbt'],
        'communication': ['email_notifications', 'sms_notifications'],
        'finance': ['fees'],
        'scheduling': ['timetable'],
    }

    # What each service does, for the services page. A ServicePricing
    # description, where one is set, takes precedence.
    SERVICE_DESCRIPTIONS = {
        'exams': 'Set, schedule and mark exams for every class.',
        'results': 'Compile scores into results and report cards.',
        'attendance': 'Take daily class attendance and see who is absent.',
        'arrival_notification': "Tell parents when their child arrives at or leaves school.",
        'gate_tracker': "Records each student's arrival and departure at the school gate by chip scan.",
        'exam_proofreading': 'Check exam questions for mistakes before they are printed.',
        'ai_question_generator': 'Draft exam questions from a topic or a lesson note.',
        'question_bank': 'Keep questions to reuse across exams and terms.',
        'exam_builder': 'Assemble exam papers from your questions.',
        'cbt': 'Students sit exams on computers, with objective questions marked automatically.',
        'email_notifications': 'Email parents about fees, attendance, marked assignments and school news, free of charge.',
        'sms_notifications': 'Text parents about unpaid fees and other alerts. Charged per SMS sent.',
        'fees': 'Set fees, record payments and see who still owes.',
        'timetable': 'Build class and teacher timetables.',
    }

    tenant = models.ForeignKey(
        Tenant, on_delete=models.CASCADE, related_name='services')
    service = models.CharField(max_length=50, choices=SERVICE_CHOICES)
    is_enabled = models.BooleanField(default=True)
    enabled_at = models.DateTimeField(auto_now_add=True)
    disabled_at = models.DateTimeField(null=True, blank=True)
    config = models.JSONField(default=dict, blank=True)

    class Meta:
        db_table = 'tenant_services'
        unique_together = ['tenant', 'service']
        ordering = ['service']

    def __str__(self):
        status = "enabled" if self.is_enabled else "disabled"
        return f"{self.tenant.name} - {self.get_service_display()} ({status})"

    @classmethod
    def is_on(cls, tenant, service):
        """
        Whether the school uses this service: as its row says, or with no
        row, on for the defaults and ON_BY_DEFAULT services and off otherwise.
        """
        row = cls.objects.filter(tenant=tenant, service=service).only('is_enabled').first()
        if row is None:
            return service in cls.DEFAULT_SERVICES or service in cls.ON_BY_DEFAULT
        return row.is_enabled

    @property
    def is_default(self):
        return self.service in self.DEFAULT_SERVICES

    @property
    def is_removable(self):
        return not self.is_default

    def disable(self):
        if not self.is_removable:
            raise ValueError(f"Service '{self.service}' cannot be disabled")
        self.is_enabled = False
        self.disabled_at = timezone.now()
        self.save()

    def enable(self):
        self.is_enabled = True
        self.disabled_at = None
        self.save()


class ServicePricing(models.Model):
    """
    Pricing configuration for each service.
    Base services (exams + results) = ₦700/student
    Additional services have their own per-student cost.
    """

    service = models.CharField(
        max_length=50, choices=TenantService.SERVICE_CHOICES, unique=True)
    price_per_student = models.DecimalField(
        max_digits=10,
        decimal_places=2,
        validators=[MinValueValidator(Decimal('0.00'))],
        help_text="Price per student for one term, in Naira"
    )
    price_per_student_per_session = models.DecimalField(
        max_digits=10,
        decimal_places=2,
        null=True,
        blank=True,
        validators=[MinValueValidator(Decimal('0.00'))],
        help_text="Price per student for a whole session, in Naira. "
                  "Blank means three times the term price."
    )
    is_base_service = models.BooleanField(default=False)
    description = models.TextField(blank=True)
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = 'service_pricing'
        verbose_name = 'Service Pricing'
        verbose_name_plural = 'Service Pricing'

    def __str__(self):
        return f"{self.get_service_display()} - ₦{self.price_per_student}/student"

    @property
    def session_price(self):
        """Per-student price for a whole session, falling back to three terms."""
        if self.price_per_student_per_session is not None:
            return self.price_per_student_per_session
        return self.price_per_student * TERMS_PER_SESSION


class TenantPricing(models.Model):
    """
    What the platform agreed to charge one school, set by a platform admin
    when the school subscribes. Prices are bargained school by school. A
    price left blank falls back to the standard one (tenants.pricing), which
    is also what a school with no agreement pays.
    """

    tenant = models.OneToOneField(
        Tenant, on_delete=models.CASCADE, related_name='pricing')
    basic_price_per_student = models.DecimalField(
        max_digits=10, decimal_places=2,
        validators=[MinValueValidator(Decimal('0.00'))],
        help_text="Basic package, per student for one term, in Naira")
    basic_price_per_student_per_session = models.DecimalField(
        max_digits=10, decimal_places=2, null=True, blank=True,
        validators=[MinValueValidator(Decimal('0.00'))],
        help_text="Basic package, per student for a whole session. "
                  "Blank means three times the term price.")
    sms_price_per_message = models.DecimalField(
        max_digits=10, decimal_places=2, null=True, blank=True,
        validators=[MinValueValidator(Decimal('0.00'))],
        help_text="Per text sent. Blank means the standard price.")
    notes = models.TextField(
        blank=True, help_text="What was agreed with the school, for the record")
    updated_by = models.ForeignKey(
        'users.CustomUser', on_delete=models.SET_NULL, null=True, blank=True,
        related_name='+')
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = 'tenant_pricing'
        verbose_name = 'Tenant Pricing'
        verbose_name_plural = 'Tenant Pricing'

    def __str__(self):
        return f"{self.tenant.name} - ₦{self.basic_price_per_student}/student"


class TenantAddOnPrice(models.Model):
    """One school's agreed price for one per-student add-on."""

    tenant = models.ForeignKey(
        Tenant, on_delete=models.CASCADE, related_name='add_on_prices')
    service = models.CharField(max_length=50, choices=TenantService.SERVICE_CHOICES)
    price_per_student = models.DecimalField(
        max_digits=10, decimal_places=2,
        validators=[MinValueValidator(Decimal('0.00'))],
        help_text="Per student for one term, in Naira")
    price_per_student_per_session = models.DecimalField(
        max_digits=10, decimal_places=2, null=True, blank=True,
        validators=[MinValueValidator(Decimal('0.00'))],
        help_text="Per student for a whole session. Blank means three terms.")

    class Meta:
        db_table = 'tenant_add_on_price'
        unique_together = ['tenant', 'service']
        ordering = ['service']

    def __str__(self):
        return f"{self.tenant.name} - {self.get_service_display()} - ₦{self.price_per_student}"

    @property
    def session_price(self):
        if self.price_per_student_per_session is not None:
            return self.price_per_student_per_session
        return self.price_per_student * TERMS_PER_SESSION


class TenantInvoice(models.Model):
    """
    Invoice for a tenant for a billing period (term or session).
    Auto-updates based on student count and enabled services.
    """

    BILLING_PERIOD_CHOICES = [
        ('term', 'Per Term'),
        ('session', 'Per Session'),
    ]

    STATUS_CHOICES = [
        ('draft', 'Draft'),
        ('pending', 'Pending Payment'),
        ('partially_paid', 'Partially Paid'),
        ('paid', 'Paid'),
        ('overdue', 'Overdue'),
        ('cancelled', 'Cancelled'),
    ]

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    invoice_number = models.CharField(max_length=50, unique=True)
    tenant = models.ForeignKey(
        Tenant, on_delete=models.CASCADE, related_name='invoices')

    # Billing period
    billing_period = models.CharField(
        max_length=20, choices=BILLING_PERIOD_CHOICES, default='term')
    academic_session = models.ForeignKey(
        'academics.AcademicSession',
        on_delete=models.RESTRICT,
        related_name='tenant_invoices'
    )
    term = models.ForeignKey(
        'academics.Term',
        on_delete=models.RESTRICT,
        null=True,
        blank=True,
        related_name='tenant_invoices'
    )

    # Pricing
    base_price_per_student = models.DecimalField(
        max_digits=10, decimal_places=2, default=BASIC_PRICE_PER_STUDENT,
        help_text="Basic package price per student for one term, in Naira"
    )
    student_count = models.PositiveIntegerField(default=0)
    # Set by a platform admin to bill students the school has admitted but
    # not yet enrolled in the app. The invoice bills whichever is more, this
    # or the active students, so once they are enrolled nobody is billed twice.
    min_student_count = models.PositiveIntegerField(default=0)
    min_student_reason = models.CharField(max_length=255, blank=True)

    # Amounts
    base_amount = models.DecimalField(
        max_digits=12, decimal_places=2, default=Decimal('0.00'))
    services_amount = models.DecimalField(
        max_digits=12, decimal_places=2, default=Decimal('0.00'))
    subtotal = models.DecimalField(
        max_digits=12, decimal_places=2, default=Decimal('0.00'))
    discount_amount = models.DecimalField(
        max_digits=12, decimal_places=2, default=Decimal('0.00'))
    discount_reason = models.CharField(max_length=255, blank=True)
    total_amount = models.DecimalField(
        max_digits=12, decimal_places=2, default=Decimal('0.00'))
    amount_paid = models.DecimalField(
        max_digits=12, decimal_places=2, default=Decimal('0.00'))
    balance_due = models.DecimalField(
        max_digits=12, decimal_places=2, default=Decimal('0.00'))

    # Status & Payment
    status = models.CharField(
        max_length=20, choices=STATUS_CHOICES, default='draft')
    paid_at = models.DateTimeField(null=True, blank=True)
    confirmed_by = models.ForeignKey(
        'users.CustomUser', on_delete=models.SET_NULL, null=True, blank=True,
        related_name='confirmed_invoices'
    )

    # Dates
    issue_date = models.DateField(auto_now_add=True)
    due_date = models.DateField(null=True, blank=True)

    notes = models.TextField(blank=True)
    admin_notes = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = 'tenant_invoices'
        ordering = ['-created_at']
        indexes = [
            models.Index(fields=['tenant', 'status']),
            models.Index(fields=['invoice_number']),
        ]

    def __str__(self):
        return f"Invoice {self.invoice_number} - {self.tenant.name}"

    def save(self, *args, **kwargs):
        if not self.invoice_number:
            self.invoice_number = self.generate_invoice_number()
        self.recalculate()
        super().save(*args, **kwargs)

    def generate_invoice_number(self):
        prefix = "INV"
        date_part = timezone.now().strftime("%Y%m")
        count = TenantInvoice.objects.filter(
            invoice_number__startswith=f"{prefix}-{date_part}"
        ).count() + 1
        return f"{prefix}-{date_part}-{count:04d}"

    @property
    def terms_billed(self):
        return TERMS_PER_SESSION if self.billing_period == 'session' else 1

    def recalculate(self):
        # The Basic package line says what was charged: a school's agreed
        # session price need not be three times its term price.
        base_lines = list(self.line_items.filter(item_type='base')) if self.pk else []
        self.base_amount = (
            sum((item.amount for item in base_lines), Decimal('0.00')) if base_lines
            else self.base_price_per_student * self.student_count * self.terms_billed)
        self.services_amount = sum(
            item.amount for item in self.line_items.filter(item_type='service')
        ) if self.pk else Decimal('0.00')
        self.subtotal = self.base_amount + self.services_amount
        self.total_amount = self.subtotal - self.discount_amount
        self.balance_due = self.total_amount - self.amount_paid

        if self.amount_paid >= self.total_amount and self.total_amount > 0:
            self.status = 'paid'
        elif self.amount_paid > 0:
            self.status = 'partially_paid'

    def update_student_count(self, count):
        self.student_count = count
        self.save()

    def record_payment(self, amount):
        """Update invoice with payment amount (called after TenantPayment is created)."""
        self.amount_paid += amount
        if self.amount_paid >= self.total_amount:
            self.status = 'paid'
            self.paid_at = timezone.now()
            if self.tenant.status == 'pending':
                self.tenant.activate()
        else:
            self.status = 'partially_paid'
        self.save()

    def recalculate_totals(self):
        """Public method to recalculate invoice totals."""
        self.recalculate()
        self.save()


class TenantInvoiceLineItem(models.Model):
    """Line items on an invoice."""

    ITEM_TYPE_CHOICES = [
        ('base', 'Base Package'),
        ('service', 'Additional Service'),
        ('adjustment', 'Adjustment'),
    ]

    invoice = models.ForeignKey(
        TenantInvoice, on_delete=models.CASCADE, related_name='line_items')
    item_type = models.CharField(max_length=20, choices=ITEM_TYPE_CHOICES)
    service = models.CharField(
        max_length=50, choices=TenantService.SERVICE_CHOICES, null=True, blank=True)
    description = models.CharField(max_length=255)
    quantity = models.PositiveIntegerField(default=1)
    unit_price = models.DecimalField(max_digits=10, decimal_places=2)
    amount = models.DecimalField(max_digits=12, decimal_places=2)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = 'tenant_invoice_line_items'
        ordering = ['item_type', 'service']

    def __str__(self):
        return f"{self.description} - ₦{self.amount}"

    def save(self, *args, **kwargs):
        self.amount = self.unit_price * self.quantity
        super().save(*args, **kwargs)


class SentSms(models.Model):
    """
    One text the platform sent for a school, which the school pays for at
    SMS_PRICE_PER_MESSAGE.

    A text is billed on the first invoice raised or brought up to date after
    it was sent: until then `invoice` is empty, and cancelling that invoice
    empties it again so the text goes on the next one.
    """

    tenant = models.ForeignKey(
        Tenant, on_delete=models.CASCADE, related_name='sent_sms')
    recipient = models.CharField(max_length=20)
    provider = models.CharField(max_length=20, default='termii')
    provider_message_id = models.CharField(max_length=100, blank=True)
    sent_at = models.DateTimeField(default=timezone.now)
    invoice = models.ForeignKey(
        TenantInvoice, on_delete=models.SET_NULL, null=True, blank=True,
        related_name='sent_sms')

    class Meta:
        db_table = 'tenant_sent_sms'
        ordering = ['-sent_at']
        indexes = [models.Index(fields=['tenant', 'invoice'])]

    def __str__(self):
        return f"SMS to {self.recipient} for {self.tenant_id} at {self.sent_at:%Y-%m-%d %H:%M}"


class TenantPayment(models.Model):
    """Payment records for tenant invoices."""

    PAYMENT_METHOD_CHOICES = [
        ('manual', 'Manual/Bank Transfer'),
        ('paystack', 'Paystack'),
    ]

    STATUS_CHOICES = [
        ('pending', 'Pending Confirmation'),
        ('confirmed', 'Confirmed'),
        ('failed', 'Failed'),
        ('refunded', 'Refunded'),
    ]

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    invoice = models.ForeignKey(
        TenantInvoice, on_delete=models.CASCADE, related_name='payments')
    amount = models.DecimalField(max_digits=12, decimal_places=2)
    payment_method = models.CharField(
        max_length=20, choices=PAYMENT_METHOD_CHOICES)
    status = models.CharField(
        max_length=20, choices=STATUS_CHOICES, default='pending')

    reference = models.CharField(
        max_length=100, unique=True, null=True, blank=True)
    paystack_reference = models.CharField(
        max_length=100, null=True, blank=True)
    paystack_transaction_id = models.CharField(
        max_length=100, null=True, blank=True)

    bank_name = models.CharField(max_length=100, blank=True)
    account_name = models.CharField(max_length=255, blank=True)
    payment_proof = models.URLField(blank=True)

    confirmed_by = models.ForeignKey(
        'users.CustomUser', on_delete=models.SET_NULL, null=True, blank=True,
        related_name='confirmed_payments'
    )
    confirmed_at = models.DateTimeField(null=True, blank=True)
    confirmation_notes = models.TextField(blank=True)

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = 'tenant_payments'
        ordering = ['-created_at']

    def __str__(self):
        return f"Payment {self.reference} - ₦{self.amount}"

    def save(self, *args, **kwargs):
        if not self.reference:
            self.reference = f"PAY-{uuid.uuid4().hex[:12].upper()}"
        super().save(*args, **kwargs)

    def confirm(self, confirmed_by, notes=''):
        self.status = 'confirmed'
        self.confirmed_by = confirmed_by
        self.confirmed_at = timezone.now()
        self.confirmation_notes = notes
        self.save()


class TenantSettings(models.Model):
    """School-specific settings and branding."""

    tenant = models.OneToOneField(
        Tenant, on_delete=models.CASCADE, related_name='settings', primary_key=True)

    # School Information
    school_code = models.CharField(max_length=20, blank=True)
    school_motto = models.CharField(max_length=500, blank=True)
    logo = CloudinaryField(
        "logo",
        folder="school_logos",
        blank=True,
        null=True,
        help_text="School logo stored in Cloudinary",
    )
    favicon = CloudinaryField(
        "favicon",
        folder="school_favicons",
        blank=True,
        null=True,
        help_text="School favicon stored in Cloudinary",
    )

    address = models.TextField(blank=True)
    city = models.CharField(max_length=100, blank=True)
    state = models.CharField(max_length=100, blank=True)
    country = models.CharField(max_length=100, default='Nigeria')
    postal_code = models.CharField(max_length=20, blank=True)
    phone = models.CharField(max_length=20, blank=True)
    email = models.EmailField(blank=True)
    website = models.URLField(blank=True)

    # Branding & Appearance
    primary_color = models.CharField(max_length=7, default='#4F46E5')
    secondary_color = models.CharField(max_length=7, default='#10B981')
    theme = models.CharField(
        max_length=50,
        default="default",
        # The first eight are the themes the Design screen offers (see
        # frontend/src/theme/themes.ts); the rest are ids schools saved before
        # those existed, which the portal draws as Classic.
        choices=[
            ("default", "Classic"),
            ("brand", "Signature"),
            ("bold", "Bold"),
            ("studio", "Studio"),
            ("clean", "Clean"),
            ("warm", "Heritage"),
            ("executive", "Executive"),
            ("playful", "Playful"),
            ("modern", "Modern"),
            ("classic", "Classic"),
            ("vibrant", "Vibrant"),
            ("minimal", "Minimal"),
            ("corporate", "Corporate"),
            ("premium", "Premium"),
            ("dark", "Dark Mode"),
            ("obsidian", "Obsidian (Ultra Premium)"),
            ("aurora", "Aurora (Ultra Premium)"),
            ("midnight", "Midnight (Ultra Premium)"),
            ("crimson", "Crimson (Ultra Premium)"),
            ("forest", "Forest (Ultra Premium)"),
            ("golden", "Golden (Ultra Premium)"),
        ],
    )
    typography = models.CharField(
        max_length=50,
        default="Inter",
        choices=[
            ("Inter", "Inter (Recommended)"),
            ("Roboto", "Roboto"),
            ("Open Sans", "Open Sans"),
            ("Poppins", "Poppins"),
            ("Montserrat", "Montserrat"),
        ],
    )

    # Design Customization
    border_radius = models.CharField(
        max_length=50,
        default="rounded-lg",
        choices=[
            ("rounded-none", "Sharp"),
            ("rounded", "Slightly Rounded"),
            ("rounded-lg", "Rounded"),
            ("rounded-xl", "More Rounded"),
            ("rounded-2xl", "Very Rounded"),
        ],
    )
    shadow_style = models.CharField(
        max_length=50,
        default="shadow-md",
        choices=[
            ("shadow-none", "No Shadow"),
            ("shadow-sm", "Subtle Shadow"),
            ("shadow-md", "Medium Shadow"),
            ("shadow-lg", "Large Shadow"),
            ("shadow-xl", "Extra Large Shadow"),
        ],
    )

    # Display Preferences
    animations_enabled = models.BooleanField(default=True)
    compact_mode = models.BooleanField(default=False)
    dark_mode = models.BooleanField(default=False)
    high_contrast = models.BooleanField(default=False)

    # Academic Settings
    current_session = models.ForeignKey(
        'academics.AcademicSession', null=True, blank=True,
        on_delete=models.SET_NULL, related_name='tenant_current_session'
    )
    current_term = models.ForeignKey(
        'academics.Term', null=True, blank=True,
        on_delete=models.SET_NULL, related_name='tenant_current_term'
    )

    # Billing preference
    billing_period = models.CharField(
        max_length=20, choices=TenantInvoice.BILLING_PERIOD_CHOICES, default='term'
    )

    # Localization
    timezone = models.CharField(max_length=50, default='Africa/Lagos')
    date_format = models.CharField(max_length=20, default='DD/MM/YYYY')
    language = models.CharField(max_length=10, default='en')
    currency = models.CharField(max_length=3, default='NGN')

    # Registration & User Settings
    allow_student_registration = models.BooleanField(default=False)
    allow_parent_registration = models.BooleanField(default=False)
    registration_approval_required = models.BooleanField(default=False)
    default_user_role = models.CharField(max_length=20, default='student')

    # Security & Authentication
    require_email_verification = models.BooleanField(default=True)
    session_timeout_minutes = models.PositiveIntegerField(default=30)
    max_login_attempts = models.PositiveIntegerField(default=5)
    account_lock_duration_minutes = models.PositiveIntegerField(default=15)

    # Password Policy
    password_min_length = models.PositiveIntegerField(default=8)
    password_reset_interval_days = models.PositiveIntegerField(default=90)
    password_require_numbers = models.BooleanField(default=True)
    password_require_symbols = models.BooleanField(default=False)
    password_require_uppercase = models.BooleanField(default=False)
    password_expiration_days = models.PositiveIntegerField(default=90)

    # Profile Settings
    allow_profile_image_upload = models.BooleanField(default=True)
    profile_image_max_size_mb = models.PositiveIntegerField(default=2)

    # Notifications
    notifications_enabled = models.BooleanField(default=True)

    # Portal Access
    student_portal_enabled = models.BooleanField(default=True)
    teacher_portal_enabled = models.BooleanField(default=True)
    parent_portal_enabled = models.BooleanField(default=True)
    # The Academics tab (student portal) and Academic Results (parent
    # dashboard). Off until the admin releases it: even published results
    # stay out of these tabs while this is off. Only published results
    # ever show there, whatever this is set to.
    academics_tab_enabled = models.BooleanField(default=False)

    # Result Settings
    # Overall class position ("4th of 18") on report cards. Off unless the
    # school turns it on; subject positions always print.
    show_position_on_result = models.BooleanField(
        default=False,
        help_text="Print the overall class position on report cards",
    )
    show_class_average_on_result = models.BooleanField(default=True)
    require_token_for_result = models.BooleanField(default=True)

    # Grading
    GRADING_SYSTEM_CHOICES = [
        ("percentage", "Percentage"),
        ("letter", "Letter Grade"),
        ("gpa", "GPA"),
        ("points", "Points"),
    ]
    grading_system = models.CharField(
        max_length=20, choices=GRADING_SYSTEM_CHOICES, default="percentage"
    )
    pass_percentage = models.PositiveIntegerField(default=40)
    enable_grade_curving = models.BooleanField(default=False)
    enable_grade_weighting = models.BooleanField(default=True)

    # Attendance
    require_attendance = models.BooleanField(default=True)
    minimum_attendance_percentage = models.PositiveIntegerField(default=75)
    enable_attendance_tracking = models.BooleanField(default=True)
    allow_late_arrival = models.BooleanField(default=True)
    # Registers a day the report counts "Times School Opened" in: 2 when the
    # school marks a morning and an afternoon register (opened = school days
    # x 2), 1 when the day counts once. Presence is always the morning
    # register or gate tap; the afternoon only catches pupils who left early.
    attendance_registers_per_day = models.PositiveSmallIntegerField(
        choices=[(1, "Once a day"), (2, "Twice a day (morning and afternoon)")],
        default=2,
        help_text="Count each school day once, or twice on the report card",
    )

    # Curriculum
    enable_cross_cutting_subjects = models.BooleanField(default=True)
    enable_subject_prerequisites = models.BooleanField(default=True)
    allow_subject_changes = models.BooleanField(default=True)
    enable_credit_system = models.BooleanField(default=True)
    # ──────────────────────────────────────────────
    # Academic Year Settings
    # ──────────────────────────────────────────────
    academic_year_start = models.CharField(
        max_length=20, default="September", help_text="Month the academic year begins"
    )
    academic_year_end = models.CharField(
        max_length=20, default="July", help_text="Month the academic year ends"
    )
    terms_per_year = models.PositiveIntegerField(
        default=3, help_text="Number of terms per academic year"
    )
    weeks_per_term = models.PositiveIntegerField(
        default=13, help_text="Average number of weeks per term"
    )
    allow_class_overflow = models.BooleanField(default=False)
    enable_streaming = models.BooleanField(default=True)
    enable_subject_electives = models.BooleanField(default=True)

    security_features_enabled = models.BooleanField(
        default=False,
        help_text="Whether this tenant has opted into advanced security features"
    )

    # Teaching model — configurable per education level
    # When True for a level, that level uses subject teachers (different teacher per subject).
    # When False, the level uses a single class teacher for all subjects.
    nursery_use_subject_teachers = models.BooleanField(
        default=False,
        help_text="Nursery classrooms use subject teachers instead of a single class teacher",
    )
    primary_use_subject_teachers = models.BooleanField(
        default=False,
        help_text="Primary classrooms use subject teachers instead of a single class teacher",
    )
    junior_secondary_use_subject_teachers = models.BooleanField(
        default=True,
        help_text="Junior Secondary classrooms use subject teachers (standard behaviour)",
    )
    senior_secondary_use_subject_teachers = models.BooleanField(
        default=True,
        help_text="Senior Secondary classrooms use subject teachers (standard behaviour)",
    )

    # Positions on results: within the pupil's section (Primary 3 Gold: 4th of
    # 25) or across the whole class (Primary 3: 4th of 45). See result/ranking.py.
    rank_within_section = models.BooleanField(
        default=False,
        help_text="Rank pupils against their own section rather than the whole class",
    )
    # {"exam_session:<id>": bool, "academic_session:<id>": bool}: the scope a
    # term or session already published to parents keeps when the switch above
    # is changed, so report cards parents have seen never change position.
    ranking_scope_frozen = models.JSONField(default=dict, blank=True)

    # Stored signatures — persisted so they don't need re-uploading each session
    head_teacher_signature_url = models.URLField(
        blank=True, null=True,
        verbose_name="Head Teacher Signature URL",
        help_text="Cloudinary URL of the head teacher's digital signature",
    )
    head_teacher_signature_uploaded_at = models.DateTimeField(
        blank=True, null=True)

    NURSERY_REPORT_STYLES = [
        ("STANDARD", "Standard (same format as Primary — subjects, CA/Exam, average, grade)"),
        ("DEVELOPMENTAL", "Developmental (marks obtained, physical development, height/weight)"),
    ]
    nursery_report_style = models.CharField(
        max_length=20,
        choices=NURSERY_REPORT_STYLES,
        default="DEVELOPMENTAL",
        help_text="Controls how Nursery term reports are scored and printed.",
    )
    # What the Developmental Nursery report prints beside the performance
    # summary: physical development with height and weight, or the affective
    # domain and psychomotor skills ratings.
    NURSERY_DEVELOPMENTAL_BLOCKS = [
        ("PHYSICAL", "Physical development, height and weight"),
        ("TRAITS", "Affective domain and psychomotor skills"),
    ]
    nursery_developmental_block = models.CharField(
        max_length=10,
        choices=NURSERY_DEVELOPMENTAL_BLOCKS,
        default="PHYSICAL",
        help_text="What the Developmental Nursery report shows beside the summary.",
    )

    show_subject_min_max = models.BooleanField(
        default=False,
        help_text="Show 'Highest in Class' / 'Lowest in Class' columns for each "
        "subject on term reports.",
    )
    # Subject remarks on term reports, per education level: the remark the
    # school's grading scale gives the grade (A+ -> Distinction), or the
    # remark saved on the result (typed by the teacher). God's Treasure's JSS
    # and SSS results held the grade's long description ("This is fourt best
    # in school or subject"), which squeezed the score columns.
    nursery_subject_remark_from_grade = models.BooleanField(
        default=False,
        help_text="Nursery reports print the grading scale's remark for each subject's grade",
    )
    primary_subject_remark_from_grade = models.BooleanField(
        default=False,
        help_text="Primary reports print the grading scale's remark for each subject's grade",
    )
    junior_secondary_subject_remark_from_grade = models.BooleanField(
        default=False,
        help_text="Junior Secondary reports print the grading scale's remark for each subject's grade",
    )
    senior_secondary_subject_remark_from_grade = models.BooleanField(
        default=False,
        help_text="Senior Secondary reports print the grading scale's remark for each subject's grade",
    )
    # The school's own wording on its report cards and what it leaves off:
    # {"labels": {"section": "Arm", ...}, "hide": ["age", ...]}. Only what
    # the school changed is stored; see result/report_card.py.
    report_card = models.JSONField(
        default=dict,
        blank=True,
        help_text="This school's report card labels and hidden items",
    )
    show_physical_development = models.BooleanField(
        default=True,
        help_text="Master on/off switch for the Physical Development / Growth "
        "Measurements section on term reports.",
    )
    physical_development_applies_to = models.JSONField(
        default=list,
        blank=True,
        help_text=(
            "List of EducationLevel level_type codes (e.g. ['NURSERY'], "
            "['NURSERY','PRIMARY']) that show the Physical Development section. "
            "Leave empty ([]) to keep the CURRENT default behaviour, which is "
            "Nursery-only. Set explicitly to extend it to other levels — no "
            "school is forced to change anything."
        ),
    )

    show_physical_development = models.BooleanField(
        default=True,
        help_text="Master on/off switch for the Physical Development / Growth "
        "Measurements section on term reports.",
    )
    physical_development_applies_to = models.JSONField(
        default=list,
        blank=True,
        help_text=(
            "List of EducationLevel level_type codes (e.g. ['NURSERY'], "
            "['NURSERY','PRIMARY']) for which the Physical Development section "
            "appears on STANDARD-style term reports. Empty list ([]) = no "
            "levels selected — the section will not show anywhere via this "
            "setting. Does not affect Nursery reports using the DEVELOPMENTAL "
            "style, which always include physical development regardless of "
            "this setting."
        ),
    )

    # ── Affective Domain ────────────────────────────────────────────────
    show_affective_domain = models.BooleanField(
        default=False,
        help_text=(
            "Master on/off switch for the Affective Domain section on term "
            "reports. If off, the section does not appear regardless of any "
            "other Affective Domain setting."
        ),
    )
    affective_domain_applies_to = models.JSONField(
        default=list,
        blank=True,
        help_text=(
            "List of EducationLevel level_type codes (e.g. ['NURSERY','PRIMARY']) "
            "for which the Affective Domain section appears, when "
            "show_affective_domain is True. Empty list ([]) = applies to ALL "
            "levels. Set explicitly to restrict to specific levels. Has no "
            "effect when show_affective_domain is False."
        ),
    )

    # ── Psychomotor Skills ───────────────────────────────────────────────
    show_psychomotor = models.BooleanField(
        default=False,
        help_text=(
            "Master on/off switch for the Psychomotor Skills section on term "
            "reports. If off, the section does not appear regardless of any "
            "other Psychomotor setting."
        ),
    )
    psychomotor_applies_to = models.JSONField(
        default=list,
        blank=True,
        help_text=(
            "List of EducationLevel level_type codes (e.g. ['NURSERY','PRIMARY']) "
            "for which the Psychomotor Skills section appears, when "
            "show_psychomotor is True. Empty list ([]) = applies to ALL levels. "
            "Set explicitly to restrict to specific levels. Has no effect when "
            "show_psychomotor is False."
        ),
    )

    TRAIT_RATING_MODE_CHOICES = [
        ("numeric", "Numeric grid (5-4-3-2-1 tick grid) — current default"),
        ("text", "Text label (e.g. Excellent / Very Good / Good)"),
    ]
    affective_domain_rating_mode = models.CharField(
        max_length=10,
        choices=TRAIT_RATING_MODE_CHOICES,
        default="numeric",
        help_text="How the Affective Domain section is printed on term reports.",
    )
    psychomotor_rating_mode = models.CharField(
        max_length=10,
        choices=TRAIT_RATING_MODE_CHOICES,
        default="numeric",
        help_text="How the Psychomotor Skills section is printed on term reports.",
    )

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = 'tenant_settings'
        verbose_name = 'Tenant Settings'
        verbose_name_plural = 'Tenant Settings'

    def __str__(self):
        return f"Settings for {self.tenant.name}"

    @property
    def logo_url(self):
        """Return full Cloudinary URL for logo"""
        if self.logo:
            return self.logo.url
        return None

    @property
    def favicon_url(self):
        """Return full Cloudinary URL for favicon"""
        if self.favicon:
            return self.favicon.url
        return None

    def save(self, *args, **kwargs):
        if not self.school_code:
            words = self.tenant.name.upper().split()
            self.school_code = ''.join(word[0] for word in words[:3]) if len(
                words) >= 2 else self.tenant.name[:3].upper()
        super().save(*args, **kwargs)


class TenantInvitation(models.Model):
    """Invitations for users to join a tenant."""

    ROLE_CHOICES = [
        ('superadmin', 'Super Admin'),
        ('secondary_admin', 'Secondary Admin'),
        ('primary_admin', 'Primary Admin'),
        ('nursery_admin', 'Nursery Admin'),
        ('teacher', 'Teacher'),
    ]

    STATUS_CHOICES = [
        ('pending', 'Pending'),
        ('accepted', 'Accepted'),
        ('expired', 'Expired'),
        ('cancelled', 'Cancelled'),
    ]

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    tenant = models.ForeignKey(
        Tenant, on_delete=models.CASCADE, related_name='invitations')
    email = models.EmailField()
    role = models.CharField(max_length=30, choices=ROLE_CHOICES)
    section = models.CharField(max_length=20, blank=True, null=True)

    token = models.CharField(max_length=64, unique=True)
    status = models.CharField(
        max_length=20, choices=STATUS_CHOICES, default='pending')

    invited_by = models.ForeignKey(
        'users.CustomUser', on_delete=models.SET_NULL, null=True, related_name='sent_tenant_invitations'
    )
    created_at = models.DateTimeField(auto_now_add=True)
    expires_at = models.DateTimeField()
    accepted_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        db_table = 'tenant_invitations'
        ordering = ['-created_at']

    def __str__(self):
        return f"Invitation for {self.email} to {self.tenant.name}"

    def save(self, *args, **kwargs):
        if not self.token:
            self.token = secrets.token_urlsafe(32)
        if not self.expires_at:
            self.expires_at = timezone.now() + timezone.timedelta(days=7)
        super().save(*args, **kwargs)

    @property
    def is_expired(self):
        return timezone.now() > self.expires_at

    @property
    def is_valid(self):
        return self.status == 'pending' and not self.is_expired

    def regenerate_token(self):
        """Regenerate token and extend expiry date."""
        self.token = secrets.token_urlsafe(32)
        self.expires_at = timezone.now() + timezone.timedelta(days=7)
        self.save()


class TenantSetupToken(models.Model):
    """
    One-time setup tokens for cross-domain authentication.
    Used when redirecting from main domain to subdomain after registration.
    """

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    tenant = models.ForeignKey(
        Tenant, on_delete=models.CASCADE, related_name='setup_tokens')
    user = models.ForeignKey(
        'users.CustomUser', on_delete=models.CASCADE, related_name='setup_tokens'
    )
    token = models.CharField(max_length=64, unique=True)
    is_used = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)
    expires_at = models.DateTimeField()
    used_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        db_table = 'tenant_setup_tokens'
        ordering = ['-created_at']

    def __str__(self):
        return f"Setup token for {self.user.email} ({self.tenant.name})"

    def save(self, *args, **kwargs):
        if not self.token:
            self.token = secrets.token_urlsafe(32)
        if not self.expires_at:
            # Short-lived token - 15 minutes
            self.expires_at = timezone.now() + timezone.timedelta(minutes=15)
        super().save(*args, **kwargs)

    @property
    def is_expired(self):
        return timezone.now() > self.expires_at

    @property
    def is_valid(self):
        return not self.is_used and not self.is_expired

    def use(self):
        """Mark the token as used."""
        self.is_used = True
        self.used_at = timezone.now()
        self.save()

    @classmethod
    def create_for_user(cls, user, tenant):
        """Create a new setup token for a user."""
        return cls.objects.create(user=user, tenant=tenant)
