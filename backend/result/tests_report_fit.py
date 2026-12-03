"""
Term reports fill one A4 page whatever the number of subjects.

God's Treasure's 9-subject Primary report left the bottom third of the page
blank, while Kebi's 12 subjects filled it. A long SSS list ran onto a second
page.
"""
import unittest

from django.template.loader import render_to_string
from django.test import SimpleTestCase

try:
    from weasyprint import HTML

    from . import report_fit
except (ImportError, OSError):  # WeasyPrint needs system libraries
    HTML = None

NAMES = ["Basic Science & Tech", "Christian Religious Studies", "Cultural & Creative Arts",
         "English Studies", "Mathematics", "Nigerian History", "Physical and Health Education",
         "Social & Citizenship Studies", "Writing", "Verbal Reasoning", "Quantitative Reasoning",
         "French", "Yoruba", "Computer Studies"]


def report(template, subjects):
    ca = [{"short_name": s, "max": m, "score": m * 0.8}
          for s, m in [("TES", 15), ("THA", 5), ("CW", 5), ("QUI", 5), ("PRO", 5), ("NC", 5)]]
    context = {
        "school": {"name": "God's Treasure Schools", "address": "Jikwoyi III, Abuja FCT",
                   "motto": "Knowledge At Its Spring"},
        "student": {"name": "Raphael Dijeh", "admission_number": "369", "class": "Primary 1",
                    "section": "Light", "age": 4},
        "term": {"name": "First Term", "session": "2026/2027"},
        "subjects": [
            {"name": NAMES[i % len(NAMES)], "visible_ca_components": ca,
             "visible_exam_components": [{"short_name": "EXA", "max": 60, "score": 52}],
             "ca_total": 36, "total": 88, "class_max": 96, "class_min": 40,
             "position": f"{i + 1}th", "grade": "A+", "remark": "Distinction"}
            for i in range(subjects)
        ],
        "summary": {"total_subjects": subjects, "total_score": 812, "average": 90.2,
                    "grade": "A+", "position": "4th", "total_students": 29},
        "grade_scale": [{"grade": g, "min": lo, "max": hi, "remark": r} for g, lo, hi, r in
                        [("A+", 80, 100, "Distinction"), ("A", 70, 79, "Excellent"),
                         ("B", 60, 69, "V.Good"), ("C", 50, 59, "Merit"), ("F", 0, 49, "Fail")]],
        "has_affective_domain": True, "has_psychomotor_skills": True,
        "trait_rating_scale": [5, 4, 3, 2, 1],
        "affective_domain": [{"name": t, "value": 3} for t in
                             ["Attentiveness", "Honesty", "Neatness", "Politeness",
                              "Punctuality", "Obedience", "Relationship with others"]],
        "psychomotor_skills": [{"name": t, "value": 3} for t in
                               ["Drawing", "Handwriting", "Speech Fluency", "Sports"]],
        "attendance": {"times_opened": 128, "times_present": 96, "times_present_in": 48,
                       "times_present_out": 48, "times_absent": 32},
        "remarks": {"class_teacher": "A brilliant pupil.", "head_teacher": "Keep it up."},
        "signatures": {"class_teacher": {}, "head_teacher": {}},
        "next_term_begins": "January 04, 2027", "generated_date": "December 03, 2026",
    }
    return render_to_string(f"results/{template}.html", context)


@unittest.skipIf(HTML is None, "WeasyPrint is not installed")
class ReportFillsThePageTest(SimpleTestCase):
    def test_a_short_report_is_spread_to_the_bottom_of_the_page(self):
        html = report("primary_term_report", 9)
        self.assertGreater(report_fit._measure(HTML(string=html).render())[1], 300)

        pages, spare = report_fit._measure(report_fit.fit(html))

        self.assertEqual(pages, 1)
        self.assertLess(spare, 40)

    def test_a_long_report_is_tightened_onto_one_page(self):
        html = report("senior_secondary_term_report", 26)
        self.assertEqual(report_fit._measure(HTML(string=html).render())[0], 2)

        self.assertEqual(report_fit._measure(report_fit.fit(html))[0], 1)

    def test_a_report_that_already_fills_the_page_is_left_alone(self):
        html = report("senior_secondary_term_report", 24)
        natural = report_fit._measure(HTML(string=html).render())
        self.assertEqual(natural[0], 1)
        self.assertLess(natural[1], report_fit.MIN_SPARE)

        fitted = report_fit.fit(html)

        self.assertEqual(report_fit._measure(fitted), natural)

    def test_other_reports_are_drawn_as_they_are(self):
        html = "<html><head></head><body><p class='footer'>Session report</p></body></html>"

        self.assertEqual(len(report_fit.fit(html).pages), 1)
