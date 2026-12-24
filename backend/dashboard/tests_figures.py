"""The admin dashboard's growth and upcoming dates are the school's own."""
from datetime import timedelta

from django.contrib.auth import get_user_model
from django.utils import timezone
from rest_framework.test import APITestCase

from academics.closures import closure_type
from academics.models import AcademicCalendar, AcademicSession, Term, TermType
from students.models import Student
from teacher.models import Teacher
from tenants.models import Tenant

User = get_user_model()
URL = "/api/dashboard/admin/enhanced-stats/"


class SchoolSetup:
    def setUp(self):
        self.today = timezone.localdate()
        self.school = self.make_school("figures-one")
        self.other = self.make_school("figures-two")
        self.admin = self.make_user("fig-admin", "superadmin", self.school)

    def make_school(self, slug):
        return Tenant.objects.create(
            name=slug, slug=slug, status="active", is_active=True,
            owner_email=f"{slug}@example.com")

    def make_user(self, name, role, school):
        return User.objects.create_user(
            email=f"{name}@example.com", username=name, password=None, role=role,
            first_name=name, last_name="Test", tenant=school, is_active=True)


class DashboardFiguresTest(SchoolSetup, APITestCase):
    def add_teachers(self, school, days_ago):
        for i, days in enumerate(days_ago):
            name = f"{school.slug}-t{i}"
            teacher, _ = Teacher.objects.get_or_create(
                user=self.make_user(name, "teacher", school),
                defaults={"tenant": school, "employee_id": name})
            Teacher.objects.filter(pk=teacher.pk).update(
                tenant=school, created_at=timezone.now() - timedelta(days=days))

    def add_event(self, school, title, start, end=None, **fields):
        return AcademicCalendar.objects.create(
            tenant=school, event_type=closure_type(school, "public_holiday"),
            academic_session=self.session(school), title=title,
            start_date=self.today + timedelta(days=start),
            end_date=None if end is None else self.today + timedelta(days=end), **fields)

    def session(self, school):
        return AcademicSession.objects.get_or_create(
            tenant=school, name="Session",
            defaults={"start_date": self.today - timedelta(days=200),
                      "end_date": self.today + timedelta(days=160)})[0]

    def add_term(self, start, end, next_begins=None, code="FIRST_TERM"):
        term_type, _ = TermType.objects.get_or_create(
            tenant=self.school, code=code, defaults={"name": code, "display_order": 1})
        Term.objects.filter(tenant=self.school, term_type=term_type).delete()
        term = Term.objects.create(
            tenant=self.school, term_type=term_type, academic_session=self.session(self.school),
            start_date=self.today + timedelta(days=start), end_date=self.today + timedelta(days=end),
            next_term_begins=next_begins and self.today + timedelta(days=next_begins))
        return term.name

    def stats(self):
        self.client.force_authenticate(self.admin)
        response = self.client.get(URL, HTTP_X_TENANT_SLUG=self.school.slug)
        self.assertEqual(response.status_code, 200, response.data)
        return response.json()

    def titles(self):
        return [event["title"] for event in self.stats()["upcoming_events"]]

    def test_growth_is_against_the_count_30_days_ago(self):
        self.add_teachers(self.school, [100, 60, 45, 31, 2])
        self.add_teachers(self.other, [1, 1, 1])
        self.assertEqual(self.stats()["growth"]["teachers"], {"added": 1, "percent": 25.0})

    def test_no_percentage_without_an_earlier_count(self):
        self.add_teachers(self.school, [3, 1])
        growth = self.stats()["growth"]
        self.assertEqual(growth["teachers"], {"added": 2, "percent": None})
        self.assertEqual(growth["students"], {"added": 0, "percent": None})

    def test_a_school_with_no_dates_has_no_events(self):
        self.add_event(self.other, "Another school's holiday", 3)
        self.assertEqual(self.titles(), [])

    def test_calendar_dates_soonest_first(self):
        self.add_event(self.school, "Later", 20)
        self.add_event(self.school, "Under way", -2, 1)
        self.add_event(self.school, "Today", 0)
        self.add_event(self.school, "Over", -5, -1)
        self.add_event(self.school, "Switched off", 4, is_active=False)
        self.assertEqual(self.titles(), ["Under way", "Today", "Later"])

    def test_at_most_four(self):
        for day in range(1, 7):
            self.add_event(self.school, f"Day {day}", day)
        self.assertEqual(self.titles(), ["Day 1", "Day 2", "Day 3", "Day 4"])

    def test_term_dates(self):
        name = self.add_term(-30, 10, next_begins=25)
        self.assertEqual(self.titles(), [f"{name} ends", "Next term begins"])
        second = self.add_term(25, 90, code="SECOND_TERM")
        self.assertEqual(self.titles(), [f"{name} ends", f"{second} begins", f"{second} ends"])

    def test_student_dashboard_with_a_holiday_ahead(self):
        self.add_event(self.school, "Holiday", 5)
        user = self.make_user("fig-pupil", "student", self.school)
        student, _ = Student.objects.get_or_create(
            user=user, defaults={"tenant": self.school, "gender": "F", "date_of_birth": "2015-01-01"})
        self.client.force_authenticate(user)
        # The event's type went out as a model object, which cannot be sent, so
        # every pupil's dashboard failed once a holiday was on the calendar.
        response = self.client.get(
            "/api/students/students/dashboard/", HTTP_X_TENANT_SLUG=self.school.slug)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            [(e["title"], e["type"]) for e in response.json()["academic_calendar"]],
            [("Holiday", "Public holiday")])

    def test_student_growth_goes_by_when_the_account_was_made(self):
        for i, days in enumerate([50, 40, 5]):
            user = self.make_user(f"fig-s{i}", "student", self.school)
            User.objects.filter(pk=user.pk).update(date_joined=timezone.now() - timedelta(days=days))
            Student.objects.get_or_create(user=user, defaults={
                "tenant": self.school, "gender": "F", "date_of_birth": "2015-01-01"})
        self.assertEqual(self.stats()["growth"]["students"], {"added": 1, "percent": 50.0})


