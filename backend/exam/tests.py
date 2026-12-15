"""
The exam API holds question papers with their answer keys, so it belongs to
the people who set and run exams: teachers and school admins.

Every viewset here was gated on IsAuthenticated alone, so students and
parents were only kept out by whatever each get_queryset() happened to
return. Several actions skip get_queryset() entirely: they look records up by
an id from the request body with a bare Model.objects.get(id=...), which
reaches every school's rows.
"""

import json
import os
from datetime import date, time, timedelta
from textwrap import dedent

from django.contrib.auth import get_user_model
from django.test import SimpleTestCase
from rest_framework import status
from rest_framework.test import APITestCase

from academics.models import AcademicSession, EducationLevel, Term, TermType
from classroom.models import Class, GradeLevel
from exam.document_parser import ExamDocumentParser
from exam.models import (
    DifficultyLevel,
    Exam,
    ExamRegistration,
    ExamReview,
    ExamSchedule,
    ExamStatus,
    ExamType,
    QuestionBank,
)
from students.models import Student
from subject.models import Subject
from teacher.models import Teacher
from tenants.models import Tenant

User = get_user_model()

EXAMS = "/api/exams/exams/"


class ExamApiTestCase(APITestCase):
    def setUp(self):
        self.school = self.make_school("Exam School", "exam-school")
        self.other = self.make_school("Other Exam School", "other-exam-school")
        self.exam = self.make_exam(self.school)
        self.their_exam = self.make_exam(self.other)

    def make_school(self, name, slug):
        return Tenant.objects.create(
            name=name, slug=slug, status="active", is_active=True,
            owner_email=f"owner@{slug}.example.com")

    def grade_level(self, school):
        return GradeLevel.objects.filter(
            tenant=school, education_level__code="primary").order_by("order").first()

    def subject(self, school):
        subject, _ = Subject.objects.get_or_create(
            tenant=school, code="MATH-PRI",
            defaults={"name": "Mathematics", "education_levels": ["PRIMARY"]})
        return subject

    def make_exam(self, school, teacher=None):
        return Exam.objects.create(
            tenant=school, title="First Term Mathematics", subject=self.subject(school),
            grade_level=self.grade_level(school), teacher=teacher,
            exam_type=ExamType.objects.get(tenant=school, code="final_exam"),
            status=ExamStatus.objects.get(tenant=school, code="draft"),
            exam_date=date.today() + timedelta(days=7), start_time=time(9), end_time=time(11),
            objective_questions=[{
                "id": 1, "question": "2 + 2 = ?", "optionA": "3", "optionB": "4",
                "optionC": "5", "optionD": "6", "correctAnswer": "B", "marks": 1,
            }],
        )

    def make_user(self, role, school=None, **extra):
        school = school or self.school
        n = User.objects.count()
        user = User.objects.create_user(
            username=f"exam_{role}_{n}", email=f"exam_{role}_{n}@example.com", role=role,
            password="testpass123", is_active=True, tenant=school, **extra)
        if role == "teacher":
            Teacher.objects.get_or_create(
                user=user, defaults={"tenant": school, "employee_id": f"T{n}"})
        return user

    def login(self, role, school=None, **extra):
        user = self.make_user(role, school, **extra)
        self.client.force_authenticate(user=user)
        return user

    def make_student(self, school):
        level = EducationLevel.objects.get(tenant=school, code="primary")
        primary_1, _ = Class.objects.get_or_create(
            tenant=school, code="PRIMARY_1_EXAM",
            defaults={"name": "Primary 1 (exam)", "education_level": level,
                      "grade_number": 1, "order": 1})
        user = self.make_user("student", school)
        return Student.objects.create(
            user=user, gender="F", date_of_birth=date(2018, 1, 1),
            student_class=primary_1, tenant=school)

    def new_exam_payload(self, school):
        return {
            "title": "New exam", "subject": self.subject(school).id,
            "grade_level": self.grade_level(school).id,
            "exam_type": ExamType.objects.get(tenant=school, code="quiz").id,
            "status": ExamStatus.objects.get(tenant=school, code="draft").id,
            "exam_date": str(date.today() + timedelta(days=3)),
            "start_time": "09:00", "end_time": "10:00",
        }

    def make_schedule(self, school, **extra):
        session = AcademicSession.objects.create(
            tenant=school, name="2026/2027", start_date=date(2026, 9, 7),
            end_date=date(2027, 7, 23), is_current=True)
        term_type, _ = TermType.objects.get_or_create(
            tenant=school, code="FT", defaults={"name": "First Term", "display_order": 1})
        term = Term.objects.create(
            tenant=school, term_type=term_type, academic_session=session,
            start_date=date(2026, 9, 7), end_date=date(2026, 12, 16), is_current=True)
        return ExamSchedule.objects.create(
            tenant=school, name="First Term Exams", academic_session=session, term=term,
            start_date=date(2026, 12, 1), end_date=date(2026, 12, 12), **extra)

    def get(self, url, school=None):
        return self.client.get(url, HTTP_X_TENANT_SLUG=(school or self.school).slug)

    def post(self, url, data=None, school=None):
        return self.client.post(
            url, data or {}, format="json", HTTP_X_TENANT_SLUG=(school or self.school).slug)


class FilteringTheExamListTest(ExamApiTestCase):
    """
    The screens filter by code ("quiz"), because a code means the same thing
    at every school while an id doesn't; other callers send ids. Both work,
    and a filter nobody can satisfy empties the list instead of refusing the
    whole request — sending a code to a filter that took only ids answered
    400 "Select a valid choice", so the exam list showed an error and no
    exams at all.
    """

    def setUp(self):
        super().setUp()
        self.login("admin")
        self.quiz = self.make_exam(self.school)
        self.quiz.title = "Pre-Nursery quiz"
        self.quiz.exam_type = ExamType.objects.get(tenant=self.school, code="quiz")
        self.quiz.status = ExamStatus.objects.get(tenant=self.school, code="pending_approval")
        self.quiz.save()

    def titles(self, query):
        response = self.get(f"{EXAMS}?{query}")
        self.assertEqual(response.status_code, status.HTTP_200_OK, response.data)
        results = response.data.get("results", response.data)
        return sorted(exam["title"] for exam in results)

    def test_a_type_or_status_can_be_named_by_its_code(self):
        self.assertEqual(self.titles("exam_type=quiz"), ["Pre-Nursery quiz"])
        self.assertEqual(self.titles("status=pending_approval"), ["Pre-Nursery quiz"])
        self.assertEqual(self.titles("exam_type=quiz&status=pending_approval"), ["Pre-Nursery quiz"])

    def test_an_id_still_works(self):
        quiz_type = ExamType.objects.get(tenant=self.school, code="quiz")
        pending = ExamStatus.objects.get(tenant=self.school, code="pending_approval")

        self.assertEqual(self.titles(f"exam_type={quiz_type.id}"), ["Pre-Nursery quiz"])
        self.assertEqual(self.titles(f"status={pending.id}"), ["Pre-Nursery quiz"])

    def test_a_type_nobody_has_finds_nothing_rather_than_refusing(self):
        self.assertEqual(self.titles("exam_type=no_such_type"), [])
        self.assertEqual(self.titles("status=no_such_status"), [])
        self.assertEqual(self.titles("difficulty_level=no_such_level"), [])

    def test_the_whole_list_comes_back_with_no_filter(self):
        self.assertEqual(self.titles(""), ["First Term Mathematics", "Pre-Nursery quiz"])

    def test_an_exam_set_online_is_in_the_list_like_any_other(self):
        """
        Asking for no filter asked, through an unticked checkbox, for exams
        that are not online and need no computer. Every exam set as either was
        missing from the list, with nothing on screen to explain it.
        """
        Exam.objects.filter(pk=self.quiz.pk).update(is_online=True, requires_computer=True)

        self.assertEqual(self.titles(""), ["First Term Mathematics", "Pre-Nursery quiz"])
        self.assertEqual(self.titles("exam_type=quiz"), ["Pre-Nursery quiz"])

    def test_online_can_still_be_asked_for_on_purpose(self):
        Exam.objects.filter(pk=self.quiz.pk).update(is_online=True)

        self.assertEqual(self.titles("is_online=true"), ["Pre-Nursery quiz"])
        self.assertEqual(self.titles("is_online=false"), ["First Term Mathematics"])


