# exams/models.py - UPDATED FOR FK-BASED MODELS
from django.db import models
from django.core.validators import MinValueValidator, MaxValueValidator
from django.core.exceptions import ValidationError
from django.utils import timezone
from datetime import datetime
from django.conf import settings
from django.core.exceptions import ImproperlyConfigured

from tenants.models import TenantMixin
from academics.models import AcademicSession, Term
from subject.models import Subject
from classroom.models import GradeLevel, Section, Stream
from teacher.models import Teacher
from students.models import Student


def exam_document_storage():
    """
    Uploaded question papers and answer keys go to Cloudinary outside
    development, as raw files since they are PDFs and Word documents, not
    pictures. Django ignores DEFAULT_FILE_STORAGE since 5.1, so they were
    saved to the web server's own disk, which every deploy wipes (see
    events.models.event_image_storage).
    """
    from django.core.files.storage import default_storage

    if settings.DEBUG:
        return default_storage
    try:
        from cloudinary_storage.storage import RawMediaCloudinaryStorage

        return RawMediaCloudinaryStorage()
    except ImproperlyConfigured:
        # Missing Cloudinary keys must not stop the whole site from starting.
        return default_storage


DIFFICULTY_CHOICES = [
    ("easy", "Easy"),
    ("medium", "Medium"),
    ("hard", "Hard"),
    ("mixed", "Mixed"),
]

# ==============================================================================
# NEW FK MODELS - Replace CharField choices
# ==============================================================================


class ExamType(TenantMixin, models.Model):
    """
    Exam Type model - REPLACES EXAM_TYPE_CHOICES CharField
    Examples: Quiz, Test, Mid-Term, Final Exam, Practical, Oral
    """

    name = models.CharField(
        max_length=100,
        help_text="Exam type name (e.g., 'Quiz', 'Mid-Term Examination')",
    )

    code = models.CharField(
        max_length=50, help_text="Unique code (e.g., 'quiz', 'mid_term', 'final_exam')"
    )

    description = models.TextField(blank=True)

    # Weighting
    default_weight = models.DecimalField(
        max_digits=5,
        decimal_places=2,
        default=0,
        validators=[MinValueValidator(0), MaxValueValidator(100)],
        help_text="Default weight percentage in overall grade",
    )

    # Display order
    display_order = models.PositiveIntegerField(
        default=0, help_text="Order for displaying exam types"
    )

    # Settings
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "exam_type"
        ordering = ["display_order", "name"]
        unique_together = [("tenant", "code")]
        indexes = [
            models.Index(fields=["tenant", "code"]),
            models.Index(fields=["tenant", "is_active"]),
        ]

    def __str__(self):
        return self.name


class DifficultyLevel(TenantMixin, models.Model):
    """
    Difficulty Level model - REPLACES DIFFICULTY_CHOICES CharField
    Examples: Easy, Medium, Hard, Mixed
    """

    name = models.CharField(
        max_length=50,
        help_text="Difficulty level name (e.g., 'Easy', 'Medium', 'Hard')",
    )

    code = models.CharField(
        max_length=20, help_text="Unique code (e.g., 'easy', 'medium', 'hard')"
    )

    description = models.TextField(blank=True)

    # Display
    color_code = models.CharField(
        max_length=7,
        blank=True,
        help_text="Hex color code for UI display (e.g., '#4CAF50' for easy)",
    )

    display_order = models.PositiveIntegerField(default=0)

    # Settings
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "exam_difficulty_level"
        ordering = ["display_order", "name"]
        unique_together = [("tenant", "code")]
        indexes = [
            models.Index(fields=["tenant", "code"]),
            models.Index(fields=["tenant", "is_active"]),
        ]

    def __str__(self):
        return self.name


class ExamStatus(TenantMixin, models.Model):
    """
    Exam Status model - REPLACES EXAM_STATUS_CHOICES CharField
    Examples: Draft, Pending Approval, Approved, Scheduled, In Progress, Completed
    """

    name = models.CharField(
        max_length=100,
        help_text="Status name (e.g., 'Draft', 'Pending Approval', 'Approved')",
    )

    code = models.CharField(
        max_length=50,
        help_text="Unique code (e.g., 'draft', 'pending_approval', 'approved')",
    )

    description = models.TextField(blank=True)

    # Workflow
    is_initial = models.BooleanField(
        default=False, help_text="Is this the initial status for new exams?"
    )

    is_final = models.BooleanField(
        default=False, help_text="Is this a final/terminal status?"
    )

    allows_editing = models.BooleanField(
        default=True, help_text="Can exam be edited in this status?"
    )

    # Display
    color_code = models.CharField(
        max_length=7, blank=True, help_text="Hex color code for UI display"
    )

    display_order = models.PositiveIntegerField(default=0)

    # Settings
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "exam_status"
        ordering = ["display_order", "name"]
        unique_together = [("tenant", "code")]
        indexes = [
            models.Index(fields=["tenant", "code"]),
            models.Index(fields=["tenant", "is_active"]),
            models.Index(fields=["tenant", "is_initial"]),
        ]

    def __str__(self):
        return self.name


