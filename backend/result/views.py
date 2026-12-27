# result/views.py


import csv
import io
import json
import logging
from decimal import Decimal

import cloudinary.uploader
from django.apps import apps
from django.db import transaction
from django.db.models import (
    Avg, Count, DecimalField, ExpressionWrapper, Max, Min, Prefetch, Q, Sum, Value,
)
from django.db.models.functions import NullIf
from django.http import HttpResponse
from django.utils import timezone
from django_filters.rest_framework import DjangoFilterBackend
from rest_framework import filters, serializers, status, viewsets
from rest_framework.decorators import action
from rest_framework.pagination import PageNumberPagination
from rest_framework.parsers import FormParser, MultiPartParser
from rest_framework.response import Response
from rest_framework.views import APIView
from django.shortcuts import get_object_or_404
from django.core.exceptions import PermissionDenied, ValidationError
from academics.models import AcademicSession, EducationLevel, Term
from classroom.models import Class as StudentClass
from classroom.models import Stream, StudentEnrollment
from messaging.models import BulkMessage, Message
from students.models import Student
from subject.models import Subject
from tenants.mixins import TenantFilterMixin
from common.admin_access import is_whole_school_staff
from utils.section_filtering import AutoSectionFilterMixin, SectionFilterMixin
from utils.signature_handler import upload_signature_to_cloudinary
from utils.teacher_portal_permissions import TeacherPortalCheckMixin

from .family_access import academics_released
from .filters import StudentTermResultFilter
from .models import (
    TraitField,
    TraitCategory,
    get_report_trait_section,
    fill_missing_component_scores,
    AssessmentComponent,
    AssessmentScore,
    AssessmentType,
    ComponentScore,
    ExamSession,
    ExamType,
    Grade,
    GradingSystem,
    JuniorSecondaryResult,
    JuniorSecondarySessionReport,
    JuniorSecondaryTermReport,
    NurseryResult,
    NurserySessionReport,
    NurseryTermReport,
    PrimaryResult,
    PrimarySessionReport,
    PrimaryTermReport,
    ResultComment,
    ResultSheet,
    ResultTemplate,
    ScoringConfiguration,
    SeniorSecondaryResult,
    SeniorSecondarySessionReport,
    SeniorSecondaryTermReport,
    StudentResult,
    StudentTermResult,
    # Permission helpers — single source of truth from models.py
    _is_admin,
    _is_results_admin,
    _limit_to_admin_levels,
    _user_role,
)
from .permissions import IsResultsAdmin, IsResultsStaff, ResultsReadOrStaffWrite
from .publish_lock import (
    LOCKED, SCORE_LOCKS, SCORES_LOCKED, PublishedLockMixin, ResultLockMixin,
    is_locked_for, locked_results,
)
from .report_generation import get_report_generator
from .serializers import (
    TraitFieldSerializer,
    TraitFieldCreateUpdateSerializer,
    SeedDefaultTraitFieldsSerializer,
    TraitRatingsBulkSerializer,
    AssessmentComponentCreateUpdateSerializer,
    AssessmentComponentSerializer,
    AssessmentScoreSerializer,
    AssessmentTypeCreateUpdateSerializer,
    AssessmentTypeSerializer,
    BulkApproveSerializer,
    BulkDeleteSerializer,
    BulkPublishSerializer,
    BulkRecordSerializer,
    BulkReportGenerationSerializer,
    ComponentScoreReadSerializer,
    DetailedStudentResultSerializer,
    ExamSessionCreateUpdateSerializer,
    ExamSessionSerializer,
    ExamTypeCreateUpdateSerializer,
    ExamTypeSerializer,
    GradeSerializer,
    GradingSystemCreateUpdateSerializer,
    GradingSystemSerializer,
    HeadTeacherRemarkUpdateSerializer,
    JuniorSecondaryResultCreateUpdateSerializer,
    JuniorSecondaryResultSerializer,
    JuniorSecondarySessionReportCreateUpdateSerializer,
    JuniorSecondarySessionReportSerializer,
    JuniorSecondaryTermReportCreateUpdateSerializer,
    JuniorSecondaryTermReportSerializer,
    NurseryResultCreateUpdateSerializer,
    NurseryResultSerializer,
    NurserySessionReportCreateUpdateSerializer,
    NurserySessionReportSerializer,
    NurseryTermReportCreateUpdateSerializer,
    NurseryTermReportSerializer,
    PrimaryResultCreateUpdateSerializer,
    PrimaryResultSerializer,
    PrimarySessionReportCreateUpdateSerializer,
    PrimarySessionReportSerializer,
    PrimaryTermReportCreateUpdateSerializer,
    PrimaryTermReportSerializer,
    ReportGenerationSerializer,
    ResultCommentCreateSerializer,
    ResultCommentSerializer,
    ResultComponentScoresSerializer,
    ResultExportSerializer,
    ResultImportSerializer,
    ResultSheetSerializer,
    ResultTemplateCreateUpdateSerializer,
    ResultTemplateSerializer,
    ScoringConfigurationCreateUpdateSerializer,
    ScoringConfigurationSerializer,
    SeniorSecondaryResultCreateUpdateSerializer,
    SeniorSecondaryResultSerializer,
    SeniorSecondarySessionReportCreateUpdateSerializer,
    SeniorSecondarySessionReportSerializer,
    SeniorSecondaryTermReportCreateUpdateSerializer,
    SeniorSecondaryTermReportSerializer,
    SingleApproveSerializer,
    StatusTransitionSerializer,
    StudentMinimalSerializer,
    StudentResultSerializer,
    StudentTermResultCreateUpdateSerializer,
    StudentTermResultDetailSerializer,
    StudentTermResultSerializer,
    SubjectPerformanceSerializer,
    TeacherRemarkUpdateSerializer,
)

logger = logging.getLogger(__name__)

# ── Status constants ──────────────────────────────────────────────────────────
DRAFT = "DRAFT"
APPROVED = "APPROVED"
PUBLISHED = "PUBLISHED"

SENIOR_SECONDARY = "SENIOR_SECONDARY"
JUNIOR_SECONDARY = "JUNIOR_SECONDARY"
PRIMARY = "PRIMARY"
NURSERY = "NURSERY"

# ── Model routing maps ────────────────────────────────────────────────────────
_RESULT_MODEL_MAP = {
    SENIOR_SECONDARY: SeniorSecondaryResult,
    JUNIOR_SECONDARY: JuniorSecondaryResult,
    PRIMARY: PrimaryResult,
    NURSERY: NurseryResult,
}
_TERM_REPORT_MODEL_MAP = {
    SENIOR_SECONDARY: SeniorSecondaryTermReport,
    JUNIOR_SECONDARY: JuniorSecondaryTermReport,
    PRIMARY: PrimaryTermReport,
    NURSERY: NurseryTermReport,
}
_SESSION_REPORT_MODEL_MAP = {
    SENIOR_SECONDARY: SeniorSecondarySessionReport,
    JUNIOR_SECONDARY: JuniorSecondarySessionReport,
    PRIMARY: PrimarySessionReport,
    NURSERY: NurserySessionReport,
}


class StandardResultsPagination(PageNumberPagination):
    page_size = 20
    page_size_query_param = "page_size"
    max_page_size = 100


# ── Utility helpers ───────────────────────────────────────────────────────────
def _active_enrollments_prefetch():
    return Prefetch(
        "student__studentenrollment_set",
        queryset=StudentEnrollment.objects.filter(
            is_active=True
        ).select_related("classroom"),
        to_attr="active_enrollments",
    )


def get_next_term_begins_date(exam_session):
    try:
        current_term = exam_session.term
        if not current_term:
            return None
        current_session = exam_session.academic_session
        next_term = (
            Term.objects.filter(
                academic_session=current_session,
                term_type__display_order__gt=current_term.term_type.display_order,
                is_active=True,
            )
            .order_by("term_type__display_order")
            .first()
        )
        if next_term:
            return next_term.next_term_begins
        next_session = (
            AcademicSession.objects.filter(
                start_date__gt=current_session.end_date, is_active=True
            )
            .order_by("start_date")
            .first()
        )
        if next_session:
            first_term = (
                Term.objects.filter(
                    academic_session=next_session, is_active=True)
                .order_by("term_type__display_order")
                .first()
            )
            return first_term.next_term_begins if first_term else None
        return None
    except Exception as exc:
        logger.error("Error getting next term begins date: %s", exc)
        return None


def _validate_component_scores(scores_data, education_level, components=None):
    """
    Validate a list of {"component_id": int, "score": Decimal} dicts.
    Returns a list of error strings; empty list means valid.

    ``components``: {id: AssessmentComponent} already loaded for a bulk
    save, instead of one query per score.
    """
    if not scores_data:
        return []

    errors, seen_ids = [], set()
    for entry in scores_data:
        cid = entry.get("component_id")
        score = entry.get("score")
        if cid is None or score is None:
            errors.append(
                "Each score entry must have 'component_id' and 'score'")
            continue
        if cid in seen_ids:
            errors.append(f"Duplicate component_id {cid}")
            continue
        seen_ids.add(cid)
        component = None
        if components is not None:
            component = components.get(cid)
            if component is None:
                try:
                    component = components.get(int(cid))
                except (TypeError, ValueError):
                    component = None
        else:
            try:
                component = AssessmentComponent.objects.get(id=cid)
            except (AssessmentComponent.DoesNotExist, ValueError, TypeError):
                component = None
        if component is None:
            errors.append(f"AssessmentComponent {cid} does not exist")
            continue
        if not component.is_active:
            errors.append(
                f"Component '{component.name}' (id={cid}) is not active")
            continue
        try:
            score_decimal = Decimal(str(score))
        except Exception:
            errors.append(f"Invalid score value '{score}' for component {cid}")
            continue
        if score_decimal < 0:
            errors.append(f"Score for '{component.name}' cannot be negative")
        elif score_decimal > component.max_score:
            errors.append(
                f"Score {score_decimal} for '{component.name}' "
                f"exceeds maximum {component.max_score}"
            )
    return errors


def _wrong_level_students(indexed_student_ids, education_level):
    """
    (index, student) for each student whose class is not at
    `education_level`. Students with no class or level are let through.
    """
    ids = {str(sid) for _, sid in indexed_student_ids if sid}
    students = {
        str(s.pk): s
        for s in Student.objects.filter(pk__in=ids).select_related(
            "user", "student_class", "student_class__education_level")
    }
    wrong = []
    for i, sid in indexed_student_ids:
        student = students.get(str(sid))
        level = student.education_level if student else None
        if level and level != education_level:
            wrong.append((i, student))
    return wrong


def _calculate_nursery_scores(instance):
    """Compute NurseryResult percentage + grade in-memory before bulk_create."""
    if instance.max_marks_obtainable and instance.max_marks_obtainable > 0:
        instance.percentage = (
            instance.mark_obtained / instance.max_marks_obtainable * 100
        )
    else:
        instance.percentage = Decimal(0)

    gs = getattr(instance, "grading_system", None)
    if gs:
        try:
            from .models import _default_grade

            grade = gs.get_grade(float(instance.percentage))
            instance.grade = (
                grade if grade else _default_grade(float(instance.percentage))
            )
            instance.is_passed = float(
                instance.percentage) >= float(gs.pass_mark or 40)
        except Exception as exc:
            logger.error("Error grading nursery instance: %s", exc)
            from .models import _default_grade

            instance.grade = _default_grade(float(instance.percentage))
            instance.is_passed = float(instance.percentage) >= 40


def _error_response(message, errors):
    return Response(
        {"error": message, "errors": errors},
        status=status.HTTP_400_BAD_REQUEST,
    )


def _auto_remark(grade: str, score, grading_system_id=None, grades=None) -> str:
    """
    Return the teacher remark configured for this grade range.

    Lookup order:
    1. Grade.remark by grade letter within the result's grading system
    2. Grade.remark by score range within the result's grading system
    3. Grade.description as fallback text
    4. Empty string — let the teacher fill it in manually

    ``grades``: the grading system's grades, already loaded (a bulk save),
    picked exactly as the queries below would.
    """
    if grading_system_id and grades is not None:
        ordered = sorted(grades, key=lambda g: g.min_score, reverse=True)
        row = None
        if grade:
            row = next((g for g in ordered if g.grade == grade), None)
            if row and (row.remark or row.description):
                return row.remark or row.description
        if score is not None:
            row = next((g for g in ordered
                        if g.min_score <= score <= g.max_score), None)
            if row and (row.remark or row.description):
                return row.remark or row.description
        return ''
    if grading_system_id:
        try:
            qs = Grade.objects.filter(grading_system_id=grading_system_id)
            # Match by grade letter first (most reliable after determine_grade())
            if grade:
                row = qs.filter(grade=grade).first()
                if row and row.remark:
                    return row.remark
                if row and row.description:
                    return row.description
            # Match by score range as fallback
            if score is not None:
                row = qs.filter(min_score__lte=score,
                                max_score__gte=score).first()
                if row and row.remark:
                    return row.remark
                if row and row.description:
                    return row.description
        except Exception:
            pass
    return ''


def _scale_texts(grading_system_id) -> set:
    """Every remark and description the grading system can write itself."""
    if not grading_system_id:
        return set()
    texts = set()
    for remark, description in Grade.objects.filter(
            grading_system_id=grading_system_id).values_list("remark", "description"):
        for t in (remark, description):
            if t and t.strip():
                texts.add(t.strip())
    return texts


def _resolve_subject_remark(sent, existing, grade, score, grading_system_id,
                            scale_texts=None, grades=None):
    """
    The subject remark to store after a score save.

    ``sent`` is None when the caller sent no remark at all (Record by
    Component): a remark a teacher wrote is then kept. Blank, or one of the
    grading scale's own texts, means "work it out from the grade", so an
    automatic remark follows the grade when scores change. Anything else is
    the teacher's own remark and is kept as typed.
    """
    if scale_texts is None:
        scale_texts = _scale_texts(grading_system_id)
    if sent is None:
        current = (existing or "").strip()
        if current and current not in scale_texts:
            return existing
        sent = ""
    typed = str(sent).strip()
    if typed and typed not in scale_texts:
        return typed
    return _auto_remark(grade, score, grading_system_id, grades=grades)


def _term_report_average(term_report):
    """
    Normalised average score for any term report type.
    NurseryTermReport has no `average_score` field — it uses
    `overall_percentage` instead. Mirrors the frontend's
    ResultService.getAverageScore() so admin, teacher profile, and
    signature/remarks screens all agree.
    """
    if term_report is None:
        return None
    if hasattr(term_report, "overall_percentage"):
        pct = float(term_report.overall_percentage or 0)
        if pct > 0:
            return pct
        # overall_percentage may be stale — derive from raw marks if present
        obtained = float(getattr(term_report, "total_marks_obtained", 0) or 0)
        max_marks = float(getattr(term_report, "total_max_marks", 0) or 0)
        return round((obtained / max_marks) * 100, 2) if max_marks > 0 else 0.0
    return float(getattr(term_report, "average_score", None) or 0)
# ── Result queryset helpers ───────────────────────────────────────────────────


def _component_score_qs():
    """Standard ComponentScore prefetch sub-queryset.

    A page has two or three components between hundreds of scores: prefetch
    loads each component once instead of joining its every column per score.
    """
    return ComponentScore.objects.prefetch_related("component")


# Relations shared by many rows of a results page: an exam session, its
# term, a handful of subjects, classes, grading systems and staff. Joining
# them (select_related) sent every column of all of them again with every
# row, most of what a results list read from the database. Prefetching
# loads each distinct one once per page; the objects the serializers see
# are the same.
_SHARED_RESULT_RELATIONS = (
    "student__student_class__education_level",
    "subject",
    "exam_session__academic_session",
    "exam_session__exam_type",
    "exam_session__term__term_type",
    "grading_system__grades",
    "entered_by",
    "approved_by",
    "published_by",
    "last_edited_by",
)


# A term report's own relations that many reports on a page share (see
# _SHARED_RESULT_RELATIONS). The settings are read for every report's trait
# section; prefetching them still loads them once.
_SHARED_REPORT_RELATIONS = (
    "student__student_class__education_level",
    "exam_session__academic_session",
    "exam_session__exam_type",
    "exam_session__term__term_type",
    "tenant__settings",
    "published_by",
    "approved_by",
)


def _report_subject_results(ModelClass, *extra):
    """A term report's subject results, as its serializer reads them.

    These were joined to the pupil, their account and class, the exam
    session and its term, session and type, again on every subject row, all
    copies of what the report itself already has: ~2.8 MB read from the
    database for a page of 100 reports. Prefetching loads each once.
    """
    return Prefetch(
        "subject_results",
        queryset=ModelClass.objects.prefetch_related(
            "student__user",
            *_SHARED_RESULT_RELATIONS,
            *extra,
            _active_enrollments_prefetch(),
            Prefetch("component_scores", queryset=_component_score_qs()),
        ),
    )


def _result_qs_base(ModelClass, extra_selects=(), tenant=None):
    # One pupil per row (or nearly): these stay joined.
    selects = ["student", "student__user"]
    selects.extend(extra_selects)
    qs = (
        ModelClass.objects.all()
        .select_related(*selects)
        .prefetch_related(
            *_SHARED_RESULT_RELATIONS,
            Prefetch("component_scores", queryset=_component_score_qs()),
            Prefetch(
                "student__studentenrollment_set",
                queryset=StudentEnrollment.objects.filter(
                    is_active=True
                ).select_related("classroom"),
                to_attr="active_enrollments",
            ),
        )
    )
    if tenant is not None:
        qs = qs.filter(tenant=tenant)
    return qs


def _may_manage_level(user, level_type):
    """
    Whether `user` may run a whole-level operation (recalculating positions)
    on `level_type`: a school admin, or a section admin whose section it is.
    """
    if _is_admin(user):
        return True
    from common.admin_access import section_admin_levels

    levels = section_admin_levels(user)
    return levels is not None and level_type in levels


def _apply_role_filter(queryset, viewset, user):
    """Apply role-based visibility filter on a result queryset."""
    # SECURITY: is_staff/_is_admin(user) alone used to return the queryset
    # completely unfiltered. Every self-registered schools own admin has
    # is_staff=True and role='superadmin' (see SchoolRegistrationSerializer),
    # so that used to hand any school admin every other schools results.
    # Only a genuine platform-level account (is_platform_staff) still sees
    # everything unscoped; everyone else - including is_staff/_is_admin() -
    # is pinned to the resolved request tenant first.
    if getattr(user, "is_platform_staff", False):
        return queryset
    tenant = getattr(getattr(viewset, "request", None), "tenant", None)
    queryset = queryset.filter(tenant=tenant) if tenant else queryset.none()
    # Not is_staff alone: a section admin who is staff still gets their
    # section only (common.admin_access.is_whole_school_staff).
    if is_whole_school_staff(user):
        return queryset
    if _is_admin(user):
        return queryset
    role = _user_role(user)
    # _user_role() upper-cases, and these are lower-case, so section admins
    # never matched and only ever saw results by being staff.
    if role.lower() in (
        "secondary_admin",
        "nursery_admin",
        "primary_admin",
        "junior_secondary_admin",
        "senior_secondary_admin",
    ):
        levels = viewset.get_user_education_level_access()
        return (
            queryset.filter(
                student__student_class__education_level__level_type__in=levels
            )
            if levels
            else queryset.none()
        )
    if role in ("TEACHER", "teacher"):
        return viewset.get_teacher_queryset(user, queryset)
    if role in ("STUDENT", "student"):
        try:
            student = Student.objects.get(user=user)
            return queryset.filter(student=student, status=PUBLISHED)
        except Student.DoesNotExist:
            return queryset.none()
    if role in ("PARENT", "parent"):
        # ParentProfile: there is no "Parent" model, so the old lookup always
        # failed and parents never saw a result.
        parent = getattr(user, "parent_profile", None)
        if parent is None or not academics_released(tenant):
            # Hidden from parents until the admin releases the Academics tab.
            return queryset.none()
        return queryset.filter(student__parents=parent, status=PUBLISHED)
    return queryset.none()


def _apply_report_role_filter(queryset, viewset, user):
    """Role filter for term/session reports (no subject restriction for teachers)."""
    # SECURITY: see _apply_role_filter above - this queryset (built straight
    # from Model.objects.all() by its callers, with no tenant filter applied
    # anywhere else) used to be handed back completely unfiltered to any
    # is_staff/_is_admin() user, i.e. every schools own admin, exposing every
    # other schools term/session report cards. Scope to the resolved tenant
    # for everyone except a genuine platform-level account.
    if getattr(user, "is_platform_staff", False):
        return queryset
    tenant = getattr(getattr(viewset, "request", None), "tenant", None)
    queryset = queryset.filter(tenant=tenant) if tenant else queryset.none()
    # Not is_staff alone: a section admin who is staff still gets their
    # section only (common.admin_access.is_whole_school_staff).
    if is_whole_school_staff(user):
        return queryset
    if _is_admin(user):
        return queryset
    role = _user_role(user)
    # _user_role() upper-cases, and these are lower-case, so section admins
    # never matched and only ever saw results by being staff.
    if role.lower() in (
        "secondary_admin",
        "nursery_admin",
        "primary_admin",
        "junior_secondary_admin",
        "senior_secondary_admin",
    ):
        levels = viewset.get_user_education_level_access()
        return (
            queryset.filter(
                student__student_class__education_level__level_type__in=levels
            )
            if levels
            else queryset.none()
        )
    if role in ("TEACHER", "teacher"):
        try:
            from teacher.models import Teacher

            teacher = Teacher.objects.get(user=user)
            assigned_classrooms = (
                apps.get_model("classroom", "Classroom")
                .objects.filter(
                    Q(class_teacher=teacher)
                    | Q(classroomteacherassignment__teacher=teacher)
                )
                .distinct()
            )
            student_ids = StudentEnrollment.objects.filter(
                classroom__in=assigned_classrooms, is_active=True
            ).values_list("student_id", flat=True)
            return queryset.filter(student_id__in=student_ids)
        except Exception:
            return queryset.none()
    # Students and parents see a report card only once the admin has
    # published it. This used to return drafts too, so a report showed in
    # the student's Academics tab the moment a teacher started it.
    if role in ("STUDENT", "student"):
        try:
            return queryset.filter(
                student=Student.objects.get(user=user), status=PUBLISHED
            )
        except Student.DoesNotExist:
            return queryset.none()
    if role in ("PARENT", "parent"):
        # The model is ParentProfile; looking up "Parent" raised LookupError,
        # which the except swallowed, so parents never saw any report.
        parent = getattr(user, "parent_profile", None)
        if parent is None or not academics_released(tenant):
            # Hidden from parents until the admin releases the Academics tab.
            return queryset.none()
        return queryset.filter(student__parents=parent, status=PUBLISHED)
    return queryset.none()


# ── Grading System ────────────────────────────────────────────────────────────


class GradingSystemViewSet(TenantFilterMixin, viewsets.ModelViewSet):
    queryset = GradingSystem.objects.all()
    permission_classes = [ResultsReadOrStaffWrite]
    filter_backends = [DjangoFilterBackend, filters.SearchFilter]
    filterset_fields = ["grading_type", "is_active"]
    search_fields = ["name", "description"]

    def get_queryset(self):
        return super().get_queryset().prefetch_related("grades")

    def get_serializer_class(self):
        if self.action in ("create", "update", "partial_update"):
            return GradingSystemCreateUpdateSerializer
        return GradingSystemSerializer

    @action(detail=True, methods=["post"])
    def activate(self, request, pk=None):
        gs = self.get_object()
        gs.is_active = True
        gs.save(update_fields=["is_active", "updated_at"])
        return Response(GradingSystemSerializer(gs).data)

    @action(detail=True, methods=["post"])
    def deactivate(self, request, pk=None):
        gs = self.get_object()
        gs.is_active = False
        gs.save(update_fields=["is_active", "updated_at"])
        return Response(GradingSystemSerializer(gs).data)


class GradeViewSet(TenantFilterMixin, viewsets.ModelViewSet):
    queryset = Grade.objects.all()
    serializer_class = GradeSerializer
    permission_classes = [ResultsReadOrStaffWrite]
    filter_backends = [DjangoFilterBackend]
    filterset_fields = ["grading_system", "is_passing"]

    def get_queryset(self):
        return super().get_queryset().select_related("grading_system")


# ============================================================
# TRAIT FIELD CONFIGURATION — tenant admin screen
# ============================================================

