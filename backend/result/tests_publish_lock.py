"""
Approved scores and published report cards are locked for teachers until an
admin returns them to draft.

A teacher could rewrite or delete a published report card, and saving a whole
class's scores overwrote results parents had already seen.
"""
from .models import AssessmentComponent, ComponentScore, StudentResult, StudentTermResult
from .tests_results_access import LEVELS, STATUSES, ResultsAccessTest as Fixture
from academics.models import EducationLevel
from subject.models import Subject


class PublishLockTest(Fixture):
    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.subject2 = Subject.objects.create(tenant=cls.school, name="English", code="ENG")
        cls.results, cls.components = {}, {}
        for level, (_, _, Result, _) in LEVELS.items():
            cls.rooms[level].class_teacher = cls.teacher
            cls.rooms[level].save()
            cls.components[level] = AssessmentComponent.objects.filter(
                tenant=cls.school, education_level__level_type=level, is_active=True).first() \
                or AssessmentComponent.objects.create(
                    tenant=cls.school, name="Exam", code="LOCKEX", max_score=60,
                    education_level=EducationLevel.objects.filter(
                        tenant=cls.school, level_type=level).first())
            cls.results[level] = {}
            for status in STATUSES:
                result = Result.objects.create(
                    tenant=cls.school, student=cls.people[level][0], subject=cls.subject,
                    exam_session=cls.exams[status], grading_system=cls.grading,
                    term_report=cls.reports[level][status])
                Result.objects.filter(pk=result.pk).update(status=status)
                cls.results[level][status] = result

    def body(self, level, status, subject=None, score="7"):
        return {"student": self.people[level][0].pk, "subject": (subject or self.subject).pk,
                "exam_session": self.exams[status].pk, "grading_system": self.grading.pk,
                "scores": [{"component_id": self.components[level].pk, "score": score}]}

    def remark(self, level, report):
        return self.call(self.teacher.user, "post", "professional-assignment/update-remark/", {
            "term_report_id": str(report.pk), "education_level": level,
            "class_teacher_remark": "A pleasure to teach this term, and steadily improving in every subject."},
            "multipart").status_code

    def sign(self, level, report):
        return self.call(self.teacher.user, "post", "professional-assignment/apply-signature/", {
            "signature_url": "https://example.com/s.png", "education_level": level,
            "term_report_ids": f'["{report.pk}"]'}, "multipart").json()["updated_count"]

    def rate(self, path, report):
        return self.call(self.teacher.user, "post", f"{path}/term-reports/{report.pk}/trait-ratings/",
                         {"category": "AFFECTIVE", "ratings": []}).status_code

    def test_a_teacher_cannot_change_a_published_report_card(self):
        for level, (Report, _, _, path) in LEVELS.items():
            with self.subTest(level=level):
                report = self.reports[level]["PUBLISHED"]
                url = f"{path}/term-reports/{report.pk}/"
                for method in ("patch", "put", "delete"):
                    response = self.call(self.teacher.user, method, url, {"times_present": 3})
                    self.assertEqual(response.status_code, 403)
                    self.assertIn("return it to draft", response.json()["detail"])
                self.assertEqual(self.remark(level, report), 403)
                self.assertEqual(self.sign(level, report), 0)
                self.assertEqual(self.rate(path, report), 403)
                self.assertTrue(Report.objects.filter(pk=report.pk).exists())
                self.assertEqual(self.call(self.teacher.user, "get", url).status_code, 200)

    def test_a_report_card_not_yet_published_still_takes_remarks(self):
        for level, (*_, path) in LEVELS.items():
            for status in ("DRAFT", "APPROVED"):
                with self.subTest(level=level, status=status):
                    report = self.reports[level][status]
                    self.assertEqual(self.remark(level, report), 200)
                    self.assertEqual(self.sign(level, report), 1)
                    self.assertNotEqual(self.rate(path, report), 403)

    def test_a_teacher_cannot_change_approved_scores_by_any_route(self):
        user = self.teacher.user
        for level, (_, _, Result, path) in LEVELS.items():
            with self.subTest(level=level):
                result = self.results[level]["APPROVED"]
                url = f"{path}/results/{result.pk}/"
                body = self.body(level, "APPROVED")
                for method, where, data in (
                    ("patch", url, body), ("delete", url, None),
                    ("post", f"{url}component-scores/", {"scores": body["scores"]}),
                    ("post", f"{path}/results/bulk-record-scores/", {"results": [body]}),
                ):
                    response = self.call(user, method, where, data)
                    self.assertEqual(response.status_code, 403, where)
                    self.assertIn("approved", response.json()["detail"])
                self.call(user, "post", f"{path}/results/bulk-delete/", {"result_ids": [str(result.pk)]})
                self.assertTrue(Result.objects.filter(pk=result.pk).exists())
                self.assertFalse(ComponentScore.objects.filter(score=7).exists())
                # A subject nobody has recorded yet can still be added.
                self.assertEqual(self.call(user, "post", f"{path}/results/bulk-record-scores/", {
                    "results": [self.body(level, "APPROVED", self.subject2, "8")]}).status_code, 200)
                # The admin corrects it, or hands it back.
                self.assertEqual(self.call(self.admin, "post", f"{path}/results/bulk-record-scores/", {
                    "results": [self.body(level, "APPROVED", score="9")]}).status_code, 200)
                self.assertEqual(self.call(self.admin, "post", f"{url}unpublish/").status_code, 200)
                self.assertEqual(self.call(user, "post", f"{path}/results/bulk-record-scores/", {
                    "results": [self.body(level, "APPROVED", score="6")]}).status_code, 200)

    def test_nursery_development_details_save_after_the_mark_is_approved(self):
        """The Nursery form saves both; only the mark is locked by approval."""
        details = {"health": "Very Good", "height_beginning": 98, "weight_end": "16.5"}
        for status, expected in (("APPROVED", 200), ("PUBLISHED", 403)):
            with self.subTest(status=status):
                mark = self.results["NURSERY"][status]
                report = self.reports["NURSERY"][status]
                self.assertEqual(self.call(self.teacher.user, "patch", f"nursery/results/{mark.pk}/", {
                    "mark_obtained": 50}).status_code, 403)
                response = self.call(
                    self.teacher.user, "patch", f"nursery/term-reports/{report.pk}/", details)
                self.assertEqual(response.status_code, expected, response.content)
                report.refresh_from_db()
                self.assertEqual(report.health == "Very Good", expected == 200)

    def test_families_see_published_results_exactly_as_before(self):
        """The locks stop changes only: opening a report card is untouched."""
        for level, (*_, path) in LEVELS.items():
            report = self.reports[level]["PUBLISHED"]
            for user in self.people[level][1:]:
                with self.subTest(level=level, role=user.role):
                    self.assertTrue(self.opens(user, level, report))
                    for kind in ("results", "term-reports"):
                        rows = self.call(user, "get", f"{path}/{kind}/").json()
                        rows = rows["results"] if isinstance(rows, dict) else rows
                        self.assertEqual([r["status"] for r in rows], ["PUBLISHED"])

    def test_a_teacher_cannot_change_published_scores_by_any_route(self):
        user = self.teacher.user
        for level, (_, _, Result, path) in LEVELS.items():
            with self.subTest(level=level):
                result = self.results[level]["PUBLISHED"]
                url = f"{path}/results/{result.pk}/"
                body = self.body(level, "PUBLISHED")
                new = self.body(level, "PUBLISHED", self.subject2)
                for method, where, data, expected in (
                    ("patch", url, body, 403), ("delete", url, None, 403),
                    ("post", f"{url}component-scores/", {"scores": body["scores"]}, 403),
                    ("post", f"{path}/results/bulk-record-scores/", {"results": [body]}, 403),
                    # Nor add a subject to a report card that is out.
                    ("post", f"{path}/results/", new, 403),
                    ("post", f"{path}/results/bulk-record-scores/", {"results": [new]}, 403),
                    ("post", f"{path}/results/bulk_create/", {"results": [new]}, 400),
                ):
                    self.assertEqual(self.call(user, method, where, data).status_code, expected, where)
                self.call(user, "post", f"{path}/results/bulk-delete/", {"result_ids": [str(result.pk)]})
                self.assertEqual(Result.objects.filter(
                    student=result.student, exam_session=self.exams["PUBLISHED"]).count(), 1)
                self.assertFalse(ComponentScore.objects.filter(score=7).exists())

    def test_a_draft_score_on_a_published_report_card_is_locked_too(self):
        _, _, Result, path = LEVELS["PRIMARY"]
        result = self.results["PRIMARY"]["PUBLISHED"]
        Result.objects.filter(pk=result.pk).update(status="DRAFT")
        url = f"{path}/results/{result.pk}/"
        self.assertEqual(self.call(self.teacher.user, "delete", url).status_code, 403)
        self.call(self.teacher.user, "post", f"{path}/results/bulk-delete/",
                  {"result_ids": [str(result.pk)]})
        self.assertTrue(Result.objects.filter(pk=result.pk).exists())
        # A draft can't be moved onto a published report card either.
        draft = self.results["PRIMARY"]["DRAFT"]
        self.assertEqual(self.call(self.teacher.user, "patch", f"{path}/results/{draft.pk}/", {
            "exam_session": self.exams["PUBLISHED"].pk}).status_code, 403)

    def test_saving_a_class_skips_the_published_and_names_them(self):
        for level, (*_, path) in LEVELS.items():
            with self.subTest(level=level):
                response = self.call(self.teacher.user, "post", f"{path}/results/bulk-record-scores/", {
                    "results": [self.body(level, s) for s in STATUSES]})
                self.assertEqual(response.status_code, 200, response.content)
                self.assertEqual(response.json()["count"], 1)
                self.assertEqual(response.json()["skipped_locked"],
                                 [self.people[level][0].full_name])
                self.assertFalse(ComponentScore.objects.filter(
                    score=7, **{f"{path.split('-')[0]}_result": self.results[level]["PUBLISHED"]}).exists())

    def test_unpublishing_opens_the_report_card_and_its_scores(self):
        for level, (*_, path) in LEVELS.items():
            with self.subTest(level=level):
                report = self.reports[level]["PUBLISHED"]
                self.assertEqual(self.call(
                    self.teacher.user, "post", f"{path}/term-reports/{report.pk}/unpublish/").status_code, 403)
                self.assertEqual(self.call(
                    self.admin, "post", f"{path}/term-reports/{report.pk}/unpublish/").status_code, 200)
                self.assertEqual(self.remark(level, report), 200)
                self.assertEqual(self.sign(level, report), 1)
                response = self.call(self.teacher.user, "post", f"{path}/results/bulk-record-scores/", {
                    "results": [self.body(level, "PUBLISHED")]})
                self.assertEqual((response.status_code, response.json().get("count")), (200, 1))
                self.assertEqual(self.call(
                    self.teacher.user, "delete",
                    f"{path}/results/{self.results[level]['PUBLISHED'].pk}/").status_code, 204)

    def test_admins_still_correct_published_work(self):
        for level, (*_, path) in LEVELS.items():
            for user in ((self.admin, self.primary_admin) if level == "PRIMARY" else (self.admin,)):
                with self.subTest(level=level, role=user.role):
                    report = self.reports[level]["PUBLISHED"]
                    self.assertEqual(self.call(user, "patch", f"{path}/term-reports/{report.pk}/", {
                        "head_teacher_remark": "Well done"}).status_code, 200)
                    self.assertEqual(self.call(user, "post", f"{path}/results/bulk-record-scores/", {
                        "results": [self.body(level, "PUBLISHED")]}).status_code, 200)

    def test_session_report_cards_and_older_results(self):
        user = self.teacher.user
        for level, (*_, path) in LEVELS.items():
            report = self.session_reports[level]
            type(report).objects.filter(pk=report.pk).update(status="PUBLISHED")
            url = f"{path}/session-reports/{report.pk}/"
            if self.call(user, "get", url).status_code == 200:
                for method in ("patch", "delete"):
                    self.assertEqual(self.call(user, method, url, {}).status_code, 403, level)
            self.assertTrue(type(report).objects.filter(pk=report.pk).exists())
        student = self.people["PRIMARY"][0]
        term = StudentTermResult.objects.create(
            tenant=self.school, student=student, academic_session=self.session,
            term=self.terms["PUBLISHED"], status="PUBLISHED")
        StudentResult.objects.filter(student=student).delete()
        old = StudentResult.objects.create(
            tenant=self.school, student=student, subject=self.subject,
            exam_session=self.exams["PUBLISHED"], grading_system=self.grading, status="PUBLISHED")
        StudentResult.objects.filter(pk=old.pk).update(status="PUBLISHED")
        approved = StudentResult.objects.create(
            tenant=self.school, student=student, subject=self.subject2,
            exam_session=self.exams["PUBLISHED"], grading_system=self.grading, status="APPROVED")
        for path, row in (("student-term-results", term), ("student-results", old),
                          ("student-results", approved)):
            for method in ("patch", "delete"):
                response = self.call(user, method, f"{path}/{row.pk}/", {})
                self.assertIn(response.status_code, (403, 404))
                self.assertTrue(type(row).objects.filter(pk=row.pk).exists())
            self.assertNotEqual(self.call(self.admin, "patch", f"{path}/{row.pk}/", {}).status_code, 403)


# The fixture's own tests run in tests_results_access.
for name in dir(Fixture):
    if name.startswith("test_"):
        setattr(PublishLockTest, name, None)
del Fixture, name
