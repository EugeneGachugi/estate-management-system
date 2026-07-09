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
    house_unt = models.ForeignKey('estates.HouseUnit', on_delete=models.PROTECT, related_name='invoices')

    #billing period & timing
    billing_month=models.DateField(help_text="The first day of the month this invoice applies to (e.g.. 2026-07-01)")
    issue_date=models.DateField()
    due_date=models.DateField()
    
    #financials
    amount_due=models.DecimalField(max_digits=10, decimal_places=2,default=0)
    previous_balance=models.DecimalField(max_digits=10, decimal_places=2, default=0)
    total_bill = models.DecimalField(max_digits=10, decimal_places=2)
    amount_paid = models.DecimalField(max_digits=10, decimal_places=2)
    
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
    
class Payment(models.model):
    id=models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    Invoice = models.ForeignKey(Invoice, on_delete=models.PROTECT, related_name='payments', null=True,blank=True)
    resident=models.ForeignKey('residents.ResidentProfile', on_delete=models.PROTECT, related_name='payments'
                               )
    amount=models.DecimalField(max_digits=10, decimal_places=2)
    payment_date = models.DateTimeField(db_index=True)

    mpesa_receipt_number = models.CharField(max_length=50, unique=True, db_index=True)
    phone_number = models.CharField(max_length=15)
    raw_callback_data=models.JSONField(blank=True, null=True)
    
    is_reconciled = models.BooleanField(default=False, db_index=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        orderng=['-payment_date']

    def __str__(self):
        return f"Payment {self.mpesa_receipt_number} - KES {self.amount}"
    