# ==============================================================================
# EXISTING MODELS - Keep as is
# ==============================================================================


def get_default_exam_schedule_id():
    """Get default exam schedule ID with proper fallback logic"""
    default_schedule = ExamSchedule.objects.filter(is_default=True).first()
    if default_schedule:
        return default_schedule.id

    active_schedule = ExamSchedule.objects.filter(is_active=True).first()
    if active_schedule:
        return active_schedule.id

    current_date = timezone.now().date()
    current_schedule = ExamSchedule.objects.filter(
        start_date__lte=current_date, end_date__gte=current_date
    ).first()
    if current_schedule:
        return current_schedule.id

    any_schedule = ExamSchedule.objects.first()
    if any_schedule:
        return any_schedule.id

    return None


class ExamSchedule(TenantMixin, models.Model):
    """Exam schedule tied to academic structure"""

    name = models.CharField(max_length=150)
    description = models.TextField(blank=True)

    # Academic relationships
    academic_session = models.ForeignKey(AcademicSession, on_delete=models.CASCADE)
    term = models.ForeignKey(Term, on_delete=models.CASCADE)

    # Schedule dates
    start_date = models.DateField()
    end_date = models.DateField()

    # Registration periods
    registration_start = models.DateTimeField(null=True, blank=True)
    registration_end = models.DateTimeField(null=True, blank=True)
    results_publication_date = models.DateField(null=True, blank=True)

    # Settings
    is_active = models.BooleanField(default=True)
    allow_late_registration = models.BooleanField(default=False)
    is_default = models.BooleanField(
        default=False, help_text="Mark this as the default exam schedule for new exams"
    )

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "exams_schedule"
        ordering = ["-start_date"]
        unique_together = [("tenant", "academic_session", "term", "name")]

    def __str__(self):
        default_text = " (Default)" if self.is_default else ""
        return f"{self.name} - {self.term} ({self.academic_session}){default_text}"

    def save(self, *args, **kwargs):
        if self.is_default:
            # Each school has its own default; leave every other school's alone.
            ExamSchedule.objects.filter(tenant=self.tenant, is_default=True).exclude(
                pk=self.pk
            ).update(is_default=False)
        super().save(*args, **kwargs)

    @classmethod
    def get_default(cls):
        """Get the default exam schedule"""
        return cls.objects.filter(is_default=True).first()

    @classmethod
    def get_current_active(cls):
        """Get currently active exam schedule"""
        current_date = timezone.now().date()
        return cls.objects.filter(
            is_active=True, start_date__lte=current_date, end_date__gte=current_date
        ).first()

    @property
    def session_year(self):
        """Property to get session year for admin display"""
        return self.academic_session.name if self.academic_session else None

    @property
    def is_registration_open(self):
        """Check if registration is currently open"""
        now = timezone.now()
        if not self.registration_start or not self.registration_end:
            return False
        return self.registration_start <= now <= self.registration_end

    @property
    def is_current(self):
        """Check if this schedule is currently active based on dates"""
        current_date = timezone.now().date()
        return self.start_date <= current_date <= self.end_date

    def clean(self):
        if self.term:
            if (
                self.start_date < self.term.start_date
                or self.end_date > self.term.end_date
            ):
                raise ValidationError("Exam dates must be within term dates")

        if self.start_date and self.end_date and self.start_date > self.end_date:
            raise ValidationError("Start date must be before end date")

        if self.registration_start and self.registration_end:
            if self.registration_start > self.registration_end:
                raise ValidationError(
                    "Registration start must be before registration end"
                )


# ==============================================================================
# UPDATED: EXAM MODEL - FK-BASED
# ==============================================================================

