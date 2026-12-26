from datetime import date

from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils import timezone
from rest_framework import status, viewsets
from rest_framework.decorators import action
from rest_framework.response import Response

from users.permissions import IsAdminOrManager, IsOwnerResident, is_manager

from estates.models import HouseUnit
from residents.models import ResidentProfile

from .models import Invoice, Payment
from .serializers import InvoiceSerializer, PaymentSerializer
from .services import BillingService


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

        created = skipped = 0
        residents = ResidentProfile.objects.filter(is_active=True, current_unit__isnull=False)
        for resident in residents.select_related('current_unit'):
            if BillingService.generate_monthly_invoice(resident, month) is None:
                skipped += 1
            else:
                created += 1
        overdue = BillingService.mark_overdue(timezone.now().date())
        return Response({'billing_month': month.isoformat(), 'created': created,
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