class TraitFieldViewSet(TenantFilterMixin, viewsets.ModelViewSet):
    """
    /api/result/trait-fields/?category=AFFECTIVE&education_level=<id>

    Mirrors AssessmentComponentViewSet exactly: staff change, all read, no
    extra admin gate at the permission-class level (consistent with how
    AssessmentComponentViewSet / ExamTypeViewSet / ScoringConfigurationViewSet
    already work in this file — if you want a stricter gate on any of these
    config viewsets, that's a separate, codebase-wide decision, not something
    unique to trait fields).
    """
    queryset = TraitField.objects.all().order_by(
        "category", "display_order", "name")
    permission_classes = [ResultsReadOrStaffWrite]
    filter_backends = [DjangoFilterBackend, filters.SearchFilter]
    filterset_fields = ["category", "education_level", "is_active"]
    search_fields = ["name"]

    def get_queryset(self):
        return super().get_queryset().select_related("education_level")

    def get_serializer_class(self):
        if self.action in ("create", "update", "partial_update"):
            return TraitFieldCreateUpdateSerializer
        return TraitFieldSerializer

    def perform_create(self, serializer):
        serializer.save(tenant=self.request.tenant)

    def perform_update(self, serializer):
        serializer.save(tenant=self.request.tenant)

    @action(detail=False, methods=["post"], url_path="seed-defaults")
    def seed_defaults(self, request):
        """
        POST /api/result/trait-fields/seed-defaults/  {"confirm": true}
        Copies the current hardcoded defaults into this tenant's own
        editable TraitField rows.
        """
        serializer = SeedDefaultTraitFieldsSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        serializer.save(tenant=request.tenant)
        return Response({"detail": "Default trait fields seeded."}, status=201)


# ============================================================
# TRAIT RATINGS — teacher entry screen, one per term report
# ============================================================

_TRAIT_TERM_REPORT_MODEL_MAP = {
    "senior-secondary": SeniorSecondaryTermReport,
    "junior-secondary": JuniorSecondaryTermReport,
    "primary": PrimaryTermReport,
    "nursery": NurseryTermReport,
}


