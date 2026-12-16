"""
An admin gives a teacher a performance appraisal: the teacher hears about it
in their bell, finds it in their Performance tab, and acknowledges it.

At God's Treasure a teacher got nothing in the bell and nothing in
Performance. Creating an appraisal only saves a draft, which teachers never
see, and sending it to them added no bell line at all.
"""

from django.test import TestCase
from rest_framework import status
from rest_framework.test import APIClient

from inbox.models import Notification, NotificationKind
from teacher.models import AppraisalCriteria, PerformanceAppraisal, StaffNote, Teacher
from tenants.models import Tenant
from users.models import CustomUser

APPRAISALS = "/api/teachers/appraisals/"
INBOX = "/api/inbox/"


class AppraisalReachesTheTeacherTest(TestCase):
    client_class = APIClient

    def setUp(self):
        self.school = self.make_school("hill-school")
        self.admin = self.make_user("head", "superadmin", self.school, is_staff=True)
        self.teacher_user = self.make_user("ada", "teacher", self.school)
        self.teacher = Teacher.objects.create(user=self.teacher_user, employee_id="EMP-1", tenant=self.school)
        self.criteria = AppraisalCriteria.objects.create(
            tenant=self.school, name="Punctuality", code="punctuality", max_score=5)

    def make_school(self, slug):
        return Tenant.objects.create(name=slug.title(), slug=slug, status="active", is_active=True,
                                     owner_email=f"owner@{slug}.example.com")

    def make_user(self, name, role, school, **extra):
        return CustomUser.objects.create_user(
            username=f"{name}_{school.slug}", email=f"{name}@{school.slug}.example.com", password=None,
            role=role, first_name=name.title(), last_name="Test", is_active=True, tenant=school, **extra)

    def as_user(self, user, method, path, data=None, school=None):
        self.client.force_authenticate(user=user)
        return getattr(self.client, method)(
            path, data or {}, format="json", HTTP_X_TENANT_SLUG=(school or self.school).slug)

    def create_appraisal(self, scores=True):
        response = self.as_user(self.admin, "post", APPRAISALS, {
            "teacher": self.teacher.id, "appraiser_role": "head_teacher", "period": "first_term",
            "academic_year": "2026/2027", "overall_comment": "Steady term.",
            "scores": [{"criteria": self.criteria.id, "score": 4}] if scores else [],
        })
        self.assertEqual(response.status_code, status.HTTP_201_CREATED, response.data)
        # Take the id from the response, as the admin form does.
        return PerformanceAppraisal.objects.get(pk=response.data["id"])

    def send(self, appraisal):
        return self.as_user(self.admin, "post", f"{APPRAISALS}{appraisal.id}/submit/")

    def teachers_appraisals(self):
        response = self.as_user(self.teacher_user, "get", APPRAISALS)
        self.assertEqual(response.status_code, status.HTTP_200_OK, response.data)
        return response.data["results"] if isinstance(response.data, dict) else response.data

    def teachers_bell(self):
        response = self.as_user(self.teacher_user, "get", INBOX)
        self.assertEqual(response.status_code, status.HTTP_200_OK, response.data)
        return response.data["results"]

    # ── the draft stage ─────────────────────────────────────────────────────

    def test_a_draft_is_not_shown_to_the_teacher_or_put_in_their_bell(self):
        self.create_appraisal()

        self.assertEqual(self.teachers_appraisals(), [])
        self.assertFalse(Notification.objects.filter(recipient=self.teacher_user).exists())

    # ── sending it ──────────────────────────────────────────────────────────

    def test_save_and_send_works_from_what_the_save_returns(self):
        # "Save & Send to Teacher": save, then send the id the save answered
        # with. The save used to answer without an id, so the send went to
        # /appraisals/undefined/submit/ and the admin saw an error.
        saved = self.as_user(self.admin, "post", APPRAISALS, {
            "teacher": self.teacher.id, "appraiser_role": "head_teacher", "period": "first_term",
            "academic_year": "2026/2027", "scores": [{"criteria": self.criteria.id, "score": 4}],
        })
        self.assertEqual(saved.status_code, status.HTTP_201_CREATED, saved.data)
        self.assertEqual(saved.data["status"], "draft")
        self.assertTrue(saved.data["teacher_name"])

        sent = self.as_user(self.admin, "post", f"{APPRAISALS}{saved.data['id']}/submit/")

        self.assertEqual(sent.status_code, status.HTTP_200_OK, sent.data)
        self.assertEqual(sent.data["status"], "submitted")
        self.assertEqual(len(self.teachers_bell()), 1)

    def test_editing_a_draft_answers_with_its_id(self):
        appraisal = self.create_appraisal()

        edited = self.as_user(self.admin, "patch", f"{APPRAISALS}{appraisal.id}/",
                              {"overall_comment": "Better than last term."})

        self.assertEqual(edited.status_code, status.HTTP_200_OK, edited.data)
        self.assertEqual(edited.data["id"], appraisal.id)
        self.assertEqual(edited.data["overall_comment"], "Better than last term.")

    # ── no duplicates ───────────────────────────────────────────────────────

    def post_appraisal(self, **overrides):
        data = {
            "teacher": self.teacher.id, "appraiser_role": "head_teacher", "period": "first_term",
            "academic_year": "2026/2027", "scores": [{"criteria": self.criteria.id, "score": 4}],
        }
        data.update(overrides)
        return self.as_user(self.admin, "post", APPRAISALS, data)

    def test_a_second_appraisal_for_the_same_term_and_appraiser_is_refused(self):
        # At God's Treasure each retried "Save & Send" left another draft:
        # four copies of one appraisal.
        self.create_appraisal()

        again = self.post_appraisal()

        self.assertEqual(again.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn("Open that one instead", str(again.data))
        self.assertEqual(PerformanceAppraisal.objects.count(), 1)

    def test_a_sent_appraisal_also_blocks_a_copy(self):
        self.send(self.create_appraisal())

        self.assertEqual(self.post_appraisal().status_code, status.HTTP_400_BAD_REQUEST)

    def test_another_term_or_appraiser_is_still_allowed(self):
        self.create_appraisal()

        self.assertEqual(self.post_appraisal(period="second_term").status_code, status.HTTP_201_CREATED)
        self.assertEqual(self.post_appraisal(appraiser_role="proprietress").status_code,
                         status.HTTP_201_CREATED)
        self.assertEqual(self.post_appraisal(academic_year="2027/2028").status_code, status.HTTP_201_CREATED)

    def test_editing_a_draft_keeps_its_own_term(self):
        appraisal = self.create_appraisal()

        edited = self.as_user(self.admin, "patch", f"{APPRAISALS}{appraisal.id}/",
                              {"period": "first_term", "overall_comment": "Edited."})

        self.assertEqual(edited.status_code, status.HTTP_200_OK, edited.data)

    def test_a_draft_cannot_be_edited_into_a_copy_of_another(self):
        self.create_appraisal()
        other = PerformanceAppraisal.objects.get(pk=self.post_appraisal(period="second_term").data["id"])

        moved = self.as_user(self.admin, "patch", f"{APPRAISALS}{other.id}/", {"period": "first_term"})

        self.assertEqual(moved.status_code, status.HTTP_400_BAD_REQUEST)

    def test_sending_it_puts_a_line_in_the_teachers_bell(self):
        appraisal = self.create_appraisal()

        response = self.send(appraisal)

        self.assertEqual(response.status_code, status.HTTP_200_OK, response.data)
        bell = self.teachers_bell()
        self.assertEqual(len(bell), 1)
        line = bell[0]
        self.assertEqual(line["kind"], NotificationKind.APPRAISAL)
        self.assertIn("First Term 2026/2027", line["title"])
        self.assertEqual(line["link"], "/teacher/profile?tab=performance")
        self.assertFalse(line["is_read"])

    def test_only_the_appraised_teacher_is_notified(self):
        other_user = self.make_user("bayo", "teacher", self.school)
        Teacher.objects.create(user=other_user, employee_id="EMP-2", tenant=self.school)
        appraisal = self.create_appraisal()

        self.send(appraisal)

        recipients = set(Notification.objects.values_list("recipient_id", flat=True))
        self.assertEqual(recipients, {self.teacher_user.id})
        self.assertEqual(Notification.objects.get().tenant, self.school)

    def test_a_refused_send_notifies_nobody(self):
        appraisal = self.create_appraisal(scores=False)

        response = self.send(appraisal)

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertFalse(Notification.objects.exists())

    def test_sending_it_twice_does_not_notify_twice(self):
        appraisal = self.create_appraisal()
        self.send(appraisal)

        again = self.send(appraisal)

        self.assertEqual(again.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertEqual(Notification.objects.count(), 1)

    # ── the teacher's Performance tab ───────────────────────────────────────

    def test_once_sent_the_teacher_sees_it_in_performance(self):
        appraisal = self.create_appraisal()
        self.send(appraisal)

        listed = self.teachers_appraisals()

        self.assertEqual([a["id"] for a in listed], [appraisal.id])
        self.assertEqual(listed[0]["status"], "submitted")
        self.assertEqual(len(listed[0]["scores"]), 1)

    def test_the_teacher_can_acknowledge_it(self):
        appraisal = self.create_appraisal()
        self.send(appraisal)

        response = self.as_user(self.teacher_user, "post", f"{APPRAISALS}{appraisal.id}/acknowledge/",
                                {"teacher_response": "Thank you."})

        self.assertEqual(response.status_code, status.HTTP_200_OK, response.data)
        appraisal.refresh_from_db()
        self.assertEqual(appraisal.status, PerformanceAppraisal.STATUS_ACKNOWLEDGED)
        self.assertEqual(appraisal.teacher_response, "Thank you.")
        self.assertEqual(self.teachers_appraisals()[0]["status"], "acknowledged")

    def test_another_teacher_cannot_see_or_acknowledge_it(self):
        other_user = self.make_user("bayo", "teacher", self.school)
        Teacher.objects.create(user=other_user, employee_id="EMP-2", tenant=self.school)
        appraisal = self.create_appraisal()
        self.send(appraisal)

        listed = self.as_user(other_user, "get", APPRAISALS)
        ack = self.as_user(other_user, "post", f"{APPRAISALS}{appraisal.id}/acknowledge/")

        results = listed.data["results"] if isinstance(listed.data, dict) else listed.data
        self.assertEqual(results, [])
        self.assertIn(ack.status_code, (status.HTTP_403_FORBIDDEN, status.HTTP_404_NOT_FOUND))
        appraisal.refresh_from_db()
        self.assertEqual(appraisal.status, PerformanceAppraisal.STATUS_SUBMITTED)


STAFF_NOTES = "/api/teachers/staff-notes/"


class StaffNoteReachesTheTeacherTest(AppraisalReachesTheTeacherTest):
    """A staff note is issued straight away, so the bell line comes with it."""

    # The appraisal tests run in the parent class.
    test_a_draft_is_not_shown_to_the_teacher_or_put_in_their_bell = None
    test_sending_it_puts_a_line_in_the_teachers_bell = None
    test_only_the_appraised_teacher_is_notified = None
    test_a_refused_send_notifies_nobody = None
    test_sending_it_twice_does_not_notify_twice = None
    test_once_sent_the_teacher_sees_it_in_performance = None
    test_the_teacher_can_acknowledge_it = None
    test_another_teacher_cannot_see_or_acknowledge_it = None

    def issue_note(self, user=None, note_type="query"):
        return self.as_user(user or self.admin, "post", STAFF_NOTES, {
            "teacher": self.teacher.id, "note_type": note_type, "category": "punctuality",
            "title": "Late to assembly", "content": "Three late arrivals this week.",
        })

    def test_issuing_a_note_puts_a_line_in_the_teachers_bell(self):
        response = self.issue_note()

        self.assertEqual(response.status_code, status.HTTP_201_CREATED, response.data)
        bell = self.teachers_bell()
        self.assertEqual(len(bell), 1)
        line = bell[0]
        self.assertEqual(line["kind"], NotificationKind.STAFF_NOTE)
        self.assertIn("Query", line["title"])
        self.assertIn("Late to assembly", line["body"])
        self.assertEqual(line["link"], "/teacher/profile?tab=performance&view=notes")
        self.assertFalse(line["is_read"])

    def test_issuing_a_note_answers_with_its_id(self):
        response = self.issue_note()

        self.assertEqual(response.status_code, status.HTTP_201_CREATED, response.data)
        self.assertTrue(StaffNote.objects.filter(pk=response.data["id"]).exists())
        self.assertTrue(response.data["teacher_name"])

    def test_only_that_teacher_is_notified_in_their_own_school(self):
        other_user = self.make_user("bayo", "teacher", self.school)
        Teacher.objects.create(user=other_user, employee_id="EMP-2", tenant=self.school)

        self.issue_note(note_type="commendation")

        line = Notification.objects.get()
        self.assertEqual((line.recipient, line.tenant), (self.teacher_user, self.school))

    def test_a_refused_note_notifies_nobody(self):
        response = self.issue_note(user=self.teacher_user)

        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)
        self.assertFalse(Notification.objects.exists())

    def test_editing_a_note_does_not_notify_again(self):
        self.issue_note()
        note = self.teacher.staff_notes.get()

        response = self.as_user(self.admin, "patch", f"{STAFF_NOTES}{note.id}/", {"title": "Late twice"})

        self.assertEqual(response.status_code, status.HTTP_200_OK, response.data)
        self.assertEqual(Notification.objects.count(), 1)


class OnlyThisSchoolsTeachersTest(AppraisalReachesTheTeacherTest):
    """
    An admin could appraise, or send a staff note to, another school's
    teacher by posting their id, and score with another school's criteria.
    """

    # The appraisal tests run in the parent class.
    test_a_draft_is_not_shown_to_the_teacher_or_put_in_their_bell = None
    test_sending_it_puts_a_line_in_the_teachers_bell = None
    test_only_the_appraised_teacher_is_notified = None
    test_a_refused_send_notifies_nobody = None
    test_sending_it_twice_does_not_notify_twice = None
    test_once_sent_the_teacher_sees_it_in_performance = None
    test_the_teacher_can_acknowledge_it = None
    test_another_teacher_cannot_see_or_acknowledge_it = None

    def setUp(self):
        super().setUp()
        self.other_school = self.make_school("vale-school")
        other_user = self.make_user("chika", "teacher", self.other_school)
        self.other_teacher = Teacher.objects.create(
            user=other_user, employee_id="EMP-9", tenant=self.other_school)
        self.other_criteria = AppraisalCriteria.objects.create(
            tenant=self.other_school, name="Lesson plans", code="plans", max_score=5)

    def appraise(self, teacher, criteria):
        return self.as_user(self.admin, "post", APPRAISALS, {
            "teacher": teacher.id, "appraiser_role": "head_teacher", "period": "first_term",
            "academic_year": "2026/2027", "scores": [{"criteria": criteria.id, "score": 4}],
        })

    def test_an_appraisal_for_another_schools_teacher_is_refused(self):
        response = self.appraise(self.other_teacher, self.criteria)

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn("teacher", response.data)
        self.assertFalse(PerformanceAppraisal.objects.exists())

    def test_another_schools_criteria_is_refused(self):
        response = self.appraise(self.teacher, self.other_criteria)

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertFalse(PerformanceAppraisal.objects.exists())

    def test_an_appraisal_cannot_be_moved_to_another_schools_teacher(self):
        appraisal = self.create_appraisal()

        response = self.as_user(self.admin, "patch", f"{APPRAISALS}{appraisal.id}/",
                                {"teacher": self.other_teacher.id})

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        appraisal.refresh_from_db()
        self.assertEqual(appraisal.teacher, self.teacher)

    def test_a_staff_note_for_another_schools_teacher_is_refused(self):
        response = self.as_user(self.admin, "post", STAFF_NOTES, {
            "teacher": self.other_teacher.id, "note_type": "query", "category": "punctuality",
            "title": "Late", "content": "Late again.",
        })

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn("teacher", response.data)
        self.assertFalse(Notification.objects.exists())

    def test_this_schools_teacher_is_still_accepted(self):
        response = self.appraise(self.teacher, self.criteria)

        self.assertEqual(response.status_code, status.HTTP_201_CREATED, response.data)