# Columns that hold an exam's paper: question HTML (drawings sit inline as SVG
# data URLs), passages, the plain page, sound clips and print settings. They
# are most of a row's size, and every byte Postgres sends the backend counts
# as Supabase egress, so code that reads many exams, or reads an exam only
# for its title and ids, defers them. A deferred column is still loaded if
# something reads it, one query per column, so deferring never loses data.
EXAM_PAPER_FIELDS = (
    "objective_questions",
    "theory_questions",
    "practical_questions",
    "custom_sections",
    "objective_instructions",
    "theory_instructions",
    "practical_instructions",
    "objective_passage",
    "theory_passage",
    "section_audio",
    "plain_page",
    "print_settings",
    "instructions",
    "materials_allowed",
    "materials_provided",
    "description",
)


def exam_paper_fields(prefix=""):
    """EXAM_PAPER_FIELDS as seen through a relation, e.g. prefix="paper__exam__"."""
    return tuple(prefix + name for name in EXAM_PAPER_FIELDS)


class Exam(TenantMixin, models.Model):
    """
    Streamlined exam model focused on logistics
    UPDATED: Uses FK for exam_type, difficulty_level, and status
    """

    # Basic info
    title = models.CharField(max_length=200)
    code = models.CharField(max_length=50, blank=True)
    description = models.TextField(blank=True)

    # Academic relationships
    subject = models.ForeignKey(Subject, on_delete=models.CASCADE)
    grade_level = models.ForeignKey(GradeLevel, on_delete=models.CASCADE)
    section = models.ForeignKey(
        Section, on_delete=models.SET_NULL, null=True, blank=True
    )

    # Stream support for Senior Secondary
    stream = models.ForeignKey(
        Stream,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="exams",
        help_text="Stream for Senior Secondary exams (Science, Arts, Commercial, Technical)",
    )

    exam_schedule = models.ForeignKey(
        ExamSchedule,
        on_delete=models.CASCADE,
        related_name="exams",
        null=True,
        blank=True,
        help_text="Exam schedule this exam belongs to",
    )

    # Staff assignment
    teacher = models.ForeignKey(
        Teacher, on_delete=models.SET_NULL, null=True, blank=True
    )
    invigilators = models.ManyToManyField(
        Teacher, blank=True, related_name="invigilated_exams"
    )

    # ==============================================================================
    # UPDATED: FK-BASED FIELDS (replacing old CharFields)
    # ==============================================================================

    # exam_type: FK to ExamType (replaces old CharField)
    exam_type = models.ForeignKey(
        ExamType,
        on_delete=models.RESTRICT,
        related_name="exams",
        help_text="Type of exam (Quiz, Test, Mid-Term, Final, etc.)",
    )

    difficulty_level = models.CharField(
        max_length=10, choices=DIFFICULTY_CHOICES, default="medium"
    )

    # difficulty_level: FK to DifficultyLevel (replaces old CharField)
    difficulty_level = models.ForeignKey(
        DifficultyLevel,
        on_delete=models.RESTRICT,
        related_name="exams",
        null=True,
        blank=True,
        help_text="Difficulty level of the exam",
    )

    # status: FK to ExamStatus (replaces old CharField)
    status = models.ForeignKey(
        ExamStatus,
        on_delete=models.RESTRICT,
        related_name="exams",
        help_text="Current status of the exam",
    )

    # ==============================================================================
    # END UPDATED FIELDS
    # ==============================================================================

    # Scheduling
    exam_date = models.DateField()
    start_time = models.TimeField()
    end_time = models.TimeField()
    duration_minutes = models.PositiveIntegerField(null=True, blank=True)

    # Exam settings
    total_marks = models.PositiveIntegerField(
        default=100, validators=[MinValueValidator(1)]
    )
    pass_marks = models.PositiveIntegerField(null=True, blank=True)

    # Venue and logistics
    venue = models.CharField(max_length=100, blank=True)
    max_students = models.PositiveIntegerField(null=True, blank=True)

    # Instructions
    instructions = models.TextField(blank=True)
    materials_allowed = models.TextField(blank=True)
    materials_provided = models.TextField(blank=True)

    # Question data (stored as JSON)
    objective_questions = models.JSONField(default=list, blank=True)
    theory_questions = models.JSONField(default=list, blank=True)
    practical_questions = models.JSONField(default=list, blank=True)
    custom_sections = models.JSONField(default=list, blank=True)
    objective_instructions = models.TextField(blank=True)
    theory_instructions = models.TextField(blank=True)
    practical_instructions = models.TextField(blank=True)
    # A comprehension passage the section's questions are about, kept apart
    # from its instructions ("Read the passage and answer...").
    objective_passage = models.TextField(blank=True, default="")
    theory_passage = models.TextField(blank=True, default="")
    section_audio = models.JSONField(
        default=dict, blank=True,
        help_text='A sound clip for the objective or theory section, played on the CBT paper: '
                  '{"objective": {"url", "title", "plays", "duration"}}. A custom section keeps its own under "audio".')
    # The paper typed out freely on one page, the way a teacher would in Word,
    # with their own line breaks. It can be printed as it stands, and can be
    # turned into the questions above for CBT and marking.
    plain_page = models.TextField(
        blank=True, help_text="HTML of the exam paper typed freely in the Plain Page tab")
    print_plain_page = models.BooleanField(
        default=False,
        help_text="Print the plain page exactly as typed instead of the question sections")

    # File uploads (optional)
    questions_file = models.FileField(
        upload_to="exam_questions/", blank=True, null=True, storage=exam_document_storage
    )
    answer_key = models.FileField(
        upload_to="exam_answers/", blank=True, null=True, storage=exam_document_storage
    )

    # Flags
    is_practical = models.BooleanField(default=False)
    requires_computer = models.BooleanField(default=False)
    is_online = models.BooleanField(default=False)

    # Per-exam print/formatting preferences saved by the admin/teacher
    print_settings = models.JSONField(
        default=dict,
        blank=True,
        help_text=(
            "Per-exam print formatting: font_family, font_size, line_height, "
            "option_layout (auto|inline|stacked), column_layout (1|2), "
            "margin (normal|narrow|wide), show_marks, show_instructions."
        ),
    )

    # Approval workflow
    approved_by = models.ForeignKey(
        Teacher,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="approved_exams",
        help_text="Admin/Teacher who approved this exam",
    )
    approved_at = models.DateTimeField(null=True, blank=True)
    approval_notes = models.TextField(blank=True, help_text="Notes from the approver")
    rejection_reason = models.TextField(
        blank=True, help_text="Reason for rejection if applicable"
    )

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "exams_exam"
        ordering = ["exam_date", "start_time"]
        unique_together = [("tenant", "code")]
        indexes = [
            models.Index(fields=["tenant", "exam_type"]),
            models.Index(fields=["tenant", "status"]),
            models.Index(fields=["tenant", "exam_date"]),
            models.Index(fields=["tenant", "grade_level"]),
        ]

    def __str__(self):
        return f"{self.title} - {self.subject.name} ({self.exam_schedule.name if self.exam_schedule else 'No Schedule'})"

    def approve(self, approver, notes=""):
        """Approve the exam"""
        try:
            approved_status = ExamStatus.objects.get(
                code="approved", tenant=self.tenant
            )
            self.status = approved_status
            self.approved_by = approver
            self.approved_at = timezone.now()
            self.approval_notes = notes
            self.rejection_reason = ""
            self.save()
        except ExamStatus.DoesNotExist:
            raise ValidationError(
                "Approved status not found. Please create exam statuses first."
            )

    def reject(self, approver, reason=""):
        """Reject the exam"""
        try:
            rejected_status = ExamStatus.objects.get(
                code="rejected", tenant=self.tenant
            )
            self.status = rejected_status
            self.approved_by = approver
            self.approved_at = timezone.now()
            self.rejection_reason = reason
            self.approval_notes = ""
            self.save()
        except ExamStatus.DoesNotExist:
            raise ValidationError(
                "Rejected status not found. Please create exam statuses first."
            )

    def submit_for_approval(self):
        """Submit exam for approval"""
        try:
            pending_status = ExamStatus.objects.get(
                code="pending_approval", tenant=self.tenant
            )
            self.status = pending_status
            self.save()
        except ExamStatus.DoesNotExist:
            raise ValidationError(
                "Pending approval status not found. Please create exam statuses first."
            )

    @property
    def is_pending_approval(self):
        """Check if exam is pending approval"""
        return self.status.code == "pending_approval" if self.status else False

    @property
    def is_approved(self):
        """Check if exam is approved"""
        return self.status.code == "approved" if self.status else False

    @property
    def is_rejected(self):
        """Check if exam is rejected"""
        return self.status.code == "rejected" if self.status else False

    @property
    def duration(self):
        """Property to display duration in admin"""
        if self.duration_minutes:
            hours = self.duration_minutes // 60
            minutes = self.duration_minutes % 60
            if hours > 0:
                return f"{hours}h {minutes}m"
            return f"{minutes}m"
        return "Not set"

    @property
    def academic_session(self):
        """Get academic session from exam schedule"""
        return self.exam_schedule.academic_session if self.exam_schedule else None

    @property
    def term(self):
        """Get term from exam schedule"""
        return self.exam_schedule.term if self.exam_schedule else None

    @property
    def session_year(self):
        """Get session year from exam schedule"""
        return self.exam_schedule.session_year if self.exam_schedule else None

    def save(self, *args, **kwargs):
        # Auto-generate code
        if not self.code:
            self.code = self.generate_exam_code()

        # Calculate duration
        if not self.duration_minutes and self.start_time and self.end_time:
            start_datetime = datetime.combine(self.exam_date, self.start_time)
            end_datetime = datetime.combine(self.exam_date, self.end_time)
            duration = end_datetime - start_datetime
            self.duration_minutes = int(duration.total_seconds() / 60)

        super().save(*args, **kwargs)

    def generate_exam_code(self):
        """Generate unique exam code"""
        base_code = f"{self.subject.code}-{self.exam_date.strftime('%Y%m%d')}"
        counter = 1
        code = f"{base_code}-{counter:02d}"

        while Exam.objects.filter(code=code, tenant=self.tenant).exists():
            counter += 1
            code = f"{base_code}-{counter:02d}"

        return code

    def clean(self):
        # Validate exam schedule exists
        if not self.exam_schedule_id:
            raise ValidationError(
                "No exam schedule available. Please create an exam schedule first."
            )

        # Validate exam date is within schedule dates
        if self.exam_schedule:
            if (
                self.exam_date < self.exam_schedule.start_date
                or self.exam_date > self.exam_schedule.end_date
            ):
                raise ValidationError("Exam date must be within schedule period")

        # Validate start_time is before end_time
        if self.start_time and self.end_time and self.start_time >= self.end_time:
            raise ValidationError("Start time must be before end time")

        # Validate pass_marks is not greater than total_marks
        if self.pass_marks and self.total_marks and self.pass_marks > self.total_marks:
            raise ValidationError("Pass marks cannot be greater than total marks")


