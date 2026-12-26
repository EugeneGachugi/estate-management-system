from rest_framework.routers import DefaultRouter

from .views import ZoneViewSet, EstateViewSet, BlockViewSet, HouseUnitViewSet

router = DefaultRouter()
router.register('zones', ZoneViewSet)
router.register('estates', EstateViewSet)
router.register('blocks', BlockViewSet)
router.register('units', HouseUnitViewSet)

urlpatterns = router.urls
