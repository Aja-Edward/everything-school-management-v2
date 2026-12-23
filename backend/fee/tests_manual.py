"""
Recording fees paid in cash or by transfer to the school's own account: part
payments, never more than is owed, who may do it, and that the balance, the
parent's page and the reminders all follow. Then taking back one recorded by mistake, which has
to undo exactly that and leave the record of it.
"""
import threading
import uuid
from datetime import date, timedelta
from decimal import Decimal

from django.db import IntegrityError, connection, transaction
from django.test import TransactionTestCase
from django.utils import timezone
from rest_framework import status
from rest_framework.test import APITestCase

from academics.models import AcademicSession, EducationLevel
from classroom.models import Class
from fee import manual, reminders
from fee.models import FeeStructure, Payment, StudentFee
from fee.tests_checkout import FAMILY, FeeFixtures
from schoolSettings.models import Permission, Role, UserRole
from students.models import Student

RECORD = "/api/fee/payments/record/"
RECORDED = "/api/fee/payments/recorded/"
DASHBOARD = "/api/dashboard/admin/enhanced-stats/"


class DeskFixtures(FeeFixtures):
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

    def cancel(self, payment=None, reason="Wrong child", user=None, school=None):
        self.client.force_authenticate(user or self.owner)
        return self.client.post(
            f"/api/fee/payments/{(payment or Payment.objects.get()).pk}/cancel/",
            {} if reason is None else {"reason": reason}, format="json",
            HTTP_X_TENANT_SLUG=(school or self.school).slug)

    def as_owner(self, url, params=None):
        self.client.force_authenticate(self.owner)
        return self.client.get(url, params, HTTP_X_TENANT_SLUG=self.school.slug)


class ManualPaymentTest(DeskFixtures, APITestCase):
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