# ==============================================================================
# EXISTING MODELS - Keep as is
# ==============================================================================

class ExamRegistration(TenantMixin, models.Model):
    """Student exam registration with special needs"""

    exam = models.ForeignKey(Exam, on_delete=models.CASCADE)
    student = models.ForeignKey(Student, on_delete=models.CASCADE)

    # Registration status
    registration_date = models.DateTimeField(auto_now_add=True)
    is_registered = models.BooleanField(default=True)
    is_present = models.BooleanField(default=False)

    # Special accommodations
    has_special_needs = models.BooleanField(default=False)
    special_needs_description = models.TextField(blank=True)
    extra_time_minutes = models.PositiveIntegerField(default=0)

    # Logistics
    seat_number = models.CharField(max_length=10, blank=True)

    class Meta:
        db_table = "exams_registration"
        unique_together = [("tenant", "exam", "student")]
        ordering = ["id"]

    def __str__(self):
        return f"{self.student.user.get_full_name()} - {self.exam.title}"


class ExamStatistics(TenantMixin, models.Model):
    """Pre-calculated exam statistics for performance"""

    exam = models.OneToOneField(
        Exam, on_delete=models.CASCADE, related_name="statistics"
    )

    # Participation
    total_registered = models.PositiveIntegerField(default=0)
    total_appeared = models.PositiveIntegerField(default=0)
    total_absent = models.PositiveIntegerField(default=0)

    # Performance
    highest_score = models.DecimalField(max_digits=6, decimal_places=2, default=0)
    lowest_score = models.DecimalField(max_digits=6, decimal_places=2, default=0)
    average_score = models.DecimalField(max_digits=6, decimal_places=2, default=0)
    median_score = models.DecimalField(max_digits=6, decimal_places=2, default=0)

    # Grade distribution
    grade_a_count = models.PositiveIntegerField(default=0)
    grade_b_count = models.PositiveIntegerField(default=0)
    grade_c_count = models.PositiveIntegerField(default=0)
    grade_d_count = models.PositiveIntegerField(default=0)
    grade_e_count = models.PositiveIntegerField(default=0)
    grade_f_count = models.PositiveIntegerField(default=0)

    # Pass/Fail
    total_passed = models.PositiveIntegerField(default=0)
    total_failed = models.PositiveIntegerField(default=0)
    pass_percentage = models.DecimalField(max_digits=5, decimal_places=2, default=0)

    calculated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "exams_statistics"

    def __str__(self):
        return f"Statistics for {self.exam.title}"

    def calculate_statistics(self):
        """Method to recalculate statistics"""
        from result.models import StudentResult

        results = StudentResult.objects.filter(exam=self.exam)

        if results.exists():
            scores = results.values_list("score", flat=True)
            self.total_appeared = results.count()
            self.highest_score = max(scores) if scores else 0
            self.lowest_score = min(scores) if scores else 0
            self.average_score = sum(scores) / len(scores) if scores else 0

            # Calculate pass/fail
            self.total_passed = results.filter(is_pass=True).count()
            self.total_failed = results.filter(is_pass=False).count()
            self.pass_percentage = (
                (self.total_passed / self.total_appeared) * 100
                if self.total_appeared > 0
                else 0
            )

            # Grade distribution
            self.grade_a_count = results.filter(grade="A").count()
            self.grade_b_count = results.filter(grade="B").count()
            self.grade_c_count = results.filter(grade="C").count()
            self.grade_d_count = results.filter(grade="D").count()
            self.grade_e_count = results.filter(grade="E").count()
            self.grade_f_count = results.filter(grade="F").count()

        # Registration statistics
        registrations = ExamRegistration.objects.filter(exam=self.exam)
        self.total_registered = registrations.count()
        self.total_absent = registrations.filter(is_present=False).count()

        self.save()


