# views.py - UPDATED FOR FK-BASED STREAM AND STREAMTYPE
from rest_framework import viewsets, status, filters
from rest_framework.views import APIView
from rest_framework.decorators import action, api_view, permission_classes
from django.utils.decorators import method_decorator
from rest_framework.response import Response
from rest_framework.permissions import IsAuthenticated, IsAdminUser
from common.admin_access import IsSchoolOrSectionAdmin
from django_filters.rest_framework import DjangoFilterBackend
from django.views.decorators.cache import cache_page
from django.db import transaction
from django.db.models import Q, Count
from django.utils import timezone
from django.conf import settings
from django.db.models import Prefetch
from django.core.cache import cache
from django.shortcuts import get_object_or_404
import logging

from utils.section_filtering import AutoSectionFilterMixin
from tenants.mixins import TenantFilterMixin
from utils.pagination import StandardResultsPagination, LargeResultsPagination
from .models import (
    GradeLevel,
    Classroom,
    ClassroomTeacherAssignment,
    ClassroomCoTeacher,
    StudentEnrollment,
    ClassSchedule,
    Section,
    Stream,
    StreamType,
    Class as StudentClass,
)
from students.models import Student
from teacher.models import Teacher
from subject.models import Subject


from .serializers import (
    ClassroomSerializer,
    ClassroomDetailSerializer,
    ClassroomTeacherAssignmentSerializer,
    StudentEnrollmentSerializer,
    ClassScheduleSerializer,
    GradeLevelSerializer,
    SectionSerializer,
    StreamSerializer,
    ClassSerializer,
    StreamTypeSerializer,  # NEW: Import StreamTypeSerializer
)
from teacher.serializers import TeacherSerializer
from common.admin_access import admin_level_access
from .subject_teaching import give_all_subjects
from .student_placement import student_fields_for_classroom
from subject.serializers import SubjectSerializer, SubjectEducationLevelSerializer
from subject.models import (
    SUBJECT_CATEGORY_CHOICES,
    EDUCATION_LEVELS,
    NURSERY_LEVELS,
    SS_SUBJECT_TYPES,
)

logger = logging.getLogger(__name__)


# ==============================================================================
# TEACHING MODEL HELPER
# ==============================================================================

_SUBJECT_TEACHER_DEFAULTS = {
    "NURSERY": False,
    "PRIMARY": False,
    "JUNIOR_SECONDARY": True,
    "SENIOR_SECONDARY": True,
}


def _uses_subject_teachers(tenant, level_type: str) -> bool:
    """
    Return True if the given education level uses the subject-teacher model for
    this tenant (i.e. different teachers per subject rather than one class teacher).

    Falls back to the system defaults when TenantSettings are unavailable.
    """
    default = _SUBJECT_TEACHER_DEFAULTS.get(level_type, False)
    try:
        s = tenant.settings
        mapping = {
            "NURSERY":            s.nursery_use_subject_teachers,
            "PRIMARY":            s.primary_use_subject_teachers,
            "JUNIOR_SECONDARY":   s.junior_secondary_use_subject_teachers,
            "SENIOR_SECONDARY":   s.senior_secondary_use_subject_teachers,
        }
        return mapping.get(level_type, default)
    except Exception:
        return default


# ==============================================================================
# VIEWSETS
# ==============================================================================


class GradeLevelViewSet(
    TenantFilterMixin, AutoSectionFilterMixin, viewsets.ModelViewSet
):
    queryset = GradeLevel.objects.all()
    serializer_class = GradeLevelSerializer
    permission_classes = []
    pagination_class = None
    filter_backends = [
        DjangoFilterBackend,
        filters.SearchFilter,
        filters.OrderingFilter,
    ]
    filterset_fields = ["education_level", "is_active"]
    # ✅ FK traversal for search
    search_fields = ["name", "education_level__name"]
    ordering_fields = ["order", "name"]

    def get_queryset(self):
        queryset = super().get_queryset()
        return queryset.select_related("education_level").order_by("order", "name")

    @action(detail=True, methods=["get"])
    def subjects(self, request, pk=None):
        grade = self.get_object()
        subjects = grade.subject_set.all()
        subjects = self.apply_section_filters(subjects)
        serializer = SubjectSerializer(subjects, many=True)
        return Response(serializer.data)

    @action(detail=True, methods=["get"])
    def sections(self, request, pk=None):
        grade = self.get_object()
        sections = Section.objects.filter(
            class_grade__grade_level=grade, is_active=True
        )
        sections = self.apply_section_filters(sections)
        serializer = SectionSerializer(sections, many=True)
        return Response(serializer.data)

    # ✅ All level filter actions now use education_level__level_type (FK traversal)
    @action(detail=False, methods=["get"])
    def nursery_grades(self, request):
        grades = self.get_queryset().filter(education_level__level_type="NURSERY")
        serializer = self.get_serializer(grades, many=True)
        return Response(serializer.data)

    @action(detail=False, methods=["get"])
    def primary_grades(self, request):
        grades = self.get_queryset().filter(education_level__level_type="PRIMARY")
        serializer = self.get_serializer(grades, many=True)
        return Response(serializer.data)

    @action(detail=False, methods=["get"])
    def junior_secondary_grades(self, request):
        grades = self.get_queryset().filter(
            education_level__level_type="JUNIOR_SECONDARY"
        )
        serializer = self.get_serializer(grades, many=True)
        return Response(serializer.data)

    @action(detail=False, methods=["get"])
    def senior_secondary_grades(self, request):
        grades = self.get_queryset().filter(
            education_level__level_type="SENIOR_SECONDARY"
        )
        serializer = self.get_serializer(grades, many=True)
        return Response(serializer.data)

    def perform_create(self, serializer):
        grade_level = serializer.save(tenant=self.request.tenant)
        StudentClass.objects.get_or_create(
            tenant=self.request.tenant,
            code=f"GL_{grade_level.id}",
            defaults={
                "name": grade_level.name,
                "education_level": grade_level.education_level,
                "grade_level": grade_level,
                "grade_number": grade_level.order,
                "order": grade_level.order,
            },
        )

    def perform_update(self, serializer):
        grade_level = serializer.save()
        StudentClass.objects.filter(
            tenant=self.request.tenant, grade_level=grade_level
        ).update(name=grade_level.name, order=grade_level.order)


class SectionViewSet(TenantFilterMixin, AutoSectionFilterMixin, viewsets.ModelViewSet):
    """ViewSet for Section model with automatic section filtering"""

    queryset = Section.objects.select_related(
        "class_grade",
        "class_grade__grade_level",
        "class_grade__education_level",
    )
    serializer_class = SectionSerializer
    permission_classes = [IsAuthenticated]
    pagination_class = None
    filter_backends = [
        DjangoFilterBackend,
        filters.SearchFilter,
        filters.OrderingFilter,
    ]
    filterset_fields = ["class_grade", "name", "is_active"]
    search_fields = ["name"]
    ordering_fields = ["name"]

    def get_queryset(self):
        queryset = super().get_queryset()
        return queryset.order_by("class_grade__order", "name")

    @action(detail=True, methods=["get"])
    def classrooms(self, request, pk=None):
        section = self.get_object()
        classrooms = Classroom.objects.filter(section=section)
        classrooms = self.apply_section_filters(classrooms)
        serializer = ClassroomSerializer(classrooms, many=True)
        return Response(serializer.data)


# ==============================================================================
# NEW: StreamType ViewSet
# ==============================================================================
class StreamTypeViewSet(
    TenantFilterMixin, AutoSectionFilterMixin, viewsets.ModelViewSet
):
    """
    ViewSet for StreamType model (Science, Arts, Commercial, etc.)
    """

    queryset = StreamType.objects.all()
    permission_classes = [IsAuthenticated]
    serializer_class = StreamTypeSerializer
    pagination_class = StandardResultsPagination
    filter_backends = [
        DjangoFilterBackend,
        filters.SearchFilter,
        filters.OrderingFilter,
    ]
    filterset_fields = ["is_active"]
    search_fields = ["name", "code", "description"]
    ordering_fields = ["display_order", "name", "created_at"]

    def get_queryset(self):
        queryset = super().get_queryset()
        return queryset.prefetch_related("applicable_levels").order_by(
            "display_order", "name"
        )

    @action(detail=True, methods=["get"])
    def streams(self, request, pk=None):
        """Get all streams of this type"""
        stream_type = self.get_object()
        streams = Stream.objects.filter(
            stream_type_new=stream_type, is_active=True
        ).select_related("grade_level", "academic_session", "stream_coordinator__user")

        streams = self.apply_section_filters(streams)
        serializer = StreamSerializer(streams, many=True)

        return Response(
            {
                "stream_type": StreamTypeSerializer(stream_type).data,
                "total_streams": streams.count(),
                "streams": serializer.data,
            }
        )

    @action(detail=True, methods=["get"])
    def applicable_levels(self, request, pk=None):
        """Get grade levels where this stream type is available"""
        stream_type = self.get_object()
        levels = stream_type.applicable_levels.filter(is_active=True)
        levels = self.apply_section_filters(levels)
        serializer = GradeLevelSerializer(levels, many=True)
        return Response(serializer.data)

    @action(detail=False, methods=["get"])
    def statistics(self, request):
        """Get stream type statistics"""
        queryset = self.get_queryset()

        stats = {
            "total_stream_types": queryset.count(),
            "active_stream_types": queryset.filter(is_active=True).count(),
            "requiring_entrance_exam": queryset.filter(
                requires_entrance_exam=True
            ).count(),
            "with_grade_requirements": queryset.filter(
                min_grade_requirement__isnull=False
            ).count(),
            "by_stream_type": [],
        }

        # Get stream count per type
        for stream_type in queryset.filter(is_active=True):
            stream_count = Stream.objects.filter(
                stream_type_new=stream_type, is_active=True
            ).count()

            stats["by_stream_type"].append(
                {
                    "id": stream_type.id,
                    "name": stream_type.name,
                    "code": stream_type.code,
                    "stream_count": stream_count,
                    "requires_entrance_exam": stream_type.requires_entrance_exam,
                    "min_grade_requirement": stream_type.min_grade_requirement,
                }
            )

        return Response(stats)

    def perform_create(self, serializer):
        serializer.save(tenant=self.request.tenant)


