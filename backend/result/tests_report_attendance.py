"""
The report's attendance: school days from the calendar, presence from the
morning register or gate tap.

"Times School Opened" is the weekdays of the term so far, less the mid-term
break, public holidays and other holidays the school put on its calendar,
counted twice a day or once as the school chooses. A pupil came to school
on a day if the morning register (or the gate) says so; in a twice-a-day
school the afternoon counts too unless they left early.
"""
from datetime import date, datetime, time
from zoneinfo import ZoneInfo
from unittest import mock

from django.contrib.auth import get_user_model

from academics.closures import closure_type
from academics.models import AcademicCalendar
from attendance.models import Attendance, GateScan

from .report_generation import PrimaryReportGenerator
from . import tests_section_ranking as ranking

# Term starts Mon 7 Sep 2026. Printed on Fri 18 Sep: two weeks, 10 weekdays.
PRINTED_ON = date(2026, 9, 18)
LAGOS = ZoneInfo("Africa/Lagos")
WEEKDAYS = [date(2026, 9, d) for d in (7, 8, 9, 10, 11, 14, 15, 16, 17, 18)]


class ReportAttendanceTest(ranking.SectionRankingTest):
    # Only the fixture is shared; SectionRankingTest's own tests run there.
    test_whole_class_by_default = None
    test_within_section_when_switched_on = None
    test_subject_position_and_highest_lowest_follow_the_section = None
    test_published_term_keeps_its_positions_when_the_switch_changes = None
    test_printed_report_counts_the_section = None
    test_school_switches_it_on_from_settings = None

    def setUp(self):
        super().setUp()
        patcher = mock.patch("result.report_generation.timezone.localdate", return_value=PRINTED_ON)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.generator = PrimaryReportGenerator()

    def mark(self, name, day, session="morning", status="P", **fields):
        pupil = self.pupils[name]
        Attendance.objects.create(
            tenant=self.tenant, student=pupil, section=pupil.section,
            date=day, session=session, status=status, **fields)

    def every_day(self, name, morning="P", afternoon="P"):
        for day in WEEKDAYS:
            self.mark(name, day, "morning", morning)
            if afternoon:
                self.mark(name, day, "afternoon", afternoon)

    def close(self, kind, first, last=None, title="Closed"):
        term = self.first_term.term
        AcademicCalendar.objects.create(
            tenant=self.tenant, event_type=closure_type(self.tenant, kind),
            academic_session=term.academic_session, term=term,
            title=title, start_date=first, end_date=last)

    def once_a_day(self):
        self.settings.attendance_registers_per_day = 1
        self.settings.save()

    def attendance(self, name, manual_opened=0, manual_present=0):
        a = self.generator.resolve_attendance(
            self.pupils[name], self.first_term, manual_opened, manual_present)
        return a["times_opened"], a["times_present"], a["times_absent"]

    # ── Times school opened ──────────────────────────────────────────────────

    def test_twice_a_day_by_default_present_every_day_is_100_percent(self):
        self.every_day("ade")

        # 10 weekdays x 2, up to the day the report is printed.
        self.assertEqual(self.attendance("ade"), (20, 20, 0))

    def test_once_a_day_when_the_school_says_so(self):
        self.once_a_day()
        self.every_day("ade")

        self.assertEqual(self.attendance("ade"), (10, 10, 0))

    def test_holidays_on_the_calendar_are_not_school_days(self):
        self.close("mid_term_break", date(2026, 9, 14), date(2026, 9, 15), "Mid-term break")
        self.close("public_holiday", date(2026, 9, 18), title="Public holiday")
        self.close("holiday", date(2026, 9, 12), date(2026, 9, 13), "Weekend trip")  # no weekdays
        self.every_day("ade")

        # 10 weekdays less 14, 15 and 18 Sep: 7 days, 14 registers.
        self.assertEqual(self.attendance("ade"), (14, 14, 0))

    def test_other_calendar_events_are_not_holidays(self):
        sports = closure_type(self.tenant, "holiday")
        sports.code, sports.name = "sports_day", "Sports day"
        sports.save()
        term = self.first_term.term
        AcademicCalendar.objects.create(
            tenant=self.tenant, event_type=sports, academic_session=term.academic_session,
            term=term, title="Inter-house sports", start_date=date(2026, 9, 11))
        self.every_day("ade")

        self.assertEqual(self.attendance("ade"), (20, 20, 0))

    def test_another_schools_holidays_are_not_taken_off(self):
        other = ranking.Tenant.objects.create(
            name="Other School", slug="other-school", status="active",
            is_active=True, owner_email="other@example.com")
        AcademicCalendar.objects.create(
            tenant=other, event_type=closure_type(other, "mid_term_break"),
            academic_session=self.first_term.term.academic_session,
            title="Their break", start_date=date(2026, 9, 7), end_date=date(2026, 9, 18))
        self.every_day("ade")

        self.assertEqual(self.attendance("ade"), (20, 20, 0))

    def test_a_pupil_admitted_mid_term_counts_from_admission(self):
        pupil = self.pupils["ade"]
        pupil.admission_date = date(2026, 9, 14)
        pupil.save()
        for day in WEEKDAYS[5:]:
            self.mark("ade", day)

        self.assertEqual(self.attendance("ade"), (10, 10, 0))

    # ── Present: the morning decides ─────────────────────────────────────────

    def test_late_in_the_morning_is_present(self):
        self.once_a_day()
        self.every_day("ade", morning="L", afternoon=None)

        self.assertEqual(self.attendance("ade"), (10, 10, 0))

    def test_absent_in_the_morning_is_absent_whatever_the_afternoon_says(self):
        self.once_a_day()
        self.every_day("ade")
        Attendance.objects.filter(student=self.pupils["ade"], date=date(2026, 9, 7),
                                  session="morning").update(status="A")
        Attendance.objects.filter(student=self.pupils["ade"], date=date(2026, 9, 8),
                                  session="morning").update(status="E")

        self.assertEqual(self.attendance("ade"), (10, 8, 2))

    def test_a_day_with_no_morning_mark_is_absent(self):
        # A gate school records only the children who tap in.
        for day in WEEKDAYS[:6]:
            self.mark("ade", day, time_in=time(7, 30))

        # 6 mornings in, each counted twice (no early leaving): 12 of 20.
        self.assertEqual(self.attendance("ade"), (20, 12, 8))

    def test_afternoon_counts_when_the_class_took_no_morning_register(self):
        # Mon 7 and Tue 8 Sep: Gold took only an afternoon register.
        for day in WEEKDAYS[:2]:
            self.mark("ade", day, "afternoon")
            self.mark("bisi", day, "afternoon")
        for day in WEEKDAYS[2:]:
            self.mark("ade", day)
            self.mark("ade", day, "afternoon")

        self.assertEqual(self.attendance("ade"), (20, 20, 0))

    def test_afternoon_does_not_count_when_the_morning_register_was_taken(self):
        # Gold took the morning register on 7 Sep without Ade (gate school),
        # and he was marked in the afternoon only.
        self.mark("bisi", WEEKDAYS[0])
        self.mark("ade", WEEKDAYS[0], "afternoon")

        self.assertEqual(self.attendance("ade"), (20, 0, 20))

    # ── The afternoon: who left early ────────────────────────────────────────

    def test_absent_in_the_afternoon_means_left_early(self):
        self.every_day("ade")
        Attendance.objects.filter(student=self.pupils["ade"], date=date(2026, 9, 9),
                                  session="afternoon").update(status="A")

        a = self.generator.resolve_attendance(self.pupils["ade"], self.first_term, 0, 0)
        self.assertEqual((a["times_present_in"], a["times_present_out"]), (10, 9))
        self.assertEqual(self.attendance("ade"), (20, 19, 1))

    def test_no_afternoon_register_means_stayed_the_day(self):
        self.every_day("ade", afternoon=None)

        self.assertEqual(self.attendance("ade"), (20, 20, 0))

    def tap(self, name, day, direction, hour, minute=0):
        pupil = self.pupils[name]
        when = datetime.combine(day, time(hour, minute), tzinfo=LAGOS)
        session = "morning" if hour < 12 else "afternoon"
        row, _ = Attendance.objects.get_or_create(
            tenant=self.tenant, student=pupil, section=pupil.section, date=day,
            session=session, defaults={"status": "P"})
        GateScan.objects.create(
            tenant=self.tenant, student=pupil, uid="TAG1", direction=direction,
            scanned_at=when, attendance=row)

    def test_tapping_out_at_the_gate_before_dismissal_is_leaving_early(self):
        # Default dismissal: 2pm, Lagos time.
        for day in WEEKDAYS:
            self.tap("ade", day, "in", 7, 30)
        self.tap("ade", date(2026, 9, 10), "out", 11)      # left at 11am
        self.tap("ade", date(2026, 9, 11), "out", 13)      # left at 1pm
        self.tap("ade", date(2026, 9, 14), "out", 14, 30)  # after dismissal
        self.tap("ade", date(2026, 9, 15), "out", 10)      # out at 10am...
        self.tap("ade", date(2026, 9, 15), "in", 10, 40)   # ...and back

        self.assertEqual(self.attendance("ade"), (20, 18, 2))

    def test_the_registers_default_time_out_is_not_leaving_early(self):
        # The teacher's register page saves 12:30 as every morning's time out
        # and 15:00 as the afternoon's. Saad lost 33 afternoons to it.
        for day in WEEKDAYS:
            self.mark("ade", day, "morning", time_in=time(7, 20), time_out=time(12, 30))
        for day in WEEKDAYS[:6]:
            self.mark("ade", day, "afternoon", time_in=time(13, 0), time_out=time(15, 0))

        self.assertEqual(self.attendance("ade"), (20, 20, 0))

    def test_once_a_day_ignores_the_afternoon(self):
        self.once_a_day()
        self.every_day("ade", afternoon="A")

        self.assertEqual(self.attendance("ade"), (10, 10, 0))

    # ── Typed figures ────────────────────────────────────────────────────────

    def test_a_pupil_never_marked_in_a_class_that_takes_registers_is_absent(self):
        self.every_day("ade")

        self.assertEqual(self.attendance("bisi", manual_opened=60, manual_present=55), (20, 0, 20))

    def test_a_class_that_never_takes_registers_uses_the_typed_figures(self):
        self.assertEqual(self.attendance("dayo", manual_opened=60, manual_present=55), (60, 55, 5))
        self.assertEqual(self.attendance("dayo"), (0, 0, 0))


