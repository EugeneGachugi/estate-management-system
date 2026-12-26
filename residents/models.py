from django.db import models
import uuid
from django.conf import settings

class ResidentProfile(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    user = models.OneToOneField(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='resident_profile',
    )
    full_name=models.CharField(max_length=200)
    phone_number=models.CharField(max_length=15, unique=True, db_index=True)
    email=models.EmailField(blank=True, null=True)
    current_unit = models.ForeignKey(
        'estates.HouseUnit',
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='residents',
    )
    is_active = models.BooleanField(default=True)
    date_joined = models.DateField(auto_now_add=True)

    class Meta:
        indexes = [
            models.Index(fields=['phone_number']),
            models.Index(fields=['full_name']),
        ]

    def __str__(self):
        unit_info = f" ({self.current_unit.house_number})" if self.current_unit else " (Unassigned)"
        return f"{self.full_name}{unit_info}"
