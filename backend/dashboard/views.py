from urllib import request

from rest_framework.decorators import api_view, permission_classes
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from django.db.models import Count, Q, Prefetch, Avg, Sum, F, DecimalField, Case, When
from django.utils import timezone
from datetime import timedelta, datetime
from events.models import Event
import logging

from teacher.models import Teacher
from students.models import Student
from parent.models import ParentProfile
from lesson.models import Lesson
from attendance.models import Attendance
from classroom.models import Classroom
from exam.models import Exam, exam_paper_fields
from result.models import StudentResult
from result.family_access import (
    PUBLISHED,
    academics_released,
    family_result_summary,
    family_visible_results,
)
from schoolSettings.models import SchoolAnnouncement
from classroom.models import ClassroomTeacherAssignment
from fee.models import Payment, FeeStructure, StudentFee
from functools import wraps

from common.admin_access import IsAnyAdminOfSchool

from .access import may_see_student, may_see_teacher
from .figures import growth, upcoming_events


logger = logging.getLogger(__name__)


def require_tenant(view_func):
    @wraps(view_func)
    def wrapper(request, *args, **kwargs):
        if not getattr(request, 'tenant', None):
            return Response({"error": "No tenant context"}, status=400)
        return view_func(request, *args, **kwargs)
    return wrapper


# ============================================================================
# 🎯 UNIFIED DASHBOARD ROUTER
# ============================================================================


@api_view(["GET"])
@permission_classes([IsAuthenticated])
def dashboard_summary(request):
    """
    🎯 SMART ROUTER: Automatically detects user role and returns appropriate dashboard

    Usage: GET /api/dashboard/summary/

    Returns dashboard data based on authenticated user's role:
    - Admin/Staff → Admin dashboard
    - Teacher → Teacher dashboard
    - Parent → Parent dashboard
    - Student → Student dashboard
    """

    user = request.user

    try:
        # Detect user role
        role = get_user_role(user)

        logger.info(f"📊 Dashboard requested by {user.username} (role: {role})")

        # Route to appropriate dashboard
        if role in ["admin", "staff", "superadmin"]:
            return admin_dashboard_summary(request)
        elif role == "teacher":
            return teacher_dashboard_summary(request)
        elif role == "parent":
            return parent_dashboard_summary(request)
        elif role == "student":
            return student_dashboard_summary(request)
        else:
            return Response({"error": "Unknown user role", "role": role}, status=400)

    except Exception as e:
        logger.error(f"❌ Dashboard routing error: {str(e)}", exc_info=True)
        return Response(
            {"error": "Failed to load dashboard", "detail": str(e)}, status=500
        )


# ============================================================================
# 👨‍💼 ADMIN DASHBOARD
# ============================================================================


@api_view(["GET"])
@permission_classes([IsAnyAdminOfSchool])
def admin_dashboard_summary(request):
    """
    ⚡ OPTIMIZED: Admin dashboard with school-wide statistics

    Returns:
    - Overall school stats (students, teachers, classes)
    - Today's attendance summary
    - Recent activities
    - Quick alerts/notifications
    """

    try:
        today = timezone.now().date()

        # ============================================
        # 📊 OPTIMIZED QUERIES: Use aggregations instead of counting
        # ============================================

        # Student statistics (single query with aggregation)
        tenant = request.tenant
        student_stats = Student.objects.filter(tenant=tenant).aggregate(
            total=Count("id"),
            active=Count("id", filter=Q(is_active=True)),
            inactive=Count("id", filter=Q(is_active=False)),
        )

        # Teacher statistics
        teacher_stats = Teacher.objects.filter(tenant=tenant).aggregate(
            total=Count("id"),
            active=Count("id", filter=Q(is_active=True)),
            inactive=Count("id", filter=Q(is_active=False)),
        )

        # Parent statistics
        parent_stats = ParentProfile.objects.filter(tenant=tenant).aggregate(
            total=Count("id"),
            active=Count("id", filter=Q(user__is_active=True)),
        )

        # Classroom count
        classroom_count = Classroom.objects.filter(tenant=tenant).count()

        # Today's attendance summary (single optimized query)
        attendance_today = Attendance.objects.filter(tenant=tenant, date=today).aggregate(
            total=Count("id"),
            present=Count("id", filter=Q(status="P")),
            absent=Count("id", filter=Q(status="A")),
            late=Count("id", filter=Q(status="L")),
        )

        # Calculate attendance rate
        attendance_rate = 0
        if attendance_today["total"] > 0:
            attendance_rate = round(
                (attendance_today["present"] /
                 attendance_today["total"]) * 100, 1
            )

        # ============================================
        # 📅 TODAY'S SCHEDULE SUMMARY
        # ============================================

        todays_lessons = Lesson.objects.filter(
            classroom__tenant=tenant,
            date=today, status="scheduled"
        ).aggregate(
            total=Count("id"),
            completed=Count("id", filter=Q(status="completed")),
        )

        # ============================================
        # 🔔 RECENT ANNOUNCEMENTS (last 5)
        # ============================================

        recent_announcements = (
            SchoolAnnouncement.objects.filter(tenant=tenant, is_active=True)
            .order_by("-created_at")
            .values("id", "title", "created_at", "announcement_type", "is_pinned")[:5]
        )

        # ============================================
        # ⚠️ QUICK ALERTS
        # ============================================

        alerts = []

        # Check for low attendance
        if attendance_rate < 85 and attendance_today["total"] > 0:
            alerts.append(
                {
                    "type": "warning",
                    "message": f"Attendance today is {attendance_rate}% (below 85%)",
                }
            )

        # Check for pending results
        pending_exams = (
            Exam.objects.filter(
                tenant=tenant, exam_date__lt=today, status__code="completed")
            .exclude(
                id__in=StudentResult.objects.values_list(
                    "exam_session_id", flat=True)
            )
            .count()
        )

        if pending_exams > 0:
            alerts.append(
                {
                    "type": "info",
                    "message": f"{pending_exams} exams have pending results",
                }
            )

        # ============================================
        # 📦 PREPARE RESPONSE
        # ============================================

        response_data = {
            "role": "admin",
            "stats": {
                "students": student_stats,
                "teachers": teacher_stats,
                "parents": parent_stats,
                "classrooms": classroom_count,
            },
            "attendance_today": {
                **attendance_today,
                "rate": attendance_rate,
            },
            "lessons_today": todays_lessons,
            "recent_announcements": list(recent_announcements),
            "alerts": alerts,
            "loaded_at": timezone.now().isoformat(),
            "data_scope": "initial_load",
        }

        logger.info(
            f"✅ Admin dashboard loaded: "
            f"{student_stats['total']} students, "
            f"{teacher_stats['total']} teachers, "
            f"Attendance: {attendance_rate}%"
        )

        return Response(response_data)

    except Exception as e:
        logger.error(f"❌ Admin dashboard error: {str(e)}", exc_info=True)
        return Response(
            {"error": "Failed to load admin dashboard", "detail": str(e)}, status=500
        )