class CancelPaymentTest(DeskFixtures, APITestCase):
    def still_counts(self, response, code=status.HTTP_400_BAD_REQUEST, paid="20000.00"):
        self.assertEqual(response.status_code, code, response.data)
        self.assertFalse(Payment.objects.filter(cancelled_at__isnull=False).exists())
        self.fee.refresh_from_db()
        self.assertEqual(self.fee.amount_paid, Decimal(paid))

    # ── What it does ──────────────────────────────────────────────────────────

    def test_it_keeps_the_payment_and_says_who_when_and_why(self):
        number = self.record().data["receipt_number"]
        bursar = self.give_finance_role(
            self.make_user("bursar", "admin", first_name="Uche", last_name="Obi"))

        response = self.cancel(reason="  Typed 20,000 for 2,000 ", user=bursar)

        self.assertEqual(response.status_code, status.HTTP_200_OK, response.data)
        self.assertIsNotNone(response.data["cancelled_at"])
        self.assertEqual(response.data["balance"], "50000.00")
        payment = Payment.objects.get()
        self.assertEqual(payment.receipt_number, number)
        self.assertEqual(payment.amount, Decimal("20000.00"))
        self.assertEqual((payment.status, payment.verified), ("CANCELLED", False))
        self.assertEqual(payment.cancelled_by, bursar)
        self.assertEqual(payment.recorded_by, self.owner)
        row = self.as_owner(RECORDED).data["results"][0]
        self.assertIsNotNone(row["cancelled_at"])
        self.assertEqual(row["cancelled_by"], "Uche Obi")
        self.assertEqual(row["cancel_reason"], "Typed 20,000 for 2,000")
        self.assertEqual(row["recorded_by"], "Bola Ade")

    def test_the_fee_goes_back_to_what_the_other_payments_support(self):
        soon = timezone.localdate() + timedelta(days=30)
        StudentFee.objects.filter(pk=self.fee.pk).update(due_date=soon)
        self.record("20000.00")
        self.record("30000.00")
        first, second = Payment.objects.order_by("receipt_number")
        self.fee.refresh_from_db()
        self.assertEqual(self.fee.status, "PAID")

        self.cancel(second)
        self.fee.refresh_from_db()
        self.assertEqual((self.fee.status, self.fee.balance), ("PARTIAL", Decimal("30000.00")))

        self.cancel(first)
        self.fee.refresh_from_db()
        self.assertEqual((self.fee.status, self.fee.balance), ("PENDING", Decimal("50000.00")))

    def test_a_fee_past_its_due_date_reads_overdue_again(self):
        self.record("50000.00")
        self.fee.refresh_from_db()
        self.assertFalse(self.fee.is_overdue)

        self.cancel()

        self.fee.refresh_from_db()
        self.assertEqual(self.fee.status, "OVERDUE")
        self.assertTrue(self.fee.is_overdue)

    def test_a_discounted_fee_goes_back_to_its_discounted_balance(self):
        obi = StudentFee.objects.get(student=self.obi)
        self.record("45000.00", fee=obi)

        self.cancel()

        obi.refresh_from_db()
        self.assertEqual(obi.balance, Decimal("45000.00"))

    def test_a_cancelled_fee_stays_cancelled(self):
        self.record()
        StudentFee.objects.filter(pk=self.fee.pk).update(status="CANCELLED")

        self.cancel()

        self.fee.refresh_from_db()
        self.assertEqual((self.fee.status, self.fee.amount_paid), ("CANCELLED", 0))

    def test_the_right_payment_can_be_recorded_under_a_new_number(self):
        old = self.record("20000.00").data["receipt_number"]
        self.cancel()

        response = self.record("50000.00")

        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        self.assertNotEqual(response.data["receipt_number"], old)

    def test_resending_the_old_form_does_not_bring_it_back(self):
        form = str(uuid.uuid4())
        self.record(request_id=form)
        self.cancel()

        response = self.record(request_id=form)

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn("cancelled", response.data["error"])
        self.fee.refresh_from_db()
        self.assertEqual(self.fee.amount_paid, 0)

    # ── What is refused ───────────────────────────────────────────────────────

    def test_a_reason_is_required(self):
        self.record()

        for reason in (None, "", "   "):
            with self.subTest(reason=reason):
                self.still_counts(self.cancel(reason=reason))

    def test_cancelling_twice_takes_it_off_once(self):
        self.record("20000.00")
        self.record("10000.00")
        payment = Payment.objects.get(amount="20000.00")
        self.cancel(payment, reason="First")

        again = self.cancel(payment, reason="Second")

        self.assertEqual(again.status_code, status.HTTP_400_BAD_REQUEST)
        payment.refresh_from_db()
        self.assertEqual(payment.cancel_reason, "First")
        self.fee.refresh_from_db()
        self.assertEqual(self.fee.amount_paid, Decimal("10000.00"))

    def test_an_online_payment_is_refused(self):
        Payment.objects.create(
            tenant=self.school, student_fee=self.fee, reference="FEES-1-1",
            gateway_reference="FEES-1", amount=Decimal("20000"), payment_gateway="PAYSTACK",
            payment_method="PAYSTACK_CARD", status="PAID", gateway_status="SUCCESS",
            verified=True, receipt_number="RCT2026000001")

        response = self.cancel()

        self.still_counts(response)
        self.assertIn("paid online", response.data["error"])

    def test_a_cancelled_payment_cannot_be_brought_back(self):
        self.record()
        self.cancel()
        payment = Payment.objects.get()
        url = f"/api/fee/payments/{payment.pk}/"
        school = {"HTTP_X_TENANT_SLUG": self.school.slug}

        for call in (
            self.client.patch(url, {"status": "PAID", "amount": "1"}, format="json", **school),
            self.client.delete(url, **school),
        ):
            self.assertEqual(call.status_code, status.HTTP_403_FORBIDDEN)
        payment.verified = True
        with self.assertRaises(IntegrityError), transaction.atomic():
            payment.save()

    def test_only_finance_may_cancel(self):
        self.record()
        self.give_finance_role(self.mother.user)
        self.give_finance_role(self.ada.user)

        for user in (self.mother.user, self.ada.user, self.make_user("sir", "teacher"),
                     self.make_user("clerk", "admin"), self.make_user("head", "primary_admin")):
            with self.subTest(role=user.role):
                self.still_counts(self.cancel(user=user), status.HTTP_403_FORBIDDEN)
                receipt = self.client.get(
                    f"/api/fee/payments/{Payment.objects.get().pk}/recorded_receipt/",
                    HTTP_X_TENANT_SLUG=self.school.slug)
                self.assertEqual(receipt.status_code, status.HTTP_403_FORBIDDEN)

    def test_signed_out_may_not(self):
        self.record()
        self.client.force_authenticate(None)

        response = self.client.post(
            f"/api/fee/payments/{Payment.objects.get().pk}/cancel/", {"reason": "x"},
            format="json", HTTP_X_TENANT_SLUG=self.school.slug)

        self.still_counts(response, response.status_code)
        self.assertIn(response.status_code, (401, 403))

    def test_another_schools_payment_cannot_be_reached(self):
        self.record()
        rival = self.make_school("Rival School", "rival-school")
        rival_owner = self.make_user("rival_owner", "superadmin", school=rival)

        self.still_counts(self.cancel(user=rival_owner, school=rival), status.HTTP_404_NOT_FOUND)
        with self.assertRaises(manual.ManualPaymentError):
            manual.cancel(rival, rival_owner, Payment.objects.get().pk, "x")

    # ── Everything that counted it ────────────────────────────────────────────

    def test_the_parent_sees_it_cancelled_and_owes_it_again(self):
        self.record("20000.00")
        self.cancel(reason="private reason")

        school = self.as_parent()
        family = self.client.get(FAMILY, **school).data
        bill = next(c for c in family["children"] if c["student_id"] == self.ada.id)["bills"][0]
        self.assertEqual((bill["paid"], bill["balance"]), ("0.00", "65000.00"))
        self.assertTrue(bill["receipts"][0]["cancelled"])
        receipt = self.client.get(
            FAMILY + "receipt/", {"reference": bill["receipts"][0]["reference"]}, **school)
        self.assertIsNotNone(receipt.data["cancelled_at"])
        self.assertNotIn("private reason", str(receipt.data) + str(family))
        self.assertNotIn("private reason", str(self.client.get("/api/fee/payments/", **school).data))

    def test_paying_online_charges_it_again(self):
        self.record("20000.00")
        self.cancel()

        self.assertEqual(self.start_paying()[0].data["amount"], "65000.00")

    def test_reminders_and_the_owing_list_have_it_again(self):
        self.record("50000.00")
        self.cancel()

        owed = {f.id: f.balance for f in reminders.unpaid_fees(self.school, [self.ada.id])}
        self.assertEqual(owed[self.fee.id], Decimal("50000.00"))
        listed = self.as_owner("/api/fee/student-fees/", {"owing": "true"}).data["results"]
        self.assertIn(self.fee.id, {row["id"] for row in listed})

    def test_totals_and_reports_leave_it_out(self):
        self.record("20000.00")
        self.record("10000.00")
        self.cancel(Payment.objects.get(amount="20000.00"))

        stats = self.as_owner("/api/fee/payments/statistics/").data
        self.assertEqual(stats["overall"]["total_payments"], 1)
        self.assertEqual(stats["overall"]["total_amount"], Decimal("10000.00"))
        self.assertEqual(stats["by_gateway"][0]["total_amount"], Decimal("10000.00"))
        fees = self.as_owner("/api/fee/student-fees/statistics/").data
        self.assertEqual(fees["overall"]["total_amount_paid"], Decimal("10000.00"))
        analytics = self.as_owner("/api/fee/reports/payment_analytics/").data
        self.assertEqual(analytics["summary"]["total_amount"], Decimal("10000.00"))
        dashboard = self.as_owner(DASHBOARD)
        self.assertEqual(dashboard.status_code, status.HTTP_200_OK, dashboard.data)
        found = find(dashboard.data, "payments_count")
        self.assertEqual(found["total_collected"], 10000.0)
        self.assertEqual((found["payments_count"], found["pending_count"]), (1, 0))

    def test_the_receipt_can_be_printed_again_and_says_cancelled(self):
        self.record(note="From the aunt")
        url = f"/api/fee/payments/{Payment.objects.get().pk}/recorded_receipt/"
        self.assertIsNone(self.as_owner(url).data["cancelled_at"])

        self.cancel(reason="Wrong child")

        again = self.as_owner(url).data
        self.assertIsNotNone(again["cancelled_at"])
        self.assertEqual(again["cancelled_by"], "Bola Ade")
        self.assertEqual(again["cancel_reason"], "Wrong child")


