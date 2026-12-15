"""
result/report_generation.py

PDF report generation after the hardcoded-field removal.

Key change: generate_term_report() for Senior/Junior/Primary no longer
reads result.first_test_score, result.continuous_assessment_score, etc.
Instead it calls _build_component_breakdown(result) which reads the
ComponentScore rows and returns a list of
    {"name": "First Test", "score": 8.5, "max": 10, "is_ca": True}
sorted by component.display_order.

This means the report template receives a dynamic list and renders
whatever components the school has configured — no template changes
needed for different school structures.

The rest of the file (WeasyPrint wrapper, school info, signatures,
age/next-term helpers) is unchanged from the previous version.

Session report generators added for Junior Secondary, Primary, and Nursery.
All three share the same BaseSessionReport shape:
    term_totals        — list of {term_name, term_order, total_score,
                                  average_score, class_position}
    overall_total / overall_average / overall_grade / overall_position
    total_students
There is no stream FK and no subject-level breakdown on session reports
for these levels — everything is aggregated from term reports via
compute_from_term_reports().
"""

import logging
import re
from datetime import datetime

from dateutil.relativedelta import relativedelta
from django.conf import settings
from django.db.models import F, Max, Min, Q, Window
from django.db.models.functions import DenseRank
from django.http import HttpResponse, JsonResponse
from django.template.loader import render_to_string

from .report_card import recolor, report_card_context
from django.utils import timezone

from .models import (
    ExamSession,
    Grade,
    JuniorSecondaryResult,
    JuniorSecondarySessionReport,
    JuniorSecondaryTermReport,
    NurserySessionReport,
    NurseryResult,
    NurseryTermReport,
    PrimaryResult,
    PrimarySessionReport,
    PrimaryTermReport,
    SeniorSecondaryResult,
    SeniorSecondarySessionReport,
    SeniorSecondaryTermReport,
    # ── add these three ──
    TraitCategory,
    get_report_trait_section,
    is_physical_development_visible,
)
from students.models import Student
from tenants.models import Tenant, TenantSettings

from .ranking import ranks_within_section

logger = logging.getLogger(__name__)

try:
    from weasyprint import HTML as WeasyHTML

    WEASYPRINT_AVAILABLE = True
    logger.info("WeasyPrint loaded successfully")
except (ImportError, OSError) as e:
    WeasyHTML = None
    WEASYPRINT_AVAILABLE = False
    logger.warning(f"WeasyPrint not available: {e}")

TEMPLATE_MAPPING = {
    ("NURSERY", "term"): "results/nursery_term_report.html",
    ("NURSERY", "session"): "results/nursery_session_report.html",
    ("PRIMARY", "term"): "results/primary_term_report.html",
    ("PRIMARY", "session"): "results/primary_session_report.html",
    ("JUNIOR_SECONDARY", "term"): "results/junior_secondary_term_report.html",
    ("JUNIOR_SECONDARY", "session"): "results/junior_secondary_session_report.html",
    ("SENIOR_SECONDARY", "term"): "results/senior_secondary_term_report.html",
    ("SENIOR_SECONDARY", "session"): "results/senior_secondary_session_report.html",
}

_TERM_ORDER = ["FIRST", "SECOND", "THIRD"]
_DATE_FORMAT = "%B %d, %Y"


# ============================================================
# COMPONENT SCORE HELPER
# ============================================================


def _abbreviate_component(name: str, code: str = '', max_len: int = 3) -> str:
    """
    Return a max_len-character abbreviation for a component name.

    Rules (in priority order):
      1. If code is already ≤ max_len chars, use it (uppercased).
      2. Multi-word name (split on _ / space / -): use initials, truncated to max_len.
      3. Single word: use first max_len chars.
    """
    if code and len(code) <= max_len:
        return code.upper()
    parts = re.split(r'[_\s\-]+', name.strip())
    if len(parts) > 1:
        abbrev = ''.join(p[0] for p in parts if p)
    else:
        abbrev = name
    return abbrev[:max_len].upper()


def _build_component_breakdown(result):
    """
    Return a list of component score dicts for one result row.

    Each entry:
        {
            "name":       "First Test",
            "short_name": "FT",          ← max-3-char abbreviation for table headers
            "code":       "first_test",
            "score":      8.5,
            "max":        10.0,
            "is_ca":      True,
            "type":       "CA",
        }

    Sorted by component.display_order so the report template sees
    components in the same order as the score-entry form.

    If a school has not configured AssessmentComponents, returns an
    empty list — templates should handle this gracefully with a fallback.
    """
    scores = result.component_scores.select_related("component").order_by(
        "component__display_order", "component__name"
    )
    return [
        {
            "name":             cs.component.name,
            "short_name":       _abbreviate_component(cs.component.name, cs.component.code),
            "code":             cs.component.code,
            "score":            float(cs.score),
            "max":              float(cs.component.max_score),
            # Use component_type as the authoritative CA/Exam flag so that
            # an EXAM component misconfigured with contributes_to_ca=True
            # is still treated as an exam (not counted in CA Total).
            "is_ca":            cs.component.component_type != "EXAM",
            "type":             cs.component.component_type,
            # When False: score is still included in ca_total/total,
            # but no individual column is rendered in the printed sheet.
            "show_in_report":   cs.component.show_in_printed_report,
        }
        for cs in scores
    ]


def _student_class_name(student):
    """
    Safe accessor for a student's class name.
    Student.student_class is a FK to Class, not a CharField with choices,
    so get_student_class_display() does not exist.
    """
    try:
        return student.student_class.name if student.student_class else ""
    except Exception:
        return ""


# ============================================================
# BASE GENERATOR
# ============================================================