# ==============================================================================
# QUESTION BANK & TEMPLATES - Keep as is with updated FK
# ==============================================================================

QUESTION_TYPE_CHOICES = [
    ("objective", "Objective"),
    ("theory", "Theory"),
    ("practical", "Practical"),
]

ANSWER_TYPE_CHOICES = [
    ("single", "Choose one"),
    ("multiple", "Choose all that apply"),
    ("true_false", "True or false"),
    ("numeric", "Number"),
]


class QuestionBank(TenantMixin, models.Model):
    """
    Question Bank for reusable questions across multiple exams
    UPDATED: Uses difficulty_level FK
    """

    # Ownership
    created_by = models.ForeignKey(
        Teacher,
        on_delete=models.CASCADE,
        related_name="created_questions",
        help_text="Teacher who created this question"
    )

    # Question Content
    question_type = models.CharField(
        max_length=20,
        choices=QUESTION_TYPE_CHOICES,
        default="objective"
    )
    question = models.TextField(help_text="HTML content from RichTextEditor")

    # For objective questions
    options = models.JSONField(
        default=list,
        blank=True,
        help_text="List of options for objective questions"
    )
    correct_answer = models.CharField(max_length=255, blank=True)
    # How an objective question is answered; see cbt/scoring.py. correct_answer
    # holds a letter, letters ("A,C") for multiple, or the number for numeric.
    answer_type = models.CharField(max_length=20, choices=ANSWER_TYPE_CHOICES, default="single")
    partial_credit = models.BooleanField(
        default=False, help_text="For choose all that apply: marks for part of the right choices")
    tolerance = models.DecimalField(
        max_digits=20, decimal_places=8, default=0, help_text="How far either side of a numeric answer still counts")
    unit = models.CharField(max_length=30, blank=True, help_text="Shown beside a numeric answer box, e.g. cm")

    # For theory/practical questions
    answer_guideline = models.TextField(blank=True, help_text="Expected answer or marking guide")
    expected_points = models.TextField(blank=True, help_text="Key points for theory questions")

    # Marks
    marks = models.PositiveIntegerField(default=1, validators=[MinValueValidator(1)])

    # Metadata
    subject = models.ForeignKey(Subject, on_delete=models.CASCADE)
    topic = models.CharField(max_length=200, blank=True)
    subtopic = models.CharField(max_length=200, blank=True)

    # UPDATED: FK to DifficultyLevel (replaces old CharField)
    difficulty = models.ForeignKey(
        DifficultyLevel,
        on_delete=models.RESTRICT,
        related_name="questions",
        help_text="Difficulty level of this question",
    )

    grade_level = models.ForeignKey(GradeLevel, on_delete=models.CASCADE)

    # Categorization
    tags = models.JSONField(default=list, blank=True, help_text="List of tags for categorization")
    is_shared = models.BooleanField(
        default=False,
        help_text="Make available to other teachers in the school"
    )

    # Usage Tracking
    usage_count = models.PositiveIntegerField(default=0)
    last_used = models.DateTimeField(null=True, blank=True)

    # Media
    images = models.JSONField(default=list, blank=True, help_text="List of image URLs")
    table_data = models.TextField(blank=True, help_text="Table HTML or JSON")

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "exam_question_bank"
        ordering = ["-created_at"]
        indexes = [
            models.Index(fields=["tenant", "subject", "difficulty"]),
            models.Index(fields=["tenant", "created_by", "-created_at"]),
            models.Index(fields=["tenant", "is_shared"]),
        ]

    def __str__(self):
        return f"{self.question_type.title()}: {self.question[:50]}... ({self.subject.name})"

    def answer_type_fields(self):
        """
        The exam editor's fields for how this objective question is answered,
        added to the question when it goes into an exam: {} for choose one.
        """
        if self.question_type != "objective" or self.answer_type == "single":
            return {}
        fields = {"questionType": self.answer_type}
        if self.answer_type == "multiple":
            fields["partialCredit"] = self.partial_credit
        elif self.answer_type == "numeric":
            fields["tolerance"] = format(self.tolerance.normalize(), "f")
            fields["unit"] = self.unit
        return fields

    def increment_usage(self):
        """Increment usage counter and update last used time"""
        self.usage_count += 1
        self.last_used = timezone.now()
        self.save()


