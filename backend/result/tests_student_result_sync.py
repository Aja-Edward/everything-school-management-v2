"""
StudentResult copies follow bulk approve, publish and return-to-draft.

The parent page shows a pupil's PUBLISHED StudentResult copies. Bulk approve
and publish changed results with one UPDATE that never touched the copies,
so results published in bulk never reached families; returning results to
draft left their copies showing.
"""
from decimal import Decimal
from io import StringIO

from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.db.models import QuerySet

from .models import PrimaryResult, StudentResult
from . import tests_section_ranking as ranking

User = get_user_model()


class StudentResultSyncTest(ranking.SectionRankingTest):
    # Only the fixture is shared; SectionRankingTest's own tests run there.
    test_whole_class_by_default = None
    test_within_section_when_switched_on = None
    test_subject_position_and_highest_lowest_follow_the_section = None
    test_published_term_keeps_its_positions_when_the_switch_changes = None
    test_printed_report_counts_the_section = None
    test_school_switches_it_on_from_settings = None

    def setUp(self):
        super().setUp()
        self.admin = User.objects.create_user(
            username="sync_admin", email="admin@rank.example.com", role="admin",
            password=None, is_active=True, tenant=self.tenant)
        for name, pupil in self.pupils.items():
            r = PrimaryResult.objects.create(
                tenant=self.tenant, student=pupil, subject=self.maths,
                exam_session=self.first_term, grading_system=self.grading, status="DRAFT")
            # save() totals component scores; there are none, so set it directly.
            PrimaryResult.objects.filter(pk=r.pk).update(total_score=Decimal(self.scores[name]))
        self.results = PrimaryResult.objects.filter(tenant=self.tenant)

    def copies(self):
        return dict(StudentResult.objects.filter(tenant=self.tenant).values_list(
            "student__user__first_name", "status"))

    def test_bulk_approve_and_publish_reach_the_copies(self):
        self.assertEqual(self.copies(), {})

        PrimaryResult.bulk_approve(self.results, self.admin)
        self.assertEqual(set(self.copies().values()), {"APPROVED"})
        self.assertEqual(len(self.copies()), 5)

        PrimaryResult.bulk_publish(self.results, self.admin)
        self.assertEqual(set(self.copies().values()), {"PUBLISHED"})
        ade = StudentResult.objects.get(student=self.pupils["ade"])
        self.assertEqual(ade.total_score, Decimal(90))

    def test_return_to_draft_removes_the_copies(self):
        PrimaryResult.bulk_approve(self.results, self.admin)
        PrimaryResult.bulk_publish(self.results, self.admin)

        PrimaryResult.bulk_unpublish(self.results.filter(student=self.pupils["ade"]), self.admin)

        self.assertNotIn("Ade", self.copies())
        self.assertEqual(len(self.copies()), 4)

    def test_saving_a_result_as_draft_removes_its_copy(self):
        PrimaryResult.bulk_approve(self.results, self.admin)
        r = self.results.get(student=self.pupils["bisi"])

        r.status = "DRAFT"
        r.save()

        self.assertNotIn("Bisi", self.copies())

    def test_score_changes_by_update_refresh_the_copy(self):
        PrimaryResult.bulk_approve(self.results, self.admin)

        self.results.filter(student=self.pupils["chidi"]).update(total_score=Decimal(75))

        self.assertEqual(StudentResult.objects.get(student=self.pupils["chidi"]).total_score, Decimal(75))

    def test_command_repairs_copies_missed_before(self):
        # As the old bulk updates left them: Ade published with no copy, Bisi
        # published with a copy still APPROVED, Ebun sent back to draft with
        # a copy still PUBLISHED.
        PrimaryResult.bulk_approve(self.results, self.admin)
        PrimaryResult.bulk_publish(self.results, self.admin)
        StudentResult.objects.filter(student=self.pupils["ade"]).delete()
        StudentResult.objects.filter(student=self.pupils["bisi"]).update(status="APPROVED")
        old_update = QuerySet.update  # the plain UPDATE, without the sync
        old_update(self.results.filter(student=self.pupils["ebun"]), status="DRAFT")

        out = StringIO()
        call_command("sync_student_results", "--tenant", self.tenant.slug, stdout=out)
        self.assertIn("Rank School", out.getvalue())
        self.assertNotIn("Ade", self.copies())  # the dry run changed nothing

        call_command("sync_student_results", "--tenant", self.tenant.slug, "--apply", stdout=StringIO())

        self.assertEqual(self.copies(), {
            "Ade": "PUBLISHED", "Bisi": "PUBLISHED", "Chidi": "PUBLISHED", "Dayo": "PUBLISHED"})
