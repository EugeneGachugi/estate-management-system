import json
import logging
from datetime import date
from decimal import Decimal
from hmac import compare_digest

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import transaction
from rest_framework import status, viewsets
from rest_framework.decorators import action
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.throttling import ScopedRateThrottle
from rest_framework.views import APIView

from users.permissions import IsAdminOrManager, IsOwnerResident, is_manager

from estates.models import HouseUnit
from residents.models import ResidentProfile

from .models import Invoice, MpesaCallback, Payment, StkPushRequest
from .mpesa import DarajaClient, DarajaError, DarajaNotConfigured
from .serializers import InvoiceSerializer, PaymentSerializer, StkPushSerializer
from .services import BillingService

logger = logging.getLogger(__name__)


class _ScopedReadOnlyViewSet(viewsets.ReadOnlyModelViewSet):
    permission_classes = [IsOwnerResident]

    def get_queryset(self):
        qs = super().get_queryset()
        if is_manager(self.request.user):
            return qs
        profile = getattr(self.request.user, 'resident_profile', None)
        return qs.filter(resident=profile) if profile else qs.none()


class InvoiceViewSet(_ScopedReadOnlyViewSet):
    queryset = Invoice.objects.select_related('resident', 'house_unit')
    serializer_class = InvoiceSerializer

    def get_queryset(self):
        qs = super().get_queryset()
        status = self.request.query_params.get('status')
        month = self.request.query_params.get('billing_month')
        if status:
            qs = qs.filter(status=status)
        if month:
            qs = qs.filter(billing_month=month)
        return qs

    @action(detail=False, methods=['post'], permission_classes=[IsAdminOrManager])
    def generate(self, request):
        """Generate the month's invoices for every active resident with a unit, then flag overdue ones.

        Body: {"billing_month": "2026-12-01"} (any day in the month, or "2026-12").
        Safe to repeat: residents who already have that month's invoice are skipped.
        """
        raw = request.data.get('billing_month')
        try:
            text = str(raw)
            if len(text) == 7:
                text += '-01'
            month = date.fromisoformat(text).replace(day=1)
        except (TypeError, ValueError):
            return Response({'billing_month': ['A valid date (YYYY-MM-DD) is required.']},
                            status=status.HTTP_400_BAD_REQUEST)

        created, skipped, overdue = BillingService.generate_invoices_for_month(month)
        return Response({'billing_month': month.isoformat(), 'created': len(created),
                         'skipped': skipped, 'marked_overdue': overdue})


class PaymentViewSet(_ScopedReadOnlyViewSet):
    queryset = Payment.objects.prefetch_related('allocations')
    serializer_class = PaymentSerializer

    def get_queryset(self):
        qs = super().get_queryset()
        reconciled = self.request.query_params.get('is_reconciled')
        if reconciled is not None:
            qs = qs.filter(is_reconciled=reconciled.lower() in ('1', 'true'))
        return qs

    @action(detail=False, methods=['post'], permission_classes=[IsAdminOrManager])
    def reconcile(self, request):
        """Re-run allocation for payments that have a resident but are not fully applied."""
        count = 0
        for payment in Payment.objects.filter(is_reconciled=False, resident__isnull=False):
            if BillingService.reconcile_payment(payment):
                count += 1
        return Response({'reconciled': count})

    @action(detail=True, methods=['post'], permission_classes=[IsAdminOrManager])
    def match(self, request, pk=None):
        """Attach an unmatched payment to a resident (or a unit's active resident) and reconcile it.

        Body: {"resident": <uuid>} or {"house_unit": <uuid>}.
        """
        with transaction.atomic():
            payment = Payment.objects.select_for_update().get(pk=self.get_object().pk)
            if payment.resident_id is not None:
                return Response({'detail': 'This payment is already matched to a resident.'},
                                status=status.HTTP_400_BAD_REQUEST)

            resident_id = request.data.get('resident')
            unit_id = request.data.get('house_unit')
            if bool(resident_id) == bool(unit_id):
                return Response({'detail': 'Provide exactly one of "resident" or "house_unit".'},
                                status=status.HTTP_400_BAD_REQUEST)
            try:
                if resident_id:
                    resident = ResidentProfile.objects.get(pk=resident_id)
                else:
                    unit = HouseUnit.objects.get(pk=unit_id)
                    resident = unit.residents.filter(is_active=True).first()
                    if resident is None:
                        return Response({'detail': 'That unit has no active resident.'},
                                        status=status.HTTP_400_BAD_REQUEST)
            except (ResidentProfile.DoesNotExist, HouseUnit.DoesNotExist, ValueError, ValidationError):
                return Response({'detail': 'Resident or house unit not found.'},
                                status=status.HTTP_404_NOT_FOUND)

            payment.resident = resident
            payment.save(update_fields=['resident'])
            BillingService.reconcile_payment(payment)
        payment = self.get_queryset().get(pk=payment.pk)
        return Response(PaymentSerializer(payment).data)