class ExamTemplate(TenantMixin, models.Model):
    """Exam Templates for reusable exam structures"""

    # Ownership
    created_by = models.ForeignKey(
        Teacher,
        on_delete=models.CASCADE,
        related_name="created_templates",
        help_text="Teacher/Admin who created this template"
    )

    # Template Info
    name = models.CharField(max_length=200)
    description = models.TextField(blank=True)
    grade_level = models.ForeignKey(GradeLevel, on_delete=models.CASCADE)
    subject = models.ForeignKey(
        Subject,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        help_text="Optional - leave blank for generic templates"
    )

    # Structure
    structure = models.JSONField(
        help_text="Template structure with sections, question counts, marks allocation"
    )
    total_marks = models.PositiveIntegerField(default=100)
    duration_minutes = models.PositiveIntegerField(null=True, blank=True)

    # Default Content
    default_instructions = models.JSONField(
        default=dict,
        blank=True,
        help_text="Default instructions for general, objective, theory, practical sections"
    )

    # Sharing
    is_shared = models.BooleanField(
        default=False,
        help_text="Make available to all teachers in the school"
    )
    usage_count = models.PositiveIntegerField(default=0)

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "exam_template"
        ordering = ["-created_at"]
        unique_together = [("tenant", "name")]
        indexes = [
            models.Index(fields=["tenant", "grade_level"]),
            models.Index(fields=["tenant", "is_shared"]),
        ]

    def __str__(self):
        subject_text = f" - {self.subject.name}" if self.subject else ""
        return f"{self.name} ({self.grade_level.name}{subject_text})"

    def increment_usage(self):
        """Increment usage counter"""
        self.usage_count += 1
        self.save()