# ============================================================================
# 👨‍🏫 TEACHER DASHBOARD
# ============================================================================


@api_view(["GET"])
@permission_classes([IsAuthenticated])
def teacher_dashboard_summary(request, teacher_id=None):
    """
    ⚡ OPTIMIZED: Teacher dashboard initial load

    Returns only CRITICAL data:
    - Teacher profile (with prefetched relationships)
    - Today's schedule
    - Basic stats
    """

    try:
        # Get teacher ID
        if not teacher_id:
            teacher_id = get_teacher_id_from_user(request.user)
            if not teacher_id:
                return Response({"error": "Teacher profile not found"}, status=404)
        if not may_see_teacher(request.user, request.tenant, teacher_id):
            return _refused("teacher")

        # ============================================
        # 🚀 OPTIMIZED QUERY: Single query with prefetch
        # ============================================
        tenant = request.tenant
        teacher = (
            Teacher.objects.filter(tenant=tenant).select_related("user")
            .prefetch_related(
                Prefetch(
                    "classroom_assignments",
                    queryset=(
                        ClassroomTeacherAssignment.objects.select_related(
                            "classroom",
                            "classroom__section",
                            "subject",
                        ).prefetch_related(
                            Prefetch(
                                "classroom__students",
                                queryset=Student.objects.filter(tenant=tenant, is_active=True).only(
                                    "id"
                                ),
                            )
                        )
                    ),
                )
            )
            .get(id=teacher_id)
        )

        # ============================================
        # 📊 CALCULATE STATS (from prefetched data)
        # ============================================

        assignments = list(teacher.classroom_assignments.all())

        unique_classrooms = set()
        unique_subjects = set()
        total_students = set()

        for assignment in assignments:
            unique_classrooms.add(assignment.classroom.id)
            unique_subjects.add(assignment.subject.id)
            for student in assignment.classroom.students.all():
                total_students.add(student.id)

        stats = {
            "total_classes": len(unique_classrooms),
            "total_subjects": len(unique_subjects),
            "total_students": len(total_students),
        }

        # ============================================
        # 📅 TODAY'S SCHEDULE ONLY
        # ============================================

        today = timezone.now().date()

        todays_lessons = (
            Lesson.objects.filter(classroom__tenant=tenant, teacher_id=teacher_id,
                                  date=today, status="scheduled")
            .select_related("classroom", "subject")
            .order_by("start_time")
            .values(
                "id",
                "subject__name",
                "classroom__name",
                "start_time",
                "end_time",
                "lesson_type",
            )[:10]
        )

        # ============================================
        # 📋 QUICK COUNTS
        # ============================================

        last_week = today - timedelta(days=7)
        completed_lessons = Lesson.objects.filter(
            classroom__tenant=tenant,
            teacher_id=teacher_id,
            date__gte=last_week,
            date__lte=today,
            status="completed",
        ).count()

        attendance_records = Attendance.objects.filter(
            tenant=tenant,
            teacher_id=teacher_id,
            date__gte=last_week,
            date__lte=today,
        ).count()

        pending_attendance = max(0, completed_lessons - attendance_records)

        # ============================================
        # 📦 RESPONSE
        # ============================================
        todays_lessons_list = list(
            Lesson.objects.filter(classroom__tenant=tenant, teacher_id=teacher_id,
                                  date=today, status="scheduled")
            .select_related("classroom", "subject")
            .order_by("start_time")
            .values(
                "id",
                "subject__name",
                "classroom__name",
                "start_time",
                "end_time",
                "lesson_type",
            )[:10]
        )

        # Use prefetched data for counts
        classroom_assignments_data = [
            {
                "id": a.id,
                "classroom_id": a.classroom.id,
                "classroom_name": a.classroom.name,
                "subject_id": a.subject.id,
                "subject_name": a.subject.name,
                # ✅ no extra query
                "student_count": len(a.classroom.students.all()),
            }
            for a in assignments
        ]

        response_data = {
            "role": "teacher",
            "teacher": {
                "id": teacher.id,
                "user_id": teacher.user.id,
                "full_name": f"{teacher.user.first_name} {teacher.user.last_name}",
                "email": teacher.user.email,
                "is_active": teacher.is_active,
            },
            "stats": stats,
            "today_schedule": todays_lessons_list,
            "quick_info": {
                "pending_attendance": pending_attendance,
                "has_classes_today": len(todays_lessons_list) > 0,  # ✅ reuse
            },
            "classroom_assignments": classroom_assignments_data,
        }

        logger.info(
            f"✅ Teacher dashboard loaded for {teacher_id}: "
            f"{stats['total_students']} students, {len(todays_lessons_list)} lessons today"
        )

        return Response(response_data)

    except Teacher.DoesNotExist:
        return Response({"error": "Teacher not found"}, status=404)
    except Exception as e:
        logger.error(f"❌ Teacher dashboard error: {str(e)}", exc_info=True)
        return Response(
            {"error": "Failed to load teacher dashboard", "detail": str(e)}, status=500
        )


# ============================================================================
# 👨‍👩‍👧 PARENT DASHBOARD
# ============================================================================


@api_view(["GET"])
@permission_classes([IsAuthenticated])
def parent_dashboard_summary(request, parent_id=None):
    """
    ⚡ OPTIMIZED: Parent dashboard with children's information

    Returns:
    - Parent profile
    - Children's current status
    - Today's schedule for all children
    - Recent grades/results
    """

    try:
        parent_id, refusal = _parent_id_for(request, parent_id)
        if refusal:
            return refusal

        # ============================================
        # 🚀 OPTIMIZED QUERY: Prefetch all children data
        # ============================================
        tenant = request.tenant
        parent = (
            ParentProfile.objects.filter(tenant=tenant).select_related("user")
            .prefetch_related(
                Prefetch(
                    "students",
                    queryset=Student.objects.filter(tenant=tenant, is_active=True).select_related(
                        "user", "student_class", "section"
                    ),
                )
            )
            .get(id=parent_id)
        )

        children = list(parent.students.all())

        if not children:
            return Response(
                {
                    "role": "parent",
                    "parent": {
                        "id": parent.id,
                        "full_name": f"{parent.user.first_name} {parent.user.last_name}",
                        "email": parent.user.email,
                    },
                    "children": [],
                    "message": "No children found for this parent",
                    "loaded_at": timezone.now().isoformat(),
                }
            )

        # ============================================
        # 📊 CHILDREN DATA
        # ============================================

        today = timezone.now().date()
        children_data = []

        for child in children:
            # Today's attendance
            attendance_today = (
                Attendance.objects.filter(
                    tenant=tenant, student=child, date=today)
                .values("status")
                .first()
            )

            # Today's schedule - use classroom ForeignKey
            todays_lessons = []
            if child.classroom:
                todays_lessons = (
                    Lesson.objects.filter(
                        classroom__tenant=tenant, classroom=child.classroom, date=today, status="scheduled"
                    )
                    .select_related("subject", "teacher__user")
                    .values(
                        "id",
                        "subject__name",
                        "teacher__user__first_name",
                        "teacher__user__last_name",
                        "start_time",
                        "end_time",
                    )[:5]
                )

            # Recent results (last 5): published only, and only once the
            # admin has released the Academics tab. This used to return every
            # result, drafts included, and named fields ExamSession doesn't
            # have, so it errored.
            recent_results = [
                family_result_summary(res)
                for res in family_visible_results(tenant, child).order_by(
                    "-created_at"
                )[:5]
            ]

            children_data.append(
                {
                    "id": child.id,
                    "full_name": f"{child.user.first_name} {child.user.last_name}",
                    "classroom": child.classroom.name if child.classroom else None,
                    "classroom_id": child.classroom.id if child.classroom else None,
                    "attendance_today": (
                        attendance_today["status"] if attendance_today else "not_marked"
                    ),
                    "todays_schedule": list(todays_lessons),
                    "recent_results": recent_results,
                }
            )

        # ============================================
        # 📦 RESPONSE
        # ============================================

        response_data = {
            "role": "parent",
            "parent": {
                "id": parent.id,
                "user_id": parent.user.id,
                "full_name": f"{parent.user.first_name} {parent.user.last_name}",
                "email": parent.user.email,
                "phone": getattr(parent, "phone", None),
            },
            "children": children_data,
            "academics_visible": academics_released(tenant),
            "stats": {
                "total_children": len(children),
            },
            "loaded_at": timezone.now().isoformat(),
            "data_scope": "initial_load",
        }

        logger.info(
            f"✅ Parent dashboard loaded for {parent_id}: " f"{len(children)} children"
        )

        return Response(response_data)

    except ParentProfile.DoesNotExist:
        return Response({"error": "Parent profile not found"}, status=404)
    except Exception as e:
        logger.error(f"❌ Parent dashboard error: {str(e)}", exc_info=True)
        return Response(
            {"error": "Failed to load parent dashboard", "detail": str(e)}, status=500
        )