def find(data, key):
    """The dictionary holding `key`, however deep in a response it is."""
    if isinstance(data, dict):
        if key in data:
            return data
        data = list(data.values())
    if isinstance(data, list):
        for item in data:
            found = find(item, key)
            if found:
                return found
    return None


class AtTheSameTimeTest(DeskFixtures, TransactionTestCase):
    """
    Several people at once, each on their own connection, so the rows are
    really saved. Only this school is removed afterwards: the usual clean-up
    empties every table, the ones migrations filled included, and would break
    the next run on a kept database.
    """

    client_class = APITestCase.client_class

    def _fixture_teardown(self):
        for model in (Payment, StudentFee, FeeStructure, Student):
            model.objects.filter(tenant=self.school).delete()
        users = [self.owner.pk, self.ada.user_id, self.obi.user_id,
                 self.stranger_child.user_id, self.mother.user_id]
        self.school.delete()
        type(self.owner).objects.filter(pk__in=users).delete()

    def together(self, *calls):
        results, ready = [], threading.Barrier(len(calls))

        def run(call):
            try:
                ready.wait(timeout=20)
                call()
                results.append("done")
            except manual.ManualPaymentError:
                results.append("refused")
            except Exception as error:  # a deadlock would land here
                results.append(repr(error))
            finally:
                connection.close()

        threads = [threading.Thread(target=run, args=(call,)) for call in calls]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(timeout=60)
        return sorted(results)

    def desk(self, amount):
        return manual.record(self.school, self.owner, self.fee.pk, Decimal(amount), "CASH",
                             timezone.localdate())

    def test_people_recording_and_cancelling_at_once(self):
        self.desk("20000")
        self.desk("10000")
        wrong = Payment.objects.get(tenant=self.school, amount=20000)

        def cancel():
            manual.cancel(self.school, self.owner, wrong.pk, "Wrong child")

        self.assertEqual(self.together(*[cancel] * 6), ["done"] + ["refused"] * 5)
        self.fee.refresh_from_db()
        self.assertEqual(self.fee.amount_paid, Decimal("10000.00"))

        # 40,000 is left: the two cannot both take 30,000 of it, and
        # cancelling the 10,000 alongside must not be lost.
        other = Payment.objects.get(tenant=self.school, amount=10000)
        results = self.together(
            lambda: self.desk("30000"), lambda: self.desk("30000"),
            lambda: manual.cancel(self.school, self.owner, other.pk, "Wrong child"))

        self.assertEqual(results, ["done", "done", "refused"])
        self.fee.refresh_from_db()
        self.assertEqual(self.fee.amount_paid, Decimal("30000.00"))
        numbers = list(Payment.objects.filter(tenant=self.school)
                       .values_list("receipt_number", flat=True))
        self.assertEqual(len(numbers), len(set(numbers)))