# ==============================================================================
# REVIEW WORKFLOW - Keep as is with updated FK
# ==============================================================================


class ReviewStatus(TenantMixin, models.Model):
    """
    Review Status model - REPLACES REVIEW_STATUS_CHOICES CharField
    """

    name = models.CharField(max_length=100)
    code = models.CharField(max_length=50)
    description = models.TextField(blank=True)

    # Workflow
    is_initial = models.BooleanField(default=False)
    is_final = models.BooleanField(default=False)

    # Display
    color_code = models.CharField(max_length=7, blank=True)
    display_order = models.PositiveIntegerField(default=0)

    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "exam_review_status"
        ordering = ["display_order", "name"]
        unique_together = [("tenant", "code")]

    def __str__(self):
        return self.name


class ExamReview(TenantMixin, models.Model):
    """
    Exam Review workflow for exam approval process
    UPDATED: Uses ReviewStatus FK
    """

    exam = models.OneToOneField(
        Exam,
        on_delete=models.CASCADE,
        related_name="review"
    )

    # UPDATED: FK to ReviewStatus (replaces old CharField)
    status = models.ForeignKey(
        ReviewStatus,
        on_delete=models.RESTRICT,
        related_name="reviews",
        help_text="Current review status",
    )

    # Submission
    submitted_by = models.ForeignKey(
        Teacher,
        on_delete=models.CASCADE,
        related_name="submitted_reviews"
    )
    submitted_at = models.DateTimeField(null=True, blank=True)
    submission_note = models.TextField(blank=True, help_text="Note to reviewers")

    # Approval
    approved_by = models.ForeignKey(
        Teacher,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="approved_reviews"
    )
    approved_at = models.DateTimeField(null=True, blank=True)
    rejection_reason = models.TextField(blank=True)

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "exam_review"
        ordering = ["-created_at"]
        indexes = [
            models.Index(fields=["tenant", "status"]),
            models.Index(fields=["tenant", "submitted_by", "-created_at"]),
        ]

    def __str__(self):
        return f"Review: {self.exam.title} ({self.status.name})"

    def submit(self):
        """Submit exam for review"""
        try:
            submitted_status = ReviewStatus.objects.get(
                code="submitted", tenant=self.tenant
            )
            self.status = submitted_status
            self.submitted_at = timezone.now()
            self.save()
            self.exam.submit_for_approval()
        except ReviewStatus.DoesNotExist:
            raise ValidationError(
                "Submitted status not found. Please create review statuses first."
            )

    def approve(self, approver, notes=""):
        """Approve the exam"""
        try:
            approved_status = ReviewStatus.objects.get(
                code="approved", tenant=self.tenant
            )
            self.status = approved_status
            self.approved_by = approver
            self.approved_at = timezone.now()
            self.save()
            self.exam.approve(approver, notes)
        except ReviewStatus.DoesNotExist:
            raise ValidationError(
                "Approved status not found. Please create review statuses first."
            )

    def request_changes(self):
        """Request changes to the exam"""
        try:
            changes_status = ReviewStatus.objects.get(
                code="changes_requested", tenant=self.tenant
            )
            self.status = changes_status
            self.save()
        except ReviewStatus.DoesNotExist:
            raise ValidationError("Changes requested status not found.")

    def reject(self, approver, reason=""):
        """Reject the exam"""
        try:
            rejected_status = ReviewStatus.objects.get(
                code="rejected", tenant=self.tenant
            )
            self.status = rejected_status
            self.approved_by = approver
            self.approved_at = timezone.now()
            self.rejection_reason = reason
            self.save()
            self.exam.reject(approver, reason)
        except ReviewStatus.DoesNotExist:
            raise ValidationError("Rejected status not found.")


