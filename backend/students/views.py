from django.contrib.auth import get_user_model
import logging
from .serializers import ResultTokenSerializer
import random
import string
from academics.models import AcademicCalendar, Term
from events.models import Event
from schoolSettings.models import SchoolAnnouncement
from result.family_access import PUBLISHED
from result.models import StudentResult
from attendance.models import Attendance
from .serializers import (
    StudentScheduleSerializer,
    StudentWeeklyScheduleSerializer,
    StudentDailyScheduleSerializer,
    StudentDetailSerializer,
    StudentListSerializer,
    StudentCreateSerializer,
    ResultTokenSerializer,
)
from academics.models import EducationLevel
from .models import Student, ResultCheckToken
from django.utils import timezone
from datetime import date, timedelta, datetime, time
import csv
from django_filters.rest_framework import DjangoFilterBackend
from django.http import HttpResponse
from django.shortcuts import get_object_or_404
from classroom.models import (
    ClassSchedule,
    Classroom,
    Section,
    GradeLevel,
    Stream,
    Class,
)
from django.db.models import Avg, Count, Q
from utils.pagination import LargeResultsPagination
from tenants.mixins import TenantFilterMixin
from utils.section_filtering import SectionFilterMixin, AutoSectionFilterMixin
from schoolSettings.permissions import (
    HasStudentsPermission,
    HasStudentsPermissionOrReadOnly,
)
from rest_framework.decorators import api_view, permission_classes
from rest_framework import viewsets, status, filters
from rest_framework.response import Response
from rest_framework.decorators import action
from rest_framework.permissions import IsAuthenticated, AllowAny, IsAdminUser, BasePermission
from rest_framework.exceptions import PermissionDenied
from common.admin_access import admin_level_access, can_manage_level
from classroom.level_filter import education_level_q


class IsPlatformAdmin(BasePermission):
    """
    Allows access only to platform-level superadmins.
    Tenant admins (is_staff=True only) are explicitly excluded.
    """
    message = "Only platform administrators can perform this action."

    def has_permission(self, request, view):
        if not request.user or not request.user.is_authenticated:
            return False
        # is_platform_staff requires tenant_id is None, so a schools own
        # admin (role='superadmin' but tenant-scoped) is correctly excluded -
        # this docstring already promised that; the old check did not deliver it.
        return request.user.is_platform_staff


class CanAddStudents(BasePermission):
    """
    Adding a student creates working student and parent logins and returns
    their passwords. It used to be open to anyone, signed in or not.

    Now: whoever the viewset's students-write permission admits, plus the
    school's own admins and section admins, who reach the add-student form
    without holding a students-write role. Section admins are narrowed to
    their levels in StudentViewSet.create().
    """

    message = "Only school admins can add students."

    def has_permission(self, request, view):
        if HasStudentsPermissionOrReadOnly().has_permission(request, view):
            return True
        return admin_level_access(request.user, getattr(request, "tenant", None)) != []


logger = logging.getLogger(__name__)

User = get_user_model()


def generate_human_readable_token():
    """
    Generate a human-readable token in format: A7B-2C9-X3Y-5Z1
    Each segment is 3 characters (uppercase letters and digits)
    """
    characters = string.ascii_uppercase + string.digits
    segments = [
        "".join(random.choices(characters, k=3)),
        "".join(random.choices(characters, k=3)),
        "".join(random.choices(characters, k=3)),
        "".join(random.choices(characters, k=3)),
    ]
    return "-".join(segments)


@api_view(["GET"])
@permission_classes([IsPlatformAdmin])
def get_terms_for_tenant(request):
    """
    Platform admin: list all academic terms for a specific tenant.
    Used so the platform admin can see Term IDs and share/use them.

    GET /api/students/admin/terms-for-tenant/?tenant_id=<uuid>
    """
    from tenants.models import Tenant

    tenant_id = request.query_params.get("tenant_id")
    if not tenant_id:
        return Response({"error": "tenant_id is required"}, status=400)

    try:
        tenant = Tenant.objects.get(id=tenant_id)
    except Tenant.DoesNotExist:
        return Response({"error": "Tenant not found"}, status=404)

    terms = (
        Term.objects.filter(tenant=tenant)
        .select_related("term_type", "academic_session")
        .order_by("-academic_session__start_date", "term_type__display_order")
    )

    data = []
    for t in terms:
        session = t.academic_session
        data.append({
            "id": t.id,
            "name": t.name,  # property returning term_type.name
            "term_type": t.term_type.name if t.term_type else "",
            "academic_session": {
                "id": session.id,
                "name": session.name,
            } if session else None,
            "start_date": t.start_date.isoformat() if t.start_date else None,
            "end_date": t.end_date.isoformat() if t.end_date else None,
            "is_current": t.is_current,
            "is_active": t.is_active,
        })

    return Response({
        "tenant": {"id": str(tenant.id), "name": tenant.name},
        "terms": data,
        "count": len(data),
    })


@api_view(["POST"])
@permission_classes([IsAdminUser])
def generate_result_tokens(request):
    """
    Generate result tokens for active students of a school term who do not
    have one for that term yet.

    Students who already hold a token keep it unchanged. Schools print and
    hand out tokens, so running this again after enrolling new students must
    not replace (and so void) every token already in circulation.

    - Platform admin (is_superuser): can generate for any tenant's term.
    - Tenant admin (is_staff, not superuser): can only generate tokens for
      terms that belong to their own tenant.

    Request body:
    {
        "school_term_id": 1,
        "days_until_expiry": 30   // optional — defaults to term end date
    }
    """
    school_term_id = request.data.get("school_term_id")
    days_until_expiry = request.data.get("days_until_expiry")

    if not school_term_id:
        return Response(
            {"error": "school_term_id is required"}, status=status.HTTP_400_BAD_REQUEST
        )

    try:
        school_term = Term.objects.select_related("tenant", "academic_session").get(
            id=school_term_id
        )
    except Term.DoesNotExist:
        return Response(
            {"error": f"School term with id {school_term_id} not found"},
            status=status.HTTP_404_NOT_FOUND,
        )

    tenant = school_term.tenant
    if not tenant:
        return Response(
            {"error": "This term has no associated tenant."},
            status=status.HTTP_400_BAD_REQUEST,
        )

    # Tenant admins can only generate tokens for their own school's terms
    # is_platform_staff requires tenant_id is None, so a schools own admin
    # (role='superadmin' but tenant-scoped) does not skip the tenant-scope
    # check below - previously it incorrectly did.
    is_platform_admin = getattr(request.user, "is_platform_staff", False)
    if not is_platform_admin:
        request_tenant = getattr(request, "tenant", None)
        if not request_tenant or str(request_tenant.id) != str(tenant.id):
            return Response(
                {"error": "You can only generate tokens for your own school's terms."},
                status=status.HTTP_403_FORBIDDEN,
            )

    # Only generate tokens for students belonging to this term's tenant
    tenant_students = (
        Student.objects.filter(tenant=tenant, is_active=True)
        .select_related("user")
    )
    has_token = set(
        ResultCheckToken.objects.filter(
            tenant=tenant, school_term=school_term
        ).values_list("student_id", flat=True)
    )

    created_count = 0
    skipped_count = 0
    errors = []

    if days_until_expiry:
        expiration_datetime = timezone.now() + timedelta(days=int(days_until_expiry))
    else:
        expiration_datetime = timezone.make_aware(
            datetime.combine(school_term.end_date, time.max)
        )

    for student in tenant_students:
        if student.id in has_token:
            skipped_count += 1
            continue
        try:
            token_string = generate_human_readable_token()

            max_retries = 10
            retries = 0
            while (
                ResultCheckToken.objects.filter(
                    tenant=tenant, token=token_string).exists()
                and retries < max_retries
            ):
                token_string = generate_human_readable_token()
                retries += 1

            if retries >= max_retries:
                raise Exception(
                    "Failed to generate unique token after 10 attempts")

            ResultCheckToken.objects.create(
                tenant=tenant,
                student=student,
                school_term=school_term,
                token=token_string,
                expires_at=expiration_datetime,
            )
            created_count += 1

        except Exception as e:
            errors.append({
                "student_id": student.id,
                "username": student.user.username,  # ← through user ✓
                "error": str(e),
            })

    delta = expiration_datetime - timezone.now()

    response_data = {
        "success": True,
        "message": "Result tokens generated successfully",
        "tenant": tenant.name,
        "school_term": school_term.name,
        "academic_session": str(school_term.academic_session),
        "tokens_created": created_count,
        # Existing tokens are never replaced any more; kept for older clients.
        "tokens_updated": 0,
        "tokens_skipped": skipped_count,
        "total_students": created_count + skipped_count,
        "expires_at": expiration_datetime.isoformat(),
        "days_until_expiry": delta.days,
        "expiry_date": expiration_datetime.strftime("%B %d, %Y"),
    }

    if errors:
        response_data["errors"] = errors
        response_data["error_count"] = len(errors)

    return Response(response_data, status=status.HTTP_201_CREATED)