class ManyExamsTestCase(ExamApiTestCase):
    """25 exams at one school: 1 with no teacher, 20 from one teacher, 4 from another."""

    def setUp(self):
        super().setUp()
        self.teacher_user = self.make_user("teacher")
        teacher = Teacher.objects.get(user=self.teacher_user)
        self.other_teacher_user = self.make_user("teacher")
        other_teacher = Teacher.objects.get(user=self.other_teacher_user)
        # 1 exam from the base setUp, 20 from one teacher and 4 from another.
        self.teacher_exams = [self.make_exam(self.school, teacher) for _ in range(20)]
        self.other_exams = [self.make_exam(self.school, other_teacher) for _ in range(4)]
        self.all_ids = {self.exam.id} | {e.id for e in self.teacher_exams + self.other_exams}

    def ids_across_pages(self, url):
        ids, pages = [], 0
        while url:
            response = self.get(url)
            self.assertEqual(response.status_code, status.HTTP_200_OK, response.data)
            ids.extend(exam["id"] for exam in response.data["results"])
            url, pages = response.data["next"], pages + 1
        return ids, pages


class TheAdminSeesEveryExamTest(ManyExamsTestCase):
    """
    The list comes 20 exams a page. The admin screens read only the first
    page, so a school whose teachers had set more than 20 exams showed its
    admin just 20 of them. Every page together holds every exam, and a
    teacher's pages still hold only their own.
    """

    def test_the_admin_gets_all_25_exams_across_the_pages(self):
        self.login("admin")

        first = self.get(EXAMS)
        self.assertEqual(first.data["count"], 25)
        self.assertEqual(len(first.data["results"]), 20)

        ids, pages = self.ids_across_pages(EXAMS)
        self.assertEqual(pages, 2)
        self.assertEqual(len(ids), 25)
        self.assertEqual(set(ids), self.all_ids)

    def test_the_screens_page_of_100_holds_them_all_at_once(self):
        self.login("admin")

        ids, pages = self.ids_across_pages(f"{EXAMS}?page=1&page_size=100")
        self.assertEqual(pages, 1)
        self.assertEqual(set(ids), self.all_ids)

    def test_a_teacher_still_sees_only_their_own_exams(self):
        self.client.force_authenticate(user=self.teacher_user)

        ids, pages = self.ids_across_pages(EXAMS)
        self.assertEqual(pages, 1)
        self.assertEqual(set(ids), {e.id for e in self.teacher_exams})


class PagingTheAdminExamListTest(ManyExamsTestCase):
    """
    The admin exam screen asks for one page of 20 at a time, with its search
    and filters sent to the server, so they cover every exam rather than the
    page on screen. Its summary cards come from status-counts.
    """

    COUNTS = f"{EXAMS}status-counts/"

    def setUp(self):
        super().setUp()
        self.login("admin")

    def page(self, query):
        response = self.get(f"{EXAMS}?{query}")
        self.assertEqual(response.status_code, status.HTTP_200_OK, response.data)
        return response.data

    def test_pages_of_20_split_25_exams_without_repeats(self):
        # Every exam has the same date and time, so only the id keeps
        # their order fixed from one page to the next.
        first = self.page("page=1&page_size=20")
        second = self.page("page=2&page_size=20")

        self.assertEqual((first["count"], first["total_pages"]), (25, 2))
        self.assertEqual((len(first["results"]), len(second["results"])), (20, 5))
        first_ids = {e["id"] for e in first["results"]}
        second_ids = {e["id"] for e in second["results"]}
        self.assertFalse(first_ids & second_ids)
        self.assertEqual(first_ids | second_ids, self.all_ids)

    def test_a_status_filter_covers_every_page(self):
        approved = ExamStatus.objects.get(tenant=self.school, code="approved")
        Exam.objects.filter(pk__in=[e.id for e in self.teacher_exams]).update(status=approved)

        # The 20 approved exams are spread over both unfiltered pages.
        approved_ids = {e.id for e in self.teacher_exams}
        unfiltered_first = {e["id"] for e in self.page("page=1&page_size=20")["results"]}
        self.assertTrue(approved_ids - unfiltered_first)

        filtered = self.page("status=approved&page=1&page_size=20")

        self.assertEqual((filtered["count"], filtered["total_pages"]), (20, 1))
        self.assertEqual({e["id"] for e in filtered["results"]}, approved_ids)

    def test_subject_and_class_filters_cover_every_page(self):
        english = Subject.objects.create(
            tenant=self.school, code="ENG-PRI", name="English",
            education_levels=["PRIMARY"])
        other_class = GradeLevel.objects.filter(
            tenant=self.school, education_level__code="primary").order_by("order")[1]
        Exam.objects.filter(pk__in=[e.id for e in self.other_exams]).update(
            subject=english, grade_level=other_class)

        by_subject = self.page(f"subject={english.id}&page=1&page_size=20")
        by_class = self.page(f"grade_level={other_class.id}&page=1&page_size=20")

        self.assertEqual(by_subject["count"], 4)
        self.assertEqual(by_class["count"], 4)
        self.assertEqual(
            {e["id"] for e in by_subject["results"]}, {e.id for e in self.other_exams})

    def test_a_term_filter_covers_every_page(self):
        session = AcademicSession.objects.create(
            tenant=self.school, name="2026/2027", start_date=date(2026, 9, 7),
            end_date=date(2027, 7, 23), is_current=True)
        first_term, _ = TermType.objects.get_or_create(
            tenant=self.school, code="FT", defaults={"name": "First Term", "display_order": 1})
        term = Term.objects.create(
            tenant=self.school, term_type=first_term, academic_session=session,
            start_date=date(2026, 9, 7), end_date=date(2026, 12, 16), is_current=True)
        schedule = ExamSchedule.objects.create(
            tenant=self.school, name="First Term Exams", academic_session=session,
            term=term, start_date=date(2026, 12, 1), end_date=date(2026, 12, 12))
        in_term = [e.id for e in self.teacher_exams] + [self.other_exams[0].id]
        Exam.objects.filter(pk__in=in_term).update(exam_schedule=schedule)

        first = self.page(f"term_type={first_term.id}&page=1&page_size=20")
        second = self.page(f"term_type={first_term.id}&page=2&page_size=20")

        self.assertEqual(first["count"], 21)
        self.assertEqual(
            {e["id"] for e in first["results"] + second["results"]}, set(in_term))
        # An exam on a schedule names its term by id. It used to be the Term
        # itself, which can't be put in JSON, so the whole list answered 500.
        self.assertEqual({e["term"] for e in first["results"]}, {term.id})
        detail = self.get(f"{EXAMS}{in_term[0]}/")
        self.assertEqual(detail.status_code, status.HTTP_200_OK)
        self.assertEqual(detail.data["term"], term.id)

    def test_search_covers_every_page(self):
        Exam.objects.filter(pk=self.other_exams[3].pk).update(title="Basic Science Mock")

        found = self.page("search=science&page=1&page_size=20")

        self.assertEqual(found["count"], 1)
        self.assertEqual(found["results"][0]["id"], self.other_exams[3].id)

    def test_status_counts_cover_every_exam_and_follow_the_filters(self):
        approved = ExamStatus.objects.get(tenant=self.school, code="approved")
        pending = ExamStatus.objects.get(tenant=self.school, code="pending_approval")
        Exam.objects.filter(pk__in=[e.id for e in self.teacher_exams[:15]]).update(status=approved)
        Exam.objects.filter(pk__in=[e.id for e in self.other_exams]).update(status=pending)

        everything = self.get(self.COUNTS)
        self.assertEqual(everything.status_code, status.HTTP_200_OK, everything.data)
        self.assertEqual(everything.data["total"], 25)
        self.assertEqual(
            everything.data["by_status"],
            {"approved": 15, "pending_approval": 4, "draft": 6})

        teacher = Teacher.objects.get(user=self.teacher_user)
        filtered = self.get(f"{self.COUNTS}?teacher={teacher.id}")
        self.assertEqual(filtered.data, {"total": 20, "by_status": {"approved": 15, "draft": 5}})

    def test_a_teachers_counts_hold_only_their_own_exams(self):
        self.client.force_authenticate(user=self.other_teacher_user)

        response = self.get(self.COUNTS)

        self.assertEqual(response.data, {"total": 4, "by_status": {"draft": 4}})

    def test_another_schools_exams_are_not_counted(self):
        response = self.get(self.COUNTS)

        self.assertEqual(response.data["total"], 25)