class ExamReviewer(TenantMixin, models.Model):
    """Reviewers assigned to an exam review"""

    review = models.ForeignKey(
        ExamReview,
        on_delete=models.CASCADE,
        related_name="reviewers"
    )
    reviewer = models.ForeignKey(
        Teacher,
        on_delete=models.CASCADE,
        related_name="assigned_reviews"
    )

    # Review status
    assigned_at = models.DateTimeField(auto_now_add=True)
    reviewed_at = models.DateTimeField(null=True, blank=True)

    # Keep as CharField for now (or create ReviewDecision model if needed)
    decision = models.CharField(
        max_length=20,
        choices=[
            ("approve", "Approve"),
            ("request_changes", "Request Changes"),
            ("reject", "Reject"),
        ],
        blank=True,
    )

    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "exam_reviewer"
        unique_together = [("tenant", "review", "reviewer")]
        ordering = ["assigned_at"]

    def __str__(self):
        reviewer_name = (
            self.reviewer.user.get_full_name()
            if hasattr(self.reviewer, "user")
            else str(self.reviewer)
        )
        return f"{reviewer_name} - {self.review.exam.title}"

    def submit_review(self, decision):
        """Submit review decision"""
        self.decision = decision
        self.reviewed_at = timezone.now()
        self.save()


class ExamReviewComment(TenantMixin, models.Model):
    """Comments on exam reviews"""

    review = models.ForeignKey(
        ExamReview,
        on_delete=models.CASCADE,
        related_name="comments"
    )
    author = models.ForeignKey(
        Teacher,
        on_delete=models.CASCADE,
        related_name="review_comments"
    )

    # Comment details
    comment = models.TextField()
    question_index = models.PositiveIntegerField(
        null=True,
        blank=True,
        help_text="Which question this comment relates to (0-indexed)"
    )
    section = models.CharField(
        max_length=50,
        blank=True,
        help_text="Which section: objective, theory, practical, custom"
    )

    # Resolution
    is_resolved = models.BooleanField(default=False)
    resolved_at = models.DateTimeField(null=True, blank=True)
    resolved_by = models.ForeignKey(
        Teacher,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="resolved_comments"
    )

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "exam_review_comment"
        ordering = ["created_at"]
        indexes = [
            models.Index(fields=["tenant", "review", "-created_at"]),
        ]

    def __str__(self):
        author_name = (
            self.author.user.get_full_name()
            if hasattr(self.author, "user")
            else str(self.author)
        )
        return f"Comment by {author_name} on {self.review.exam.title}"

    def resolve(self, resolver):
        """Mark comment as resolved"""
        self.is_resolved = True
        self.resolved_at = timezone.now()
        self.resolved_by = resolver
        self.save()
