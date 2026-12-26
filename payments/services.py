from datetime import date
from decimal import Decimal, InvalidOperation

from django.db import IntegrityError, transaction
from django.utils import timezone

from estates.models import HouseUnit
from residents.models import ResidentProfile

from .models import Invoice, Payment, PaymentAllocation

ZERO = Decimal('0.00')
ALLOCATABLE_STATUSES = [Invoice.Status.UNPAID, Invoice.Status.PARTIALLY_PAID, Invoice.Status.OVERDUE]


def _to_decimal(value) -> Decimal:
    """Coerce to a 2dp Decimal. Floats are rejected to avoid binary rounding errors."""
    if isinstance(value, float):
        raise TypeError("Amounts must be Decimal or str, not float.")
    try:
        return Decimal(value).quantize(Decimal('0.01'))
    except (InvalidOperation, ValueError, TypeError):
        raise ValueError(f"Invalid amount: {value!r}")


class BillingService:
    @staticmethod
    @transaction.atomic
    def generate_monthly_invoice(resident: ResidentProfile, billing_date: date = None):
        if not resident.current_unit:
            raise ValueError(f"Resident {resident.full_name} is not assigned to any house unit.")

        if not billing_date:
            billing_date = timezone.now().date()

        start_of_month = billing_date.replace(day=1)

        if Invoice.objects.filter(resident=resident, billing_month=start_of_month).exists():
            return None

        unit = resident.current_unit

        # Carry forward whatever is still owed on the latest earlier invoice
        # (UNPAID, PARTIALLY_PAID and OVERDUE alike). That invoice's total already
        # includes older arrears, so only the latest one is needed.
        previous_balance = ZERO
        last_invoice = (Invoice.objects
                        .filter(resident=resident, billing_month__lt=start_of_month)
                        .order_by('-billing_month').first())
        if last_invoice:
            previous_balance = max(last_invoice.remaining_balance, ZERO)

        return Invoice.objects.create(
            resident=resident,
            house_unit=unit,
            billing_month=start_of_month,
            issue_date=billing_date,
            due_date=billing_date.replace(day=10),
            amount_due=unit.service_charge,
            previous_balance=previous_balance,
        )

    @staticmethod
    @transaction.atomic
    def mark_overdue(today: date = None) -> int:
        """Flag unpaid/partially-paid invoices past their due date. Returns the number updated."""
        today = today or timezone.now().date()
        invoices = Invoice.objects.select_for_update().filter(
            status__in=[Invoice.Status.UNPAID, Invoice.Status.PARTIALLY_PAID],
            due_date__lt=today,
        )
        ids = [i.pk for i in invoices if i.remaining_balance > ZERO]
        return Invoice.objects.filter(pk__in=ids).update(status=Invoice.Status.OVERDUE)

    @staticmethod
    def generate_invoices_for_month(month: date):
        """Bill every active resident with a unit, then flag overdue invoices.

        Safe to repeat. Returns (created, skipped, marked_overdue).
        """
        created, skipped = [], 0
        residents = (ResidentProfile.objects
                     .filter(is_active=True, current_unit__isnull=False)
                     .select_related('current_unit'))
        for resident in residents:
            invoice = BillingService.generate_monthly_invoice(resident, month.replace(day=1))
            if invoice is None:
                skipped += 1
            else:
                created.append(invoice)
        return created, skipped, BillingService.mark_overdue(timezone.now().date())

    @staticmethod
    def _unmatched_payment(amount, mpesa_code, phone, raw_data):
        return Payment.objects.create(
            amount=amount,
            payment_date=timezone.now(),
            mpesa_receipt_number=mpesa_code,
            phone_number=phone,
            raw_callback_data=raw_data,
            is_reconciled=False,
        )

    @staticmethod
    def _allocate(payment: Payment) -> None:
        """Apply the payment to the resident's invoices, oldest first.

        Each applied amount is recorded as a PaymentAllocation. Later invoices carry
        earlier arrears in previous_balance, so that is reduced by the amount applied
        to avoid billing the same money twice. Any leftover stays unallocated on the
        payment (credit) and the payment is left unreconciled.
        """
        already = sum((a.amount for a in payment.allocations.all()), ZERO)
        remaining = payment.amount - already
        invoices = (Invoice.objects.select_for_update()
                    .filter(resident=payment.resident, status__in=ALLOCATABLE_STATUSES)
                    .order_by('billing_month'))
        first_invoice = None
        for invoice in invoices:
            # Re-read: an earlier iteration may have reduced previous_balance.
            invoice.refresh_from_db()
            owed = invoice.remaining_balance
            if owed <= ZERO:
                continue
            if remaining <= ZERO:
                break
            applied = min(owed, remaining)
            invoice.amount_paid += applied
            if invoice.remaining_balance <= ZERO:
                invoice.status = Invoice.Status.PAID
            elif invoice.status == Invoice.Status.UNPAID:
                invoice.status = Invoice.Status.PARTIALLY_PAID
            invoice.save()

            # Reduce arrears carried into later invoices.
            for later in Invoice.objects.filter(resident=payment.resident,
                                                billing_month__gt=invoice.billing_month):
                later.previous_balance = max(later.previous_balance - applied, ZERO)
                later.save()
                if later.remaining_balance <= ZERO and later.status != Invoice.Status.PAID:
                    later.status = Invoice.Status.PAID
                    later.save(update_fields=['status'])

            PaymentAllocation.objects.create(payment=payment, invoice=invoice, amount=applied)
            first_invoice = first_invoice or invoice
            remaining -= applied

        if first_invoice and payment.invoice_id is None:
            payment.invoice = first_invoice
        payment.is_reconciled = payment.allocations.exists() and remaining <= ZERO
        payment.save()

    @staticmethod
    @transaction.atomic
    def reconcile_payment(payment: Payment) -> bool:
        """Apply any unallocated part of a resident's payment to open invoices. True if fully applied."""
        if payment.resident_id is None:
            return False
        BillingService._allocate(payment)
        return payment.is_reconciled

    @staticmethod
    def process_automated_paybill_payment(account_reference: str, mpesa_code: str, amount,
                                          phone: str, raw_data=None) -> Payment:
        amount = _to_decimal(amount)
        if amount <= ZERO:
            raise ValueError("Payment amount must be positive.")

        existing = Payment.objects.filter(mpesa_receipt_number=mpesa_code).first()
        if existing:
            return existing

        try:
            with transaction.atomic():
                # Customers type the reference by hand: trim, and ignore case if unambiguous.
                reference = account_reference.strip()
                house_unit = HouseUnit.objects.filter(mpesa_account_reference=reference).first()
                if house_unit is None:
                    matches = list(HouseUnit.objects.filter(
                        mpesa_account_reference__iexact=reference)[:2])
                    house_unit = matches[0] if len(matches) == 1 else None
                resident = (house_unit.residents.filter(is_active=True).first()
                            if house_unit else None)
                if not resident:
                    # Unknown account reference, or a unit with no active resident.
                    return BillingService._unmatched_payment(amount, mpesa_code, phone, raw_data)

                payment = Payment.objects.create(
                    resident=resident,
                    amount=amount,
                    payment_date=timezone.now(),
                    mpesa_receipt_number=mpesa_code,
                    phone_number=phone,
                    raw_callback_data=raw_data,
                )
                BillingService._allocate(payment)
                return payment
        except IntegrityError:
            # Lost a race with a concurrent delivery of the same receipt.
            existing = Payment.objects.filter(mpesa_receipt_number=mpesa_code).first()
            if existing:
                return existing
            raise