@api_view(["GET"])
@permission_classes([IsAuthenticated])
def get_my_classroom_for_result(request):
    """
    Returns the logged-in student's own classroom details for the result portal.

    This bypasses the SectionFilterMixin which blocks students from querying
    the general classroom list endpoint.

    GET /api/students/my-classroom/
    """
    # TenantMiddleware cannot always resolve a tenant here. It runs before DRF
    # authenticates, so request.user is still anonymous at that point and the
    # middleware's user fallback never fires; a caller that omits
    # X-Tenant-Slug therefore arrives with request.tenant = None. Looking the
    # student up with tenant=None then raised DoesNotExist and this endpoint
    # returned education_level: null, which the student Academics tab treated
    # as "unknown level" and silently defaulted to primary.
    #
    # Fall back to the authenticated user's own tenant, as academics/views.py
    # already does, so the answer does not depend on the caller's headers.
    tenant = getattr(request, "tenant", None)
    if tenant is None:
        tenant = getattr(request.user, "tenant", None)

    try:
        lookup = {"user": request.user}
        if tenant is not None:
            lookup["tenant"] = tenant
        student = Student.objects.select_related(
            "user",
            "student_class",
            "student_class__education_level",
            "section",
        ).get(**lookup)
    except Student.DoesNotExist:
        logger.warning(
            "my-classroom: no Student for user %s (tenant=%s)",
            request.user, tenant,
        )
        return Response({"classroom": None, "education_level": None})

    # Derive a normalised education level string (e.g. "SENIOR_SECONDARY")
    education_level = None
    if student.student_class and student.student_class.education_level:
        el = student.student_class.education_level
        education_level = getattr(el, "level_type", None) or getattr(
            el, "code", None) or str(el)

    # Try to find the Classroom record via the student's section
    classroom_data = None
    if student.section:
        # The classroom they're enrolled in, when it is their section's (a
        # section can have more than one classroom); else any active one.
        classroom = (
            Classroom.objects.select_related("section")
            .filter(section=student.section, is_active=True)
            .annotate(enrolled=Count(
                "studentenrollment",
                filter=Q(studentenrollment__student=student, studentenrollment__is_active=True)))
            .order_by("-enrolled", "-academic_session__is_current", "-term__is_current", "id")
            .first()
        )
        if classroom:
            classroom_data = {
                "id": classroom.id,
                "name": classroom.name,
                "section_name": classroom.section.name if classroom.section else None,
                "education_level": education_level,
            }

    # Fallback: use the computed classroom name from the Student property
    if not classroom_data:
        classroom_data = {
            "id": None,
            "name": student.classroom,  # @property — returns section full_name or class name
            "section_name": student.section.name if student.section else None,
            "education_level": education_level,
        }

    return Response({
        "classroom": classroom_data,
        "education_level": education_level,
        "student_class": student.student_class.name if student.student_class else None,
    })


@api_view(["GET"])
@permission_classes([IsAuthenticated])
def get_student_result_token(request):
    """
    Student endpoint to retrieve their result token for the current/active school term.
    """
    student = request.user
    tenant = getattr(request, "tenant", None)
    current_term = Term.objects.filter(is_current=True, tenant=tenant).first()

    if not current_term:
        return Response(
            {
                "error": "No active school term",
                "has_token": False,
                "message": "Results are not available at this time",
            },
            status=status.HTTP_404_NOT_FOUND,
        )
    try:
        student_profile = Student.objects.get(user=request.user)
    except Student.DoesNotExist:
        return Response({"error": "Student profile not found", "has_token": False}, status=status.HTTP_404_NOT_FOUND)

    try:
        token_obj = ResultCheckToken.objects.get(
            student=student_profile, school_term=current_term, tenant=tenant,
        )
    except ResultCheckToken.DoesNotExist:
        return Response(
            {
                "error": "No result token available for this term",
                "has_token": False,
                "current_term": current_term.name,
                "message": "Your results are not yet available. Please check back later.",
            },
            status=status.HTTP_404_NOT_FOUND,
        )

    if not token_obj.is_valid():
        return Response(
            {
                "error": "Token has expired",
                "has_token": False,
                "expired_at": token_obj.expires_at.isoformat(),
            },
            status=status.HTTP_403_FORBIDDEN,
        )

    serializer = ResultTokenSerializer(token_obj)
    return Response(
        {"has_token": True, "token_data": serializer.data},
        status=status.HTTP_200_OK,
    )


