from rest_framework import serializers

from .models import Invoice, Payment, PaymentAllocation


class InvoiceSerializer(serializers.ModelSerializer):
    remaining_balance = serializers.DecimalField(max_digits=10, decimal_places=2, read_only=True)

    class Meta:
        model = Invoice
        fields = '__all__'


class PaymentAllocationSerializer(serializers.ModelSerializer):
    class Meta:
        model = PaymentAllocation
        fields = ('id', 'invoice', 'amount', 'created_at')


class PaymentSerializer(serializers.ModelSerializer):
    allocations = PaymentAllocationSerializer(many=True, read_only=True)

    class Meta:
        model = Payment
        exclude = ('raw_callback_data',)
