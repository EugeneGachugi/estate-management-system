from rest_framework import serializers

from .models import ResidentProfile


class ResidentProfileSerializer(serializers.ModelSerializer):
    class Meta:
        model = ResidentProfile
        fields = '__all__'
        read_only_fields = ('date_joined',)
