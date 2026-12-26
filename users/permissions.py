from rest_framework.permissions import BasePermission, SAFE_METHODS

from users.models import User


def is_manager(user):
    """True for superusers, admins and estate managers."""
    return bool(user and user.is_authenticated and
                (user.is_superuser or user.role in (User.Role.ADMIN, User.Role.ESTATE_MANAGER)))


class IsAdminOrManager(BasePermission):
    """Admins and estate managers (and superusers) get full access."""

    def has_permission(self, request, view):
        return is_manager(request.user)


class IsAdminOrManagerOrReadOnly(BasePermission):
    """Managers write; any authenticated user may read (queryset scoping limits what they see)."""

    def has_permission(self, request, view):
        if not (request.user and request.user.is_authenticated):
            return False
        if request.method in SAFE_METHODS:
            return True
        return is_manager(request.user)


class IsOwnerResident(BasePermission):
    """Object-level: the object belongs to the requesting resident's profile.

    Understands ResidentProfile (itself), and objects with a `resident` attribute
    (Invoice, Payment). Managers/admins always pass.
    """

    def has_permission(self, request, view):
        return bool(request.user and request.user.is_authenticated)

    def has_object_permission(self, request, view, obj):
        if is_manager(request.user):
            return True
        profile = getattr(request.user, 'resident_profile', None)
        if profile is None:
            return False
        owner = obj if obj.__class__.__name__ == 'ResidentProfile' else getattr(obj, 'resident', None)
        return owner is not None and owner.pk == profile.pk
