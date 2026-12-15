"""
An admin opens a class and sees whether its register was taken.

School admins could not tell whether teachers had marked attendance without
opening pupils one by one. class-overview gives one class's term: each
pupil's counts, each school day's morning and afternoon registers with who
marked them, and the school days nobody marked.
"""
from datetime import date
from unittest import mock

from django.contrib.auth import get_user_model
from django.urls import reverse
from rest_framework.test import APITestCase

from academics.closures import closure_type
from academics.models import AcademicCalendar, AcademicSession, EducationLevel, Term, TermType
from attendance.models import Attendance
from classroom.models import Class, Classroom, Section, StudentEnrollment
from common.education_levels import expand_tokens
from students.models import Student
from teacher.models import Teacher
from tenants.models import Tenant, TenantSettings

User = get_user_model()

# Term starts Mon 7 Sep 2026; today is Fri 18 Sep: 10 weekdays, less a
# public holiday on Wed 16 Sep.
TODAY = date(2026, 9, 18)


class ClassAttendanceOverviewTest(APITestCase):
    def setUp(self):
        patcher = mock.patch("attendance.class_overview.timezone.localdate", return_value=TODAY)
        patcher.start()
        self.addCleanup(patcher.stop)

        self.school = Tenant.objects.create(
            name="Overview School", slug="overview-school", status="active",
            is_active=True, owner_email="overview@example.com",
        )
        levels = EducationLevel.objects.filter(tenant=self.school)
        nursery = levels.filter(level_type__in=expand_tokens(["NURSERY"])).first()
        primary = levels.filter(level_type__in=expand_tokens(["PRIMARY"])).first()

        session = AcademicSession.objects.create(
            tenant=self.school, name="2026/2027", start_date=date(2026, 9, 7),
            end_date=date(2027, 7, 23), is_current=True)
        term_type, _ = TermType.objects.get_or_create(
            tenant=self.school, code="FIRST_TERM",
            defaults={"name": "First Term", "display_order": 1})
        self.term = Term.objects.create(
            tenant=self.school, term_type=term_type, academic_session=session,
            start_date=date(2026, 9, 7), end_date=date(2026, 12, 16), is_current=True)
        AcademicCalendar.objects.create(
            tenant=self.school, event_type=closure_type(self.school, "public_holiday"),
            academic_session=session, term=self.term, title="Holiday",
            start_date=date(2026, 9, 16), end_date=date(2026, 9, 16))

        self.primary_room = self._classroom("Primary 1", "OP1", primary, session)
        self.nursery_room = self._classroom("Nursery 1", "ON1", nursery, session)
        self.ade = self._pupil("ade", self.primary_room)
        self.bola = self._pupil("bola", self.primary_room)

        self.teacher = Teacher.objects.create(
            tenant=self.school, user=self._user("mrs-okon", "teacher", first_name="Grace",
                                                last_name="Okon"),
            employee_id="T-1")
        self.school_admin = self._user("ov-admin", "admin", is_staff=True)
        self.nursery_admin = self._user("ov-nursery", "nursery_admin")

    def _classroom(self, name, code, level, session):
        grade = Class.objects.create(
            tenant=self.school, name=name, code=code, education_level=level,
            grade_number=1, order=1)
        section = Section.objects.create(tenant=self.school, class_grade=grade, name="Gold")
        return Classroom.objects.create(
            tenant=self.school, name=name, section=section,
            academic_session=session, term=self.term)

    def _user(self, name, role, **extra):
        names = {"first_name": name, "last_name": "User"}
        names.update({k: extra.pop(k) for k in ("first_name", "last_name") if k in extra})
        return User.objects.create_user(
            username=name, email=f"{name}@example.com", role=role, password=None,
            is_active=True, tenant=self.school, **names, **extra)

    def _pupil(self, name, room):
        pupil = Student.objects.create(
            user=self._user(name, "student"), gender="F", date_of_birth=date(2019, 5, 1),
            student_class=room.section.class_grade, section=room.section, tenant=self.school)
        # A signal may already have enrolled them from their section.
        StudentEnrollment.objects.get_or_create(
            student=pupil, classroom=room, defaults={"tenant": self.school})
        return pupil

    def _mark(self, pupil, day, session, status, teacher=None):
        Attendance.objects.create(
            tenant=self.school, student=pupil, section=pupil.section, date=day,
            session=session, status=status, teacher=teacher or self.teacher)

    def _get(self, user, room=None, **params):
        self.client.force_authenticate(user)
        return self.client.get(
            reverse("attendance-class-overview"),
            {"classroom": (room or self.primary_room).id, **params},
            HTTP_X_TENANT_SLUG=self.school.slug)

    def _twice_a_day(self, per_day=2):
        TenantSettings.objects.update_or_create(
            tenant=self.school, defaults={"attendance_registers_per_day": per_day})

    def test_per_pupil_counts_and_who_marked_each_register(self):
        self._twice_a_day()
        self._mark(self.ade, date(2026, 9, 7), "morning", "P")
        self._mark(self.ade, date(2026, 9, 7), "afternoon", "L")
        self._mark(self.bola, date(2026, 9, 7), "morning", "A")
        self._mark(self.bola, date(2026, 9, 8), "morning", "E")

        response = self._get(self.school_admin)

        self.assertEqual(response.status_code, 200, response.content)
        data = response.json()
        self.assertEqual(data["term"]["id"], self.term.id)
        self.assertEqual((data["start"], data["end"]), ("2026-09-07", "2026-09-18"))
        self.assertEqual(data["sessions"], ["morning", "afternoon"])
        self.assertTrue(data["has_registers"])

        pupils = {p["id"]: p for p in data["pupils"]}
        ade, bola = pupils[self.ade.id], pupils[self.bola.id]
        self.assertEqual((ade["present"], ade["late"], ade["marked"], ade["rate"]), (1, 1, 2, 100.0))
        self.assertEqual((bola["absent"], bola["excused"], bola["marked"], bola["rate"]), (1, 1, 2, 0.0))

        days = {d["date"]: d for d in data["days"]}
        monday = days["2026-09-07"]["sessions"]
        self.assertTrue(monday["morning"]["taken"])
        self.assertEqual(monday["morning"]["marked"], 2)
        self.assertEqual(monday["morning"]["marked_by"], ["Grace Okon"])
        self.assertTrue(monday["afternoon"]["taken"])
        self.assertFalse(days["2026-09-08"]["sessions"]["afternoon"]["taken"])
        self.assertFalse(days["2026-09-09"]["sessions"]["morning"]["taken"])

    def test_spots_school_days_never_marked_but_not_holidays_or_future_days(self):
        self._twice_a_day()
        self._mark(self.ade, date(2026, 9, 7), "morning", "P")
        self._mark(self.ade, date(2026, 9, 7), "afternoon", "P")
        self._mark(self.ade, date(2026, 9, 8), "morning", "P")

        data = self._get(self.school_admin).json()

        dates = [d["date"] for d in data["days"]]
        self.assertNotIn("2026-09-16", dates, "the public holiday is not a school day")
        self.assertNotIn("2026-09-21", dates, "days still to come are not missed")
        self.assertEqual(len(dates), 9)
        self.assertEqual(data["summary"]["school_days"], 9)
        self.assertEqual(data["summary"]["registers_expected"], 18)
        self.assertEqual(data["summary"]["registers_taken"], 3)
        self.assertEqual(data["summary"]["registers_missed"], 15)
        self.assertEqual(data["summary"]["days_never_marked"], 7)

    def test_once_a_day_school_has_only_the_morning_register(self):
        self._twice_a_day(per_day=1)
        self._mark(self.ade, date(2026, 9, 7), "morning", "P")

        data = self._get(self.school_admin).json()

        self.assertEqual(data["registers_per_day"], 1)
        self.assertEqual(data["sessions"], ["morning"])
        self.assertEqual(data["summary"]["registers_expected"], 9)

    def test_a_class_with_no_registers_says_so(self):
        """Schools that typed attendance on the report took no register at all."""
        data = self._get(self.school_admin).json()

        self.assertFalse(data["has_registers"])
        self.assertIsNone(data["summary"]["attendance_rate"])
        self.assertEqual(data["summary"]["registers_taken"], 0)
        self.assertTrue(all(p["rate"] is None for p in data["pupils"]))
        self.assertEqual(len(data["pupils"]), 2)

    def test_date_filter_narrows_the_range(self):
        self._mark(self.ade, date(2026, 9, 7), "morning", "A")
        self._mark(self.ade, date(2026, 9, 14), "morning", "P")

        data = self._get(self.school_admin, start="2026-09-14", end="2026-09-15").json()

        self.assertEqual([d["date"] for d in data["days"]], ["2026-09-14", "2026-09-15"])
        ade = next(p for p in data["pupils"] if p["id"] == self.ade.id)
        self.assertEqual((ade["present"], ade["absent"]), (1, 0))

    def test_another_term_by_id(self):
        other = Term.objects.create(
            tenant=self.school, term_type=TermType.objects.get_or_create(
                tenant=self.school, code="THIRD_TERM",
                defaults={"name": "Third Term", "display_order": 3})[0],
            academic_session=AcademicSession.objects.create(
                tenant=self.school, name="2025/2026", start_date=date(2025, 9, 8),
                end_date=date(2026, 7, 17)),
            start_date=date(2026, 4, 20), end_date=date(2026, 7, 17))
        self._mark(self.ade, date(2026, 5, 4), "morning", "P")

        data = self._get(self.school_admin, term=other.id).json()

        self.assertEqual(data["term"]["id"], other.id)
        self.assertEqual(data["end"], "2026-07-17")
        self.assertEqual(data["summary"]["registers_taken"], 1)
        self.assertIn(other.id, [t["id"] for t in data["terms"]])

    def test_a_section_admin_sees_their_own_sections_class_only(self):
        self.assertEqual(self._get(self.nursery_admin, room=self.nursery_room).status_code, 200)
        self.assertEqual(self._get(self.nursery_admin, room=self.primary_room).status_code, 403)

    def test_teachers_and_pupils_are_refused(self):
        self.assertEqual(self._get(self.teacher.user).status_code, 403)
        self.assertEqual(self._get(self.ade.user).status_code, 403)

    def test_another_schools_classroom_is_not_found(self):
        other = Tenant.objects.create(
            name="Other School", slug="other-overview", status="active",
            is_active=True, owner_email="other-overview@example.com")
        self.client.force_authenticate(self.school_admin)
        response = self.client.get(
            reverse("attendance-class-overview"), {"classroom": self.primary_room.id},
            HTTP_X_TENANT_SLUG=other.slug)
        self.assertIn(response.status_code, (403, 404))