class SavingAnEditedExamTest(ExamApiTestCase):
    """
    The exam form reads an exam, changes a field and sends the lot back. Its
    type, status and difficulty come back as the nested objects the read
    serializer wrote, and its Status box works in codes. Only ids were
    accepted, so Save Changes answered 400 and nothing was saved — and the
    page showed the reason behind the open form, where nobody saw it.
    """

    def setUp(self):
        super().setUp()
        self.login("admin")

    def patch(self, data):
        return self.client.patch(f"{EXAMS}{self.exam.id}/", data, format="json",
                                 HTTP_X_TENANT_SLUG=self.school.slug)

    def test_the_status_can_come_back_as_the_object_it_was_read_as(self):
        approved = ExamStatus.objects.get(tenant=self.school, code="approved")

        response = self.patch({"status": {"id": approved.id, "code": "approved", "name": "Approved"}})

        self.assertEqual(response.status_code, status.HTTP_200_OK, response.data)
        self.exam.refresh_from_db()
        self.assertEqual(self.exam.status, approved)

    def test_a_code_names_a_status_or_a_type(self):
        response = self.patch({"status": "approved", "exam_type": "quiz"})

        self.assertEqual(response.status_code, status.HTTP_200_OK, response.data)
        self.exam.refresh_from_db()
        self.assertEqual((self.exam.status.code, self.exam.exam_type.code), ("approved", "quiz"))

    def test_an_id_still_works(self):
        quiz = ExamType.objects.get(tenant=self.school, code="quiz")

        response = self.patch({"exam_type": quiz.id})

        self.assertEqual(response.status_code, status.HTTP_200_OK, response.data)
        self.exam.refresh_from_db()
        self.assertEqual(self.exam.exam_type, quiz)

    def test_another_schools_status_is_refused(self):
        theirs = ExamStatus.objects.get(tenant=self.other, code="approved")

        response = self.patch({"status": theirs.id})

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.exam.refresh_from_db()
        self.assertEqual(self.exam.status.tenant, self.school)

    def test_no_difficulty_chosen_is_saved_as_none(self):
        """The Difficulty box sits at 0 until one is picked, which is no row."""
        for empty in (0, "0", None):
            with self.subTest(sent=empty):
                response = self.patch({"difficulty_level": empty})

                self.assertEqual(response.status_code, status.HTTP_200_OK, response.data)
                self.exam.refresh_from_db()
                self.assertIsNone(self.exam.difficulty_level)

    def test_a_difficulty_can_still_be_set_by_code_or_id(self):
        hard = DifficultyLevel.objects.get(tenant=self.school, code="hard")

        by_code = self.patch({"difficulty_level": "hard"})
        self.exam.refresh_from_db()
        self.assertEqual((by_code.status_code, self.exam.difficulty_level), (status.HTTP_200_OK, hard))

        self.patch({"difficulty_level": None})
        by_id = self.patch({"difficulty_level": hard.id})
        self.exam.refresh_from_db()
        self.assertEqual((by_id.status_code, self.exam.difficulty_level), (status.HTTP_200_OK, hard))

    def test_a_status_nobody_has_is_refused_by_name(self):
        response = self.patch({"status": "no_such_status"})

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn("status", response.data)


class ThePlainPageTest(ExamApiTestCase):
    """
    A school asked to type the paper on one page, the way they would in Word,
    breaking lines where they choose. The page is kept as typed, and so is the
    choice to print it in place of the question sections.
    """

    PAGE = "<p>Section A</p><p>1. What is 2 + 2?</p><p></p><p>A. 3</p><p>B. 4</p>"

    def setUp(self):
        super().setUp()
        self.login("admin")

    def test_a_new_exam_keeps_its_page_with_no_questions(self):
        response = self.post(EXAMS, {
            **self.new_exam_payload(self.school),
            "plain_page": self.PAGE, "print_plain_page": True,
        })

        self.assertEqual(response.status_code, status.HTTP_201_CREATED, response.data)
        exam = Exam.objects.get(tenant=self.school, title="New exam")
        self.assertEqual((exam.plain_page, exam.print_plain_page), (self.PAGE, True))
        self.assertEqual(exam.objective_questions, [])

    def test_the_page_comes_back_where_the_forms_and_printing_read_it(self):
        Exam.objects.filter(pk=self.exam.pk).update(plain_page=self.PAGE, print_plain_page=True)

        # Editing and printing open the exam itself; the list only says
        # whether the page is what prints.
        detail = self.get(f"{EXAMS}{self.exam.id}/").data
        listing = self.get(EXAMS).data
        listed = next(e for e in listing.get("results", listing) if e["id"] == self.exam.id)

        self.assertEqual((detail["plain_page"], detail["print_plain_page"]), (self.PAGE, True))
        self.assertTrue(listed["print_plain_page"])

    def test_an_edit_can_change_the_page_and_stop_printing_it(self):
        Exam.objects.filter(pk=self.exam.pk).update(plain_page=self.PAGE, print_plain_page=True)

        response = self.client.patch(
            f"{EXAMS}{self.exam.id}/", {"plain_page": "<p>Changed</p>", "print_plain_page": False},
            format="json", HTTP_X_TENANT_SLUG=self.school.slug)

        self.assertEqual(response.status_code, status.HTTP_200_OK, response.data)
        self.exam.refresh_from_db()
        self.assertEqual((self.exam.plain_page, self.exam.print_plain_page), ("<p>Changed</p>", False))

    def test_an_exam_made_before_the_page_existed_has_none(self):
        self.assertEqual((self.exam.plain_page, self.exam.print_plain_page), ("", False))


class SavingAPaperWithDrawingsTest(ExamApiTestCase):
    """
    Biology and Chemistry teachers draw their diagrams in the exam editor: a
    tomato cut across, a dissected rat. A drawing is saved inside the
    question's HTML as an SVG picture that also carries the strokes it was
    drawn with, so the teacher can open it and keep editing. A freehand
    diagram is far bigger than typed text. Nothing on the way may cut it short
    or strip the picture: Django's 2.5 MB DATA_UPLOAD_MAX_MEMORY_SIZE only
    guards request.body, which DRF doesn't read for JSON, and anything that
    started reading it, or cleaning question HTML, would lose the drawings.
    """

    def setUp(self):
        super().setUp()
        self.login("admin")

    def drawing(self, kilobytes):
        """A drawing's <img> as the editor writes it, about `kilobytes` long."""
        points = " ".join(f"{i % 700}.5 {i % 400}" for i in range(kilobytes * 100))
        svg = (
            '<svg xmlns="http://www.w3.org/2000/svg" width="300" height="200" viewBox="0 0 300 200">'
            '<desc data-drawing="W10=" data-margin="4" data-background="transparent">Drawing</desc>'
            f'<path d="M{points}" fill="none" stroke="#0f172a" stroke-width="3"/></svg>'
        )
        src = "data:image/svg+xml;charset=utf-8," + svg.replace("<", "%3C").replace(">", "%3E")
        return f'<p>Label the parts of the tomato.<img src="{src}" alt="Drawing" width="300"></p>'

    def test_a_paper_with_several_large_diagrams_saves_whole(self):
        questions = [
            {"id": n, "question": self.drawing(400), "marks": 5} for n in range(1, 11)
        ]
        body = json.dumps({"theory_questions": questions})
        self.assertGreater(len(body), 3 * 1024 * 1024)

        response = self.client.patch(
            f"{EXAMS}{self.exam.id}/", body, content_type="application/json",
            HTTP_X_TENANT_SLUG=self.school.slug)

        self.assertEqual(response.status_code, status.HTTP_200_OK, response.data)
        self.exam.refresh_from_db()
        self.assertEqual(
            [q["question"] for q in self.exam.theory_questions],
            [q["question"] for q in questions],
        )


class TheExamListFillsTheEditFormTest(ExamApiTestCase):
    """
    The admin's Exams page opens an exam for editing from the list. With only
    the subject's and class's names in it, the form's dropdowns came up empty
    and every save said "Subject is required / Grade level is required".
    """

    def setUp(self):
        super().setUp()
        self.login("admin")

    def listed(self):
        listing = self.get(EXAMS).data
        return next(e for e in listing.get("results", listing) if e["id"] == self.exam.id)

    def test_the_list_carries_the_subject_and_class_ids(self):
        listed = self.listed()
        self.assertEqual((listed["subject"], listed["grade_level"]),
                         (self.exam.subject_id, self.exam.grade_level_id))

    def test_the_exam_the_form_opens_carries_the_comprehension_passages(self):
        # The form fetches the exam in full before it opens: the list leaves
        # the paper out (see ExamListsLeaveThePaperOutTest).
        Exam.objects.filter(pk=self.exam.pk).update(objective_passage="Once upon a time.", theory_passage="")
        detail = self.get(f"{EXAMS}{self.exam.id}/").data
        self.assertEqual(detail["objective_passage"], "Once upon a time.")


