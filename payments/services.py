from django.utils import timezone
from datetime import date
from django.db import transaction
from residents.models import ResidentProfile
from estates.models import HouseUnit
from .models import Invoice, Payment

class BillingService:
    @staticmethod
    @transaction.atomic
    def generate_monthly_invoice(resident: ResidentProfile, billing_date: date=None):
        if not resident.current_unit:
            raise ValueError(f"Resident {resident.full_name} is not assigned to any house unit.")

        if not billing_date:
            billing_date = timezone.now().date()
        
        start_of_month = billing_date.replace(day=1)

        if Invoice.objects.filter(resident=resident, billing_month=start_of_month).exists():
            return None
        
        unit = resident.current_unit

        base_service_charge=unit.service_charge

        previous_balance = 0.00
        last_invoice = Invoice.objects.filter(resident=resident).order_by('-billing_month').first()

        if last_invoice:
            previous_balance = last_invoice.remaining_balance

        invoice = Invoice.objects.create(
            resident=resident,
            house_unit=unit,
            billing_month=start_of_month,
            issue_date=billing_date,
            due_date=billing_date.replace(day=10),
            amount_due=base_service_charge,
            previous_balance=previous_balance
        )
        return invoice

@staticmethod
@transaction.atomic
def process_automated_paybill_payment(account_reference: str, mpesa_code:str, amount: float, phone: str, raw_data=None):
    try:
        house_unit = HouseUnit.objects.get(mpesa_account_reference=account_reference)
    except HouseUnit.DoesNotExist:
        return Payment.objects.create(
            amount=amount,
            Payment_date=timezone.now(),
            mpesa_receipt_number=mpesa_code,
            phone_number=phone,
            raw_callback_data=raw_data,
            is_reconciled=False
        )
# 2. Find the current active resident attached to that house unit
# (Using the related_name='residents' from your ForeignKey setup)
    
    resident = house_unit.residents.filter(is_active=True).first()
    if not resident:
            # House has a payment but no active profile assigned to it yet
        return Payment.objects.create(
            amount=amount,
            payment_date=timezone.now(),
            mpesa_receipt_number=mpesa_code,
            phone_number=phone,
            raw_callback_data=raw_data,
            is_reconciled=False
            )

# 3. Log the validated payment record linked to the resident
    payment = Payment.objects.create(
            resident=resident,
            amount=amount,
            payment_date=timezone.now(),
            mpesa_receipt_number=mpesa_code,
            phone_number=phone,
            raw_callback_data=raw_data
        )

        # 4. Find the oldest unpaid invoice for this resident to knock down the balance
    oldest_unpaid_invoice = Invoice.objects.filter(
            resident=resident,
            status__in=[Invoice.Status.UNPAID, Invoice.Status.PARTIALLY_PAID]
        ).order_by('billing_month').first()

    if oldest_unpaid_invoice:
            payment.invoice = oldest_unpaid_invoice
            oldest_unpaid_invoice.amount_paid += amount

            if oldest_unpaid_invoice.amount_paid >= oldest_unpaid_invoice.total_bill:
                oldest_unpaid_invoice.status = Invoice.Status.PAID
            else:
                oldest_unpaid_invoice.status = Invoice.Status.PARTIALLY_PAID

            oldest_unpaid_invoice.save()
            payment.is_reconciled = True
            payment.save()

    return payment







        