@api_view(["POST"])
@permission_classes([IsAuthenticated])
def verify_result_token(request):
    token_string = request.data.get("token", "").strip().upper()

    if not token_string:
        return Response(
            {"error": "Token is required.", "is_valid": False},
            status=status.HTTP_400_BAD_REQUEST,
        )

    tenant = getattr(request, "tenant", None)
    if not tenant:
        return Response({"error": "Tenant not found."}, status=400)
    # Step 1 — does this token exist?
    try:
        token_obj = ResultCheckToken.objects.select_related(
            "student__user", "school_term"
        ).get(token=token_string, tenant=tenant)
    except ResultCheckToken.DoesNotExist:
        return Response(
            {"error": "Token not found. Please check the token and try again.",
                "is_valid": False},
            status=status.HTTP_404_NOT_FOUND,
        )

    # Step 2 — does this token belong to the logged-in student?
    if token_obj.student.user_id != request.user.pk:  # ← compare via user FK
        return Response(
            {
                "error": "This token does not belong to your account. "
                         "Please use the token issued to you by your school.",
                "is_valid": False,
            },
            status=status.HTTP_403_FORBIDDEN,
        )

    # Step 3 — is the token still valid?
    if timezone.now() > token_obj.expires_at:
        return Response(
            {
                "error": "This token has expired. Contact your school for a new one.",
                "is_valid": False,
                "expires_at": token_obj.expires_at.isoformat(),
            },
            status=status.HTTP_403_FORBIDDEN,
        )

    # token_obj.student IS the Student — no second lookup needed
    student = token_obj.student
    education_level = student.education_level
    current_class = student.classroom

    return Response(
        {
            "is_valid": True,
            "message": "Token verified successfully",
            "school_term": token_obj.school_term.name,
            "expires_at": token_obj.expires_at.isoformat(),
            "student_id": student.id,
            "student_name": student.full_name,
            "education_level": education_level,
            "current_class": current_class,
        },
        status=status.HTTP_200_OK,
    )


@api_view(["GET"])
@permission_classes([IsAdminUser])
def get_all_result_tokens(request):
    """
    Retrieve all result tokens for a specific school term.
    Platform admin: any term. Tenant admin: only their own school's terms.
    """
    school_term_id = request.query_params.get("school_term_id")

    if not school_term_id:
        return Response(
            {"error": "school_term_id is required"}, status=status.HTTP_400_BAD_REQUEST
        )

    try:
        school_term = Term.objects.select_related(
            "tenant").get(id=school_term_id)
    except Term.DoesNotExist:
        return Response(
            {"error": f"School term with id {school_term_id} not found"},
            status=status.HTTP_404_NOT_FOUND,
        )

    # Tenant admin scope check
    # is_platform_staff requires tenant_id is None, so a schools own admin
    # (role='superadmin' but tenant-scoped) does not skip the tenant-scope
    # check below - previously it incorrectly did.
    is_platform_admin = getattr(request.user, "is_platform_staff", False)
    if not is_platform_admin:
        request_tenant = getattr(request, "tenant", None)
        if not request_tenant or str(request_tenant.id) != str(school_term.tenant_id):
            return Response(
                {"error": "You can only view tokens for your own school's terms."},
                status=status.HTTP_403_FORBIDDEN,
            )

    tokens = (
        ResultCheckToken.objects.filter(
            school_term=school_term, tenant=school_term.tenant)
        # ← through student
        .select_related("student__user", "student__student_class", "student__section")
        .order_by("student__user__username")  # ← fix #1: was student__username
    )

    token_data = []
    for token in tokens:
        user = token.student.user

        name_parts = []
        if user.first_name:
            name_parts.append(user.first_name)
        if hasattr(user, "middle_name") and user.middle_name:
            name_parts.append(user.middle_name)
        if user.last_name:
            name_parts.append(user.last_name)

        student_name = " ".join(
            name_parts) if name_parts else user.username

        # Try to get student_class via Student model
        student_class = token.student.classroom or ""
        is_valid = not token.is_used and token.expires_at > timezone.now()

        if token.is_used:
            status_text = "Used"
        elif token.expires_at <= timezone.now():
            status_text = "Expired"
        else:
            status_text = "Active"

        token_data.append({
            "id": token.id,
            "student_name": student_name,
            "username": user.username,          # ← through user
            "student_class": student_class,
            "token": token.token,
            "expires_at": token.expires_at.isoformat(),
            "is_valid": is_valid,
            "status": status_text,
        })

    # Calculate statistics
    total = len(token_data)
    active = sum(1 for t in token_data if t["status"] == "Active")
    expired = sum(1 for t in token_data if t["status"] == "Expired")
    used = sum(1 for t in token_data if t["status"] == "Used")

    return Response(
        {
            "tokens": token_data,
            "total": total,
            "statistics": {
                "total": total,
                "active": active,
                "expired": expired,
                "used": used,
            },
            "school_term": school_term.name,
            "academic_session": str(school_term.academic_session),
        },
        status=status.HTTP_200_OK,
    )


@api_view(["DELETE"])
@permission_classes([IsPlatformAdmin])
def delete_expired_tokens(request):
    """
    Admin endpoint to delete expired result tokens.
    """
    expired_tokens = ResultCheckToken.objects.filter(
        expires_at__lt=timezone.now())
    count = expired_tokens.count()

    # Get breakdown by term before deleting
    from django.db.models import Count

    breakdown = list(
        expired_tokens.values(
            "tenant__name", "school_term__name").annotate(count=Count("id"))
    )

    expired_tokens.delete()

    return Response(
        {
            "success": True,
            "message": f"Successfully deleted {count} expired tokens",
            "deleted_count": count,
            "breakdown": breakdown,
        },
        status=status.HTTP_200_OK,
    )


@api_view(["DELETE"])
@permission_classes([IsAdminUser])
def delete_all_tokens_for_term(request):
    """
    Delete ALL tokens for a specific term.
    Platform admin: any term. Tenant admin: only their own school's terms.

    Request body: { "school_term_id": 1 }
    """
    school_term_id = request.data.get("school_term_id")

    if not school_term_id:
        return Response(
            {"error": "school_term_id is required"}, status=status.HTTP_400_BAD_REQUEST
        )

    try:
        school_term = Term.objects.select_related(
            "tenant").get(id=school_term_id)
    except Term.DoesNotExist:
        return Response(
            {"error": f"School term with id {school_term_id} not found"},
            status=status.HTTP_404_NOT_FOUND,
        )

    # Tenant admin scope check
    # is_platform_staff requires tenant_id is None, so a schools own admin
    # (role='superadmin' but tenant-scoped) does not skip the tenant-scope
    # check below - previously it incorrectly did.
    is_platform_admin = getattr(request.user, "is_platform_staff", False)
    if not is_platform_admin:
        request_tenant = getattr(request, "tenant", None)
        if not request_tenant or str(request_tenant.id) != str(school_term.tenant_id):
            return Response(
                {"error": "You can only delete tokens for your own school's terms."},
                status=status.HTTP_403_FORBIDDEN,
            )

    tokens = ResultCheckToken.objects.filter(school_term=school_term)
    count = tokens.count()
    tokens.delete()

    return Response(
        {
            "success": True,
            "message": f"Successfully deleted all {count} tokens for {school_term.name}",
            "deleted_count": count,
            "school_term": school_term.name,
        },
        status=status.HTTP_200_OK,
    )