class ExamListsLeaveThePaperOutTest(ExamApiTestCase):
    """
    Every byte Postgres sends the backend counts as Supabase egress. An
    exam's questions (drawings sit inline in their HTML), passages and plain
    page are most of its row, and the teacher dashboard and Exams page read
    every one of a teacher's exams on each visit - in full, because
    by-teacher and by-subject fell through to the detail serializer. The
    screens that list exams show a row each; editing and printing fetch the
    one exam they need. So anything returning many exams leaves the paper in
    the database and out of the response.
    """

    PAPER = (
        "objective_questions", "theory_questions", "practical_questions",
        "custom_sections", "objective_passage", "theory_passage",
        "plain_page", "section_audio", "print_settings",
    )

    def setUp(self):
        super().setUp()
        self.teacher = self.login("teacher").teacher
        # Scheduled, so it shows on /upcoming/ too.
        Exam.objects.filter(pk=self.exam.pk).update(
            teacher=self.teacher, plain_page="<p>A long paper</p>",
            status=ExamStatus.objects.get(tenant=self.school, code="scheduled"))

    def rows(self, response):
        self.assertEqual(response.status_code, status.HTTP_200_OK, response.data)
        data = response.data
        return data.get("results", data) if isinstance(data, dict) else data

    def list_urls(self):
        return [
            EXAMS,
            f"/api/exams/by-teacher/{self.teacher.id}/",
            f"/api/exams/by-subject/{self.exam.subject_id}/",
            f"/api/exams/by-grade/{self.exam.grade_level_id}/",
            "/api/exams/upcoming/",
            "/api/exams/calendar/",
        ]

    def test_lists_of_exams_leave_the_paper_out(self):
        for url in self.list_urls():
            with self.subTest(url=url):
                rows = self.rows(self.get(url))
                listed = next(e for e in rows if e["id"] == self.exam.id)
                self.assertEqual(listed["title"], "First Term Mathematics")
                self.assertEqual(listed["subject_name"], "Mathematics")
                for field in self.PAPER:
                    self.assertNotIn(field, listed)

    def test_the_paper_is_not_read_from_the_database_for_a_list(self):
        from django.db import connection
        from django.test.utils import CaptureQueriesContext

        for url in self.list_urls():
            with self.subTest(url=url):
                with CaptureQueriesContext(connection) as queries:
                    self.rows(self.get(url))
                exam_reads = [q["sql"] for q in queries.captured_queries
                              if 'FROM "exams_exam"' in q["sql"]]
                self.assertTrue(exam_reads)
                for sql in exam_reads:
                    for column in ("objective_questions", "theory_questions", "plain_page"):
                        self.assertNotIn(f'"exams_exam"."{column}"', sql)

    def test_a_list_reads_the_same_number_of_queries_for_more_exams(self):
        # A deferred column read by the serializer would cost a query per row.
        from django.db import connection
        from django.test.utils import CaptureQueriesContext

        url = f"/api/exams/by-teacher/{self.teacher.id}/"
        with CaptureQueriesContext(connection) as one:
            self.rows(self.get(url))
        for _ in range(3):
            self.make_exam(self.school, teacher=self.teacher)
        with CaptureQueriesContext(connection) as four:
            self.assertEqual(len(self.rows(self.get(url))), 4)
        self.assertEqual(len(four), len(one))

    def test_the_exams_on_a_schedule_are_listed_by_its_id_in_the_path(self):
        # The route is by-schedule/<id>/, but the action read ?schedule_id=
        # and so answered 400 to every call.
        schedule = self.make_schedule(self.school)
        Exam.objects.filter(pk=self.exam.pk).update(exam_schedule=schedule)

        rows = self.rows(self.get(f"/api/exams/by-schedule/{schedule.id}/"))

        self.assertEqual([e["id"] for e in rows], [self.exam.id])
        for field in self.PAPER:
            self.assertNotIn(field, rows[0])

    def test_the_exam_itself_still_carries_its_paper(self):
        detail = self.get(f"{EXAMS}{self.exam.id}/").data
        self.assertEqual(detail["objective_questions"][0]["correctAnswer"], "B")
        self.assertEqual(detail["plain_page"], "<p>A long paper</p>")


class SavingAnExamsPrintSettingsTest(ExamApiTestCase):
    """
    The exam form and Print Preview both say an exam keeps its own print
    format, and both sent it - but the serializers left print_settings out,
    so it was dropped on every save and never read back. The paper always
    printed in the default format, whatever the school had chosen.
    """

    SETTINGS = {
        "font_family": "arial", "font_size": 11, "line_height": 1.15,
        "question_spacing": "compact", "option_layout": "stacked", "column_layout": 2,
        "margin": "custom", "margin_mm": {"top": 8, "right": 10, "bottom": 8, "left": 10},
        "show_marks": False, "show_instructions": True,
    }

    def setUp(self):
        super().setUp()
        self.login("admin")

    def patch(self, data):
        return self.client.patch(f"{EXAMS}{self.exam.id}/", data, format="json",
                                 HTTP_X_TENANT_SLUG=self.school.slug)

    def test_print_preview_saves_the_format_on_its_own(self):
        response = self.patch({"print_settings": self.SETTINGS})

        self.assertEqual(response.status_code, status.HTTP_200_OK, response.data)
        self.exam.refresh_from_db()
        self.assertEqual(self.exam.print_settings, self.SETTINGS)
        self.assertEqual(self.exam.title, "First Term Mathematics")

    def test_a_new_exam_keeps_its_format(self):
        response = self.post(EXAMS, {**self.new_exam_payload(self.school), "print_settings": self.SETTINGS})

        self.assertEqual(response.status_code, status.HTTP_201_CREATED, response.data)
        self.assertEqual(Exam.objects.get(tenant=self.school, title="New exam").print_settings, self.SETTINGS)

    def test_the_format_comes_back_where_the_form_and_printing_read_it(self):
        Exam.objects.filter(pk=self.exam.pk).update(print_settings=self.SETTINGS)

        # Print Preview fetches the exam in full before it opens.
        detail = self.get(f"{EXAMS}{self.exam.id}/").data

        self.assertEqual(detail["print_settings"], self.SETTINGS)

    def test_a_format_that_would_print_oddly_is_refused(self):
        for bad in (
            {"font_size": 40},
            {"font_family": "comic_sans"},
            {"line_height": 3},
            {"column_layout": 3},
            {"show_marks": "yes"},
            {"margin": "custom", "margin_mm": {"top": 1, "right": 10, "bottom": 10, "left": 10}},
            {"margin_mm": {"top": 10}},
            ["not", "an", "object"],
        ):
            with self.subTest(sent=bad):
                response = self.patch({"print_settings": bad})

                self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
                self.assertIn("print_settings", response.data)
        self.exam.refresh_from_db()
        self.assertEqual(self.exam.print_settings, {})


