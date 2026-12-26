from decimal import Decimal
from django.db import models
import uuid
from django.core.exceptions import ValidationError

class Invoice(models.Model):
    class Status(models.TextChoices):
        UNPAID = 'UNPAID', 'Unpaid'
        PARTIALLY_PAID = 'PARTIALLY_PAID', 'Partially Paid'
        PAID = 'PAID', 'Paid'
        OVERDUE = 'OVERDUE', 'Overdue'

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    resident=models.ForeignKey('residents.ResidentProfile', on_delete=models.PROTECT, related_name='invoices')
    house_unit = models.ForeignKey('estates.HouseUnit', on_delete=models.PROTECT, related_name='invoices')

    #billing period & timing
    billing_month=models.DateField(help_text="The first day of the month this invoice applies to (e.g.. 2026-07-01)")
    issue_date=models.DateField()
    due_date=models.DateField()
    
    #financials
    amount_due=models.DecimalField(max_digits=10, decimal_places=2,default=Decimal('0.00'))
    previous_balance=models.DecimalField(max_digits=10, decimal_places=2, default=Decimal('0.00'))
    total_bill = models.DecimalField(max_digits=10, decimal_places=2, default=Decimal('0.00'))
    amount_paid = models.DecimalField(max_digits=10, decimal_places=2, default=Decimal('0.00'))
    
    status=models.CharField(max_length=20, choices=Status.choices, default=Status.UNPAID, db_index=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-billing_month']
        unique_together=('resident','billing_month')
        indexes=[
            models.Index(fields=['status']),
            models.Index(fields=['billing_month']),
        ]
    
    @property
    def remaining_balance(self):
        return self.total_bill-self.amount_paid
    def save(self, *args, **kwargs):
        self.total_bill=self.amount_due + self.previous_balance
        super().save(*args, **kwargs)
    def __str__(self):
        return f"Invoice {self.billing_month.strftime('%B %Y')} - {self.resident.full_name} ({self.status})"
    
class Payment(models.Model):
    id=models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    invoice = models.ForeignKey(Invoice, on_delete=models.PROTECT, related_name='payments', null=True,blank=True)
    resident=models.ForeignKey('residents.ResidentProfile', on_delete=models.PROTECT, related_name='payments', null=True, blank=True)
    amount=models.DecimalField(max_digits=10, decimal_places=2)
    payment_date = models.DateTimeField(db_index=True)

    mpesa_receipt_number = models.CharField(max_length=50, unique=True, db_index=True)
    phone_number = models.CharField(max_length=15)
    raw_callback_data=models.JSONField(blank=True, null=True)
    
    is_reconciled = models.BooleanField(default=False, db_index=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering=['-payment_date']

    def __str__(self):
        return f"Payment {self.mpesa_receipt_number} - KES {self.amount}"


class PaymentAllocation(models.Model):
    """Records how much of a payment was applied to which invoice."""
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    payment = models.ForeignKey(Payment, on_delete=models.CASCADE, related_name='allocations')
    invoice = models.ForeignKey(Invoice, on_delete=models.PROTECT, related_name='allocations')
    amount = models.DecimalField(max_digits=10, decimal_places=2)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['created_at']

    def __str__(self):
        return f"{self.payment.mpesa_receipt_number} -> {self.invoice_id}: KES {self.amount}"


class StkPushRequest(models.Model):
    """An accepted STK Push. Daraja's callback has no account reference, so it is kept here."""
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    checkout_request_id = models.CharField(max_length=100, unique=True)
    merchant_request_id = models.CharField(max_length=100, blank=True)
    resident = models.ForeignKey('residents.ResidentProfile', on_delete=models.PROTECT,
                                 related_name='stk_requests')
    account_reference = models.CharField(max_length=50)
    phone_number = models.CharField(max_length=15)
    amount = models.DecimalField(max_digits=10, decimal_places=2)
    result_code = models.IntegerField(null=True, blank=True)  # null until the callback arrives
    result_desc = models.CharField(max_length=255, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-created_at']

    def __str__(self):
        return f"STK {self.checkout_request_id} - KES {self.amount}"


class MpesaCallback(models.Model):
    """Every authenticated Daraja callback, stored before it is processed."""
    class Kind(models.TextChoices):
        C2B = 'C2B', 'C2B confirmation'
        STK = 'STK', 'STK Push result'

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    kind = models.CharField(max_length=3, choices=Kind.choices)
    raw_callback_data = models.JSONField()
    error = models.TextField(blank=True, help_text="Why processing failed; empty if it did not.")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-created_at']

    def __str__(self):
        return f"{self.kind} callback {self.created_at:%Y-%m-%d %H:%M}"
