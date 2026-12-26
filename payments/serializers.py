import re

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


class StkPushSerializer(serializers.Serializer):
    # Daraja takes whole shillings; 250,000 is M-Pesa's per-transaction limit.
    amount = serializers.IntegerField(min_value=1, max_value=250_000)
    phone = serializers.CharField(max_length=20)

    def validate_phone(self, value):
        match = re.fullmatch(r'(?:\+?254|0)([17][0-9]{8})', value.replace(' ', ''))
        if not match:
            raise serializers.ValidationError('Enter a Safaricom number, e.g. 0712345678.')
        return f'254{match.group(1)}'