class SuggestingAnswersTest(SimpleTestCase):
    """
    A school's papers often mark no answers at all, and every correct answer
    was then chosen by hand. Unmarked ones are now worked out by Claude and
    flagged for a teacher to check. These never reach the real API.
    """

    def paper(self):
        def mcq(stem, options, answer=None):
            return {"question": f"<p>{stem}</p>", "type": "objective", "correctAnswer": answer,
                    "options": {f"option{k}": v for k, v in zip("ABC", options)}, "marks": 1}
        return {"sections": [
            {"type": "objective", "questions": [
                mcq("What number comes after 1?", ["2", "4", "6"]),
                mcq("Which is the biggest?", ["2", "5", "9"], answer="C"),  # marked in the paper
                mcq("Which shape is this? <img src='x.png'>", ["circle", "square", "triangle"]),
            ]},
            {"type": "theory", "questions": [{"question": "<p>Explain.</p>", "marks": 5}]},
        ], "metadata": {"warnings": []}}

    def fake_client(self, answers, stop_reason="end_turn"):
        from types import SimpleNamespace
        from unittest import mock

        response = SimpleNamespace(
            stop_reason=stop_reason,
            content=[SimpleNamespace(type="text", text=json.dumps({"answers": answers}))])
        client = mock.MagicMock()
        client.beta.messages.create.return_value = response
        return client

    def suggest(self, paper, client=None, key="test-key"):
        from unittest import mock

        from exam.answer_suggester import suggest_answers

        env = {"ANTHROPIC_API_KEY": key} if key else {}
        with mock.patch.dict("os.environ", env, clear=False), \
                mock.patch("anthropic.Anthropic", return_value=client) as made:
            if not key:
                os.environ.pop("ANTHROPIC_API_KEY", None)
            filled = suggest_answers(paper)
        return filled, made

    def test_only_unmarked_questions_are_filled_and_flagged(self):
        paper = self.paper()
        client = self.fake_client([{"id": 1, "answer": "A"}, {"id": 2, "answer": None}])

        filled, _ = self.suggest(paper, client)

        first, marked, picture = paper["sections"][0]["questions"]
        self.assertEqual(filled, 1)
        self.assertEqual((first["correctAnswer"], first.get("answerSuggested")), ("A", True))
        self.assertEqual((marked["correctAnswer"], marked.get("answerSuggested")), ("C", None))
        self.assertIsNone(picture["correctAnswer"])
        self.assertIn("please check each one", " ".join(paper["metadata"]["warnings"]))

    def test_the_request_sends_only_the_questions_and_asks_for_a_checked_answer_list(self):
        client = self.fake_client([])

        self.suggest(self.paper(), client)

        sent = client.beta.messages.create.call_args.kwargs
        self.assertEqual(sent["model"], "claude-opus-5-5")
        self.assertEqual((sent["betas"], sent["fallbacks"]), (["server-side-fallback-2026-07-01"], "default"))
        self.assertEqual(sent["output_config"]["format"]["type"], "json_schema")
        prompt = sent["messages"][0]["content"]
        self.assertIn("Question 1: What number comes after 1?", prompt)
        self.assertIn("[picture]", prompt)
        self.assertNotIn("biggest", prompt)  # already answered, so not asked
        self.assertNotIn("<p>", prompt)

    def test_a_letter_that_isnt_one_of_the_options_is_ignored(self):
        paper = self.paper()

        self.suggest(paper, self.fake_client([{"id": 1, "answer": "E"}]))

        self.assertIsNone(paper["sections"][0]["questions"][0]["correctAnswer"])

    def test_without_a_key_nothing_is_sent(self):
        paper = self.paper()

        filled, made = self.suggest(paper, key=None)

        self.assertEqual(filled, 0)
        made.assert_not_called()
        self.assertEqual(paper["metadata"]["warnings"], [])

    def test_a_failure_leaves_the_import_as_it_was_and_says_so(self):
        import anthropic

        for client in (self.fake_client([], stop_reason="refusal"), None):
            with self.subTest(client=client):
                paper = self.paper()
                if client is None:
                    from unittest import mock
                    client = mock.MagicMock()
                    client.beta.messages.create.side_effect = anthropic.APIConnectionError(request=mock.MagicMock())

                filled, _ = self.suggest(paper, client)

                self.assertEqual(filled, 0)
                self.assertIsNone(paper["sections"][0]["questions"][0]["correctAnswer"])
                self.assertIn("chosen by hand", paper["metadata"]["warnings"][-1])


class ReadingATypedPaperTest(SimpleTestCase):
    """
    Pasted text and the Plain Page are both read by the same parser. With no
    title at the top, it took the first long line as the title and dropped it
    from the paper - and that line was "Section A" or the first question, so
    a whole section, or the first question, vanished from what was imported.
    """

    def sections(self, text):
        parsed = ExamDocumentParser(text.encode("utf-8"), "pasted-exam.txt").parse()
        return [(s["type"], len(s["questions"])) for s in parsed["sections"]]

    def test_a_paper_starting_with_section_a_keeps_section_a(self):
        self.assertEqual(self.sections(dedent("""\
            Section A - Objective

            What is 2 + 2?
            A. 2
            B. 3
            C. 4
            D. 5

            Section B - Theory
            1. Explain photosynthesis. (10 marks)
            """)), [("objective", 1), ("theory", 1)])

    def test_a_paper_starting_with_a_question_keeps_it(self):
        numbered = dedent("""\
            1. What is 2 + 2?
            A. 3
            B. 4
            C. 5
            D. 6
            2. What is 3 + 3?
            A. 6
            B. 7
            C. 8
            D. 9
            """)
        unnumbered = dedent("""\
            What is the capital of Nigeria?
            A. Lagos
            B. Abuja
            C. Kano
            D. Ibadan
            What is 3 + 3?
            A. 6
            B. 7
            C. 8
            D. 9
            """)

        self.assertEqual(self.sections(numbered), [("objective", 2)])
        self.assertEqual(self.sections(unnumbered), [("objective", 2)])

    def test_word_objective_questions_numbered_by_word_itself_are_kept(self):
        """
        A Word paper numbered its objective questions with Word's own list
        numbering, and put each question's options on line breaks inside the
        same paragraph. The "1." isn't in the text, so the reader found no
        questions and dropped Section A: only the theory section came in.
        """
        from io import BytesIO

        import docx

        paper = docx.Document()
        paper.add_heading("PRIMARY 4 ENGLISH STUDIES EXAMINATION", level=1)
        paper.add_heading("SECTION A: OBJECTIVE QUESTIONS", level=2)
        paper.add_paragraph("Choose the correct answer.")
        paper.add_paragraph("The boy _____ to school every morning.\nA. go\nB. goes\nC. going\nD. gone",
                            style="List Number")
        paper.add_paragraph("Choose the correct plural form of child.\nA. childs\nB. childes\nC. children\nD. childrens",
                            style="List Number")
        paper.add_heading("SECTION B: THEORY QUESTIONS", level=1)
        paper.add_paragraph("1. Write five common nouns you can find in your classroom.")
        file = BytesIO()
        paper.save(file)

        parsed = ExamDocumentParser(file.getvalue(), "paper.docx").parse()
        objective = parsed["sections"][0]

        self.assertEqual([(s["type"], len(s["questions"])) for s in parsed["sections"]],
                         [("objective", 2), ("theory", 1)])
        self.assertEqual(objective["instructions"], "Choose the correct answer.")
        self.assertEqual(objective["questions"][1]["question"], "<p>Choose the correct plural form of child.</p>")
        self.assertEqual(objective["questions"][1]["options"]["optionC"], "children")

    def word_answers(self, build):
        """The (options, answer) of each objective question in a Word paper."""
        from io import BytesIO

        import docx

        paper = docx.Document()
        paper.add_heading("SECTION A: OBJECTIVE QUESTIONS", level=2)
        build(paper)
        file = BytesIO()
        paper.save(file)
        parsed = ExamDocumentParser(file.getvalue(), "paper.docx").parse()
        return [q["correctAnswer"] for s in parsed["sections"] if s["type"] == "objective"
                for q in s["questions"]]

    @staticmethod
    def add_question(paper, stem, options, marked=None, how="bold"):
        from docx.enum.text import WD_COLOR_INDEX

        question = paper.add_paragraph(style="List Number")
        question.add_run(stem)
        for index, option in enumerate(options):
            question.add_run(f"\n{'ABCD'[index]}. ")
            run = question.add_run(option)
            if index == marked:
                if how == "bold":
                    run.bold = True
                elif how == "underline":
                    run.underline = True
                else:
                    run.font.highlight_color = WD_COLOR_INDEX.YELLOW

    def test_word_reads_a_bold_underlined_or_highlighted_option_as_the_answer(self):
        def build(paper):
            self.add_question(paper, "The boy _____ to school.", ["go", "goes", "going", "gone"], 1, "bold")
            self.add_question(paper, "Plural of child?", ["childs", "childes", "children", "childrens"], 2, "underline")
            self.add_question(paper, "Which is a noun?", ["quickly", "pretty", "teacher", "sing"], 2, "highlight")
            self.add_question(paper, "Nothing marked?", ["w", "x", "y", "z"])

        self.assertEqual(self.word_answers(build), ["B", "C", "C", None])

    def test_word_reads_a_marking_guide_and_leaves_its_theory_answers_alone(self):
        def build(paper):
            self.add_question(paper, "Question one?", ["w", "x", "y", "z"])
            self.add_question(paper, "Question two?", ["w", "x", "y", "z"])
            paper.add_heading("SECTION B: THEORY", level=2)
            paper.add_paragraph("1. Explain.")
            paper.add_heading("Marking Guide", level=2)
            for line in ("Section A", "1. C", "2-D", "Section B", "1. a. books b. boxes"):
                paper.add_paragraph(line)

        self.assertEqual(self.word_answers(build), ["C", "D"])

    def test_a_whole_question_in_bold_names_no_answer(self):
        """Every option bold is the teacher's styling, not one answer."""
        def build(paper):
            question = paper.add_paragraph(style="List Number")
            question.add_run("All bold?\nA. w\nB. x\nC. y\nD. z").bold = True

        self.assertEqual(self.word_answers(build), [None])

    def test_pasted_answer_lines_and_stars_name_the_answer(self):
        parsed = ExamDocumentParser(dedent("""\
            Section A - Objective
            What is 2 + 2?
            A. 3
            B. 4
            C. 5
            D. 6
            Answer: B
            What is 2 * 3?
            A. 5
            B. 6 *
            C. 7
            D. 8
            What is 1 + 1?
            A. 1
            B. 2
            C. 3
            D. 4
            Ans - (b)
            """).encode("utf-8"), "pasted-exam.txt").parse()
        questions = parsed["sections"][0]["questions"]

        self.assertEqual([q["correctAnswer"] for q in questions], ["B", "B", "B"])
        self.assertEqual(questions[1]["options"]["optionB"], "6")
        self.assertEqual(questions[1]["question"], "<p>What is 2 * 3?</p>")

    def test_options_written_in_brackets_are_options(self):
        """
        A teacher wrote her options as "(A) 4". They weren't read as options,
        so her objective questions came in as theory questions, one for each
        line of the question and its options.
        """
        parsed = ExamDocumentParser(dedent("""\
            SECTION A: OBJECTIVES:
            INSTRUCTION: Answer all the questions in this section
            1. Which among these is a prime number?
            (A) 4
            (B) 3
            (C) 12
            (D) 8
            Correct answer: B
            2. Which of the animals are farm animal?
            (a) Elephant
            (b) Hippo
            (c) Goat
            (d) Crocodile
            """).encode("utf-8"), "pasted-exam.txt").parse()
        section = parsed["sections"][0]

        self.assertEqual([(s["type"], len(s["questions"])) for s in parsed["sections"]], [("objective", 2)])
        self.assertEqual(section["instructions"], "INSTRUCTION: Answer all the questions in this section")
        self.assertEqual(section["questions"][0]["options"],
                         {"optionA": "4", "optionB": "3", "optionC": "12", "optionD": "8"})
        self.assertEqual(section["questions"][0]["correctAnswer"], "B")
        self.assertEqual(section["questions"][1]["options"]["optionC"], "Goat")

    def test_a_title_line_is_still_left_out_of_the_questions(self):
        self.assertEqual(self.sections(dedent("""\
            First Term Mathematics Examination
            What is 2 + 2?
            A. 2
            B. 3
            C. 4
            D. 5
            """)), [("objective", 1)])