# ==============================================================================
# UPDATED: Stream ViewSet (FK-based)
# ==============================================================================
class StreamViewSet(TenantFilterMixin, viewsets.ModelViewSet):
    """
    ViewSet for Stream model - UPDATED for FK-based stream_type_new
    """

    queryset = Stream.objects.all()
    permission_classes = [IsAuthenticated]
    serializer_class = StreamSerializer
    pagination_class = StandardResultsPagination
    filter_backends = [
        DjangoFilterBackend,
        filters.SearchFilter,
        filters.OrderingFilter,
    ]
    # UPDATED: Filter by stream_type_new FK instead of CharField
    filterset_fields = [
        "stream_type_new",
        "grade_level",
        "academic_session",
        "is_active",
    ]
    search_fields = ["name", "code", "description"]
    ordering_fields = ["name", "created_at"]

    def get_queryset(self):
        queryset = super().get_queryset()
        return queryset.select_related(
            "stream_type_new",  # NEW: Prefetch StreamType
            "grade_level",
            "academic_session",
            "stream_coordinator__user",
        ).order_by("name")

    @action(detail=False, methods=["get"])
    def by_type(self, request):
        """
        Get streams by stream type - UPDATED for FK
        Query params:
        - stream_type_id: StreamType ID (NEW - preferred)
        - stream_type: StreamType code (NEW - alternative)
        - stream_type_old: Old CharField value (DEPRECATED - backward compat)
        """
        # NEW: Support FK-based filtering
        stream_type_id = request.query_params.get("stream_type_id")
        stream_type_code = request.query_params.get("stream_type")

        # DEPRECATED: Support old CharField filtering during transition
        stream_type_old = request.query_params.get("stream_type_old")

        queryset = self.get_queryset().filter(is_active=True)

        if stream_type_id:
            # Filter by StreamType ID (preferred)
            queryset = queryset.filter(stream_type_new_id=stream_type_id)
        elif stream_type_code:
            # Filter by StreamType code
            queryset = queryset.filter(stream_type_new__code=stream_type_code)
        elif stream_type_old:
            # DEPRECATED: Fallback to old CharField
            queryset = queryset.filter(stream_type=stream_type_old)

        page = self.paginate_queryset(queryset)
        if page is not None:
            serializer = StreamSerializer(page, many=True)
            return self.get_paginated_response(serializer.data)

        serializer = StreamSerializer(queryset, many=True)
        return Response(serializer.data)

    @action(detail=False, methods=["get"])
    def by_grade_level(self, request):
        """Get streams by grade level"""
        grade_level_id = request.query_params.get("grade_level_id")

        if not grade_level_id:
            return Response(
                {"error": "grade_level_id parameter is required"},
                status=status.HTTP_400_BAD_REQUEST,
            )

        queryset = self.get_queryset().filter(
            grade_level_id=grade_level_id, is_active=True
        )

        serializer = StreamSerializer(queryset, many=True)
        return Response(serializer.data)

    @action(detail=False, methods=["get"])
    def by_academic_session(self, request):
        """Get streams by academic session"""
        session_id = request.query_params.get("session_id")

        if not session_id:
            return Response(
                {"error": "session_id parameter is required"},
                status=status.HTTP_400_BAD_REQUEST,
            )

        queryset = self.get_queryset().filter(
            academic_session_id=session_id, is_active=True
        )

        serializer = StreamSerializer(queryset, many=True)
        return Response(serializer.data)

    @action(detail=True, methods=["get"])
    def students(self, request, pk=None):
        """Get students enrolled in this stream"""
        stream = self.get_object()
        students = Student.objects.filter(stream=stream, is_active=True).select_related(
            "user", "student_class"
        )

        students = self.apply_section_filters(students)

        from students.serializers import StudentListSerializer

        serializer = StudentListSerializer(students, many=True)

        return Response(
            {
                "stream": StreamSerializer(stream).data,
                "total_students": students.count(),
                "enrollment_percentage": stream.enrollment_percentage,
                "available_spots": stream.available_spots,
                "students": serializer.data,
            }
        )

    @action(detail=True, methods=["get"])
    def classrooms(self, request, pk=None):
        """Get classrooms associated with this stream"""
        stream = self.get_object()
        classrooms = Classroom.objects.filter(
            stream=stream, is_active=True
        ).select_related(
            "section__grade_level", "academic_session", "term", "class_teacher__user"
        )

        classrooms = self.apply_section_filters(classrooms)
        serializer = ClassroomSerializer(classrooms, many=True)

        return Response(
            {
                "stream": StreamSerializer(stream).data,
                "total_classrooms": classrooms.count(),
                "classrooms": serializer.data,
            }
        )

    @action(detail=False, methods=["get"])
    def statistics(self, request):
        """Get stream statistics - UPDATED for FK"""
        queryset = self.get_queryset()

        # Overall stats
        total_streams = queryset.count()
        active_streams = queryset.filter(is_active=True).count()

        # Count by stream type (FK-based)
        by_stream_type = []
        stream_types = StreamType.objects.filter(is_active=True)

        for stream_type in stream_types:
            stream_count = queryset.filter(
                stream_type_new=stream_type, is_active=True
            ).count()

            total_capacity = sum(
                s.max_capacity
                for s in queryset.filter(stream_type_new=stream_type, is_active=True)
            )

            total_enrollment = sum(
                s.current_enrollment
                for s in queryset.filter(stream_type_new=stream_type, is_active=True)
            )

            by_stream_type.append(
                {
                    "stream_type_id": stream_type.id,
                    "stream_type_name": stream_type.name,
                    "stream_type_code": stream_type.code,
                    "stream_count": stream_count,
                    "total_capacity": total_capacity,
                    "total_enrollment": total_enrollment,
                    "utilization_rate": (
                        round((total_enrollment / total_capacity) * 100, 1)
                        if total_capacity > 0
                        else 0
                    ),
                }
            )

        return Response(
            {
                "total_streams": total_streams,
                "active_streams": active_streams,
                "by_stream_type": by_stream_type,
                "overall_capacity": sum(
                    s.max_capacity for s in queryset.filter(is_active=True)
                ),
                "overall_enrollment": sum(
                    s.current_enrollment for s in queryset.filter(is_active=True)
                ),
            }
        )

    @action(detail=True, methods=["post"])
    def assign_coordinator(self, request, pk=None):
        """Assign a stream coordinator"""
        stream = self.get_object()
        teacher_id = request.data.get("teacher_id")

        if not teacher_id:
            return Response(
                {"error": "teacher_id is required"}, status=status.HTTP_400_BAD_REQUEST
            )

        try:
            teacher = Teacher.objects.get(id=teacher_id)
            stream.stream_coordinator = teacher
            stream.save()

            serializer = StreamSerializer(stream)
            return Response(
                {
                    "message": f"Teacher {teacher.user.get_full_name()} assigned as stream coordinator",
                    "stream": serializer.data,
                }
            )
        except Teacher.DoesNotExist:
            return Response(
                {"error": "Teacher not found"}, status=status.HTTP_404_NOT_FOUND
            )

    @action(detail=True, methods=["post"])
    def remove_coordinator(self, request, pk=None):
        """Remove stream coordinator"""
        stream = self.get_object()
        stream.stream_coordinator = None
        stream.save()

        return Response(
            {
                "message": "Stream coordinator removed successfully",
                "stream": StreamSerializer(stream).data,
            }
        )

    def perform_create(self, serializer):
        tenant = getattr(self.request, "tenant", None)

        if tenant is None:
            # Fallback: resolve from header
            slug = self.request.headers.get(
                "X-Tenant-Slug"
            ) or self.request.headers.get("X-Tenant-ID")
            if slug:
                from tenants.models import Tenant

                try:
                    tenant = Tenant.objects.get(slug=slug)
                except Tenant.DoesNotExist:
                    pass

        if tenant is None:
            from rest_framework.exceptions import ValidationError

            raise ValidationError(
                {"detail": "Could not resolve tenant for this request."}
            )

        serializer.save(tenant=tenant)

    def create(self, request, *args, **kwargs):
        try:
            return super().create(request, *args, **kwargs)
        except Exception as e:
            import traceback

            logger.error(f"Stream create error: {traceback.format_exc()}")
            # Also log what tenant resolved to
            logger.error(
                f"Request tenant: {getattr(request, 'tenant', 'NOT SET')}")
            logger.error(f"Request headers: {dict(request.headers)}")
            return Response(
                {"error": str(e), "type": type(e).__name__},
                status=status.HTTP_500_INTERNAL_SERVER_ERROR,
            )