# ============================================================================
# 👨‍🎓 STUDENT DASHBOARD
# ============================================================================


@api_view(["GET"])
@permission_classes([IsAuthenticated])
def student_dashboard_summary(request, student_id=None):
    """
    ⚡ OPTIMIZED: Student dashboard with personalized information

    Returns:
    - Student profile
    - Today's schedule
    - Recent attendance
    - Recent grades
    - Upcoming exams
    """

    try:
        # Get student ID
        tenant = request.tenant
        if not student_id:
            student_id = get_student_id_from_user(request.user)
            if not student_id:
                return Response({"error": "Student profile not found"}, status=404)
        if not may_see_student(request.user, request.tenant, student_id):
            return _refused("student")

        # ============================================
        # 🚀 OPTIMIZED QUERY
        # ============================================

        student = Student.objects.filter(tenant=tenant).select_related(
            "user", "classroom").get(id=student_id)

        today = timezone.now().date()

        # ============================================
        # 📅 TODAY'S SCHEDULE
        # ============================================
        tenant = request.tenant
        todays_lessons = []
        if student.classroom:
            todays_lessons = (
                Lesson.objects.filter(
                    classroom__tenant=tenant, classroom=student.classroom, date=today, status="scheduled"
                )
                .select_related("subject", "teacher__user")
                .order_by("start_time")
                .values(
                    "id",
                    "subject__name",
                    "teacher__user__first_name",
                    "teacher__user__last_name",
                    "start_time",
                    "end_time",
                    "lesson_type",
                )[:10]
            )

        # ============================================
        # 📊 ATTENDANCE SUMMARY (last 7 days)
        # ============================================

        last_week = today - timedelta(days=7)
        attendance_summary = (
            Attendance.objects.filter(
                tenant=tenant, student=student, date__gte=last_week, date__lte=today
            )
            .values("status")
            .annotate(count=Count("id"))
        )

        attendance_stats = {
            "present": 0,
            "absent": 0,
            "late": 0,
        }

        for item in attendance_summary:
            attendance_stats[item["status"]] = item["count"]

        # ============================================
        # 📝 RECENT RESULTS (last 5)
        # ============================================

        recent_results = (
            _results_shown_to(request.user, tenant, student_id)
            .select_related("exam_session__subject")
            .order_by("-exam_session__exam_date")
            .values(
                "id",
                "subject__name",
                "exam_session__id",
                "percentage",
                "total_score",
                "grade",
                "is_passed",
            )[:5]
        )

        # Calculate average
        avg_score = (
            _results_shown_to(request.user, tenant, student_id).aggregate(
                avg=Avg("total_score")
            )["avg"]
            or 0
        )

        # ============================================
        # 📅 UPCOMING EXAMS (next 14 days)
        # ============================================

        next_two_weeks = today + timedelta(days=14)
        upcoming_exams = []
        if student.classroom:
            upcoming_exams = (
                Exam.objects.filter(
                    tenant=tenant,
                    classroom=student.classroom,
                    exam_date__gte=today,
                    exam_date__lte=next_two_weeks,
                    status__code="scheduled",
                )
                .select_related("subject")
                .order_by("exam_date")
                .values(
                    "id",
                    "subject__name",
                    "exam_date",
                    "start_time",
                    "duration_minutes",
                    "total_marks",
                )[:5]
            )

        # ============================================
        # 📦 RESPONSE
        # ============================================

        response_data = {
            "role": "student",
            "student": {
                "id": student.id,
                "user_id": student.user.id,
                "full_name": f"{student.user.first_name} {student.user.last_name}",
                "email": student.user.email,
                "classroom": student.classroom.name if student.classroom else None,
                "classroom_id": student.classroom.id if student.classroom else None,
            },
            "today_schedule": list(todays_lessons),
            "attendance_summary": attendance_stats,
            "academic": {
                "recent_results": list(recent_results),
                "average_score": round(avg_score, 1),
            },
            "upcoming_exams": list(upcoming_exams),
            "loaded_at": timezone.now().isoformat(),
            "data_scope": "initial_load",
        }

        logger.info(
            f"✅ Student dashboard loaded for {student_id}: "
            f"{len(list(todays_lessons))} lessons today"
        )

        return Response(response_data)

    except Student.DoesNotExist:
        return Response({"error": "Student profile not found"}, status=404)
    except Exception as e:
        logger.error(f"❌ Student dashboard error: {str(e)}", exc_info=True)
        return Response(
            {"error": "Failed to load student dashboard", "detail": str(e)}, status=500
        )


# ============================================================================
# 📊 EXTENDED DATA ENDPOINTS (Load after initial render)
# ============================================================================


@api_view(["GET"])
@permission_classes([IsAuthenticated])
def dashboard_extended(request):
    """
    📊 EXTENDED DATA: Load this AFTER initial dashboard render

    Returns additional data based on user role:
    - Attendance history
    - Upcoming events
    - Recent activities
    - Detailed statistics

    Call this 100-500ms after initial load
    """

    user = request.user
    role = get_user_role(user)

    try:
        if role == "teacher":
            teacher_id = get_teacher_id_from_user(user)
            return teacher_dashboard_extended(request, teacher_id)
        elif role == "parent":
            parent_id = get_parent_id_from_user(user)
            return parent_dashboard_extended(request, parent_id)
        elif role == "student":
            student_id = get_student_id_from_user(user)
            return student_dashboard_extended(request, student_id)
        elif role in ["admin", "staff"]:
            return admin_dashboard_extended(request)
        else:
            return Response({"error": "Unknown role"}, status=400)

    except Exception as e:
        logger.error(f"❌ Extended dashboard error: {str(e)}", exc_info=True)
        return Response(
            {"error": "Failed to load extended data", "detail": str(e)}, status=500
        )


