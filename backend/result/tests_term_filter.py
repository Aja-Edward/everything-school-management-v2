"""
A pupil's result page asks for one term with ?term=<id>&academic_session=<id>.

Those names were not in the filterset, so DjangoFilterBackend ignored them:
the pupil was sent every term's results and report cards, and the PDF button
used the first report returned, not the term they picked.
"""
from .models import PrimaryResult, PrimaryTermReport
from . import tests_section_ranking as ranking


class TermFilterTest(ranking.SectionRankingTest):
    # The fixture's own tests run in tests_section_ranking.
    test_whole_class_by_default = None
    test_within_section_when_switched_on = None
    test_subject_position_and_highest_lowest_follow_the_section = None
    test_published_term_keeps_its_positions_when_the_switch_changes = None
    test_printed_report_counts_the_section = None
    test_school_switches_it_on_from_settings = None

    def setUp(self):
        super().setUp()
        self.ade = self.pupils["ade"]
        for es in self.terms:
            PrimaryTermReport.objects.create(
                tenant=self.tenant, student=self.ade, exam_session=es, status="PUBLISHED")
            PrimaryResult.objects.create(
                tenant=self.tenant, student=self.ade, subject=self.maths, exam_session=es,
                grading_system=self.grading, status="PUBLISHED")
        self.client.force_authenticate(user=self.ade.user)
        self.headers = dict(HTTP_X_TENANT_SLUG=self.tenant.slug)

    def sessions(self, url, **params):
        r = self.client.get(url, {"student": self.ade.pk, **params}, **self.headers)
        self.assertEqual(r.status_code, 200, r.content[:300])
        rows = r.json()["results"]
        return sorted(
            row["exam_session"]["id"] if isinstance(row["exam_session"], dict)
            else row["exam_session"]
            for row in rows)

    def test_term_and_session_pick_one_term(self):
        second = self.second_term
        both = sorted(es.pk for es in self.terms)
        for url in ("/api/results/primary/results/", "/api/results/primary/term-reports/"):
            with self.subTest(url=url):
                self.assertEqual(self.sessions(url), both)
                self.assertEqual(
                    self.sessions(url, term=second.term_id,
                                  academic_session=second.academic_session_id),
                    [second.pk])
                self.assertEqual(
                    self.sessions(url, academic_session=second.academic_session_id), both)
                # A term name, not an id, matches nothing rather than every term.
                self.assertEqual(self.sessions(url, term="First Term"), [])