class StkPushView(APIView):
    """POST {"amount": 4500, "phone": "0712345678"}: prompt the phone to pay for the caller's unit."""
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = 'stk_push'

    def post(self, request):
        resident = getattr(request.user, 'resident_profile', None)
        if resident is None or not resident.is_active:
            return Response({'detail': 'Only active residents can start a payment.'},
                            status=status.HTTP_403_FORBIDDEN)
        unit = resident.current_unit
        if unit is None:
            return Response({'detail': 'You are not assigned to a house unit.'},
                            status=status.HTTP_400_BAD_REQUEST)
        serializer = StkPushSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        phone = serializer.validated_data['phone']
        amount = serializer.validated_data['amount']

        try:
            result = DarajaClient().stk_push(phone, amount, unit.mpesa_account_reference)
        except DarajaNotConfigured as exc:
            logger.error('STK Push unavailable: %s', exc)
            return Response({'detail': 'M-Pesa payments are not configured.'},
                            status=status.HTTP_503_SERVICE_UNAVAILABLE)
        except DarajaError as exc:
            logger.warning('STK Push failed: %s', exc)
            return Response({'detail': 'M-Pesa could not process the request. Please try again.'},
                            status=status.HTTP_502_BAD_GATEWAY)

        StkPushRequest.objects.create(
            checkout_request_id=result['CheckoutRequestID'],
            merchant_request_id=result.get('MerchantRequestID', ''),
            resident=resident,
            account_reference=unit.mpesa_account_reference,
            phone_number=phone,
            amount=Decimal(amount),
        )
        return Response({'checkout_request_id': result['CheckoutRequestID'],
                         'message': result.get('CustomerMessage', '')})


class _DarajaCallbackView(APIView):
    """Public webhook, authenticated by the secret token in the URL."""
    authentication_classes = []
    permission_classes = [AllowAny]
    kind = None

    def post(self, request, token):
        expected = settings.MPESA_CALLBACK_TOKEN
        if not expected or not compare_digest(token.encode(), expected.encode()):
            return Response({'detail': 'Forbidden.'}, status=status.HTTP_403_FORBIDDEN)

        # Read the body directly so that even a malformed payload is kept and acknowledged.
        try:
            payload = json.loads(request.body)
        except ValueError:
            payload = {'unparsed': request.body.decode(errors='replace').replace('\x00', '')}
        log = MpesaCallback.objects.create(kind=self.kind, raw_callback_data=payload)

        try:
            self.process(payload)
        except Exception as exc:  # Daraja must still get its ack; the payload is saved above.
            logger.exception('Could not process %s callback %s', self.kind, log.pk)
            log.error = f'{type(exc).__name__}: {exc}'
            log.save(update_fields=['error'])
        return Response({'ResultCode': 0, 'ResultDesc': 'Accepted'})

    @staticmethod
    def record_payment(reference, receipt, amount, phone, payload):
        if not receipt:
            raise ValueError('Callback has no M-Pesa receipt number.')
        # C2B may send a hashed MSISDN longer than the column; the raw payload keeps it whole.
        BillingService.process_automated_paybill_payment(
            str(reference or ''), str(receipt), str(amount), str(phone or '')[:15], payload)


class C2BConfirmationView(_DarajaCallbackView):
    kind = MpesaCallback.Kind.C2B

    def process(self, payload):
        self.record_payment(payload.get('BillRefNumber'), payload.get('TransID'),
                            payload.get('TransAmount'), payload.get('MSISDN'), payload)


class StkCallbackView(_DarajaCallbackView):
    kind = MpesaCallback.Kind.STK

    def process(self, payload):
        callback = payload['Body']['stkCallback']
        code = int(callback['ResultCode'])
        push = StkPushRequest.objects.filter(
            checkout_request_id=callback['CheckoutRequestID']).first()
        if push:
            push.result_code = code
            push.result_desc = str(callback.get('ResultDesc', ''))[:255]
            push.save(update_fields=['result_code', 'result_desc'])
        if code != 0:  # Cancelled, timed out, insufficient funds: no money moved.
            return
        items = {i['Name']: i.get('Value') for i in callback['CallbackMetadata']['Item']}
        # A push we have no record of is still money received: stored as an unmatched payment.
        self.record_payment(push.account_reference if push else '',
                            items.get('MpesaReceiptNumber'), items.get('Amount'),
                            items.get('PhoneNumber'), payload)