class ReportGenerator:
    """
    Base class for all education-level PDF generators.
    Shared helpers live here; sub-generators are thin.
    """

    EDUCATION_LEVEL = None

    def __init__(self, request=None):
        self.request = request
        # subject_remark(): each grading system's grades, and each school's
        # per-level remark setting, read once per report.
        self._grade_cache = {}
        self._remark_setting = {}

    def get_template(self, report_type="term"):
        key = (self.EDUCATION_LEVEL, report_type)
        template = TEMPLATE_MAPPING.get(key)
        if not template:
            raise ValueError(
                f"No template for {self.EDUCATION_LEVEL!r} / {report_type!r}"
            )
        return template

    def get_school_info(self, student=None):
        """
        Fetch school name, address, logo from Tenant/TenantSettings.
        Uses tenant_settings as the local var to avoid shadowing Django's settings.
        """
        try:
            tenant = None
            if student and hasattr(student, "tenant"):
                tenant = student.tenant
            if not tenant and self.request and self.request.user.is_authenticated:
                tenant = getattr(self.request.user, "tenant", None)
            if not tenant:
                tenant = Tenant.objects.filter(is_active=True).first()
            if not tenant:
                return {}
            try:
                tenant_settings = tenant.settings
            except TenantSettings.DoesNotExist:
                tenant_settings = TenantSettings.objects.create(tenant=tenant)
            rc = report_card_context(tenant_settings, self.EDUCATION_LEVEL)
            # generate_pdf prints the report in the school's colours.
            self._report_colors = rc["colors"]
            return {
                "name": tenant.name or "",
                "address": tenant_settings.address or "",
                "phone": tenant_settings.phone or "",
                "email": tenant_settings.email or "",
                "logo": tenant_settings.logo if tenant_settings.logo else None,
                "motto": tenant_settings.school_motto or "",
                # Overall class position ("4th of 18") on report cards. Subject
                # positions always print; some schools do not want pupils ranked
                # against the whole class.
                "hide_class_position": not tenant_settings.show_position_on_result,
                # The school's own report wording and hidden items.
                "rc": rc,
            }
        except Exception as e:
            logger.error(f"Error fetching school info: {e}", exc_info=True)
            return {}

    def get_signatures(self, report):
        sigs = {
            "class_teacher": {"url": None, "signed_at": None},
            "head_teacher": {"url": None, "signed_at": None},
        }
        try:
            if getattr(report, "class_teacher_signature", None):
                sigs["class_teacher"]["url"] = report.class_teacher_signature
                if getattr(report, "class_teacher_signed_at", None):
                    sigs["class_teacher"]["signed_at"] = (
                        report.class_teacher_signed_at.strftime(_DATE_FORMAT)
                    )
            if getattr(report, "head_teacher_signature", None):
                sigs["head_teacher"]["url"] = report.head_teacher_signature
                if getattr(report, "head_teacher_signed_at", None):
                    sigs["head_teacher"]["signed_at"] = (
                        report.head_teacher_signed_at.strftime(_DATE_FORMAT)
                    )
        except Exception as e:
            logger.error(f"Error fetching signatures: {e}", exc_info=True)
        return sigs

    def calculate_student_age(self, date_of_birth):
        if not date_of_birth:
            return "N/A"
        try:
            return relativedelta(datetime.now().date(), date_of_birth).years
        except Exception as e:
            logger.error(f"Error calculating student age: {e}")
            return "N/A"

    def get_class_average_age(self, student, exam_session):
        try:
            # education_level is a @property — filter by student_class only,
            # which already implies the same education level.
            peers = Student.objects.filter(
                student_class=student.student_class,
                date_of_birth__isnull=False,
            )
            if not peers.exists():
                return "N/A"
            today = datetime.now().date()
            ages = [
                relativedelta(today, s.date_of_birth).years
                for s in peers
                if s.date_of_birth
            ]
            return round(sum(ages) / len(ages)) if ages else "N/A"
        except Exception as e:
            logger.error(f"Error calculating class average age: {e}")
            return "N/A"

    def get_next_term_begins(self, report):
        try:
            if getattr(report, "next_term_begins", None):
                return report.next_term_begins.strftime(_DATE_FORMAT)
            # Use term.next_term_begins directly (set by admin in Academic tab)
            term = getattr(report.exam_session, "term", None)
            if term and getattr(term, "next_term_begins", None):
                return term.next_term_begins.strftime(_DATE_FORMAT)
            if getattr(report.exam_session, "next_term_begins", None):
                return report.exam_session.next_term_begins.strftime(_DATE_FORMAT)
            return "To Be Announced"
        except Exception as e:
            logger.error(f"Error in get_next_term_begins: {e}")
            return "To Be Announced"

    # A pupil marked Late was in school: they count as present.
    PRESENT_STATUSES = ("P", "L")
    # An afternoon marked Absent or Excused after a morning present: the
    # pupil left before school closed.
    LEFT_EARLY_STATUSES = ("A", "E")

    def get_attendance(self, student, exam_session):
        """
        Attendance from the school calendar and the register.

        times_opened       — school days from the start of term (or the
                             pupil's admission, if later) to today or the end
                             of term: weekdays, less the mid-term break,
                             public holidays and other holidays the school
                             put on its calendar (nothing is taken off when
                             it set none). Multiplied by 2 when the school
                             counts a morning and an afternoon register
                             (TenantSettings.attendance_registers_per_day).
        times_present_in   — those days the pupil was marked present or late
                             at the morning register, or tapped in at the
                             gate. The morning decides whether a pupil came;
                             on a day the class took no morning register, an
                             afternoon marked present or late counts instead
                             (Saad lost 4 days to registers never taken).
        times_present_out  — twice-a-day schools only: mornings present on
                             which the pupil did not leave early: afternoon
                             marked absent or excused, or their last gate tap
                             of the day an exit before dismissal. The time out
                             on a register row is not used: the teacher's page
                             fills in 12:30 on every morning, which read as
                             leaving early and cost Saad 33 afternoons. 0 for
                             once-a-day schools.
        times_present      — times_present_in + times_present_out.
        uses_register      — whether the pupil or their section has any mark
                             this term; if not, the report falls back to the
                             figures typed on it (see resolve_attendance).
        """
        empty = {
            "times_opened": 0, "times_present": 0,
            "times_present_in": 0, "times_present_out": 0,
            "uses_register": False,
        }
        try:
            from academics.closures import school_days
            from attendance.models import (
                Attendance, AttendanceSession, AttendanceSettings, GateScan, ScanDirection,
            )

            term = getattr(exam_session, "term", None)
            if term and term.start_date and term.end_date:
                start, end = term.start_date, term.end_date
            elif exam_session.start_date and exam_session.end_date:
                start, end = exam_session.start_date, exam_session.end_date
            else:
                return empty
            end = min(end, timezone.localdate())
            admitted = getattr(student, "admission_date", None)
            if admitted and admitted > start:
                start = admitted
            if start > end:
                return empty

            tenant_id = student.tenant_id
            per_day = (
                TenantSettings.objects.filter(tenant_id=tenant_id)
                .values_list("attendance_registers_per_day", flat=True).first()
            ) or 2
            gate = (
                AttendanceSettings.objects.filter(tenant_id=tenant_id).first()
                or AttendanceSettings(tenant_id=tenant_id)
            )

            mine = list(
                Attendance.objects.filter(
                    tenant_id=tenant_id, student=student, date__range=(start, end),
                ).values("date", "session", "status", "section_id")
            )
            section_id = getattr(student, "section_id", None)
            uses_register = bool(mine) or bool(
                section_id and Attendance.objects.filter(
                    tenant_id=tenant_id, section_id=section_id,
                    date__range=(start, end),
                ).exists()
            )

            days = set(school_days(tenant_id, start, end))
            came = {
                r["date"] for r in mine
                if r["date"] in days
                and r["session"] == AttendanceSession.MORNING
                and r["status"] in self.PRESENT_STATUSES
            }
            # Afternoon present on a day the class took no morning register:
            # the pupil was in school, the register just wasn't taken.
            afternoon_only = {
                (r["date"], r["section_id"]) for r in mine
                if r["date"] in days and r["date"] not in came
                and r["session"] == AttendanceSession.AFTERNOON
                and r["status"] in self.PRESENT_STATUSES
            }
            if afternoon_only:
                mornings_taken = set(
                    Attendance.objects.filter(
                        tenant_id=tenant_id, session=AttendanceSession.MORNING,
                        date__in={d for d, _ in afternoon_only},
                        section_id__in={sec for _, sec in afternoon_only},
                    ).values_list("date", "section_id").distinct()
                )
                came |= {d for d, sec in afternoon_only - mornings_taken}
            times_present_in = len(came)
            times_present_out = 0
            if per_day == 2:
                left_early = {
                    r["date"] for r in mine
                    if r["session"] == AttendanceSession.AFTERNOON
                    and r["status"] in self.LEFT_EARLY_STATUSES
                }
                # The last gate tap of each day: an exit before dismissal.
                last_tap = {}
                for tap in (
                    GateScan.objects.filter(
                        tenant_id=tenant_id, student=student, is_duplicate=False,
                        attendance__date__in=came,
                    ).order_by("scanned_at").values("attendance__date", "direction", "scanned_at")
                ):
                    last_tap[tap["attendance__date"]] = tap
                if last_tap:
                    tz = gate.tzinfo
                    left_early |= {
                        day for day, tap in last_tap.items()
                        if tap["direction"] == ScanDirection.OUT
                        and tap["scanned_at"].astimezone(tz).time() < gate.dismissal_after
                    }
                times_present_out = len(came - left_early)

            return {
                "times_opened": len(days) * per_day,
                "times_present": times_present_in + times_present_out,
                "times_present_in": times_present_in,
                "times_present_out": times_present_out,
                "uses_register": uses_register,
            }
        except Exception as e:
            logger.exception(
                f"get_attendance failed for student={student.id}, exam_session={exam_session.id}")
            return empty

    def get_student_picture(self, student):
        """Return the student's profile picture URL, or None if not set."""
        try:
            pic = getattr(student, "profile_picture", None)
            if pic:
                return str(pic)
            # Fallback: user profile
            pic = getattr(student.user, "profile_picture", None)
            if pic:
                return str(pic)
            profile = getattr(student.user, "profile", None)
            if profile:
                pic = getattr(profile, "profile_picture", None)
                if pic:
                    # An uploaded file: str() is only its stored name
                    # ("profile_pics/..."), which no report can load.
                    return pic.url
        except Exception as e:
            logger.debug(f"get_student_picture: {e}")
        return None

    # ── NEW METHOD GOES HERE ──────────────────────────────────────────

    def get_classroom_context(self, student, exam_session=None, academic_session=None):
        """
        Returns the school-configured classroom name (e.g. 'Grade 1', 'Pre School')
        for a student. Pass exam_session for term reports (scopes to that exact
        term); pass academic_session for session reports (scopes to the session,
        using the student's most recent enrollment within it, since a student
        could theoretically change classroom mid-session).
        Falls back to the standard Class name if no Classroom enrollment exists.
        """
        try:
            from classroom.models import StudentEnrollment
            qs = StudentEnrollment.objects.filter(
                student=student, is_active=True
            ).select_related("classroom__section")

            session = academic_session or (
                exam_session.academic_session if exam_session else None
            )
            if session is not None:
                qs = qs.filter(classroom__academic_session=session)
            if exam_session is not None and exam_session.term_id:
                qs = qs.filter(classroom__term=exam_session.term)

            enrollment = qs.order_by("-enrollment_date").first()
            if enrollment and enrollment.classroom:
                return {
                    "name": enrollment.classroom.name,
                    "section": enrollment.classroom.section.name if enrollment.classroom.section else "",
                }
        except Exception as e:
            logger.debug(f"get_classroom_context: {e}")
        return {"name": _student_class_name(student), "section": ""}

    def by_section(self, student, exam_session):
        """
        True when this school ranks pupils within their section for this term
        (result/ranking.py), so "number in class", positions and a subject's
        highest/lowest count only the pupil's own section.
        """
        if exam_session is None:
            return False
        return ranks_within_section(student.tenant_id, exam_session_id=exam_session.pk)

    def count_students_in_class(self, student, exam_session=None):
        """Count all active students in the same class (or section), regardless of result status."""
        try:
            from students.models import Student
            peers = Student.objects.filter(
                student_class=student.student_class,
                tenant=student.tenant,
            )
            if self.by_section(student, exam_session):
                peers = peers.filter(section_id=student.section_id)
            count = peers.count()
            return count or 0
        except Exception as e:
            logger.debug(f"count_students_in_class: {e}")
        return 0

    def compute_class_position(self, report, ResultModel, term_report_model):
        """
        Compute class position on-the-fly by ranking this student's average
        against peers in the same class/session.  Used when class_position is
        not yet stored (e.g. report is still DRAFT).
        """
        try:
            # A draft's stored position is from whenever positions were last
            # recalculated; teachers have recorded more since. Rank it live.
            if report.class_position and report.status != "DRAFT":
                return self.format_grade_suffix(report.class_position)
            avg = float(report.average_score or 0)
            if not avg:
                return ""
            better = term_report_model.objects.filter(
                exam_session=report.exam_session,
                student__student_class=report.student.student_class,
                average_score__gt=avg,
            )
            if self.by_section(report.student, report.exam_session):
                better = better.filter(student__section_id=report.student.section_id)
            better = better.count()
            return self.format_grade_suffix(better + 1)
        except Exception as e:
            logger.debug(f"compute_class_position: {e}")
            return self.format_grade_suffix(report.class_position)

    def get_show_subject_min_max(self, student):
        """Read the tenant's 'show class max/min per subject' setting."""
        try:
            tenant = getattr(student, "tenant", None)
            if tenant:
                return bool(tenant.settings.show_subject_min_max)
        except Exception as e:
            logger.debug(f"get_show_subject_min_max: {e}")
        return False

    def get_show_physical_development(self, student):
        """Read the tenant's 'show physical development section' setting."""
        try:
            tenant = getattr(student, "tenant", None)
            if tenant:
                return bool(tenant.settings.show_physical_development)
        except Exception as e:
            logger.debug(f"get_show_physical_development: {e}")
        return True

    def get_trait_sections(self, report):
        """
        AFFECTIVE DOMAIN / PSYCHOMOTOR SKILLS blocks for a term report —
        shared across all four education levels. Mirrors the exact
        resolution logic the API serializers use (get_report_trait_section),
        so the printed PDF always matches what the teacher recording
        screen and the API response show.
        """
        try:
            affective = get_report_trait_section(
                report, TraitCategory.AFFECTIVE)
        except Exception as e:
            logger.debug(f"get_trait_sections affective: {e}")
            affective = []
        try:
            psychomotor = get_report_trait_section(
                report, TraitCategory.PSYCHOMOTOR)
        except Exception as e:
            logger.debug(f"get_trait_sections psychomotor: {e}")
            psychomotor = []

        return {
            "affective_domain": affective,
            "psychomotor_skills": psychomotor,
            "has_affective_domain": bool(affective),
            "has_psychomotor_skills": bool(psychomotor),
            # Fixed 5→1 column order for the tick-grid — passed as data since
            # Django templates can't do inline arithmetic against loop values.
            "trait_rating_scale": [5, 4, 3, 2, 1],
        }

    def get_physical_development_context(self, report):
        """
        Physical development / growth-measurement block, shared by all
        four education levels — PhysicalDevelopmentFields backs every
        term report model now, not just Nursery. Visibility uses
        is_physical_development_visible() (same source of truth as the
        API and the teacher recording form), so a level only shows this
        section when the tenant has actually enabled + scoped it to that
        level (or, for Nursery, when using the DEVELOPMENTAL report style).
        """
        visible = False
        try:
            tenant_settings = getattr(report.tenant, "settings", None)
            education_level_code = getattr(
                report.student, "education_level", None)
            if tenant_settings is not None:
                visible = is_physical_development_visible(
                    tenant_settings, education_level_code
                )
        except Exception as e:
            logger.debug(f"get_physical_development_context visible: {e}")

        has_data = any([
            report.physical_development, report.health,
            report.cleanliness, report.general_conduct,
            report.physical_development_comment,
            report.height_beginning, report.height_end,
            report.weight_beginning, report.weight_end,
        ])

        return {
            "physical_development_visible": visible,
            "has_physical_development_data": visible and has_data,
            "development": {
                "physical": report.get_physical_development_display() if report.physical_development else "",
                "health": report.get_health_display() if report.health else "",
                "cleanliness": report.get_cleanliness_display() if report.cleanliness else "",
                "conduct": report.get_general_conduct_display() if report.general_conduct else "",
                "comment": report.physical_development_comment or "",
            },
            "measurements": {
                "height_beginning": report.height_beginning or "",
                "height_end": report.height_end or "",
                "weight_beginning": report.weight_beginning or "",
                "weight_end": report.weight_end or "",
            },
        }

    def get_subject_min_max_map(self, ResultModel, exam_session, student_class, student=None,
                                statuses=("APPROVED", "PUBLISHED")):
        """
        One query for the whole report: return {subject_id: (class_max, class_min)}
        across all subjects, for this exam session + class (or `student`'s
        section), among results in `statuses`. Called once per report, not
        once per subject.

        Pass the report's counted_result_statuses(), the same set the
        subject positions below rank: a draft report used to rank every
        recorded score but take MAX/MIN from approved ones only, so a pupil
        could come 1st with 80 under a MAX of 60.
        """
        try:
            rows = ResultModel.objects.filter(
                exam_session=exam_session,
                student__student_class=student_class,
                status__in=statuses,
            )
            if student is not None and self.by_section(student, exam_session):
                rows = rows.filter(student__section_id=student.section_id)
            rows = (
                rows
                .values("subject_id")
                .annotate(class_max=Max("percentage"), class_min=Min("percentage"))
            )
            return {
                row["subject_id"]: (float(row["class_max"] or 0),
                                    float(row["class_min"] or 0))
                for row in rows
            }
        except Exception as e:
            logger.debug(f"get_subject_min_max_map: {e}")
            return {}

    def get_subject_position_map(self, ResultModel, exam_session, student, student_class,
                                 statuses=("APPROVED", "PUBLISHED")):
        """
        One windowed query for the whole report: return {subject_id: position}
        for this student's subjects — ranked against the class (or section)
        per subject using a single DENSE_RANK() window function (matching the
        tie-handling convention used by bulk_recalculate_positions elsewhere
        in this codebase), instead of running one COUNT() query per subject.

        Ranked among results in `statuses`, the same set MAX/MIN use. It no
        longer prefers the stored subject_position: that is only refreshed
        when results are approved, so while teachers kept recording it went
        stale and disagreed with the MAX/MIN printed beside it.
        """
        try:
            peers = ResultModel.objects.filter(
                exam_session=exam_session,
                student__student_class=student_class,
                status__in=statuses,
            )
            if self.by_section(student, exam_session):
                peers = peers.filter(student__section_id=student.section_id)
            # This student's rows are picked out in Python, after ranking.
            # .filter(student=student) on the annotated queryset becomes a
            # WHERE, which SQL applies before the window: every subject was
            # then ranked among this one pupil's row, and a draft result
            # printed "1st" whatever the class scored.
            ranked = (
                peers
                .annotate(
                    computed_rank=Window(
                        expression=DenseRank(),
                        partition_by=[F("subject_id")],
                        order_by=F("percentage").desc(),
                    )
                )
                .values("student_id", "subject_id", "computed_rank")
            )
            return {
                row["subject_id"]: row["computed_rank"]
                for row in ranked
                if row["student_id"] == student.pk
            }
        except Exception as e:
            logger.debug(f"get_subject_position_map: {e}")
            return {}

    def build_grade_scale(self, subject_results):
        """Return admin-configured grade scale from the grading system on subject results."""
        try:
            for sr in subject_results:
                gs = getattr(sr, "grading_system", None)
                if gs:
                    return [
                        {
                            "grade": g.grade,
                            "min": int(g.min_score),
                            "max": int(g.max_score),
                            "remark": getattr(g, "remark", ""),
                        }
                        for g in gs.grades.all().order_by("-min_score")
                    ]
        except Exception as e:
            logger.debug(f"build_grade_scale: {e}")
        return []

    def subject_remark(self, result, typed):
        """
        The remark printed beside a subject.

        The school chooses per level (TenantSettings.<level>_subject_remark_from_grade):
        the remark its grading scale gives the subject's grade (A+ -> Distinction),
        or the remark saved on the result (`typed`). The grade is matched by the
        letter printed beside it, then by score; a grade with no remark falls back
        to `typed`, so a row is never left blank because the scale is incomplete.
        """
        if not self._remark_from_grade(result.tenant_id):
            return typed
        gs_id = getattr(result, "grading_system_id", None)
        if not gs_id:
            return typed
        if gs_id not in self._grade_cache:
            self._grade_cache[gs_id] = list(
                Grade.objects.filter(grading_system_id=gs_id).order_by("-min_score")
                .values("grade", "min_score", "remark"))
        grades = self._grade_cache[gs_id]
        letter = (getattr(result, "grade", "") or "").strip()
        row = next((g for g in grades if letter and g["grade"] == letter), None)
        if row is None:
            score = getattr(result, "percentage", None)
            if score is None:
                score = getattr(result, "total_score", None)
            if score is not None:
                row = next((g for g in grades if g["min_score"] <= score), None)
        return (row and (row["remark"] or "").strip()) or typed

    def _remark_from_grade(self, tenant_id):
        if tenant_id not in self._remark_setting:
            field = f"{(self.EDUCATION_LEVEL or '').lower()}_subject_remark_from_grade"
            self._remark_setting[tenant_id] = bool(
                TenantSettings.objects.filter(tenant_id=tenant_id)
                .values_list(field, flat=True).first())
        return self._remark_setting[tenant_id]

    def compute_overall_grade(self, subject_results, average_score, fallback=""):
        """
        Derive the overall grade from the school's configured GradingSystem,
        using the same min/max score bands each subject grade is looked up
        against — instead of trusting a separately stored overall_grade
        value that can drift out of sync with the school's grading scale
        (e.g. a report showing "A" for a 76% average when the school's own
        scale puts 76% in a different band).

        Mirrors the lookup NurseryReportGenerator._overall_grade() already
        does for Nursery. Samples the grading_system from the first subject
        result that has one (all subjects on a report normally share the
        same grading system), then finds the band containing average_score.

        Falls back to `fallback` (typically the stored report.overall_grade)
        if no grading system / matching band can be resolved, so a report
        is never left with a blank grade.

        Matches the highest band whose min_score qualifies, rather than
        requiring min_score <= average_score <= max_score. Bands are
        entered as whole-number ranges (70-79, 80-89, ...) but averages
        are decimals — an exact-range match leaves gaps a decimal average
        can fall into (79.7 matches neither 70-79 nor 80-89), causing a
        silent fallback and the wrong letter grade.
        """
        try:
            first = next(
                (r for r in subject_results if r.grading_system_id), None)
            gs = first.grading_system if first else None
            if gs:
                grade_obj = (
                    gs.grades.filter(min_score__lte=average_score)
                    .order_by("-min_score")
                    .first()
                )
                if grade_obj:
                    return grade_obj.grade
        except Exception as e:
            logger.debug(f"compute_overall_grade: {e}")
        return fallback

    def format_grade_suffix(self, position):
        if not position:
            return ""
        pos = int(position)
        suffix = {1: "st", 2: "nd", 3: "rd"}.get(
            pos % 10 if not (10 <= pos % 100 <= 20) else 0, "th"
        )
        return f"{pos}{suffix}"

    def resolve_attendance(self, student, exam_session, manual_opened, manual_present):
        """
        Times opened / present / absent for the report, both from one source.

        From the school calendar and register when the pupil or their class
        has any mark this term (see get_attendance). Otherwise from the
        figures the teacher typed on the report. Mixing them printed a count
        of sessions opened (e.g. 130) against days present typed by hand
        (e.g. 60), so the pupil looked absent half the term.
        """
        data = self.get_attendance(student, exam_session)
        if data["uses_register"]:
            opened, present = data["times_opened"], data["times_present"]
        elif manual_opened or manual_present:
            opened, present = manual_opened or 0, manual_present or 0
        else:
            opened, present = 0, 0
        return {
            "times_opened": opened,
            "times_present": present,
            "times_present_in": data["times_present_in"],
            "times_present_out": data["times_present_out"],
            "times_absent": self.compute_times_absent(opened, present),
        }

    def compute_times_absent(self, times_opened, times_present):
        """
        Days absent = times_opened minus days present.
        Floored at 0 as a guard against data inconsistencies (e.g. more
        present records than school days, which shouldn't happen but
        shouldn't render as a negative number if it does).
        """
        return max((times_opened or 0) - (times_present or 0), 0)

    def sanitize_filename(self, filename):
        s = re.sub(r"[^\w\s.-]", "", filename).strip().replace(" ", "_")
        return re.sub(r"_+", "_", s)

    def generate_pdf(self, html_string, filename):
        if not WEASYPRINT_AVAILABLE:
            return JsonResponse(
                {"error": "PDF generation unavailable (WeasyPrint not installed)"},
                status=503,
            )
        try:
            base_url = (
                self.request.build_absolute_uri("/")
                if self.request
                else getattr(settings, "WEASYPRINT_BASEURL", "")
            )
            from .report_fit import render_fitted

            html_string = recolor(html_string, getattr(self, "_report_colors", None))
            pdf = render_fitted(html_string, base_url=base_url)
            response = HttpResponse(pdf, content_type="application/pdf")
            response["Content-Disposition"] = f'attachment; filename="{filename}"'
            return response
        except Exception as e:
            logger.error(f"Error generating PDF: {e}", exc_info=True)
            return JsonResponse(
                {"error": "Failed to generate PDF", "detail": str(e)}, status=500
            )

    def _build_session_context(self, report, report_type_label):
        """
        Shared context builder for Junior Secondary, Primary, and Nursery
        session reports. All three have the same BaseSessionReport shape.

        The 'stream' field is intentionally absent — only Senior Secondary
        session reports have a stream FK.
        """
        term_totals = report.term_totals or []
        classroom_info = self.get_classroom_context(
            report.student, academic_session=report.academic_session
        )
        return {
            "report_type": "SESSION_REPORT",
            "report_type_label": report_type_label,
            "school": self.get_school_info(student=report.student),
            "student": {
                "name": report.student.full_name,
                "admission_number": report.student.registration_number or "",
                "class": classroom_info["name"],
                "section": classroom_info["section"],
                "age": self.calculate_student_age(
                    getattr(report.student, "date_of_birth", None)
                ),
            },
            "session": {
                "name": report.academic_session.name,
                "year": report.academic_session.start_date.year,
                "start_date": report.academic_session.start_date.strftime(_DATE_FORMAT),
                "end_date": (
                    report.academic_session.end_date.strftime(_DATE_FORMAT)
                    if report.academic_session.end_date
                    else "In Progress"
                ),
            },
            # Each entry: {term_name, term_order, total_score,
            #               average_score, class_position}
            "term_totals": term_totals,
            "summary": {
                "overall_total": float(report.overall_total or 0),
                "overall_average": float(report.overall_average or 0),
                "overall_grade": report.overall_grade or "",
                "overall_position": self.format_grade_suffix(report.overall_position),
                "total_students": report.total_students or 0,
                "terms_completed": len(term_totals),
            },
            "remarks": {
                "class_teacher": report.class_teacher_remark or "",
                "head_teacher": report.head_teacher_remark or "",
            },
            "signatures": self.get_signatures(report),
            "generated_date": datetime.now().strftime(_DATE_FORMAT),
        }


