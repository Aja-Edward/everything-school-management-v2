"""Who may change results, and who may see the whole school's figures."""
from rest_framework.permissions import SAFE_METHODS, BasePermission

from .models import _is_results_admin, _user_role


def is_results_admin(user):
    """A school or section admin, or Nuventa's own platform staff."""
    return bool(getattr(user, "is_platform_staff", False)) or _is_results_admin(user)


def is_results_staff(user):
    """An admin of any rank, or a teacher: the people who work on results."""
    return is_results_admin(user) or _user_role(user) == "TEACHER"


class ResultsReadOrStaffWrite(BasePermission):
    """
    Signed-in users read; only staff change anything.

    Every results endpoint used to accept changes from anyone signed in, and
    left it to each action to refuse. Most did not, so a student could rewrite
    the remarks on their own report card, delete it, or add a result for a
    classmate. What each person may read is still the endpoint's own filter.
    """

    message = "Only school staff can change results."

    def has_permission(self, request, view):
        user = request.user
        if not user or not user.is_authenticated:
            return False
        return request.method in SAFE_METHODS or is_results_staff(user)


class IsResultsStaff(BasePermission):
    """Admins and teachers, for reading too: figures about other pupils."""

    message = "Only school staff can see this."

    def has_permission(self, request, view):
        user = request.user
        return bool(user and user.is_authenticated and is_results_staff(user))


class IsResultsAdmin(BasePermission):
    """Whole-school and section admins."""

    message = "Admin access required."

    def has_permission(self, request, view):
        user = request.user
        return bool(user and user.is_authenticated and is_results_admin(user))