class TraitRatingsRecordView(APIView):
    """
    POST /api/result/<level>/term-reports/<report_id>/trait-ratings/

    Body:
        {"category": "AFFECTIVE", "ratings": [{"trait_field_id": 1, "value": 5}, ...]}

    <level> is one of: senior-secondary, junior-secondary, primary, nursery

    Permission: admin roles always allowed. Otherwise the requesting user
    must be the class/subject teacher for this report's student — the same
    check ProfessionalAssignmentViewSet._can_teacher_edit_remark() uses for
    remarks. Trait ratings, like remarks, can lag behind an admin's
    approval, so an approved report still takes them. A published one does
    not: the admin unpublishes it first (publish_lock.py).
    """
    permission_classes = [ResultsReadOrStaffWrite]

    def _can_teacher_rate(self, user, term_report):
        """Same class/subject-teacher check as remarks — no status gate."""
        try:
            from teacher.models import Teacher
            from classroom.models import ClassroomTeacherAssignment

            teacher = Teacher.objects.get(user=user)
            enrollment = (
                StudentEnrollment.objects.filter(
                    student=term_report.student, is_active=True
                )
                .select_related("classroom")
                .first()
            )
            if not enrollment:
                return False
            classroom = enrollment.classroom
            if classroom.class_teacher == teacher:
                return True
            return ClassroomTeacherAssignment.objects.filter(
                teacher=teacher, classroom=classroom
            ).exists()
        except Exception:
            return False

    def get(self, request, level, report_id):
        """
        GET /api/result/<level>/term-reports/<report_id>/trait-ratings/?category=AFFECTIVE

        Returns the current resolved ratings for one category so the
        frontend can pre-fill the form on load/refresh — mirrors the shape
        returned by POST. Same permission rule as POST (no DRAFT-only gate).
        """
        model = _TRAIT_TERM_REPORT_MODEL_MAP.get(level)
        if not model:
            return Response(
                {"detail": f"Unknown education level '{level}'."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        report = get_object_or_404(model, pk=report_id, tenant=request.tenant)

        if not (_is_results_admin(request.user, report.student) or self._can_teacher_rate(request.user, report)):
            raise PermissionDenied(
                "You are not allowed to view ratings on this report."
            )

        category = request.query_params.get("category", "").upper()
        if category not in (TraitCategory.AFFECTIVE, TraitCategory.PSYCHOMOTOR):
            return Response(
                {"detail": "category query param is required: AFFECTIVE or PSYCHOMOTOR."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        return Response({
            "category": category,
            "ratings": get_report_trait_section(report, category),
        })

    def post(self, request, level, report_id):
        model = _TRAIT_TERM_REPORT_MODEL_MAP.get(level)
        if not model:
            return Response(
                {"detail": f"Unknown education level '{level}'."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        report = get_object_or_404(model, pk=report_id, tenant=request.tenant)

        if not (_is_results_admin(request.user, report.student) or self._can_teacher_rate(request.user, report)):
            raise PermissionDenied(
                "You are not allowed to record ratings on this report."
            )
        if is_locked_for(request.user, report):
            return Response({"detail": LOCKED}, status=403)

        # context carries term_report so TraitRatingInputSerializer.validate()
        # can cross-check each trait_field's education_level against this
        # report's student — see the __init__ override on
        # TraitRatingsBulkSerializer for how it's threaded down to the
        # nested (many=True) field.
        serializer = TraitRatingsBulkSerializer(
            data=request.data, context={"term_report": report}
        )
        serializer.is_valid(raise_exception=True)
        section = serializer.save(term_report=report, user=request.user)

        return Response(
            {"category": serializer.validated_data["category"],
                "ratings": section},
            status=status.HTTP_200_OK,
        )


class TeacherTermReportGetOrCreateView(APIView):
    """
    POST /api/results/<level>/term-reports/get-or-create/
    Body: {"student": <id>, "exam_session": <id>}

    Atomic get_or_create scoped by tenant, bypassing the GET-list's
    role-based visibility filter (which is for browsing/listing, not for
    "does a row already exist for the report I'm about to fill in").
    Only allows this for a student the requesting teacher can legitimately
    see — same class/subject-teacher check as trait ratings and remarks.
    """
    permission_classes = [ResultsReadOrStaffWrite]

    def _teacher_can_access_student(self, user, student):
        try:
            from teacher.models import Teacher
            from classroom.models import ClassroomTeacherAssignment, StudentEnrollment

            teacher = Teacher.objects.get(user=user)
            enrollment = StudentEnrollment.objects.filter(
                student=student, is_active=True
            ).select_related("classroom").first()
            if not enrollment:
                return False
            classroom = enrollment.classroom
            if classroom.class_teacher_id == teacher.pk:
                return True
            return ClassroomTeacherAssignment.objects.filter(
                teacher=teacher, classroom=classroom
            ).exists()
        except Exception:
            return False

    def _optimized_report(self, model, level_key, pk):
        """
        Re-fetch the report with the eager loading the serializers require.

        get_or_create() returns a bare instance, so rendering it walked every
        relation one row at a time: ~315 queries and over two seconds for a
        single report, dominated by AssessmentComponent lookups (one per
        component score) and the StudentMinimalSerializer enrollment fallback
        (one per student, each logging a warning).

        The eager loading below is exactly what NurseryResultSerializer's
        docstring specifies for its caller.
        """
        result_model = _RESULT_MODEL_MAP.get(level_key)

        subject_results_qs = None
        if result_model is not None:
            subject_results_qs = (
                result_model.objects.select_related(
                    "student__user",
                    "student__student_class",
                    "subject",
                    "exam_session__academic_session",
                    "exam_session__exam_type",
                    "grading_system",
                    "entered_by",
                    "approved_by",
                    "term_report",
                )
                .prefetch_related(
                    "grading_system__grades",
                    Prefetch(
                        "component_scores",
                        queryset=ComponentScore.objects.select_related(
                            "component"),
                    ),
                    _active_enrollments_prefetch(),
                )
            )

        prefetches = [_active_enrollments_prefetch()]
        if subject_results_qs is not None:
            prefetches.append(
                Prefetch("subject_results", queryset=subject_results_qs)
            )

        return (
            model.objects.select_related(
                "student__user",
                "student__student_class",
                "exam_session__academic_session",
                "exam_session__exam_type",
                "approved_by",
            )
            .prefetch_related(*prefetches)
            .get(pk=pk)
        )

    def post(self, request, level):
        level_key = level.upper().replace("-", "_")
        model = _TERM_REPORT_MODEL_MAP.get(level_key)
        if not model:
            return Response({"detail": "Unknown education level."}, status=400)

        student_id = request.data.get("student")
        exam_session_id = request.data.get("exam_session")
        if not student_id or not exam_session_id:
            return Response({"detail": "student and exam_session are required."}, status=400)

        student = get_object_or_404(
            Student, pk=student_id, tenant=request.tenant)

        if not (_is_results_admin(request.user, student) or self._teacher_can_access_student(request.user, student)):
            raise PermissionDenied("You do not have access to this student.")

        report, _ = model.objects.get_or_create(
            tenant=request.tenant,
            student=student,
            exam_session_id=exam_session_id,
            defaults={"status": "DRAFT", "is_published": False},
        )

        serializer_map = {
            SeniorSecondaryTermReport: SeniorSecondaryTermReportSerializer,
            JuniorSecondaryTermReport: JuniorSecondaryTermReportSerializer,
            PrimaryTermReport: PrimaryTermReportSerializer,
            NurseryTermReport: NurseryTermReportSerializer,
        }
        ser_cls = serializer_map[model]

        # Render from an eagerly-loaded instance, not the bare get_or_create
        # result. Falls back to the unoptimised object if the re-fetch fails
        # for any reason -- correctness of the response matters more than the
        # query count.
        try:
            report = self._optimized_report(model, level_key, report.pk)
        except Exception:
            logger.exception(
                "Term report re-fetch for eager loading failed; "
                "serializing unoptimised instance for report %s", report.pk
            )

        return Response(ser_cls(report, context={"request": request}).data)

# ── Assessment Component ───────────────────────────────────────────────────────


class AssessmentComponentViewSet(TenantFilterMixin, viewsets.ModelViewSet):
    queryset = AssessmentComponent.objects.all().order_by("display_order", "name")
    permission_classes = [ResultsReadOrStaffWrite]
    filter_backends = [DjangoFilterBackend, filters.SearchFilter]
    filterset_fields = [
        "education_level",
        "component_type",
        "is_active",
        "contributes_to_ca",
    ]
    search_fields = ["name", "code"]

    def get_queryset(self):
        return super().get_queryset().select_related("education_level")

    def get_serializer_class(self):
        if self.action in ("create", "update", "partial_update"):
            return AssessmentComponentCreateUpdateSerializer
        return AssessmentComponentSerializer

    @action(detail=False, methods=["get"])
    def by_education_level(self, request):
        param = request.query_params.get("education_level")
        if not param:
            return Response(
                {"error": "education_level parameter is required"}, status=400
            )
        try:
            qs = self.get_queryset().filter(education_level_id=int(param))
        except (ValueError, TypeError):
            qs = self.get_queryset().filter(education_level__level_type=param.upper())
        return Response(
            AssessmentComponentSerializer(
                qs.filter(is_active=True), many=True).data
        )

    def perform_create(self, serializer):
        serializer.save(tenant=self.request.tenant)

    def perform_update(self, serializer):
        serializer.save()

# ── Assessment Type ───────────────────────────────────────────────────────────


class AssessmentTypeViewSet(
    TenantFilterMixin, AutoSectionFilterMixin, viewsets.ModelViewSet
):
    queryset = AssessmentType.objects.all()
    permission_classes = [ResultsReadOrStaffWrite]
    filter_backends = [DjangoFilterBackend, filters.SearchFilter]
    filterset_fields = ["education_level", "is_active"]
    search_fields = ["name", "code"]

    def get_serializer_class(self):
        if self.action in ("create", "update", "partial_update"):
            return AssessmentTypeCreateUpdateSerializer
        return AssessmentTypeSerializer

    def get_queryset(self):
        return super().get_queryset().select_related("education_level")


# ── Exam Type ─────────────────────────────────────────────────────────────────


class ExamTypeViewSet(TenantFilterMixin, viewsets.ModelViewSet):
    queryset = ExamType.objects.all().order_by("display_order", "name")
    permission_classes = [ResultsReadOrStaffWrite]
    filter_backends = [DjangoFilterBackend, filters.SearchFilter]
    filterset_fields = ["category", "is_active"]
    search_fields = ["name", "code"]

    def get_serializer_class(self):
        if self.action in ("create", "update", "partial_update"):
            return ExamTypeCreateUpdateSerializer
        return ExamTypeSerializer

    @action(detail=True, methods=["post"])
    def activate(self, request, pk=None):
        et = self.get_object()
        et.is_active = True
        et.save(update_fields=["is_active", "updated_at"])
        return Response(ExamTypeSerializer(et).data)

    @action(detail=True, methods=["post"])
    def deactivate(self, request, pk=None):
        et = self.get_object()
        et.is_active = False
        et.save(update_fields=["is_active", "updated_at"])
        return Response(ExamTypeSerializer(et).data)

    def perform_create(self, serializer):
        serializer.save(tenant=self.request.tenant)

    def perform_update(self, serializer):
        serializer.save(tenant=self.request.tenant)


# ── Exam Session ──────────────────────────────────────────────────────────────


class ExamSessionViewSet(
    TenantFilterMixin, AutoSectionFilterMixin, viewsets.ModelViewSet
):
    queryset = ExamSession.objects.all()
    permission_classes = [ResultsReadOrStaffWrite]
    filter_backends = [DjangoFilterBackend, filters.SearchFilter]
    filterset_fields = [
        "exam_type",
        "term",
        "academic_session",
        "is_published",
        "is_active",
    ]
    search_fields = ["name"]

    def get_serializer_class(self):
        if self.action in ("create", "update", "partial_update"):
            return ExamSessionCreateUpdateSerializer
        return ExamSessionSerializer

    def get_queryset(self):
        qs = (
            super()
            .get_queryset()
            .select_related("academic_session", "term", "term__term_type", "exam_type")
        )
        if _user_role(self.request.user) == "STUDENT":
            qs = qs.filter(is_published=True)
        return qs.order_by("-created_at")

    @action(detail=True, methods=["post"])
    def publish(self, request, pk=None):
        session = self.get_object()
        session.is_published = True
        session.save(update_fields=["is_published", "updated_at"])
        return Response(ExamSessionSerializer(session).data)

    @action(detail=True, methods=["get"])
    def statistics(self, request, pk=None):
        session = self.get_object()
        stats = {"total_results": 0, "by_education_level": {}}
        for level, model in _RESULT_MODEL_MAP.items():
            qs = model.objects.filter(exam_session=session)
            level_stats = {
                "total": qs.count(),
                "published": qs.filter(status=PUBLISHED).count(),
                "approved": qs.filter(status=APPROVED).count(),
                "draft": qs.filter(status=DRAFT).count(),
                "passed": qs.filter(is_passed=True).count(),
                "failed": qs.filter(is_passed=False).count(),
            }
            stats["by_education_level"][level] = level_stats
            stats["total_results"] += level_stats["total"]
        return Response(stats)


# ── Scoring Configuration ─────────────────────────────────────────────────────


class ScoringConfigurationViewSet(
    TenantFilterMixin, AutoSectionFilterMixin, viewsets.ModelViewSet
):
    queryset = ScoringConfiguration.objects.all().order_by("education_level", "name")
    permission_classes = [ResultsReadOrStaffWrite]
    filter_backends = [DjangoFilterBackend, filters.SearchFilter]
    filterset_fields = ["education_level",
                        "result_type", "is_active", "is_default"]
    search_fields = ["name", "description"]

    def get_serializer_class(self):
        if self.action in ("create", "update", "partial_update"):
            return ScoringConfigurationCreateUpdateSerializer
        return ScoringConfigurationSerializer

    def get_queryset(self):
        return super().get_queryset().select_related("created_by", "education_level")

    @action(detail=False, methods=["get"])
    def by_education_level(self, request):
        param = request.query_params.get("education_level")
        if not param:
            return Response(
                {"error": "education_level parameter is required"}, status=400
            )
        try:
            configs = self.get_queryset().filter(education_level_id=int(param))
        except (ValueError, TypeError):
            configs = self.get_queryset().filter(
                education_level__level_type=param.upper()
            )
        return Response(ScoringConfigurationSerializer(configs, many=True).data)

    @action(detail=False, methods=["get"])
    def defaults(self, request):
        return Response(
            ScoringConfigurationSerializer(
                self.get_queryset().filter(is_default=True, is_active=True), many=True
            ).data
        )

    @action(detail=False, methods=["get"])
    def by_result_type(self, request):
        result_type = request.query_params.get("result_type", "TERMLY")
        param = request.query_params.get("education_level")
        filter_kwargs = {"result_type": result_type, "is_active": True}
        if param:
            try:
                filter_kwargs["education_level_id"] = int(param)
            except (ValueError, TypeError):
                filter_kwargs["education_level__level_type"] = param.upper()
        return Response(
            ScoringConfigurationSerializer(
                self.get_queryset().filter(**filter_kwargs), many=True
            ).data
        )

    @action(detail=True, methods=["post"])
    def set_as_default(self, request, pk=None):
        config = self.get_object()
        with transaction.atomic():
            ScoringConfiguration.objects.filter(
                education_level=config.education_level,
                result_type=config.result_type,
            ).update(is_default=False)
            config.is_default = True
            config.save(update_fields=["is_default"])
        return Response(ScoringConfigurationSerializer(config).data)


# ── BaseResultViewSetMixin ────────────────────────────────────────────────────


class TermSessionParamsMixin:
    """
    ``?term=<id>`` and ``?academic_session=<id>`` on a result or term-report
    list, filtered through the row's exam session.

    The student result page and the student Grades tab send these names,
    but the filterset only knows ``exam_session`` / ``exam_session__term``,
    and DjangoFilterBackend ignores names it doesn't know. A pupil checking
    one term was sent every term's results and report cards, and the PDF
    button used whichever report came first, not the term they picked.
    """

    LIST_PARAMS = (("term", "exam_session__term_id"),
                   ("academic_session", "exam_session__academic_session_id"))

    def filter_queryset(self, queryset):
        queryset = super().filter_queryset(queryset)
        for param, lookup in self.LIST_PARAMS:
            value = self.request.query_params.get(param)
            if value in (None, ""):
                continue
            if not str(value).isdigit():
                # A name instead of an id matches nothing, rather than everything.
                return queryset.none()
            queryset = queryset.filter(**{lookup: int(value)})
        return queryset


class BaseResultViewSetMixin(ResultLockMixin):
    """
    Shared helpers for all education-level result viewsets.
    Does NOT define get_queryset() — each viewset owns its own.
    """

    def get_teacher_queryset(self, user, queryset):
        Teacher = apps.get_model("teacher", "Teacher")
        Classroom = apps.get_model("classroom", "Classroom")
        ClassroomTeacherAssignment = apps.get_model(
            "classroom", "ClassroomTeacherAssignment"
        )
        try:
            teacher = Teacher.objects.get(user=user)
        except Teacher.DoesNotExist:
            return queryset.none()

        try:
            return self._teacher_visibility_queryset(
                teacher, queryset, Classroom, ClassroomTeacherAssignment
            )
        except Exception as exc:
            logger.error(
                "Error filtering for teacher %s: %s", user.username, exc, exc_info=True
            )
            return queryset.none()

    def _teacher_visibility_queryset(
        self, teacher, queryset, Classroom, ClassroomTeacherAssignment
    ):
        """
        Results this teacher may see.

        Matches the (classroom, subject) PAIR, not the cross-product.

        The previous version filtered subject_id__in=<every subject taught
        anywhere> AND student_id__in=<every student in any assigned
        classroom>. For a teacher taking Maths in JSS1 and English in JSS2
        that also returned English for JSS1 students and Maths for JSS2
        students -- subjects they do not teach to those students. The frontend
        compensated by re-filtering per subject client-side, which is why the
        list looked right while the API itself was too permissive.
        """
        visibility = Q()
        matched = False

        pairs = (
            ClassroomTeacherAssignment.objects.filter(
                teacher=teacher, is_active=True)
            .exclude(subject__isnull=True)
            .values_list("classroom_id", "subject_id")
            .order_by().distinct()
        )
        for classroom_id, subject_id in pairs:
            # subject_id is on the result row itself, so each OR branch binds
            # its own subject to its own classroom.
            visibility |= Q(
                subject_id=subject_id,
                student__studentenrollment__classroom_id=classroom_id,
                student__studentenrollment__is_active=True,
            )
            matched = True

        # Classrooms where this teacher sees every subject: the form/class
        # teacher, plus any assignment carrying no specific subject.
        all_subject_classrooms = set(
            Classroom.objects.filter(class_teacher=teacher).values_list(
                "id", flat=True)
        ) | set(
            ClassroomTeacherAssignment.objects.filter(
                teacher=teacher, is_active=True, subject__isnull=True
            ).values_list("classroom_id", flat=True)
        )
        if all_subject_classrooms:
            visibility |= Q(
                student__studentenrollment__classroom_id__in=all_subject_classrooms,
                student__studentenrollment__is_active=True,
            )
            matched = True

        if not matched:
            return queryset.none()

        # distinct(): the enrollment join can multiply rows.
        return queryset.filter(visibility).distinct()

    # ── Single-record create / update helpers ─────────────────────────────────

    def handle_create(
        self, request, education_level, serializer_class, result_serializer_class
    ):
        try:
            with transaction.atomic():
                student_id = request.data.get("student")
                if student_id:
                    student = Student.objects.select_related(
                        "student_class", "student_class__education_level"
                    ).get(id=student_id)
                    if student.education_level != education_level:
                        return Response(
                            {
                                "error": (
                                    f"Student education level is {student.education_level},"
                                    f" expected {education_level}."
                                )
                            },
                            status=status.HTTP_400_BAD_REQUEST,
                        )
                serializer = serializer_class(
                    data=request.data, context={"request": request}
                )
                serializer.is_valid(raise_exception=True)
                result = serializer.save(tenant=request.tenant)
                return Response(
                    result_serializer_class(
                        result, context={"request": request}).data,
                    status=status.HTTP_201_CREATED,
                )
        except Student.DoesNotExist:
            return Response(
                {"error": "Student not found"}, status=status.HTTP_404_NOT_FOUND
            )
        except Exception as exc:
            logger.error("Failed to create result: %s", exc, exc_info=True)
            return Response({"error": str(exc)}, status=status.HTTP_400_BAD_REQUEST)

    def handle_update(
        self, request, instance, serializer_class, result_serializer_class, **kwargs
    ):
        try:
            with transaction.atomic():
                if not instance.can_edit(request.user):
                    return Response(
                        {"error": "You do not have permission to edit this result."},
                        status=status.HTTP_403_FORBIDDEN,
                    )
                serializer = serializer_class(
                    instance,
                    data=request.data,
                    partial=kwargs.get("partial", False),
                    context={"request": request},
                )
                serializer.is_valid(raise_exception=True)
                return Response(
                    result_serializer_class(
                        serializer.save(), context={"request": request}
                    ).data
                )
        except Exception as exc:
            logger.error("Failed to update result: %s", exc, exc_info=True)
            return Response({"error": str(exc)}, status=status.HTTP_400_BAD_REQUEST)

    # ── Approve / publish (delegates to model bulk methods, one SQL UPDATE) ───

    def handle_approve(self, request, result, read_serializer_class):
        """
        Single-record approve.  Uses ModelClass.bulk_approve() so the same
        SQL UPDATE path is used for both single and bulk operations.
        Requires _is_admin(user) — consistent with model _ADMIN_ROLES.
        """
        if not _is_results_admin(request.user, result.student):
            return Response(
                {"error": "You do not have permission to approve results."},
                status=status.HTTP_403_FORBIDDEN,
            )
        if result.status == PUBLISHED:
            return Response({"error": "Cannot approve a published result."}, status=400)
        if result.status != DRAFT:
            return Response(
                {"error": f"Cannot approve result with status '{result.status}'."},
                status=400,
            )
        ModelClass = type(result)
        education_level = self._get_education_level(ModelClass)
        ModelClass.bulk_approve(
            ModelClass.objects.filter(pk=result.pk), request.user)
        result.refresh_from_db()
        # Ensure the term report exists and has updated metrics.
        try:
            self._ensure_term_reports_exist(
                [result], ModelClass, education_level)
        except Exception as e:
            logger.warning("Term report update after approve failed: %s", e)
        return Response(
            read_serializer_class(result, context={"request": request}).data
        )

    def handle_publish(self, request, result, read_serializer_class):
        """
        Single-record publish.  Uses ModelClass.bulk_publish() — one UPDATE.
        """
        if not _is_results_admin(request.user, result.student):
            return Response(
                {"error": "You do not have permission to publish results."},
                status=status.HTTP_403_FORBIDDEN,
            )
        if result.status == PUBLISHED:
            return Response({"error": "Result is already published."}, status=400)
        if result.status != APPROVED:
            return Response(
                {
                    "error": f"Only APPROVED results can be published (current: {result.status})."
                },
                status=400,
            )
        ModelClass = type(result)
        education_level = self._get_education_level(ModelClass)
        ModelClass.bulk_publish(
            ModelClass.objects.filter(pk=result.pk), request.user)
        result.refresh_from_db()
        # Ensure the term report exists and has updated metrics.
        try:
            self._ensure_term_reports_exist(
                [result], ModelClass, education_level)
        except Exception as e:
            logger.warning("Term report update after publish failed: %s", e)
        return Response(
            read_serializer_class(result, context={"request": request}).data
        )

    # ── Unpublish (back to draft) ─────────────────────────────────────────────

    @staticmethod
    def _snapshot(queryset):
        """(student, exam_session, subject, class) of each row, read before a change."""
        return list(
            queryset.order_by()
            .values_list(
                "student_id", "exam_session_id", "subject_id",
                "student__student_class_id",
            )
            .distinct()
        )

    def _scoped(self, ModelClass, ids):
        """
        The rows of `ids` this user can see. By primary key, so a teacher's
        DISTINCT visibility queryset can still be updated or deleted.
        """
        visible = self.get_queryset().filter(pk__in=ids).values("pk")
        return ModelClass.objects.filter(
            tenant=self.request.tenant, pk__in=visible)

    def _reopen_term_reports(self, ModelClass, rows, user):
        """
        Send the term reports holding these results back to draft. A report
        parents were shown must not keep changing while a subject on it is
        being corrected; the admin approves and publishes it again after.
        """
        TermReportModel = self._get_term_report_model(ModelClass)
        if not TermReportModel or not rows:
            return 0
        pair_q = Q()
        for student_id, exam_session_id, _, _ in rows:
            pair_q |= Q(student_id=student_id, exam_session_id=exam_session_id)
        return TermReportModel.bulk_unpublish(
            TermReportModel.objects.filter(pair_q, tenant=self.request.tenant), user
        )

    def _resync_after_change(self, ModelClass, rows):
        """
        After results were sent back to draft or deleted: re-rank each
        subject they were in, and re-total and re-rank their term reports,
        so no report keeps figures from a result that changed.
        """
        if not rows:
            return
        for exam_session_id, subject_id, class_id in {
            (es, subj, sc) for _, es, subj, sc in rows if sc
        }:
            group = ModelClass.objects.filter(
                exam_session_id=exam_session_id, subject_id=subject_id,
                student__student_class_id=class_id,
            )
            group.filter(status=DRAFT).exclude(
                subject_position=None).update(subject_position=None)
            ModelClass.bulk_recalculate_positions(
                group.filter(status__in=(APPROVED, PUBLISHED)))

        TermReportModel = self._get_term_report_model(ModelClass)
        if not TermReportModel:
            return
        pair_q = Q()
        for student_id, exam_session_id, _, _ in rows:
            pair_q |= Q(student_id=student_id, exam_session_id=exam_session_id)
        for report in TermReportModel.objects.filter(pair_q):
            report.calculate_metrics()
        for exam_session_id, class_id in {(es, sc) for _, es, _, sc in rows if sc}:
            TermReportModel.bulk_recalculate_positions(
                exam_session=exam_session_id, student_class=class_id)

    def _unpublish(self, request, ids):
        ModelClass = self.get_queryset().model
        qs = self._scoped(ModelClass, ids).filter(status__in=(APPROVED, PUBLISHED))
        rows = self._snapshot(qs)
        with transaction.atomic():
            count = ModelClass.bulk_unpublish(qs, request.user)
            reports = self._reopen_term_reports(ModelClass, rows, request.user)
            self._resync_after_change(ModelClass, rows)
        return count, reports

    @action(detail=True, methods=["post"])
    def unpublish(self, request, pk=None):
        """
        Send one approved or published result back to draft, so the teacher
        can edit or delete it again. Admin roles only.
        """
        result = self.get_object()
        if not _is_results_admin(request.user, result.student):
            return Response(
                {"error": "You do not have permission to unpublish results."},
                status=status.HTTP_403_FORBIDDEN,
            )
        if result.status == DRAFT:
            return Response({"error": "Result is already a draft."}, status=400)
        self._unpublish(request, [result.pk])
        result.refresh_from_db()
        return Response(
            self.get_serializer_class()(result, context={"request": request}).data
        )

    @action(detail=False, methods=["post"], url_path="bulk-unpublish")
    def bulk_unpublish_action(self, request):
        """
        Send a list of approved or published results back to draft. Their
        term reports go back to draft too. Admin roles only.
        """
        if not _is_results_admin(request.user):
            return Response(
                {"error": "You do not have permission to unpublish results."},
                status=status.HTTP_403_FORBIDDEN,
            )
        ser = BulkPublishSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        try:
            count, reports = self._unpublish(
                request, ser.validated_data["result_ids"])
        except PermissionDenied as exc:
            return Response({"error": str(exc)}, status=status.HTTP_403_FORBIDDEN)
        return Response({"unpublished_count": count, "reopened_reports": reports})

    # ── component-scores action ───────────────────────────────────────────────

    @action(detail=True, methods=["post"], url_path="component-scores")
    def component_scores(self, request, pk=None):
        """
        POST {component_id, score} pairs for this result.
        Upserts ComponentScore rows and re-triggers calculate_scores().
        """
        result = self.get_object()
        if not result.can_edit(request.user):
            return Response(
                {"error": "You do not have permission to edit scores for this result."},
                status=status.HTTP_403_FORBIDDEN,
            )
        serializer = ResultComponentScoresSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        try:
            updated = serializer.save(result_instance=result)
            # The grade may have changed: an automatic remark follows it,
            # a teacher's own remark stays.
            remark = _resolve_subject_remark(
                None, updated.teacher_remark, getattr(updated, "grade", ""),
                getattr(updated, "total_score", None), updated.grading_system_id)
            if remark != updated.teacher_remark:
                updated.teacher_remark = remark
                updated.save(update_fields=["teacher_remark"])
            return Response(
                self.get_serializer_class()(
                    updated, context={"request": request}).data
            )
        except Exception as exc:
            logger.error("Failed to save component scores: %s",
                         exc, exc_info=True)
            return Response({"error": str(exc)}, status=400)

    # ── destroy — delegates to model can_delete ───────────────────────────────

    def destroy(self, request, *args, **kwargs):
        instance = self.get_object()
        if not instance.can_delete(request.user):
            return Response(
                {"error": "You do not have permission to delete this result."},
                status=status.HTTP_403_FORBIDDEN,
            )
        ModelClass = type(instance)
        rows = self._snapshot(ModelClass.objects.filter(pk=instance.pk))
        with transaction.atomic():
            subject_name = getattr(
                getattr(instance, "subject", None), "name", "N/A")
            student_name = getattr(instance.student, "full_name", "Unknown")
            instance.delete()
            # The deleted score must leave the report's total, average and
            # positions, and the subject's ranking, not linger in them.
            self._resync_after_change(ModelClass, rows)
        return Response(
            {
                "message": f"Result for {student_name} in {subject_name} deleted successfully."
            },
            status=status.HTTP_204_NO_CONTENT,
        )

    # ── bulk_record_component_scores ─────────────────────────────────────────

    @action(detail=False, methods=["post"], url_path="bulk-record-scores")
    def bulk_record_component_scores(self, request):
        """
        Get-or-create a result row for each entry, then upsert component scores.
        Unlike bulk_create, this succeeds whether the result already exists or not.
        """
        results_data = request.data.get("results", [])
        ModelClass = self.get_queryset().model
        education_level = self._get_education_level(ModelClass)

        _FK_MAP = {
            SeniorSecondaryResult: "senior_result",
            JuniorSecondaryResult: "junior_result",
            PrimaryResult: "primary_result",
            NurseryResult: "nursery_result",
        }
        fk_name = _FK_MAP.get(ModelClass)
        if not fk_name:
            return Response({"error": "Unsupported result type."}, status=400)

        errors = []
        validated = []

        # Every component this payload names, in one query (validation used
        # to fetch each one per score: 2 x 40 pupils = 80 queries a class).
        component_map = {}
        wanted = set()
        for raw in results_data:
            for sc in (raw.get("scores") or []) if isinstance(raw, dict) else []:
                try:
                    wanted.add(int(sc.get("component_id")))
                except (TypeError, ValueError, AttributeError):
                    pass
        if wanted:
            component_map = {
                c.id: c for c in AssessmentComponent.objects.filter(id__in=wanted)}

        for i, raw in enumerate(results_data):
            item = dict(raw) if not isinstance(raw, dict) else raw.copy()
            scores_data = item.pop("scores", [])
            student_id = item.get("student")
            subject_id = item.get("subject")
            exam_session_id = item.get("exam_session")

            if not student_id or not exam_session_id:
                errors.append(
                    {"index": i, "errors": "student and exam_session are required"}
                )
                continue

            score_errors = _validate_component_scores(
                scores_data, education_level, components=component_map)
            if score_errors:
                errors.append({"index": i, "errors": score_errors})
                continue

            # None = no remark sent (keep a teacher's own); "" = work it out.
            teacher_remark = item.get("teacher_remark")
            grading_system_id = item.get("grading_system")
            validated.append((student_id, subject_id, exam_session_id,
                             scores_data, teacher_remark, grading_system_id))

        # A pupil's scores belong to their own level. Saving a promoted SS1
        # pupil's scores as Junior Secondary results gave them a second,
        # Junior Secondary term report beside their Senior Secondary one.
        for i, student in _wrong_level_students(
            [(i, v[0]) for i, v in enumerate(validated)], education_level
        ):
            errors.append({
                "index": i,
                "errors": (
                    f"{student.full_name} is in {student.student_class or 'another class'}, "
                    f"not {education_level.replace('_', ' ').title()}. Record their "
                    "scores under their own class."
                ),
            })

        if errors:
            return _error_response("Validation failed. No scores were saved.", errors)

        tenant = getattr(request, "tenant", None)

        # A teacher saves a whole class at once: pupils whose result is
        # approved or published are left as they are, and named, so the
        # rest of the class can still be saved.
        locked = locked_results(
            request.user, ModelClass, tenant, [v[:3] for v in validated])
        skipped = []
        if locked:
            if len(locked) == len(validated):
                return Response({"detail": SCORES_LOCKED}, status=403)
            skipped = [s.full_name for s in Student.objects.filter(
                tenant=tenant, pk__in={validated[i][0] for i in locked}
            ).select_related("user")]
            validated = [v for i, v in enumerate(validated) if i not in locked]

        # Grading systems (with their grades) for every entry, loaded once:
        # grading each result and picking its remark read them per result.
        from result.models import GradingSystem as GS
        _default_gs = (
            GS.objects.filter(is_active=True, tenant=tenant)
            .order_by("id")
            .first()
        )
        default_grading_system_id = _default_gs.id if _default_gs else None
        gs_ids = {v[5] for v in validated if v[5]}
        if default_grading_system_id:
            gs_ids.add(default_grading_system_id)
        gs_map = {g.id: g for g in GS.objects.filter(id__in=gs_ids)
                  .prefetch_related("grades")}

        def _key(student_id, subject_id, exam_session_id):
            return (str(student_id), str(subject_id) if subject_id else None,
                    str(exam_session_id))

        try:
            with transaction.atomic():
                # The rows these entries name, in one query; a pair with
                # more than one row goes through get_or_create as before, so
                # it still fails the way it always did.
                existing, dupes = {}, set()
                with_subject = [v for v in validated if v[1]]
                if with_subject:
                    for r in ModelClass.objects.filter(
                        tenant=tenant,
                        student_id__in={v[0] for v in with_subject},
                        subject_id__in={v[1] for v in with_subject},
                        exam_session_id__in={v[2] for v in with_subject},
                    ):
                        k = _key(r.student_id, r.subject_id, r.exam_session_id)
                        if k in existing:
                            dupes.add(k)
                        existing[k] = r

                entries = []
                for student_id, subject_id, exam_session_id, scores_data, teacher_remark, grading_system_id in validated:
                    # Resolve grading system — required for new rows (NOT NULL constraint).
                    # Use the provided ID first; fall back to the tenant's first active system.
                    if not grading_system_id:
                        grading_system_id = default_grading_system_id
                    k = _key(student_id, subject_id, exam_session_id)
                    result = existing.get(k) if subject_id and k not in dupes else None
                    if result is None:
                        lookup = {
                            "tenant": tenant,
                            "student_id": student_id,
                            "exam_session_id": exam_session_id,
                        }
                        if subject_id:
                            lookup["subject_id"] = subject_id
                        defaults = {}
                        if grading_system_id:
                            defaults["grading_system_id"] = grading_system_id
                        result, _ = ModelClass.objects.get_or_create(
                            **lookup, defaults=defaults)
                        existing[k] = result
                    if tenant is not None and result.tenant_id == tenant.id:
                        result.tenant = tenant
                    entries.append((result, scores_data, teacher_remark))

                # Scores: every existing one for these results in one query,
                # then one bulk write (update_or_create was 2 queries a score).
                ids = [r.pk for r, _, _ in entries]
                score_rows = {
                    (getattr(cs, f"{fk_name}_id"), cs.component_id): cs
                    for cs in ComponentScore.objects.filter(**{f"{fk_name}_id__in": ids})
                }
                to_update, to_create = {}, {}
                for result, scores_data, _ in entries:
                    for sc in scores_data:
                        component = component_map.get(sc["component_id"])
                        if component is None:
                            try:
                                component = component_map.get(int(sc["component_id"]))
                            except (TypeError, ValueError):
                                component = None
                        if component is None:
                            raise AssessmentComponent.DoesNotExist(
                                f"AssessmentComponent {sc['component_id']} not found"
                            )
                        score = Decimal(str(sc["score"]))
                        pair = (result.pk, component.id)
                        cs = score_rows.get(pair) or to_create.get(pair)
                        if cs is None:
                            cs = ComponentScore(**{fk_name: result}, component=component,
                                                score=score, tenant=tenant)
                            cs.clean()
                            to_create[pair] = cs
                        else:
                            cs.score, cs.tenant = score, tenant
                            cs.component = component
                            cs.clean()
                            if pair in score_rows:
                                to_update[pair] = cs
                if to_create:
                    ComponentScore.objects.bulk_create(to_create.values(), batch_size=500)
                if to_update:
                    ComponentScore.objects.bulk_update(
                        to_update.values(), ["score", "tenant"], batch_size=500)
                # Components left blank get 0, so the report's columns line
                # up; the teacher can still fill them.
                scored_ids = [r.pk for r, sd, _ in entries if sd]
                if scored_ids:
                    fill_missing_component_scores(ModelClass, scored_ids)

                # Each result's scores as now stored, in one query.
                by_result = {}
                for cs in ComponentScore.objects.filter(
                        **{f"{fk_name}_id__in": ids}).select_related("component"):
                    by_result.setdefault(getattr(cs, f"{fk_name}_id"), []).append(
                        (cs.score, cs.component))

                count = 0
                saved_results = []  # collect to ensure term reports exist after the loop
                scale_cache = {}  # grading system id -> its own remark texts
                for result, scores_data, teacher_remark in entries:
                    gs = gs_map.get(result.grading_system_id)
                    if gs is not None:
                        result.grading_system = gs
                    result.apply_component_scores(by_result.get(result.pk, []))
                    result.determine_grade()
                    gs_id = result.grading_system_id
                    if gs_id not in scale_cache:
                        scale_cache[gs_id] = _scale_texts(gs_id)
                    grades = (list(gs.grades.all()) if gs is not None else None)
                    result.teacher_remark = _resolve_subject_remark(
                        teacher_remark, result.teacher_remark, result.grade,
                        result.total_score, gs_id, scale_cache[gs_id], grades=grades)
                    result.save(
                        update_fields=[*result.SCORE_FIELDS, "teacher_remark"],
                        recalculate=False)

                    saved_results.append(result)

                    count += 1

                # Ensure every saved result has a term report linked.
                # _ensure_term_reports_exist handles get_or_create of the term
                # report, back-fills any un-linked results, and calls
                # term_report.calculate_metrics() so totals are correct.
                try:
                    self._ensure_term_reports_exist(
                        saved_results, ModelClass, education_level)
                except Exception as tr_exc:
                    logger.warning(
                        "bulk_record_component_scores: _ensure_term_reports_exist failed: %s",
                        tr_exc,
                    )

            return Response(
                {"message":
                    f"Scores recorded for {count} result(s)", "count": count,
                 "skipped_locked": skipped}
            )
        except Exception as exc:
            logger.error("bulk_record_component_scores failed: %s",
                         exc, exc_info=True)
            return Response({"error": str(exc)}, status=400)

    # ── bulk_create ───────────────────────────────────────────────────────────

    def _get_education_level(self, ModelClass):
        return {v: k for k, v in _RESULT_MODEL_MAP.items()}.get(ModelClass, "UNKNOWN")

    def _get_term_report_model(self, ModelClass):
        return _TERM_REPORT_MODEL_MAP.get(self._get_education_level(ModelClass))

    def _get_exam_session(self, exam_session_id):
        if not hasattr(self, "_exam_session_cache"):
            self._exam_session_cache = {}
        if exam_session_id not in self._exam_session_cache:
            self._exam_session_cache[exam_session_id] = ExamSession.objects.get(tenant=self.request.tenant, 
                id=exam_session_id
            )
        return self._exam_session_cache[exam_session_id]

    def _ensure_term_reports_exist(self, created_results, ModelClass, education_level):
        TermReportModel = self._get_term_report_model(ModelClass)
        if not TermReportModel:
            return
        # Resolve tenant from request, not from obj (obj.tenant may be None on new rows)
        tenant = getattr(self.request, "tenant", None)
        firsts = {}
        for obj in created_results:
            firsts.setdefault((obj.student_id, obj.exam_session_id), obj)
        if not firsts:
            return
        # A class's reports, the results not yet linked to one, and the
        # metrics, each in one go: this ran ~7 queries per pupil.
        student_ids = {p[0] for p in firsts}
        session_ids = {p[1] for p in firsts}
        found, dupes = {}, set()
        for r in TermReportModel.objects.filter(
                student_id__in=student_ids, exam_session_id__in=session_ids):
            pair = (r.student_id, r.exam_session_id)
            if pair in found:
                dupes.add(pair)
            found[pair] = r
        unlinked = set(
            ModelClass.objects.filter(
                student_id__in=student_ids, exam_session_id__in=session_ids,
                term_report__isnull=True,
            ).values_list("student_id", "exam_session_id").distinct()
        )
        reports = []
        for pair, obj in firsts.items():
            term_report = found.get(pair) if pair not in dupes else None
            if term_report is None:
                defaults = {
                    "status": DRAFT,
                    "is_published": False,
                    "tenant": obj.tenant or tenant,  # ← fallback to request.tenant
                }
                if ModelClass == SeniorSecondaryResult and getattr(obj, "stream", None):
                    defaults["stream"] = obj.stream
                term_report, _ = TermReportModel.objects.get_or_create(
                    student_id=obj.student_id,
                    exam_session_id=obj.exam_session_id,
                    defaults=defaults,
                )
            if pair in unlinked:
                ModelClass.objects.filter(
                    student_id=obj.student_id,
                    exam_session_id=obj.exam_session_id,
                    term_report__isnull=True,
                ).update(term_report=term_report)
            reports.append(term_report)
        # Nursery works its report out its own way; the others share the
        # bulk version of calculate_metrics().
        if TermReportModel.calculate_metrics.__qualname__ == "TermReportFields.calculate_metrics":
            TermReportModel.bulk_calculate_metrics(
                TermReportModel.objects.filter(pk__in=[r.pk for r in reports]))
        else:
            for term_report in reports:
                term_report.calculate_metrics()

    @action(detail=False, methods=["post"])
    def bulk_create(self, request):
        """
        Two-phase bulk result creation.

        Phase 1: validate all rows — fail fast, nothing written.
        Phase 2: bulk_create result rows, then call ModelClass.bulk_record()
                 for ComponentScore creation + score recalculation in two SQL
                 statements (one aggregate, one bulk_update).
        Positions recalculated with SQL RANK() via bulk_recalculate_positions().
        """
        _serializer_map = {
            SENIOR_SECONDARY: SeniorSecondaryResultCreateUpdateSerializer,
            JUNIOR_SECONDARY: JuniorSecondaryResultCreateUpdateSerializer,
            PRIMARY: PrimaryResultCreateUpdateSerializer,
            NURSERY: NurseryResultCreateUpdateSerializer,
        }

        results_data = request.data.get("results", [])
        ModelClass = self.get_queryset().model
        education_level = self._get_education_level(ModelClass)
        is_nursery = ModelClass == NurseryResult
        CreateUpdateSerializer = _serializer_map.get(
            education_level, self.get_serializer_class()
        )

        # Duplicate-detection set. Scope it to the current tenant AND to the
        # exam sessions actually present in the payload — an unscoped
        # values_list() here pulled every result row for every school on the
        # platform into memory on each upload, which was both a tenant leak
        # and the main driver of the out-of-memory restarts.
        tenant = getattr(request, "tenant", None)
        payload_session_ids = {
            raw.get("exam_session")
            for raw in results_data
            if isinstance(raw, dict) and raw.get("exam_session")
        }

        existing_qs = ModelClass.objects.all()
        if tenant is not None:
            existing_qs = existing_qs.filter(tenant=tenant)
        if payload_session_ids:
            existing_qs = existing_qs.filter(
                exam_session_id__in=payload_session_ids)

        existing_keys = set(
            existing_qs.values_list(
                "student_id", "subject_id", "exam_session_id"
            )
        )

        errors = []
        validated_instances = []
        seen_keys = set()

        for i, raw in enumerate(results_data):
            item = dict(raw) if not isinstance(raw, dict) else raw.copy()
            scores_data = item.pop("scores", [])

            serializer = CreateUpdateSerializer(
                data=item, context={"request": request})
            if not serializer.is_valid():
                errors.append(
                    {"index": i, "errors": serializer.errors, "data": item})
                continue

            data = serializer.validated_data
            key = (
                data["student"].id,
                data.get("subject", {}).id if data.get("subject") else None,
                data["exam_session"].id,
            )
            if key in seen_keys:
                errors.append(
                    {"index": i, "errors": "Duplicate entry in submitted data"}
                )
                continue
            if key in existing_keys:
                errors.append(
                    {"index": i, "errors": "Result already exists in database"}
                )
                continue
            seen_keys.add(key)

            score_errors = _validate_component_scores(
                scores_data, education_level)
            if score_errors:
                errors.append({"index": i, "errors": score_errors})
                continue

            instance = ModelClass(**data)
            if is_nursery:
                _calculate_nursery_scores(instance)
            validated_instances.append((instance, scores_data))

        if not errors:
            for i in sorted(locked_results(request.user, ModelClass, tenant, [
                (inst.student_id, inst.subject_id, inst.exam_session_id)
                for inst, _ in validated_instances
            ])):
                errors.append({"index": i, "errors": SCORES_LOCKED})

        if errors:
            return _error_response("Validation failed. No results were saved.", errors)

        try:
            with transaction.atomic():
                raw_instances = [inst for inst, _ in validated_instances]
                for instance, _ in validated_instances:
                    if not instance.tenant_id:
                        instance.tenant = tenant
                created_results = ModelClass.objects.bulk_create(
                    raw_instances, batch_size=500
                )

                if any(scores for _, scores in validated_instances):
                    # Build entries list for bulk_record: map each created result to its scores.
                    # created_results[i] corresponds to validated_instances[i].
                    entries = []
                    for result, scores in zip(created_results, validated_instances):
                        _, scores_data = scores
                        for s in scores_data:
                            entries.append(
                                {
                                    "result_id": result.pk,
                                    "component_id": s["component_id"],
                                    "score": s["score"],
                                }
                            )
                    if entries:
                        ModelClass.bulk_record(entries, request.user)
                        fill_missing_component_scores(
                            ModelClass,
                            [r.pk for r, (_, scores) in zip(created_results, validated_instances) if scores],
                        )
                # Results sent without scores are worked out too: zeros for
                # the component levels, a Nursery result's directly-entered
                # marks (whose total_score bulk_create left at 0).
                unscored = [r.pk for r, (_, scores) in zip(created_results, validated_instances) if not scores]
                if unscored:
                    ModelClass._bulk_recalculate_scores(
                        ModelClass.objects.filter(pk__in=unscored))

                self._ensure_term_reports_exist(
                    created_results, ModelClass, education_level
                )

                # Recalculate positions with SQL RANK() — no Python sort.
                class_groups = set()
                subject_groups = set()
                for obj in created_results:
                    sc = obj.student.student_class
                    class_groups.add((obj.exam_session_id, sc))
                    subject_groups.add((obj.exam_session_id, obj.subject_id, sc))

                # One subject at a time: ranking the whole class's results
                # together mixed every subject into one list of positions.
                for esid, subject_id, sc in subject_groups:
                    qs = ModelClass.objects.filter(
                        exam_session_id=esid,
                        subject_id=subject_id,
                        student__student_class=sc,
                        status__in=(APPROVED, PUBLISHED),
                    )
                    ModelClass.bulk_recalculate_positions(qs)

                TermReportModel = self._get_term_report_model(ModelClass)
                if TermReportModel:
                    for esid, sc in class_groups:
                        TermReportModel.bulk_recalculate_positions(
                            exam_session=self._get_exam_session(esid),
                            student_class=sc,
                            education_level=(
                                sc.education_level.level_type
                                if sc and sc.education_level
                                else None
                            ),
                        )

            return Response(
                {
                    "message": f"Successfully created {len(created_results)} results",
                    "results": self.get_serializer(
                        created_results, many=True, context={"request": request}
                    ).data,
                },
                status=status.HTTP_201_CREATED,
            )
        except Exception as exc:
            logger.error("Bulk create failed: %s", exc, exc_info=True)
            return Response(
                {
                    "error": "Bulk upload failed. No results were saved.",
                    "details": str(exc),
                },
                status=status.HTTP_400_BAD_REQUEST,
            )

    # ── Bulk approve / publish / delete (new model methods) ───────────────────

    @action(detail=False, methods=["post"], url_path="bulk-approve")
    def bulk_approve(self, request):
        """
        Approve a list of results in one SQL UPDATE.
        Admin roles only. Only DRAFT rows are advanced.
        """
        ser = BulkApproveSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        result_ids = ser.validated_data["result_ids"]
        ModelClass = self.get_queryset().model
        education_level = self._get_education_level(ModelClass)
        try:
            qs = ModelClass.objects.filter(tenant=request.tenant, pk__in=result_ids)
            count = ModelClass.bulk_approve(qs, request.user)
            # Ensure term reports exist and metrics are current.
            affected = list(ModelClass.objects.filter(tenant=request.tenant, pk__in=result_ids))
            try:
                self._ensure_term_reports_exist(
                    affected, ModelClass, education_level)
            except Exception as te:
                logger.warning(
                    "Term report update after bulk_approve failed: %s", te)
            return Response(
                {"approved_count": count, "result_ids": [
                    str(i) for i in result_ids]}
            )
        except PermissionError as exc:
            return Response({"error": str(exc)}, status=status.HTTP_403_FORBIDDEN)
        except Exception as exc:
            logger.error("bulk_approve failed: %s", exc, exc_info=True)
            return Response({"error": str(exc)}, status=400)

    @action(detail=False, methods=["post"], url_path="bulk-publish")
    def bulk_publish_action(self, request):
        """
        Publish a list of APPROVED results in one SQL UPDATE.
        Admin roles only.
        """
        ser = BulkPublishSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        result_ids = ser.validated_data["result_ids"]
        ModelClass = self.get_queryset().model
        education_level = self._get_education_level(ModelClass)
        try:
            count = ModelClass.bulk_publish(
                ModelClass.objects.filter(tenant=request.tenant, pk__in=result_ids), request.user
            )
            # Ensure term reports exist and metrics are current.
            affected = list(ModelClass.objects.filter(tenant=request.tenant, pk__in=result_ids))
            try:
                self._ensure_term_reports_exist(
                    affected, ModelClass, education_level)
            except Exception as te:
                logger.warning(
                    "Term report update after bulk_publish failed: %s", te)
            return Response(
                {"published_count": count, "result_ids": [
                    str(i) for i in result_ids]}
            )
        except PermissionError as exc:
            return Response({"error": str(exc)}, status=status.HTTP_403_FORBIDDEN)
        except Exception as exc:
            logger.error("bulk_publish_action failed: %s", exc, exc_info=True)
            return Response({"error": str(exc)}, status=400)

    @action(detail=False, methods=["post"], url_path="bulk-delete")
    def bulk_delete_action(self, request):
        """
        Delete results the user is permitted to delete.
        Admin → any status. Teachers → DRAFT only.
        """
        ser = BulkDeleteSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        result_ids = ser.validated_data["result_ids"]
        ModelClass = self.get_queryset().model
        try:
            qs = self._scoped(ModelClass, result_ids)
            found = list(qs.values_list(
                "pk", "student_id", "subject_id", "exam_session_id"))
            locked = locked_results(
                request.user, ModelClass, request.tenant, [f[1:] for f in found])
            if locked:
                qs = qs.exclude(pk__in=[found[i][0] for i in locked])
            rows = self._snapshot(qs)
            with transaction.atomic():
                # Count result rows only: delete() also counts the
                # component scores that cascade with them.
                before = ModelClass.objects.filter(pk__in=result_ids).count()
                ModelClass.bulk_delete(qs, request.user)
                deleted_count = before - ModelClass.objects.filter(
                    pk__in=result_ids).count()
                self._resync_after_change(ModelClass, rows)
            return Response({"deleted_count": deleted_count})
        except Exception as exc:
            logger.error("bulk_delete_action failed: %s", exc, exc_info=True)
            return Response({"error": str(exc)}, status=400)

    # ── Statistics ─────────────────────────────────────────────────────────────

    @action(detail=False, methods=["get"])
    def class_statistics(self, request):
        filters_q = {"status__in": [APPROVED, PUBLISHED]}
        if es := request.query_params.get("exam_session"):
            filters_q["exam_session"] = es
        if sc := request.query_params.get("student_class"):
            filters_q["student__student_class_id"] = sc
        if subj := request.query_params.get("subject"):
            filters_q["subject"] = subj

        results = self.get_queryset().filter(**filters_q)
        if not results.exists():
            return Response({"error": "No results found"}, status=404)

        agg = results.aggregate(
            avg=Avg("total_score"), high=Max("total_score"), low=Min("total_score")
        )
        total = results.count()
        return Response(
            {
                "total_students": total,
                "class_average": float(agg["avg"] or 0),
                "highest_score": agg["high"] or 0,
                "lowest_score": agg["low"] or 0,
                "students_passed": results.filter(is_passed=True).count(),
                "students_failed": results.filter(is_passed=False).count(),
            }
        )

    @action(detail=False, methods=["get"])
    def grade_distribution(self, request):
        filters_q = {"status__in": [APPROVED, PUBLISHED]}
        if es := request.query_params.get("exam_session"):
            filters_q["exam_session"] = es
        if sc := request.query_params.get("student_class"):
            filters_q["student__student_class_id"] = sc
        return Response(
            list(
                self.get_queryset()
                .filter(**filters_q)
                .values("grade")
                .annotate(count=Count("grade"))
                .order_by("grade")
            )
        )


# ── Senior Secondary Result ───────────────────────────────────────────────────


class SeniorSecondaryResultViewSet(
    TermSessionParamsMixin,
    BaseResultViewSetMixin,
    TeacherPortalCheckMixin,
    SectionFilterMixin,
    viewsets.ModelViewSet,
):
    pagination_class = StandardResultsPagination
    queryset = SeniorSecondaryResult.objects.all().order_by("-created_at")
    permission_classes = [ResultsReadOrStaffWrite]
    filter_backends = [DjangoFilterBackend, filters.SearchFilter]
    filterset_fields = [
        "student",
        "subject",
        "exam_session",
        "status",
        "is_passed",
        "stream",
    ]
    search_fields = [
        "student__user__first_name",
        "student__user__last_name",
        "subject__name",
    ]

    def get_serializer_class(self):
        if self.action in ("create", "update", "partial_update"):
            return SeniorSecondaryResultCreateUpdateSerializer
        return SeniorSecondaryResultSerializer

    def get_queryset(self):
        user = getattr(self.request, "user", None)
        if not user or user.is_anonymous:
            return SeniorSecondaryResult.objects.none()
        qs = _result_qs_base(
            SeniorSecondaryResult,
            extra_selects=("stream", "stream__stream_type_new"),
            tenant=getattr(self.request, "tenant", None),  # ← add this
        ).order_by("-created_at")
        return _apply_role_filter(qs, self, user)

    def get_serializer_context(self):
        ctx = super().get_serializer_context()
        if self.action == "list":
            ctx["skip_permission_flags"] = True
            ctx["skip_enrollment_lookup"] = True
        return ctx

    def create(self, request, *args, **kwargs):
        return self.handle_create(
            request,
            SENIOR_SECONDARY,
            SeniorSecondaryResultCreateUpdateSerializer,
            SeniorSecondaryResultSerializer,
        )

    def update(self, request, *args, **kwargs):
        return self.handle_update(
            request,
            self.get_object(),
            SeniorSecondaryResultCreateUpdateSerializer,
            SeniorSecondaryResultSerializer,
            **kwargs,
        )

    @action(detail=True, methods=["post"])
    def approve(self, request, pk=None):
        return self.handle_approve(
            request, self.get_object(), SeniorSecondaryResultSerializer
        )

    @action(detail=True, methods=["post"])
    def publish(self, request, pk=None):
        return self.handle_publish(
            request, self.get_object(), SeniorSecondaryResultSerializer
        )


# ── Senior Secondary Term Report ──────────────────────────────────────────────


class TermReportUnpublishMixin(PublishedLockMixin):
    """
    ``unpublish`` / ``bulk-unpublish`` on a term-report viewset: send approved
    or published reports, and every subject result on them, back to draft so
    teachers can correct or delete scores again. Admin roles only.
    """

    def _unpublish_reports(self, request, ids):
        ReportModel = self.get_queryset().model
        ResultModel = ReportModel._meta.get_field("subject_results").related_model
        visible = self.get_queryset().filter(pk__in=ids).values("pk")
        reports = ReportModel.objects.filter(tenant=request.tenant, pk__in=visible)
        report_ids = list(reports.values_list("pk", flat=True))
        groups = set(
            reports.order_by().values_list(
                "exam_session_id", "student__student_class_id")
        )
        with transaction.atomic():
            count = ReportModel.bulk_unpublish(
                ReportModel.objects.filter(pk__in=report_ids), request.user)
            result_count = ResultModel.bulk_unpublish(
                ResultModel.objects.filter(term_report_id__in=report_ids), request.user)
            for report in ReportModel.objects.filter(pk__in=report_ids):
                report.calculate_metrics()
            for exam_session_id, class_id in groups:
                if not (exam_session_id and class_id):
                    continue
                in_class = ResultModel.objects.filter(
                    exam_session_id=exam_session_id, student__student_class_id=class_id)
                for subject_id in set(in_class.values_list("subject_id", flat=True)):
                    ResultModel.bulk_recalculate_positions(
                        in_class.filter(subject_id=subject_id,
                                        status__in=(APPROVED, PUBLISHED)))
                ReportModel.bulk_recalculate_positions(
                    exam_session=exam_session_id, student_class=class_id)
        return count, result_count

    @action(detail=True, methods=["post"])
    def unpublish(self, request, pk=None):
        report = self.get_object()
        if not _is_results_admin(request.user, report.student):
            return Response({"error": "Permission denied."}, status=403)
        if report.status == DRAFT:
            return Response({"error": "Report is already a draft."}, status=400)
        _, result_count = self._unpublish_reports(request, [report.pk])
        report.refresh_from_db()
        return Response({
            "message": f"Returned to draft. {result_count} subject result(s) also returned to draft.",
            "data": self.get_serializer_class()(report, context={"request": request}).data,
        })

    @action(detail=False, methods=["post"], url_path="bulk-unpublish")
    def bulk_unpublish_reports(self, request):
        if not _is_results_admin(request.user):
            return Response({"error": "Permission denied."}, status=403)
        ser = BulkPublishSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        try:
            count, result_count = self._unpublish_reports(
                request, ser.validated_data["result_ids"])
        except PermissionDenied as exc:
            return Response({"error": str(exc)}, status=403)
        return Response(
            {"unpublished_reports": count, "unpublished_subject_results": result_count}
        )


class TermReportSummaryListMixin:
    """
    ``?summary=1`` on a term-report list: each report without its subject
    results, plus ``subject_count`` and ``list_average`` worked out in SQL.

    The admin Results page lists 20 reports a level and reloads them after
    every approve or publish. In full, each report carries every subject
    result with its student, subject, session, grading and component scores
    -- about 600 KB read from Postgres (Supabase egress) per level per
    reload. A row in that list shows only the report's average and number
    of subjects; opening a report fetches it in full.
    """

    SUMMARY_PARAM = "summary"
    # A level's own relations its summary rows still print (stream: Senior).
    SUMMARY_EXTRA_PREFETCH = ()

    def _summary_list(self):
        return (getattr(self, "action", None) == "list"
                and self.request.query_params.get(self.SUMMARY_PARAM) in ("1", "true"))

    def _list_average(self):
        """The mean of the report's subject totals, all statuses (drafts included)."""
        return Avg("subject_results__total_score")

    def filter_queryset(self, queryset):
        queryset = super().filter_queryset(queryset)
        if not self._summary_list():
            return queryset
        return (
            queryset.prefetch_related(None)
            .prefetch_related(*_SHARED_REPORT_RELATIONS,
                              *self.SUMMARY_EXTRA_PREFETCH,
                              _active_enrollments_prefetch(), "trait_ratings")
            .annotate(
                subject_count=Count("subject_results", distinct=True),
                list_average=self._list_average(),
            )
        )

    def get_serializer(self, *args, **kwargs):
        serializer = super().get_serializer(*args, **kwargs)
        if self._summary_list():
            report = getattr(serializer, "child", serializer)
            report.fields.pop("subject_results", None)
            report.fields["subject_count"] = serializers.IntegerField(read_only=True)
            report.fields["list_average"] = serializers.DecimalField(
                max_digits=7, decimal_places=2, read_only=True, allow_null=True)
        return serializer


class NurseryTermReportSummaryListMixin(TermReportSummaryListMixin):
    def _list_average(self):
        """Marks obtained over marks obtainable, as a percentage."""
        return ExpressionWrapper(
            Sum("subject_results__mark_obtained") * Value(Decimal("100"))
            / NullIf(Sum("subject_results__max_marks_obtainable"), Value(Decimal("0"))),
            output_field=DecimalField(max_digits=7, decimal_places=2),
        )


class SeniorSecondaryTermReportViewSet(
    TermSessionParamsMixin, TermReportUnpublishMixin, TermReportSummaryListMixin, TeacherPortalCheckMixin, SectionFilterMixin, viewsets.ModelViewSet
):
    pagination_class = StandardResultsPagination
    queryset = SeniorSecondaryTermReport.objects.all().order_by("-created_at")
    permission_classes = [ResultsReadOrStaffWrite]
    filter_backends = [DjangoFilterBackend, filters.SearchFilter]
    # exam_session__term lets the student Academics tab filter by term:
    # it sends ?term=<id>, and DjangoFilterBackend silently ignores
    # unknown params, so the term selector was a no-op.
    filterset_fields = ["student", "exam_session", "exam_session__term",
                        "exam_session__academic_session",
                        "status", "is_published", "stream",
                        "student__student_class", "student__section"]
    search_fields = ["student__user__first_name", "student__user__last_name",
                     "student__user__middle_name", "student__registration_number",
                     "student__student_class__name"]

    def get_serializer_class(self):
        if self.action in ("create", "update", "partial_update"):
            return SeniorSecondaryTermReportCreateUpdateSerializer
        return SeniorSecondaryTermReportSerializer

    def get_serializer_context(self):
        ctx = super().get_serializer_context()
        if self.action == "list":
            ctx["skip_permission_flags"] = True
            ctx["skip_enrollment_lookup"] = True

        return ctx

    SUMMARY_EXTRA_PREFETCH = ("stream__stream_type_new",)

    def get_queryset(self):
        qs = (
            SeniorSecondaryTermReport.objects.all()
            .select_related("student", "student__user")
            .prefetch_related(
                *_SHARED_REPORT_RELATIONS,
                "stream__stream_type_new",
                _active_enrollments_prefetch(),
                # affective_domain / psychomotor_skills filter TraitRating per
                # report per category -- 40 queries for a page of 20.
                "trait_ratings",
                _report_subject_results(SeniorSecondaryResult, "stream__stream_type_new"),
            )
            .order_by("-created_at")
        )
        return _apply_report_role_filter(qs, self, self.request.user)

    @action(detail=True, methods=["post"])
    def approve(self, request, pk=None):
        """
        Approve this report + all its DRAFT subject results.
        Uses BaseTermReport.bulk_approve() — one UPDATE for the report,
        one for the subject results.
        """
        report = self.get_object()
        if not _is_results_admin(request.user):
            return Response({"error": "Permission denied."}, status=403)
        if report.status != DRAFT:
            return Response(
                {"error": f"Cannot approve from status '{report.status}'."}, status=400
            )
        with transaction.atomic():
            SeniorSecondaryTermReport.bulk_approve(
                SeniorSecondaryTermReport.objects.filter(
                    pk=report.pk), request.user
            )
            results_updated = SeniorSecondaryResult.bulk_approve(
                report.subject_results.filter(status=DRAFT), request.user
            )
            report.refresh_from_db()
            report.calculate_metrics()
        report.refresh_from_db()
        return Response(
            {
                "message": f"Approved. {results_updated} subject result(s) also approved.",
                "data": SeniorSecondaryTermReportSerializer(
                    report, context={"request": request}
                ).data,
            }
        )

    @action(detail=True, methods=["post"])
    def publish(self, request, pk=None):
        report = self.get_object()
        if not _is_results_admin(request.user):
            return Response({"error": "Permission denied."}, status=403)
        if report.status not in (DRAFT, APPROVED):
            return Response(
                {"error": f"Cannot publish from status '{report.status}'."}, status=400
            )
        exam_session = report.exam_session
        student_class_id = report.student.student_class_id
        now = timezone.now()
        with transaction.atomic():
            SeniorSecondaryTermReport.objects.filter(pk=report.pk).update(
                status=PUBLISHED,
                is_published=True,
                published_date=now,
                updated_at=now,
            )
            SeniorSecondaryResult.bulk_publish(
                report.subject_results.all(), request.user
            )
            report.refresh_from_db()
            report.calculate_metrics()
            if student_class_id:
                SeniorSecondaryTermReport.bulk_recalculate_positions(
                    exam_session=exam_session,
                    student_class=student_class_id,
                )
        report.refresh_from_db()
        return Response(
            SeniorSecondaryTermReportSerializer(
                report, context={"request": request}
            ).data
        )

    @action(detail=False, methods=["post"], url_path="bulk-approve")
    def bulk_approve_reports(self, request):
        """Approve all DRAFT term reports in a class in one SQL UPDATE."""
        ser = BulkApproveSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        report_ids = ser.validated_data["result_ids"]
        if not _is_results_admin(request.user):
            return Response({"error": "Permission denied."}, status=403)
        with transaction.atomic():
            qs = SeniorSecondaryTermReport.objects.filter(tenant=request.tenant, pk__in=report_ids)
            count = SeniorSecondaryTermReport.bulk_approve(qs, request.user)
            # Cascade approve all DRAFT subject results for these reports.
            result_count = SeniorSecondaryResult.bulk_approve(
                SeniorSecondaryResult.objects.filter(
                    term_report__in=report_ids, status=DRAFT
                ),
                request.user,
            )
            SeniorSecondaryTermReport.bulk_calculate_metrics(qs)
        return Response(
            {"approved_reports": count, "approved_subject_results": result_count}
        )

    @action(detail=False, methods=["post"], url_path="bulk-publish")
    def bulk_publish_reports(self, request):
        """Publish all APPROVED term reports in one SQL UPDATE."""
        ser = BulkPublishSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        report_ids = ser.validated_data["result_ids"]
        if not _is_results_admin(request.user):
            return Response({"error": "Permission denied."}, status=403)
        with transaction.atomic():
            qs = SeniorSecondaryTermReport.objects.filter(tenant=request.tenant, pk__in=report_ids)
            combos = list(qs.values_list("exam_session_id",
                          "student__student_class").order_by().distinct())
            count = SeniorSecondaryTermReport.bulk_publish(qs, request.user)
            result_count = SeniorSecondaryResult.bulk_publish(
                SeniorSecondaryResult.objects.filter(
                    term_report__in=report_ids),
                request.user,
            )
            # One aggregate for every report, not ~5 queries each.
            SeniorSecondaryTermReport.bulk_calculate_metrics(
                SeniorSecondaryTermReport.objects.filter(tenant=request.tenant, pk__in=report_ids))
            for exam_session_id, sc in combos:
                if exam_session_id and sc:
                    es = ExamSession.objects.get(tenant=request.tenant, pk=exam_session_id)
                    SeniorSecondaryTermReport.bulk_recalculate_positions(
                        exam_session=es, student_class=sc,
                    )
        return Response(
            {"published_reports": count, "published_subject_results": result_count}
        )

    @action(detail=False, methods=["post"], url_path="recalculate-positions")
    def recalculate_positions(self, request):
        """Re-rank all APPROVED/PUBLISHED reports for an exam session using SQL RANK()."""
        if not _may_manage_level(request.user, "SENIOR_SECONDARY"):
            return Response({"error": "Permission denied."}, status=403)
        exam_session_id = request.data.get("exam_session")
        if not exam_session_id:
            return Response({"error": "exam_session is required."}, status=400)
        try:
            exam_session = ExamSession.objects.get(
                pk=exam_session_id, tenant=request.tenant
            )
        except ExamSession.DoesNotExist:
            return Response({"error": "Exam session not found."}, status=404)
        student_classes = (
            SeniorSecondaryTermReport.objects.filter(exam_session=exam_session)
            .values_list("student__student_class", flat=True)
            .order_by().distinct()
        )
        count = 0
        all_statuses = (DRAFT, APPROVED, PUBLISHED)
        with transaction.atomic():
            all_reports_qs = SeniorSecondaryTermReport.objects.filter(
                exam_session=exam_session,
            )
            SeniorSecondaryTermReport.bulk_calculate_metrics(all_reports_qs)
            # Recalculate subject positions per class+subject
            subjects = (
                SeniorSecondaryResult.objects.filter(
                    exam_session=exam_session,
                    status__in=(APPROVED, PUBLISHED),
                )
                .values_list("subject_id", "student__student_class")
                .order_by().distinct()
            )
            for subject_id, sc in subjects:
                if subject_id and sc:
                    qs = SeniorSecondaryResult.objects.filter(
                        exam_session=exam_session, subject_id=subject_id,
                        student__student_class=sc, status__in=(
                            APPROVED, PUBLISHED),
                    )
                    SeniorSecondaryResult.bulk_recalculate_positions(qs)
            for sc in student_classes:
                if sc:
                    SeniorSecondaryTermReport.bulk_recalculate_positions(
                        exam_session=exam_session, student_class=sc,
                        statuses=all_statuses,
                    )
                    count += 1
        return Response({"recalculated_groups": count, "exam_session": str(exam_session_id)})


# ── Senior Secondary Session Report ──────────────────────────────────────────


class SeniorSecondarySessionReportViewSet(
    PublishedLockMixin,
    TeacherPortalCheckMixin, SectionFilterMixin, viewsets.ModelViewSet
):
    queryset = SeniorSecondarySessionReport.objects.all().order_by("-created_at")
    permission_classes = [ResultsReadOrStaffWrite]
    filter_backends = [DjangoFilterBackend, filters.SearchFilter]
    filterset_fields = [
        "student",
        "academic_session",
        "status",
        "is_published",
        "stream",
    ]
    search_fields = ["student__user__first_name", "student__user__last_name"]

    def get_serializer_class(self):
        if self.action in ("create", "update", "partial_update"):
            return SeniorSecondarySessionReportCreateUpdateSerializer
        return SeniorSecondarySessionReportSerializer

    def get_serializer_context(self):
        ctx = super().get_serializer_context()
        if self.action == "list":
            ctx["skip_permission_flags"] = True
            ctx["skip_enrollment_lookup"] = True
        return ctx

    def get_queryset(self):
        qs = (
            SeniorSecondarySessionReport.objects.all()
            .select_related(
                "student",
                "student__user",
                "student__student_class__education_level",
                "academic_session",
                "stream",
                "stream__stream_type_new",
                "published_by",
                "approved_by",
            )
            .order_by("-created_at")
        )
        return _apply_report_role_filter(qs, self, self.request.user)

    @action(detail=True, methods=["post"])
    def compute(self, request, pk=None):
        """Re-compute session totals from approved term reports."""
        report = self.get_object()
        try:
            report.compute_from_term_reports()
            return Response(
                SeniorSecondarySessionReportSerializer(
                    report, context={"request": request}
                ).data
            )
        except Exception as exc:
            return Response({"error": str(exc)}, status=400)

    @action(detail=True, methods=["post"])
    def approve(self, request, pk=None):
        report = self.get_object()
        if not _is_results_admin(request.user):
            return Response({"error": "Permission denied."}, status=403)
        if report.status != DRAFT:
            return Response(
                {"error": f"Cannot approve from status '{report.status}'."}, status=400
            )
        SeniorSecondarySessionReport.bulk_approve(
            SeniorSecondarySessionReport.objects.filter(
                pk=report.pk), request.user
        )
        report.refresh_from_db()
        return Response(
            SeniorSecondarySessionReportSerializer(
                report, context={"request": request}
            ).data
        )

    @action(detail=True, methods=["post"])
    def publish(self, request, pk=None):
        """Delegates to model publish() — targeted update_fields save."""
        report = self.get_object()
        if not _is_results_admin(request.user):
            return Response({"error": "Permission denied."}, status=403)
        if report.status not in (DRAFT, APPROVED):
            return Response(
                {"error": f"Cannot publish from status '{report.status}'."}, status=400
            )
        report.publish(request.user)
        return Response(
            SeniorSecondarySessionReportSerializer(
                report, context={"request": request}
            ).data
        )


# ── Junior Secondary Result ───────────────────────────────────────────────────


class JuniorSecondaryResultViewSet(
    TermSessionParamsMixin,
    BaseResultViewSetMixin,
    TeacherPortalCheckMixin,
    SectionFilterMixin,
    viewsets.ModelViewSet,
):
    pagination_class = StandardResultsPagination
    queryset = JuniorSecondaryResult.objects.all().order_by("-created_at")
    permission_classes = [ResultsReadOrStaffWrite]
    filter_backends = [DjangoFilterBackend, filters.SearchFilter]
    filterset_fields = ["student", "subject",
                        "exam_session", "status", "is_passed"]
    search_fields = [
        "student__user__first_name",
        "student__user__last_name",
        "subject__name",
    ]

    def get_serializer_class(self):
        if self.action in ("create", "update", "partial_update"):
            return JuniorSecondaryResultCreateUpdateSerializer
        return JuniorSecondaryResultSerializer

    def get_serializer_context(self):
        ctx = super().get_serializer_context()
        if self.action == "list":
            ctx["skip_permission_flags"] = True
            ctx["skip_enrollment_lookup"] = True
        return ctx

    def get_queryset(self):
        user = self.request.user
        qs = (
            _result_qs_base(JuniorSecondaryResult, tenant=getattr(
                self.request, "tenant", None),)
            .order_by("-created_at")
        )
        return _apply_role_filter(qs, self, user)

    def create(self, request, *args, **kwargs):
        return self.handle_create(
            request,
            JUNIOR_SECONDARY,
            JuniorSecondaryResultCreateUpdateSerializer,
            JuniorSecondaryResultSerializer,
        )

    def update(self, request, *args, **kwargs):
        instance = JuniorSecondaryResult.objects.select_related(
            "student__student_class__education_level"
        ).get(pk=self.get_object().pk)
        student_id = request.data.get("student")
        if student_id:
            try:
                student = Student.objects.select_related(
                    "student_class__education_level"
                ).get(id=student_id)
                if student.education_level != JUNIOR_SECONDARY:
                    return Response(
                        {
                            "error": f"Expected JUNIOR_SECONDARY, got {student.education_level}."
                        },
                        status=400,
                    )
            except Student.DoesNotExist:
                return Response({"error": "Student not found"}, status=404)
        return self.handle_update(
            request,
            instance,
            JuniorSecondaryResultCreateUpdateSerializer,
            JuniorSecondaryResultSerializer,
            **kwargs,
        )

    @action(detail=True, methods=["post"])
    def approve(self, request, pk=None):
        return self.handle_approve(
            request, self.get_object(), JuniorSecondaryResultSerializer
        )

    @action(detail=True, methods=["post"])
    def publish(self, request, pk=None):
        return self.handle_publish(
            request, self.get_object(), JuniorSecondaryResultSerializer
        )


# ── Junior Secondary Term Report ──────────────────────────────────────────────


class JuniorSecondaryTermReportViewSet(
    TermSessionParamsMixin, TermReportUnpublishMixin, TermReportSummaryListMixin, TeacherPortalCheckMixin, SectionFilterMixin, viewsets.ModelViewSet
):
    pagination_class = StandardResultsPagination
    queryset = JuniorSecondaryTermReport.objects.all().order_by("-created_at")
    permission_classes = [ResultsReadOrStaffWrite]
    filter_backends = [DjangoFilterBackend, filters.SearchFilter]
    # exam_session__term lets the student Academics tab filter by term:
    # it sends ?term=<id>, and DjangoFilterBackend silently ignores
    # unknown params, so the term selector was a no-op.
    filterset_fields = ["student", "exam_session", "exam_session__term",
                        "exam_session__academic_session",
                        "status", "is_published",
                        "student__student_class", "student__section"]
    search_fields = ["student__user__first_name", "student__user__last_name",
                     "student__user__middle_name", "student__registration_number",
                     "student__student_class__name"]

    def get_serializer_class(self):
        if self.action in ("create", "update", "partial_update"):
            return JuniorSecondaryTermReportCreateUpdateSerializer
        return JuniorSecondaryTermReportSerializer

    def get_serializer_context(self):
        ctx = super().get_serializer_context()
        if self.action == "list":
            ctx["skip_permission_flags"] = True
            ctx["skip_enrollment_lookup"] = True
        return ctx

    def get_queryset(self):
        qs = (
            JuniorSecondaryTermReport.objects.all()
            .select_related("student", "student__user")
            .prefetch_related(
                *_SHARED_REPORT_RELATIONS,
                _active_enrollments_prefetch(),
                # affective_domain / psychomotor_skills filter TraitRating per
                # report per category -- 40 queries for a page of 20.
                "trait_ratings",
                _report_subject_results(JuniorSecondaryResult),
            )
            .order_by("-created_at")
        )
        return _apply_report_role_filter(qs, self, self.request.user)

    @action(detail=True, methods=["post"])
    def approve(self, request, pk=None):
        report = self.get_object()
        if not _is_results_admin(request.user):
            return Response({"error": "Permission denied."}, status=403)
        if report.status != DRAFT:
            return Response(
                {"error": f"Cannot approve from status '{report.status}'."}, status=400
            )
        with transaction.atomic():
            JuniorSecondaryTermReport.bulk_approve(
                JuniorSecondaryTermReport.objects.filter(
                    pk=report.pk), request.user
            )
            results_updated = JuniorSecondaryResult.bulk_approve(
                report.subject_results.filter(status=DRAFT), request.user
            )
            report.refresh_from_db()
            report.calculate_metrics()
        report.refresh_from_db()
        return Response(
            {
                "message": f"Approved. {results_updated} subject result(s) also approved.",
                "data": JuniorSecondaryTermReportSerializer(
                    report, context={"request": request}
                ).data,
            }
        )

    @action(detail=True, methods=["post"])
    def publish(self, request, pk=None):
        report = self.get_object()
        if not _is_results_admin(request.user):
            return Response({"error": "Permission denied."}, status=403)
        if report.status not in (DRAFT, APPROVED):
            return Response(
                {"error": f"Cannot publish from status '{report.status}'."}, status=400
            )
        exam_session = report.exam_session
        student_class_id = report.student.student_class_id
        now = timezone.now()
        with transaction.atomic():
            JuniorSecondaryTermReport.objects.filter(pk=report.pk).update(
                status=PUBLISHED,
                is_published=True,
                published_date=now,
                updated_at=now,
            )
            JuniorSecondaryResult.bulk_publish(
                report.subject_results.all(), request.user
            )
            report.refresh_from_db()
            report.calculate_metrics()
            if student_class_id:
                JuniorSecondaryTermReport.bulk_recalculate_positions(
                    exam_session=exam_session,
                    student_class=student_class_id,
                )
        report.refresh_from_db()
        return Response(
            JuniorSecondaryTermReportSerializer(
                report, context={"request": request}
            ).data
        )

    @action(detail=False, methods=["post"], url_path="bulk-approve")
    def bulk_approve_reports(self, request):
        ser = BulkApproveSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        if not _is_results_admin(request.user):
            return Response({"error": "Permission denied."}, status=403)
        with transaction.atomic():
            qs = JuniorSecondaryTermReport.objects.filter(
                tenant=request.tenant, pk__in=ser.validated_data["result_ids"]
            )
            count = JuniorSecondaryTermReport.bulk_approve(qs, request.user)
            result_count = JuniorSecondaryResult.bulk_approve(
                JuniorSecondaryResult.objects.filter(
                    term_report__in=ser.validated_data["result_ids"], status=DRAFT
                ),
                request.user,
            )
            JuniorSecondaryTermReport.bulk_calculate_metrics(qs)
        return Response(
            {"approved_reports": count, "approved_subject_results": result_count}
        )

    @action(detail=False, methods=["post"], url_path="bulk-publish")
    def bulk_publish_reports(self, request):
        ser = BulkPublishSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        if not _is_results_admin(request.user):
            return Response({"error": "Permission denied."}, status=403)
        with transaction.atomic():
            qs = JuniorSecondaryTermReport.objects.filter(
                tenant=request.tenant, pk__in=ser.validated_data["result_ids"]
            )
            combos = list(qs.values_list("exam_session_id",
                          "student__student_class").order_by().distinct())
            count = JuniorSecondaryTermReport.bulk_publish(qs, request.user)
            result_count = JuniorSecondaryResult.bulk_publish(
                JuniorSecondaryResult.objects.filter(
                    term_report__in=ser.validated_data["result_ids"]
                ),
                request.user,
            )
            # One aggregate for every report, not ~5 queries each.
            JuniorSecondaryTermReport.bulk_calculate_metrics(
                JuniorSecondaryTermReport.objects.filter(tenant=request.tenant, pk__in=ser.validated_data["result_ids"]))
            for exam_session_id, sc in combos:
                if exam_session_id and sc:
                    es = ExamSession.objects.get(tenant=request.tenant, pk=exam_session_id)
                    JuniorSecondaryTermReport.bulk_recalculate_positions(
                        exam_session=es, student_class=sc,
                    )
        return Response(
            {"published_reports": count, "published_subject_results": result_count}
        )

    @action(detail=False, methods=["post"], url_path="recalculate-positions")
    def recalculate_positions(self, request):
        if not _may_manage_level(request.user, "JUNIOR_SECONDARY"):
            return Response({"error": "Permission denied."}, status=403)
        exam_session_id = request.data.get("exam_session")
        if not exam_session_id:
            return Response({"error": "exam_session is required."}, status=400)
        try:
            exam_session = ExamSession.objects.get(
                pk=exam_session_id, tenant=request.tenant)
        except ExamSession.DoesNotExist:
            return Response({"error": "Exam session not found."}, status=404)
        student_classes = (
            JuniorSecondaryTermReport.objects.filter(exam_session=exam_session)
            .values_list("student__student_class", flat=True)
            .order_by().distinct()
        )
        count = 0
        all_statuses = (DRAFT, APPROVED, PUBLISHED)
        with transaction.atomic():
            all_reports_qs = JuniorSecondaryTermReport.objects.filter(
                exam_session=exam_session,
            )
            JuniorSecondaryTermReport.bulk_calculate_metrics(all_reports_qs)
            subjects = (
                JuniorSecondaryResult.objects.filter(
                    exam_session=exam_session,
                    status__in=(APPROVED, PUBLISHED),
                )
                .values_list("subject_id", "student__student_class")
                .order_by().distinct()
            )
            for subject_id, sc in subjects:
                if subject_id and sc:
                    qs = JuniorSecondaryResult.objects.filter(
                        exam_session=exam_session, subject_id=subject_id,
                        student__student_class=sc, status__in=(
                            APPROVED, PUBLISHED),
                    )
                    JuniorSecondaryResult.bulk_recalculate_positions(qs)
            for sc in student_classes:
                if sc:
                    JuniorSecondaryTermReport.bulk_recalculate_positions(
                        exam_session=exam_session, student_class=sc,
                        statuses=all_statuses,
                    )
                    count += 1
        return Response({"recalculated_groups": count, "exam_session": str(exam_session_id)})


# ── Junior Secondary Session Report ──────────────────────────────────────────


class JuniorSecondarySessionReportViewSet(
    PublishedLockMixin,
    TeacherPortalCheckMixin, SectionFilterMixin, viewsets.ModelViewSet
):
    queryset = JuniorSecondarySessionReport.objects.all().order_by("-created_at")
    permission_classes = [ResultsReadOrStaffWrite]
    filter_backends = [DjangoFilterBackend, filters.SearchFilter]
    filterset_fields = ["student",
                        "academic_session", "status", "is_published"]
    search_fields = ["student__user__first_name", "student__user__last_name"]

    def get_serializer_class(self):
        if self.action in ("create", "update", "partial_update"):
            return JuniorSecondarySessionReportCreateUpdateSerializer
        return JuniorSecondarySessionReportSerializer

    def get_serializer_context(self):
        ctx = super().get_serializer_context()
        if self.action == "list":
            ctx["skip_permission_flags"] = True
            ctx["skip_enrollment_lookup"] = True
        return ctx

    def get_queryset(self):
        qs = (
            JuniorSecondarySessionReport.objects.all()
            .select_related(
                "student",
                "student__user",
                "student__student_class__education_level",
                "academic_session",
                "published_by",
                "approved_by",
            )
            .order_by("-created_at")
        )
        return _apply_report_role_filter(qs, self, self.request.user)

    @action(detail=True, methods=["post"])
    def compute(self, request, pk=None):
        if not _is_results_admin(request.user):
            return Response({"error": "Permission denied."}, status=403)
        report = self.get_object()
        try:
            report.compute_from_term_reports()
            return Response(
                JuniorSecondarySessionReportSerializer(
                    report, context={"request": request}
                ).data
            )
        except Exception as exc:
            return Response({"error": str(exc)}, status=400)

    @action(detail=True, methods=["post"])
    def publish(self, request, pk=None):
        report = self.get_object()
        if not _is_results_admin(request.user):
            return Response({"error": "Permission denied."}, status=403)
        if report.status not in (DRAFT, APPROVED):
            return Response(
                {"error": f"Cannot publish from status '{report.status}'."}, status=400
            )
        report.publish(request.user)
        return Response(
            JuniorSecondarySessionReportSerializer(
                report, context={"request": request}
            ).data
        )


# ── Primary Result ────────────────────────────────────────────────────────────


class PrimaryResultViewSet(
    TermSessionParamsMixin,
    BaseResultViewSetMixin,
    TeacherPortalCheckMixin,
    SectionFilterMixin,
    viewsets.ModelViewSet,
):
    pagination_class = StandardResultsPagination
    queryset = PrimaryResult.objects.all().order_by("-created_at")
    permission_classes = [ResultsReadOrStaffWrite]
    filter_backends = [DjangoFilterBackend, filters.SearchFilter]
    filterset_fields = ["student", "subject",
                        "exam_session", "status", "is_passed"]
    search_fields = [
        "student__user__first_name",
        "student__user__last_name",
        "subject__name",
    ]

    def get_serializer_class(self):
        if self.action in ("create", "update", "partial_update"):
            return PrimaryResultCreateUpdateSerializer
        return PrimaryResultSerializer

    def get_serializer_context(self):
        ctx = super().get_serializer_context()
        if self.action == "list":
            ctx["skip_permission_flags"] = True
            ctx["skip_enrollment_lookup"] = True
        return ctx

    def get_queryset(self):
        user = self.request.user
        qs = _result_qs_base(PrimaryResult, tenant=getattr(self.request, "tenant", None)
                             ).order_by("-created_at")
        sc_param = self.request.query_params.get("student_class")
        if sc_param:
            try:
                classroom = (
                    apps.get_model("classroom", "Classroom")
                    .objects.filter(id=sc_param)
                    .first()
                )
                if classroom:
                    sids = StudentEnrollment.objects.filter(
                        classroom=classroom, is_active=True
                    ).values_list("student_id", flat=True)
                    qs = qs.filter(student_id__in=sids)
                else:
                    qs = qs.filter(student__student_class__name=sc_param)
            except (ValueError, TypeError):
                qs = qs.filter(student__student_class__name=sc_param)
        return _apply_role_filter(qs, self, user)

    def create(self, request, *args, **kwargs):
        return self.handle_create(
            request,
            PRIMARY,
            PrimaryResultCreateUpdateSerializer,
            PrimaryResultSerializer,
        )

    def update(self, request, *args, **kwargs):
        instance = PrimaryResult.objects.select_related(
            "student__student_class__education_level"
        ).get(pk=self.get_object().pk)
        student_id = request.data.get("student")
        if student_id:
            try:
                student = Student.objects.select_related(
                    "student_class__education_level"
                ).get(id=student_id)
                if student.education_level != PRIMARY:
                    return Response(
                        {"error": f"Expected PRIMARY, got {student.education_level}."},
                        status=400,
                    )
            except Student.DoesNotExist:
                return Response({"error": "Student not found"}, status=404)
        return self.handle_update(
            request,
            instance,
            PrimaryResultCreateUpdateSerializer,
            PrimaryResultSerializer,
            **kwargs,
        )

    @action(detail=True, methods=["post"])
    def approve(self, request, pk=None):
        return self.handle_approve(request, self.get_object(), PrimaryResultSerializer)

    @action(detail=True, methods=["post"])
    def publish(self, request, pk=None):
        return self.handle_publish(request, self.get_object(), PrimaryResultSerializer)


# ── Primary Term Report ───────────────────────────────────────────────────────


class PrimaryTermReportViewSet(
    TermSessionParamsMixin, TermReportUnpublishMixin, TermReportSummaryListMixin, TeacherPortalCheckMixin, AutoSectionFilterMixin, viewsets.ModelViewSet
):
    pagination_class = StandardResultsPagination
    queryset = PrimaryTermReport.objects.all().order_by("-created_at")
    permission_classes = [ResultsReadOrStaffWrite]
    filter_backends = [DjangoFilterBackend, filters.SearchFilter]
    # exam_session__term lets the student Academics tab filter by term:
    # it sends ?term=<id>, and DjangoFilterBackend silently ignores
    # unknown params, so the term selector was a no-op.
    filterset_fields = ["student", "exam_session", "exam_session__term",
                        "exam_session__academic_session",
                        "status", "is_published",
                        "student__student_class", "student__section"]
    search_fields = ["student__user__first_name", "student__user__last_name",
                     "student__user__middle_name", "student__registration_number",
                     "student__student_class__name"]

    def get_serializer_class(self):
        if self.action in ("create", "update", "partial_update"):
            return PrimaryTermReportCreateUpdateSerializer
        return PrimaryTermReportSerializer

    def get_serializer_context(self):
        ctx = super().get_serializer_context()
        if self.action == "list":
            ctx["skip_permission_flags"] = True
            ctx["skip_enrollment_lookup"] = True
        return ctx

    def get_queryset(self):
        qs = (
            PrimaryTermReport.objects.all()
            .select_related("student", "student__user")
            .prefetch_related(
                *_SHARED_REPORT_RELATIONS,
                _active_enrollments_prefetch(),
                # affective_domain / psychomotor_skills filter TraitRating per
                # report per category -- 40 queries for a page of 20.
                "trait_ratings",
                _report_subject_results(PrimaryResult),
            )
            .order_by("-created_at")
        )
        return _apply_report_role_filter(qs, self, self.request.user)

    @action(detail=True, methods=["post"])
    def approve(self, request, pk=None):
        report = self.get_object()
        if not _is_results_admin(request.user):
            return Response({"error": "Permission denied."}, status=403)
        if report.status != DRAFT:
            return Response(
                {"error": f"Cannot approve from status '{report.status}'."}, status=400
            )
        with transaction.atomic():
            PrimaryTermReport.bulk_approve(
                PrimaryTermReport.objects.filter(pk=report.pk), request.user
            )
            results_updated = PrimaryResult.bulk_approve(
                report.subject_results.filter(status=DRAFT), request.user
            )
            report.refresh_from_db()
            report.calculate_metrics()
        report.refresh_from_db()
        return Response(
            {
                "message": f"Approved. {results_updated} subject result(s) also approved.",
                "data": PrimaryTermReportSerializer(
                    report, context={"request": request}
                ).data,
            }
        )

    @action(detail=True, methods=["post"])
    def publish(self, request, pk=None):
        report = self.get_object()
        if not _is_results_admin(request.user):
            return Response({"error": "Permission denied."}, status=403)
        if report.status not in (DRAFT, APPROVED):
            return Response(
                {"error": f"Cannot publish from status '{report.status}'."}, status=400
            )
        exam_session = report.exam_session
        student_class_id = report.student.student_class_id
        now = timezone.now()
        with transaction.atomic():
            PrimaryTermReport.objects.filter(pk=report.pk).update(
                status=PUBLISHED,
                is_published=True,
                published_date=now,
                updated_at=now,
            )
            PrimaryResult.bulk_publish(
                report.subject_results.all(), request.user)
            report.refresh_from_db()
            report.calculate_metrics()
            if student_class_id:
                PrimaryTermReport.bulk_recalculate_positions(
                    exam_session=exam_session,
                    student_class=student_class_id,
                )
        report.refresh_from_db()
        return Response(
            PrimaryTermReportSerializer(
                report, context={"request": request}).data
        )

    @action(detail=False, methods=["post"], url_path="bulk-approve")
    def bulk_approve_reports(self, request):
        ser = BulkApproveSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        if not _is_results_admin(request.user):
            return Response({"error": "Permission denied."}, status=403)
        with transaction.atomic():
            qs = PrimaryTermReport.objects.filter(
                tenant=request.tenant, pk__in=ser.validated_data["result_ids"]
            )
            count = PrimaryTermReport.bulk_approve(qs, request.user)
            result_count = PrimaryResult.bulk_approve(
                PrimaryResult.objects.filter(
                    term_report__in=ser.validated_data["result_ids"], status=DRAFT
                ),
                request.user,
            )
            PrimaryTermReport.bulk_calculate_metrics(qs)
        return Response(
            {"approved_reports": count, "approved_subject_results": result_count}
        )

    @action(detail=False, methods=["post"], url_path="bulk-publish")
    def bulk_publish_reports(self, request):
        ser = BulkPublishSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        if not _is_results_admin(request.user):
            return Response({"error": "Permission denied."}, status=403)
        with transaction.atomic():
            qs = PrimaryTermReport.objects.filter(
                tenant=request.tenant, pk__in=ser.validated_data["result_ids"]
            )
            combos = list(qs.values_list("exam_session_id",
                          "student__student_class").order_by().distinct())
            count = PrimaryTermReport.bulk_publish(qs, request.user)
            result_count = PrimaryResult.bulk_publish(
                PrimaryResult.objects.filter(
                    term_report__in=ser.validated_data["result_ids"]
                ),
                request.user,
            )
            # One aggregate for every report, not ~5 queries each.
            PrimaryTermReport.bulk_calculate_metrics(
                PrimaryTermReport.objects.filter(tenant=request.tenant, pk__in=ser.validated_data["result_ids"]))
            for exam_session_id, sc in combos:
                if exam_session_id and sc:
                    es = ExamSession.objects.get(tenant=request.tenant, pk=exam_session_id)
                    PrimaryTermReport.bulk_recalculate_positions(
                        exam_session=es, student_class=sc,
                    )
        return Response(
            {"published_reports": count, "published_subject_results": result_count}
        )

    @action(detail=False, methods=["post"], url_path="recalculate-positions")
    def recalculate_positions(self, request):
        if not _may_manage_level(request.user, "PRIMARY"):
            return Response({"error": "Permission denied."}, status=403)
        exam_session_id = request.data.get("exam_session")
        if not exam_session_id:
            return Response({"error": "exam_session is required."}, status=400)
        try:
            exam_session = ExamSession.objects.get(
                pk=exam_session_id, tenant=request.tenant)
        except ExamSession.DoesNotExist:
            return Response({"error": "Exam session not found."}, status=404)
        student_classes = (
            PrimaryTermReport.objects.filter(exam_session=exam_session)
            .values_list("student__student_class", flat=True)
            .order_by().distinct()
        )
        count = 0
        all_statuses = (DRAFT, APPROVED, PUBLISHED)
        with transaction.atomic():
            all_reports_qs = PrimaryTermReport.objects.filter(
                exam_session=exam_session,
            )
            PrimaryTermReport.bulk_calculate_metrics(all_reports_qs)
            subjects = (
                PrimaryResult.objects.filter(
                    exam_session=exam_session,
                    status__in=(APPROVED, PUBLISHED),
                )
                .values_list("subject_id", "student__student_class")
                .order_by().distinct()
            )
            for subject_id, sc in subjects:
                if subject_id and sc:
                    qs = PrimaryResult.objects.filter(
                        exam_session=exam_session, subject_id=subject_id,
                        student__student_class=sc, status__in=(
                            APPROVED, PUBLISHED),
                    )
                    PrimaryResult.bulk_recalculate_positions(qs)
            for sc in student_classes:
                if sc:
                    PrimaryTermReport.bulk_recalculate_positions(
                        exam_session=exam_session, student_class=sc,
                        statuses=all_statuses,
                    )
                    count += 1
        return Response({"recalculated_groups": count, "exam_session": str(exam_session_id)})


# ── Primary Session Report ────────────────────────────────────────────────────


class PrimarySessionReportViewSet(
    PublishedLockMixin,
    TeacherPortalCheckMixin, SectionFilterMixin, viewsets.ModelViewSet
):
    queryset = PrimarySessionReport.objects.all().order_by("-created_at")
    permission_classes = [ResultsReadOrStaffWrite]
    filter_backends = [DjangoFilterBackend, filters.SearchFilter]
    filterset_fields = ["student",
                        "academic_session", "status", "is_published"]
    search_fields = ["student__user__first_name", "student__user__last_name"]

    def get_serializer_class(self):
        if self.action in ("create", "update", "partial_update"):
            return PrimarySessionReportCreateUpdateSerializer
        return PrimarySessionReportSerializer

    def get_serializer_context(self):
        ctx = super().get_serializer_context()
        if self.action == "list":
            ctx["skip_permission_flags"] = True
            ctx["skip_enrollment_lookup"] = True
        return ctx

    def get_queryset(self):
        qs = (
            PrimarySessionReport.objects.all()
            .select_related(
                "student",
                "student__user",
                "student__student_class__education_level",
                "academic_session",
                "published_by",
                "approved_by",
            )
            .order_by("-created_at")
        )
        return _apply_report_role_filter(qs, self, self.request.user)

    @action(detail=True, methods=["post"])
    def compute(self, request, pk=None):
        if not _is_results_admin(request.user):
            return Response({"error": "Permission denied."}, status=403)
        report = self.get_object()
        try:
            report.compute_from_term_reports()
            return Response(
                PrimarySessionReportSerializer(
                    report, context={"request": request}
                ).data
            )
        except Exception as exc:
            return Response({"error": str(exc)}, status=400)

    @action(detail=True, methods=["post"])
    def publish(self, request, pk=None):
        report = self.get_object()
        if not _is_results_admin(request.user):
            return Response({"error": "Permission denied."}, status=403)
        if report.status not in (DRAFT, APPROVED):
            return Response(
                {"error": f"Cannot publish from status '{report.status}'."}, status=400
            )
        report.publish(request.user)
        return Response(
            PrimarySessionReportSerializer(
                report, context={"request": request}).data
        )


# ── Nursery Result ────────────────────────────────────────────────────────────


class NurseryResultViewSet(
    TermSessionParamsMixin,
    BaseResultViewSetMixin,
    TeacherPortalCheckMixin,
    SectionFilterMixin,
    viewsets.ModelViewSet,
):
    pagination_class = StandardResultsPagination
    queryset = NurseryResult.objects.all().order_by("-created_at")
    permission_classes = [ResultsReadOrStaffWrite]
    filter_backends = [DjangoFilterBackend, filters.SearchFilter]
    filterset_fields = ["student", "subject",
                        "exam_session", "status", "is_passed"]
    search_fields = [
        "student__user__first_name",
        "student__user__last_name",
        "subject__name",
    ]

    def get_serializer_class(self):
        if self.action in ("create", "update", "partial_update"):
            return NurseryResultCreateUpdateSerializer
        return NurseryResultSerializer

    def get_serializer_context(self):
        ctx = super().get_serializer_context()
        if self.action == "list":
            ctx["skip_permission_flags"] = True
            ctx["skip_enrollment_lookup"] = True
        return ctx

    def get_queryset(self):
        qs = _result_qs_base(NurseryResult, tenant=getattr(self.request, "tenant", None), extra_selects=("term_report",)).order_by(
            "-created_at"
        )
        return _apply_role_filter(qs, self, self.request.user)

    def create(self, request, *args, **kwargs):
        try:
            with transaction.atomic():
                student_id = request.data.get("student")
                if not student_id:
                    return Response({"error": "student is required"}, status=400)
                try:
                    student = Student.objects.select_related(
                        "student_class__education_level"
                    ).get(id=student_id)
                except Student.DoesNotExist:
                    return Response({"error": "Student not found"}, status=404)
                if student.education_level != NURSERY:
                    return Response(
                        {"error": f"Expected NURSERY, got {student.education_level}."},
                        status=400,
                    )
                serializer = self.get_serializer(data=request.data)
                serializer.is_valid(raise_exception=True)
                result = serializer.save(tenant=request.tenant)
                return Response(
                    NurseryResultSerializer(
                        result, context={"request": request}).data,
                    status=201,
                )
        except Exception as exc:
            logger.error("Failed to create nursery result: %s",
                         exc, exc_info=True)
            return Response({"error": str(exc)}, status=400)

    def update(self, request, *args, **kwargs):
        try:
            with transaction.atomic():
                instance = NurseryResult.objects.select_related(
                    "student__student_class__education_level"
                ).get(pk=self.get_object().pk)
                if not instance.can_edit(request.user):
                    return Response(
                        {"error": "You do not have permission to edit this result."},
                        status=status.HTTP_403_FORBIDDEN,
                    )
                student_id = request.data.get("student")
                if student_id:
                    try:
                        student = Student.objects.select_related(
                            "student_class__education_level"
                        ).get(id=student_id)
                        if student.education_level != NURSERY:
                            return Response(
                                {
                                    "error": f"Expected NURSERY, got {student.education_level}."
                                },
                                status=400,
                            )
                    except Student.DoesNotExist:
                        return Response({"error": "Student not found"}, status=404)
                partial = kwargs.get(
                    "partial", False) or request.method == "PATCH"
                serializer = self.get_serializer(
                    instance, data=request.data, partial=partial
                )
                serializer.is_valid(raise_exception=True)
                return Response(
                    NurseryResultSerializer(
                        serializer.save(), context={"request": request}
                    ).data
                )
        except Exception as exc:
            logger.error("Failed to update nursery result: %s", exc)
            return Response({"error": str(exc)}, status=400)

    @action(detail=True, methods=["post"])
    def approve(self, request, pk=None):
        return self.handle_approve(request, self.get_object(), NurseryResultSerializer)

    @action(detail=True, methods=["post"])
    def publish(self, request, pk=None):
        return self.handle_publish(request, self.get_object(), NurseryResultSerializer)

    @action(detail=False, methods=["get"])
    def class_statistics(self, request):
        q = Q(status__in=[APPROVED, PUBLISHED])
        if es := request.query_params.get("exam_session"):
            q &= Q(exam_session=es)
        if sc := request.query_params.get("student_class"):
            q &= Q(student__student_class__name=sc)
        if subj := request.query_params.get("subject"):
            q &= Q(subject=subj)
        results = self.get_queryset().filter(q)
        if not results.exists():
            return Response({"error": "No results found"}, status=404)
        agg = results.aggregate(
            avg=Avg("percentage"), high=Max("percentage"), low=Min("percentage")
        )
        return Response(
            {
                "total_students": results.count(),
                "class_average": float(agg["avg"] or 0),
                "highest_score": agg["high"] or 0,
                "lowest_score": agg["low"] or 0,
                "students_passed": results.filter(is_passed=True).count(),
                "students_failed": results.filter(is_passed=False).count(),
            }
        )

    @action(detail=False, methods=["get"])
    def grade_distribution(self, request):
        filters_q = {"status__in": [APPROVED, PUBLISHED]}
        if es := request.query_params.get("exam_session"):
            filters_q["exam_session"] = es
        if sc := request.query_params.get("student_class"):
            filters_q["student__student_class__name"] = sc
        return Response(
            list(
                self.get_queryset()
                .filter(**filters_q)
                .values("grade")
                .annotate(count=Count("grade"))
                .order_by("grade")
            )
        )


# ── Nursery Term Report ───────────────────────────────────────────────────────


class NurseryTermReportViewSet(
    TermSessionParamsMixin, TermReportUnpublishMixin, NurseryTermReportSummaryListMixin, TeacherPortalCheckMixin, SectionFilterMixin, viewsets.ModelViewSet
):
    pagination_class = StandardResultsPagination
    queryset = NurseryTermReport.objects.all().order_by("-created_at")
    permission_classes = [ResultsReadOrStaffWrite]
    filter_backends = [DjangoFilterBackend, filters.SearchFilter]
    # exam_session__term lets the student Academics tab filter by term:
    # it sends ?term=<id>, and DjangoFilterBackend silently ignores
    # unknown params, so the term selector was a no-op.
    filterset_fields = ["student", "exam_session", "exam_session__term",
                        "exam_session__academic_session",
                        "status", "is_published",
                        "student__student_class", "student__section"]
    search_fields = ["student__user__first_name", "student__user__last_name",
                     "student__user__middle_name", "student__registration_number",
                     "student__student_class__name"]

    def get_serializer_class(self):
        if self.action in ("create", "update", "partial_update"):
            return NurseryTermReportCreateUpdateSerializer
        return NurseryTermReportSerializer

    def get_serializer_context(self):
        ctx = super().get_serializer_context()
        if self.action == "list":
            ctx["skip_permission_flags"] = True
            ctx["skip_enrollment_lookup"] = True
        return ctx

    def get_queryset(self):
        qs = (
            NurseryTermReport.objects.all()
            .select_related("student", "student__user")
            .prefetch_related(
                *_SHARED_REPORT_RELATIONS,
                _active_enrollments_prefetch(),
                # affective_domain / psychomotor_skills filter TraitRating per
                # report per category -- 40 queries for a page of 20.
                "trait_ratings",
                _report_subject_results(NurseryResult, "term_report"),
            )
            .order_by("-created_at")
        )
        return _apply_report_role_filter(qs, self, self.request.user)

    @action(detail=True, methods=["post"])
    def approve(self, request, pk=None):
        report = self.get_object()
        if not _is_results_admin(request.user):
            return Response({"error": "Permission denied."}, status=403)
        if report.status != DRAFT:
            return Response(
                {"error": f"Cannot approve from status '{report.status}'."},
                status=400,
            )
        with transaction.atomic():
            NurseryTermReport.bulk_approve(
                NurseryTermReport.objects.filter(pk=report.pk), request.user
            )
            results_updated = NurseryResult.bulk_approve(
                report.subject_results.filter(status=DRAFT), request.user
            )
            report.refresh_from_db()
            report.calculate_metrics()
        report.refresh_from_db()
        return Response(
            {
                "message": f"Approved. {results_updated} subject result(s) also approved.",
                "data": self.get_serializer(report, context={"request": request}).data,
            }
        )

    @action(detail=True, methods=["post"])
    def publish(self, request, pk=None):
        report = self.get_object()
        if not _is_results_admin(request.user):
            return Response({"error": "Permission denied."}, status=403)
        if report.status not in (DRAFT, APPROVED):
            return Response(
                {"error": f"Cannot publish from status '{report.status}'."},
                status=400,
            )
        exam_session = report.exam_session
        student_class_id = report.student.student_class_id
        now = timezone.now()
        with transaction.atomic():
            NurseryTermReport.objects.filter(pk=report.pk).update(
                status=PUBLISHED,
                is_published=True,
                published_date=now,
                updated_at=now,
            )
            # One UPDATE for all child results — no per-report loop.
            NurseryResult.objects.filter(term_report=report).update(
                status=PUBLISHED,
                published_by=request.user,
                published_date=now,
            )
            report.refresh_from_db()
            report.calculate_metrics()
            if student_class_id:
                NurseryTermReport.bulk_recalculate_positions(
                    exam_session=exam_session,
                    student_class=student_class_id,
                )
        report.refresh_from_db()
        return Response(
            {
                "message": "Published.",
                "data": self.get_serializer(report, context={"request": request}).data,
            }
        )

    @action(detail=True, methods=["post"])
    def calculate_metrics(self, request, pk=None):
        try:
            report = self.get_object()
            report.calculate_metrics()
            report.calculate_class_position()
            return Response(
                self.get_serializer(report, context={"request": request}).data
            )
        except Exception as exc:
            return Response({"error": str(exc)}, status=400)

    @action(detail=False, methods=["post"], url_path="bulk-approve")
    def bulk_approve_reports(self, request):
        """Admin one-click: approve all DRAFT nursery term reports for a batch."""
        ser = BulkApproveSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        if not _is_results_admin(request.user):
            return Response({"error": "Permission denied."}, status=403)
        report_ids = ser.validated_data["result_ids"]
        with transaction.atomic():
            qs = NurseryTermReport.objects.filter(tenant=request.tenant, pk__in=report_ids)
            count = NurseryTermReport.bulk_approve(qs, request.user)
            # One UPDATE for all child results — no per-report loop.
            result_count = NurseryResult.objects.filter(
                term_report__in=report_ids, status=DRAFT
            ).update(
                status=APPROVED,
                approved_by=request.user,
                approved_date=timezone.now(),
            )
            for report in qs:
                report.calculate_metrics()
        return Response(
            {"approved_reports": count, "approved_subject_results": result_count}
        )

    @action(detail=False, methods=["post"], url_path="bulk-publish")
    def bulk_publish_reports(self, request):
        """Admin one-click: publish all APPROVED nursery term reports for a batch."""
        ser = BulkPublishSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        if not _is_results_admin(request.user):
            return Response({"error": "Permission denied."}, status=403)
        report_ids = ser.validated_data["result_ids"]
        with transaction.atomic():
            qs = NurseryTermReport.objects.filter(tenant=request.tenant, pk__in=report_ids)
            combos = list(qs.values_list("exam_session_id",
                          "student__student_class").order_by().distinct())
            count = NurseryTermReport.bulk_publish(qs, request.user)
            # One UPDATE for all child results — no N+1 loop.
            result_count = NurseryResult.objects.filter(
                term_report__in=report_ids
            ).update(
                status=PUBLISHED,
                published_by=request.user,
                published_date=timezone.now(),
            )
            for r in NurseryTermReport.objects.filter(tenant=request.tenant, pk__in=report_ids):
                r.calculate_metrics()
            for exam_session_id, sc in combos:
                if exam_session_id and sc:
                    es = ExamSession.objects.get(tenant=request.tenant, pk=exam_session_id)
                    NurseryTermReport.bulk_recalculate_positions(
                        exam_session=es, student_class=sc,
                    )
        return Response(
            {"published_reports": count, "published_subject_results": result_count}
        )

    @action(detail=False, methods=["post"], url_path="recalculate-positions")
    def recalculate_positions(self, request):
        if not _may_manage_level(request.user, "NURSERY"):
            return Response({"error": "Permission denied."}, status=403)
        exam_session_id = request.data.get("exam_session")
        if not exam_session_id:
            return Response({"error": "exam_session is required."}, status=400)
        try:
            exam_session = ExamSession.objects.get(
                pk=exam_session_id, tenant=request.tenant)
        except ExamSession.DoesNotExist:
            return Response({"error": "Exam session not found."}, status=404)
        # Use exam_session (already tenant-scoped) to filter — avoids excluding
        # records where tenant was not set on creation.
        student_classes = (
            NurseryTermReport.objects.filter(exam_session=exam_session)
            .values_list("student__student_class", flat=True)
            .order_by().distinct()
        )
        count = 0
        all_statuses = (DRAFT, APPROVED, PUBLISHED)
        with transaction.atomic():
            for report in NurseryTermReport.objects.filter(exam_session=exam_session):
                report.calculate_metrics()
            for sc in student_classes:
                if sc:
                    NurseryTermReport.bulk_recalculate_positions(
                        exam_session=exam_session, student_class=sc,
                        statuses=all_statuses,
                    )
                    count += 1
        return Response({"recalculated_groups": count, "exam_session": str(exam_session_id)})

    def destroy(self, request, *args, **kwargs):
        instance = self.get_object()
        if not _is_results_admin(request.user):
            return Response(
                {"error": "Only administrators can delete term reports."},
                status=status.HTTP_403_FORBIDDEN,
            )
        with transaction.atomic():
            subject_count = instance.subject_results.count()
            instance.subject_results.all().delete()
            instance.delete()
        return Response(
            {"message":
                f"Deleted report and {subject_count} subject result(s)."},
            status=status.HTTP_204_NO_CONTENT,
        )


# ── Nursery Session Report ────────────────────────────────────────────────────


class NurserySessionReportViewSet(
    PublishedLockMixin,
    TeacherPortalCheckMixin, SectionFilterMixin, viewsets.ModelViewSet
):
    queryset = NurserySessionReport.objects.all().order_by("-created_at")
    permission_classes = [ResultsReadOrStaffWrite]
    filter_backends = [DjangoFilterBackend, filters.SearchFilter]
    filterset_fields = ["student",
                        "academic_session", "status", "is_published"]
    search_fields = ["student__user__first_name", "student__user__last_name"]

    def get_serializer_class(self):
        if self.action in ("create", "update", "partial_update"):
            return NurserySessionReportCreateUpdateSerializer
        return NurserySessionReportSerializer

    def get_serializer_context(self):
        ctx = super().get_serializer_context()
        if self.action == "list":
            ctx["skip_permission_flags"] = True
            ctx["skip_enrollment_lookup"] = True
        return ctx

    def get_queryset(self):
        qs = (
            NurserySessionReport.objects.all()
            .select_related(
                "student",
                "student__user",
                "student__student_class__education_level",
                "academic_session",
                "published_by",
                "approved_by",
            )
            .order_by("-created_at")
        )
        return _apply_report_role_filter(qs, self, self.request.user)

    @action(detail=True, methods=["post"])
    def compute(self, request, pk=None):
        if not _is_results_admin(request.user):
            return Response({"error": "Permission denied."}, status=403)
        report = self.get_object()
        try:
            report.compute_from_term_reports()
            return Response(
                NurserySessionReportSerializer(
                    report, context={"request": request}
                ).data
            )
        except Exception as exc:
            return Response({"error": str(exc)}, status=400)

    @action(detail=True, methods=["post"])
    def publish(self, request, pk=None):
        report = self.get_object()
        if not _is_results_admin(request.user):
            return Response({"error": "Permission denied."}, status=403)
        if report.status not in (DRAFT, APPROVED):
            return Response(
                {"error": f"Cannot publish from status '{report.status}'."},
                status=400,
            )
        report.publish(request.user)
        return Response(
            NurserySessionReportSerializer(
                report, context={"request": request}).data
        )


# ── Unified Subject Results (cross-level, server-side paginated) ──────────────

class UnifiedSubjectResultViewSet(TenantFilterMixin, viewsets.ViewSet):
    """
    Single paginated endpoint for subject results across all 4 education levels.
    Supports filtering by status, level, search, term_name, session_name.
    Used by the admin dashboard Subject Results tab.
    """
    permission_classes = [ResultsReadOrStaffWrite]

    def list(self, request):
        # ── Query params ──────────────────────────────────────────────────────
        page = max(1, int(request.query_params.get("page", 1)))
        page_size = min(
            200, max(1, int(request.query_params.get("page_size", 25))))
        status_f = request.query_params.get("status", "").upper() or None
        level_f = request.query_params.get("level", "").upper() or None
        search = request.query_params.get("search", "").strip()
        term_name = request.query_params.get("term_name", "").strip()
        session_name = request.query_params.get("session_name", "").strip()

        # Optional subject narrowing. Parsed strictly: a non-numeric value is
        # ignored rather than raising, matching how the other filters behave.
        def int_param(name):
            try:
                return int(request.query_params.get(name, "").strip())
            except (TypeError, ValueError):
                return None

        subject_f = int_param("subject")
        # The student's current class (classroom.Class id) and section.
        class_f = int_param("student_class")
        section_f = int_param("section")
        # One session's term, by id: the same params the term-report lists
        # take. term_name alone ("First") matched that term in every session.
        session_f = int_param("exam_session__academic_session")
        term_f = int_param("exam_session__term")

        levels = (
            [level_f]
            if level_f and level_f in _RESULT_MODEL_MAP
            else list(_RESULT_MODEL_MAP.keys())
        )

        _SERIALIZER_MAP = {
            "SENIOR_SECONDARY": SeniorSecondaryResultSerializer,
            "JUNIOR_SECONDARY": JuniorSecondaryResultSerializer,
            "PRIMARY":          PrimaryResultSerializer,
            "NURSERY":          NurseryResultSerializer,
        }

        offset_start = (page - 1) * page_size
        offset_end = offset_start + page_size

        def build_qs(level, model):
            qs = _result_qs_base(
                model,
                extra_selects=("stream", "stream__stream_type_new")
                if level == "SENIOR_SECONDARY" else (),
                tenant=getattr(request, "tenant", None),
            ).order_by("-created_at")

            qs = _apply_role_filter(qs, self, request.user)

            # Subject filter. Needed so a client can page this endpoint while
            # narrowing to one subject -- without it, subject selection has to
            # happen client-side, which is only correct if the client holds
            # every row. Ignored when not a valid integer id.
            if subject_f:
                qs = qs.filter(subject_id=subject_f)
            if status_f and status_f in (DRAFT, APPROVED, PUBLISHED):
                qs = qs.filter(status=status_f)
            # Every word must match somewhere, so "Ada Obi" narrows to Ada
            # Obi rather than failing (no single name field holds both words)
            # or matching every Ada and every Obi.
            for term in search.split():
                qs = qs.filter(
                    Q(student__user__first_name__icontains=term) |
                    Q(student__user__last_name__icontains=term) |
                    Q(student__user__middle_name__icontains=term) |
                    Q(student__registration_number__icontains=term) |
                    Q(subject__name__icontains=term) |
                    Q(subject__code__iexact=term)
                )
            if class_f:
                qs = qs.filter(student__student_class_id=class_f)
            if section_f:
                qs = qs.filter(student__section_id=section_f)
            if term_name:
                qs = qs.filter(
                    exam_session__term__term_type__name__icontains=term_name)
            if session_name:
                qs = qs.filter(
                    exam_session__academic_session__name__icontains=session_name
                )
            if session_f:
                qs = qs.filter(exam_session__academic_session_id=session_f)
            if term_f:
                qs = qs.filter(exam_session__term_id=term_f)
            return qs

        # ── Phase 1: count per level ──────────────────────────────────────────
        counts = {}
        for level in _RESULT_MODEL_MAP:
            if level not in levels:
                counts[level] = 0
                continue
            counts[level] = build_qs(level, _RESULT_MODEL_MAP[level]).count()

        global_total = sum(counts.values())

        # ── Phase 2: page slice across levels in fixed order ──────────────────
        LEVEL_ORDER = ["NURSERY", "PRIMARY",
                       "JUNIOR_SECONDARY", "SENIOR_SECONDARY"]
        results = []
        cumulative = 0

        for level in LEVEL_ORDER:
            if level not in levels:
                continue
            level_count = counts[level]
            level_start = cumulative
            level_end = cumulative + level_count

            if offset_end <= level_start or offset_start >= level_end:
                cumulative = level_end
                continue

            local_start = max(0, offset_start - level_start)
            local_limit = min(level_count, offset_end -
                              level_start) - local_start

            model = _RESULT_MODEL_MAP[level]
            ser_cls = _SERIALIZER_MAP[level]
            qs = build_qs(level, model)[local_start: local_start + local_limit]

            serialized = ser_cls(
                qs,
                many=True,
                context={
                    "request": request,
                    "skip_permission_flags": True,
                    "skip_enrollment_lookup": True,
                },
            ).data

            for item in serialized:
                item["education_level"] = level

            results.extend(serialized)
            cumulative = level_end

        return Response({
            "count":    global_total,
            "next":     None,
            "previous": None,
            "results":  results,
        })

    def get_user_education_level_access(self):
        """Required by _apply_role_filter."""
        return list(_RESULT_MODEL_MAP.keys())

    def get_teacher_queryset(self, user, queryset):
        """Required by _apply_role_filter when role is TEACHER."""
        Teacher = apps.get_model("teacher", "Teacher")
        Classroom = apps.get_model("classroom", "Classroom")
        ClassroomTeacherAssignment = apps.get_model(
            "classroom", "ClassroomTeacherAssignment"
        )
        try:
            teacher = Teacher.objects.get(user=user)
            assigned_classrooms = Classroom.objects.filter(
                Q(class_teacher=teacher) |
                Q(classroomteacherassignment__teacher=teacher)
            ).distinct()
            if not assigned_classrooms.exists():
                return queryset.none()
            student_ids = StudentEnrollment.objects.filter(
                classroom__in=assigned_classrooms, is_active=True
            ).values_list("student_id", flat=True)
            assigned_subjects = (
                ClassroomTeacherAssignment.objects.filter(teacher=teacher)
                .exclude(subject__isnull=True)
                .values_list("subject_id", flat=True)
                .order_by().distinct()
            )
            if assigned_subjects.exists():
                return queryset.filter(
                    subject_id__in=assigned_subjects,
                    student_id__in=student_ids,
                )
            return queryset.filter(student_id__in=student_ids)
        except Teacher.DoesNotExist:
            return queryset.none()
class UnifiedTermReportViewSet(viewsets.ViewSet):
    """
    One page of term reports across all four levels, for the admin Remarks
    page.

    That page used to ask every level for a full page and show them all
    together, so "20 per page" showed up to 80 rows and "50" up to 200, and
    its level and head-remark filters were never sent. Here the levels are
    paged as one list: Nursery, Primary, JSS, SSS, each by class then name.
    Ordering by -created_at alone let bulk-created reports (one timestamp)
    move between pages, so a pupil could show on two pages.

    Each level's own viewset builds and filters its rows, so tenant, role,
    section and the usual filters (exam_session, status, search,
    student__student_class, summary=1, ...) behave as on that level's list.
    Extra params: level, has_head_remark=yes|no, page, page_size.
    """
    permission_classes = [ResultsReadOrStaffWrite]

    LEVEL_ORDER = ["NURSERY", "PRIMARY", "JUNIOR_SECONDARY", "SENIOR_SECONDARY"]
    ORDERING = (
        "student__student_class__order", "student__student_class__name",
        "student__user__first_name", "student__user__last_name", "id",
    )

    @staticmethod
    def _viewsets():
        return {
            "NURSERY": NurseryTermReportViewSet,
            "PRIMARY": PrimaryTermReportViewSet,
            "JUNIOR_SECONDARY": JuniorSecondaryTermReportViewSet,
            "SENIOR_SECONDARY": SeniorSecondaryTermReportViewSet,
        }

    def _level_view(self, cls, request):
        view = cls(request=request, args=(), kwargs={}, action="list",
                   format_kwarg=None)
        view.headers = {}
        return view

    def _filtered(self, view, request):
        qs = view.filter_queryset(view.get_queryset())
        remark = request.query_params.get("has_head_remark", "").strip().lower()
        if remark in ("yes", "true", "1"):
            qs = qs.exclude(head_teacher_remark="")
        elif remark in ("no", "false", "0"):
            qs = qs.filter(head_teacher_remark="")
        return qs.order_by(*self.ORDERING)

    def _stats(self, view_model, qs):
        has_signature = any(
            f.name == "head_teacher_signature" for f in view_model._meta.get_fields())
        no_remark = Q(head_teacher_remark="")
        unsigned = (Q(head_teacher_signature__isnull=True) | Q(head_teacher_signature="")
                    if has_signature else Q(pk__isnull=False))
        return view_model.objects.filter(pk__in=qs.values("pk")).aggregate(
            pending=Count("pk", filter=no_remark),
            completed=Count("pk", filter=~no_remark & unsigned),
            published=Count("pk", filter=Q(status=PUBLISHED)),
        )

    def list(self, request):
        def int_param(name, default):
            try:
                return int(request.query_params.get(name, default))
            except (TypeError, ValueError):
                return default

        page = max(1, int_param("page", 1))
        page_size = min(200, max(1, int_param("page_size", 20)))
        level_f = request.query_params.get("level", "").strip().upper()
        levels = [level_f] if level_f in self.LEVEL_ORDER else self.LEVEL_ORDER

        offset_start = (page - 1) * page_size
        offset_end = offset_start + page_size
        results, total, cumulative = [], 0, 0
        stats = {"pending": 0, "completed": 0, "published": 0}

        for level in levels:
            view = self._level_view(self._viewsets()[level], request)
            qs = self._filtered(view, request)
            count = qs.count()
            for key, value in self._stats(qs.model, qs).items():
                stats[key] += value or 0
            total += count

            level_start, level_end = cumulative, cumulative + count
            cumulative = level_end
            if offset_end <= level_start or offset_start >= level_end:
                continue
            local_start = max(0, offset_start - level_start)
            local_end = min(count, offset_end - level_start)
            rows = view.get_serializer(qs[local_start:local_end], many=True).data
            for row in rows:
                row["education_level"] = level
            results.extend(rows)

        return Response({
            "count": total,
            "next": None,
            "previous": None,
            "results": results,
            "stats": {"total": total, **stats},
        })


# ── Legacy Student Result / Term Result ───────────────────────────────────────


class StudentResultViewSet(
    PublishedLockMixin, TenantFilterMixin, TeacherPortalCheckMixin, SectionFilterMixin, viewsets.ModelViewSet
):
    # TenantFilterMixin first, as everywhere else in this file. Without it the
    # queryset spanned every school: a school admin listed, approved and
    # published other schools' rows by id.
    queryset = StudentResult.objects.all()
    serializer_class = StudentResultSerializer
    LOCKED_STATUSES, LOCKED_MESSAGE = SCORE_LOCKS, SCORES_LOCKED
    permission_classes = [ResultsReadOrStaffWrite]
    filter_backends = [DjangoFilterBackend, filters.SearchFilter]
    filterset_fields = [
        "student",
        "subject",
        "exam_session",
        "status",
        "is_passed",
        "stream",
    ]
    search_fields = ["student__full_name", "subject__name"]

    def get_queryset(self):
        qs = (
            super()
            .get_queryset()
            # What StudentResultSerializer reads for every row. Without these
            # joins a page cost ~10 queries per result (the pupil's account,
            # class, level, enrolments, term name...): 6,400 queries and
            # 4.6 MB from the database for 640 results.
            .select_related("student__user")
            .prefetch_related(
                _active_enrollments_prefetch(),
                "student__student_class__education_level",
                "subject",
                "exam_session__academic_session",
                "exam_session__exam_type",
                "exam_session__term__term_type",
                "grading_system__grades",
                "stream",
                "assessment_scores__assessment_type",
                "comments__commented_by",
            )
        )
        if self.request.user.is_authenticated:
            # get_education_levels_for_sections() was never defined, so every
            # list and lookup here raised AttributeError. This is the mixin's
            # own: every level for a school admin, a section admin's for them.
            education_levels = self.get_user_education_level_access()
            if not education_levels:
                return qs.none()
            qs = qs.filter(
                student__student_class__education_level__level_type__in=education_levels
            )
        return qs

    def create(self, request, *args, **kwargs):
        try:
            with transaction.atomic():
                serializer = self.get_serializer(data=request.data)
                serializer.is_valid(raise_exception=True)
                # Saved with no school, a row vanished from its own school's
                # list once the school filter applied.
                return Response(
                    DetailedStudentResultSerializer(
                        serializer.save(tenant=request.tenant)).data, status=201
                )
        except Exception as exc:
            return Response({"error": str(exc)}, status=400)

    def update(self, request, *args, **kwargs):
        try:
            with transaction.atomic():
                partial = kwargs.pop("partial", False)
                serializer = self.get_serializer(
                    self.get_object(), data=request.data, partial=partial
                )
                serializer.is_valid(raise_exception=True)
                return Response(DetailedStudentResultSerializer(serializer.save()).data)
        except Exception as exc:
            return Response({"error": str(exc)}, status=400)

    @action(detail=False, methods=["get"])
    def class_statistics(self, request):
        es_id = request.query_params.get("exam_session_id")
        sc_id = request.query_params.get("student_class_id")
        if not es_id or not sc_id:
            return Response(
                {"error": "exam_session_id and student_class_id are required"},
                status=400,
            )
        results = self.get_queryset().filter(
            exam_session_id=es_id, student__student_class_id=sc_id
        )
        if not results.exists():
            return Response({"error": "No results found"}, status=404)
        return Response(
            results.aggregate(
                total_students=Count("student", distinct=True),
                average_score=Avg("total_score"),
                highest_score=Max("total_score"),
                lowest_score=Min("total_score"),
                passed_count=Count("id", filter=Q(is_passed=True)),
                failed_count=Count("id", filter=Q(is_passed=False)),
            )
        )

    @action(detail=True, methods=["post"])
    def approve(self, request, pk=None):
        if not _is_results_admin(request.user):
            return Response({"error": "Permission denied."}, status=403)
        result = self.get_object()
        if not _is_results_admin(request.user, result.student):
            return Response({"error": "Permission denied."}, status=403)
        if result.status != DRAFT:
            return Response(
                {"error": f"Cannot approve from status '{result.status}'."}, status=400
            )
        try:
            with transaction.atomic():
                result.status = APPROVED
                result.approved_by = request.user
                result.approved_date = timezone.now()
                result.save(
                    update_fields=[
                        "status",
                        "approved_by",
                        "approved_date",
                        "updated_at",
                    ]
                )
            return Response(DetailedStudentResultSerializer(result).data)
        except Exception as exc:
            return Response({"error": str(exc)}, status=400)

    @action(detail=True, methods=["post"])
    def publish(self, request, pk=None):
        if not _is_results_admin(request.user):
            return Response({"error": "Permission denied."}, status=403)
        try:
            with transaction.atomic():
                result = self.get_object()
                if not _is_results_admin(request.user, result.student):
                    return Response({"error": "Permission denied."}, status=403)
                result.status = PUBLISHED
                result.save(update_fields=["status", "updated_at"])
            return Response(DetailedStudentResultSerializer(result).data)
        except Exception as exc:
            return Response({"error": str(exc)}, status=400)


class StudentTermResultViewSet(
    PublishedLockMixin, TenantFilterMixin, TeacherPortalCheckMixin, SectionFilterMixin, viewsets.ModelViewSet
):
    # TenantFilterMixin first, as everywhere else in this file. Without it the
    # queryset spanned every school: a school admin listed, approved and
    # published other schools' rows by id.
    queryset = StudentTermResult.objects.all()
    permission_classes = [ResultsReadOrStaffWrite]
    filter_backends = [DjangoFilterBackend, filters.SearchFilter]
    filterset_class = StudentTermResultFilter
    search_fields = ["student__full_name"]

    def get_serializer_class(self):
        if self.action in ("create", "update", "partial_update"):
            return StudentTermResultCreateUpdateSerializer
        return StudentTermResultSerializer

    def get_queryset(self):
        qs = (
            super()
            .get_queryset()
            .select_related(
                "student",
                "student__user",
                "academic_session",
                "term",
                "term__term_type",
            )
            .prefetch_related("comments")
            .order_by("-created_at")
        )
        user = self.request.user
        if _user_role(user) == "STUDENT":
            # As on every other results list: not until it is published.
            return qs.filter(student__user=user, status=PUBLISHED)
        # See StudentResultViewSet: the method called here never existed.
        education_levels = self.get_user_education_level_access()
        if not education_levels:
            return qs.none()
        return qs.filter(
            student__student_class__education_level__level_type__in=education_levels
        )

    @action(detail=True, methods=["get"])
    def detailed(self, request, pk=None):
        term_result = self.get_object()
        return Response(
            StudentTermResultDetailSerializer(
                term_result, context={"request": request}
            ).data
        )

    @action(detail=True, methods=["post"])
    def approve(self, request, pk=None):
        if not _is_results_admin(request.user):
            return Response({"error": "Permission denied."}, status=403)
        try:
            with transaction.atomic():
                term_result = self.get_object()
                if not _is_results_admin(request.user, term_result.student):
                    return Response({"error": "Permission denied."}, status=403)
                if term_result.status != DRAFT:
                    return Response(
                        {
                            "error": f"Cannot approve from status '{term_result.status}'."
                        },
                        status=400,
                    )
                term_result.status = APPROVED
                term_result.save(update_fields=["status", "updated_at"])
            return Response(StudentTermResultSerializer(term_result).data)
        except Exception as exc:
            return Response({"error": str(exc)}, status=400)

    @action(detail=True, methods=["post"])
    def publish(self, request, pk=None):
        if not _is_results_admin(request.user):
            return Response({"error": "Permission denied."}, status=403)
        try:
            with transaction.atomic():
                term_result = self.get_object()
                if not _is_results_admin(request.user, term_result.student):
                    return Response({"error": "Permission denied."}, status=403)
                if term_result.status not in (DRAFT, APPROVED):
                    return Response(
                        {
                            "error": f"Cannot publish from status '{term_result.status}'."
                        },
                        status=400,
                    )
                term_result.status = PUBLISHED
                term_result.save(update_fields=["status", "updated_at"])
            return Response(StudentTermResultSerializer(term_result).data)
        except Exception as exc:
            return Response({"error": str(exc)}, status=400)


# ── Supporting ViewSets ───────────────────────────────────────────────────────


class ResultSheetViewSet(
    TenantFilterMixin, AutoSectionFilterMixin, TeacherPortalCheckMixin, viewsets.ModelViewSet
):
    # TenantFilterMixin first, as everywhere else in this file. Without it the
    # queryset spanned every school: a school admin listed, approved and
    # published other schools' rows by id.
    queryset = ResultSheet.objects.all()
    serializer_class = ResultSheetSerializer
    permission_classes = [ResultsReadOrStaffWrite]
    filter_backends = [DjangoFilterBackend]
    filterset_fields = ["exam_session", "student_class", "status"]

    def get_queryset(self):
        return (
            super()
            .get_queryset()
            .select_related(
                "exam_session",
                "exam_session__academic_session",
                "exam_session__exam_type",
                "exam_session__term",
                "prepared_by",
                "approved_by",
                "student_class",
                "student_class__education_level",
            )
        )

    def filter_queryset(self, queryset):
        # The section filter has no rule for ResultSheet and passed every
        # sheet through; a section admin sees their own levels' classes.
        queryset = super().filter_queryset(queryset)
        from common.admin_access import section_admin_levels

        levels = section_admin_levels(self.request.user)
        if levels is not None and not _is_admin(self.request.user):
            queryset = queryset.filter(student_class__education_level__level_type__in=levels)
        return queryset

    @action(detail=True, methods=["post"])
    def approve(self, request, pk=None):
        if not _is_results_admin(request.user):
            return Response({"error": "Permission denied."}, status=403)
        try:
            with transaction.atomic():
                sheet = self.get_object()
                sheet.status = APPROVED
                sheet.approved_by = request.user
                sheet.approved_date = timezone.now()
                sheet.save(
                    update_fields=[
                        "status",
                        "approved_by",
                        "approved_date",
                        "updated_at",
                    ]
                )
            return Response(ResultSheetSerializer(sheet).data)
        except Exception as exc:
            return Response({"error": str(exc)}, status=400)

    @action(detail=False, methods=["post"])
    def generate_sheet(self, request):
        es_id = request.data.get("exam_session_id")
        sc_id = request.data.get("student_class_id")
        if not es_id or not sc_id:
            return Response(
                {"error": "exam_session_id and student_class_id are required"},
                status=400,
            )
        # Anyone signed in, students and parents included, could make a sheet.
        role = _user_role(request.user)
        if not (_is_results_admin(request.user) or role == "TEACHER"):
            return Response({"error": "Permission denied."}, status=403)
        try:
            exam_session = ExamSession.objects.get(tenant=request.tenant, id=es_id)
            # The class was looked up across every school.
            student_class = StudentClass.objects.get(id=sc_id, tenant=request.tenant)
            if role != "TEACHER" and not _may_manage_level(
                request.user, student_class.education_level.level_type
            ):
                return Response({"error": "Permission denied."}, status=403)
            existing = ResultSheet.objects.filter(
                tenant=request.tenant, exam_session=exam_session, student_class=student_class
            ).first()
            if existing:
                return Response(ResultSheetSerializer(existing).data)
            sheet = ResultSheet.objects.create(
                tenant=request.tenant,
                exam_session=exam_session,
                student_class=student_class,
                prepared_by=request.user,
                status=DRAFT,
            )
            return Response(ResultSheetSerializer(sheet).data, status=201)
        except ExamSession.DoesNotExist:
            return Response({"error": "Exam session not found"}, status=404)
        except StudentClass.DoesNotExist:
            return Response({"error": "Student class not found"}, status=404)
        except Exception as exc:
            return Response({"error": str(exc)}, status=400)


class AssessmentScoreViewSet(
    PublishedLockMixin, TenantFilterMixin, AutoSectionFilterMixin, TeacherPortalCheckMixin, viewsets.ModelViewSet
):
    # TenantFilterMixin first, as everywhere else in this file. Without it the
    # queryset spanned every school: a school admin listed, approved and
    # published other schools' rows by id.
    queryset = AssessmentScore.objects.all()
    serializer_class = AssessmentScoreSerializer
    LOCKED_STATUSES, LOCKED_MESSAGE = SCORE_LOCKS, SCORES_LOCKED
    permission_classes = [ResultsReadOrStaffWrite]
    filter_backends = [DjangoFilterBackend]
    filterset_fields = ["student_result", "assessment_type"]

    def get_queryset(self):
        return (
            super().get_queryset().select_related("student_result", "assessment_type")
        )

    def is_locked(self, request, record):
        if record is not None and is_locked_for(
                request.user, record.student_result, self.LOCKED_STATUSES):
            return True
        data = request.data if hasattr(request.data, "get") else {}
        target = str(data.get("student_result") or "")
        return StudentResult.objects.filter(
            tenant=request.tenant, status__in=self.LOCKED_STATUSES,
            pk__in=[target] if target.isdigit() else []).exists()


class ResultCommentViewSet(
    TenantFilterMixin, AutoSectionFilterMixin, TeacherPortalCheckMixin, viewsets.ModelViewSet
):
    # TenantFilterMixin first, as everywhere else in this file. Without it the
    # queryset spanned every school: a school admin listed, approved and
    # published other schools' rows by id.
    queryset = ResultComment.objects.all().order_by("-created_at")
    permission_classes = [ResultsReadOrStaffWrite]
    filter_backends = [DjangoFilterBackend]
    filterset_fields = ["student_result",
                        "term_result", "comment_type", "commented_by"]

    def get_serializer_class(self):
        if self.action in ("create", "update", "partial_update"):
            return ResultCommentCreateSerializer
        return ResultCommentSerializer

    def get_queryset(self):
        return (
            super()
            .get_queryset()
            .select_related("student_result", "term_result", "commented_by")
        )

    def perform_create(self, serializer):
        serializer.save(commented_by=self.request.user, tenant=self.request.tenant)


class ResultTemplateViewSet(
    TenantFilterMixin, AutoSectionFilterMixin, viewsets.ModelViewSet
):
    queryset = ResultTemplate.objects.all().order_by("-created_at")
    permission_classes = [ResultsReadOrStaffWrite]
    filter_backends = [DjangoFilterBackend]
    filterset_fields = ["template_type", "education_level", "is_active"]

    def get_serializer_class(self):
        if self.action in ("create", "update", "partial_update"):
            return ResultTemplateCreateUpdateSerializer
        return ResultTemplateSerializer

    @action(detail=True, methods=["post"])
    def activate(self, request, pk=None):
        t = self.get_object()
        t.is_active = True
        t.save(update_fields=["is_active", "updated_at"])
        return Response(ResultTemplateSerializer(t).data)

    @action(detail=True, methods=["post"])
    def deactivate(self, request, pk=None):
        t = self.get_object()
        t.is_active = False
        t.save(update_fields=["is_active", "updated_at"])
        return Response(ResultTemplateSerializer(t).data)


# ── Bulk Operations ───────────────────────────────────────────────────────────


class BulkResultOperationsViewSet(TenantFilterMixin, viewsets.ViewSet):
    """
    Cross-education-level bulk operations.
    For education-level-specific bulk actions (approve/publish/delete),
    use the per-level viewset bulk-approve / bulk-publish endpoints.
    This viewset handles cross-cutting concerns: publish with notifications,
    analytics summary, etc.
    """

    permission_classes = [IsResultsAdmin]

    @action(detail=False, methods=["post"])
    def bulk_approve(self, request):
        """
        Approve results across any education level.
        Requires education_level param to route to the correct model.
        """
        ser = BulkApproveSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        if not _is_results_admin(request.user):
            return Response({"error": "Permission denied."}, status=403)
        level = request.data.get("education_level", "").upper()
        model = _RESULT_MODEL_MAP.get(level)
        if not model:
            return Response({"error": "Valid education_level is required."}, status=400)
        try:
            count = model.bulk_approve(
                model.objects.filter(tenant=request.tenant, pk__in=ser.validated_data["result_ids"]),
                request.user,
            )
            return Response({"approved_count": count})
        except Exception as exc:
            return Response({"error": str(exc)}, status=400)

    @action(detail=False, methods=["post"])
    def bulk_publish_results(self, request):
        """
        Publish results across any education level with optional notifications.
        """
        ser = BulkPublishSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        if not _is_results_admin(request.user):
            return Response({"error": "Permission denied."}, status=403)

        result_ids = ser.validated_data["result_ids"]
        send_notifications = ser.validated_data.get(
            "send_notifications", False)
        level = request.data.get("education_level", "").upper()
        model = _RESULT_MODEL_MAP.get(level)
        if not model:
            return Response({"error": "Valid education_level is required."}, status=400)

        try:
            with transaction.atomic():
                student_ids = set()
                if send_notifications:
                    student_ids.update(
                        model.objects.filter(tenant=request.tenant, pk__in=result_ids).values_list(
                            "student_id", flat=True
                        )
                    )
                total_published = model.bulk_publish(
                    model.objects.filter(tenant=request.tenant, pk__in=result_ids), request.user
                )

                notifications_sent = 0
                if send_notifications and student_ids:
                    from parent.models import ParentStudentRelationship
                    students = Student.objects.filter(
                        id__in=student_ids
                    ).select_related("user")
                    rels = ParentStudentRelationship.objects.filter(
                        student_id__in=student_ids
                    ).select_related("parent__user")
                    recipient_ids = list(
                        {
                            *(s.user.id for s in students if s.user),
                            *(
                                r.parent.user.id
                                for r in rels
                                if r.parent and r.parent.user
                            ),
                        }
                    )
                    if recipient_ids:
                        bulk_msg = BulkMessage.objects.create(
                            sender=request.user,
                            subject="Results Published",
                            content="Academic results are now available.",
                            message_type="in_app",
                            priority="high",
                            custom_recipients=recipient_ids,
                            total_recipients=len(recipient_ids),
                            status="sent",
                            sent_at=timezone.now(),
                            tenant=getattr(request, "tenant", None),
                        )
                        from users.models import CustomUser
                        msgs = [
                            Message(
                                sender=request.user,
                                recipient=r,
                                subject=bulk_msg.subject,
                                content=bulk_msg.content,
                                message_type="in_app",
                                priority="high",
                                status="sent",
                                sent_at=timezone.now(),
                                tenant=getattr(request, "tenant", None),
                            )
                            for r in CustomUser.objects.filter(id__in=recipient_ids)
                        ]
                        Message.objects.bulk_create(msgs)
                        notifications_sent = len(msgs)
                        bulk_msg.sent_count = notifications_sent
                        bulk_msg.delivered_count = notifications_sent
                        bulk_msg.save(
                            update_fields=["sent_count", "delivered_count"])

            return Response(
                {
                    "message": f"Published {total_published} results.",
                    "notifications_sent": notifications_sent,
                }
            )
        except Exception as exc:
            logger.error("bulk_publish_results failed: %s", exc)
            return Response({"error": str(exc)}, status=400)


# ── Analytics ─────────────────────────────────────────────────────────────────


class ResultAnalyticsViewSet(TenantFilterMixin, viewsets.ViewSet):
    permission_classes = [IsResultsStaff]

    @action(detail=False, methods=["get"])
    def subject_performance(self, request):
        es_id = request.query_params.get("exam_session_id")
        level = request.query_params.get("education_level", SENIOR_SECONDARY)
        if not es_id:
            return Response({"error": "exam_session_id is required"}, status=400)
        model = _RESULT_MODEL_MAP.get(level, SeniorSecondaryResult)
        results = (
            _limit_to_admin_levels(model.objects.filter(
                tenant=request.tenant,
                exam_session_id=es_id, status__in=(APPROVED, PUBLISHED)
            ), request.user)
            .values("subject__id", "subject__name", "subject__code")
            .annotate(
                total_students=Count("student", distinct=True),
                average_score=Avg("total_score"),
                highest_score=Max("total_score"),
                lowest_score=Min("total_score"),
                students_passed=Count("id", filter=Q(is_passed=True)),
                students_failed=Count("id", filter=Q(is_passed=False)),
            )
        )
        data = [
            {
                "subject_id": r["subject__id"],
                "subject_name": r["subject__name"],
                "subject_code": r["subject__code"],
                "total_students": r["total_students"],
                "average_score": round(r["average_score"] or 0, 2),
                "highest_score": r["highest_score"],
                "lowest_score": r["lowest_score"],
                "pass_rate": round(
                    (
                        (r["students_passed"] / r["total_students"] * 100)
                        if r["total_students"]
                        else 0
                    ),
                    2,
                ),
                "students_passed": r["students_passed"],
                "students_failed": r["students_failed"],
            }
            for r in results
        ]
        return Response(SubjectPerformanceSerializer(data, many=True).data)

    @action(detail=False, methods=["get"])
    def result_summary(self, request):
        es_id = request.query_params.get("exam_session_id")
        if not es_id:
            return Response({"error": "exam_session_id is required"}, status=400)
        summary = {
            "total_results": 0,
            "published_results": 0,
            "approved_results": 0,
            "draft_results": 0,
        }
        total_passed = 0
        for model in _RESULT_MODEL_MAP.values():
            qs = _limit_to_admin_levels(
                model.objects.filter(tenant=request.tenant, exam_session_id=es_id),
                request.user)
            summary["total_results"] += qs.count()
            summary["published_results"] += qs.filter(status=PUBLISHED).count()
            summary["approved_results"] += qs.filter(status=APPROVED).count()
            summary["draft_results"] += qs.filter(status=DRAFT).count()
            total_passed += qs.filter(is_passed=True).count()
        summary["overall_pass_rate"] = round(
            (
                total_passed / summary["total_results"] * 100
                if summary["total_results"]
                else 0
            ),
            2,
        )
        return Response(summary)


# ── Import / Export ───────────────────────────────────────────────────────────


class ResultImportExportViewSet(TenantFilterMixin, viewsets.ViewSet):
    permission_classes = [IsResultsAdmin]

    @action(detail=False, methods=["post"])
    def import_results(self, request):
        serializer = ResultImportSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        file_obj = request.FILES.get("file")
        if not file_obj:
            return Response({"error": "No file provided"}, status=400)
        level = serializer.validated_data.get("education_level")
        es_id = serializer.validated_data.get("exam_session_id")
        model = _RESULT_MODEL_MAP.get(level)
        if not model:
            return Response({"error": "Invalid education level"}, status=400)
        reader = csv.DictReader(io.StringIO(file_obj.read().decode("utf-8")))
        imported, errors = 0, []
        with transaction.atomic():
            for row_num, row in enumerate(reader, start=2):
                try:
                    student = Student.objects.get(tenant=request.tenant, id=row["student_id"])
                    subject = Subject.objects.get(tenant=request.tenant, id=row["subject_id"])
                    if not _is_results_admin(request.user, student):
                        raise PermissionDenied("Not a student in your section.")
                    model.objects.update_or_create(
                        student=student,
                        subject=subject,
                        exam_session_id=es_id,
                        defaults={
                            "status": DRAFT,
                            "tenant": getattr(request, "tenant", None),
                        },
                    )
                    imported += 1
                except Exception as exc:
                    errors.append(f"Row {row_num}: {exc}")
        return Response({"imported_count": imported, "errors": errors[:10]})

    @action(detail=False, methods=["post"])
    def export_results(self, request):
        serializer = ResultExportSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        level = serializer.validated_data.get("education_level")
        es_id = serializer.validated_data.get("exam_session_id")
        sc_id = serializer.validated_data.get("student_class")
        model = _RESULT_MODEL_MAP.get(level)
        if not model:
            return Response({"error": "Invalid education level"}, status=400)
        qs = _limit_to_admin_levels(
            model.objects.filter(tenant=request.tenant, exam_session_id=es_id),
            request.user,
        ).select_related("student", "subject", "student__student_class")
        if sc_id:
            qs = qs.filter(student__student_class_id=sc_id)
        response = HttpResponse(content_type="text/csv")
        response["Content-Disposition"] = (
            f'attachment; filename="results_{es_id}_{level}.csv"'
        )
        writer = csv.writer(response)
        writer.writerow(
            [
                "Student ID",
                "Student Name",
                "Student Class",
                "Subject",
                "Grade",
                "Status",
            ]
        )
        for r in qs:
            writer.writerow(
                [
                    r.student.id,
                    getattr(r.student, "full_name", ""),
                    r.student.student_class.name if r.student.student_class else "",
                    r.subject.name if getattr(r, "subject", None) else "",
                    r.grade or "",
                    r.status or "",
                ]
            )
        return response


# ── Report Generation ─────────────────────────────────────────────────────────


def _reports_open_to(request, level, session=False):
    """
    The report cards of `level` this request may open: exactly the ones on
    that level's own list, so a download can't reach what the list hides.
    None for an unknown level.
    """
    viewsets_by_level = {
        SENIOR_SECONDARY: (SeniorSecondaryTermReportViewSet, SeniorSecondarySessionReportViewSet),
        JUNIOR_SECONDARY: (JuniorSecondaryTermReportViewSet, JuniorSecondarySessionReportViewSet),
        PRIMARY: (PrimaryTermReportViewSet, PrimarySessionReportViewSet),
        NURSERY: (NurseryTermReportViewSet, NurserySessionReportViewSet),
    }.get((level or "").upper())
    if viewsets_by_level is None:
        return None
    view = viewsets_by_level[1 if session else 0](
        request=request, args=(), kwargs={}, action="retrieve", format_kwarg=None)
    return view.get_queryset()


def _open_report(request, level, report_id, session=False):
    """That report if this request may open it, else None (also for a bad id)."""
    reports = _reports_open_to(request, level, session)
    if reports is None:
        return None
    try:
        return reports.prefetch_related(None).filter(pk=report_id).first()
    except (ValueError, ValidationError):
        return None


class ReportGenerationViewSet(TenantFilterMixin, viewsets.ViewSet):
    permission_classes = [ResultsReadOrStaffWrite]

    @action(detail=False, methods=["get"], url_path="verify-report")
    def verify_report_exists(self, request):
        report_id = request.query_params.get("report_id")
        level = request.query_params.get("education_level", "").upper()
        if level not in _TERM_REPORT_MODEL_MAP:
            return Response({"error": "Invalid education level"}, status=400)
        report = _open_report(request, level, report_id)
        if report is None:
            return Response({"exists": False, "error": "Not found"}, status=404)
        return Response(
            {
                "exists": True,
                "report_id": str(report.id),
                "student": getattr(report.student, "full_name", "Unknown"),
                "status": report.status,
            }
        )

    @action(detail=False, methods=["get"], url_path="preview-term-report")
    def preview_term_report(self, request):
        """
        The school's newest term report for a level, printed with its current
        report card settings, so an admin can see a change before parents do.
        """
        if not _is_results_admin(request.user):
            return Response({"error": "Permission denied."}, status=403)
        level = (request.query_params.get("education_level") or "").upper()
        model = _TERM_REPORT_MODEL_MAP.get(level)
        if not model:
            return Response({"error": "Choose Nursery, Primary, Junior Secondary or Senior Secondary."},
                            status=400)
        report = (
            _limit_to_admin_levels(
                model.objects.filter(tenant=getattr(request, "tenant", None),
                                     subject_results__isnull=False), request.user)
            .order_by("-updated_at").values_list("pk", flat=True).first()
        )
        if not report:
            return Response(
                {"error": "There is no term report with results at this level yet to preview."},
                status=404)
        try:
            return get_report_generator(level, request).generate_term_report(report)
        except Exception as exc:
            logger.error("Error generating preview report: %s", exc, exc_info=True)
            return Response({"error": str(exc)}, status=500)

    @action(detail=False, methods=["get"], url_path="download-term-report")
    def download_term_report(self, request):
        report_id = request.query_params.get("report_id")
        education_level = request.query_params.get("education_level")
        if not report_id or not education_level:
            return Response(
                {"error": "report_id and education_level are required"}, status=400
            )
        if _open_report(request, education_level, report_id) is None:
            return Response({"error": "Report not found"}, status=404)
        try:
            generator = get_report_generator(education_level, request)
            return generator.generate_term_report(report_id)
        except ValueError as exc:
            return Response({"error": str(exc)}, status=400)
        except Exception as exc:
            logger.error("Error generating PDF report: %s", exc, exc_info=True)
            return Response({"error": str(exc)}, status=500)

    @action(detail=False, methods=["get"], url_path="download-session-report")
    def download_session_report(self, request):
        report_id = request.query_params.get("report_id")
        education_level = request.query_params.get(
            "education_level", SENIOR_SECONDARY
        ).upper()
        if not report_id:
            return Response({"error": "report_id is required"}, status=400)
        if _open_report(request, education_level, report_id, session=True) is None:
            return Response({"error": "Report not found"}, status=404)
        try:
            return get_report_generator(
                education_level, request
            ).generate_session_report(report_id)
        except Exception as exc:
            logger.error("Error generating session report: %s",
                         exc, exc_info=True)
            return Response({"error": str(exc)}, status=500)


# ── Professional Assignment ───────────────────────────────────────────────────


class ProfessionalAssignmentViewSet(
    TeacherPortalCheckMixin, SectionFilterMixin, viewsets.ViewSet
):
    permission_classes = [IsResultsStaff]
    parser_classes = (MultiPartParser, FormParser)

    def _get_report_model(self, education_level):
        model = _TERM_REPORT_MODEL_MAP.get(education_level.upper())
        if not model:
            raise ValueError(f"Invalid education level: {education_level}")
        return model

    def _can_teacher_edit_remark(self, user, term_report):
        try:
            from teacher.models import Teacher
            from classroom.models import ClassroomTeacherAssignment

            teacher = Teacher.objects.get(user=user)
            enrollment = (
                StudentEnrollment.objects.filter(
                    student=term_report.student, is_active=True
                )
                .select_related("classroom")
                .first()
            )
            if not enrollment:
                return False
            classroom = enrollment.classroom
            if classroom.class_teacher == teacher:
                return True
            return ClassroomTeacherAssignment.objects.filter(
                teacher=teacher, classroom=classroom
            ).exists()
        except Exception:
            return False

    @action(detail=False, methods=["get"], url_path="my-students")
    def get_assigned_students(self, request):
        user = request.user
        es_id = request.query_params.get("exam_session")
        level_filter = request.query_params.get("education_level")

        exam_session = (
            ExamSession.objects.select_related(
                "academic_session", "term", "term__term_type"
            ).filter(id=es_id, tenant=request.tenant).first()
            if es_id
            else ExamSession.objects.select_related(
                "academic_session", "term", "term__term_type"
            )
            .filter(is_active=True, tenant=request.tenant)
            .order_by("-created_at")
            .first()
        )
        if not exam_session:
            return Response({"error": "No active exam session found"}, status=400)

        try:
            from teacher.models import Teacher

            teacher = Teacher.objects.get(user=user)
            assigned_classrooms = (
                apps.get_model("classroom", "Classroom")
                .objects.filter(
                    Q(class_teacher=teacher)
                    | Q(classroomteacherassignment__teacher=teacher)
                )
                .distinct()
            )

            if not assigned_classrooms.exists():
                return Response(
                    {
                        "exam_session": {
                            "id": str(exam_session.id),
                            "name": exam_session.name,
                        },
                        "students": [],
                        "summary": {
                            "total_students": 0,
                            "completed_remarks": 0,
                            "pending_remarks": 0,
                            "completion_percentage": 0,
                        },
                    }
                )

            enrollments = StudentEnrollment.objects.filter(
                classroom__in=assigned_classrooms, is_active=True
            ).select_related(
                "student", "student__user", "student__student_class", "classroom"
            )

            students_data = []
            for enrollment in enrollments:
                student = enrollment.student
                level = student.education_level
                if level_filter and level != level_filter:
                    continue
                try:
                    report_model = self._get_report_model(level)
                    term_report = report_model.objects.filter(
                        student=student, exam_session=exam_session
                    ).first()
                except Exception:
                    term_report = None

                has_remark = bool(
                    term_report and term_report.class_teacher_remark)
                has_sig = bool(
                    term_report
                    and getattr(term_report, "class_teacher_signature", None)
                )
                remark_status = (
                    "completed"
                    if (has_remark and has_sig)
                    else ("draft" if has_remark else "pending")
                )
                students_data.append(
                    {
                        "id": str(student.id),
                        "full_name": student.full_name,
                        "admission_number": student.registration_number,
                        "student_class": (
                            student.student_class.name
                            if student.student_class
                            else enrollment.classroom.name
                        ),
                        "education_level": level,
                        "average_score": _term_report_average(term_report),
                        "term_report_id": str(term_report.id) if term_report else None,
                        "has_remark": has_remark,
                        "remark_status": remark_status,
                        "last_remark": (
                            getattr(term_report, "class_teacher_remark", "")
                            if term_report
                            else ""
                        ),
                    }
                )

            students_data.sort(key=lambda x: (
                x["student_class"], x["full_name"]))
            total = len(students_data)
            completed = sum(
                1 for s in students_data if s["remark_status"] == "completed"
            )
            return Response(
                {
                    "exam_session": {
                        "id": str(exam_session.id),
                        "name": exam_session.name,
                        "term": exam_session.term.name if exam_session.term else None,
                    },
                    "students": students_data,
                    "summary": {
                        "total_students": total,
                        "completed_remarks": completed,
                        "pending_remarks": total - completed,
                        "completion_percentage": (
                            round(completed / total * 100, 2) if total else 0
                        ),
                    },
                }
            )
        except Exception as exc:
            logger.error("Error fetching assigned students: %s",
                         exc, exc_info=True)
            return Response({"error": str(exc)}, status=500)

    @action(detail=False, methods=["post"], url_path="update-remark")
    def update_teacher_remark(self, request):
        report_id = request.data.get("term_report_id")
        level = request.data.get("education_level")
        remark = request.data.get("class_teacher_remark", "").strip()
        if not report_id or not level or not remark:
            return Response(
                {"error": "term_report_id, education_level, and remark are required"},
                status=400,
            )
        serializer = TeacherRemarkUpdateSerializer(
            data={"class_teacher_remark": remark}
        )
        if not serializer.is_valid():
            return Response(serializer.errors, status=400)
        try:
            model = self._get_report_model(level)
            report = model.objects.get(id=report_id, tenant=request.tenant)
            if not self._can_teacher_edit_remark(request.user, report):
                return Response({"error": "Permission denied"}, status=403)
            if is_locked_for(request.user, report):
                return Response({"error": LOCKED}, status=403)
            report.class_teacher_remark = serializer.validated_data[
                "class_teacher_remark"
            ]
            report.save(update_fields=["class_teacher_remark", "updated_at"])
            return Response(
                {"message": "Remark updated", "term_report_id": str(report.id)}
            )
        except Exception as exc:
            return Response({"error": str(exc)}, status=500)

    @action(detail=False, methods=["get"], url_path="my-signature")
    def get_my_signature(self, request):
        """Return the teacher's stored signature URL (empty if none uploaded yet)."""
        try:
            teacher = request.user.teacher
            return Response({
                "signature_url": teacher.signature_url or "",
                "signature_uploaded_at": teacher.signature_uploaded_at,
            })
        except Exception:
            return Response({"signature_url": "", "signature_uploaded_at": None})

    @action(detail=False, methods=["post"], url_path="upload-signature")
    def upload_teacher_signature(self, request):
        sig = request.FILES.get("signature_image")
        if not sig:
            return Response({"error": "signature_image is required"}, status=400)
        if sig.size > 2 * 1024 * 1024:
            return Response({"error": "Max 2MB"}, status=400)
        if sig.content_type not in ("image/png", "image/jpeg", "image/jpg"):
            return Response({"error": "Only PNG/JPEG allowed"}, status=400)
        try:
            result = upload_signature_to_cloudinary(
                sig, request.user, signature_type="teacher"
            )
            # Persist URL on the Teacher profile so it can be reused
            try:
                teacher = request.user.teacher
                teacher.signature_url = result["signature_url"]
                teacher.signature_uploaded_at = timezone.now()
                teacher.save(update_fields=[
                             "signature_url", "signature_uploaded_at"])
            except Exception:
                pass  # Don't fail the upload if the save fails
            return Response(
                {
                    "signature_url": result["signature_url"],
                    "public_id": result["public_id"],
                }
            )
        except Exception as exc:
            return Response({"error": str(exc)}, status=500)

    @action(detail=False, methods=["post"], url_path="apply-signature")
    def apply_signature_to_reports(self, request):
        url = request.data.get("signature_url")
        level = request.data.get("education_level")
        ids = request.data.get("term_report_ids", [])
        if isinstance(ids, str):
            try:
                ids = json.loads(ids)
            except json.JSONDecodeError:
                return Response({"error": "Invalid term_report_ids format"}, status=400)
        if not url or not ids or not level:
            return Response(
                {
                    "error": "signature_url, term_report_ids, and education_level are required"
                },
                status=400,
            )
        try:
            model = self._get_report_model(level)
            updated, errors = 0, []
            with transaction.atomic():
                for rid in ids:
                    try:
                        report = model.objects.get(id=rid, tenant=request.tenant)
                        if not self._can_teacher_edit_remark(request.user, report):
                            errors.append(
                                {"report_id": str(
                                    rid), "error": "Permission denied"}
                            )
                            continue
                        if is_locked_for(request.user, report):
                            errors.append({"report_id": str(rid), "error": LOCKED})
                            continue
                        report.class_teacher_signature = url
                        report.class_teacher_signed_at = timezone.now()
                        report.save(
                            update_fields=[
                                "class_teacher_signature",
                                "class_teacher_signed_at",
                                "updated_at",
                            ]
                        )
                        updated += 1
                    except model.DoesNotExist:
                        errors.append(
                            {"report_id": str(rid), "error": "Not found"})
            resp = {"updated_count": updated, "total_requested": len(ids)}
            if errors:
                resp["errors"] = errors
            return Response(resp)
        except Exception as exc:
            return Response({"error": str(exc)}, status=500)

    @action(detail=False, methods=["get"], url_path="remark-templates")
    def get_remark_templates(self, request):
        return Response(
            {
                "templates": {
                    "nursery": {
                        "excellent": [
                            "{student_name} shows great enthusiasm for learning and interacts positively with classmates."
                        ],
                        "good": [
                            "{student_name} is learning well and shows good behaviour most of the time."
                        ],
                        "average": [
                            "{student_name} is developing basic skills and should participate more actively."
                        ],
                        "needs_improvement": [
                            "{student_name} needs support staying focused and following classroom routines."
                        ],
                    },
                    "primary": {
                        "excellent": [
                            "{student_name} demonstrates strong academic performance and a responsible attitude."
                        ],
                        "good": [
                            "{student_name} shows good understanding and maintains positive classroom behaviour."
                        ],
                        "average": [
                            "{student_name} shows average performance and needs more consistency."
                        ],
                        "needs_improvement": [
                            "{student_name} needs to improve focus and academic commitment."
                        ],
                    },
                    "junior_secondary": {
                        "excellent": [
                            "{student_name} demonstrates excellent academic skills and strong engagement."
                        ],
                        "good": [
                            "{student_name} performs well and participates actively in class activities."
                        ],
                        "average": [
                            "{student_name} shows adequate performance and needs better study habits."
                        ],
                        "needs_improvement": [
                            "{student_name} needs to work on discipline and study consistency."
                        ],
                    },
                    "senior_secondary": {
                        "excellent": [
                            "{student_name} consistently excels academically and shows strong leadership."
                        ],
                        "good": [
                            "{student_name} shows good understanding and maintains a positive attitude."
                        ],
                        "average": [
                            "{student_name} should focus on strengthening weak areas and time management."
                        ],
                        "needs_improvement": [
                            "{student_name} needs to increase effort and participation."
                        ],
                    },
                }
            }
        )


class HeadTeacherAssignmentViewSet(
    TeacherPortalCheckMixin, SectionFilterMixin, viewsets.ViewSet
):
    permission_classes = [IsResultsAdmin]
    parser_classes = (MultiPartParser, FormParser)

    @action(detail=False, methods=["get"], url_path="pending-reviews")
    def get_pending_reviews(self, request):
        """Returns APPROVED reports awaiting head-teacher remark + publication."""
        es_id = request.query_params.get("exam_session")
        exam_session = (
            ExamSession.objects.select_related(
                "academic_session", "term", "term__term_type"
            ).filter(id=es_id, tenant=request.tenant).first()
            if es_id
            else ExamSession.objects.select_related(
                "academic_session", "term", "term__term_type"
            )
            .filter(is_active=True, tenant=request.tenant)
            .order_by("-created_at")
            .first()
        )
        if not exam_session:
            return Response({"error": "No active exam session found"}, status=400)

        pending = []
        for level, model in _TERM_REPORT_MODEL_MAP.items():
            for report in _reports_open_to(request, level).prefetch_related(None).filter(
                exam_session=exam_session, status=APPROVED
            ).select_related("student", "student__user", "student__student_class"):
                pending.append(
                    {
                        "id": str(report.id),
                        "student": {
                            "id": str(report.student.id),
                            "full_name": report.student.full_name,
                            "student_class": (
                                report.student.student_class.name
                                if report.student.student_class
                                else None
                            ),
                        },
                        "education_level": level,
                        "class_teacher_remark": report.class_teacher_remark,
                        "head_teacher_remark": report.head_teacher_remark,
                        "has_head_teacher_remark": bool(report.head_teacher_remark),
                        "has_head_teacher_signature": bool(
                            getattr(report, "head_teacher_signature", None)
                        ),
                        "status": report.status,
                        "average_score": _term_report_average(report),
                    }
                )
        return Response(
            {
                "exam_session": ExamSessionSerializer(exam_session).data,
                "pending_reviews": pending,
                "total_pending": len(pending),
            }
        )

    @action(detail=False, methods=["post"], url_path="update-head-remark")
    def update_head_teacher_remark(self, request):
        report_id = request.data.get("term_report_id")
        level = request.data.get("education_level")
        remark = request.data.get("head_teacher_remark", "").strip()
        if not all([report_id, level, remark]):
            return Response({"error": "All fields are required"}, status=400)
        serializer = HeadTeacherRemarkUpdateSerializer(
            data={"head_teacher_remark": remark}
        )
        if not serializer.is_valid():
            return Response(serializer.errors, status=400)
        model = _TERM_REPORT_MODEL_MAP.get(level.upper())
        if not model:
            return Response({"error": "Invalid education level"}, status=400)
        try:
            report = model.objects.get(id=report_id, tenant=request.tenant)
            if not report.can_edit_head_teacher_remark(request.user):
                return Response({"error": "Permission denied"}, status=403)
            report.head_teacher_remark = serializer.validated_data[
                "head_teacher_remark"
            ]
            report.save(update_fields=["head_teacher_remark", "updated_at"])
            return Response(
                {
                    "message": "Head teacher remark updated",
                    "term_report_id": str(report.id),
                }
            )
        except model.DoesNotExist:
            return Response({"error": "Term report not found"}, status=404)
        except Exception as exc:
            return Response({"error": str(exc)}, status=500)

    @action(detail=False, methods=["get"], url_path="get-head-signature")
    def get_head_signature(self, request):
        """Return the tenant's stored head teacher signature URL."""
        from tenants.models import Tenant
        tenant = getattr(request, "tenant", None)
        if not tenant:
            return Response({"signature_url": "", "signature_uploaded_at": None})
        try:
            settings = tenant.settings
            return Response({
                "signature_url": settings.head_teacher_signature_url or "",
                "signature_uploaded_at": settings.head_teacher_signature_uploaded_at,
            })
        except Exception:
            return Response({"signature_url": "", "signature_uploaded_at": None})

    @action(detail=False, methods=["post"], url_path="upload-head-signature")
    def upload_head_teacher_signature(self, request):
        sig = request.FILES.get("signature_image")
        if not sig:
            return Response({"error": "signature_image is required"}, status=400)
        if sig.size > 2 * 1024 * 1024:
            return Response({"error": "Max 2MB"}, status=400)
        if sig.content_type not in ("image/png", "image/jpeg", "image/jpg"):
            return Response({"error": "Only PNG/JPEG allowed"}, status=400)
        try:
            result = upload_signature_to_cloudinary(
                sig, request.user, signature_type="head_teacher"
            )
            # Persist on TenantSettings so it survives across sessions
            tenant = getattr(request, "tenant", None)
            if tenant:
                try:
                    settings = tenant.settings
                    settings.head_teacher_signature_url = result["signature_url"]
                    settings.head_teacher_signature_uploaded_at = timezone.now()
                    settings.save(update_fields=[
                        "head_teacher_signature_url",
                        "head_teacher_signature_uploaded_at",
                    ])
                except Exception:
                    pass
            return Response(
                {
                    "signature_url": result["signature_url"],
                    "public_id": result["public_id"],
                }
            )
        except Exception as exc:
            return Response({"error": str(exc)}, status=500)

    @action(detail=False, methods=["post"], url_path="apply-head-signature")
    def apply_head_signature(self, request):
        url = request.data.get("signature_url")
        level = request.data.get("education_level")
        ids = request.data.get("term_report_ids", [])
        if isinstance(ids, str):
            try:
                ids = json.loads(ids)
            except json.JSONDecodeError:
                return Response({"error": "Invalid term_report_ids format"}, status=400)
        if not all([url, ids, level]):
            return Response({"error": "All fields are required"}, status=400)
        model = _TERM_REPORT_MODEL_MAP.get(level.upper())
        if not model:
            return Response({"error": "Invalid education level"}, status=400)
        updated, errors = 0, []
        with transaction.atomic():
            for rid in ids:
                try:
                    report = model.objects.get(id=rid, tenant=request.tenant)
                    if not report.can_edit_head_teacher_remark(request.user):
                        errors.append(
                            {"report_id": str(
                                rid), "error": "Permission denied"}
                        )
                        continue
                    report.head_teacher_signature = url
                    report.head_teacher_signed_at = timezone.now()
                    report.save(
                        update_fields=[
                            "head_teacher_signature",
                            "head_teacher_signed_at",
                            "updated_at",
                        ]
                    )
                    updated += 1
                except model.DoesNotExist:
                    errors.append(
                        {"report_id": str(rid), "error": "Not found"})
        return Response({"updated_count": updated, "errors": errors or None})
