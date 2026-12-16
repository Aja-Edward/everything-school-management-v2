"""
The figures a school's landing page shows in its stats strip when the school
has not typed its own: counted from the school's records, so they grow with
the school. A typed value always wins.

Every visitor's homepage asks for these, so they are cached for a few minutes
per school rather than counted on each visit.
"""
from django.core.cache import cache
from django.utils import timezone

CACHE_SECONDS = 10 * 60


def _cache_key(tenant_id):
    return f"landing_live_stats_{tenant_id}"


def live_stats(tenant, founded_year=None):
    """Counts for the four stat slots, in order:

    students  active students
    teachers  active teaching staff (non-teaching staff are left out)
    classes   classes that have at least one active student, so default
              classes a school never used don't inflate it
    years     years since the school was founded, or None if not given
    """
    key = _cache_key(tenant.pk)
    counts = cache.get(key)
    if counts is None:
        from students.models import Student
        from teacher.models import Teacher

        active_students = Student.objects.filter(tenant=tenant, is_active=True)
        counts = {
            "students": active_students.count(),
            "teachers": Teacher.objects.filter(
                tenant=tenant, is_active=True, staff_type="teaching",
            ).count(),
            "classes": active_students.exclude(student_class__isnull=True)
            .values("student_class").distinct().count(),
        }
        cache.set(key, counts, CACHE_SECONDS)

    # Not cached: it depends on a setting the school can change at any moment.
    years = None
    if founded_year:
        years = max(timezone.now().year - founded_year, 0) or None
    return {**counts, "years": years}
