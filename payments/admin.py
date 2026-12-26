from django.contrib import admin

from .models import Invoice, Payment, PaymentAllocation

admin.site.register([Invoice, Payment, PaymentAllocation])