def objective_lines(count, start=1):
    """A run of objective questions, one line each for the question and its options."""
    lines = []
    for number in range(start, start + count):
        lines += [f"{number}. What is question {number} about?",
                  "A. Lagos", "B. Abuja", "C. Kano", "D. Ibadan"]
    return lines


THEORY_LINES = [
    "1. Explain photosynthesis. (10 marks)",
    "2. Define osmosis.",
    "3. Describe the parts of a flower.",
]


class ConvertingAWholeTypedPaperTest(SimpleTestCase):
    """
    A God's Treasure teacher typed 40 objective questions and a theory
    section on the Plain Page. Converting it brought in 39 objectives and
    no theory, and nothing told her what was left out.
    """

    def parse(self, lines):
        return ExamDocumentParser("\n".join(lines).encode("utf-8"), "pasted-exam.txt").parse()

    def sections(self, lines):
        return [(s["type"], len(s["questions"])) for s in self.parse(lines)["sections"]]

    def test_question_40_typed_onto_the_line_above_still_comes_through(self):
        paper = ["SECTION A: OBJECTIVE", *objective_lines(38),
                 "39. What is question 39 about?", "A. Lagos", "B. Abuja", "C. Kano",
                 "D. Ibadan 40. What is question 40 about?",
                 "A. Lagos", "B. Abuja", "C. Kano", "D. Ibadan"]
        parsed = self.parse(paper)
        questions = parsed["sections"][0]["questions"]

        self.assertEqual(self.sections(paper), [("objective", 40)])
        self.assertEqual(questions[38]["options"]["optionD"], "Ibadan")
        self.assertEqual(questions[39]["question"], "<p>What is question 40 about?</p>")

    def test_a_question_typed_with_its_options_on_one_line_still_comes_through(self):
        paper = ["SECTION A: OBJECTIVE", *objective_lines(39),
                 "40. What is question 40 about? A. Lagos B. Abuja C. Kano D. Ibadan"]
        questions = self.parse(paper)["sections"][0]["questions"]

        self.assertEqual(len(questions), 40)
        self.assertEqual(questions[39]["question"], "<p>What is question 40 about?</p>")
        self.assertEqual(questions[39]["options"]["optionD"], "Ibadan")

    def test_an_option_typed_without_its_letter_stays_in_its_question(self):
        paper = ["SECTION A: OBJECTIVE", *objective_lines(1),
                 "2. Which is a state?", "A. Lagos", "Abuja", "C. Kano", "D. Ibadan"]
        questions = self.parse(paper)["sections"][0]["questions"]

        self.assertEqual(len(questions), 2)
        self.assertEqual(questions[1]["options"]["optionB"], "Abuja")

    def test_a_question_without_options_is_reported_not_joined_to_the_next(self):
        paper = ["SECTION A: OBJECTIVE", *objective_lines(4),
                 "5. Name the capital of Nigeria?", *objective_lines(2, start=6)]
        parsed = self.parse(paper)
        questions = parsed["sections"][0]["questions"]

        self.assertEqual(len(questions), 6)
        self.assertEqual(questions[4]["question"], "<p>What is question 6 about?</p>")
        self.assertTrue(any("5. Name the capital of Nigeria?" in w for w in parsed["metadata"]["warnings"]))

    def test_statements_numbered_inside_a_question_stay_in_it(self):
        paper = ["SECTION A: OBJECTIVE", *objective_lines(6),
                 "7. Consider these statements:", "1. Lagos is big", "2. Abuja is the capital",
                 "A. 1 only", "B. 2 only", "C. both", "D. neither", *objective_lines(1, start=8)]
        questions = self.parse(paper)["sections"][0]["questions"]

        self.assertEqual(len(questions), 8)
        self.assertIn("2. Abuja is the capital", questions[6]["question"])

    def test_theory_comes_through_under_every_usual_heading(self):
        headings = [
            ["SECTION B"],
            ["THEORY"],
            ["Theory Questions (40 marks)"],
            ["SECTION B", "THEORY"],
            ["SECTION B (THEORY)"],
            ["Section 2: Theory"],
            ["PART II"],
            ["SECTION B", "Answer any two questions"],
            ["SUBJECTIVE"],
        ]
        for heading in headings:
            with self.subTest(heading=heading):
                self.assertEqual(
                    self.sections(["SECTION A", *objective_lines(40), *heading, *THEORY_LINES]),
                    [("objective", 40), ("theory", 3)],
                )

    def test_objectives_with_no_heading_over_them_are_kept_above_a_theory_heading(self):
        paper = ["GOD'S TREASURE SCHOOLS", "FIRST TERM EXAMINATION", *objective_lines(40),
                 "THEORY", *THEORY_LINES]

        self.assertEqual(self.sections(paper), [("objective", 40), ("theory", 3)])

    def test_theory_with_no_heading_starts_where_the_numbering_starts_again(self):
        parsed = self.parse([*objective_lines(40), "Answer any two questions", *THEORY_LINES])

        self.assertEqual([(s["type"], len(s["questions"])) for s in parsed["sections"]],
                         [("objective", 40), ("theory", 3)])
        self.assertTrue(any("numbered from 1 again" in w for w in parsed["metadata"]["warnings"]))

    def test_theory_numbered_other_ways_comes_through(self):
        for theory in (
            ["Q1. Explain photosynthesis.", "Q2. Define osmosis."],
            ["Question 1", "Explain photosynthesis.", "Question 2", "Define osmosis."],
            ["1(a) Explain photosynthesis.", "(b) Give an example.", "2(a) Define osmosis."],
            ["1.Explain photosynthesis.", "2.Define osmosis."],
        ):
            with self.subTest(theory=theory):
                self.assertEqual(
                    self.sections(["SECTION A: OBJECTIVE", *objective_lines(2), "SECTION B: THEORY", *theory]),
                    [("objective", 2), ("theory", 2)],
                )

    def test_unnumbered_theory_is_read_a_line_a_question_and_the_teacher_told(self):
        parsed = self.parse(["SECTION A: OBJECTIVE", *objective_lines(2), "SECTION B: THEORY",
                             "Explain photosynthesis.", "Define osmosis."])

        self.assertEqual([(s["type"], len(s["questions"])) for s in parsed["sections"]],
                         [("objective", 2), ("theory", 2)])
        self.assertTrue(any("aren't numbered" in w for w in parsed["metadata"]["warnings"]))

    def test_a_section_nothing_could_be_read_from_is_named_to_the_teacher(self):
        parsed = self.parse(["SECTION A: OBJECTIVE", *objective_lines(2), "SECTION C: PRACTICAL"])

        self.assertEqual([s["type"] for s in parsed["sections"]], ["objective"])
        self.assertTrue(any('"SECTION C: PRACTICAL"' in w or "Section C: PRACTICAL" in w
                            for w in parsed["metadata"]["warnings"]))

    def test_god_treasure_theory_headed_question_1_with_lettered_parts_comes_through(self):
        """
        How God's Treasure teachers type theory on the Plain Page: each
        question headed "QUESTION 1:" or "Question 1", its parts lettered
        under it. None of it was read, so their papers kept no theory.
        """
        for heading in ("QUESTION {}:", "Question {}", "QUESTION {}"):
            with self.subTest(heading=heading):
                paper = ["SECTION A: OBJECTIVE QUESTIONS", "Instruction: Answer all questions in this section.",
                         *objective_lines(40),
                         "SECTION B: THEORY QUESTIONS", "Instruction: Answer any FOUR questions."]
                for number in range(1, 6):
                    paper += [heading.format(number), "a. Define a constitution. (2 marks)",
                              "b. State three features of the constitution. (3 marks)"]
                parsed = self.parse(paper)
                theory = parsed["sections"][1]

                self.assertEqual([(s["type"], len(s["questions"])) for s in parsed["sections"]],
                                 [("objective", 40), ("theory", 5)])
                self.assertEqual(theory["instructions"], "Instruction: Answer any FOUR questions.")
                self.assertIn("Define a constitution", theory["questions"][0]["question"]
                              + "".join(q["question"] for q in theory["questions"][0].get("subQuestions", [])))

    def test_an_unfinished_question_at_the_end_is_reported_not_made_theory(self):
        parsed = self.parse(["SECTION A: OBJECTIVE", *objective_lines(30),
                             "31. The law of diminishing returns enables ...",
                             "Note: the rest of question 31 could not be read."])

        self.assertEqual([(s["type"], len(s["questions"])) for s in parsed["sections"]], [("objective", 30)])
        self.assertTrue(any("31. The law of diminishing returns" in w for w in parsed["metadata"]["warnings"]))

    def test_theory_sub_parts_lettered_a_b_are_not_read_as_options(self):
        self.assertEqual(self.sections([
            "SECTION A", *objective_lines(3), "SECTION B",
            "1. Define osmosis.", "a. Give an example.", "b. State two uses.",
            "2. Describe digestion.",
        ]), [("objective", 3), ("theory", 2)])


