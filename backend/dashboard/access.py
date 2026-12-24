"""
Whose dashboard a request may load.

The dashboard addresses take a student or teacher id, and used to hand the
record to any signed-in user of the school who changed the number.
"""
from assignment.access import classrooms_taught_by
from classroom.models import StudentEnrollment
from common.admin_access import admin_level_access, can_manage_level
from students.models import Student
from teacher.models import Teacher


def may_see_student(user, tenant, student_id):
    """
    The student, the admins of their section, and the teachers of their class.
    Parents have their own dashboard, which holds results back until the
    school releases them, so they are not let in here.
    """
    student = (
        Student.objects.filter(tenant=tenant, id=student_id)
        .select_related("student_class__education_level")
        .first()
    )
    if student is None:
        return False
    if student.user_id == user.pk:
        return True

    access = admin_level_access(user, tenant)
    if access is None:
        return True
    if access:
        level = getattr(student.student_class, "education_level", None)
        return level is not None and can_manage_level(access, level)

    teacher = Teacher.objects.filter(tenant=tenant, user=user).first()
    return teacher is not None and StudentEnrollment.objects.filter(
        student=student, is_active=True,
        classroom__in=classrooms_taught_by(teacher, tenant),
    ).exists()


def may_see_teacher(user, tenant, teacher_id):
    """The teacher themself and the school's admins."""
    if admin_level_access(user, tenant) != []:
        return True
    return Teacher.objects.filter(tenant=tenant, id=teacher_id, user=user).exists()