def get_student_schedule_entries(student):
    """
    Helper function to get schedule entries for a student using FK relationships.
    Now simplified to use direct FK lookups instead of string parsing.
    """
    logger.info(f"=== Getting schedule for student: {student.full_name} ===")
    logger.info(f"Student class FK: {student.student_class}")
    logger.info(f"Student section FK: {student.section}")
    logger.info(f"Student stream FK: {student.stream}")

    # Start with empty queryset
    schedule_qs = ClassSchedule.objects.none()

    # Method 1: Direct FK-based lookup
    if student.student_class:
        try:
            # Build classroom filter based on available FK data
            classroom_filters = Q()

            # Filter by grade level from student_class
            classroom_filters &= Q(section__grade_level=student.student_class)

            # If section is specified, filter by it
            if student.section:
                classroom_filters &= Q(section=student.section)

            # For Senior Secondary, filter by stream if available
            if student.stream:
                classroom_filters &= Q(stream=student.stream)

            # Find matching classrooms
            classrooms = Classroom.objects.filter(
                classroom_filters, tenant=student.tenant)

            if classrooms.exists():
                # Get schedules for these classrooms
                schedule_qs = ClassSchedule.objects.filter(
                    classroom__in=classrooms, is_active=True
                ).select_related(
                    "subject",
                    "teacher__user",
                    "classroom__section",
                    "classroom__stream",
                )

                if schedule_qs.exists():
                    logger.info(
                        f"✓ Found {schedule_qs.count()} schedule entries via FK relationships"
                    )
                    return schedule_qs
                else:
                    logger.info(
                        f"✗ No active schedules found for matched classrooms")
            else:
                logger.info(
                    f"✗ No classrooms found matching student's FK data")

        except Exception as e:
            logger.error(f"✗ Error in FK-based schedule lookup: {str(e)}")

    # Method 2: Fallback using the computed classroom property
    # This handles cases where classroom string exists but FKs aren't fully set
    if hasattr(student, "classroom") and student.classroom:
        try:
            # Try exact match on classroom name
            classroom = Classroom.objects.filter(
                name__iexact=student.classroom.strip(), tenant=student.tenant
            ).first()

            if classroom:
                schedule_qs = ClassSchedule.objects.filter(
                    classroom=classroom, is_active=True
                ).select_related(
                    "subject",
                    "teacher__user",
                    "classroom__section",
                    "classroom__stream",
                )

                if schedule_qs.exists():
                    logger.info(
                        f"✓ Found {schedule_qs.count()} schedules via classroom property fallback"
                    )
                    return schedule_qs
            else:
                logger.info(
                    f"✗ No classroom found with name: {student.classroom}")

        except Exception as e:
            logger.error(f"✗ Error in classroom property fallback: {str(e)}")

    logger.warning(f"✗ No schedules found for student {student.full_name}")
    return ClassSchedule.objects.none()


def group_schedule_by_day(schedule_data):
    """Group schedule entries by day of week"""
    days = [
        "MONDAY",
        "TUESDAY",
        "WEDNESDAY",
        "THURSDAY",
        "FRIDAY",
        "SATURDAY",
        "SUNDAY",
    ]
    schedule_by_day = {day.lower(): [] for day in days}

    for entry in schedule_data:
        day = entry.get("day_of_week", "").upper()
        if day in days:
            schedule_by_day[day.lower()].append(entry)

    # Sort each day's schedule by start time
    for day in schedule_by_day:
        schedule_by_day[day].sort(key=lambda x: x.get("start_time", "00:00"))

    return schedule_by_day


def get_student_from_user(user):
    """Helper function to get student profile from user"""
    if hasattr(user, "student_profile"):
        return user.student_profile
    else:
        return Student.objects.select_related(
            "user", "student_class", "section", "stream"
        ).get(user=user)


def get_user_display_name(user):
    """Safely build a user's display name without assuming get_full_name exists."""
    try:
        if hasattr(user, "get_full_name") and callable(user.get_full_name):
            name = user.get_full_name()
            if name:
                return name
    except Exception:
        pass
    # Fallbacks
    first = getattr(user, "first_name", "") or ""
    last = getattr(user, "last_name", "") or ""
    full_name = f"{first} {last}".strip()
    if full_name:
        return full_name
    # Final fallback to username or string
    return getattr(user, "username", str(user))


@api_view(["GET"])
@permission_classes([IsAuthenticated])
def student_schedule_view(request):
    """Get schedule for current student"""
    logger.info(f"Schedule view called by user: {request.user.username}")

    try:
        student = get_student_from_user(request.user)
        logger.info(f"Found student: {student}")

        schedule_entries = get_student_schedule_entries(student)

        if not schedule_entries.exists():
            return Response(
                {
                    "detail": "No schedule found for this student.",
                    "debug_info": {
                        "student_classroom": getattr(student, "classroom", None),
                        "student_class": (
                            str(student.student_class)
                            if student.student_class
                            else None
                        ),
                        "section": str(student.section) if student.section else None,
                        "stream": str(student.stream) if student.stream else None,
                        "education_level": student.education_level,
                    },
                },
                status=404,
            )

        serializer = StudentScheduleSerializer(schedule_entries, many=True)
        schedule_by_day = group_schedule_by_day(serializer.data)

        return Response(
            {
                "student_info": {
                    "id": student.id,
                    "name": student.full_name,
                    "class": student.student_class.name if student.student_class else "",
                    "classroom": getattr(student, "classroom", None),
                },
                "schedule": serializer.data,
                "schedule_by_day": schedule_by_day,
                "total_periods": len(serializer.data),
            }
        )

    except Student.DoesNotExist:
        return Response({"error": "Student profile not found"}, status=404)
    except Exception as e:
        logger.error(f"Error in student_schedule_view: {str(e)}")
        return Response({"error": f"Failed to fetch schedule: {str(e)}"}, status=500)


def _with_parent_count(queryset):
    """Count each pupil's parents in the same query.

    StudentListSerializer.parent_count ran a COUNT per pupil, and the list
    also prefetched every parent's full profile, which nothing read.
    """
    from django.db.models import Count, IntegerField, OuterRef, Subquery
    from django.db.models.functions import Coalesce

    from parent.models import ParentStudentRelationship

    counts = (
        ParentStudentRelationship.objects.filter(student=OuterRef("pk"))
        .order_by()
        .values("student")
        .annotate(c=Count("id"))
        .values("c")
    )
    return queryset.annotate(
        _parent_count=Coalesce(Subquery(counts, output_field=IntegerField()), 0)
    )


# A pupil's photo, as uploaded; Cloudinary stores a 600px copy.
PHOTO_MAX_BYTES = 8 * 1024 * 1024


