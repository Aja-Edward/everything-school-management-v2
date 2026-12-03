"""
The report's attendance counts the registers the class actually took.

Kebi printed 57% for a Nursery 2 pupil marked present at all 83 registers
his class took: "School Opened" was every weekday of the whole term, twice
(146), including holidays, mid-term break, days with one register only and
the days after the report was printed. Late counted as absent.
"""
from datetime import date
from unittest import mock

from attendance.models import Attendance

from .report_generation import PrimaryReportGenerator
from . import tests_section_ranking as ranking

PRINTED_ON = date(2026, 12, 3)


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

    def mark(self, name, day, session, status="P"):
        pupil = self.pupils[name]
        Attendance.objects.create(
            tenant=self.tenant, student=pupil, section=pupil.section,
            date=day, session=session, status=status)

    def register(self, day, session, **statuses):
        """The Gold section's register: Ade and Bisi, present unless given."""
        for name in ("ade", "bisi"):
            self.mark(name, day, session, statuses.get(name, "P"))

    def attendance(self, name, manual_opened=0, manual_present=0):
        a = self.generator.resolve_attendance(
            self.pupils[name], self.first_term, manual_opened, manual_present)
        return a["times_opened"], a["times_present"], a["times_absent"]

    def test_present_at_every_register_taken_is_100_percent(self):
        # Mon 7 Sep: both registers. Tue 8 Sep: morning only.
        # Wed 9 - Fri 11 Sep: none (a holiday, or never taken).
        self.register(date(2026, 9, 7), "morning")
        self.register(date(2026, 9, 7), "afternoon")
        self.register(date(2026, 9, 8), "morning")

        # Not the 2 x weekdays of the whole term (146 here).
        self.assertEqual(self.attendance("ade"), (3, 3, 0))

    def test_late_is_present_and_absent_is_not(self):
        self.register(date(2026, 9, 7), "morning", ade="L")
        self.register(date(2026, 9, 7), "afternoon", ade="A")
        self.register(date(2026, 9, 8), "morning", ade="E")

        self.assertEqual(self.attendance("ade"), (3, 1, 2))

    def test_registers_after_the_report_is_printed_do_not_count(self):
        self.register(date(2026, 12, 2), "morning")
        self.register(date(2026, 12, 10), "morning")  # after 3 December

        self.assertEqual(self.attendance("ade"), (1, 1, 0))

    def test_registers_before_a_pupil_joined_do_not_count(self):
        # Ade alone at the first two registers; Bisi joins on 8 Sep.
        self.mark("ade", date(2026, 9, 7), "morning")
        self.mark("ade", date(2026, 9, 7), "afternoon")
        self.register(date(2026, 9, 8), "morning")

        self.assertEqual(self.attendance("bisi"), (1, 1, 0))
        self.assertEqual(self.attendance("ade"), (3, 3, 0))

    def test_another_section_counts_only_while_the_pupil_was_in_it(self):
        # Ade was also on Silver's register for one day before settling in
        # Gold; Silver kept taking registers all term.
        silver = self.pupils["dayo"].section
        Attendance.objects.create(
            tenant=self.tenant, student=self.pupils["ade"], section=silver,
            date=date(2026, 9, 7), session="morning", status="P")
        self.mark("dayo", date(2026, 9, 7), "morning")
        for day in (date(2026, 9, 21), date(2026, 9, 22)):
            self.mark("dayo", day, "morning")
            self.mark("dayo", day, "afternoon")
        self.register(date(2026, 9, 7), "morning")
        self.register(date(2026, 9, 8), "morning")

        # Gold's two registers; Silver's 7 Sep morning is the same session,
        # and its later registers are after Ade left.
        self.assertEqual(self.attendance("ade"), (2, 2, 0))

    def test_a_register_the_pupil_has_no_mark_in_counts_as_absent(self):
        # A gate-tracker school records only the children who tap in.
        self.register(date(2026, 9, 7), "morning")
        self.mark("bisi", date(2026, 9, 8), "morning")

        self.assertEqual(self.attendance("ade"), (2, 1, 1))

    def test_absent_at_every_register_uses_the_register_not_typed_figures(self):
        self.register(date(2026, 9, 7), "morning", ade="A")

        self.assertEqual(self.attendance("ade", manual_opened=60, manual_present=55), (1, 0, 1))

    def test_no_register_at_all_uses_the_typed_figures(self):
        self.assertEqual(self.attendance("chidi", manual_opened=60, manual_present=55), (60, 55, 5))
