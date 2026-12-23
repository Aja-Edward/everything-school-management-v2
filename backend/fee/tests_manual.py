"""
Recording fees paid in cash or by transfer to the school's own account: part
payments, never more than is owed, who may do it, and that the balance, the
parent's page and the reminders all follow.
"""
import uuid
from datetime import date, timedelta
from decimal import Decimal

from django.utils import timezone
from rest_framework import status
from rest_framework.test import APITestCase

from academics.models import AcademicSession, EducationLevel
from classroom.models import Class
from fee import reminders
from fee.models import FeeStructure, Payment, StudentFee
from fee.tests_checkout import FAMILY, FeeFixtures
from schoolSettings.models import Permission, Role, UserRole
from students.models import Student

RECORD = "/api/fee/payments/record/"
RECORDED = "/api/fee/payments/recorded/"


class ManualPaymentTest(FeeFixtures, APITestCase):
    def setUp(self):
        super().setUp()
        self.owner = self.make_user("owner", "superadmin", first_name="Bola", last_name="Ade")
        self.fee = StudentFee.objects.get(student=self.ada, fee_structure=self.tuition)

    def give_finance_role(self, user):
        role, _ = Role.objects.get_or_create(name="Bursar", tenant=user.tenant)
        for kind in ("read", "write"):
            permission, _ = Permission.objects.get_or_create(
                module="finance", permission_type=kind, section="all",
                defaults={"granted": True})
            role.permissions.add(permission)
        UserRole.objects.create(user=user, role=role)
        return user

    def record(self, amount="20000.00", user=None, fee=None, school=None, **fields):
        self.client.force_authenticate(user or self.owner)
        return self.client.post(RECORD, {
            "student_fee_id": (fee or self.fee).id, "amount": amount,
            "payment_method": "CASH", "paid_on": str(timezone.localdate()), **fields,
        }, format="json", HTTP_X_TENANT_SLUG=(school or self.school).slug)

    def refused(self, response, code=status.HTTP_400_BAD_REQUEST):
        self.assertEqual(response.status_code, code, response.data)
        self.assertFalse(Payment.objects.exists())
        self.fee.refresh_from_db()
        self.assertEqual(self.fee.amount_paid, 0)

    # ── Recording ─────────────────────────────────────────────────────────────

    def test_a_part_payment_leaves_the_rest_owing(self):
        response = self.record("20000.00", note="Teller 0091", payment_method="BANK_TRANSFER")

        self.assertEqual(response.status_code, status.HTTP_201_CREATED, response.data)
        self.assertEqual(response.data["total"], "20000.00")
        self.assertEqual(response.data["balance"], "30000.00")
        self.assertEqual(response.data["method"], "Direct Bank Transfer")
        self.assertTrue(response.data["receipt_number"].startswith("RCT"))
        self.fee.refresh_from_db()
        self.assertEqual(self.fee.amount_paid, Decimal("20000.00"))
        self.assertEqual(self.fee.balance, Decimal("30000.00"))
        self.assertNotEqual(self.fee.status, "PAID")

    def test_a_part_payment_before_the_due_date_reads_as_partial(self):
        StudentFee.objects.filter(pk=self.fee.pk).update(
            due_date=timezone.localdate() + timedelta(days=30))

        self.record("20000.00")

        self.fee.refresh_from_db()
        self.assertEqual(self.fee.status, "PARTIAL")

    def test_paying_the_rest_settles_the_fee(self):
        self.record("20000.00")
        self.fee.refresh_from_db()
        self.assertTrue(self.fee.is_overdue)

        response = self.record("30000.00")

        self.assertEqual(response.data["balance"], "0.00")
        self.fee.refresh_from_db()
        self.assertEqual(self.fee.status, "PAID")
        self.assertFalse(self.fee.is_overdue)

    def test_a_discount_counts_towards_the_balance(self):
        obi = StudentFee.objects.get(student=self.obi)  # 50,000 less 5,000

        self.assertEqual(self.record("45000.01", fee=obi).status_code, 400)
        self.assertEqual(self.record("45000.00", fee=obi).status_code, 201)
        obi.refresh_from_db()
        self.assertEqual(obi.status, "PAID")

    def test_each_payment_gets_its_own_receipt_number(self):
        numbers = [self.record("1000.00").data["receipt_number"] for _ in range(3)]

        self.assertEqual(len(set(numbers)), 3)

    def test_it_records_who_entered_it_when_and_why(self):
        day = timezone.localdate() - timedelta(days=4)

        self.record(note="Brought by grandmother", paid_on=str(day))

        payment = Payment.objects.get()
        self.assertEqual(payment.recorded_by, self.owner)
        self.assertEqual(payment.paid_on, day)
        self.assertEqual(payment.tenant, self.school)
        row = self.client.get(RECORDED, HTTP_X_TENANT_SLUG=self.school.slug).data["results"][0]
        self.assertEqual(row["recorded_by"], "Bola Ade")
        self.assertEqual(row["note"], "Brought by grandmother")

    def test_the_name_outlives_the_account_that_entered_it(self):
        self.record()
        Payment.objects.update(recorded_by=None)

        self.assertEqual(Payment.objects.get().recorded_by_name, "Bola Ade")

    def test_sending_the_same_form_twice_takes_the_money_once(self):
        form = str(uuid.uuid4())

        first = self.record("20000.00", request_id=form)
        second = self.record("20000.00", request_id=form)

        self.assertEqual(second.data["receipt_number"], first.data["receipt_number"])
        self.assertEqual(Payment.objects.count(), 1)
        self.fee.refresh_from_db()
        self.assertEqual(self.fee.amount_paid, Decimal("20000.00"))

    # ── What is refused ───────────────────────────────────────────────────────

    def test_more_than_the_balance_is_refused(self):
        self.refused(self.record("50000.01"))

    def test_more_than_what_is_left_after_a_part_payment_is_refused(self):
        self.record("20000.00")

        response = self.record("30000.01")

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn("30,000.00", response.data["error"])
        self.assertEqual(Payment.objects.count(), 1)

    def test_nothing_and_less_than_nothing_are_refused(self):
        self.refused(self.record("0"))
        self.refused(self.record("-500"))

    def test_a_date_in_the_future_is_refused(self):
        self.refused(self.record(paid_on=str(timezone.localdate() + timedelta(days=1))))

    def test_a_gateway_method_is_refused(self):
        self.refused(self.record(payment_method="PAYSTACK_CARD"))

    def test_a_cancelled_fee_is_refused(self):
        StudentFee.objects.filter(pk=self.fee.pk).update(status="CANCELLED")

        self.refused(self.record())

    # ── Who may ───────────────────────────────────────────────────────────────

    def test_an_admin_given_the_finance_role_may(self):
        bursar = self.give_finance_role(self.make_user("bursar", "admin"))

        self.assertEqual(self.record(user=bursar).status_code, status.HTTP_201_CREATED)
        self.assertEqual(Payment.objects.get().recorded_by, bursar)

    def test_staff_without_finance_access_may_not(self):
        for username, role in (("clerk", "admin"), ("sir", "teacher"), ("head", "primary_admin")):
            with self.subTest(role=role):
                self.refused(self.record(user=self.make_user(username, role)),
                             status.HTTP_403_FORBIDDEN)

    def test_parents_and_students_may_not_even_with_a_finance_role(self):
        for user in (self.mother.user, self.ada.user):
            with self.subTest(role=user.role):
                self.refused(self.record(user=user), status.HTTP_403_FORBIDDEN)
                self.give_finance_role(user)
                self.refused(self.record(user=user), status.HTTP_403_FORBIDDEN)
                self.assertEqual(
                    self.client.get(RECORDED, HTTP_X_TENANT_SLUG=self.school.slug).status_code,
                    status.HTTP_403_FORBIDDEN)

    def test_signed_out_may_not(self):
        self.client.force_authenticate(None)

        response = self.client.post(RECORD, {}, format="json",
                                    HTTP_X_TENANT_SLUG=self.school.slug)

        self.assertIn(response.status_code, (401, 403))

    def test_another_schools_fee_cannot_be_touched_or_seen(self):
        rival = self.make_school("Rival School", "rival-school")
        rival_owner = self.make_user("rival_owner", "superadmin", school=rival)

        self.refused(self.record(user=rival_owner, school=rival))

        self.record()
        self.client.force_authenticate(rival_owner)
        listed = self.client.get(RECORDED, HTTP_X_TENANT_SLUG=rival.slug)
        self.assertEqual(listed.data["count"], 0)

    def test_receipt_numbers_are_counted_per_school(self):
        self.record("1000.00")
        self.record("1000.00")
        rival = self.make_school("Rival School", "rival-school")
        session = AcademicSession.objects.create(
            tenant=rival, name="2026/2027", start_date=date(2026, 9, 7),
            end_date=date(2027, 7, 23), is_current=True)
        level = EducationLevel.objects.get(tenant=rival, code="primary")
        room = Class.objects.create(tenant=rival, name="Primary 1", code="P1",
                                    education_level=level, grade_number=1, order=1)
        item = FeeStructure.objects.create(
            tenant=rival, name="Tuition", fee_type="TUITION", education_level=level,
            student_class=room, amount=Decimal("9000"), frequency="TERMLY")
        pupil = Student.objects.create(
            tenant=rival, user=self.make_user("pupil", "student", school=rival), gender="F",
            date_of_birth=date(2016, 1, 1), student_class=room)
        owed = StudentFee.objects.create(
            tenant=rival, student=pupil, fee_structure=item, academic_session=session,
            term="FIRST", amount_due=item.amount, due_date=date(2026, 10, 1))

        response = self.record("9000.00", fee=owed, school=rival,
                               user=self.make_user("rival_owner", "superadmin", school=rival))

        self.assertTrue(response.data["receipt_number"].endswith("000001"), response.data)

    # ── The ways round it ─────────────────────────────────────────────────────

    def test_a_teacher_cannot_change_a_fee_or_a_payment(self):
        self.record()
        payment = Payment.objects.get()
        self.client.force_authenticate(self.make_user("sir", "teacher"))
        school = {"HTTP_X_TENANT_SLUG": self.school.slug}

        for call in (
            self.client.patch(f"/api/fee/student-fees/{self.fee.id}/",
                              {"amount_due": "1.00"}, format="json", **school),
            self.client.patch(f"/api/fee/payments/{payment.id}/",
                              {"amount": "1.00"}, format="json", **school),
            self.client.delete(f"/api/fee/payments/{payment.id}/", **school),
        ):
            self.assertEqual(call.status_code, status.HTTP_403_FORBIDDEN)

    def test_even_finance_cannot_type_in_what_was_paid_or_rewrite_a_receipt(self):
        self.record("20000.00")
        payment = Payment.objects.get()
        school = {"HTTP_X_TENANT_SLUG": self.school.slug}

        self.client.patch(f"/api/fee/student-fees/{self.fee.id}/",
                          {"amount_paid": "50000.00", "status": "PAID"}, format="json", **school)
        changed = self.client.patch(f"/api/fee/payments/{payment.id}/",
                                    {"amount": "50000.00"}, format="json", **school)
        deleted = self.client.delete(f"/api/fee/payments/{payment.id}/", **school)

        self.assertEqual(changed.status_code, status.HTTP_403_FORBIDDEN)
        self.assertEqual(deleted.status_code, status.HTTP_403_FORBIDDEN)
        self.fee.refresh_from_db()
        self.assertEqual(self.fee.amount_paid, Decimal("20000.00"))
        self.assertNotEqual(self.fee.status, "PAID")

    # ── Everything that reads the balance ─────────────────────────────────────

    def test_the_parent_sees_the_payment_and_its_receipt(self):
        day = timezone.localdate() - timedelta(days=2)
        number = self.record("20000.00", paid_on=str(day), note="private").data["receipt_number"]

        school = self.as_parent()
        family = self.client.get(FAMILY, **school).data
        bill = next(c for c in family["children"] if c["student_id"] == self.ada.id)["bills"][0]
        self.assertEqual(bill["paid"], "20000.00")
        self.assertEqual(bill["balance"], "45000.00")
        self.assertEqual(bill["receipts"][0]["receipt_number"], number)
        self.assertEqual(bill["receipts"][0]["paid_at"], day)
        receipt = self.client.get(
            FAMILY + "receipt/", {"reference": bill["receipts"][0]["reference"]}, **school)
        self.assertEqual(receipt.status_code, status.HTTP_200_OK)
        self.assertEqual(receipt.data["method"], "Cash")
        self.assertNotIn("private", str(receipt.data))
        self.assertNotIn("private", str(self.client.get("/api/fee/payments/", **school).data))

    def test_paying_online_afterwards_charges_only_what_is_left(self):
        self.record("20000.00")

        response, _ = self.start_paying()

        self.assertEqual(response.data["amount"], "45000.00")

    def test_reminders_ask_only_for_what_is_left(self):
        def owed():
            return {f.id: f.balance for f in reminders.unpaid_fees(self.school, [self.ada.id])}

        self.record("20000.00")
        self.assertEqual(owed()[self.fee.id], Decimal("30000.00"))
        self.record("30000.00")
        self.assertNotIn(self.fee.id, owed())

    def test_the_owing_list_drops_a_fee_once_it_is_paid(self):
        self.ada.user.first_name = "Ada"
        self.ada.user.save()

        def listed():
            self.client.force_authenticate(self.owner)
            data = self.client.get("/api/fee/student-fees/", {"owing": "true", "search": "ada"},
                                   HTTP_X_TENANT_SLUG=self.school.slug).data
            return {row["id"] for row in data["results"]}

        self.record("20000.00")
        self.assertIn(self.fee.id, listed())
        self.record("30000.00")
        self.assertNotIn(self.fee.id, listed())
