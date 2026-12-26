from rest_framework import viewsets

from users.permissions import IsAdminOrManagerOrReadOnly, is_manager

from .models import Zone, Estate, Block, HouseUnit
from .serializers import ZoneSerializer, EstateSerializer, BlockSerializer, HouseUnitSerializer


class ManagerWritableViewSet(viewsets.ModelViewSet):
    """Managers/admins: full CRUD on everything. Residents: read-only, own unit only."""
    permission_classes = [IsAdminOrManagerOrReadOnly]
    resident_scope = None  # ORM path to the resident's unit-related rows

    def get_queryset(self):
        qs = super().get_queryset()
        if is_manager(self.request.user):
            return qs
        profile = getattr(self.request.user, 'resident_profile', None)
        if profile is None or profile.current_unit_id is None:
            return qs.none()
        return qs.filter(**{self.resident_scope: profile.current_unit_id})


class ZoneViewSet(ManagerWritableViewSet):
    queryset = Zone.objects.all().order_by('name')
    serializer_class = ZoneSerializer
    resident_scope = 'estates__houses'

    def get_queryset(self):
        return super().get_queryset().distinct()


class EstateViewSet(ManagerWritableViewSet):
    queryset = Estate.objects.all().order_by('name')
    serializer_class = EstateSerializer
    resident_scope = 'houses'


class BlockViewSet(ManagerWritableViewSet):
    queryset = Block.objects.all().order_by('name')
    serializer_class = BlockSerializer
    resident_scope = 'houses'

    def get_queryset(self):
        return super().get_queryset().distinct()


class HouseUnitViewSet(ManagerWritableViewSet):
    queryset = HouseUnit.objects.all().order_by('house_number')
    serializer_class = HouseUnitSerializer
    resident_scope = 'pk'