class SchoolClosureApiTest(ranking.SectionRankingTest):
    test_whole_class_by_default = None
    test_within_section_when_switched_on = None
    test_subject_position_and_highest_lowest_follow_the_section = None
    test_published_term_keeps_its_positions_when_the_switch_changes = None
    test_printed_report_counts_the_section = None
    test_school_switches_it_on_from_settings = None

    URL = "/api/academics/closures/"

    def user(self, role, is_staff):
        return get_user_model().objects.create_user(
            username=f"closure_{role}", email=f"{role}@rank.example.com", password=None,
            role=role, is_staff=is_staff, is_active=True, tenant=self.tenant)

    def post(self, user, **data):
        self.client.force_authenticate(user)
        payload = {"kind": "mid_term_break", "title": "Mid-term break",
                   "term": self.first_term.term_id,
                   "start_date": "2026-10-26", "end_date": "2026-10-30", **data}
        return self.client.post(self.URL, payload, format="json", HTTP_X_TENANT_SLUG=self.tenant.slug)

    def test_admin_adds_a_holiday_to_a_term(self):
        response = self.post(self.user("admin", True))

        self.assertEqual(response.status_code, 201, response.data)
        self.assertEqual(response.data["kind_name"], "Mid-term break")
        event = AcademicCalendar.objects.get(pk=response.data["id"])
        self.assertEqual((event.tenant, event.event_type.code, event.academic_session_id),
                         (self.tenant, "mid_term_break", self.first_term.term.academic_session_id))

        listed = self.client.get(self.URL, {"term": self.first_term.term_id},
                                 HTTP_X_TENANT_SLUG=self.tenant.slug)
        self.assertEqual([c["id"] for c in listed.data], [event.id])

    def test_one_day_holiday_needs_no_last_day(self):
        response = self.post(self.user("admin", True), kind="public_holiday",
                             start_date="2026-10-01", end_date=None)

        self.assertEqual(response.status_code, 201, response.data)
        self.assertEqual(response.data["end_date"], "2026-10-01")

    def test_days_outside_the_term_are_refused(self):
        response = self.post(self.user("admin", True), start_date="2026-12-20", end_date="2026-12-24")

        self.assertEqual(response.status_code, 400)

    def test_a_teacher_cannot_add_one(self):
        response = self.post(self.user("teacher", False))

        self.assertEqual(response.status_code, 403)