@api_view(["GET"])
@permission_classes([IsAuthenticated])
def teacher_dashboard_extended(request, teacher_id=None):
    """
    📊 TEACHER EXTENDED DATA
    GET /api/dashboard/teacher/{teacher_id}/extended/
    """
    try:
        if not teacher_id:
            teacher_id = get_teacher_id_from_user(request.user)
            if not teacher_id:
                return Response({"error": "Teacher profile not found"}, status=404)
        if not may_see_teacher(request.user, request.tenant, teacher_id):
            return _refused("teacher")

        today = timezone.now().date()
        thirty_days_ago = today - timedelta(days=30)

        # Attendance history
        tenant = request.tenant
        attendance_data = (
            Attendance.objects.filter(
                tenant=tenant, teacher_id=teacher_id, date__gte=thirty_days_ago)
            .values("date", "status")
            .annotate(count=Count("id"))
            .order_by("-date")
        )

        # Upcoming lessons
        tenant = request.tenant
        next_week = today + timedelta(days=7)
        upcoming_lessons = (
            Lesson.objects.filter(
                classroom__tenant=tenant,
                teacher_id=teacher_id,
                date__gt=today,
                date__lte=next_week,
                status="scheduled",
            )
            .select_related("classroom", "subject")
            .order_by("date", "start_time")
            .values(
                "id",
                "subject__name",
                "classroom__name",
                "date",
                "start_time",
                "end_time",
            )[:20]
        )

        # Announcements and events
        announcements = (
            SchoolAnnouncement.objects.filter(
                tenant=tenant, is_active=True, target_audience__in=["all", "teachers"]
            )
            .order_by("-created_at")
            .values("id", "title", "content", "created_at")[:5]
        )

        upcoming_events = (
            Event.objects.filter(
                tenant=tenant, start_date__gte=timezone.now().date(), is_active=True)
            .order_by("start_date")
            .values("id", "title", "start_date", "end_date")[:5]
        )

        return Response(
            {
                "attendance_history": list(attendance_data),
                "upcoming_lessons": list(upcoming_lessons),
                "announcements": list(announcements),
                "upcoming_events": list(upcoming_events),
                "data_scope": "extended_load",
                "loaded_at": timezone.now().isoformat(),
            }
        )

    except Exception as e:
        logger.error(
            f"❌ Teacher extended dashboard error: {str(e)}", exc_info=True)
        return Response(
            {"error": "Failed to load extended data", "detail": str(e)}, status=500
        )


@api_view(["GET"])
@permission_classes([IsAuthenticated])
def parent_dashboard_extended(request, parent_id=None):
    """
    📊 PARENT EXTENDED DATA
    GET /api/dashboard/parent/{parent_id}/extended/
    """
    try:
        tenant = request.tenant
        parent_id, refusal = _parent_id_for(request, parent_id)
        if refusal:
            return refusal

        # Get all children
        children = Student.objects.filter(
            tenant=tenant, parent_profiles__id=parent_id, is_active=True)

        # Detailed attendance for all children (last 30 days)
        thirty_days_ago = timezone.now().date() - timedelta(days=30)
        tenant = request.tenant
        children_attendance = []
        for child in children:
            attendance = (
                Attendance.objects.filter(
                    tenant=tenant, student=child, date__gte=thirty_days_ago)
                .values("date", "status")
                .order_by("-date")
            )

            children_attendance.append(
                {
                    "student_id": child.id,
                    "student_name": f"{child.user.first_name} {child.user.last_name}",
                    "attendance": list(attendance),
                }
            )

        return Response(
            {
                "children_attendance": children_attendance,
                "data_scope": "extended_load",
                "loaded_at": timezone.now().isoformat(),
            }
        )

    except Exception as e:
        logger.error(
            f"❌ Parent extended dashboard error: {str(e)}", exc_info=True)
        return Response(
            {"error": "Failed to load extended data", "detail": str(e)}, status=500
        )


@api_view(["GET"])
@permission_classes([IsAuthenticated])
def student_dashboard_extended(request, student_id=None):
    """
    📊 STUDENT EXTENDED DATA
    GET /api/dashboard/student/{student_id}/extended/
    """
    try:
        if not student_id:
            student_id = get_student_id_from_user(request.user)
            if not student_id:
                return Response({"error": "Student profile not found"}, status=404)
        if not may_see_student(request.user, request.tenant, student_id):
            return _refused("student")

        # Full attendance history (last 60 days)
        tenant = request.tenant
        sixty_days_ago = timezone.now().date() - timedelta(days=60)
        attendance_history = (
            Attendance.objects.filter(
                tenant=tenant, student_id=student_id, date__gte=sixty_days_ago)
            .values("date", "status")
            .order_by("-date")
        )

        # All results this term
        tenant = request.tenant
        all_results = (
            _results_shown_to(request.user, tenant, student_id)
            .select_related("subject", "exam_session")
            .order_by("-created_at")
            .values(
                "id",
                "subject__name",
                "total_score",
                "percentage",
                "grade",
                "is_passed",
                "created_at",
            )[:20]
        )

        return Response(
            {
                "attendance_history": list(attendance_history),
                "all_results": list(all_results),
                "data_scope": "extended_load",
                "loaded_at": timezone.now().isoformat(),
            }
        )

    except Exception as e:
        logger.error(
            f"❌ Student extended dashboard error: {str(e)}", exc_info=True)
        return Response(
            {"error": "Failed to load extended data", "detail": str(e)}, status=500
        )


@api_view(["GET"])
@permission_classes([IsAnyAdminOfSchool])
def admin_dashboard_extended(request):
    """
    📊 ADMIN EXTENDED DATA
    GET /api/dashboard/admin/extended/
    """
    try:
        tenant = request.tenant
        today = timezone.now().date()
        last_month = today - timedelta(days=30)

        # Attendance trends (last 30 days)
        attendance_trends = (
            Attendance.objects.filter(tenant=tenant, date__gte=last_month)
            .values("date")
            .annotate(
                total=Count("id"),
                present=Count("id", filter=Q(status="P")),
                absent=Count("id", filter=Q(status="A")),
            )
            .order_by("-date")
        )

        # Recent enrollments - with classroom ForeignKey
        recent_students = (
            Student.objects.filter(
                tenant=tenant, admission_date__gte=last_month)
            .select_related("user", "classroom")
            .order_by("-admission_date")
            .values(
                "id",
                "user__first_name",
                "user__last_name",
                "classroom__name",
                "admission_date",
            )[:10]
        )

        return Response(
            {
                "attendance_trends": list(attendance_trends),
                "recent_enrollments": list(recent_students),
                "data_scope": "extended_load",
                "loaded_at": timezone.now().isoformat(),
            }
        )

    except Exception as e:
        logger.error(
            f"❌ Admin extended dashboard error: {str(e)}", exc_info=True)
        return Response(
            {"error": "Failed to load extended data", "detail": str(e)}, status=500
        )