# ============================================================
# SENIOR SECONDARY
# ============================================================


class SeniorSecondaryReportGenerator(ReportGenerator):
    EDUCATION_LEVEL = "SENIOR_SECONDARY"

    def generate_term_report(self, report_id):
        try:
            report = (
                SeniorSecondaryTermReport.objects.select_related(
                    "student",
                    "student__user",
                    "exam_session",
                    "exam_session__academic_session",
                    "exam_session__term",
                    "stream",
                )
                .prefetch_related(
                    "subject_results__subject",
                    "subject_results__grading_system",
                    "subject_results__component_scores__component",
                )
                .get(id=report_id)
            )
        except SeniorSecondaryTermReport.DoesNotExist:
            return JsonResponse({"error": f"Report {report_id} not found"}, status=404)
        except Exception as e:
            logger.error(
                f"Error fetching report {report_id}: {e}", exc_info=True)
            return JsonResponse({"error": str(e)}, status=500)

        try:
            subject_results = (
                report.subject_results.all()
                .select_related("subject", "grading_system")
                .prefetch_related("component_scores__component")
                .order_by("subject__name")
            )

            # Refresh metrics if stale (total/average/grade all zero)
            if report.status == "DRAFT" or not float(report.average_score or 0):
                report.calculate_metrics()
                report.refresh_from_db()

            subjects_data = []
            min_max_map = self.get_subject_min_max_map(
                SeniorSecondaryResult, report.exam_session, report.student.student_class, report.student,
                statuses=report.counted_result_statuses(),
            )
            position_map = self.get_subject_position_map(
                SeniorSecondaryResult, report.exam_session, report.student, report.student.student_class,
                statuses=report.counted_result_statuses(),
            )
            for result in subject_results:
                component_breakdown = _build_component_breakdown(result)
                ca_components = [c for c in component_breakdown if c["is_ca"]]
                exam_components = [
                    c for c in component_breakdown if not c["is_ca"]]
                class_max, class_min = min_max_map.get(
                    result.subject_id, (0.0, 0.0))
                subjects_data.append(
                    {
                        "name": result.subject.name,
                        "code": result.subject.code,
                        "components": component_breakdown,
                        "ca_components": ca_components,
                        "exam_components": exam_components,
                        "visible_ca_components":   [c for c in ca_components if c["show_in_report"]],
                        "visible_exam_components": [c for c in exam_components if c["show_in_report"]],
                        "ca_total": sum(c["score"] for c in ca_components),
                        "total": sum(c["score"] for c in component_breakdown),
                        "percentage": float(result.percentage or 0),
                        "grade": result.grade or "",
                        "position": self.format_grade_suffix(position_map.get(result.subject_id)),
                        "remark": self.subject_remark(result, result.teacher_remark or ""),
                        "is_passed": result.is_passed,
                        "class_max": class_max,
                        "class_min": class_min,
                    }
                )

            attendance = self.resolve_attendance(
                report.student, report.exam_session,
                report.times_opened, report.times_present)

            total_students = self.count_students_in_class(
                report.student, report.exam_session) or report.total_students or 0
            class_position = self.compute_class_position(
                report, SeniorSecondaryResult, SeniorSecondaryTermReport
            )
            classroom_info = self.get_classroom_context(
                report.student, exam_session=report.exam_session
            )
            context = {
                "report_type": "TERM_REPORT",
                "school": self.get_school_info(student=report.student),
                "student": {
                    "name": report.student.full_name,
                    "admission_number": report.student.registration_number or "",
                    "class": classroom_info["name"],
                    "stream": report.stream.name if report.stream else "",
                    "section": classroom_info["section"],
                },
                "term": {
                    "name": (
                        report.exam_session.term.name
                        if report.exam_session.term
                        else ""
                    ),
                    "session": report.exam_session.academic_session.name,
                    "year": report.exam_session.academic_session.start_date.year,
                },
                "subjects": subjects_data,
                "summary": {
                    "total_subjects": len(subjects_data),
                    "total_score": float(report.total_score or 0),
                    "average": float(report.average_score or 0),
                    "grade": self.compute_overall_grade(
                        subject_results, float(report.average_score or 0),
                        fallback=report.overall_grade or "",
                    ),
                    "position": class_position,
                    "total_students": total_students,
                },
                "grade_scale": self.build_grade_scale(subject_results),
                "show_subject_min_max": self.get_show_subject_min_max(report.student),
                "grade_summary": self._grade_summary(subject_results),
                "attendance": attendance,
                "next_term_begins": self.get_next_term_begins(report),
                "remarks": {
                    "class_teacher": report.class_teacher_remark or "",
                    "head_teacher": report.head_teacher_remark or "",
                },
                "signatures": self.get_signatures(report),
                "generated_date": datetime.now().strftime(_DATE_FORMAT),
                **self.get_trait_sections(report),
                **self.get_physical_development_context(report),
            }

            html = render_to_string(self.get_template("term"), context)
            filename = self.sanitize_filename(
                f"{report.student.registration_number or report.student.user.username}"
                f"_term_report.pdf"
            )
            return self.generate_pdf(html, filename)

        except Exception as e:
            logger.error(
                f"Error generating SSS term report: {e}", exc_info=True)
            return JsonResponse({"error": str(e)}, status=500)

    def generate_session_report(self, report_id):
        """
        Session reports are built from the term_totals JSONField on
        SeniorSecondarySessionReport (populated by compute_from_term_reports()).
        """
        try:
            report = SeniorSecondarySessionReport.objects.select_related(
                "student", "student__user", "academic_session", "stream"
            ).get(id=report_id)
        except SeniorSecondarySessionReport.DoesNotExist:
            return JsonResponse(
                {"error": f"Session report {report_id} not found"}, status=404
            )
        except Exception as e:
            logger.error(
                f"Error fetching session report {report_id}: {e}", exc_info=True
            )
            return JsonResponse({"error": str(e)}, status=500)

        try:
            term_totals = report.term_totals or []
            classroom_info = self.get_classroom_context(
                report.student, academic_session=report.academic_session
            )
            context = {
                "report_type": "SESSION_REPORT",
                "school": self.get_school_info(student=report.student),
                "student": {
                    "name": report.student.full_name,
                    "admission_number": report.student.registration_number or "",
                    "class": classroom_info["name"],
                    "section": classroom_info["section"],
                    "stream": report.stream.name if report.stream else "",
                },
                "session": {
                    "name": report.academic_session.name,
                    "year": report.academic_session.start_date.year,
                    "start_date": report.academic_session.start_date.strftime(
                        _DATE_FORMAT
                    ),
                    "end_date": (
                        report.academic_session.end_date.strftime(_DATE_FORMAT)
                        if report.academic_session.end_date
                        else "In Progress"
                    ),
                },
                "term_totals": term_totals,
                "summary": {
                    "overall_total": float(report.overall_total or 0),
                    "overall_average": float(report.overall_average or 0),
                    "overall_grade": report.overall_grade or "",
                    "overall_position": self.format_grade_suffix(
                        report.overall_position
                    ),
                    "total_students": report.total_students or 0,
                    "terms_completed": len(term_totals),
                },
                "remarks": {
                    "class_teacher": report.class_teacher_remark or "",
                    "head_teacher": report.head_teacher_remark or "",
                },
                "signatures": self.get_signatures(report),
                "generated_date": datetime.now().strftime(_DATE_FORMAT),
            }

            html = render_to_string(self.get_template("session"), context)
            filename = self.sanitize_filename(
                f"{report.student.registration_number or report.student.user.username}"
                f"_session_report.pdf"
            )
            return self.generate_pdf(html, filename)

        except Exception as e:
            logger.error(
                f"Error generating SSS session report: {e}", exc_info=True)
            return JsonResponse({"error": str(e)}, status=500)

    def _grade_summary(self, subject_results):
        counts = {}
        for r in subject_results:
            g = r.grade or "N/A"
            counts[g] = counts.get(g, 0) + 1
        return [{"grade": k, "count": v} for k, v in sorted(counts.items())]