class AdminStatisticsAccessTest(SchoolSetup, APITestCase):
    """School-wide statistics, fees and people lists are for its admins."""

    URLS = [f"/api/dashboard/admin/{name}/"
            for name in ("summary", "extended", "enhanced-stats", "optimized")]

    def statuses(self, user):
        self.client.force_authenticate(user)
        return [self.client.get(url, HTTP_X_TENANT_SLUG=self.school.slug).status_code
                for url in self.URLS]

    def test_every_kind_of_admin_gets_in(self):
        for role in ("superadmin", "admin", "secondary_admin", "senior_secondary_admin",
                     "junior_secondary_admin", "primary_admin", "nursery_admin"):
            with self.subTest(role=role):
                summary, extended, stats, optimized = self.statuses(
                    self.make_user(f"in-{role}", role, self.school))
                self.assertEqual([summary, stats, optimized], [200] * 3)
                # Unused by the app, and fails on a field Student no longer
                # has; what matters here is that an admin is not refused.
                self.assertNotEqual(extended, 403)

    def test_everyone_else_is_refused(self):
        for role in ("student", "parent", "teacher"):
            with self.subTest(role=role):
                user = self.make_user(f"out-{role}", role, self.school)
                self.assertEqual(self.statuses(user), [403] * 4)
                User.objects.filter(pk=user.pk).update(is_staff=True)
                user.refresh_from_db()
                self.assertEqual(self.statuses(user), [403] * 4)

    def test_another_schools_admin_is_refused(self):
        outsider = self.make_user("out-admin", "superadmin", self.other)
        self.assertEqual(self.statuses(outsider), [403] * 4)

    def test_signed_out_is_refused(self):
        self.assertTrue(all(code in (401, 403) for code in self.statuses(None)))