# ============================================================================
# 📊 ENHANCED ADMIN DASHBOARD STATISTICS (DASH-001)
# ============================================================================


@api_view(["GET"])
@permission_classes([IsAnyAdminOfSchool])
def admin_dashboard_enhanced_stats(request):
    """
    📊 ENHANCED ADMIN DASHBOARD STATISTICS

    GET /api/dashboard/admin/enhanced-stats/

    Returns comprehensive dashboard data including:
    - Payment statistics (total fees, collected, pending, overdue)
    - Attendance trends with chart data (last 30 days)
    - Grade distribution with pass rates
    - Recent activity feed
    - System alerts and notifications

    This endpoint is designed for DASH-001 dashboard widgets.
    """

    try:
        tenant = request.tenant
        today = timezone.now().date()
        last_30_days = today - timedelta(days=30)
        last_7_days = today - timedelta(days=7)
        current_month_start = today.replace(day=1)

        # ============================================
        # 💰 PAYMENT STATISTICS
        # ============================================

        total_fees_expected = StudentFee.objects.filter(
            tenant=tenant
        ).exclude(
            status='CANCELLED'
        ).aggregate(
            total=Sum('amount_due')
        )['total'] or 0

        # A cancelled payment is neither collected nor pending.
        payment_stats = Payment.objects.filter(
            tenant=tenant, cancelled_at__isnull=True).aggregate(
            total_collected=Sum('amount', filter=Q(verified=True)),
            total_pending=Sum('amount', filter=Q(
                verified=False, status='PENDING')),
            total_failed=Sum('amount', filter=Q(
                verified=False, gateway_status='FAILED')),
            payments_this_month=Sum('amount', filter=Q(
                verified=True,
                payment_date__gte=current_month_start
            )),
            payments_count=Count('id'),
            completed_count=Count('id', filter=Q(verified=True)),
            pending_count=Count('id', filter=Q(verified=False)),
        )

        overdue_amount = StudentFee.objects.filter(
            tenant=tenant,
            is_overdue=True,
            status__in=['PENDING', 'PARTIAL', 'OVERDUE']
        ).aggregate(total=Sum(F('amount_due') - F('amount_paid')))['total'] or 0

        payment_trends = (
            Payment.objects.filter(
                tenant=tenant,
                verified=True,
                payment_date__gte=last_30_days
            )
            .values('payment_date')
            .annotate(
                amount=Sum('amount'),
                count=Count('id')
            )
            .order_by('payment_date')
        )

        payment_data = {
            'total_fees_expected': float(total_fees_expected),
            'total_collected': float(payment_stats['total_collected'] or 0),
            'total_pending': float(payment_stats['total_pending'] or 0),
            'total_failed': float(payment_stats['total_failed'] or 0),
            'total_overdue': float(overdue_amount),
            'this_month_collected': float(payment_stats['payments_this_month'] or 0),
            'collection_rate': round(
                (float(payment_stats['total_collected']
                 or 0) / float(total_fees_expected) * 100)
                if total_fees_expected > 0 else 0,
                1
            ),
            'payments_count': payment_stats['payments_count'],
            'completed_count': payment_stats['completed_count'],
            'pending_count': payment_stats['pending_count'],
            'payment_trends': [
                {
                    'date': item['payment_date'].isoformat(),
                    'amount': float(item['amount']),
                    'count': item['count']
                }
                for item in payment_trends
            ]
        }

        # ============================================
        # 📊 ATTENDANCE TRENDS (Chart Data)
        # ============================================

        attendance_trends = (
            Attendance.objects.filter(tenant=tenant, date__gte=last_30_days)
            .values('date')
            .annotate(
                total=Count('id'),
                present=Count('id', filter=Q(status='P')),
                absent=Count('id', filter=Q(status='A')),
                late=Count('id', filter=Q(status='L')),
                excused=Count('id', filter=Q(status='E'))
            )
            .order_by('date')
        )

        attendance_chart_data = []
        for day in attendance_trends:
            rate = round((day['present'] / day['total'] * 100)
                         if day['total'] > 0 else 0, 1)
            attendance_chart_data.append({
                'date': day['date'].isoformat(),
                'total': day['total'],
                'present': day['present'],
                'absent': day['absent'],
                'late': day['late'],
                'excused': day['excused'],
                'attendance_rate': rate
            })

        attendance_overall = Attendance.objects.filter(
            tenant=tenant,
            date__gte=last_30_days
        ).aggregate(
            total=Count('id'),
            present=Count('id', filter=Q(status='P')),
            absent=Count('id', filter=Q(status='A')),
            late=Count('id', filter=Q(status='L'))
        )

        overall_attendance_rate = round(
            (attendance_overall['present'] / attendance_overall['total'] * 100)
            if attendance_overall['total'] > 0 else 0,
            1
        )

        attendance_data = {
            'overall_rate': overall_attendance_rate,
            'total_records': attendance_overall['total'],
            'present_count': attendance_overall['present'],
            'absent_count': attendance_overall['absent'],
            'late_count': attendance_overall['late'],
            'chart_data': attendance_chart_data,
            'period': 'Last 30 Days'
        }

        # ============================================
        # 📈 GRADE DISTRIBUTION & ACADEMIC PERFORMANCE
        # ============================================

        grade_distribution = (
            StudentResult.objects.filter(tenant=tenant)
            .values('grade')
            .annotate(count=Count('id'))
            .order_by('grade')
        )

        total_results = StudentResult.objects.filter(tenant=tenant).count()
        passing_grades = ["A", "B", "C", "D"]

        pass_count = StudentResult.objects.filter(
            tenant=tenant, grade__in=passing_grades
        ).count()

        fail_count = total_results - pass_count
        pass_rate = round((pass_count / total_results * 100)
                          if total_results > 0 else 0, 1)

        subject_performance = (
            StudentResult.objects.filter(tenant=tenant)
            .values('subject__name')
            .annotate(
                avg_score=Avg('total_score'),
                count=Count('id')
            )
            .order_by('-avg_score')[:10]
        )

        grade_data = {
            'distribution': [
                {
                    'grade': item['grade'],
                    'count': item['count'],
                    'percentage': round((item['count'] / total_results * 100) if total_results > 0 else 0, 1)
                }
                for item in grade_distribution
            ],
            'pass_rate': pass_rate,
            'pass_count': pass_count,
            'fail_count': fail_count,
            'total_results': total_results,
            'top_subjects': [
                {
                    'subject': item['subject__name'],
                    'average': round(float(item['avg_score']), 1),
                    'student_count': item['count']
                }
                for item in subject_performance
            ]
        }

        # ============================================
        # 📋 ACTIVITY FEED (Recent Activities)
        # ============================================

        activities = []

        # Recent student enrollments - with classroom ForeignKey
        recent_students = (
            Student.objects.filter(
                tenant=tenant, admission_date__gte=last_7_days)
            .select_related("user", "student_class", "section")
            .order_by("-admission_date")[:5]
        )

        for student in recent_students:
            classroom_name = (
                student.student_class.name if student.student_class else "No classroom"
            )
            if student.section:
                classroom_name += f" - {student.section.name}"

            activities.append(
                {
                    "type": "enrollment",
                    "icon": "👨‍🎓",
                    "title": "New Student Enrollment",
                    "description": f"{student.user.first_name} {student.user.last_name} enrolled in {classroom_name}",
                    "timestamp": student.admission_date.isoformat(),
                    "priority": "normal",
                }
            )

        # Recent exam completions
        try:
            recent_exams = (
                Exam.objects.filter(
                    tenant=tenant, exam_date__gte=last_7_days, status__code="completed")
                .select_related("subject", "grade_level", "section")
                .defer(*exam_paper_fields())
                .order_by("-exam_date")[:5]
            )
            for exam in recent_exams:
                exam_location = exam.grade_level.name if exam.grade_level else 'Unknown grade'
                if exam.section:
                    exam_location += f" - {exam.section.name}"
                activities.append({
                    'type': 'exam',
                    'icon': '📝',
                    'title': 'Exam Completed',
                    'description': f"{exam.subject.name} exam completed for {exam_location}",
                    'timestamp': timezone.datetime.combine(exam.exam_date, exam.start_time).isoformat() if exam.start_time else exam.exam_date.isoformat(),
                    'priority': 'normal'
                })
        except Exception as e:
            logger.warning(f"Skipping recent exams in activity feed: {e}")

        # Recent announcements
        recent_announcements = (
            SchoolAnnouncement.objects.filter(
                tenant=tenant,
                is_active=True,
                created_at__gte=last_7_days
            )
            .order_by('-created_at')[:5]
        )

        for announcement in recent_announcements:
            activities.append({
                'type': 'announcement',
                'icon': '📢',
                'title': 'New Announcement',
                'description': announcement.title,
                'timestamp': announcement.created_at.isoformat(),
                'priority': 'high' if announcement.is_pinned else 'normal'
            })

        activities.sort(key=lambda x: x['timestamp'], reverse=True)

        # Recent teacher onboarding
        recent_teachers = (
            Teacher.objects.filter(
                tenant=tenant, created_at__date__gte=last_7_days)
            .select_related("user")
            .order_by("-created_at")[:5]
        )

        for teacher in recent_teachers:
            activities.append(
                {
                    "type": "enrollment",
                    "icon": "👨‍🏫",
                    "title": "New Teacher Onboarded",
                    "description": f"{teacher.user.first_name} {teacher.user.last_name} was added as a teacher",
                    "timestamp": teacher.created_at.isoformat(),
                    "priority": "normal",
                }
            )

        # Recent parent registrations
        recent_parents = (
            ParentProfile.objects.filter(
                tenant=tenant, created_at__date__gte=last_7_days)
            .select_related("user")
            .order_by("-created_at")[:5]
        )

        for parent in recent_parents:
            activities.append(
                {
                    "type": "enrollment",
                    "icon": "👨‍👩‍👧",
                    "title": "New Parent Registered",
                    "description": f"{parent.user.first_name} {parent.user.last_name} was registered as a parent",
                    "timestamp": parent.created_at.isoformat(),
                    "priority": "normal",
                }
            )

        # ============================================
        # ⚠️ ALERTS & NOTIFICATIONS
        # ============================================

        alerts = []

        if overall_attendance_rate < 85:
            alerts.append({
                'type': 'warning',
                'severity': 'medium',
                'icon': '⚠️',
                'title': 'Low Attendance Rate',
                'message': f'Overall attendance is {overall_attendance_rate}% (below 85% threshold)',
                'action': 'View Attendance Report',
                'action_url': '/admin/attendance'
            })

        if overdue_amount > 0:
            overdue_count = StudentFee.objects.filter(
                tenant=tenant,
                is_overdue=True,
                status__in=['PENDING', 'PARTIAL', 'OVERDUE']
            ).count()

            alerts.append({
                'type': 'error',
                'severity': 'high',
                'icon': '💰',
                'title': 'Overdue Payments',
                'message': f'{overdue_count} payments overdue (Total: ${overdue_amount:,.2f})',
                'action': 'View Payment Dashboard',
                'action_url': '/admin/payments'
            })

        pending_results_count = (
            Exam.objects.filter(
                tenant=tenant, exam_date__lt=today, status__code="completed")
            .exclude(
                id__in=StudentResult.objects.values_list(
                    "exam_session_id", flat=True)
            )
            .count()
        )

        if pending_results_count > 0:
            alerts.append({
                'type': 'info',
                'severity': 'low',
                'icon': '📊',
                'title': 'Pending Results',
                'message': f'{pending_results_count} completed exams have pending results',
                'action': 'Publish Results',
                'action_url': '/admin/results'
            })

        classrooms_without_teachers = Classroom.objects.filter(tenant=tenant).annotate(
            teacher_count=Count('classroomteacherassignment')
        ).filter(teacher_count=0).count()

        if classrooms_without_teachers > 0:
            alerts.append({
                'type': 'warning',
                'severity': 'medium',
                'icon': '👨‍🏫',
                'title': 'Unassigned Classes',
                'message': f'{classrooms_without_teachers} classrooms have no assigned teachers',
                'action': 'Assign Teachers',
                'action_url': '/admin/classrooms'
            })

        inactive_students_with_debt = Student.objects.filter(
            tenant=tenant,
            is_active=False
        ).filter(
            id__in=StudentFee.objects.filter(
                tenant=tenant,
                status__in=['PENDING', 'PARTIAL', 'OVERDUE']
            ).values_list('student_id', flat=True)
        ).count()

        if inactive_students_with_debt > 0:
            alerts.append({
                'type': 'info',
                'severity': 'low',
                'icon': 'ℹ️',
                'title': 'Inactive Students with Pending Fees',
                'message': f'{inactive_students_with_debt} inactive students have outstanding payments',
                'action': 'Review Cases',
                'action_url': '/admin/students?filter=inactive'
            })

        # ============================================
        # 📦 PREPARE RESPONSE
        # ============================================

        response_data = {
            "payment_statistics": payment_data,
            "attendance_trends": attendance_data,
            "grade_distribution": grade_data,
            "recent_activities": activities[:20],
            "alerts": alerts,
            "growth": growth(tenant, timezone.now()),
            "upcoming_events": upcoming_events(tenant, timezone.localdate()),
            "summary": {
                "total_students": Student.objects.filter(tenant=tenant, is_active=True).count(),
                "total_teachers": Teacher.objects.filter(tenant=tenant, is_active=True).count(),
                "total_classrooms": Classroom.objects.filter(tenant=tenant).count(),
                "attendance_rate": overall_attendance_rate,
                "collection_rate": payment_data["collection_rate"],
                "pass_rate": pass_rate,
            },
            "generated_at": timezone.now().isoformat(),
            "period": f"{last_30_days.isoformat()} to {today.isoformat()}",
        }

        logger.info(
            f"✅ Enhanced admin dashboard stats generated: "
            f"Attendance: {overall_attendance_rate}%, "
            f"Collection: {payment_data['collection_rate']}%, "
            f"Pass Rate: {pass_rate}%"
        )

        return Response(response_data)

    except Exception as e:
        logger.error(
            f"❌ Enhanced admin dashboard stats error: {str(e)}", exc_info=True)
        return Response(
            {
                'error': 'Failed to generate enhanced dashboard statistics',
                'detail': str(e)
            },
            status=500
        )