class StudentViewSet(TenantFilterMixin, AutoSectionFilterMixin, viewsets.ModelViewSet):
    """
    CRITICAL: TenantFilterMixin MUST be first to ensure tenant isolation.
    ViewSet for managing students with proper tenant filtering and section access control.
    """

    queryset = Student.objects.all()
    permission_classes = [HasStudentsPermissionOrReadOnly]
    # School and section admins edit and remove students by role. Every
    # object lookup is section-filtered, and perform_update() stops a
    # section admin moving a pupil into another section's class.
    section_admin_modules = {"students"}
    pagination_class = LargeResultsPagination
    filter_backends = [
        DjangoFilterBackend,
        filters.SearchFilter,
        filters.OrderingFilter,
    ]
    filterset_fields = [
        "user",
        "student_class",  # FK to Class
        "section",  # FK to Section
        "stream",  # FK to Stream
        "gender",
        "is_active",
    ]
    search_fields = [
        "user__first_name",
        "user__last_name",
        "user__middle_name",
        "user__email",
        "parent_contact",
        "registration_number",
        "user__username",
    ]
    ordering_fields = ["user__first_name", "admission_date", "date_of_birth"]
    ordering = ["student_class__order", "user__first_name"]

    def get_queryset(self):
        """
        Optimize queryset with select_related for better performance.
        CRITICAL: Calls super() first to apply tenant filtering from TenantFilterMixin.
        """
        # Check if user is querying by user parameter (student viewing their own record)
        user_filter = self.request.query_params.get("user", None)
        is_self_query = (
            self.request.user.is_authenticated
            and user_filter
            and str(self.request.user.id) == str(user_filter)
        )

        # A student may only ever see their own record, so treat any student
        # request as a self-query even without ?user=. Detail routes such as
        # /students/students/77/ carry no query params, so they fell through to
        # section filtering -- which has no education-level branch for students
        # -- and returned zero rows, 404ing a student on her own record.
        if not is_self_query and self.request.user.is_authenticated:
            role = str(getattr(self.request.user, "role", "") or "").lower()
            if role == "student":
                is_self_query = True
                user_filter = self.request.user.id

        logger.info(
            f"🔍 StudentViewSet.get_queryset: user_filter={user_filter}, user.id={self.request.user.id}, is_self_query={is_self_query}"
        )

        # CRITICAL: If student is viewing their own record, skip AutoSectionFilterMixin
        if is_self_query:
            logger.info(
                f"✅ Self-query detected for user {user_filter}, bypassing section filtering"
            )
            queryset = Student.objects.all()

            # Apply tenant filtering manually
            tenant = getattr(self.request, "tenant", None)
            logger.info(f"🏢 Tenant from request: {tenant}")
            if tenant:
                queryset = queryset.filter(tenant_id=tenant.id)
                logger.info(
                    f"📊 After tenant filter: {queryset.count()} students")

            # Add performance optimizations - FIXED: Use correct FK names
            queryset = queryset.select_related(
                "user",
                "student_class",  # FK to Class (which is the grade level)
                "student_class__education_level",
                # Student.classroom reads section.full_name, which reads
                # the section's class: one query per row without this.
                "section__class_grade",
                "stream",
                "stream__stream_type_new",
            )
            queryset = _with_parent_count(queryset)

            # Filter by the specific user
            queryset = queryset.filter(user_id=user_filter)
            logger.info(f"📊 After user filter: {queryset.count()} students")

            return queryset

        # CRITICAL: For non-self queries, call super() to apply tenant and section filtering
        logger.info(f"⚙️ Not a self-query, using standard filtering")
        queryset = super().get_queryset()

        # Add performance optimizations - FIXED: Use correct FK names
        queryset = queryset.select_related(
            "user",
            "student_class",  # FK to Class (which is the grade level)
            "student_class__education_level",
            "section__class_grade",
            "stream",
            "stream__stream_type_new",
        )
        queryset = _with_parent_count(queryset)

        # ?education_level=PRIMARY, so the admin list filters every page and
        # not just the one the browser holds.
        level_q = education_level_q(
            "student_class__education_level",
            self.request.query_params.get("education_level"),
        )
        if level_q is not None:
            queryset = queryset.filter(level_q)

        return queryset

    def get_serializer_class(self):
        """Return appropriate serializer based on action."""
        if self.action == "list":
            return StudentListSerializer
        elif self.action == "create":
            return StudentCreateSerializer
        elif self.action in [
            "schedule",
            "student_schedule",
            "weekly_schedule",
            "daily_schedule",
        ]:
            return StudentScheduleSerializer
        return StudentDetailSerializer

    def _get_time_ago(self, past_date):
        """Helper method to calculate time ago string"""
        from django.utils import timezone

        if isinstance(past_date, date) and not isinstance(past_date, datetime):
            past_datetime = datetime.combine(past_date, time.min)
            past_datetime = (
                timezone.make_aware(past_datetime)
                if timezone.is_naive(past_datetime)
                else past_datetime
            )
        elif isinstance(past_date, datetime):
            past_datetime = (
                timezone.make_aware(past_date)
                if timezone.is_naive(past_date)
                else past_date
            )
        else:
            return "Unknown"

        now = timezone.now()
        diff = now - past_datetime

        if diff.days > 365:
            years = diff.days // 365
            return f"{years} year{'s' if years != 1 else ''} ago"
        elif diff.days > 30:
            months = diff.days // 30
            return f"{months} month{'s' if months != 1 else ''} ago"
        elif diff.days > 0:
            return f"{diff.days} day{'s' if diff.days != 1 else ''} ago"
        elif diff.seconds > 3600:
            hours = diff.seconds // 3600
            return f"{hours} hour{'s' if hours != 1 else ''} ago"
        elif diff.seconds > 60:
            minutes = diff.seconds // 60
            return f"{minutes} minute{'s' if minutes != 1 else ''} ago"
        else:
            return "Just now"

    def retrieve(self, request, pk=None):
        """Standard retrieve method for numeric IDs only."""
        try:
            student = (
                self.get_queryset()
                .select_related(
                    "user",
                    "student_class",
                    "student_class__education_level",  # ← critical for education_level property
                    "section",
                    "stream",
                    "stream__stream_type_new",
                )
                .get(pk=pk)
            )
            serializer = StudentDetailSerializer(
                student, context={"request": request})
            return Response(serializer.data)
        except Student.DoesNotExist:
            return Response(
                {"detail": f"Student with id '{pk}' not found."},
                status=status.HTTP_404_NOT_FOUND,
            )

    @action(detail=False, methods=["get"], url_path="my-schedule")
    def my_schedule(self, request):
        """Get current user's schedule."""
        try:
            student = get_student_from_user(request.user)
            schedule_entries = get_student_schedule_entries(student)

            if not schedule_entries.exists():
                return Response(
                    {
                        "detail": "No schedule found for your profile.",
                        "debug_info": {
                            "classroom": getattr(student, "classroom", None),
                            "student_class": (
                                str(student.student_class)
                                if student.student_class
                                else None
                            ),
                            "section": (
                                str(student.section) if student.section else None
                            ),
                            "stream": str(student.stream) if student.stream else None,
                            "education_level": student.education_level,
                        },
                    },
                    status=404,
                )

            serializer = StudentScheduleSerializer(schedule_entries, many=True)
            schedule_by_day = group_schedule_by_day(serializer.data)

            return Response(
                {
                    "student_info": {
                        "id": student.id,
                        "name": student.full_name,
                        "class": student.student_class.name if student.student_class else "",
                        "classroom": getattr(student, "classroom", None),
                    },
                    "schedule": serializer.data,
                    "schedule_by_day": schedule_by_day,
                    "total_periods": len(serializer.data),
                }
            )

        except Student.DoesNotExist:
            return Response({"error": "Student profile not found"}, status=404)
        except Exception as e:
            return Response(
                {"error": f"Failed to fetch schedule: {str(e)}"}, status=500
            )

    @action(detail=False, methods=["get"], url_path="my-weekly-schedule")
    def my_weekly_schedule(self, request):
        """Get current user's weekly schedule."""
        try:
            student = get_student_from_user(request.user)

            schedule_entries = get_student_schedule_entries(student)
            if not schedule_entries.exists():
                return Response(
                    {"detail": "No schedule found for this student."}, status=404
                )

            serializer = StudentScheduleSerializer(schedule_entries, many=True)
            schedule_by_day = group_schedule_by_day(serializer.data)

            total_periods = len(serializer.data)
            unique_subjects = set(entry["subject_name"]
                                  for entry in serializer.data)
            unique_teachers = set(entry["teacher_name"]
                                  for entry in serializer.data)

            days_with_classes = sum(
                1 for _, periods in schedule_by_day.items() if periods
            )
            avg_daily_periods = (
                total_periods / days_with_classes if days_with_classes > 0 else 0
            )

            weekly_data = {
                "student_id": student.id,
                "student_name": student.full_name,
                "classroom_name": getattr(student, "classroom", None),
                "education_level": student.education_level_display,
                "academic_year": "2024-2025",
                "term": "Current Term",
                "monday": schedule_by_day.get("monday", []),
                "tuesday": schedule_by_day.get("tuesday", []),
                "wednesday": schedule_by_day.get("wednesday", []),
                "thursday": schedule_by_day.get("thursday", []),
                "friday": schedule_by_day.get("friday", []),
                "saturday": schedule_by_day.get("saturday", []),
                "sunday": schedule_by_day.get("sunday", []),
                "total_periods_per_week": total_periods,
                "total_subjects": len(unique_subjects),
                "total_teachers": len(unique_teachers),
                "average_daily_periods": round(avg_daily_periods, 1),
            }

            return Response(weekly_data)

        except Student.DoesNotExist:
            return Response(
                {"error": "Student profile not found"},
                status=status.HTTP_404_NOT_FOUND,
            )
        except Exception as e:
            return Response(
                {"error": f"Failed to fetch weekly schedule: {str(e)}"},
                status=status.HTTP_500_INTERNAL_SERVER_ERROR,
            )

    @action(detail=False, methods=["get"], url_path="my-current-period")
    def my_current_period(self, request):
        """Get current user's current period."""
        try:
            student = get_student_from_user(request.user)

            now = datetime.now()
            current_time = now.time()
            current_day = now.strftime("%A").upper()

            schedule_entries = get_student_schedule_entries(student)
            today_schedule = schedule_entries.filter(day_of_week=current_day)

            current_period = None
            next_period = None

            for entry in today_schedule:
                start_time = entry.start_time
                end_time = entry.end_time

                if start_time <= current_time <= end_time:
                    current_period = {
                        "subject": entry.subject.name if entry.subject else "Unknown",
                        "teacher": (
                            get_user_display_name(entry.teacher.user)
                            if entry.teacher and entry.teacher.user
                            else "Unknown"
                        ),
                        "start_time": start_time.strftime("%H:%M"),
                        "end_time": end_time.strftime("%H:%M"),
                        "classroom": (
                            entry.classroom.name if entry.classroom else "Unknown"
                        ),
                        "is_current": True,
                    }
                    break
                elif start_time > current_time and not next_period:
                    next_period = {
                        "subject": entry.subject.name if entry.subject else "Unknown",
                        "teacher": (
                            get_user_display_name(entry.teacher.user)
                            if entry.teacher and entry.teacher.user
                            else "Unknown"
                        ),
                        "start_time": start_time.strftime("%H:%M"),
                        "end_time": end_time.strftime("%H:%M"),
                        "classroom": (
                            entry.classroom.name if entry.classroom else "Unknown"
                        ),
                        "is_next": True,
                    }

            return Response(
                {
                    "student_name": student.full_name,
                    "current_time": current_time.strftime("%H:%M"),
                    "current_day": current_day,
                    "current_period": current_period,
                    "next_period": next_period,
                    "message": (
                        "No active period"
                        if not current_period
                        else "Currently in session"
                    ),
                }
            )

        except Student.DoesNotExist:
            return Response(
                {"error": "Student profile not found"},
                status=status.HTTP_404_NOT_FOUND,
            )
        except Exception as e:
            return Response(
                {"error": f"Failed to get current period: {str(e)}"},
                status=status.HTTP_500_INTERNAL_SERVER_ERROR,
            )

    @action(detail=True, methods=["post", "delete"], url_path="photo")
    def photo(self, request, pk=None):
        """
        Add, change (POST, multipart `photo`) or remove (DELETE) a pupil's
        photo. Optional: a pupil without one shows initials in the app and a
        blank photo box on the report.

        Only the school's admins: writes on this viewset already need
        HasStudentsPermissionOrReadOnly, and get_object() keeps a section
        admin to their own pupils. Students and parents are refused outright
        even if a role ever grants them students-write.
        """
        role = (getattr(request.user, "role", "") or "").lower()
        if role in ("student", "parent"):
            raise PermissionDenied("Only the school's admins can change a pupil's photo.")
        student = self.get_object()

        if request.method == "DELETE":
            # Only the photo column: Student.save() re-validates the whole
            # record, and an unrelated problem there mustn't block a photo.
            Student.objects.filter(pk=student.pk).update(profile_picture=None)
            return Response({"profile_picture": None})

        file_obj = request.FILES.get("photo")
        if not file_obj:
            return Response({"error": "Choose a photo to upload."}, status=400)
        if not (file_obj.content_type or "").startswith("image/"):
            return Response({"error": "The photo must be an image (JPG or PNG)."}, status=400)
        if file_obj.size > PHOTO_MAX_BYTES:
            return Response(
                {"error": f"The photo must be under {PHOTO_MAX_BYTES // (1024 * 1024)} MB."},
                status=400,
            )

        import cloudinary.uploader

        tenant = getattr(request, "tenant", None) or student.tenant
        try:
            result = cloudinary.uploader.upload(
                file_obj,
                folder=f"student_photos/{getattr(tenant, 'slug', 'school')}",
                public_id=f"student_{student.pk}",
                overwrite=True,
                invalidate=True,
                resource_type="image",
                # Passport size is all the app and report ever show, so the
                # stored copy is small whatever the phone or camera took.
                transformation=[
                    {"width": 600, "height": 600, "crop": "limit"},
                    {"quality": "auto"},
                    {"fetch_format": "jpg"},
                ],
            )
        except Exception as exc:
            logger.error("Student photo upload failed for %s: %s", student.pk, exc)
            return Response({"error": "The photo could not be uploaded. Please try again."}, status=502)

        Student.objects.filter(pk=student.pk).update(profile_picture=result["secure_url"])
        return Response({"profile_picture": result["secure_url"]})

    @action(detail=True, methods=["get"])
    def schedule(self, request, pk=None):
        """Get complete schedule for a specific student"""
        student = self.get_object()
        schedule_entries = get_student_schedule_entries(student)

        if not schedule_entries.exists():
            return Response(
                {
                    "detail": "No schedule found for this student.",
                    "student_info": {
                        "id": student.id,
                        "name": student.full_name,
                        "classroom": getattr(student, "classroom", None),
                    },
                },
                status=404,
            )

        serializer = StudentScheduleSerializer(schedule_entries, many=True)
        schedule_by_day = group_schedule_by_day(serializer.data)

        return Response(
            {
                "student_info": {
                    "id": student.id,
                    "name": student.full_name,
                    "class": student.student_class.name if student.student_class else "",
                    "classroom": getattr(student, "classroom", None),
                    "education_level": student.education_level_display,
                },
                "schedule": serializer.data,
                "schedule_by_day": schedule_by_day,
                "statistics": {
                    "total_periods": len(serializer.data),
                    "subjects_count": len(
                        set(entry["subject_name"] for entry in serializer.data)
                    ),
                    "teachers_count": len(
                        set(entry["teacher_name"] for entry in serializer.data)
                    ),
                },
            }
        )

    @action(detail=True, methods=["get"])
    def weekly_schedule(self, request, pk=None):
        """Get weekly schedule view for a specific student"""
        student = self.get_object()
        schedule_entries = get_student_schedule_entries(student)

        if not schedule_entries.exists():
            return Response(
                {"detail": "No schedule found for this student."}, status=404
            )

        serializer = StudentScheduleSerializer(schedule_entries, many=True)
        schedule_by_day = group_schedule_by_day(serializer.data)

        total_periods = len(serializer.data)
        unique_subjects = set(entry["subject_name"]
                              for entry in serializer.data)
        unique_teachers = set(entry["teacher_name"]
                              for entry in serializer.data)

        days_with_classes = sum(
            1 for day, periods in schedule_by_day.items() if periods
        )
        avg_daily_periods = (
            total_periods / days_with_classes if days_with_classes > 0 else 0
        )

        weekly_data = {
            "student_id": student.id,
            "student_name": student.full_name,
            "classroom_name": getattr(student, "classroom", None),
            "education_level": student.education_level_display,
            "academic_year": "2024-2025",
            "term": "Current Term",
            "monday": schedule_by_day.get("monday", []),
            "tuesday": schedule_by_day.get("tuesday", []),
            "wednesday": schedule_by_day.get("wednesday", []),
            "thursday": schedule_by_day.get("thursday", []),
            "friday": schedule_by_day.get("friday", []),
            "saturday": schedule_by_day.get("saturday", []),
            "sunday": schedule_by_day.get("sunday", []),
            "total_periods_per_week": total_periods,
            "total_subjects": len(unique_subjects),
            "total_teachers": len(unique_teachers),
            "average_daily_periods": round(avg_daily_periods, 1),
        }

        return Response(weekly_data)

    @action(detail=True, methods=["get"])
    def daily_schedule(self, request, pk=None):
        """Get daily schedule for a specific student"""
        student = self.get_object()

        date_str = request.query_params.get("date")
        if date_str:
            try:
                target_date = datetime.strptime(date_str, "%Y-%m-%d").date()
            except ValueError:
                return Response(
                    {"error": "Invalid date format. Use YYYY-MM-DD"}, status=400
                )
        else:
            target_date = date.today()

        day_of_week = target_date.strftime("%A").upper()

        schedule_entries = get_student_schedule_entries(student)
        daily_entries = schedule_entries.filter(day_of_week=day_of_week)

        serializer = StudentScheduleSerializer(daily_entries, many=True)

        current_time = datetime.now().time()
        current_period = None
        next_period = None

        sorted_periods = sorted(
            serializer.data, key=lambda x: x.get("start_time", "00:00")
        )

        for i, period in enumerate(sorted_periods):
            start_time = datetime.strptime(
                period["start_time"], "%H:%M:%S").time()
            end_time = datetime.strptime(period["end_time"], "%H:%M:%S").time()

            if start_time <= current_time <= end_time:
                current_period = period
            elif start_time > current_time and not next_period:
                next_period = period

        daily_data = {
            "student_id": student.id,
            "student_name": student.full_name,
            "classroom_name": getattr(student, "classroom", None),
            "date": target_date,
            "day_of_week": day_of_week,
            "periods": sorted_periods,
            "total_periods": len(sorted_periods),
            "current_period": current_period,
            "next_period": next_period,
        }

        return Response(daily_data)

    @action(detail=False, methods=["get"])
    def dashboard(self, request):
        """Get comprehensive dashboard data for the logged-in student."""
        logger.info(f"Dashboard request from user: {request.user.username}")

        try:
            student = get_student_from_user(request.user)
        except Student.DoesNotExist:
            return Response(
                {"error": "User is not a student",
                    "username": request.user.username},
                status=status.HTTP_400_BAD_REQUEST,
            )

        today = date.today()

        # Attendance: the report card's figure for this term, not every
        # register row ever with Late counted as absent.
        from attendance.term_rate import term_attendance

        term_rate = term_attendance(student)

        # Get recent attendance (last 30 days)
        thirty_days_ago = today - timedelta(days=30)
        recent_attendance = Attendance.objects.filter(
            student=student, date__gte=thirty_days_ago
        ).order_by("-date")[:10]

        # Published results only, as on the results pages: this used to show a
        # student their drafts, and average them in, before the school's release.
        results = StudentResult.objects.filter(student=student, status=PUBLISHED)
        total_subjects = results.values("subject").distinct().count()

        if results.exists():
            average_score = (
                sum(result.percentage for result in results if result.percentage)
                / results.count()
            )
        else:
            average_score = 0

        # Get recent activities
        recent_activities = []

        recent_results = results.order_by("-created_at")[:5]
        for result in recent_results:
            recent_activities.append(
                {
                    "type": "result",
                    "title": f"{result.subject.name} Result",
                    "description": f"Score: {result.total_score} ({result.percentage}%)",
                    "date": result.created_at.strftime("%Y-%m-%d"),
                    "time_ago": self._get_time_ago(result.created_at),
                }
            )

        for attendance in recent_attendance[:5]:
            recent_activities.append(
                {
                    "type": "attendance",
                    "title": f"Attendance - {attendance.get_status_display()}",
                    "description": f"Section: {attendance.section.name}",
                    "date": attendance.date.strftime("%Y-%m-%d"),
                    "time_ago": self._get_time_ago(attendance.date),
                }
            )

        recent_activities.sort(key=lambda x: x["date"], reverse=True)
        recent_activities = recent_activities[:5]

        # Get announcements
        tenant = getattr(request, "tenant", None)
        all_announcements = SchoolAnnouncement.objects.filter(
            tenant=tenant,
            is_active=True,
            start_date__lte=timezone.now(),
            end_date__gte=timezone.now(),
        ).order_by("-is_pinned", "-created_at")

        announcements = [
            announcement
            for announcement in all_announcements
            if "student" in announcement.target_audience
        ][:5]

        announcements_data = []
        for announcement in announcements:
            announcements_data.append(
                {
                    "id": announcement.id,
                    "title": announcement.title,
                    "content": announcement.content,
                    "type": announcement.announcement_type,
                    "is_pinned": announcement.is_pinned,
                    "created_at": announcement.created_at.strftime("%Y-%m-%d %H:%M"),
                    "time_ago": self._get_time_ago(announcement.created_at),
                }
            )

        # Get upcoming events
        upcoming_events = Event.objects.filter(
            tenant=tenant,
            is_active=True, is_published=True, start_date__gte=timezone.now()
        ).order_by("start_date")[:5]

        events_data = []
        for event in upcoming_events:
            events_data.append(
                {
                    "id": event.id,
                    "title": event.title,
                    "subtitle": event.subtitle,
                    "description": event.description,
                    "type": event.event_type,
                    "start_date": (
                        event.start_date.strftime("%Y-%m-%d")
                        if event.start_date
                        else None
                    ),
                    "end_date": (
                        event.end_date.strftime(
                            "%Y-%m-%d") if event.end_date else None
                    ),
                    "days_until": (
                        (event.start_date.date() - today).days
                        if event.start_date
                        else None
                    ),
                }
            )

        # Get academic calendar
        academic_calendar = AcademicCalendar.objects.filter(
            tenant=tenant, is_active=True, start_date__gte=today
        ).select_related("event_type").order_by("start_date")[:10]

        calendar_data = []
        for event in academic_calendar:
            calendar_data.append(
                {
                    "id": event.id,
                    "title": event.title,
                    "description": event.description,
                    "type": event.event_type.name,
                    "start_date": event.start_date.strftime("%Y-%m-%d"),
                    "end_date": (
                        event.end_date.strftime(
                            "%Y-%m-%d") if event.end_date else None
                    ),
                    "location": event.location,
                    "days_until": (event.start_date - today).days,
                }
            )

        dashboard_data = {
            "student_info": {
                "name": student.full_name,
                "class": student.student_class.name if student.student_class else "",
                # Class and section ("Primary 3 Silver"): "class" alone doesn't
                # change when a student moves to another section.
                "classroom": student.classroom,
                "education_level": student.education_level_display,
                "registration_number": student.registration_number,
                "admission_date": (
                    student.admission_date.strftime("%Y-%m-%d")
                    if student.admission_date
                    else None
                ),
            },
            "statistics": {
                "performance": {
                    "average_score": round(average_score, 1),
                    "label": "Average Score",
                },
                "attendance": {
                    "rate": term_rate["percentage"],
                    "present": term_rate["times_present"],
                    "total": term_rate["times_opened"],
                    "term": term_rate["term"],
                    "label": "Present Rate",
                },
                "subjects": {"count": total_subjects, "label": "Total Subjects"},
                "schedule": {"classes_today": 0, "label": "Classes Today"},
            },
            "recent_activities": recent_activities,
            "announcements": announcements_data,
            "upcoming_events": events_data,
            "academic_calendar": calendar_data,
            "quick_stats": {
                "total_results": results.count(),
                "this_term_results": results.filter(
                    created_at__month=today.month
                ).count(),
                "attendance_this_month": Attendance.objects.filter(
                    student=student, date__month=today.month
                ).count(),
            },
        }

        return Response(dashboard_data)

    @action(detail=False, methods=["get"])
    def profile(self, request):
        """Get detailed profile information for the logged-in student."""
        logger.info(f"Profile action called by user: {request.user.username}")

        if not request.user.is_authenticated:
            return Response(
                {"error": "Authentication required"},
                status=status.HTTP_401_UNAUTHORIZED,
            )

        try:
            student = get_student_from_user(request.user)
            serializer = StudentDetailSerializer(
                student, context={"request": request})
            profile_data = serializer.data

            profile_data.update(
                {
                    "user_info": {
                        "username": student.user.username,
                        "email": student.user.email,
                        "first_name": student.user.first_name,
                        "last_name": student.user.last_name,
                        "is_active": student.user.is_active,
                        "date_joined": student.user.date_joined,
                    },
                    "academic_info": {
                        "class": student.student_class.name if student.student_class else "",
                        "education_level": student.education_level_display,
                        "admission_date": student.admission_date,
                        "registration_number": student.registration_number,
                        "classroom": student.classroom,
                    },
                    "contact_info": {
                        "parent_contact": student.parent_contact,
                        "emergency_contact": student.emergency_contact,
                    },
                    "medical_info": {
                        "medical_conditions": student.medical_conditions,
                        "special_requirements": student.special_requirements,
                    },
                }
            )

            return Response(profile_data)

        except Student.DoesNotExist:
            return Response(
                {"error": "Student profile not found"},
                status=status.HTTP_404_NOT_FOUND,
            )
        except Exception as e:
            return Response(
                {"error": f"Failed to fetch profile: {str(e)}"},
                status=status.HTTP_500_INTERNAL_SERVER_ERROR,
            )

    def get_permissions(self):
        if self.action == "create":
            return [CanAddStudents()]
        return super().get_permissions()

    def create(self, request, *args, **kwargs):
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        # A section admin only adds students to classes in their own levels.
        access = admin_level_access(request.user, getattr(request, "tenant", None))
        student_class = serializer.validated_data.get("student_class")
        if access and student_class and not can_manage_level(access, student_class.education_level):
            raise PermissionDenied(
                f"You can only add students to your own section, not {student_class.education_level.name}."
            )

        student = serializer.save()
        student_password = getattr(
            serializer, "_generated_student_password", None)
        student_username = getattr(
            serializer, "_generated_student_username", None)
        parent_password = getattr(
            serializer, "_generated_parent_password", None)
        headers = self.get_success_headers(serializer.data)

        return Response(
            {
                "student": StudentDetailSerializer(
                    student, context=self.get_serializer_context()
                ).data,
                "student_username": student_username,
                "student_password": student_password,
                "parent_password": parent_password,
            },
            status=status.HTTP_201_CREATED,
            headers=headers,
        )

    def update(self, request, *args, **kwargs):
        """Override update method to add debugging."""
        logger.info(f"Update request for student {kwargs.get('pk')}")
        logger.info(f"Request data: {request.data}")

        serializer = self.get_serializer(
            self.get_object(), data=request.data, partial=True
        )
        if not serializer.is_valid():
            return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)

        return super().update(request, *args, **kwargs)

    def perform_update(self, serializer):
        # The same rule as create(): a section admin's pupils stay in classes
        # at their own levels.
        access = admin_level_access(self.request.user, getattr(self.request, "tenant", None))
        student_class = serializer.validated_data.get("student_class")
        if access and student_class and not can_manage_level(access, student_class.education_level):
            raise PermissionDenied(
                f"You can only move students within your own section, not to {student_class.education_level.name}."
            )
        super().perform_update(serializer)

    def destroy(self, request, *args, **kwargs):
        """Override destroy method to add debugging."""
        logger.info(f"Delete request for student {kwargs.get('pk')}")
        return super().destroy(request, *args, **kwargs)