# ============================================================
# JUNIOR SECONDARY
# ============================================================


class JuniorSecondaryReportGenerator(ReportGenerator):
    EDUCATION_LEVEL = "JUNIOR_SECONDARY"

    def generate_term_report(self, report_id):
        try:
            report = (
                JuniorSecondaryTermReport.objects.select_related(
                    "student",
                    "student__user",
                    "exam_session",
                    "exam_session__academic_session",
                    "exam_session__term",
                )
                .prefetch_related(
                    "subject_results__subject",
                    "subject_results__grading_system",
                    "subject_results__component_scores__component",
                )
                .get(id=report_id)
            )
        except JuniorSecondaryTermReport.DoesNotExist:
            return JsonResponse({"error": f"Report {report_id} not found"}, status=404)
        except Exception as e:
            logger.error(
                f"Error fetching JSS report {report_id}: {e}", exc_info=True)
            return JsonResponse({"error": str(e)}, status=500)

        try:
            subject_results = (
                report.subject_results.all()
                .select_related("subject", "grading_system")
                .prefetch_related("component_scores__component", "grading_system__grades")
                .order_by("subject__name")
            )

            # Refresh metrics if stale
            if report.status == "DRAFT" or not float(report.average_score or 0):
                report.calculate_metrics()
                report.refresh_from_db()

            subjects_data = []
            min_max_map = self.get_subject_min_max_map(
                JuniorSecondaryResult, report.exam_session, report.student.student_class, report.student,
                statuses=report.counted_result_statuses(),
            )
            position_map = self.get_subject_position_map(
                JuniorSecondaryResult, report.exam_session, report.student, report.student.student_class,
                statuses=report.counted_result_statuses(),
            )
            for result in subject_results:
                component_breakdown = _build_component_breakdown(result)
                ca_components = [c for c in component_breakdown if c["is_ca"]]
                exam_components = [
                    c for c in component_breakdown if not c["is_ca"]]
                class_max, class_min = min_max_map.get(
                    result.subject_id, (0.0, 0.0))
                subjects_data.append(
                    {
                        "name": result.subject.name,
                        "code": result.subject.code,
                        "components": component_breakdown,
                        "ca_components": ca_components,
                        "exam_components": exam_components,
                        "visible_ca_components":   [c for c in ca_components if c["show_in_report"]],
                        "visible_exam_components": [c for c in exam_components if c["show_in_report"]],
                        "ca_total": sum(c["score"] for c in ca_components),
                        "total": sum(c["score"] for c in component_breakdown),
                        "percentage": float(result.percentage or 0),
                        "grade": result.grade or "",
                        "position": self.format_grade_suffix(position_map.get(result.subject_id)),
                        "remark": self.subject_remark(result, result.teacher_remark or ""),
                        "is_passed": result.is_passed,
                        "class_max": class_max,
                        "class_min": class_min,
                    }
                )

            attendance = self.resolve_attendance(
                report.student, report.exam_session,
                report.times_opened, report.times_present)

            total_students = self.count_students_in_class(
                report.student, report.exam_session) or report.total_students or 0
            class_position = self.compute_class_position(
                report, JuniorSecondaryResult, JuniorSecondaryTermReport
            )
            classroom_info = self.get_classroom_context(
                report.student, exam_session=report.exam_session
            )
            context = {
                "report_type": "TERM_REPORT",
                "school": self.get_school_info(student=report.student),
                "student": {
                    "name": report.student.full_name,
                    "admission_number": report.student.registration_number or "",
                    "class": classroom_info["name"],
                    "section": classroom_info["section"],
                    "age": self.calculate_student_age(
                        getattr(report.student, "date_of_birth", None)
                    ),
                    "class_age": self.get_class_average_age(
                        report.student, report.exam_session
                    ),
                    "picture": self.get_student_picture(report.student),
                },
                "term": {
                    "name": (
                        report.exam_session.term.name
                        if report.exam_session.term
                        else ""
                    ),
                    "session": report.exam_session.academic_session.name,
                    "year": report.exam_session.academic_session.start_date.year,
                },
                "subjects": subjects_data,
                "summary": {
                    "total_subjects": len(subjects_data),
                    "total_score": float(report.total_score or 0),
                    "average": float(report.average_score or 0),
                    "grade": self.compute_overall_grade(
                        subject_results, float(report.average_score or 0),
                        fallback=report.overall_grade or "",
                    ),
                    "position": class_position,
                    "total_students": total_students,
                },
                "grade_scale": self.build_grade_scale(subject_results),
                "show_subject_min_max": self.get_show_subject_min_max(report.student),
                "attendance": attendance,
                "next_term_begins": self.get_next_term_begins(report),
                "remarks": {
                    "class_teacher": report.class_teacher_remark or "",
                    "head_teacher": report.head_teacher_remark or "",
                },
                "signatures": self.get_signatures(report),
                "generated_date": datetime.now().strftime(_DATE_FORMAT),
                **self.get_trait_sections(report),
                **self.get_physical_development_context(report),
            }

            html = render_to_string(self.get_template("term"), context)
            filename = self.sanitize_filename(
                f"{report.student.registration_number or report.student.user.username}"
                f"_term_report.pdf"
            )
            return self.generate_pdf(html, filename)

        except Exception as e:
            logger.error(
                f"Error generating JSS term report: {e}", exc_info=True)
            return JsonResponse({"error": str(e)}, status=500)

    def generate_session_report(self, report_id):
        """
        Build a JSS session report PDF from the term_totals JSONField.
        No stream field — JSS session reports aggregate across all terms only.
        """
        try:
            report = JuniorSecondarySessionReport.objects.select_related(
                "student", "student__user", "academic_session"
            ).get(id=report_id)
        except JuniorSecondarySessionReport.DoesNotExist:
            return JsonResponse(
                {"error": f"Session report {report_id} not found"}, status=404
            )
        except Exception as e:
            logger.error(
                f"Error fetching JSS session report {report_id}: {e}", exc_info=True
            )
            return JsonResponse({"error": str(e)}, status=500)

        try:
            context = self._build_session_context(report, "Junior Secondary")
            html = render_to_string(self.get_template("session"), context)
            filename = self.sanitize_filename(
                f"{report.student.registration_number or report.student.user.username}"
                f"_session_report.pdf"
            )
            return self.generate_pdf(html, filename)
        except Exception as e:
            logger.error(
                f"Error generating JSS session report: {e}", exc_info=True)
            return JsonResponse({"error": str(e)}, status=500)


