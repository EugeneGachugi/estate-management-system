from rest_framework import viewsets

from users.permissions import IsAdminOrManager, IsOwnerResident, is_manager

from .models import ResidentProfile
from .serializers import ResidentProfileSerializer


class ResidentProfileViewSet(viewsets.ModelViewSet):
    """Managers: full CRUD. Residents: read-only access to their own profile."""
    queryset = ResidentProfile.objects.all().order_by('full_name')
    serializer_class = ResidentProfileSerializer

    def get_permissions(self):
        if self.action in ('list', 'retrieve'):
            return [IsOwnerResident()]
        return [IsAdminOrManager()]

    def get_queryset(self):
        qs = super().get_queryset()
        if is_manager(self.request.user):
            return qs
        return qs.filter(user=self.request.user)