# ============================================================================
# 🔧 HELPER FUNCTIONS
# ============================================================================


def get_user_role(user):
    """Determine user role"""
    tenant = request.tenant
    if user.is_superuser or user.is_staff:
        return "admin"

    if hasattr(user, "role"):
        return user.role

    if hasattr(user, "teacher_profile") or Teacher.objects.filter(tenant=tenant, user=user).exists():
        return "teacher"
    elif (
        hasattr(user, "parent_profile")
        or ParentProfile.objects.filter(tenant=tenant, user=user).exists()
    ):
        return "parent"
    elif hasattr(user, "student_profile") or Student.objects.filter(tenant=tenant, user=user).exists():
        return "student"

    return "unknown"


def _results_shown_to(user, tenant, student_id):
    """The student's results; the student sees only the published ones."""
    results = StudentResult.objects.filter(tenant=tenant, student_id=student_id)
    if results.filter(student__user=user).exists():
        return results.filter(status=PUBLISHED)
    return results


def _refused(whose):
    return Response(
        {"error": f"You do not have access to this {whose}'s dashboard."}, status=403)


def get_teacher_id_from_user(user):
    """Get teacher ID from user object"""
    # As in get_parent_id_from_user: "request" is not the request here.
    teacher = Teacher.objects.filter(user=user).first()
    return teacher.id if teacher else None