class ExamsAreForStaffTest(ExamApiTestCase):
    def test_students_and_parents_are_refused_every_exam_endpoint(self):
        reads = [
            EXAMS,
            f"{EXAMS}{self.exam.id}/",
            "/api/exams/schedules/",
            "/api/exams/registrations/",
            "/api/exams/results/",
            "/api/exams/statistics/",
            "/api/exams/exam-templates/",
            "/api/exams/exam-reviews/",
        ]
        writes = [
            EXAMS,
            "/api/exams/registrations/",
            "/api/exams/results/",
            "/api/exams/bulk-delete/",
            "/api/exams/bulk-update/",
            f"{EXAMS}bulk_create/",
            "/api/exams/registrations/bulk_register/",
            "/api/exams/registrations/mark_attendance/",
            "/api/exams/parse-text/",
            f"/api/exams/{self.exam.id}/export-pdf/",
        ]
        for role in ("student", "parent"):
            self.login(role)
            for url in reads:
                with self.subTest(role=role, method="GET", url=url):
                    response = self.get(url)
                    self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)
                    self.assertNotIn(b"correctAnswer", response.content)
            for url in writes:
                with self.subTest(role=role, method="POST", url=url):
                    self.assertEqual(self.post(url).status_code, status.HTTP_403_FORBIDDEN)

    def test_students_cannot_create_exams(self):
        self.login("student")

        response = self.post(EXAMS, self.new_exam_payload(self.school))

        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)
        self.assertFalse(Exam.objects.filter(title="New exam").exists())

    def test_teachers_read_their_own_exams_with_answers(self):
        teacher = self.login("teacher")
        exam = self.make_exam(self.school, teacher=teacher.teacher)

        response = self.get(f"{EXAMS}{exam.id}/")

        self.assertEqual(response.status_code, status.HTTP_200_OK, response.data)
        self.assertEqual(response.data["objective_questions"][0]["correctAnswer"], "B")

    def test_school_admins_list_their_schools_exams(self):
        # Deliberately not is_staff: the role alone has to be enough.
        self.login("superadmin", is_staff=False)

        response = self.get(EXAMS)

        self.assertEqual(response.status_code, status.HTTP_200_OK, response.data)
        ids = [exam["id"] for exam in response.data["results"]]
        self.assertIn(self.exam.id, ids)
        self.assertNotIn(self.their_exam.id, ids)


