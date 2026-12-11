from rest_framework import viewsets, status
from rest_framework.decorators import action
from rest_framework.response import Response
from rest_framework.exceptions import NotFound
from django.utils.decorators import method_decorator
from django.views.decorators.csrf import csrf_exempt
import logging
from django.db.models import Avg, Count, Q
from .models import ParentStudentRelationship
from django.core.exceptions import ValidationError as DjangoValidationError
from django.db import IntegrityError
from utils.section_filtering import AutoSectionFilterMixin
from classroom.level_filter import education_level_q, name_terms_q
from tenants.mixins import TenantFilterMixin
from utils.pagination import StandardResultsPagination
from .models import ParentProfile
from django.db.models import Prefetch
from students.models import Student
from .serializers import ParentProfileSerializer
from .permissions import IsParent, IsParentOrAdmin

from attendance.models import Attendance
from attendance.term_rate import term_attendance
from result.family_access import (
    academics_released,
    family_result_summary,
    family_visible_results,
)
from users.models import CustomUser

logger = logging.getLogger(__name__)


@method_decorator(csrf_exempt, name="dispatch")
class ParentViewSet(TenantFilterMixin, AutoSectionFilterMixin, viewsets.ModelViewSet):
    """
    CRITICAL: TenantFilterMixin MUST be first to ensure tenant isolation.
    Parent ViewSet with automatic section filtering.
    Section admins only see parents whose children are in their sections.
    """

    queryset = ParentProfile.objects.all()
    serializer_class = ParentProfileSerializer
    permission_classes = [IsParentOrAdmin]
    pagination_class = StandardResultsPagination  # PERFORMANCE: Paginate parents

    def get_queryset(self):
        """
        CRITICAL: Call super() to get tenant-filtered queryset first.
        Then use AutoSectionFilterMixin for section filtering.
        """
        # CRITICAL: Call super() to get tenant-filtered queryset first
        queryset = super().get_queryset()

        user = self.request.user

        # Special case: Parents can only see their own profile
        if (
            hasattr(user, "parent_profile")
            and not user.is_staff
            and not user.is_superuser
        ):
            queryset = queryset.filter(user=user)

        if self.action == "list":
            queryset = self._apply_list_filters(queryset)

        return queryset.select_related("user").prefetch_related(
            Prefetch(
                "students",
                queryset=Student.objects.select_related("user", "stream")
            )
        )

    def _apply_list_filters(self, queryset):
        """?search=, ?education_level= and ?stream= for the admin parent list.

        They run here, over every parent, because the list is paged: filtering
        in the browser only ever searched the 20 parents on the open page.
        Each word of the search must match the parent (name, email, username,
        phone) or one of their children (name, registration number), so
        "Mary Okafor" finds her and "Okafor" also finds her by a child.
        """
        params = self.request.query_params
        filtered = False

        for term in params.get("search", "").split():
            queryset = queryset.filter(
                name_terms_q(term, (
                    "user__first_name", "user__last_name", "user__middle_name",
                    "user__email", "user__username", "phone",
                ))
                | name_terms_q(term, (
                    "students__user__first_name", "students__user__last_name",
                    "students__user__middle_name", "students__registration_number",
                ))
            )
            filtered = True

        level_q = education_level_q(
            "students__student_class__education_level", params.get("education_level")
        )
        if level_q is not None:
            queryset = queryset.filter(level_q)
            filtered = True

        stream = params.get("stream", "").strip()
        if stream:
            queryset = queryset.filter(students__stream__name__iexact=stream)
            filtered = True

        # The joins through students repeat a parent once per matching child.
        return queryset.distinct() if filtered else queryset

    @action(detail=False, methods=["get"], url_path="search")
    def search(self, request):
        """Search parents by name, username, or email - respects section filtering."""
        query = request.query_params.get("q", "")

        # Use get_queryset() to apply section filtering
        parents = self.get_queryset()

        if query:
            parents = parents.filter(
                Q(user__first_name__icontains=query)
                | Q(user__last_name__icontains=query)
                | Q(user__username__icontains=query)
                | Q(user__email__icontains=query)
            )

        results = [
            {
                "id": parent.id,
                "user_id": parent.user.id,
                "full_name": parent.user.full_name,
                "username": parent.user.username,
                "email": parent.user.email,
                "phone": parent.phone,
                "address": parent.address,
            }
            for parent in parents
        ]
        return Response(results)

    def retrieve(self, request, pk=None):
        """
        Retrieve parent profile - section admins can only see parents in their section.
        """
        if pk:
            # If pk is provided, use standard retrieve with permission check
            try:
                parent = self.get_queryset().get(pk=pk)
            except ParentProfile.DoesNotExist:
                raise NotFound(
                    "Parent profile not found or you don't have access.")
        else:
            # If no pk, return current user's parent profile
            try:
                parent = request.user.parent_profile
            except ParentProfile.DoesNotExist:
                raise NotFound("Parent profile not found.")

        serializer = ParentProfileSerializer(parent)
        return Response(serializer.data)

    @action(detail=False, methods=["get"], url_path="dashboard")
    def dashboard(self, request):
        """
        Parent dashboard - section admins see filtered data based on their section.
        """
        user = request.user

        # For section admins viewing a specific parent's dashboard
        parent_id = request.query_params.get("parent_id")

        if parent_id and user.is_staff:
            # Admin viewing a specific parent's dashboard
            try:
                parent = self.get_queryset().get(id=parent_id)
            except ParentProfile.DoesNotExist:
                raise NotFound(
                    "Parent profile not found or you don't have access.")
        else:
            # Parent viewing their own dashboard
            try:
                parent = request.user.parent_profile
            except ParentProfile.DoesNotExist:
                raise NotFound("Parent profile not found.")

        # Get students - use mixin's filtering for section admins
        students = parent.students.filter(tenant=request.tenant)

        # Apply section filtering to students
        from students.models import Student

        students_qs = Student.objects.filter(
            id__in=students.values_list("id", flat=True))

        # Only apply section filtering for staff/admins, not for parents viewing their own children
        user = request.user
        if hasattr(user, 'parent_profile') and not user.is_staff:
            students_filtered = students_qs  # Parents see their own children directly
        else:
            students_filtered = self.apply_section_filters(students_qs)

        tenant = request.tenant
        dashboard_data = []

        # Results reach a parent only when the admin has released the
        # Academics tab, and then only published ones. Staff previewing a
        # parent's dashboard see what that parent would see.
        academics_visible = academics_released(tenant)

        for student in students_filtered:
            attendance_records = Attendance.objects.filter(
                student=student, tenant=tenant)
            # The report card's figure for this term, not every row ever.
            term_rate = term_attendance(student)

            published_results = family_visible_results(tenant, student)
            avg_score = (
                published_results.aggregate(avg=Avg("percentage"))["avg"] or 0
            )

            recent_attendance = attendance_records.order_by("-date")[:5]
            attendance_list = [
                {"date": str(att.date), "status": att.status}
                for att in recent_attendance
            ]

            recent_results = published_results.order_by("-created_at")[:5]
            # Each with its term and session, so a parent can tell which
            # term's result they are looking at.
            result_list = [family_result_summary(res) for res in recent_results]

            dashboard_data.append(
                {
                    "student_id": student.id,
                    "student": student.user.full_name,
                    "attendance_percentage": term_rate["percentage"],
                    "attendance_term": term_rate["term"],
                    "times_opened": term_rate["times_opened"],
                    "times_present": term_rate["times_present"],
                    "average_score": round(avg_score, 2),
                    "recent_attendance": attendance_list,
                    "recent_results": result_list,
                    # No results to judge on is not low performance.
                    "alert": (
                        "Low performance"
                        if result_list and avg_score < 50
                        else None
                    ),
                }
            )

        return Response({
            "dashboard": dashboard_data,
            "academics_visible": academics_visible,
        })

    @action(detail=True, methods=["post"])
    def activate(self, request, pk=None):
        """Activate parent - respects section filtering."""
        try:
            parent = self.get_queryset().get(pk=pk)
        except ParentProfile.DoesNotExist:
            raise NotFound(
                "Parent profile not found or you don't have access.")

        parent.user.is_active = True
        parent.user.save()
        return Response({"status": "parent activated"})

    @action(detail=True, methods=["post"])
    def deactivate(self, request, pk=None):
        """Deactivate parent - respects section filtering."""
        try:
            parent = self.get_queryset().get(pk=pk)
        except ParentProfile.DoesNotExist:
            raise NotFound(
                "Parent profile not found or you don't have access.")

        parent.user.is_active = False
        parent.user.save()
        return Response({"status": "parent deactivated"})

    @action(detail=True, methods=["post"])
    def add_student(self, request, pk=None):
        """
        Add a new student to an existing parent.
        Section admins can only add students to parents in their section.
        """
        try:
            parent = self.get_queryset().get(pk=pk)
        except ParentProfile.DoesNotExist:
            raise NotFound(
                "Parent profile not found or you don't have access.")

        # Use the student creation serializer with existing_parent_id
        from students.serializers import StudentCreateSerializer

        student_data = request.data.copy()
        student_data["existing_parent_id"] = pk

        # For section admins, validate using mixin's method
        user = request.user
        role = self.get_user_role()

        if role in [
            "nursery_admin",
            "primary_admin",
            "junior_secondary_admin",
            "senior_secondary_admin",
            "secondary_admin",
        ]:

            education_levels = self.get_user_education_level_access()
            student_education_level = student_data.get("education_level")

            if (
                student_education_level
                and student_education_level not in education_levels
            ):
                return Response(
                    {
                        "error": f"You can only add students in your section ({', '.join(education_levels)})",
                        "your_access": education_levels,
                    },
                    status=status.HTTP_403_FORBIDDEN,
                )

        serializer = StudentCreateSerializer(data=student_data)
        serializer.is_valid(raise_exception=True)
        student = serializer.save()

        return Response(
            {
                "status": "student added to parent",
                "student": {
                    "id": student.id,
                    "name": student.user.full_name,
                    "email": student.user.email,
                },
                "student_password": getattr(
                    serializer, "_generated_student_password", None
                ),
            },
            status=status.HTTP_201_CREATED,
        )

    @action(detail=True, methods=["post"])
    def add_existing_student(self, request, pk=None):
        """
        Link an existing student to a parent.
        Section admins can only link students in their section.
        """
        try:
            parent = self.get_queryset().get(pk=pk)
        except ParentProfile.DoesNotExist:
            raise NotFound(
                "Parent profile not found or you don't have access.")

        student_id = request.data.get("student_id")
        if not student_id:
            return Response(
                {"error": "student_id is required"}, status=status.HTTP_400_BAD_REQUEST
            )

        try:
            from students.models import Student

            student = Student.objects.get(id=student_id, tenant=request.tenant)
        except Student.DoesNotExist:
            return Response(
                {"error": "Student not found"}, status=status.HTTP_404_NOT_FOUND
            )

        # For section admins, validate using mixin's method
        user = request.user
        role = self.get_user_role()

        if role in [
            "nursery_admin",
            "primary_admin",
            "junior_secondary_admin",
            "senior_secondary_admin",
            "secondary_admin",
        ]:

            education_levels = self.get_user_education_level_access()

            if student.education_level not in education_levels:
                return Response(
                    {
                        "error": "You can only link students from your section",
                        "student_level": student.education_level,
                        "your_access": education_levels,
                    },
                    status=status.HTTP_403_FORBIDDEN,
                )

        # Check if student is already linked to this parent
        if parent.students.filter(id=student_id, tenant=request.tenant).exists():
            return Response(
                {"error": "Student is already linked to this parent"},
                status=status.HTTP_400_BAD_REQUEST,
            )

        try:
            relationship = ParentStudentRelationship(
                parent=parent,
                student=student,
                tenant=request.tenant,
                relationship=request.data.get("relationship", "Guardian"),
                is_primary_contact=request.data.get(
                    "is_primary_contact", False),
            )
            relationship.full_clean()
            relationship.save()
        except DjangoValidationError as e:
            return Response({"error": e.message_dict}, status=status.HTTP_400_BAD_REQUEST)
        except IntegrityError:
            return Response(
                {"error": "Student is already linked to this parent or a primary contact conflict exists."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        return Response(
            {
                "status": "existing student linked to parent",
                "student": {
                    "id": student.id,
                    "name": student.user.full_name,
                    "email": student.user.email,
                },
            },
            status=status.HTTP_200_OK,
        )

    @action(detail=False, methods=["get"])
    def statistics(self, request):
        """Get parent statistics based on user's section access"""
        queryset = self.get_queryset()  # Already filtered by section

        total_parents = queryset.count()
        active_parents = queryset.filter(user__is_active=True).count()
        inactive_parents = queryset.filter(user__is_active=False).count()

        # Count students linked to these parents
        from students.models import Student

        all_student_ids = (
            ParentStudentRelationship.objects
            .filter(parent__in=queryset, tenant=request.tenant)
            .values_list("student_id", flat=True)
            .distinct()
        )

        students = Student.objects.filter(
            id__in=all_student_ids,  tenant=request.tenant)
        # Apply section filtering to students
        students = self.apply_section_filters(students)

        return Response(
            {
                "total_parents": total_parents,
                "active_parents": active_parents,
                "inactive_parents": inactive_parents,
                "total_students_linked": students.count(),
                "parents_with_multiple_children": queryset.annotate(
                    child_count=Count("students")
                )
                .filter(child_count__gt=1)
                .count(),
            }
        )
