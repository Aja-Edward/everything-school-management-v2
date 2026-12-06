"""
The attendance rate on the parent and pupil dashboards is the report card's.

A KEBI parent whose daughter missed no school day saw 76.8%: the dashboards
divided Present marks by every register row the pupil ever had (every term,
morning and afternoon), so Late, and an earlier term's absences, counted
against her; the parent dashboard compared the status with "present", which
the register never stores ("P"). Now both show this term's Times Present over
Times School Opened, counted as the report counts them.
"""
from datetime import date
from unittest import mock

from rest_framework.test import APIClient

from attendance.models import Attendance
from parent.models import ParentProfile, ParentStudentRelationship
from result import tests_section_ranking as ranking

# Term starts Mon 7 Sep 2026; today is Fri 18 Sep: 10 weekdays.
TODAY = date(2026, 9, 18)
WEEKDAYS = [date(2026, 9, d) for d in (7, 8, 9, 10, 11, 14, 15, 16, 17, 18)]


class DashboardAttendanceRateTest(ranking.SectionRankingTest):
    # Only the fixture is shared; SectionRankingTest's own tests run there.
    test_whole_class_by_default = None
    test_within_section_when_switched_on = None
    test_subject_position_and_highest_lowest_follow_the_section = None
    test_published_term_keeps_its_positions_when_the_switch_changes = None
    test_printed_report_counts_the_section = None
    test_school_switches_it_on_from_settings = None

    def setUp(self):
        super().setUp()
        for target in ("result.report_generation.timezone.localdate",
                       "attendance.term_rate.timezone.localdate"):
            patcher = mock.patch(target, return_value=TODAY)
            patcher.start()
            self.addCleanup(patcher.stop)
        term = self.first_term.term
        term.is_current = True
        term.save()
        self.ade = self.pupils["ade"]

        parent_user = ranking.User.objects.create_user(
            username="rank_parent", email="parent@rank.example.com", first_name="Mum",
            last_name="Test", role="parent", password=None, is_active=True, tenant=self.tenant)
        parent = ParentProfile.objects.create(tenant=self.tenant, user=parent_user)
        ParentStudentRelationship.objects.create(
            tenant=self.tenant, parent=parent, student=self.ade, relationship="Mother")
        self.parent_user = parent_user
        self.client = APIClient()

    def mark(self, day, session, status, pupil=None):
        pupil = pupil or self.ade
        Attendance.objects.create(
            tenant=self.tenant, student=pupil, section=pupil.section,
            date=day, session=session, status=status)

    def a_full_term_with_late_mornings_and_a_missed_register(self):
        """Never missed a day, but the dashboards used to say otherwise."""
        for day in WEEKDAYS:
            if day == date(2026, 9, 9):
                # The class took no morning register that day.
                self.mark(day, "afternoon", "P")
                continue
            # Late on Mondays: still in school.
            self.mark(day, "morning", "L" if day.weekday() == 0 else "P")
            self.mark(day, "afternoon", "P")
        # Last session's absences don't belong to this term.
        for d in (1, 2, 3):
            self.mark(date(2026, 7, d), "morning", "A")

    def parent_dashboard(self):
        self.client.force_authenticate(self.parent_user)
        response = self.client.get(
            "/api/parents/dashboard/", HTTP_X_TENANT_SLUG=self.tenant.slug, HTTP_HOST="localhost")
        self.assertEqual(response.status_code, 200, response.content)
        (child,) = response.json()["dashboard"]
        return child

    def test_parent_sees_the_report_cards_figure_for_this_term(self):
        self.a_full_term_with_late_mornings_and_a_missed_register()

        child = self.parent_dashboard()

        # 10 school days x 2 registers, all present.
        self.assertEqual(
            (child["times_present"], child["times_opened"], child["attendance_percentage"]),
            (20, 20, 100.0))

    def test_a_missed_morning_counts_against_the_rate(self):
        self.a_full_term_with_late_mornings_and_a_missed_register()
        Attendance.objects.filter(
            student=self.ade, date=date(2026, 9, 17), session="morning").update(status="A")

        child = self.parent_dashboard()

        # Absent that morning: neither register of the day counts.
        self.assertEqual(
            (child["times_present"], child["times_opened"], child["attendance_percentage"]),
            (18, 20, 90.0))

    def test_no_register_this_term_is_no_rate_not_zero(self):
        self.mark(date(2026, 7, 1), "morning", "P")

        child = self.parent_dashboard()

        self.assertIsNone(child["attendance_percentage"])

    def term_rate(self, user, student=None):
        self.client.force_authenticate(user)
        query = f"?student={student.id}" if student else ""
        return self.client.get(
            f"/api/attendance/attendance/term-rate/{query}",
            HTTP_X_TENANT_SLUG=self.tenant.slug, HTTP_HOST="localhost")

    def test_attendance_tab_shows_the_same_figure_to_the_pupil(self):
        self.a_full_term_with_late_mornings_and_a_missed_register()

        response = self.term_rate(self.ade.user)

        self.assertEqual(response.status_code, 200, response.content)
        body = response.json()
        self.assertEqual(
            (body["times_present"], body["times_opened"], body["percentage"]), (20, 20, 100.0))

    def test_a_pupil_cannot_read_another_pupils_rate(self):
        self.a_full_term_with_late_mornings_and_a_missed_register()
        self.mark(date(2026, 9, 7), "morning", "A", pupil=self.pupils["bisi"])

        response = self.term_rate(self.pupils["bisi"].user, student=self.ade)

        # The pupil always gets their own figure, whatever ?student says.
        self.assertEqual(response.json()["times_present"], 0)

    def test_parent_reads_their_childs_rate_and_not_anothers(self):
        self.a_full_term_with_late_mornings_and_a_missed_register()
        self.mark(date(2026, 9, 7), "morning", "P", pupil=self.pupils["bisi"])

        mine = self.term_rate(self.parent_user, student=self.ade)
        theirs = self.term_rate(self.parent_user, student=self.pupils["bisi"])

        self.assertEqual((mine.status_code, mine.json()["percentage"]), (200, 100.0))
        self.assertEqual(theirs.status_code, 404)

    def test_pupil_dashboard_shows_the_same_figure(self):
        self.a_full_term_with_late_mornings_and_a_missed_register()
        self.client.force_authenticate(self.ade.user)

        response = self.client.get(
            "/api/students/students/dashboard/",
            HTTP_X_TENANT_SLUG=self.tenant.slug, HTTP_HOST="localhost")

        self.assertEqual(response.status_code, 200, response.content)
        attendance = response.json()["statistics"]["attendance"]
        self.assertEqual(
            (attendance["present"], attendance["total"], attendance["rate"]), (20, 20, 100.0))
