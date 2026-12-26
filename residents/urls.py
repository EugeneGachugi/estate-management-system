from rest_framework.routers import DefaultRouter

from .views import ResidentProfileViewSet

router = DefaultRouter()
router.register('residents', ResidentProfileViewSet)

urlpatterns = router.urls
