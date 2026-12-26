from django.contrib import admin

from .models import Invoice, MpesaCallback, Payment, PaymentAllocation, StkPushRequest

admin.site.register([Invoice, Payment, PaymentAllocation, StkPushRequest, MpesaCallback])