# ============================================================
# PRIMARY
# ============================================================


class PrimaryReportGenerator(ReportGenerator):
    EDUCATION_LEVEL = "PRIMARY"

    def _total_students_in_class(self, student, exam_session):
        # Primary: count all active students in the class (regardless of result status)
        total = self.count_students_in_class(student, exam_session)
        if total:
            return total
        # Fallback: count from approved results
        try:
            return (
                PrimaryResult.objects.filter(
                    exam_session=exam_session,
                    student__student_class=student.student_class,
                    status__in=("APPROVED", "PUBLISHED"),
                )
                .values("student")
                .distinct()
                .count()
            )
        except Exception as e:
            logger.error(f"Error counting students in class: {e}")
            return 0

    def generate_term_report(self, report_id):
        try:
            report = (
                PrimaryTermReport.objects.select_related(
                    "student",
                    "student__user",
                    "exam_session",
                    "exam_session__academic_session",
                    "exam_session__term",
                )
                .prefetch_related(
                    "subject_results__subject",
                    "subject_results__grading_system",
                    "subject_results__component_scores__component",
                )
                .get(id=report_id)
            )
        except PrimaryTermReport.DoesNotExist:
            return JsonResponse({"error": f"Report {report_id} not found"}, status=404)
        except Exception as e:
            logger.error(
                f"Error fetching primary report {report_id}: {e}", exc_info=True
            )
            return JsonResponse({"error": str(e)}, status=500)

        try:
            subject_results = (
                report.subject_results.all()
                .select_related("subject", "grading_system")
                .prefetch_related("component_scores__component", "grading_system__grades")
                .order_by("subject__name")
            )

            # Refresh metrics if stale
            if report.status == "DRAFT" or not float(report.average_score or 0):
                report.calculate_metrics()
                report.refresh_from_db()

            subjects_data = []
            min_max_map = self.get_subject_min_max_map(
                PrimaryResult, report.exam_session, report.student.student_class, report.student,
                statuses=report.counted_result_statuses(),
            )
            position_map = self.get_subject_position_map(
                PrimaryResult, report.exam_session, report.student, report.student.student_class,
                statuses=report.counted_result_statuses(),
            )
            for result in subject_results:
                component_breakdown = _build_component_breakdown(result)
                ca_components = [c for c in component_breakdown if c["is_ca"]]
                exam_components = [
                    c for c in component_breakdown if not c["is_ca"]]
                class_max, class_min = min_max_map.get(
                    result.subject_id, (0.0, 0.0))
                subjects_data.append(
                    {
                        "name": result.subject.name,
                        "code": result.subject.code,
                        "components": component_breakdown,
                        "ca_components": ca_components,
                        "exam_components": exam_components,
                        "visible_ca_components":   [c for c in ca_components if c["show_in_report"]],
                        "visible_exam_components": [c for c in exam_components if c["show_in_report"]],
                        "ca_total": sum(c["score"] for c in ca_components),
                        "total": sum(c["score"] for c in component_breakdown),
                        "percentage": float(result.percentage or 0),
                        "grade": result.grade or "",
                        "position": self.format_grade_suffix(position_map.get(result.subject_id)),
                        "remark": self.subject_remark(result, result.teacher_remark or ""),
                        "is_passed": result.is_passed,
                        "class_max": class_max,
                        "class_min": class_min,
                    }
                )

            total_students = self._total_students_in_class(
                report.student, report.exam_session
            )

            attendance = self.resolve_attendance(
                report.student, report.exam_session,
                report.times_opened, report.times_present)

            class_position = self.compute_class_position(
                report, PrimaryResult, PrimaryTermReport
            )
            classroom_info = self.get_classroom_context(
                report.student, exam_session=report.exam_session
            )
            context = {
                "report_type": "TERM_REPORT",
                "school": self.get_school_info(student=report.student),
                "student": {
                    "name": report.student.full_name,
                    "admission_number": report.student.registration_number or "",
                    "class": classroom_info["name"],
                    "section": classroom_info["section"],
                    "age": self.calculate_student_age(
                        getattr(report.student, "date_of_birth", None)
                    ),
                    "class_age": self.get_class_average_age(
                        report.student, report.exam_session
                    ),
                    "picture": self.get_student_picture(report.student),
                },
                "term": {
                    "name": (
                        report.exam_session.term.name
                        if report.exam_session.term
                        else ""
                    ),
                    "session": report.exam_session.academic_session.name,
                    "year": report.exam_session.academic_session.start_date.year,
                },
                "subjects": subjects_data,
                "summary": {
                    "total_subjects": len(subjects_data),
                    "total_score": float(report.total_score or 0),
                    "average": float(report.average_score or 0),
                    "grade": self.compute_overall_grade(
                        subject_results, float(report.average_score or 0),
                        fallback=report.overall_grade or "",
                    ),
                    "position": class_position,
                    "total_students": total_students,
                },
                "show_subject_min_max": self.get_show_subject_min_max(report.student),
                "grade_scale": self.build_grade_scale(subject_results),
                "attendance": attendance,
                "next_term_begins": self.get_next_term_begins(report),
                "remarks": {
                    "class_teacher": report.class_teacher_remark or "",
                    "head_teacher": report.head_teacher_remark or "",
                },
                "signatures": self.get_signatures(report),
                "generated_date": datetime.now().strftime(_DATE_FORMAT),
                **self.get_trait_sections(report),
                **self.get_physical_development_context(report),
            }

            html = render_to_string(self.get_template("term"), context)
            filename = self.sanitize_filename(
                f"{report.student.registration_number or report.student.user.username}"
                f"_term_report.pdf"
            )
            return self.generate_pdf(html, filename)

        except Exception as e:
            logger.error(
                f"Error generating primary term report: {e}", exc_info=True)
            return JsonResponse({"error": str(e)}, status=500)

    def generate_session_report(self, report_id):
        """
        Build a Primary session report PDF from the term_totals JSONField.
        No stream field — Primary session reports aggregate across terms only.
        """
        try:
            report = PrimarySessionReport.objects.select_related(
                "student", "student__user", "academic_session"
            ).get(id=report_id)
        except PrimarySessionReport.DoesNotExist:
            return JsonResponse(
                {"error": f"Session report {report_id} not found"}, status=404
            )
        except Exception as e:
            logger.error(
                f"Error fetching primary session report {report_id}: {e}",
                exc_info=True,
            )
            return JsonResponse({"error": str(e)}, status=500)

        try:
            context = self._build_session_context(report, "Primary")
            html = render_to_string(self.get_template("session"), context)
            filename = self.sanitize_filename(
                f"{report.student.registration_number or report.student.user.username}"
                f"_session_report.pdf"
            )
            return self.generate_pdf(html, filename)
        except Exception as e:
            logger.error(
                f"Error generating primary session report: {e}", exc_info=True)
            return JsonResponse({"error": str(e)}, status=500)


