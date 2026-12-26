from django.urls import path
from rest_framework.routers import DefaultRouter

from .views import (C2BConfirmationView, InvoiceViewSet, PaymentViewSet, StkCallbackView,
                    StkPushView)

router = DefaultRouter()
router.register('invoices', InvoiceViewSet)
router.register('payments', PaymentViewSet)

# Listed before the router so "stk-push" is not read as a payment id.
# Safaricom rejects callback URLs containing words like "mpesa", so these paths avoid them.
urlpatterns = [
    path('payments/stk-push/', StkPushView.as_view(), name='stk-push'),
    path('callbacks/c2b/<str:token>/', C2BConfirmationView.as_view(), name='c2b-confirmation'),
    path('callbacks/stk/<str:token>/', StkCallbackView.as_view(), name='stk-callback'),
] + router.urls
