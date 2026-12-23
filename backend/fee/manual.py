"""
Fees paid at the school: cash handed in, or a transfer straight to the
school's bank account.

Paystack tells us about money it collects (fee.checkout). Nobody tells us
about this money, so someone with finance access types it in. It becomes the
same verified Payment a Paystack charge does, with a receipt number, so the
balance, the parent's fees page and the reminders all follow from it.

A recorded payment names who entered it, and is never for more than the
student still owes on that fee.
"""
import uuid
from decimal import Decimal

from django.db import transaction
from django.utils import timezone

from . import checkout
from .models import Payment, StudentFee

METHODS = ("CASH", "BANK_TRANSFER")


class ManualPaymentError(Exception):
    """The payment cannot be recorded as asked; the message says why."""


def receipt(payment):
    """The receipt as the school prints it, marked if it was cancelled since."""
    fee = StudentFee.objects.get(pk=payment.student_fee_id)
    return {
        **checkout.receipt(payment.tenant, payment.gateway_reference),
        "recorded_by": payment.recorded_by_name,
        "cancelled_by": payment.cancelled_by_name,
        "cancel_reason": payment.cancel_reason,
        "balance": str(max(fee.balance, Decimal("0")).quantize(Decimal("0.01"))),
    }


@transaction.atomic
def record(tenant, user, student_fee_id, amount, method, paid_on, note="", request_id=None):
    """
    Record money the school has already received for one fee, and return its
    receipt.

    `request_id` is one attempt at filling in the form. Sending it again, by a
    double click or after the connection dropped, returns the receipt already
    issued instead of taking the money twice.
    """
    if method not in METHODS:
        raise ManualPaymentError("Choose cash or bank transfer.")
    if paid_on > timezone.localdate():
        raise ManualPaymentError("The payment date cannot be in the future.")

    # One payment at a time per school, taken before the fee is read: two
    # people recording at once must not both see the old balance, or be given
    # the same receipt number.
    checkout.lock_receipts(tenant)

    reference = f"DESK-{(request_id or uuid.uuid4()).hex.upper()}"
    already = Payment.objects.filter(tenant=tenant, reference=reference).first()
    if already is not None:
        if already.cancelled_at:
            raise ManualPaymentError(
                "That payment was recorded and then cancelled. Close this form and start again.")
        return receipt(already)

    fee = (StudentFee.objects
           .select_for_update(of=("self",))
           .select_related("fee_structure")
           .filter(tenant=tenant, pk=student_fee_id)
           .first())
    if fee is None:
        raise ManualPaymentError("That fee is not this school's.")
    if fee.status == "CANCELLED":
        raise ManualPaymentError("That fee was cancelled.")
    if fee.balance <= 0:
        raise ManualPaymentError("That fee is already fully paid.")
    if amount <= 0:
        raise ManualPaymentError("Enter an amount greater than zero.")
    if amount > fee.balance:
        raise ManualPaymentError(
            f"That is more than the ₦{fee.balance:,.2f} still owed on this fee.")

    payment = Payment.objects.create(
        tenant=tenant,
        student_fee=fee,
        reference=reference,
        # What receipts are looked up by, for these as for Paystack's.
        gateway_reference=reference,
        amount=amount,
        payment_gateway="MANUAL",
        payment_method=method,
        status="PAID",
        gateway_status="SUCCESS",
        verified=True,
        verification_date=timezone.now(),
        paid_on=paid_on,
        recorded_by=user,
        # Kept beside the link, which is emptied if the account is deleted.
        metadata={"recorded_by": user.get_full_name() or user.username},
        receipt_number=checkout.next_receipt_number(tenant),
        description=f"{fee.fee_structure.name}, {fee.get_term_display()}",
        notes=note or None,
    )
    return receipt(payment)


@transaction.atomic
def cancel(tenant, user, payment_id, reason):
    """
    Take back a payment that was recorded by mistake, and return its receipt,
    now marked cancelled.

    The row and its receipt number stay. For good: a payment cancelled in
    error is recorded again, under a new number.
    """
    reason = (reason or "").strip()
    if not reason:
        raise ManualPaymentError("Say why this payment is being cancelled.")

    # The same lock, in the same order, as recording. A second person
    # cancelling waits here, then finds it already cancelled.
    checkout.lock_receipts(tenant)
    payment = Payment.objects.select_for_update().filter(tenant=tenant, pk=payment_id).first()
    if payment is None:
        raise ManualPaymentError("That payment is not this school's.")
    if payment.payment_gateway != "MANUAL":
        raise ManualPaymentError(
            "Only payments the school entered can be cancelled. This one was paid online, "
            "and cancelling it here would not return the money.")
    if payment.cancelled_at:
        raise ManualPaymentError("That payment has already been cancelled.")
    if not payment.verified:
        raise ManualPaymentError("That payment was never counted.")

    payment.verified = False
    payment.status = "CANCELLED"
    payment.gateway_status = "CANCELLED"
    payment.cancelled_at = timezone.now()
    payment.cancelled_by = user
    payment.cancel_reason = reason
    payment.metadata = {**(payment.metadata or {}),
                        "cancelled_by": user.get_full_name() or user.username}
    payment.save()

    fee = StudentFee.objects.select_for_update().get(pk=payment.student_fee_id)
    fee.count_payments()
    if fee.status == "CANCELLED":
        fee.save(update_fields=["amount_paid", "updated_at"])
    else:
        fee.update_status()
    return receipt(payment)