# ============================================================
# NURSERY  (reads mark_obtained / max_marks_obtainable directly)
# ============================================================


class NurseryReportGenerator(ReportGenerator):
    EDUCATION_LEVEL = "NURSERY"

    def _get_report_style(self, report):
        """Read the tenant's chosen nursery report style. Defaults to
        DEVELOPMENTAL if settings are missing, matching the model default."""
        try:
            tenant = report.student.tenant
            return tenant.settings.nursery_report_style
        except Exception:
            return "DEVELOPMENTAL"

    def get_template(self, report_type="term", style="DEVELOPMENTAL"):
        if report_type == "term" and style == "STANDARD":
            return "results/nursery_standard_term_report.html"
        key = (self.EDUCATION_LEVEL, report_type)
        template = TEMPLATE_MAPPING.get(key)
        if not template:
            raise ValueError(
                f"No template for {self.EDUCATION_LEVEL!r} / {report_type!r}")
        return template

    def _overall_grade(self, report, pct=None):
        """
        Derive an overall grade from the report's overall_percentage.
        NurseryTermReport has no grading_system FK — grading systems live
        on NurseryResult rows. We sample the first subject result's grading
        system for the percentage→grade lookup. Falls back to "N/A".

        Matches the highest band whose min_score qualifies (see
        compute_overall_grade above for why an exact min<=pct<=max match
        leaves gaps a decimal percentage can fall into).
        """
        try:
            if pct is None:
                pct = float(report.overall_percentage or 0)
            first_result = report.subject_results.select_related(
                "grading_system__grades"
            ).first()
            if first_result and first_result.grading_system:
                gs = first_result.grading_system
                grade_obj = (
                    gs.grades.filter(min_score__lte=pct)
                    .order_by("-min_score")
                    .first()
                )
                if grade_obj:
                    return grade_obj.grade
        except Exception as e:
            logger.debug(f"_overall_grade fallback: {e}")
        return "N/A"

    def _build_standard_subjects_data(self, subject_results, exam_session, student, student_class,
                                      statuses=("APPROVED", "PUBLISHED")):
        subjects_data = []
        min_max_map = self.get_subject_min_max_map(
            NurseryResult, exam_session, student_class, student, statuses=statuses
        )
        position_map = self.get_subject_position_map(
            NurseryResult, exam_session, student, student_class, statuses=statuses
        )
        for result in subject_results:
            component_breakdown = _build_component_breakdown(result)
            ca_components = [c for c in component_breakdown if c["is_ca"]]
            exam_components = [
                c for c in component_breakdown if not c["is_ca"]]
            class_max, class_min = min_max_map.get(
                result.subject_id, (0.0, 0.0))
            subjects_data.append({
                "name": result.subject.name,
                "code": result.subject.code,
                "components": component_breakdown,
                "ca_components": ca_components,
                "exam_components": exam_components,
                "visible_ca_components":   [c for c in ca_components if c["show_in_report"]],
                "visible_exam_components": [c for c in exam_components if c["show_in_report"]],
                "ca_total": sum(c["score"] for c in ca_components),
                "total": sum(c["score"] for c in component_breakdown),
                "percentage": float(result.percentage or 0),
                "grade": result.grade or "",
                "position": self.format_grade_suffix(position_map.get(result.subject_id)),
                "remark": self.subject_remark(result, result.teacher_remark or result.academic_comment or ""),
                "is_passed": result.is_passed,
                "class_max": class_max,
                "class_min": class_min,
            })
        return subjects_data

    def _get_developmental_block(self, report):
        """PHYSICAL (development, height, weight) or TRAITS (affective, psychomotor)."""
        try:
            return report.student.tenant.settings.nursery_developmental_block or "PHYSICAL"
        except Exception:
            return "PHYSICAL"

    def _build_developmental_subjects_data(self, subject_results, exam_session, student,
                                           student_class, statuses=("APPROVED", "PUBLISHED")):
        """
        Marks obtained out of marks obtainable for each subject, with the
        class highest, the pupil's position and the teacher's remark.

        God's Treasure printed 0 out of 0 beside 94%: their scores are
        component scores (Exam 94 of 100) while mark_obtained and
        max_marks_obtainable stayed 0. The components are read first, and
        positions are worked out here rather than read from
        subject_position, which none of their 436 results had.
        """
        min_max_map = self.get_subject_min_max_map(
            NurseryResult, exam_session, student_class, student, statuses=statuses)
        position_map = self.get_subject_position_map(
            NurseryResult, exam_session, student, student_class, statuses=statuses)
        subjects_data = []
        for r in subject_results:
            components = list(r.component_scores.all())
            if components:
                obtained = sum(float(c.score or 0) for c in components)
                obtainable = sum(float(c.component.max_score or 0) for c in components)
            else:
                obtained = float(r.mark_obtained or 0)
                obtainable = float(r.max_marks_obtainable or 0)
            if not obtainable and r.total_score:
                obtained = float(r.total_score)
                gs = r.grading_system
                obtainable = float(gs.max_score) if gs and gs.max_score else 100.0
            class_max, class_min = min_max_map.get(r.subject_id, (0.0, 0.0))
            position = position_map.get(r.subject_id) or r.subject_position
            subjects_data.append({
                "name": r.subject.name,
                "max_obtainable": obtainable,
                "mark_obtained": obtained,
                "percentage": float(r.percentage or 0),
                "class_max": class_max,
                "class_min": class_min,
                "grade": r.grade or "",
                "position": self.format_grade_suffix(position) if position else "N/A",
                "remark": self.subject_remark(r, r.teacher_remark or r.academic_comment or ""),
            })
        return subjects_data

    def _compute_standard_summary(self, report, subject_results):
        """
        NurseryTermReport has no average_score/overall_grade columns
        (it uses overall_percentage). For STANDARD style we derive the
        Primary-style summary on the fly from subject_results.

        Overall grade is resolved from the same GradingSystem the subjects
        themselves use (sampled from the first subject result that has one),
        not a hardcoded scale — so it always matches the letter grades
        already printed in the subject table above it. Matches the highest
        band whose min_score qualifies rather than an exact min<=avg<=max
        range, which leaves gaps a decimal average can fall into.
        """
        from .models import _default_grade
        results = list(subject_results)
        total_score = sum(float(r.total_score or 0) for r in results)
        avg_pct = (
            sum(float(r.percentage or 0) for r in results) / len(results)
            if results else 0.0
        )

        first = next((r for r in results if r.grading_system_id), None)
        gs = first.grading_system if first else None
        if gs:
            grade_obj = (
                gs.grades.filter(min_score__lte=avg_pct)
                .order_by("-min_score")
                .first()
            )
            grade = grade_obj.grade if grade_obj else _default_grade(avg_pct)
        else:
            grade = _default_grade(avg_pct)

        return {
            "total_score": total_score,
            "average": round(avg_pct, 2),
            "grade": grade,
        }

    def generate_term_report(self, report_id):
        try:
            report = (
                NurseryTermReport.objects.select_related(
                    "student", "student__user", "student__tenant",
                    "student__tenant__settings",
                    "exam_session", "exam_session__academic_session",
                    "exam_session__term",
                )
                .prefetch_related(
                    "subject_results__subject",
                    "subject_results__grading_system__grades",
                    "subject_results__component_scores__component",
                )
                .get(id=report_id)
            )
        except NurseryTermReport.DoesNotExist:
            return JsonResponse({"error": f"Report {report_id} not found"}, status=404)
        except Exception as e:
            logger.error(
                f"Error fetching nursery report {report_id}: {e}", exc_info=True)
            return JsonResponse({"error": str(e)}, status=500)

        style = self._get_report_style(report)

        try:
            subject_results = (
                report.subject_results.all()
                .select_related("subject", "grading_system")
                .prefetch_related("component_scores__component")
                .order_by("subject__name")
            )
            classroom_info = self.get_classroom_context(
                report.student, exam_session=report.exam_session
            )
            attendance = self.resolve_attendance(
                report.student, report.exam_session,
                report.times_school_opened, report.times_student_present)

            # ── Shared context pieces (identical for both styles) ──────────
            base_context = {
                "report_type": "TERM_REPORT",
                "school": self.get_school_info(student=report.student),
                "student": {
                    "name": report.student.full_name,
                    "admission_number": report.student.registration_number or "",
                    "class": classroom_info["name"],
                    "section": classroom_info["section"],
                    "age": self.calculate_student_age(
                        getattr(report.student, "date_of_birth", None)
                    ),
                    "class_age": self.get_class_average_age(
                        report.student, report.exam_session
                    ),
                    "picture": self.get_student_picture(report.student),
                },
                "term": {
                    "name": report.exam_session.term.name if report.exam_session.term else "",
                    "session": report.exam_session.academic_session.name,
                    "year": report.exam_session.academic_session.start_date.year,
                },
                "next_term_begins": self.get_next_term_begins(report),
                "remarks": {
                    "class_teacher": report.class_teacher_remark or "",
                    "head_teacher": report.head_teacher_remark or "",
                },
                "signatures": self.get_signatures(report),
                "generated_date": datetime.now().strftime(_DATE_FORMAT),
                # Physical development — shown only when at least one field
                # was actually filled in, regardless of report style.
                **self.get_physical_development_context(report),
                **self.get_trait_sections(report),
            }

            if style == "STANDARD":
                subjects_data = self._build_standard_subjects_data(
                    subject_results, report.exam_session, report.student, report.student.student_class,
                    statuses=report.counted_result_statuses(),
                )
                summary_calc = self._compute_standard_summary(
                    report, subject_results)
                total_students = self.count_students_in_class(
                    report.student, report.exam_session) or 0

                context = {
                    **base_context,
                    "subjects": subjects_data,
                    "summary": {
                        "total_subjects": len(subjects_data),
                        "total_score": summary_calc["total_score"],
                        "average": summary_calc["average"],
                        "grade": summary_calc["grade"],
                        "position": self.format_grade_suffix(report.class_position),
                        "total_students": report.total_students_in_class or total_students,
                    },
                    "show_subject_min_max": self.get_show_subject_min_max(report.student),
                    "grade_scale": self.build_grade_scale(subject_results),
                    "attendance": attendance,
                }
                template = self.get_template("term", style="STANDARD")
            else:
                subjects_data = self._build_developmental_subjects_data(
                    subject_results, report.exam_session, report.student,
                    report.student.student_class,
                    statuses=report.counted_result_statuses(),
                )
                obtained = sum(sd["mark_obtained"] for sd in subjects_data)
                obtainable = sum(sd["max_obtainable"] for sd in subjects_data)
                overall = (obtained / obtainable * 100) if obtainable else 0
                total_students = self.count_students_in_class(
                    report.student, report.exam_session) or 0

                context = {
                    **base_context,
                    "subjects": subjects_data,
                    "summary": {
                        "total_subjects": len(subjects_data),
                        "total_max_marks": obtainable,
                        "total_marks_obtained": obtained,
                        "overall_percentage": overall,
                        "grade": self._overall_grade(report, overall),
                        "position": self.format_grade_suffix(report.class_position),
                        "total_students": report.total_students_in_class or total_students,
                    },
                    "attendance": attendance,
                    "developmental_block": self._get_developmental_block(report),
                }
                template = self.get_template("term", style="DEVELOPMENTAL")

            html = render_to_string(template, context)
            filename = self.sanitize_filename(
                f"{report.student.registration_number or report.student.user.username}"
                f"_term_report.pdf"
            )
            return self.generate_pdf(html, filename)

        except Exception as e:
            logger.error(
                f"Error generating nursery term report: {e}", exc_info=True)
            return JsonResponse({"error": str(e)}, status=500)

    def generate_session_report(self, report_id):
        """
        Build a Nursery session report PDF from the term_totals JSONField.

        Nursery session reports carry the same BaseSessionReport shape as
        the other levels. In addition, the context includes the student's
        age — useful for nursery-level reports that typically display
        developmental information even at the session level.
        """
        try:
            report = NurserySessionReport.objects.select_related(
                "student", "student__user", "academic_session"
            ).get(id=report_id)
        except NurserySessionReport.DoesNotExist:
            return JsonResponse(
                {"error": f"Session report {report_id} not found"}, status=404
            )
        except Exception as e:
            logger.error(
                f"Error fetching nursery session report {report_id}: {e}",
                exc_info=True,
            )
            return JsonResponse({"error": str(e)}, status=500)

        try:
            context = self._build_session_context(report, "Nursery")
            html = render_to_string(self.get_template("session"), context)
            filename = self.sanitize_filename(
                f"{report.student.registration_number or report.student.user.username}"
                f"_session_report.pdf"
            )
            return self.generate_pdf(html, filename)
        except Exception as e:
            logger.error(
                f"Error generating nursery session report: {e}", exc_info=True)
            return JsonResponse({"error": str(e)}, status=500)


# ============================================================
# FACTORY
# ============================================================

_GENERATORS = {
    "SENIOR_SECONDARY": SeniorSecondaryReportGenerator,
    "JUNIOR_SECONDARY": JuniorSecondaryReportGenerator,
    "PRIMARY": PrimaryReportGenerator,
    "NURSERY": NurseryReportGenerator,
}


def get_report_generator(education_level, request=None):
    cls = _GENERATORS.get(education_level)
    if not cls:
        raise ValueError(f"Invalid education level: {education_level!r}")
    return cls(request)