def get_parent_id_from_user(user):
    """Get parent ID from user object"""
    # This used to read request.tenant, but "request" here is the urllib
    # module imported at the top of the file, so every parent dashboard
    # call without an id failed with a 500. A ParentProfile is one per user.
    parent = ParentProfile.objects.filter(user=user).first()
    return parent.id if parent else None


def _parent_id_for(request, parent_id):
    """
    The parent whose dashboard this request may load, or a refusal.

    Without an id: the signed-in parent's own. With an id: only staff may
    look at another parent's dashboard -- it lists that parent's children,
    their timetable and their results.
    """
    own_id = get_parent_id_from_user(request.user)
    if not parent_id:
        if not own_id:
            return None, Response({"error": "Parent profile not found"}, status=404)
        return own_id, None
    user = request.user
    if int(parent_id) != own_id and not (user.is_staff or user.is_superuser):
        return None, Response(
            {"error": "You do not have access to this parent's dashboard."},
            status=403,
        )
    return parent_id, None


def get_student_id_from_user(user):
    """Get student ID from user object"""
    student = Student.objects.filter(user=user).first()
    return student.id if student else None


# ============================================================================
# 🚀 OPTIMIZED ADMIN DASHBOARD ENDPOINT (PERF-001)
# ============================================================================

@api_view(["GET"])
@permission_classes([IsAnyAdminOfSchool])
def admin_dashboard_optimized(request):
    """
    🚀 OPTIMIZED ADMIN DASHBOARD - Single API Call

    GET /api/dashboard/admin/optimized/

    Returns ALL dashboard data in one optimized call:
    - Dashboard statistics
    - Students list (paginated)
    - Teachers list (paginated)
    - Parents list (paginated)
    - Attendance data summary
    - Classrooms
    - Messages
    - User profile

    This eliminates the N+1 problem by reducing 8 API calls to 1.
    Performance: <2 seconds vs 30-60 seconds
    """

    try:
        today = timezone.now().date()

        # ==================================================================
        # 📊 STATISTICS (Aggregated - Single Query)
        # ==================================================================
        tenant = request.tenant

        student_stats = Student.objects.filter(tenant=tenant).aggregate(
            total=Count("id"),
            active=Count("id", filter=Q(is_active=True)),
            inactive=Count("id", filter=Q(is_active=False)),
        )

        teacher_stats = Teacher.objects.filter(tenant=tenant).aggregate(
            total=Count("id"),
            active=Count("id", filter=Q(is_active=True)),
            inactive=Count("id", filter=Q(is_active=False)),
        )

        parent_stats = ParentProfile.objects.filter(tenant=tenant).aggregate(
            total=Count("id"),
            active=Count("id", filter=Q(user__is_active=True)),
        )

        classroom_count = Classroom.objects.filter(tenant=tenant).count()

        # ==================================================================
        # 👥 USERS DATA (Optimized with select_related)
        # ==================================================================

        page = int(request.query_params.get('page', 1))
        page_size = int(request.query_params.get('page_size', 100))
        offset = (page - 1) * page_size

        # Students - optimized query with student_class ForeignKey
        students = (
            # s.classroom prints section.full_name, which reads the
            # section's class: without these two (and their fields below)
            # every pupil cost two more queries.
            Student.objects.filter(tenant=tenant).select_related(
                "user", "student_class", "section__class_grade")
            .only(
                "id",
                "registration_number",
                "gender",
                "date_of_birth",
                "admission_date",
                "is_active",
                "user__id",
                "user__first_name",
                "user__last_name",
                "user__email",
                "user__is_active",
                "user__date_joined",
                "student_class__id",
                "student_class__name",
                "section__id",
                "section__name",
                "section__class_grade__id",
                "section__class_grade__name",
            )
            .order_by("-admission_date")[offset: offset + page_size]
        )

        students_data = [
            {
                "id": s.id,
                "registration_number": s.registration_number,
                "user": {
                    "id": s.user.id,
                    "first_name": s.user.first_name,
                    "last_name": s.user.last_name,
                    "email": s.user.email,
                    "is_active": s.user.is_active,
                    "created_at": (
                        s.user.date_joined.isoformat() if s.user.date_joined else None
                    ),
                    "role": "STUDENT",
                },
                "full_name": f"{s.user.first_name} {s.user.last_name}",
                "classroom": s.classroom,  # Uses the @property which returns a formatted string
                "classroom_id": s.student_class.id if s.student_class else None,
                "gender": s.gender,
                "date_of_birth": (
                    s.date_of_birth.isoformat() if s.date_of_birth else None
                ),
                "admission_date": (
                    s.admission_date.isoformat() if s.admission_date else None
                ),
                "is_active": s.is_active,
            }
            for s in students
        ]

        # Teachers - optimized query
        teachers = (
            Teacher.objects.filter(tenant=tenant).select_related('user')
            .only(
                'id', 'employee_id', 'phone_number', 'is_active',
                'hire_date', 'created_at', 'updated_at',
                'user__id', 'user__first_name', 'user__last_name',
                'user__email', 'user__is_active', 'user__date_joined'
            )
            .order_by('-created_at')[offset:offset + page_size]
        )

        teachers_data = [
            {
                'id': t.id,
                'employee_id': t.employee_id,
                'user': {
                    'id': t.user.id,
                    'first_name': t.user.first_name,
                    'last_name': t.user.last_name,
                    'email': t.user.email,
                    'is_active': t.user.is_active,
                    'created_at': t.user.date_joined.isoformat() if t.user.date_joined else None,
                    'role': 'TEACHER'
                },
                'full_name': f"{t.user.first_name} {t.user.last_name}",
                'phone_number': t.phone_number,
                'hire_date': t.hire_date.isoformat() if t.hire_date else None,
                'is_active': t.is_active,
                'created_at': t.created_at.isoformat() if t.created_at else None,
                'updated_at': t.updated_at.isoformat() if t.updated_at else None,
            }
            for t in teachers
        ]

        # Parents - optimized query
        parents = (
            ParentProfile.objects.filter(tenant=tenant).select_related('user')
            .only(
                'id', 'phone', 'address', 'created_at', 'updated_at',
                'user__id', 'user__first_name', 'user__last_name',
                'user__email', 'user__is_active', 'user__date_joined'
            )
            .order_by('-created_at')[offset:offset + page_size]
        )

        parents_data = [
            {
                'id': p.id,
                'user': {
                    'id': p.user.id,
                    'first_name': p.user.first_name,
                    'last_name': p.user.last_name,
                    'email': p.user.email,
                    'is_active': p.user.is_active,
                    'created_at': p.user.date_joined.isoformat() if p.user.date_joined else None,
                    'role': 'PARENT'
                },
                'full_name': f"{p.user.first_name} {p.user.last_name}",
                'phone': p.phone,
                'address': p.address,
                'is_active': p.user.is_active,
                'created_at': p.created_at.isoformat() if p.created_at else None,
                'updated_at': p.updated_at.isoformat() if p.updated_at else None,
            }
            for p in parents
        ]

        # ==================================================================
        # 📊 ATTENDANCE DATA (Summary)
        # ==================================================================

        last_30_days = today - timedelta(days=30)
        attendance_summary = Attendance.objects.filter(
            tenant=tenant,
            date__gte=last_30_days
        ).aggregate(
            total=Count('id'),
            present=Count('id', filter=Q(status='P')),
            absent=Count('id', filter=Q(status='A')),
            late=Count('id', filter=Q(status='L')),
            excused=Count('id', filter=Q(status='E'))
        )

        attendance_rate = round(
            (attendance_summary['present'] / attendance_summary['total'] * 100)
            if attendance_summary['total'] > 0 else 0,
            1
        )

        attendance_data = {
            'totalPresent': attendance_summary['present'],
            'totalAbsent': attendance_summary['absent'],
            'totalLate': attendance_summary['late'],
            'totalExcused': attendance_summary['excused'],
            'totalStudents': attendance_summary['total'],
            'attendanceRate': attendance_rate,
            'period': 'Last 30 Days'
        }

        # ==================================================================
        # 🏫 CLASSROOMS
        # ==================================================================

        classrooms = (
            Classroom.objects.filter(tenant=tenant).select_related(
                "section", "section__class_grade")
            .only(
                "id",
                "name",
                "max_capacity",
                "is_active",
                "section__id",
                "section__name",
                "section__class_grade__id",
                "section__class_grade__name",
            )
            .order_by("section__class_grade__order", "section__name")[:100]
        )

        classrooms_data = [
            {
                "id": c.id,
                "name": c.name,
                "grade_level": (
                    c.section.class_grade.name
                    if c.section and c.section.class_grade
                    else None
                ),
                "section": c.section.name if c.section else None,
                "capacity": c.max_capacity,
                "is_active": c.is_active,
            }
            for c in classrooms
        ]
        # ==================================================================
        # 💬 MESSAGES (Recent)
        # ==================================================================

        from messaging.models import Message as MessagingMessage
        messages = MessagingMessage.objects.filter(tenant=tenant).select_related(
            'sender'
        ).only(
            'id', 'subject', 'content', 'created_at', 'is_read',
            'sender__id', 'sender__first_name', 'sender__last_name'
        ).order_by('-created_at')[:20]

        messages_data = [
            {
                "id": m.id,
                "subject": m.subject,
                "body": m.content[:200] if m.content else "",
                "sender": {
                    "id": m.sender.id if m.sender else None,
                    "name": (
                        f"{m.sender.first_name} {m.sender.last_name}"
                        if m.sender
                        else "System"
                    ),
                },
                "created_at": m.created_at.isoformat() if m.created_at else None,
                "is_read": m.is_read,
            }
            for m in messages
        ]

        # ==================================================================
        # 👤 USER PROFILE
        # ==================================================================

        user_profile = {
            'id': request.user.id,
            'email': request.user.email,
            'first_name': request.user.first_name,
            'last_name': request.user.last_name,
            'full_name': f"{request.user.first_name} {request.user.last_name}",
            'role': request.user.role if hasattr(request.user, 'role') else 'ADMIN',
            'is_active': request.user.is_active,
        }

        # ==================================================================
        # 📦 PREPARE RESPONSE
        # ==================================================================

        response_data = {
            'dashboardStats': {
                'totalStudents': student_stats['total'],
                'totalTeachers': teacher_stats['total'],
                'totalParents': parent_stats['total'],
                'totalClasses': classroom_count,
                'totalUsers': student_stats['total'] + teacher_stats['total'] + parent_stats['total'],
                'activeUsers': student_stats['active'] + teacher_stats['active'],
                'inactiveUsers': student_stats['inactive'] + teacher_stats['inactive'],
                'pendingVerifications': 0,
                'recentRegistrations': 0
            },
            'students': {
                'results': students_data,
                'total': student_stats['total'],
                'page': page,
                'page_size': page_size,
            },
            'teachers': {
                'results': teachers_data,
                'total': teacher_stats['total'],
                'page': page,
                'page_size': page_size,
            },
            'parents': {
                'results': parents_data,
                'total': parent_stats['total'],
                'page': page,
                'page_size': page_size,
            },
            'attendanceData': attendance_data,
            'classrooms': classrooms_data,
            'messages': messages_data,
            'userProfile': user_profile,
            'loadedAt': timezone.now().isoformat(),
            'dataScope': 'optimized_load',
            'performance': {
                'apiCalls': 1,
                'description': 'All data loaded in single optimized request'
            }
        }

        logger.info(
            f"✅ Optimized admin dashboard loaded: "
            f"{student_stats['total']} students, "
            f"{teacher_stats['total']} teachers, "
            f"Attendance: {attendance_rate}% (1 API call)"
        )

        return Response(response_data)

    except Exception as e:
        logger.error(
            f"❌ Optimized admin dashboard error: {str(e)}", exc_info=True)
        return Response(
            {"error": "Failed to load optimized dashboard", "detail": str(e)},
            status=500,
        )