class ExamActionsStayInTheirSchoolTest(ExamApiTestCase):
    def test_bulk_delete_does_not_reach_another_school(self):
        """The regression: any signed-in user could delete any school's exam by id."""
        self.login("superadmin")

        response = self.post("/api/exams/bulk-delete/", {"exam_ids": [self.their_exam.id, self.exam.id]})

        self.assertEqual(response.status_code, status.HTTP_200_OK, response.data)
        self.assertEqual(response.data["deleted_count"], 1)
        self.assertTrue(Exam.objects.filter(id=self.their_exam.id).exists())
        self.assertFalse(Exam.objects.filter(id=self.exam.id).exists())

    def test_bulk_update_does_not_reach_another_school(self):
        self.login("superadmin")

        response = self.post("/api/exams/bulk-update/", {
            "exam_ids": [self.their_exam.id, self.exam.id], "update_data": {"venue": "Hall B"}})

        self.assertEqual(response.status_code, status.HTTP_200_OK, response.data)
        self.assertEqual(response.data["updated_count"], 1)
        self.their_exam.refresh_from_db()
        self.exam.refresh_from_db()
        self.assertEqual(self.their_exam.venue, "")
        self.assertEqual(self.exam.venue, "Hall B")

    def test_bulk_update_cannot_move_an_exam_to_another_school(self):
        self.login("superadmin")

        response = self.post("/api/exams/bulk-update/", {
            "exam_ids": [self.exam.id], "update_data": {"tenant_id": str(self.other.id)}})

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.exam.refresh_from_db()
        self.assertEqual(self.exam.tenant_id, self.school.id)

    def their_shared_question(self):
        their_teacher = self.make_user("teacher", self.other).teacher
        return QuestionBank.objects.create(
            tenant=self.other, created_by=their_teacher, question="Capital of Nigeria?",
            options=["Lagos", "Abuja", "Kano", "Ibadan"], correct_answer="Abuja",
            subject=self.subject(self.other), grade_level=self.grade_level(self.other),
            difficulty=DifficultyLevel.objects.get(tenant=self.other, code="easy"),
            is_shared=True)

    def test_teachers_cannot_import_another_schools_questions(self):
        """The regression: importing copied another school's answer key into this school's exam."""
        question = self.their_shared_question()
        self.login("teacher")

        response = self.post("/api/exams/question-bank/import_to_exam/", {
            "exam_id": self.exam.id, "question_ids": [question.id], "section_type": "objective"})

        self.assertEqual(response.status_code, status.HTTP_404_NOT_FOUND)
        self.exam.refresh_from_db()
        self.assertEqual(len(self.exam.objective_questions), 1)

    def test_teachers_cannot_import_into_another_schools_exam(self):
        teacher = self.login("teacher").teacher
        question = QuestionBank.objects.create(
            tenant=self.school, created_by=teacher, question="Capital of Nigeria?",
            options=["Lagos", "Abuja"], correct_answer="Abuja",
            subject=self.subject(self.school), grade_level=self.grade_level(self.school),
            difficulty=DifficultyLevel.objects.get(tenant=self.school, code="easy"))

        response = self.post("/api/exams/question-bank/import_to_exam/", {
            "exam_id": self.their_exam.id, "question_ids": [question.id], "section_type": "objective"})

        self.assertEqual(response.status_code, status.HTTP_404_NOT_FOUND)
        self.their_exam.refresh_from_db()
        self.assertEqual(len(self.their_exam.objective_questions), 1)

    def test_exams_cannot_be_created_from_another_schools_records(self):
        self.login("superadmin")
        payload = {**self.new_exam_payload(self.school), "subject": self.subject(self.other).id}

        response = self.post(EXAMS, payload)

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn("subject", response.data)
        self.assertFalse(Exam.objects.filter(title="New exam").exists())

    def test_a_registration_cannot_point_at_another_schools_exam(self):
        """The regression: the new registration came back with that exam nested in it, answer key included."""
        ours = self.make_student(self.school)
        self.login("superadmin")

        response = self.post("/api/exams/registrations/", {"exam_id": self.their_exam.id, "student_id": ours.id})

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertNotIn(b"correctAnswer", response.content)
        self.assertFalse(ExamRegistration.objects.exists())

    def test_registering_students_stays_in_the_school(self):
        ours = self.make_student(self.school)
        theirs = self.make_student(self.other)
        self.login("superadmin")

        refused = self.post("/api/exams/registrations/bulk_register/", {
            "exam_id": self.their_exam.id, "student_ids": [ours.id]})
        self.assertEqual(refused.status_code, status.HTTP_404_NOT_FOUND)

        one_by_one = self.post(f"{EXAMS}{self.exam.id}/register_student/", {"student_id": theirs.id})
        self.assertEqual(one_by_one.status_code, status.HTTP_404_NOT_FOUND)

        response = self.post("/api/exams/registrations/bulk_register/", {
            "exam_id": self.exam.id, "student_ids": [theirs.id, ours.id]})
        self.assertEqual(response.status_code, status.HTTP_200_OK, response.data)
        self.assertEqual(
            list(ExamRegistration.objects.values_list("exam", "student", "tenant")),
            [(self.exam.id, ours.id, self.school.id)])

    def test_mark_attendance_does_not_reach_another_school(self):
        theirs = ExamRegistration.objects.create(
            tenant=self.other, exam=self.their_exam, student=self.make_student(self.other))
        self.login("superadmin")

        response = self.post("/api/exams/registrations/mark_attendance/", {
            "attendance": [{"registration_id": theirs.id, "is_present": True}]})

        self.assertEqual(response.status_code, status.HTTP_200_OK, response.data)
        self.assertEqual(response.data["updated_count"], 0)
        theirs.refresh_from_db()
        self.assertFalse(theirs.is_present)

    def test_submit_for_review_does_not_reach_another_school(self):
        their_teacher = self.make_user("teacher", self.other).teacher
        self.login("teacher")

        response = self.post("/api/exams/exam-reviews/submit_for_review/", {
            "exam_id": self.their_exam.id, "reviewer_ids": [their_teacher.id]})

        self.assertEqual(response.status_code, status.HTTP_404_NOT_FOUND)
        self.assertFalse(ExamReview.objects.exists())

    def test_a_default_schedule_does_not_clear_another_schools_default(self):
        theirs = self.make_schedule(self.other, is_default=True)
        ours = self.make_schedule(self.school)
        self.login("superadmin")

        response = self.post(f"/api/exams/schedules/{ours.id}/set_default/")

        self.assertEqual(response.status_code, status.HTTP_200_OK, response.data)
        ours.refresh_from_db()
        theirs.refresh_from_db()
        self.assertTrue(ours.is_default)
        self.assertTrue(theirs.is_default)


class SectionAdminExamScreensTest(ExamApiTestCase):
    """
    A section admin's Exams page lists their section's exams.

    It answered 500: the section admin branch compared level codes
    ("JUNIOR_SECONDARY") with the education level foreign key, which Django
    reads as an id. Reported by a school whose Secondary Admin saw only
    secondary pupils and classes, as meant, and then an error on Exams.
    """

    def setUp(self):
        super().setUp()
        # self.exam is a Primary exam; add one for JSS 1.
        jss = EducationLevel.objects.get(tenant=self.school, code="jss")
        jss1 = GradeLevel.objects.create(
            tenant=self.school, name="JSS 1", education_level=jss, order=7)
        self.jss_exam = self.make_exam(self.school)
        self.jss_exam.grade_level = jss1
        self.jss_exam.save()

    def ids(self, response):
        self.assertEqual(response.status_code, status.HTTP_200_OK, response.data)
        body = response.data
        rows = body["results"] if isinstance(body, dict) and "results" in body else body
        return {row["id"] for row in rows}

    def get(self, path):
        return self.client.get(path, HTTP_X_TENANT_SLUG=self.school.slug)

    def test_a_secondary_admin_lists_the_secondary_exams(self):
        self.login("secondary_admin")

        self.assertEqual(self.ids(self.get(EXAMS)), {self.jss_exam.id})

    def test_a_junior_secondary_admin_lists_the_jss_exams(self):
        self.login("junior_secondary_admin")

        self.assertEqual(self.ids(self.get(EXAMS)), {self.jss_exam.id})

    def test_a_primary_admin_lists_the_primary_exams(self):
        self.login("primary_admin")

        self.assertEqual(self.ids(self.get(EXAMS)), {self.exam.id})

    def test_nor_opens_another_sections_exam(self):
        self.login("primary_admin")

        response = self.get(f"{EXAMS}{self.jss_exam.id}/")

        self.assertEqual(response.status_code, status.HTTP_404_NOT_FOUND)

    def test_the_exams_page_also_loads_the_schools_schedules(self):
        session = AcademicSession.objects.create(
            tenant=self.school, name="2026/2027", start_date=date(2026, 9, 7),
            end_date=date(2027, 7, 23), is_current=True)
        term_type, _ = TermType.objects.get_or_create(
            tenant=self.school, code="FT", defaults={"name": "First Term", "display_order": 1})
        term = Term.objects.create(
            tenant=self.school, term_type=term_type, academic_session=session,
            start_date=date(2026, 9, 7), end_date=date(2026, 12, 16))
        schedule = ExamSchedule.objects.create(
            tenant=self.school, name="First Term Exams", academic_session=session, term=term,
            start_date=date(2026, 12, 1), end_date=date(2026, 12, 12))
        self.login("secondary_admin")

        self.assertIn(schedule.id, self.ids(self.get("/api/exams/schedules/")))

    def test_a_school_admin_still_lists_every_exam(self):
        self.login("admin", is_staff=True)

        self.assertEqual(self.ids(self.get(EXAMS)), {self.exam.id, self.jss_exam.id})


class ExamDocumentStorageTests(SimpleTestCase):
    """
    Uploaded question papers and answer keys were saved to the web server's
    disk (Django ignores DEFAULT_FILE_STORAGE since 5.1), so every deploy
    wiped them. They are PDFs and Word files, so they go up as raw files.
    """

    def test_papers_go_to_cloudinary_as_raw_files_outside_development(self):
        from unittest import mock

        import cloudinary
        from cloudinary_storage.storage import RawMediaCloudinaryStorage
        from django.test import override_settings

        from exam.models import exam_document_storage

        with override_settings(DEBUG=False):
            storage = exam_document_storage()
        self.assertIsInstance(storage, RawMediaCloudinaryStorage)

        # The link handed out for a stored paper is a raw-file link that
        # keeps the extension, so it downloads as the PDF it is.
        with mock.patch.object(cloudinary.config(), "cloud_name", "demo"):
            url = storage.url("media/exam_questions/paper_abc123.pdf")
        self.assertIn("/raw/upload/", url)
        self.assertTrue(url.endswith("exam_questions/paper_abc123.pdf"), url)

    def test_both_file_fields_use_it(self):
        from exam.models import exam_document_storage

        for name in ("questions_file", "answer_key"):
            field = Exam._meta.get_field(name)
            self.assertIs(field._storage_callable, exam_document_storage, name)
