"""Filter rows by education level (NURSERY, PRIMARY, ...) through an EducationLevel FK.

An EducationLevel names its level in level_type, or in older rows only in its
code ("primary"). Student.education_level reads it the same way.
"""

from django.db.models import Q

EDUCATION_LEVEL_TYPES = ("NURSERY", "PRIMARY", "JUNIOR_SECONDARY", "SENIOR_SECONDARY")


def education_level_q(prefix, level):
    """Q matching rows whose EducationLevel at `prefix` is `level`.

    `prefix` is the lookup path to the EducationLevel, for example
    "student_class__education_level". Returns None for an unknown level, so a
    caller can ignore a bad value the way the other list filters do.
    """
    level = (level or "").strip().upper()
    if level not in EDUCATION_LEVEL_TYPES:
        return None
    no_type = Q(**{f"{prefix}__level_type__isnull": True}) | Q(**{f"{prefix}__level_type": ""})
    return Q(**{f"{prefix}__level_type": level}) | (
        no_type & Q(**{f"{prefix}__code__iexact": level.lower()})
    )


def name_terms_q(term, fields):
    """Q matching rows where one of `fields` contains `term` (case-insensitive)."""
    q = Q()
    for field in fields:
        q |= Q(**{f"{field}__icontains": term})
    return q