class ClassroomViewSet(TenantFilterMixin, AutoSectionFilterMixin, viewsets.ModelViewSet):
    """
    ViewSet for Classroom model with automatic section filtering
    """

    queryset = Classroom.objects.all().annotate(
        # Mirrors ClassroomDetailSerializer.get_current_enrollment exactly,
        # including the student__is_active check, so the serializer can read
        # this annotation instead of issuing its own COUNT per classroom.
        # distinct=True because the other prefetch joins can multiply rows.
        current_enrollment_count=Count(
            "studentenrollment",
            filter=Q(
                studentenrollment__is_active=True,
                studentenrollment__student__is_active=True,
            ),
            distinct=True,
        )
    )
    serializer_class = ClassroomSerializer
    permission_classes = [IsAuthenticated]
    pagination_class = StandardResultsPagination
    filter_backends = [
        DjangoFilterBackend,
        filters.SearchFilter,
        filters.OrderingFilter,
    ]
    # UPDATED: Add stream to filterset
    filterset_fields = ["section", "stream",
                        "academic_session", "term", "is_active"]
    search_fields = ["name", "room_number"]
    ordering_fields = ["name"]

    def get_queryset(self):
        queryset = super().get_queryset()
        queryset = queryset.select_related(
            "section__class_grade__education_level",  # ✅
            "section__class_grade",
            "section__class_grade__grade_level",  # ✅
            "academic_session",
            "term",
            # ClassroomSerializer reads term.term_type per row.
            "term__term_type",
            "class_teacher__user",
            "stream",
            "stream__stream_type_new",
        ).prefetch_related(
            # No "students": nothing on the list or detail reads it, and it
            # loaded every pupil's full row a second time beside the
            # enrolments below.
            "schedules",
            # SubjectSerializer(many=True) on the classroom, one query per row
            # without this.
            "subjects",
            # get_co_teachers reads this relation; prefetch it with the teacher
            # chain it serializes.
            Prefetch(
                "co_teacher_assignments",
                queryset=ClassroomCoTeacher.objects.select_related(
                    "teacher__user"),
            ),
            Prefetch(
                "classroomteacherassignment_set",
                queryset=ClassroomTeacherAssignment.objects.filter(
                    is_active=True
                ).select_related("teacher__user", "subject"),
                to_attr="active_assignments",
            ),
            # ClassroomDetailSerializer exposes student_enrollments from
            # studentenrollment_set, which was not prefetched: every enrollment
            # then issued its own queries for student, student.user,
            # student.student_class and student.stream. That was ~100 queries
            # to render two classrooms.
            Prefetch(
                "studentenrollment_set",
                # The pupil's class and stream are shared by the whole room:
                # loaded once, not joined into every enrolment row.
                queryset=StudentEnrollment.objects.select_related(
                    "student__user",
                ).prefetch_related(
                    "student__student_class",
                    "student__stream__stream_type_new",
                ),
            ),
        )
        return queryset.order_by("section__class_grade__order", "name")

    def get_serializer_class(self):
        if self.action in ["retrieve", "list"]:
            return ClassroomDetailSerializer
        return ClassroomSerializer

    @action(detail=True, methods=["get"])
    def students(self, request, pk=None):
        """Get students for a specific classroom"""
        try:
            classroom = self.get_object()

            logger.info(
                f"🔍 Fetching students for classroom: {classroom.name} (ID: {classroom.id})"
            )

            enrollments = StudentEnrollment.objects.filter(
                classroom=classroom, is_active=True
            ).select_related(
                "student__user", "student__stream", "student__stream__stream_type_new"
            )

            students = [enrollment.student for enrollment in enrollments]

            logger.info(
                f"✅ Found {len(students)} students via StudentEnrollment")

            from students.serializers import StudentListSerializer

            serializer = StudentListSerializer(students, many=True)
            return Response(serializer.data)

        except Classroom.DoesNotExist:
            return Response(
                {"error": "Classroom not found"}, status=status.HTTP_404_NOT_FOUND
            )
        except Exception as e:
            logger.error(
                f"Error fetching classroom students: {str(e)}", exc_info=True)
            return Response(
                {"error": str(e)}, status=status.HTTP_500_INTERNAL_SERVER_ERROR
            )

    @action(detail=True, methods=["get"])
    def teachers(self, request, pk=None):
        classroom = self.get_object()
        assignments = getattr(classroom, "active_assignments", [])
        serializer = ClassroomTeacherAssignmentSerializer(
            assignments, many=True)
        return Response(serializer.data)

    @action(detail=True, methods=["get"])
    def subjects(self, request, pk=None):
        """Get subjects for a specific classroom"""
        classroom = self.get_object()
        subjects = Subject.objects.filter(
            classroomteacherassignment__classroom=classroom,
            classroomteacherassignment__is_active=True,
        ).distinct()
        subjects = self.apply_section_filters(subjects)
        from subject.serializers import SubjectSerializer

        serializer = SubjectSerializer(subjects, many=True)
        return Response(serializer.data)

    @action(detail=True, methods=["get"])
    def schedule(self, request, pk=None):
        """Get schedule for a specific classroom"""
        classroom = self.get_object()
        schedules = classroom.schedules.filter(is_active=True).select_related(
            "subject", "teacher__user"
        )
        serializer = ClassScheduleSerializer(schedules, many=True)
        return Response(serializer.data)

    @action(detail=False, methods=["get"])
    def by_stream(self, request):
        """Get classrooms by stream"""
        stream_id = request.query_params.get("stream_id")

        if not stream_id:
            return Response(
                {"error": "stream_id parameter is required"},
                status=status.HTTP_400_BAD_REQUEST,
            )

        queryset = self.get_queryset().filter(stream_id=stream_id, is_active=True)
        serializer = ClassroomSerializer(queryset, many=True)

        return Response(
            {
                "stream_id": stream_id,
                "total_classrooms": queryset.count(),
                "classrooms": serializer.data,
            }
        )

    @action(detail=False, methods=["get"])
    def statistics(self, request):
        """Get classroom statistics based on user's section access"""
        queryset = self.get_queryset()

        total_classrooms = queryset.count()
        active_classrooms = queryset.filter(is_active=True).count()

        total_enrollment = 0
        for classroom in queryset:
            total_enrollment += classroom.current_enrollment

        avg_enrollment = (
            total_enrollment / total_classrooms if total_classrooms > 0 else 0
        )

        # By education level
        nursery_count = queryset.filter(
            # adjust to your EducationLevel field name
            section__class_grade__education_level__level_type="NURSERY"
        ).count()
        primary_count = queryset.filter(
            section__class_grade__education_level__level_type="PRIMARY"
        ).count()
        junior_secondary_count = queryset.filter(
            section__class_grade__education_level__level_type="JUNIOR_SECONDARY"
        ).count()
        senior_secondary_count = queryset.filter(
            section__class_grade__education_level__level_type="SENIOR_SECONDARY"
        ).count()

        # NEW: By stream type
        by_stream_type = []
        stream_types = StreamType.objects.filter(is_active=True)

        for stream_type in stream_types:
            classrooms_in_type = queryset.filter(
                stream__stream_type_new=stream_type, is_active=True
            )

            by_stream_type.append(
                {
                    "stream_type_id": stream_type.id,
                    "stream_type_name": stream_type.name,
                    "stream_type_code": stream_type.code,
                    "classroom_count": classrooms_in_type.count(),
                }
            )

        return Response(
            {
                "total_classrooms": total_classrooms,
                "active_classrooms": active_classrooms,
                "total_enrollment": total_enrollment,
                "average_enrollment": round(avg_enrollment, 1),
                "by_education_level": {
                    "nursery": nursery_count,
                    "primary": primary_count,
                    "junior_secondary": junior_secondary_count,
                    "senior_secondary": senior_secondary_count,
                },
                "by_stream_type": by_stream_type,
            }
        )

    def destroy(self, request, *args, **kwargs):
        """Override destroy to return proper JSON response"""
        classroom = self.get_object()
        classroom_name = classroom.name
        classroom.delete()
        return Response(
            {
                "message": f"Classroom {classroom_name} has been successfully deleted",
                "status": "success",
            },
            status=status.HTTP_200_OK,
        )

    def perform_update(self, serializer):
        before = serializer.instance.class_teacher_id
        classroom = serializer.save()
        # Class-teacher model: the class teacher teaches every subject, and a
        # teacher's result screens list only subjects they are assigned, so
        # being class teacher alone left them nothing to record.
        if classroom.class_teacher_id and classroom.class_teacher_id != before:
            level_type = classroom.section.class_grade.education_level.level_type
            if not _uses_subject_teachers(self.request.tenant, level_type):
                give_all_subjects(classroom, classroom.class_teacher)

    @action(detail=True, methods=["post"], permission_classes=[IsSchoolOrSectionAdmin])
    def assign_all_subjects(self, request, pk=None):
        """
        One teacher for every subject in this class section (and its class
        teacher if it has none), replacing whoever had those subjects.
        """
        classroom = self.get_object()
        levels = admin_level_access(request.user, request.tenant)
        level_type = classroom.section.class_grade.education_level.level_type
        if levels is not None and level_type not in levels:
            return Response({"error": "You do not manage this class's level."},
                            status=status.HTTP_403_FORBIDDEN)
        teacher = Teacher.objects.filter(
            pk=request.data.get("teacher_id"), tenant=classroom.tenant, is_active=True
        ).first()
        if teacher is None:
            return Response({"error": "Choose an active teacher from this school."},
                            status=status.HTTP_400_BAD_REQUEST)
        count = give_all_subjects(classroom, teacher)
        if not count:
            return Response({"error": "No subjects are set up for this class yet."},
                            status=status.HTTP_400_BAD_REQUEST)
        return Response({"assigned": count, "teacher_id": teacher.pk})

    @action(detail=True, methods=["post"])
    def assign_teacher(self, request, pk=None):
        """Assign a teacher to a classroom for a specific subject"""
        classroom = self.get_object()
        teacher_id = request.data.get("teacher_id")
        subject_id = request.data.get("subject_id")

        if not teacher_id or not subject_id:
            return Response(
                {"error": "Both teacher_id and subject_id are required"},
                status=status.HTTP_400_BAD_REQUEST,
            )

        try:
            teacher = Teacher.objects.get(id=teacher_id)
            subject = Subject.objects.get(id=subject_id)

            existing_assignment = ClassroomTeacherAssignment.objects.filter(
                classroom=classroom, teacher=teacher, subject=subject, is_active=True
            ).first()

            if existing_assignment:
                return Response(
                    {
                        "error": f"Teacher {teacher.user.get_full_name()} is already assigned to {subject.name} in this classroom"
                    },
                    status=status.HTTP_400_BAD_REQUEST,
                )

            assignment = ClassroomTeacherAssignment.objects.create(
                tenant=request.tenant,
                classroom=classroom,
                teacher=teacher,
                subject=subject,
            )

            level_type = classroom.section.class_grade.education_level.level_type
            if not _uses_subject_teachers(request.tenant, level_type):
                # Class-teacher model: the first/only teacher for the classroom is
                # also the class teacher.
                classroom.class_teacher = teacher
                classroom.save()

            serializer = ClassroomTeacherAssignmentSerializer(assignment)
            return Response(serializer.data, status=status.HTTP_201_CREATED)

        except Teacher.DoesNotExist:
            return Response(
                {"error": "Teacher not found"}, status=status.HTTP_404_NOT_FOUND
            )
        except Subject.DoesNotExist:
            return Response(
                {"error": "Subject not found"}, status=status.HTTP_404_NOT_FOUND
            )
        except Exception as e:
            logger.error(f"Error assigning teacher: {str(e)}", exc_info=True)
            return Response(
                {"error": str(e)}, status=status.HTTP_500_INTERNAL_SERVER_ERROR
            )

    @action(detail=False, methods=["get"])
    def by_section(self, request, section_id=None):
        """Get all classrooms for a specific section"""
        section_id = self.kwargs.get("section_id")
        classrooms = Classroom.objects.filter(section_id=section_id)
        classrooms = self.apply_section_filters(classrooms)
        serializer = self.get_serializer(classrooms, many=True)
        return Response(serializer.data)

    @action(detail=True, methods=["post"])
    def remove_teacher(self, request, pk=None):
        """Remove a teacher assignment from a classroom"""
        classroom = self.get_object()
        teacher_id = request.data.get("teacher_id")
        subject_id = request.data.get("subject_id")

        if not teacher_id or not subject_id:
            return Response(
                {"error": "Both teacher_id and subject_id are required"},
                status=status.HTTP_400_BAD_REQUEST,
            )

        try:
            assignment = ClassroomTeacherAssignment.objects.get(
                classroom=classroom,
                teacher_id=teacher_id,
                subject_id=subject_id,
                is_active=True,
            )
            assignment.is_active = False
            assignment.save()

            level_type = classroom.section.class_grade.education_level.level_type
            if not _uses_subject_teachers(request.tenant, level_type):
                remaining = classroom.classroomteacherassignment_set.filter(
                    is_active=True
                ).count()
                if remaining == 0:
                    classroom.class_teacher = None
                    classroom.save()

            return Response({"message": "Teacher assignment removed successfully"})

        except ClassroomTeacherAssignment.DoesNotExist:
            return Response(
                {"error": "Teacher assignment not found"},
                status=status.HTTP_404_NOT_FOUND,
            )
        except Exception as e:
            logger.error(f"Error removing teacher: {str(e)}", exc_info=True)
            return Response(
                {"error": str(e)}, status=status.HTTP_500_INTERNAL_SERVER_ERROR
            )

    @action(detail=True, methods=["post"])
    def add_co_teacher(self, request, pk=None):
        """Add an additional (co-)teacher to a classroom."""
        classroom = self.get_object()
        teacher_id = request.data.get("teacher_id")
        if not teacher_id:
            return Response({"error": "teacher_id is required"}, status=status.HTTP_400_BAD_REQUEST)
        try:
            from teacher.models import Teacher
            from classroom.models import ClassroomCoTeacher
            teacher = Teacher.objects.get(pk=teacher_id, tenant=request.tenant)
        except Teacher.DoesNotExist:
            return Response({"error": "Teacher not found."}, status=status.HTTP_404_NOT_FOUND)

        if classroom.class_teacher_id == teacher.id:
            return Response(
                {"error": "This teacher is already the form/class teacher. To add a second teacher, first change the form teacher or add a different teacher as co-teacher."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        obj, created = ClassroomCoTeacher.objects.get_or_create(
            classroom=classroom,
            teacher=teacher,
            defaults={"tenant": request.tenant},
        )
        if not created:
            return Response({"error": "Teacher is already a co-teacher of this classroom."}, status=status.HTTP_400_BAD_REQUEST)

        return Response({"message": "Co-teacher added successfully."}, status=status.HTTP_201_CREATED)

    @action(detail=True, methods=["post"])
    def remove_co_teacher(self, request, pk=None):
        """Remove a co-teacher assignment from a classroom."""
        classroom = self.get_object()
        teacher_id = request.data.get("teacher_id")
        if not teacher_id:
            return Response({"error": "teacher_id is required"}, status=status.HTTP_400_BAD_REQUEST)
        from classroom.models import ClassroomCoTeacher
        deleted, _ = ClassroomCoTeacher.objects.filter(
            classroom=classroom, teacher_id=teacher_id
        ).delete()
        if not deleted:
            return Response({"error": "Co-teacher assignment not found."}, status=status.HTTP_404_NOT_FOUND)
        return Response({"message": "Co-teacher removed successfully."})

    @action(detail=True, methods=["post"])
    def enroll_student(self, request, pk=None):
        """Enroll a student in this classroom"""
        classroom = self.get_object()
        student_id = request.data.get("student_id")

        if not student_id:
            return Response(
                {"error": "student_id is required"}, status=status.HTTP_400_BAD_REQUEST
            )

        try:
            student = Student.objects.get(id=student_id)

            # Check existing enrollment
            existing = StudentEnrollment.objects.filter(
                student=student, classroom=classroom, is_active=True
            ).first()

            if existing:
                return Response(
                    {
                        "error": f"Student {student.user.get_full_name()} is already enrolled in this classroom"
                    },
                    status=status.HTTP_400_BAD_REQUEST,
                )

            # ✅ Check capacity before enrolling
            if classroom.is_full:
                return Response(
                    {
                        "error": f"Classroom '{classroom.name}' is full.",
                        "max_capacity": classroom.max_capacity,
                        "current_enrollment": classroom.current_enrollment,
                        "available_spots": 0,
                    },
                    status=status.HTTP_400_BAD_REQUEST,
                )

            enrollment = StudentEnrollment.objects.create(
                tenant=request.tenant, student=student, classroom=classroom
            )

            serializer = StudentEnrollmentSerializer(enrollment)
            return Response(serializer.data, status=status.HTTP_201_CREATED)

        except Student.DoesNotExist:
            return Response(
                {"error": "Student not found"}, status=status.HTTP_404_NOT_FOUND
            )
        except Exception as e:
            logger.error(f"Error enrolling student: {str(e)}", exc_info=True)
            return Response(
                {"error": str(e)}, status=status.HTTP_500_INTERNAL_SERVER_ERROR
            )

    @action(detail=True, methods=["post"])
    def unenroll_student(self, request, pk=None):
        """Unenroll a student from this classroom"""
        classroom = self.get_object()
        student_id = request.data.get("student_id")

        if not student_id:
            return Response(
                {"error": "student_id is required"}, status=status.HTTP_400_BAD_REQUEST
            )

        try:
            enrollment = StudentEnrollment.objects.get(
                student_id=student_id, classroom=classroom, is_active=True
            )
            enrollment.is_active = False
            enrollment.save()

            return Response({"message": "Student unenrolled successfully"})

        except StudentEnrollment.DoesNotExist:
            return Response(
                {"error": "Student enrollment not found"},
                status=status.HTTP_404_NOT_FOUND,
            )
        except Exception as e:
            logger.error(f"Error unenrolling student: {str(e)}", exc_info=True)
            return Response(
                {"error": str(e)}, status=status.HTTP_500_INTERNAL_SERVER_ERROR
            )

    @action(detail=True, methods=["post"], permission_classes=[IsSchoolOrSectionAdmin])
    def transfer_student(self, request, pk=None):
        """
        Transfer a student from this classroom to another — another class, or
        another section of the same class (Primary 3 Gold → Primary 3 Silver).

        The student's own class and section move with the enrollment. Those
        fields are what results, rankings and attendance read, and the Student
        post_save signal re-enrolls a student into their section's classroom,
        so leaving them behind would undo the transfer on the next save.
        """
        classroom = self.get_object()
        student_id = request.data.get("student_id")
        target_classroom_id = request.data.get("target_classroom_id")

        if not student_id or not target_classroom_id:
            return Response(
                {"error": "Both student_id and target_classroom_id are required"},
                status=status.HTTP_400_BAD_REQUEST,
            )

        try:
            # Both used to be looked up across every school. The student and
            # the target class must be this school's, and a section admin's
            # own section's: get_queryset() and the section filter apply both.
            student = self.apply_section_filters(
                Student.objects.filter(tenant=request.tenant)
            ).get(id=student_id)
            target_classroom = self.get_queryset().get(id=target_classroom_id)

            if target_classroom.id == classroom.id:
                return Response(
                    {"error": "The student is already in this classroom."},
                    status=status.HTTP_400_BAD_REQUEST,
                )
            if not target_classroom.is_active:
                return Response(
                    {"error": f"Target classroom '{target_classroom.name}' is not active."},
                    status=status.HTTP_400_BAD_REQUEST,
                )
            if not StudentEnrollment.objects.filter(
                student=student, classroom=classroom, is_active=True
            ).exists():
                return Response(
                    {"error": f"{student.user.get_full_name()} is not enrolled in '{classroom.name}'."},
                    status=status.HTTP_400_BAD_REQUEST,
                )

            # Check target capacity
            if target_classroom.is_full:
                return Response(
                    {
                        "error": f"Target classroom '{target_classroom.name}' is full.",
                        "max_capacity": target_classroom.max_capacity,
                        "current_enrollment": target_classroom.current_enrollment,
                    },
                    status=status.HTTP_400_BAD_REQUEST,
                )

            target_section = target_classroom.section
            target_class = target_section.class_grade
            student_fields = student_fields_for_classroom(student, target_classroom)

            with transaction.atomic():
                # Deactivate current enrollment
                StudentEnrollment.objects.filter(
                    student=student, classroom=classroom, is_active=True
                ).update(is_active=False)

                # Enroll in target — reactivate if record exists
                enrollment, created = StudentEnrollment.objects.get_or_create(
                    tenant=request.tenant,
                    student=student,
                    classroom=target_classroom,
                    defaults={"is_active": True},
                )
                if not created:
                    enrollment.is_active = True
                    enrollment.enrollment_date = timezone.now().date()
                    enrollment.save(update_fields=["is_active", "enrollment_date"])

                # update() rather than save(): the post_save signal would pick
                # its own classroom for the section, which may not be the one
                # the admin chose.
                Student.objects.filter(pk=student.pk).update(**student_fields)

            serializer = StudentEnrollmentSerializer(enrollment)
            return Response(
                {
                    "message": (
                        f"{student.user.get_full_name()} moved to "
                        f"{target_class.name} {target_section.name}."
                    ),
                    "from_classroom": classroom.name,
                    "to_classroom": target_classroom.name,
                    "from_section": classroom.section.name,
                    "to_section": target_section.name,
                    "enrollment": serializer.data,
                },
                status=status.HTTP_200_OK,
            )

        except Student.DoesNotExist:
            return Response(
                {"error": "Student not found"}, status=status.HTTP_404_NOT_FOUND
            )
        except Classroom.DoesNotExist:
            return Response(
                {"error": "Target classroom not found"},
                status=status.HTTP_404_NOT_FOUND,
            )
        except Exception as e:
            logger.error(
                f"Error transferring student: {str(e)}", exc_info=True)
            return Response(
                {"error": str(e)}, status=status.HTTP_500_INTERNAL_SERVER_ERROR
            )

    @action(detail=True, methods=["patch"], permission_classes=[IsSchoolOrSectionAdmin])
    def set_capacity(self, request, pk=None):
        """Admin can raise or lower the classroom capacity cap"""
        classroom = self.get_object()
        max_capacity = request.data.get("max_capacity")

        if max_capacity is None:
            return Response(
                {"error": "max_capacity is required"},
                status=status.HTTP_400_BAD_REQUEST,
            )

        try:
            max_capacity = int(max_capacity)
            if not (1 <= max_capacity <= 100):
                raise ValueError
        except (ValueError, TypeError):
            return Response(
                {"error": "max_capacity must be an integer between 1 and 100"},
                status=status.HTTP_400_BAD_REQUEST,
            )

        current_enrollment = classroom.current_enrollment
        classroom.max_capacity = max_capacity
        # ✅ only writes this one column
        classroom.save(update_fields=["max_capacity"])

        return Response(
            {
                "message": f"Capacity updated successfully.",
                "max_capacity": classroom.max_capacity,
                "current_enrollment": current_enrollment,
                "available_spots": classroom.available_spots,
                "warning": (
                    f"Current enrollment ({current_enrollment}) exceeds new capacity "
                    f"({max_capacity}). No new enrollments allowed until space opens."
                    if current_enrollment > max_capacity
                    else None
                ),
            }
        )

    @action(detail=True, methods=["post"])
    def transfer_teacher(self, request, pk=None):
        """
        Transfer a teacher's subject assignments from this classroom to another.

        Request body:
        {
            "teacher_id": 5,
            "target_classroom_id": 12,
            "subject_ids": [1, 2, 3]   # subset of teacher's subjects to transfer
        }
        """
        source_classroom = self.get_object()
        teacher_id = request.data.get("teacher_id")
        target_classroom_id = request.data.get("target_classroom_id")
        subject_ids = request.data.get("subject_ids", [])

        # ── Validation ──────────────────────────────────────────────────────────
        if not teacher_id or not target_classroom_id:
            return Response(
                {"error": "teacher_id and target_classroom_id are required"},
                status=status.HTTP_400_BAD_REQUEST,
            )

        if not isinstance(subject_ids, list) or len(subject_ids) == 0:
            return Response(
                {"error": "subject_ids must be a non-empty list"},
                status=status.HTTP_400_BAD_REQUEST,
            )

        if source_classroom.id == int(target_classroom_id):
            return Response(
                {"error": "Source and target classroom cannot be the same"},
                status=status.HTTP_400_BAD_REQUEST,
            )

        try:
            teacher = Teacher.objects.get(id=teacher_id, tenant=request.tenant)
        except Teacher.DoesNotExist:
            return Response(
                {"error": "Teacher not found"},
                status=status.HTTP_404_NOT_FOUND,
            )

        try:
            target_classroom = Classroom.objects.get(
                id=target_classroom_id, tenant=request.tenant
            )
        except Classroom.DoesNotExist:
            return Response(
                {"error": "Target classroom not found"},
                status=status.HTTP_404_NOT_FOUND,
            )

        # ── Fetch the assignments being transferred ──────────────────────────────
        source_assignments = ClassroomTeacherAssignment.objects.filter(
            classroom=source_classroom,
            teacher=teacher,
            subject_id__in=subject_ids,
            is_active=True,
        )

        if not source_assignments.exists():
            return Response(
                {
                    "error": "No active assignments found for this teacher and the given subjects in this classroom"
                },
                status=status.HTTP_404_NOT_FOUND,
            )

        transferred = []
        skipped = []
        errors = []

        from django.db import transaction

        try:
            with transaction.atomic():
                for assignment in source_assignments:
                    # Check for conflict in target classroom (same subject already assigned)
                    conflict = (
                        ClassroomTeacherAssignment.objects.filter(
                            classroom=target_classroom,
                            subject=assignment.subject,
                            is_active=True,
                        )
                        .exclude(teacher=teacher)
                        .first()
                    )

                    if conflict:
                        skipped.append(
                            {
                                "subject_id": assignment.subject_id,
                                "subject_name": assignment.subject.name,
                                "reason": f"Subject already assigned to {conflict.teacher.user.get_full_name()} in target classroom",
                            }
                        )
                        continue

                    # Deactivate old assignment
                    assignment.is_active = False
                    assignment.save(update_fields=["is_active"])

                    # Create or reactivate in target classroom
                    new_assignment, created = (
                        ClassroomTeacherAssignment.objects.get_or_create(
                            classroom=target_classroom,
                            teacher=teacher,
                            subject=assignment.subject,
                            defaults={
                                "is_primary_teacher": assignment.is_primary_teacher,
                                "periods_per_week": assignment.periods_per_week,
                                "tenant": request.tenant,
                                "is_active": True,
                            },
                        )
                    )

                    if not created:
                        new_assignment.is_active = True
                        new_assignment.is_primary_teacher = (
                            assignment.is_primary_teacher
                        )
                        new_assignment.periods_per_week = assignment.periods_per_week
                        new_assignment.save(
                            update_fields=[
                                "is_active",
                                "is_primary_teacher",
                                "periods_per_week",
                            ]
                        )

                    transferred.append(
                        {
                            "subject_id": assignment.subject_id,
                            "subject_name": assignment.subject.name,
                            "assignment_id": new_assignment.id,
                        }
                    )

                # ── Update class_teacher if applicable ───────────────────────────
                # If source classroom has no more active assignments for this teacher,
                # and they were the class_teacher, clear it.
                remaining_in_source = ClassroomTeacherAssignment.objects.filter(
                    classroom=source_classroom,
                    teacher=teacher,
                    is_active=True,
                ).exists()

                if (
                    not remaining_in_source
                    and source_classroom.class_teacher_id == teacher.id
                ):
                    source_classroom.class_teacher = None
                    source_classroom.save(update_fields=["class_teacher"])

                # If the target uses the class-teacher model and has no class_teacher yet,
                # auto-assign this teacher.
                target_level = (
                    target_classroom.section.class_grade.education_level.level_type
                )
                if (
                    not _uses_subject_teachers(request.tenant, target_level)
                    and target_classroom.class_teacher is None
                    and transferred
                ):
                    target_classroom.class_teacher = teacher
                    target_classroom.save(update_fields=["class_teacher"])

        except Exception as e:
            logger.error(
                f"Error transferring teacher: {str(e)}", exc_info=True)
            return Response(
                {"error": str(e)},
                status=status.HTTP_500_INTERNAL_SERVER_ERROR,
            )

        if not transferred and skipped:
            return Response(
                {
                    "error": "No subjects were transferred — all had conflicts in the target classroom",
                    "skipped": skipped,
                },
                status=status.HTTP_409_CONFLICT,
            )

        return Response(
            {
                "message": f"Teacher {teacher.user.get_full_name()} transfer complete.",
                "from_classroom": source_classroom.name,
                "to_classroom": target_classroom.name,
                "transferred": transferred,
                "skipped": skipped,
                "transferred_count": len(transferred),
                "skipped_count": len(skipped),
            },
            status=status.HTTP_200_OK,
        )


class ClassViewSet(TenantFilterMixin, viewsets.ReadOnlyModelViewSet):
    """Read-only endpoint for Class (StudentClass) records — used by frontend to map GradeLevel → class_grade id"""

    queryset = StudentClass.objects.all()
    serializer_class = ClassSerializer
    permission_classes = [IsAuthenticated]
    pagination_class = None
    filter_backends = [DjangoFilterBackend, filters.OrderingFilter]
    filterset_fields = ["education_level", "grade_level", "is_active"]
    ordering_fields = ["order", "name"]

    def get_queryset(self):
        return (
            super()
            .get_queryset()
            .select_related("education_level", "grade_level")
            .order_by("order")
        )


class ClassroomTeacherAssignmentViewSet(TenantFilterMixin, AutoSectionFilterMixin, viewsets.ModelViewSet):
    """ViewSet for ClassroomTeacherAssignment model"""

    queryset = ClassroomTeacherAssignment.objects.all()
    permission_classes = [IsAuthenticated]
    serializer_class = ClassroomTeacherAssignmentSerializer
    pagination_class = StandardResultsPagination

    def get_queryset(self):
        queryset = super().get_queryset()
        # The serializer prints the teacher's name, email and phone, the
        # subject and the class's level: three queries per row without these.
        return queryset.select_related(
            "teacher__user",
            "subject",
            "classroom__section__class_grade__education_level",
        ).order_by("classroom__name")

    @action(detail=False, methods=["get"])
    def by_academic_year(self, request):
        """Get assignments by academic session"""
        academic_session_id = request.query_params.get("academic_session_id")
        if not academic_session_id:
            return Response(
                {"error": "academic_session_id parameter is required"},
                status=status.HTTP_400_BAD_REQUEST,
            )

        queryset = self.get_queryset().filter(
            classroom__academic_session_id=academic_session_id
        )

        page = self.paginate_queryset(queryset)
        if page is not None:
            serializer = self.get_serializer(page, many=True)
            return self.get_paginated_response(serializer.data)

        serializer = self.get_serializer(queryset, many=True)
        return Response(serializer.data)

    @action(detail=False, methods=["get"])
    def by_subject(self, request):
        """Get assignments by subject"""
        subject_id = request.query_params.get("subject_id")
        if not subject_id:
            return Response(
                {"error": "subject_id parameter is required"},
                status=status.HTTP_400_BAD_REQUEST,
            )

        queryset = self.get_queryset().filter(subject_id=subject_id)

        page = self.paginate_queryset(queryset)
        if page is not None:
            serializer = self.get_serializer(page, many=True)
            return self.get_paginated_response(serializer.data)

        serializer = self.get_serializer(queryset, many=True)
        return Response(serializer.data)

    @action(detail=False, methods=["get"])
    def workload_analysis(self, request):
        """Get workload analysis based on user's section access"""
        queryset = self.get_queryset()

        teacher_workload = queryset.values(
            "teacher__user__first_name", "teacher__user__last_name"
        ).annotate(
            total_assignments=Count("id"),
            total_classrooms=Count("classroom", distinct=True),
            total_subjects=Count("subject", distinct=True),
        )

        return Response(
            {
                "teacher_workload": teacher_workload,
                "total_assignments": queryset.count(),
                "total_teachers": queryset.values("teacher").distinct().count(),
                "total_classrooms": queryset.values("classroom").distinct().count(),
                "total_subjects": queryset.values("subject").distinct().count(),
            }
        )


class StudentEnrollmentViewSet(TenantFilterMixin, AutoSectionFilterMixin, viewsets.ModelViewSet):
    """ViewSet for StudentEnrollment model"""

    queryset = StudentEnrollment.objects.all()
    permission_classes = [IsAuthenticated]
    serializer_class = StudentEnrollmentSerializer
    pagination_class = LargeResultsPagination

    def get_queryset(self):
        queryset = super().get_queryset()
        return queryset.select_related(
            "student__user",
            "student__stream",
            "student__stream__stream_type_new",  # NEW: Prefetch stream type
            # The serializer prints the pupil's class: one query per row.
            "student__student_class",
            "classroom",
        ).order_by("student__user__first_name")

    @action(detail=False, methods=["get"])
    def statistics(self, request):
        """Get enrollment statistics based on user's section access"""
        queryset = self.get_queryset()

        total_enrollments = queryset.count()
        active_students = queryset.filter(student__is_active=True).count()

        # By education level
        nursery_enrollments = queryset.filter(
            classroom__section__class_grade__education_level__level_type="NURSERY"
        ).count()
        primary_enrollments = queryset.filter(
            classroom__section__class_grade__education_level__level_type="PRIMARY"
        ).count()
        junior_secondary_enrollments = queryset.filter(
            classroom__section__class_grade__education_level__level_type="JUNIOR_SECONDARY"
        ).count()
        senior_secondary_enrollments = queryset.filter(
            classroom__section__class_grade__education_level__level_type="SENIOR_SECONDARY"
        ).count()

        # NEW: By stream type
        by_stream_type = []
        stream_types = StreamType.objects.filter(is_active=True)

        for stream_type in stream_types:
            enrollments = queryset.filter(
                student__stream__stream_type_new=stream_type)

            by_stream_type.append(
                {
                    "stream_type_id": stream_type.id,
                    "stream_type_name": stream_type.name,
                    "stream_type_code": stream_type.code,
                    "enrollment_count": enrollments.count(),
                }
            )

        return Response(
            {
                "total_enrollments": total_enrollments,
                "active_students": active_students,
                "by_education_level": {
                    "nursery": nursery_enrollments,
                    "primary": primary_enrollments,
                    "junior_secondary": junior_secondary_enrollments,
                    "senior_secondary": senior_secondary_enrollments,
                },
                "by_stream_type": by_stream_type,
            }
        )


class ClassScheduleViewSet(TenantFilterMixin, AutoSectionFilterMixin, viewsets.ModelViewSet):
    """ViewSet for ClassSchedule model"""

    queryset = ClassSchedule.objects.all()
    permission_classes = [IsAuthenticated]
    serializer_class = ClassScheduleSerializer
    pagination_class = StandardResultsPagination

    def get_queryset(self):
        queryset = super().get_queryset()
        return queryset.order_by("day_of_week", "start_time")

    @action(detail=False, methods=["get"])
    def by_classroom(self, request):
        """Get schedules by classroom"""
        classroom_id = request.query_params.get("classroom_id")
        if not classroom_id:
            return Response(
                {"error": "classroom_id parameter is required"},
                status=status.HTTP_400_BAD_REQUEST,
            )

        schedules = self.get_queryset().filter(classroom_id=classroom_id)
        serializer = self.get_serializer(schedules, many=True)
        return Response(serializer.data)

    @action(detail=False, methods=["get"])
    def by_teacher(self, request):
        """Get schedules by teacher"""
        teacher_id = request.query_params.get("teacher_id")
        if not teacher_id:
            return Response(
                {"error": "teacher_id parameter is required"},
                status=status.HTTP_400_BAD_REQUEST,
            )

        schedules = self.get_queryset().filter(teacher_id=teacher_id)
        serializer = self.get_serializer(schedules, many=True)
        return Response(serializer.data)

    @action(detail=False, methods=["get"])
    def by_subject(self, request):
        """Get schedules by subject"""
        subject_id = request.query_params.get("subject_id")
        if not subject_id:
            return Response(
                {"error": "subject_id parameter is required"},
                status=status.HTTP_400_BAD_REQUEST,
            )

        schedules = self.get_queryset().filter(subject_id=subject_id)
        serializer = self.get_serializer(schedules, many=True)
        return Response(serializer.data)

    @action(detail=False, methods=["get"])
    def conflicts(self, request):
        """Get schedule conflicts"""
        queryset = self.get_queryset()

        conflicts = []
        schedules = queryset.select_related("classroom", "teacher", "subject")

        for schedule in schedules:
            overlaps = queryset.filter(
                day_of_week=schedule.day_of_week,
                start_time__lt=schedule.end_time,
                end_time__gt=schedule.start_time,
            ).exclude(id=schedule.id)

            teacher_conflicts = overlaps.filter(teacher=schedule.teacher)
            classroom_conflicts = overlaps.filter(classroom=schedule.classroom)

            if teacher_conflicts.exists() or classroom_conflicts.exists():
                conflicts.append(
                    {
                        "schedule_id": schedule.id,
                        "day": schedule.day_of_week,
                        "time": f"{schedule.start_time} - {schedule.end_time}",
                        "classroom": schedule.classroom.name,
                        "teacher": schedule.teacher.user.get_full_name(),
                        "subject": schedule.subject.name,
                        "teacher_conflicts": teacher_conflicts.count(),
                        "classroom_conflicts": classroom_conflicts.count(),
                    }
                )

        return Response({"total_conflicts": len(conflicts), "conflicts": conflicts})

    @action(detail=False, methods=["get"])
    def daily_schedule(self, request):
        """Get daily schedule"""
        day = request.query_params.get("day")
        classroom_id = request.query_params.get("classroom_id")
        teacher_id = request.query_params.get("teacher_id")

        if not day:
            return Response(
                {"error": "day parameter is required (e.g., 'monday')"},
                status=status.HTTP_400_BAD_REQUEST,
            )

        schedules = self.get_queryset().filter(day_of_week=day.lower())

        if classroom_id:
            schedules = schedules.filter(classroom_id=classroom_id)
        if teacher_id:
            schedules = schedules.filter(teacher_id=teacher_id)

        schedules = schedules.order_by("start_time")
        serializer = self.get_serializer(schedules, many=True)
        return Response(
            {
                "day": day,
                "total_classes": schedules.count(),
                "schedules": serializer.data,
            }
        )

    @action(detail=False, methods=["get"])
    def weekly_schedule(self, request):
        """Get weekly schedule"""
        classroom_id = request.query_params.get("classroom_id")
        teacher_id = request.query_params.get("teacher_id")

        queryset = self.get_queryset()

        if classroom_id:
            queryset = queryset.filter(classroom_id=classroom_id)
        if teacher_id:
            queryset = queryset.filter(teacher_id=teacher_id)

        days = [
            "monday",
            "tuesday",
            "wednesday",
            "thursday",
            "friday",
            "saturday",
            "sunday",
        ]
        weekly_data = {}

        for day in days:
            day_schedules = queryset.filter(
                day_of_week=day).order_by("start_time")
            weekly_data[day] = self.get_serializer(
                day_schedules, many=True).data

        return Response(weekly_data)


# ==============================================================================
# Teacher, Student, Subject ViewSets
# ==============================================================================


class TeacherViewSet(TenantFilterMixin, AutoSectionFilterMixin, viewsets.ModelViewSet):
    """ViewSet for Teacher model"""

    queryset = Teacher.objects.all()
    permission_classes = [IsAuthenticated]
    serializer_class = TeacherSerializer
    pagination_class = StandardResultsPagination
    filter_backends = [
        DjangoFilterBackend,
        filters.SearchFilter,
        filters.OrderingFilter,
    ]
    filterset_fields = ["is_active", "specialization"]
    search_fields = ["user__first_name", "user__last_name", "employee_id"]
    ordering_fields = ["user__first_name", "user__last_name", "hire_date"]

    def get_queryset(self):
        queryset = super().get_queryset()
        return queryset.select_related("user").order_by(
            "user__first_name", "user__last_name"
        )

    @action(detail=True, methods=["get"])
    def classes(self, request, pk=None):
        """Get classes for a specific teacher"""
        teacher = self.get_object()

        primary_classes = Classroom.objects.filter(class_teacher=teacher)
        primary_classes = self.apply_section_filters(primary_classes)

        assigned_classes = Classroom.objects.filter(
            classroomteacherassignment__teacher=teacher,
            classroomteacherassignment__is_active=True,
        ).distinct()
        assigned_classes = self.apply_section_filters(assigned_classes)

        primary_serializer = ClassroomSerializer(primary_classes, many=True)
        assigned_serializer = ClassroomSerializer(assigned_classes, many=True)

        return Response(
            {
                "primary_classes": primary_serializer.data,
                "assigned_classes": assigned_serializer.data,
                "total_classes": primary_classes.count() + assigned_classes.count(),
            }
        )

    @action(detail=True, methods=["get"])
    def subjects(self, request, pk=None):
        """Get subjects for a specific teacher"""
        teacher = self.get_object()
        assignments = teacher.classroomteacherassignment_set.filter(
            is_active=True
        ).select_related("subject")

        subjects = [assignment.subject for assignment in assignments]
        subjects_qs = Subject.objects.filter(id__in=[s.id for s in subjects])
        subjects_qs = self.apply_section_filters(subjects_qs)

        from subject.serializers import SubjectSerializer

        serializer = SubjectSerializer(subjects_qs, many=True)
        return Response(serializer.data)

    @action(detail=True, methods=["get"])
    def schedule(self, request, pk=None):
        """Get schedule for a specific teacher"""
        teacher = self.get_object()
        schedules = ClassSchedule.objects.filter(
            teacher=teacher, is_active=True
        ).select_related("classroom", "subject")

        schedules = self.apply_section_filters(schedules)

        serializer = ClassScheduleSerializer(schedules, many=True)
        return Response(serializer.data)

    @action(detail=True, methods=["get"])
    def workload(self, request, pk=None):
        """Get workload for a specific teacher"""
        teacher = self.get_object()

        primary_classes = Classroom.objects.filter(class_teacher=teacher)
        primary_classes = self.apply_section_filters(primary_classes)

        assigned_classes = Classroom.objects.filter(
            classroomteacherassignment__teacher=teacher,
            classroomteacherassignment__is_active=True,
        ).distinct()
        assigned_classes = self.apply_section_filters(assigned_classes)

        total_subjects = teacher.classroomteacherassignment_set.filter(
            is_active=True
        ).count()

        # NEW: Coordinated streams
        coordinated_streams = Stream.objects.filter(
            stream_coordinator=teacher, is_active=True
        ).count()

        return Response(
            {
                "primary_classes_count": primary_classes.count(),
                "assigned_classes_count": assigned_classes.count(),
                "total_subjects": total_subjects,
                "coordinated_streams": coordinated_streams,
                "total_workload": primary_classes.count() + assigned_classes.count(),
            }
        )


class StudentViewSet(TenantFilterMixin, AutoSectionFilterMixin, viewsets.ModelViewSet):
    """ViewSet for Student model"""

    queryset = Student.objects.all()
    permission_classes = [IsAuthenticated]
    serializer_class = None  # Add StudentSerializer
    pagination_class = LargeResultsPagination
    filter_backends = [
        DjangoFilterBackend,
        filters.SearchFilter,
        filters.OrderingFilter,
    ]
    # UPDATED: Add stream filter
    filterset_fields = ["is_active", "stream", "student_class"]
    search_fields = ["user__first_name",
                     "user__last_name", "registration_number"]
    ordering_fields = ["user__first_name", "user__last_name"]

    def get_queryset(self):
        queryset = super().get_queryset()
        return queryset.select_related(
            "user",
            "stream",
            "stream__stream_type_new",  # NEW: Prefetch stream type
            "student_class",
        ).order_by("user__first_name")

    @action(detail=True, methods=["get"])
    def current_class(self, request, pk=None):
        """Get current class for a specific student"""
        student = self.get_object()

        enrollment = (
            StudentEnrollment.objects.filter(student=student, is_active=True)
            .select_related("classroom")
            .first()
        )

        if not enrollment:
            return Response({"message": "Student not currently enrolled in any class"})

        classroom = enrollment.classroom
        serializer = ClassroomSerializer(classroom)
        return Response(serializer.data)

    @action(detail=True, methods=["get"])
    def subjects(self, request, pk=None):
        """Get subjects for a specific student based on their classroom"""
        student = self.get_object()

        enrollment = (
            StudentEnrollment.objects.filter(student=student, is_active=True)
            .select_related("classroom")
            .first()
        )

        if not enrollment:
            return Response({"message": "Student not currently enrolled"})

        subjects = Subject.objects.filter(
            classroomteacherassignment__classroom=enrollment.classroom,
            classroomteacherassignment__is_active=True,
        ).distinct()

        from subject.serializers import SubjectSerializer

        serializer = SubjectSerializer(subjects, many=True)
        return Response(serializer.data)

    @action(detail=True, methods=["get"])
    def schedule(self, request, pk=None):
        """Get schedule for a specific student"""
        student = self.get_object()

        enrollment = (
            StudentEnrollment.objects.filter(student=student, is_active=True)
            .select_related("classroom")
            .first()
        )

        if not enrollment:
            return Response({"message": "Student not currently enrolled"})

        schedules = (
            ClassSchedule.objects.filter(
                classroom=enrollment.classroom, is_active=True)
            .select_related("subject", "teacher__user")
            .order_by("day_of_week", "start_time")
        )

        serializer = ClassScheduleSerializer(schedules, many=True)
        return Response(serializer.data)

    @action(detail=True, methods=["get"])
    def enrollment_history(self, request, pk=None):
        """Get enrollment history for a specific student"""
        student = self.get_object()

        enrollments = (
            StudentEnrollment.objects.filter(student=student)
            .select_related("classroom__section__grade_level")
            .order_by("-enrollment_date")
        )

        serializer = StudentEnrollmentSerializer(enrollments, many=True)
        return Response(
            {"total_enrollments": enrollments.count(), "enrollments": serializer.data}
        )

    @action(detail=False, methods=["get"])
    def by_stream(self, request):
        """Get students by stream"""
        stream_id = request.query_params.get("stream_id")

        if not stream_id:
            return Response(
                {"error": "stream_id parameter is required"},
                status=status.HTTP_400_BAD_REQUEST,
            )

        queryset = self.get_queryset().filter(stream_id=stream_id, is_active=True)

        page = self.paginate_queryset(queryset)
        if page is not None:
            serializer = self.get_serializer(page, many=True)
            return self.get_paginated_response(serializer.data)

        serializer = self.get_serializer(queryset, many=True)
        return Response(serializer.data)


class SubjectViewSet(TenantFilterMixin, AutoSectionFilterMixin, viewsets.ModelViewSet):
    """ViewSet for Subject model"""

    queryset = Subject.objects.all()
    permission_classes = [IsAuthenticated]
    serializer_class = SubjectSerializer
    pagination_class = StandardResultsPagination
    filter_backends = [
        DjangoFilterBackend,
        filters.SearchFilter,
        filters.OrderingFilter,
    ]
    # UPDATED: Use category_new FK field
    filterset_fields = ["category_new", "is_active", "is_cross_cutting"]
    search_fields = ["name", "code", "description"]
    ordering_fields = ["name", "code"]

    def get_queryset(self):
        queryset = super().get_queryset()
        return queryset.prefetch_related("grade_levels").order_by("name")

    @action(detail=False, methods=["get"])
    def for_grade(self, request):
        """Get subjects for a specific grade"""
        grade_id = request.query_params.get("grade_id")
        if not grade_id:
            return Response(
                {"error": "grade_id parameter is required"},
                status=status.HTTP_400_BAD_REQUEST,
            )

        subjects = (
            self.get_queryset()
            .filter(Q(grade_levels__id=grade_id) | Q(is_cross_cutting=True))
            .distinct()
        )

        serializer = self.get_serializer(subjects, many=True)
        return Response(serializer.data)

    @action(detail=False, methods=["get"])
    def statistics(self, request):
        """Get subject statistics"""
        queryset = self.get_queryset()

        return Response(
            {
                "total_subjects": queryset.count(),
                "active_subjects": queryset.filter(is_active=True).count(),
                "cross_cutting_subjects": queryset.filter(
                    is_cross_cutting=True
                ).count(),
            }
        )


@api_view(["GET"])
def health_check(request):
    """Enhanced health check endpoint"""
    try:
        total_subjects = Subject.objects.count()
        active_subjects = Subject.objects.filter(is_active=True).count()

        cache_key = "health_check_test"
        cache.set(cache_key, "test", 10)
        cache_working = cache.get(cache_key) == "test"
        cache.delete(cache_key)

        # NEW: Stream statistics
        total_streams = Stream.objects.count()
        total_stream_types = StreamType.objects.count()

        return Response(
            {
                "status": "healthy",
                "timestamp": timezone.now().isoformat(),
                "version": "v2.1-fk-streams",
                "service": "nigerian-education-api",
                "system_info": {
                    "database": {
                        "connected": True,
                        "total_subjects": total_subjects,
                        "active_subjects": active_subjects,
                        "total_streams": total_streams,
                        "total_stream_types": total_stream_types,
                    },
                    "cache": {
                        "connected": cache_working,
                        "backend": getattr(settings, "CACHES", {})
                        .get("default", {})
                        .get("BACKEND", "unknown"),
                    },
                },
            }
        )
    except Exception as e:
        logger.error(f"Health check failed: {str(e)}")
        return Response(
            {
                "status": "unhealthy",
                "timestamp": timezone.now().isoformat(),
                "error": str(e),
            },
            status=500,
        )


class SubjectAnalyticsViewSet(TenantFilterMixin, AutoSectionFilterMixin, viewsets.ReadOnlyModelViewSet):
    """
    ViewSet for Subject analytics (read-only)
    FIXED: Was using Classroom.objects, now uses Subject.objects
    """

    queryset = Subject.objects.all()
    permission_classes = [IsAuthenticated]
    serializer_class = SubjectSerializer
    # PERFORMANCE: Paginate subject analytics
    pagination_class = StandardResultsPagination

    def get_queryset(self):
        # Let mixin handle section filtering
        queryset = super().get_queryset()
        return queryset.order_by("name")


class SubjectManagementViewSet(TenantFilterMixin, AutoSectionFilterMixin, viewsets.ModelViewSet):
    """
    ViewSet for Subject management (admin only)
    FIXED: Was using Classroom.objects, now uses Subject.objects
    """

    queryset = Subject.objects.all()
    permission_classes = [IsAdminUser]
    serializer_class = SubjectSerializer
    # PERFORMANCE: Paginate subject management
    pagination_class = StandardResultsPagination

    def get_queryset(self):
        # Let mixin handle section filtering
        queryset = super().get_queryset()
        return queryset.order_by("name")


@api_view(["GET"])
def health_check(request):
    """
    Enhanced health check endpoint for monitoring API status with system information
    """
    try:
        # Basic database connectivity check
        total_subjects = Subject.objects.count()
        active_subjects = Subject.objects.filter(is_active=True).count()

        # Check cache connectivity
        cache_key = "health_check_test"
        cache.set(cache_key, "test", 10)
        cache_working = cache.get(cache_key) == "test"
        cache.delete(cache_key)

        return Response(
            {
                "status": "healthy",
                "timestamp": timezone.now().isoformat(),
                "version": "v2.0",
                "service": "nigerian-education-subjects-api",
                "system_info": {
                    "database": {
                        "connected": True,
                        "total_subjects": total_subjects,
                        "active_subjects": active_subjects,
                    },
                    "cache": {
                        "connected": cache_working,
                        "backend": getattr(settings, "CACHES", {})
                        .get("default", {})
                        .get("BACKEND", "unknown"),
                    },
                    "education_system": {
                        "total_education_levels": len(EDUCATION_LEVELS),
                        "total_subject_categories": len(SUBJECT_CATEGORY_CHOICES),
                        "nursery_levels": len(NURSERY_LEVELS),
                        "ss_subject_types": len(SS_SUBJECT_TYPES),
                    },
                },
                "endpoints": {
                    "subjects": "/api/v1/subjects/",
                    "analytics": "/api/v1/analytics/subjects/",
                    "management": "/api/v1/management/subjects/",
                    "health": "/api/v1/health/",
                },
            }
        )
    except Exception as e:
        logger.error(f"Health check failed: {str(e)}")
        return Response(
            {
                "status": "unhealthy",
                "timestamp": timezone.now().isoformat(),
                "error": str(e),
                "service": "nigerian-education-subjects-api",
            },
            status=500,
        )


class SubjectByEducationLevelView(APIView):
    """
    Enhanced view for retrieving subjects by education level with detailed information
    """

    permission_classes = [IsAuthenticated]

    def get(self, request):
        """
        Get subjects filtered by education level with comprehensive information
        """

        level = request.query_params.get("level")
        if not level:
            return Response(
                {
                    "error": "Missing 'level' query parameter.",
                    "valid_levels": [code for code, _ in EDUCATION_LEVELS],
                    "example": "/api/v1/subjects/by-level/?level=PRIMARY",
                },
                status=400,
            )

        # Validate education level
        valid_levels = [code for code, _ in EDUCATION_LEVELS]
        if level not in valid_levels:
            return Response(
                {
                    "error": f"Invalid education level: {level}",
                    "valid_levels": valid_levels,
                },
                status=400,
            )

        # Base queryset, scoped to the caller's school.
        #
        # This filtered on education level alone, so any authenticated user at
        # any school received every school's subjects for that level. It is an
        # APIView rather than a ViewSet, so TenantFilterMixin does not reach
        # it and the isolation has to be spelled out here.
        tenant = getattr(request, "tenant", None)
        if tenant is None and not getattr(request.user, "is_platform_staff", False):
            return Response(
                {"error": "Tenant context required. Please access via your school subdomain."},
                status=403,
            )

        queryset = Subject.objects.filter(
            education_levels__contains=[level]
        ).prefetch_related("grade_levels", "prerequisites")

        if tenant is not None:
            queryset = queryset.filter(tenant=tenant)

        # Additional filters
        active_only = request.query_params.get(
            "active_only", "true").lower() == "true"
        include_discontinued = (
            request.query_params.get(
                "include_discontinued", "false").lower() == "true"
        )

        if active_only:
            queryset = queryset.filter(is_active=True)

        if not include_discontinued:
            queryset = queryset.filter(is_discontinued=False)

        # Nursery level filter
        nursery_level = request.query_params.get("nursery_level")
        if nursery_level and level == "NURSERY":
            valid_nursery_levels = [code for code, _ in NURSERY_LEVELS]
            if nursery_level in valid_nursery_levels:
                queryset = queryset.filter(
                    nursery_levels__contains=[nursery_level])

        # SS subject type filter
        ss_type = request.query_params.get("ss_type")
        if ss_type and level == "SENIOR_SECONDARY":
            valid_ss_types = [code for code, _ in SS_SUBJECT_TYPES]
            if ss_type in valid_ss_types:
                queryset = queryset.filter(ss_subject_type=ss_type)

        # Category filter
        category = request.query_params.get("category")
        if category:
            valid_categories = [code for code, _ in SUBJECT_CATEGORY_CHOICES]
            if category in valid_categories:
                queryset = queryset.filter(category=category)

        queryset = queryset.order_by("category", "subject_order", "name")

        serializer = SubjectEducationLevelSerializer(
            queryset, many=True, context={"request": request}
        )

        response_data = {
            "education_level": {
                "code": level,
                "name": dict(EDUCATION_LEVELS).get(level, level),
            },
            "filters_applied": {
                "active_only": active_only,
                "include_discontinued": include_discontinued,
                "nursery_level": nursery_level,
                "ss_type": ss_type,
                "category": category,
            },
            "summary": {
                "total_count": queryset.count(),
                "compulsory_count": queryset.filter(is_compulsory=True).count(),
                "elective_count": queryset.filter(is_compulsory=False).count(),
                "with_practicals": queryset.filter(has_practical=True).count(),
                "activity_based": queryset.filter(is_activity_based=True).count(),
                "cross_cutting": queryset.filter(is_cross_cutting=True).count(),
                "requires_specialist": queryset.filter(
                    requires_specialist_teacher=True
                ).count(),
            },
            "subjects": serializer.data,
        }

        if level == "NURSERY":
            response_data["nursery_breakdown"] = self._get_nursery_breakdown(
                queryset)
        elif level == "SENIOR_SECONDARY":
            response_data["ss_breakdown"] = self._get_ss_breakdown(queryset)

        return Response(response_data)

    def _get_nursery_breakdown(self, queryset):
        breakdown = {}
        for level_code, level_name in NURSERY_LEVELS:
            level_subjects = queryset.filter(
                nursery_levels__contains=[level_code])
            breakdown[level_code] = {
                "name": level_name,
                "count": level_subjects.count(),
                "activity_based_count": level_subjects.filter(
                    is_activity_based=True
                ).count(),
            }
        return breakdown

    def _get_ss_breakdown(self, queryset):
        breakdown = {}
        for type_code, type_name in SS_SUBJECT_TYPES:
            type_subjects = queryset.filter(ss_subject_type=type_code)
            breakdown[type_code] = {
                "name": type_name,
                "count": type_subjects.count(),
                "compulsory_count": type_subjects.filter(is_compulsory=True).count(),
            }
        return breakdown


# ==============================================================================
# QUICK SEARCH VIEW
# ==============================================================================
class SubjectQuickSearchView(APIView):
    """
    Lightweight search endpoint for autocomplete and quick lookups
    """

    permission_classes = [IsAuthenticated]

    def get(self, request):
        """
        Quick search for subjects with minimal data transfer

        Query Parameters:
        - q: Search query (minimum 2 characters)
        - limit: Maximum results (default: 10, max: 25)
        - education_level: Filter by education level
        - category: Filter by category
        """
        query = request.query_params.get("q", "").strip()
        if len(query) < 2:
            return Response(
                {
                    "error": "Search query must be at least 2 characters long",
                    "suggestions": [],
                }
            )

        # Parse limit
        try:
            limit = min(int(request.query_params.get("limit", 10)), 25)
        except ValueError:
            limit = 10

        # Build search queryset
        search_filter = (
            Q(name__icontains=query)
            | Q(short_name__icontains=query)
            | Q(code__icontains=query)
            | Q(description__icontains=query)
        )

        queryset = Subject.objects.filter(
            search_filter, is_active=True, is_discontinued=False
        )

        # Apply additional filters
        education_level = request.query_params.get("education_level")
        if education_level:
            queryset = queryset.filter(
                education_levels__contains=[education_level])

        category = request.query_params.get("category")
        if category:
            queryset = queryset.filter(category=category)

        # Get results
        subjects = queryset.values(
            "id",
            "name",
            "short_name",
            "code",
            "category",
            "education_levels",
            "is_compulsory",
            "is_cross_cutting",
            "is_activity_based",
            "credit_hours",
        ).order_by("name")[:limit]

        # Format results
        suggestions = []
        for subject in subjects:
            display_name = subject["short_name"] or subject["name"]

            # Build education levels display
            education_display = []
            if subject["education_levels"]:
                level_dict = dict(EDUCATION_LEVELS)
                education_display = [
                    level_dict.get(level, level)
                    for level in subject["education_levels"]
                ]

            # Build badges
            badges = []
            if subject["is_compulsory"]:
                badges.append("Compulsory")
            if subject["is_cross_cutting"]:
                badges.append("Cross-cutting")
            if subject["is_activity_based"]:
                badges.append("Activity-based")

            suggestions.append(
                {
                    "id": subject["id"],
                    "name": subject["name"],
                    "display_name": display_name,
                    "code": subject["code"],
                    "label": f"{display_name} ({subject['code']})",
                    "category": dict(SUBJECT_CATEGORY_CHOICES).get(subject["category"]),
                    "education_levels": ", ".join(education_display),
                    "credit_hours": subject["credit_hours"],
                    "badges": badges,
                }
            )

        return Response(
            {
                "query": query,
                "count": len(suggestions),
                "total_found": queryset.count(),
                "suggestions": suggestions,
            }
        )


# ==============================================================================
# SUBJECT COMPARISON VIEW
# ==============================================================================
class SubjectComparisonView(APIView):
    """
    Compare multiple subjects side by side
    """

    permission_classes = [IsAuthenticated]

    def post(self, request):
        """
        Compare subjects by their IDs

        Request body:
        {
            "subject_ids": [1, 2, 3, ...]
        }
        """
        subject_ids = request.data.get("subject_ids", [])

        if not subject_ids or not isinstance(subject_ids, list):
            return Response(
                {"error": "Please provide a list of subject_ids in the request body"},
                status=400,
            )

        if len(subject_ids) > 5:
            return Response(
                {"error": "Maximum 5 subjects can be compared at once"}, status=400
            )

        # Get subjects
        subjects = Subject.objects.filter(
            id__in=subject_ids, is_active=True
        ).prefetch_related("prerequisites", "grade_levels")

        if not subjects:
            return Response(
                {"error": "No valid subjects found for the provided IDs"}, status=404
            )

        # Build comparison data
        comparison_data = []
        for subject in subjects:
            comparison_data.append(
                {
                    "id": subject.id,
                    "name": subject.name,
                    "short_name": subject.short_name,
                    "code": subject.code,
                    "category": {
                        "code": subject.category,
                        "name": subject.get_category_display(),
                        "icon": subject.get_category_display_with_icon(),
                    },
                    "education_levels": {
                        "codes": subject.education_levels,
                        "display": subject.education_levels_display,
                    },
                    "academic_info": {
                        "is_compulsory": subject.is_compulsory,
                        "is_core": subject.is_core,
                        "is_cross_cutting": subject.is_cross_cutting,
                        "credit_hours": subject.credit_hours,
                        "practical_hours": subject.practical_hours,
                        "total_weekly_hours": subject.total_weekly_hours,
                        "pass_mark": subject.pass_mark,
                    },
                    "practical_requirements": {
                        "has_practical": subject.has_practical,
                        "requires_lab": subject.requires_lab,
                        "requires_special_equipment": subject.requires_special_equipment,
                        "equipment_notes": subject.equipment_notes,
                    },
                    "teaching_requirements": {
                        "requires_specialist_teacher": subject.requires_specialist_teacher,
                    },
                    "assessment": {
                        "has_continuous_assessment": subject.has_continuous_assessment,
                        "has_final_exam": subject.has_final_exam,
                    },
                    "prerequisites": {
                        "count": subject.prerequisites.count(),
                        "subjects": [
                            {
                                "id": prereq.id,
                                "name": prereq.display_name,
                                "code": prereq.code,
                            }
                            for prereq in subject.prerequisites.all()
                        ],
                    },
                    "special_attributes": {
                        "is_activity_based": subject.is_activity_based,
                        "nursery_levels": (
                            subject.nursery_levels_display
                            if subject.is_nursery_subject
                            else None
                        ),
                        "ss_subject_type": (
                            subject.get_ss_subject_type_display()
                            if subject.ss_subject_type
                            else None
                        ),
                    },
                }
            )

        return Response(
            {
                "comparison_count": len(comparison_data),
                "subjects": comparison_data,
                "summary": {
                    "total_credit_hours": sum(s.credit_hours for s in subjects),
                    "total_practical_hours": sum(s.practical_hours for s in subjects),
                    "subjects_with_practicals": sum(
                        1 for s in subjects if s.has_practical
                    ),
                    "compulsory_subjects": sum(1 for s in subjects if s.is_compulsory),
                    "cross_cutting_subjects": sum(
                        1 for s in subjects if s.is_cross_cutting
                    ),
                },
            }
        )


# ==============================================================================
# UTILITY FUNCTIONS
# ==============================================================================
def clear_subject_caches(tenant_id=None):
    """
    Clear the subject caches. Delegates to the one implementation.

    This used to keep its own key list, one of four that had drifted apart.
    It also passed globs -- "subject_*", "nursery_*" -- to cache.delete_many(),
    which takes literal key names and so deleted nothing, and then called
    cache.delete_pattern(), which only exists on django-redis and is not
    installed. It reported success either way.
    """
    from subject.cache import invalidate

    try:
        cleared = invalidate(tenant_id)
        logger.info("Cleared %s subject cache keys", cleared)
        return True
    except Exception as e:
        logger.error(f"Error clearing subject caches: {str(e)}")
        return False


@api_view(["POST"])
@permission_classes([IsAdminUser])
def clear_caches_endpoint(request):
    """
    API endpoint to manually clear caches (admin only)
    """
    success = clear_subject_caches()

    if success:
        return Response(
            {
                "status": "success",
                "message": "Subject caches cleared successfully",
                "timestamp": timezone.now().isoformat(),
            }
        )
    else:
        return Response(
            {
                "status": "error",
                "message": "Failed to clear some caches",
                "timestamp": timezone.now().isoformat(),
            },
            status=500,
        )


# ==============================================================================
# SYSTEM INFO ENDPOINT
# ==============================================================================
@api_view(["GET"])
@permission_classes([IsAuthenticated])
def system_info(request):
    """
    Get comprehensive system information about the subjects API
    """
    try:
        # Get database statistics
        total_subjects = Subject.objects.count()
        active_subjects = Subject.objects.filter(is_active=True).count()
        discontinued_subjects = Subject.objects.filter(
            is_discontinued=True).count()

        # Education level statistics
        education_stats = {}
        for level_code, level_name in EDUCATION_LEVELS:
            count = Subject.objects.filter(
                education_levels__contains=[level_code], is_active=True
            ).count()
            education_stats[level_code] = {"name": level_name, "count": count}

        # Category statistics
        category_stats = {}
        for category_code, category_name in SUBJECT_CATEGORY_CHOICES:
            count = Subject.objects.filter(
                category=category_code, is_active=True
            ).count()
            category_stats[category_code] = {
                "name": category_name, "count": count}

        return Response(
            {
                "system": {
                    "service_name": "Nigerian Education Subjects API",
                    "version": "v2.0",
                    "timestamp": timezone.now().isoformat(),
                },
                "database": {
                    "total_subjects": total_subjects,
                    "active_subjects": active_subjects,
                    "discontinued_subjects": discontinued_subjects,
                    "utilization_rate": (
                        f"{(active_subjects/total_subjects*100):.1f}%"
                        if total_subjects > 0
                        else "0%"
                    ),
                },
                "education_system": {
                    "levels": education_stats,
                    "categories": category_stats,
                    "special_counts": {
                        "cross_cutting": Subject.objects.filter(
                            is_cross_cutting=True, is_active=True
                        ).count(),
                        "activity_based": Subject.objects.filter(
                            is_activity_based=True, is_active=True
                        ).count(),
                        "with_practicals": Subject.objects.filter(
                            has_practical=True, is_active=True
                        ).count(),
                        "requires_specialist": Subject.objects.filter(
                            requires_specialist_teacher=True, is_active=True
                        ).count(),
                    },
                },
                "configuration": {
                    "education_levels": dict(EDUCATION_LEVELS),
                    "nursery_levels": dict(NURSERY_LEVELS),
                    "ss_subject_types": dict(SS_SUBJECT_TYPES),
                    "subject_categories": dict(SUBJECT_CATEGORY_CHOICES),
                },
            }
        )
    except Exception as e:
        logger.error(f"System info endpoint failed: {str(e)}")
        return Response(
            {
                "error": "Failed to retrieve system information",
                "timestamp": timezone.now().isoformat(),
            },
            status=500,
        )
